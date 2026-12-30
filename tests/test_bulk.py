# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Selection and local read-state tests with an isolated SQLite cache."""
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"worker"))
import bridge
import store


class BulkRead(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        env = patch.dict(os.environ, XDG_DATA_HOME=temp.name, XDG_CONFIG_HOME=temp.name)
        env.start()
        self.addCleanup(env.stop)
        self.db = store.connect()
        self.addCleanup(self.db.close)
        for account in ("a", "b"):
            store.save_account(self.db, {"id": account, "email": account+"@example.test"})

    def rpc(self, op, **args):
        return bridge.dispatch(self.db, op, args)

    def mail(self, mid, account="a", folder="inbox", **fields):
        store.insert(self.db, account, folder, {"unread": True, **fields}, mid)
        return mid

    def test_unread_and_search_share_scope(self):
        term = "Report 100% 'Q'"
        self.mail("first", subject=term, timestamp=3)
        self.mail("second", body=term.lower(), timestamp=2)
        self.mail("read", subject=term, unread=False, timestamp=1)
        self.mail("other", "b", subject=term)
        self.mail("mismatch", subject="Report 1000 'Q'")
        self.mail("filed", folder="archive", subject=term)
        scope = dict(accountId="a", query=term, unreadOnly=True, limit=1, offset=1)
        page = self.rpc("list", **scope)
        self.assertEqual(page["total"], 2)
        self.assertEqual(page["counts"]["inbox"], 3)
        self.assertEqual([m["id"] for m in page["messages"]], ["second"])
        ids = self.rpc("selectionIds", **scope)["ids"]
        self.assertEqual(ids, ["first", "second"])
        # The service rechecks even a list containing IDs from different views.
        extras = ["read", "other", "mismatch", "filed", "unknown", "first"]
        self.assertEqual(self.rpc("markRead", **scope, ids=ids+extras), {"changed": 2})
        self.assertEqual(self.rpc("markRead", **scope, ids=ids), {"changed": 0})
        self.assertEqual(self.rpc("list", **scope)["total"], 0)
        self.assertEqual(self.rpc("list", accountId="a", query=term)["total"], 3)
        self.assertEqual(set(self.rpc("selectionIds", unreadOnly=True)["ids"]), {"other", "mismatch"})
        self.assertTrue(store.get(self.db, "filed")["unread"])

    def test_starred_across_accounts_excludes_trash(self):
        self.mail("in", starred=True)
        self.mail("archived", "b", "archive", starred=True)
        self.mail("trashed", "b", "trash", starred=True)
        self.mail("unstarred")
        self.mail("read", starred=True, unread=False)
        scope = {"folder": "starred", "unreadOnly": True}
        ids = self.rpc("selectionIds", **scope)["ids"]
        self.assertEqual(set(ids), {"in", "archived"})
        self.assertEqual(self.rpc("markRead", **scope, ids=ids+["trashed", "unstarred"]), {"changed": 2})
        self.assertTrue(store.get(self.db, "trashed")["unread"])
        self.assertTrue(store.get(self.db, "in")["starred"])
        self.assertEqual(store.get(self.db, "archived")["folder"], "archive")
        self.assertEqual(self.rpc("state")["unread"], 1)

    def test_snapshot_protects_new_and_moved_mail(self):
        self.mail("stays")
        self.mail("moved")
        ids = self.rpc("selectionIds")["ids"]
        with self.subTest("background sync on a separate connection"):
            other = store.connect()
            try:
                store.insert(other, "a", "inbox", {"unread": True}, "late")
                store.update(other, {"id": "moved", "folder": "archive"})
            finally:
                other.close()
        self.assertEqual(self.rpc("markRead", ids=ids), {"changed": 1})
        self.assertTrue(store.get(self.db, "late")["unread"])
        self.assertTrue(store.get(self.db, "moved")["unread"])
        self.assertFalse(store.get(self.db, "stays")["unread"])

    def test_empty_or_invalid_selection_never_updates_all(self):
        self.mail("pending")
        self.assertEqual(self.rpc("markRead"), {"changed": 0})
        self.assertEqual(self.rpc("markRead", ids=[]), {"changed": 0})
        for bad in (None, "pending", ["pending", None]):
            with self.assertRaises(store.Problem):
                self.rpc("markRead", ids=bad)
        self.assertTrue(store.get(self.db, "pending")["unread"])

    def test_large_selection_and_partial_exclusion(self):
        with self.db:
            self.db.executemany(
                "INSERT INTO messages(id,accountId,folder,unread,timestamp,attachments) "
                "VALUES(?,'a','inbox',1,?,'[]')", ((str(n), n) for n in range(1300)))
        self.db.setlimit(sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 16)
        ids = self.rpc("selectionIds", limit=100, offset=100)["ids"]
        self.assertEqual(len(ids), 1300)
        ids.remove("104")
        self.assertEqual(self.rpc("markRead", ids=ids), {"changed": 1299})
        self.assertEqual(self.rpc("selectionIds", unreadOnly=True)["ids"], ["104"])

    def test_failure_rolls_back_entire_selection(self):
        self.mail("one")
        self.mail("two")
        self.db.execute("""CREATE TEMP TRIGGER fail_second BEFORE UPDATE ON messages
                           WHEN old.id='two' BEGIN SELECT RAISE(ABORT,'test rollback'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.rpc("markRead", ids=["one", "two"])
        self.assertEqual(self.rpc("state")["unread"], 2)
