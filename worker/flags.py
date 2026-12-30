# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Only IMAP INBOX Seen/Flagged. The account worker owns the session."""
import imaplib
from itertools import batched

import store
import transport


def _search(c, validity, criterion, *args):
    transport._check_flag_mailbox(c, validity)
    status, data = c.uid('SEARCH', None, criterion, *args)
    transport._check_flag_mailbox(c, validity)
    if status != 'OK' or not data or len(data) != 1 or not isinstance(data[0], bytes):
        raise store.Problem('服务器未能返回完整的 IMAP 标记列表。')
    numbers = data[0].split()
    if any(not n.isdigit() or len(n) > 10 or not 0 < int(n) < 2**32 for n in numbers):
        raise store.Problem('服务器返回了无效的 IMAP 标记列表。')
    return set(map(int, numbers))


def _apply(db, aid, validity, batch):
    store.apply_flags(db, aid, {f'imap:{validity}:{uid}': values for uid, values in batch.items()})


def refresh(db, aid, c):
    """Reconcile the last mailbox scan. Local intent takes priority per flag."""
    validity, uids = c._mail_scan
    if len(uids) > 200:
        # Two searches instead of downloading flags for every message.
        try:
            unseen = _search(c, validity, 'UNSEEN')
            starred = _search(c, validity, 'FLAGGED')
        except imaplib.IMAP4.abort:
            raise
        except (store.Problem, imaplib.IMAP4.error):
            pass  # Some servers only support the basic FETCH form.
        else:
            if 'EXPUNGE' in c.untagged_responses:
                return  # The scan changed under us. A new scan will follow.
            for batch in batched(uids, 1000):
                _apply(db, aid, validity, {n: (n in unseen, n in starred) for n in batch})
            return
    for batch in batched(uids, 200):
        _apply(db, aid, validity, transport.fetch_flags(c, validity, batch))


def _write_batch(db, c, validity, batch, key, value, changes):
    """Retry the surviving subset once when one vanished UID rejects a batch."""
    try:
        transport.write_flags(c, validity, batch, key, value)
        return batch
    except transport._StoreRefused:
        present = _search(c, validity, 'UID', ','.join(map(str, batch)))
        gone = set(batch) - present
        if not gone:
            raise
        store.ack_flags(db, [changes[n] for n in gone])
        remaining = tuple(n for n in batch if n in present)
        if remaining:
            transport.write_flags(c, validity, remaining, key, value)
        return remaining


def flush(db, aid, c, progress=None):
    """Replay idempotent deltas. Only retire confirmed writes or vanished UIDs."""
    jobs = store.flag_jobs(db, aid)
    if not jobs:
        return ''
    if progress:
        progress('正在同步已读和星标…')
    validity = transport._validity(c)
    transport._check_flag_mailbox(c, validity)
    prefix = f'imap:{validity}:'
    groups, stale = {}, []
    for job in jobs:
        _, remote, key, value, _ = job
        if not remote.startswith(prefix) or not store._imap_id(remote):
            stale.append(job)
            continue
        groups.setdefault((key, value), {})[int(remote[len(prefix):])] = job

    if stale:
        store.ack_flags(db, stale)
    if groups:
        transport.flag_writer(c, validity)
    missing = bool(stale)
    failure = None
    for (key, value), changes in groups.items():
        for requested in batched(changes, 200):
            try:
                batch = _write_batch(db, c, validity, requested, key, value, changes)
            except transport._MailError as exc:
                # A server may refuse one flag while accepting the other.
                transport._check_flag_mailbox(c, validity)
                failure = exc
                if isinstance(exc, transport._StoreRefused):
                    continue
                break
            missing |= len(batch) < len(requested)
            if not batch:
                continue
            actual = transport.fetch_flags(c, validity, batch)
            absent = set(batch).difference(actual)
            if absent:
                # Tagged OK alone does not prove a UID still exists.
                absent -= _search(c, validity, 'UID', ','.join(map(str, sorted(absent))))
                missing |= bool(absent)
            column = 0 if key == 'unread' else 1
            confirmed = [changes[n] for n in batch if n in absent or
                         (n in actual and actual[n][column] == value)]
            _apply(db, aid, validity, actual)
            store.ack_flags(db, confirmed)
            if len(confirmed) != len(batch):
                failure = store.Problem('服务器未确认部分已读或星标变更。')
    if failure:
        raise failure
    return '部分原邮件已不在收件箱，对应标记仅保存在本机。' if missing else ''
