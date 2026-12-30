# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""A single long-lived worker, one independently retrying thread per account."""
import json
import sys
import threading
import time
from contextlib import nullcontext

import flags
import store
import transport

output = threading.Lock()


def report(**data):
    with output:
        sys.stdout.buffer.write(store.encode(data).encode("utf-8")+b"\n")
        sys.stdout.buffer.flush()


class Wake:
    """Coalesce notifications without losing a manual sync behind a flag write."""
    def __init__(self):
        self.event = threading.Event()
        self.lock = threading.Lock()
        self.full = False

    def set(self, flags_only=False):
        with self.lock:
            self.full |= not flags_only
            self.event.set()

    def is_set(self):
        return self.event.is_set()

    def wait(self, delay):
        return self.event.wait(delay)

    def take_flags_only(self):
        with self.lock:
            only = self.event.is_set() and not self.full
            self.full = False
            self.event.clear()
            return only


def _sync_flags(db, aid, session, progress, *, refresh, more):
    # A rejected flag must not interrupt incoming mail or disable IDLE.
    # During backfill defer repeated attempts until the last page.
    if more and getattr(session, "_flag_issue", ""):
        return "", session._flag_issue
    notice, issue = "", ""
    if refresh:
        try:
            flags.refresh(db, aid, session)
        except (transport._MailError, store.Problem) as exc:
            issue = str(exc)
    try:
        notice = flags.flush(db, aid, session, progress)
        session._flag_issue = ""
    except (transport._MailError, store.Problem) as exc:
        session._flag_issue = "已读或星标待同步，稍后重试。" + str(exc)
        if session.state != "SELECTED" or ("READ-ONLY" in session.untagged_responses
                                           and not session.is_readonly):
            transport._open_inbox(session)
    return notice, session._flag_issue or issue


def sync_batch(db, acc, notify=report, *, progress=None, session=None, flags_only=False):
    aid = acc["id"]
    imap = acc["protocol"] == "imap"
    if imap and session is None:
        with transport.imap_session(acc, progress=progress) as c:
            return sync_batch(db, acc, notify, progress=progress, session=c, flags_only=flags_only)
    previous, backlog = db.execute("SELECT lastSync,backfill FROM accounts WHERE id=?", (aid,)).fetchone()
    count = 0
    def receive(m):
        nonlocal count
        # Only server metadata and plain text belong to an incoming message.
        m["attachments"] = [dict(name=i["name"], size=i["size"]) for i in m.get("attachments", [])]
        mid = store.insert(db, aid, "inbox", m)
        if not mid:
            return
        count += 1
        if previous and m.get("unread") and (not backlog or m.get("timestamp", 0) >= previous):
            notify(event="mail", account=aid, id=mid, sender=m.get("sender","")[:128],
                   subject=m.get("subject","")[:200])
        elif count == 1 or count % 20 == 0:
            notify(event="changed")
    flags_only = imap and flags_only and previous and not backlog
    more = False
    if not flags_only:
        more = transport.receive(acc, store.known(db,aid), receive, limit=80,
                                 progress=progress, session=session)
        if more and not count:
            raise store.Problem("未能获取本批邮件，请稍后重试。")
    notice, issue = "", ""
    if imap:
        try:
            notice, issue = _sync_flags(db, aid, session, progress, more=more,
                                        refresh=not flags_only and not more and bool(previous))
        except Exception:
            # Preserve receive progress even when the connection is lost.
            if not flags_only:
                store.health(db, aid, "邮件已收取，标记同步未完成", error=True,
                             synced=True, more=bool(more))
            raise
    text = issue or notice or ("正在导入历史邮件" if more else "已同步")
    store.health(db, aid, text, error=bool(issue), synced=not flags_only, more=bool(more))
    notify(event="status", account=aid, text=text, error=bool(issue))
    return more


def watch(aid, wake, credentials, friendly):
    db = store.connect()
    failures = 0
    idle_ok = True
    next_poll = 0
    interval = 300
    def progress(text):
        report(event="progress", account=aid, text=text, error=False)

    while True:
        only = wake.take_flags_only()
        try:
            progress("正在读取凭据…")
            acc = credentials(db, aid)
            interval = acc["interval"]
            progress("正在连接收信服务器…")
            # POP3 keeps a fixed maildrop for a login. Only IMAP can safely
            # check for new arrivals again on an existing selected connection.
            imap = acc["protocol"] == "imap"
            with (transport.imap_session(acc, progress=progress) if imap else nullcontext()) as session:
                while True:
                    only = imap and only and time.monotonic() < next_poll
                    more = sync_batch(db, acc, progress=progress, session=session, flags_only=only)
                    failures = 0
                    if not only:
                        next_poll = time.monotonic() + interval
                    if not imap:
                        break
                    if more:
                        wake.wait(.25)
                        wake.take_flags_only()
                        only = False
                        continue
                    if not idle_ok:
                        break
                    try:
                        state = transport.idle(acc, min(1500, next_poll-time.monotonic()), wake, session=session)
                    except Exception:
                        state = None
                    if state is None:
                        idle_ok = False
                        break
                    only = wake.take_flags_only() and not state
            wake.wait(.25 if more else max(0, next_poll-time.monotonic()))
        except Exception as exc:
            failures += 1
            next_poll = 0
            delay = min(900, interval, 30 * 2**min(5, failures-1))
            text = friendly(exc)
            if store.flag_jobs(db, aid):
                text = "已读或星标待同步，稍后重试。" + text
            store.health(db, aid, text, error=True)
            report(event="status",account=aid,text=text,error=True)
            wake.wait(delay)


def run(credentials, friendly):
    db = store.connect()
    wakes = {}
    for a in store.accounts(db):
        aid = a["id"]
        wakes[aid] = Wake()
        threading.Thread(target=watch, args=(aid,wakes[aid],credentials,friendly), daemon=True).start()
    db.close()
    # EOF ties the worker lifetime to its parent service, even on a crash.
    for line in sys.stdin.buffer:
        req = json.loads(line)
        for aid, wake in wakes.items():
            if not req.get("account") or aid == req["account"]:
                wake.set(flags_only=req.get("flags") is True)
