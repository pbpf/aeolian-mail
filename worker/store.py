# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local cache. UI reads and network writes use separate WAL connections."""
import json
import os
from pathlib import Path
import re
import sqlite3
import time
import uuid


class Problem(Exception):
    """A message safe to display to the user."""


def new_id():
    return uuid.uuid4().hex


def now():
    return int(time.time())


def encode(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def root():
    """Reuse an existing legacy database in place, including its WAL and SHM."""
    data = Path(os.environ.get("XDG_DATA_HOME") or Path.home()/".local/share")
    current, legacy = data/"aeolian", data/"qingyou"
    if not (current/"mail.sqlite3").exists() and (legacy/"mail.sqlite3").is_file():
        return legacy
    return current


def connect():
    folder = root()
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    folder.chmod(0o700)
    db = sqlite3.connect(folder/"mail.sqlite3", timeout=8)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    if db.execute("PRAGMA user_version").fetchone()[0] == 0:
        for attempt in range(5):
            try:
                db.execute("PRAGMA journal_mode=WAL")
                break
            except sqlite3.OperationalError:
                if attempt == 4:
                    raise
                time.sleep(.05)
        db.executescript("""
          BEGIN IMMEDIATE;
          CREATE TABLE IF NOT EXISTS accounts(
            id TEXT PRIMARY KEY, spec TEXT NOT NULL, status TEXT DEFAULT '',
            statusError INTEGER DEFAULT 0, lastSync INTEGER DEFAULT 0, backfill INTEGER DEFAULT 0);
          CREATE TABLE IF NOT EXISTS messages(
            id TEXT PRIMARY KEY, accountId TEXT NOT NULL REFERENCES accounts(id) ON DELETE CASCADE,
            remoteId TEXT, folder TEXT NOT NULL, previous TEXT,
            sender TEXT, senderEmail TEXT, recipients TEXT, cc TEXT, subject TEXT,
            body TEXT, preview TEXT, timestamp INTEGER, unread INTEGER, starred INTEGER,
            messageId TEXT, inReplyTo TEXT, attachments TEXT,
            UNIQUE(accountId,remoteId));
          CREATE INDEX IF NOT EXISTS mail_date ON messages(folder,timestamp DESC);
          CREATE INDEX IF NOT EXISTS account_date ON messages(accountId,folder,timestamp DESC);
          CREATE TABLE IF NOT EXISTS settings(k TEXT PRIMARY KEY,v TEXT NOT NULL);
          PRAGMA user_version=1;
          COMMIT;
        """)
    if db.execute("PRAGMA user_version").fetchone()[0] == 1:
        # Status and tray refreshes only need unread inbox rows.
        db.executescript("""
          BEGIN IMMEDIATE;
          CREATE INDEX IF NOT EXISTS unread_inbox ON messages(folder,unread,accountId)
            WHERE folder='inbox' AND unread=1;
          PRAGMA user_version=2;
          COMMIT;
        """)
    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        _migrate_flags(db)
    if db.execute("PRAGMA user_version").fetchone()[0] == 3:
        with db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("PRAGMA user_version").fetchone()[0] == 3:
                if not db.execute("SELECT 1 FROM pragma_table_info('messages') WHERE name='replyContext'").fetchone():
                    db.execute("ALTER TABLE messages ADD COLUMN replyContext TEXT NOT NULL DEFAULT '{}'")
                db.execute("PRAGMA user_version=4")
    return db


def _imap_id(remote):
    # Both UIDVALIDITY and UID are non-zero unsigned 32-bit integers.
    match = re.fullmatch(r"imap:([1-9][0-9]{0,9}):([1-9][0-9]{0,9})", remote or "")
    return bool(match and all(int(n) <= 0xffffffff for n in match.groups()))


def _imap_accounts(db):
    return {aid for aid, spec in db.execute("SELECT id,spec FROM accounts")
            if json.loads(spec).get("protocol") == "imap"}


def _migrate_flags(db):
    with db:
        db.execute("BEGIN IMMEDIATE")
        # Another process may have completed the migration while we waited.
        if db.execute("PRAGMA user_version").fetchone()[0] != 2:
            return
        db.execute("""CREATE TABLE IF NOT EXISTS flag_queue(
            mid TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            flag TEXT NOT NULL CHECK(flag IN ('unread','starred')),
            value INTEGER NOT NULL CHECK(value IN (0,1)),
            token TEXT NOT NULL,
            PRIMARY KEY(mid,flag)) WITHOUT ROWID""")
        # Preserve old positive marks without making any of them outgoing jobs.
        db.execute("""CREATE TABLE IF NOT EXISTS legacy_flags(
            mid TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
            accountId TEXT NOT NULL,
            flag TEXT NOT NULL CHECK(flag IN ('unread','starred')),
            PRIMARY KEY(mid,flag)) WITHOUT ROWID""")
        db.execute("CREATE INDEX IF NOT EXISTS legacy_account ON legacy_flags(accountId)")
        for aid in _imap_accounts(db):
            rows = db.execute("""SELECT id,remoteId,unread,starred FROM messages
                WHERE accountId=? AND remoteId IS NOT NULL AND folder NOT IN ('drafts','sent')
                AND (unread=0 OR starred=1)""", (aid,))
            db.executemany("INSERT OR IGNORE INTO legacy_flags(mid,accountId,flag) VALUES(?,?,?)",
                           ((mid, aid, key) for mid, remote, unread, starred in rows if _imap_id(remote)
                            for key, keep in (("unread", unread == 0), ("starred", starred)) if keep))
        db.execute("PRAGMA user_version=3")


def accounts(db):
    legacy = dict(db.execute("SELECT accountId,count(*) FROM legacy_flags GROUP BY accountId"))
    return [dict(json.loads(row["spec"]), status=row["status"],
                 statusError=bool(row["statusError"]), lastSync=row["lastSync"],
                 **({"legacyFlags": legacy[row["id"]]} if row["id"] in legacy else {}))
            for row in db.execute("SELECT * FROM accounts ORDER BY rowid")]


def account(db, aid):
    row = db.execute("SELECT spec FROM accounts WHERE id=?", (aid,)).fetchone()
    if not row:
        raise Problem("找不到该账户，请重新选择。")
    return json.loads(row[0])


def settings(db):
    values = dict(closeToTray=True, notify=True, private=False, pauseUntil=0)
    values.update((k, json.loads(v)) for k, v in db.execute("SELECT k,v FROM settings"))
    return values


def save_settings(db, args):
    with db:
        for k in ("closeToTray", "notify", "private", "pauseUntil"):
            if k in args:
                value = int(args[k]) if k == "pauseUntil" else bool(args[k])
                db.execute("INSERT OR REPLACE INTO settings VALUES(?,?)", (k, encode(value)))


def state(db):
    count = db.execute("SELECT count(*) FROM messages WHERE folder='inbox' AND unread=1").fetchone()[0]
    return dict(accounts=accounts(db), settings=settings(db), unread=count)


def save_account(db, spec):
    with db:
        db.execute("""INSERT INTO accounts(id,spec) VALUES(?,?)
                   ON CONFLICT(id) DO UPDATE SET spec=excluded.spec,status='',statusError=0""",
                   (spec["id"], encode(spec)))


def health(db, aid, text, error=False, synced=False, more=False):
    with db:
        db.execute("""UPDATE accounts SET status=?,statusError=?,
           lastSync=CASE WHEN ? THEN ? ELSE lastSync END,
           backfill=CASE WHEN ? THEN ? ELSE backfill END WHERE id=?""",
                   (text, error, synced, now(), synced, more, aid))


def insert(db, aid, folder, m, mid=None):
    mid = mid or new_id()
    text = {k: str(m.get(k) or "") for k in
            ("sender", "senderEmail", "recipients", "cc", "subject", "body", "messageId", "inReplyTo")}
    meta = dict(text, id=mid, accountId=aid, folder=folder, remoteId=m.get("remoteId"),
                preview=" ".join(text["body"][:500].split())[:160],
                timestamp=int(m.get("timestamp") or now()), unread=bool(m.get("unread")),
                starred=bool(m.get("starred")), attachments=encode(m.get("attachments") or []),
                replyContext=encode(m.get("replyContext") or {}))
    with db:
        cur = db.execute("""INSERT INTO messages(id,accountId,remoteId,folder,sender,senderEmail,recipients,
            cc,subject,body,preview,timestamp,unread,starred,messageId,inReplyTo,attachments,replyContext)
            VALUES(:id,:accountId,:remoteId,:folder,:sender,:senderEmail,:recipients,:cc,:subject,:body,
            :preview,:timestamp,:unread,:starred,:messageId,:inReplyTo,:attachments,:replyContext)
            ON CONFLICT(accountId,remoteId) DO NOTHING""", meta)
    return mid if cur.rowcount else None


def put_outgoing(db, acc, m, sent=False):
    draft = m.get("id")
    mid = draft if draft and not sent else new_id()
    with db:
        if draft:
            db.execute("DELETE FROM messages WHERE id=? AND folder='drafts'", (draft,))
        rec = dict(m, sender=acc["name"] or acc["email"], senderEmail=acc["email"],
                   unread=False, starred=False, timestamp=now(), remoteId=None)
        return insert(db, acc["id"], "sent" if sent else "drafts", rec, mid)


def unpack(row):
    if not row:
        raise Problem("邮件已移除。")
    m = dict(row)
    m["attachments"] = json.loads(m["attachments"])
    if "replyContext" in m:
        m["replyContext"] = json.loads(m["replyContext"])
    m["starred"] = bool(m["starred"])
    m["unread"] = bool(m["unread"])
    return m


def get(db, mid):
    return unpack(db.execute("SELECT * FROM messages WHERE id=?", (mid,)).fetchone())


def known(db, aid):
    return {r[0] for r in db.execute("SELECT remoteId FROM messages WHERE accountId=? AND remoteId IS NOT NULL", (aid,))}


def _account_scope(args):
    aid = args.get("accountId") or ""
    return ("accountId=?", [aid]) if aid else ("1", [])


def _mail_scope(args):
    """One predicate for paging, selecting all matches and applying the selection."""
    where, vals = _account_scope(args)
    folder = args.get("folder") or "inbox"
    if folder == "starred":
        where += " AND starred=1 AND folder!='trash'"
    else:
        where += " AND folder=?"
        vals.append(folder)
    if args.get("unreadOnly"):
        where += " AND unread=1"
    term = args.get("query", "").strip()
    if term:
        where += " AND (" + " OR ".join("instr(lower("+f+"), lower(?))"
                                        for f in ("sender","senderEmail","recipients","subject","body")) + ")"
        vals += [term]*5
    return where, vals


def listing(db, args):
    # Keep badge counts, page length and page rows in one WAL read snapshot.
    if db.in_transaction:
        return _page(db, args)
    with db:
        db.execute("BEGIN")
        return _page(db, args)


def _page(db, args):
    scope, params = _account_scope(args)
    unread = db.execute("SELECT count(*) FROM messages WHERE folder='inbox' AND unread=1 AND "+scope,
                        params).fetchone()[0]
    drafts = db.execute("SELECT count(*) FROM messages WHERE folder='drafts' AND "+scope, params).fetchone()[0]
    where, vals = _mail_scope(args)
    total = db.execute("SELECT count(*) FROM messages WHERE "+where, vals).fetchone()[0]
    vals += [max(1, min(500, int(args.get("limit", 100)))), max(0, int(args.get("offset", 0)))]
    rows = db.execute("""SELECT id,accountId,folder,sender,senderEmail,recipients,cc,subject,preview,
                      timestamp,unread,starred,messageId,inReplyTo,attachments FROM messages WHERE """ + where +
                      " ORDER BY timestamp DESC,rowid DESC LIMIT ? OFFSET ?", vals)
    return dict(messages=[unpack(r) for r in rows], total=total, counts=dict(inbox=unread, drafts=drafts))


def selection_ids(db, args):
    where, vals = _mail_scope(args)
    rows = db.execute("SELECT id FROM messages WHERE "+where+" ORDER BY timestamp DESC,rowid DESC", vals)
    return {"ids": [row[0] for row in rows]}


def _edit_flags(db, ids, changes, where="1", vals=()):
    """Update cache and enqueue only changed IMAP fields in the caller's transaction."""
    affected = set()
    imap_accounts = None
    changed = 0
    for key in ("unread", "starred"):
        if key not in changes:
            continue
        value = bool(changes[key])
        sql = (f"UPDATE messages SET {key}=? WHERE id=? AND {key} IS NOT ? AND " + where +
               " RETURNING accountId,remoteId,folder")
        for mid in ids:
            row = db.execute(sql, (value, mid, value, *vals)).fetchone()
            if row is None:
                continue
            changed += 1
            aid, remote, folder = row
            if folder in ("drafts", "sent") or not _imap_id(remote):
                continue
            if imap_accounts is None:
                imap_accounts = _imap_accounts(db)
            if aid not in imap_accounts:
                continue
            db.execute("DELETE FROM legacy_flags WHERE mid=? AND flag=?", (mid, key))
            db.execute("""INSERT INTO flag_queue(mid,flag,value,token) VALUES(?,?,?,?)
                       ON CONFLICT(mid,flag) DO UPDATE SET value=excluded.value,token=excluded.token""",
                       (mid, key, value, new_id()))
            affected.add(aid)
    return changed, ({"syncAccounts": sorted(affected)} if affected else {})


def merge_legacy(db, aid):
    """Publish only surviving read/starred positives after an explicit user action."""
    if account(db, aid).get("protocol") != "imap":
        return {"changed": 0, "syncAccounts": []}
    with db:
        cur = db.execute("""INSERT INTO flag_queue(mid,flag,value,token)
            SELECT mid,flag,flag='starred',lower(hex(randomblob(16)))
            FROM legacy_flags WHERE accountId=? ON CONFLICT(mid,flag) DO NOTHING""", (aid,))
        db.execute("DELETE FROM legacy_flags WHERE accountId=?", (aid,))
    return {"changed": cur.rowcount, "syncAccounts": [aid] if cur.rowcount else []}


def flag_jobs(db, aid):
    # Start with the small queue, even for accounts with a large local history.
    rows = db.execute("""SELECT q.mid,m.remoteId,q.flag,q.value,q.token
                         FROM flag_queue q CROSS JOIN messages m ON m.id=q.mid
                         WHERE m.accountId=?""", (aid,))
    return [(mid, remote, key, bool(value), token) for mid, remote, key, value, token in rows]


def ack_flags(db, jobs):
    # A newer edit may have replaced this flag while STORE was in flight.
    with db:
        cur = db.executemany("DELETE FROM flag_queue WHERE mid=? AND flag=? AND token=?",
                             ((mid, key, token) for mid, _, key, _, token in jobs))
    return cur.rowcount


def apply_flags(db, aid, flags):
    """Merge server changes without echoing them or overriding local edits."""
    if not flags or account(db, aid).get("protocol") != "imap":
        return 0
    changed = 0
    with db:
        for i, key in enumerate(("unread", "starred")):
            cur = db.executemany(f"""UPDATE messages SET {key}=?1
                WHERE accountId=?2 AND remoteId=?3 AND {key} IS NOT ?1
                AND folder NOT IN ('drafts','sent')
                AND NOT EXISTS (SELECT 1 FROM flag_queue WHERE mid=messages.id AND flag=?4)
                AND NOT EXISTS (SELECT 1 FROM legacy_flags WHERE mid=messages.id AND flag=?4)""",
                ((bool(pair[i]), aid, remote, key) for remote, pair in flags.items()
                 if pair[i] is not None and _imap_id(remote)))
            changed += cur.rowcount
            # Once the server matches an old local mark it is no longer local-only.
            if db.execute("SELECT 1 FROM legacy_flags WHERE accountId=? LIMIT 1", (aid,)).fetchone():
                db.executemany("""DELETE FROM legacy_flags WHERE flag=? AND
                    mid=(SELECT id FROM messages WHERE accountId=? AND remoteId=?)""",
                    ((key, aid, remote) for remote, pair in flags.items()
                     if pair[i] is not None and bool(pair[i]) == (key == "starred")))
    return changed


def mark_read(db, args):
    ids = args.get("ids", [])
    if not isinstance(ids, list) or not all(isinstance(mid, str) and mid for mid in ids):
        raise Problem("邮件选择无效，请重新勾选。")
    if not ids:
        return {"changed": 0}
    where, vals = _mail_scope(dict(args, unreadOnly=True))
    # Recheck the scope for each snapshotted ID. A single transaction avoids
    # partial updates, and each statement has a fixed number of bindings.
    with db:
        count, result = _edit_flags(db, ids, {"unread":False}, where, vals)
    return {"changed": count, **result}


def update(db, args):
    mid = args["id"]
    with db:
        _, result = _edit_flags(db, [mid], args)
        folder = args.get("folder")
        if folder in ("archive", "trash", "inbox"):
            db.execute("UPDATE messages SET previous=folder, folder=? WHERE id=? AND folder!=?",
                       (folder, mid, folder))
        elif folder == "restore":
            db.execute("UPDATE messages SET folder=coalesce(previous,'inbox'),previous=NULL WHERE id=? AND folder='trash'",
                       (mid,))
    return result
