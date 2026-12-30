# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline compatibility tests against temporary XDG data directories."""
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"worker"))
import store


class LegacyDatabaseTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        env = patch.dict(os.environ, XDG_DATA_HOME=tmp.name)
        env.start()
        self.addCleanup(env.stop)
        self.legacy = Path(tmp.name)/"qingyou"
        self.current = Path(tmp.name)/"aeolian"

    def test_fresh_profile(self):
        self.legacy.mkdir()
        self.assertEqual(store.root(), self.current)
        with closing(store.connect()) as db:
            self.assertEqual(store.accounts(db), [])
        self.assertTrue((self.current/"mail.sqlite3").is_file())
        self.assertFalse((self.legacy/"mail.sqlite3").exists())

    def test_legacy_database_with_live_wal(self):
        self.current.mkdir()
        spec = dict(id="abc", name="Demo", email="demo@example.test")
        with patch.object(store, "root", return_value=self.legacy):
            parent = store.connect()
        self.addCleanup(parent.close)
        with parent:
            store.save_account(parent, spec)
            mid = store.insert(parent, "abc", "inbox", dict(remoteId="pop3:UID42", unread=True))
            draft = store.put_outgoing(parent, spec, dict(body="未发送的草稿"))
            store.save_settings(parent, {"notify":False})
            self.assertTrue((self.legacy/"mail.sqlite3-wal").exists())
        self.assertEqual(store.root(), self.legacy)
        with closing(store.connect()) as db:
            self.assertEqual(store.account(db, "abc"), spec)
            self.assertIn("pop3:UID42", store.known(db,"abc"))
            self.assertTrue(store.get(db, mid)["unread"])
            self.assertEqual(store.get(db, draft)["body"], "未发送的草稿")
            self.assertFalse(store.settings(db)["notify"])
        self.assertFalse((self.current/"mail.sqlite3").exists())

    def test_new_store_wins_without_merging(self):
        for path, aid in ((self.legacy, "old"), (self.current, "new")):
            with patch.object(store, "root", return_value=path), closing(store.connect()) as db:
                store.save_account(db, {"id":aid})
        original = (self.legacy/"mail.sqlite3").read_bytes()
        with closing(store.connect()) as db:
            self.assertEqual([a["id"] for a in store.accounts(db)], ["new"])
        self.assertEqual((self.legacy/"mail.sqlite3").read_bytes(), original)

    def test_upgrade_unread_counts_without_losing_cached_messages(self):
        with closing(store.connect()) as db:
            store.save_account(db, {"id":"a"})
            mid = store.insert(db, "a", "inbox", {"unread":True, "body":"test"})
            db.executescript("DROP INDEX unread_inbox; PRAGMA user_version=1;")
        with closing(store.connect()) as db:
            self.assertEqual(db.execute("PRAGMA user_version").fetchone()[0], 3)
            self.assertEqual(store.state(db)["unread"], 1)
            self.assertEqual(store.get(db, mid)["body"], "test")
            store.update(db, {"id":mid, "unread":False})
            self.assertEqual(store.state(db)["unread"], 0)
