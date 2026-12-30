# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Local flag edits, incoming updates and migration use only temporary SQLite files."""
import os
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))
import store


class FlagStoreTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=tmp))
        self.db = self.enterContext(closing(store.connect()))
        for aid in ("a", "b", "pop"):
            store.save_account(self.db, {"id":aid, "protocol":"pop3" if aid == "pop" else "imap"})

    def add(self, mid, remote="imap:19:7", aid="a", folder="inbox", **kwargs):
        store.insert(self.db, aid, folder, dict({"remoteId":remote, "unread":True}, **kwargs), mid)

    def jobs(self, aid="a"):
        return {job[:4] for job in store.flag_jobs(self.db, aid)}

    def flags(self, mid):
        m = store.get(self.db, mid)
        return m["unread"], m["starred"]

    def legacy(self, aid="a"):
        a = next(a for a in store.accounts(self.db) if a["id"] == aid)
        return a.get("legacyFlags", 0)

    def upgrade(self):
        self.db.executescript("DROP TABLE legacy_flags; DROP TABLE flag_queue; PRAGMA user_version=2;")
        self.db.close()
        self.db = self.enterContext(closing(store.connect()))
        self.assertEqual(self.db.execute("PRAGMA user_version").fetchone()[0], 4)

    def test_only_actual_changes_are_queued_and_survive_restart(self):
        self.add("one")
        self.assertEqual(store.update(self.db, dict(id="one", unread=True, folder="archive")), {})
        self.assertEqual(self.jobs(), set())
        self.assertEqual(store.update(self.db, dict(id="one", unread=False, starred=True)),
                         {"syncAccounts":["a"]})
        before = store.flag_jobs(self.db, "a")
        self.assertEqual(self.jobs(), {("one","imap:19:7","unread",False),
                                      ("one","imap:19:7","starred",True)})
        self.assertEqual(store.update(self.db, dict(id="one", unread=False, starred=True)), {})
        self.db.close()
        self.db = self.enterContext(closing(store.connect()))
        self.assertEqual(store.flag_jobs(self.db, "a"), before)
        self.assertEqual(self.flags("one"), (False, True))
        self.assertEqual(store.ack_flags(self.db, before), 2)
        self.assertEqual(self.jobs(), set())

    def test_newer_edit_survives_old_ack_even_if_value_repeated(self):
        self.add("one")
        store.update(self.db, dict(id="one", starred=True, unread=False))
        old = store.flag_jobs(self.db, "a")
        with closing(store.connect()) as other:
            store.update(other, dict(id="one", starred=False))
            store.update(other, dict(id="one", starred=True))
        self.assertEqual(store.ack_flags(self.db, old), 1)
        self.assertEqual(self.jobs(), {("one","imap:19:7","starred",True)})
        self.assertEqual(store.apply_flags(self.db, "a", {"imap:19:7":(True,False)}), 1)
        self.assertEqual(self.flags("one"), (True, True))
        self.assertEqual(store.ack_flags(self.db, old), 0)
        store.ack_flags(self.db, store.flag_jobs(self.db, "a"))
        store.apply_flags(self.db, "a", {"imap:19:7":(None,False)})
        self.assertEqual(self.flags("one"), (True,False))
        self.assertEqual(self.jobs(), set())

    def test_mixed_bulk_scoped_to_edited_messages(self):
        self.add("one")
        self.add("two", aid="b")
        self.add("three", "pop3:uid", aid="pop")
        self.add("other", "imap:19:8", folder="archive")
        self.add("seen", "imap:19:9", unread=False)
        ids = ["three","two","one","seen","other","one"]
        self.assertEqual(store.mark_read(self.db, dict(ids=ids)), {"changed":3, "syncAccounts":["a","b"]})
        self.assertEqual(self.jobs("a"), {("one","imap:19:7","unread",False)})
        self.assertEqual(self.jobs("b"), {("two","imap:19:7","unread",False)})
        self.assertEqual(self.jobs("pop"), set())
        self.assertEqual(store.mark_read(self.db, dict(ids=ids)), {"changed":0})
        self.assertEqual(self.flags("other"), (True, False))

    def test_bad_ids_unrelated_folders_and_pop_stay_local(self):
        for i, remote in enumerate((None, "imap:0:1", "imap:19:0", "imap:1:4294967296",
                                   "imap:4294967296:1", "imap:19:1,2", "imap:19:-1", "pop3:7")):
            self.add(f"bad{i}", remote)
            store.update(self.db, dict(id=f"bad{i}", starred=True))
        self.add("draft", folder="drafts")
        self.add("sent", "imap:19:8", folder="sent")
        self.add("pop", aid="pop")
        for mid in ("draft", "sent", "pop"):
            self.assertEqual(store.update(self.db, dict(id=mid, unread=False, starred=True)), {})
        for aid in ("a", "pop"):
            self.assertEqual(self.jobs(aid), set())
            self.assertEqual(store.apply_flags(self.db, aid, {"imap:19:7":(True,False)}), 0)
        self.assertEqual(self.flags("pop"), (False,True))

    def test_incoming_updates_by_account_and_uid_without_feedback(self):
        self.add("one", folder="trash")
        self.add("two", aid="b")
        self.add("old", "imap:18:7")
        flags = {"imap:19:7": (False,True), "imap:18:7": (None,None)}
        self.assertEqual(store.apply_flags(self.db, "a", flags), 2)
        self.assertEqual(self.flags("one"), (False,True))
        self.assertEqual(self.flags("two"), (True,False))
        self.assertEqual(self.flags("old"), (True,False))
        self.assertEqual(self.jobs(), set())
        count = self.db.total_changes
        self.assertEqual(store.apply_flags(self.db, "a", flags), 0)
        self.assertEqual(self.db.total_changes, count)

    def test_queue_failure_rolls_back_local_changes_and_prior_jobs(self):
        self.add("one")
        self.add("two", "imap:19:8")
        self.db.execute("""CREATE TEMP TRIGGER fail_queue BEFORE INSERT ON flag_queue
                           WHEN new.mid='two' BEGIN SELECT RAISE(ABORT,'test rollback'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            store.mark_read(self.db, dict(ids=["one","two"]))
        self.assertEqual(self.jobs(), set())
        self.assertEqual(store.state(self.db)["unread"], 2)
        with self.assertRaises(sqlite3.IntegrityError):
            store.update(self.db, dict(id="two", starred=True))
        self.assertEqual(self.flags("two"), (True,False))

    def test_upgrade_keeps_old_marks_then_releases_matching_flags(self):
        self.add("one", unread=False, starred=True)
        self.add("two", "imap:19:8", unread=True, starred=False)
        self.add("pop", "pop3:uid", aid="pop", unread=False, starred=True)
        self.upgrade()
        self.assertEqual(self.legacy(), 2)
        self.assertEqual(self.legacy("pop"), 0)
        self.assertEqual(self.jobs(), set())
        store.apply_flags(self.db, "a", {"imap:19:7": (True,False), "imap:19:8": (False,True)})
        self.assertEqual(self.flags("one"), (False, True))
        self.assertEqual(self.flags("two"), (False, True))
        store.apply_flags(self.db, "a", {"imap:19:7": (False,None)})
        self.assertEqual(self.legacy(), 1)
        store.apply_flags(self.db, "a", {"imap:19:7": (True,False)})
        self.assertEqual(self.flags("one"), (True,True))
        self.assertEqual(self.jobs(), set())
        store.update(self.db, dict(id="one",starred=False))
        self.assertEqual(self.legacy(), 0)
        self.assertEqual(self.jobs(), {("one","imap:19:7","starred",False)})

    def test_merge_per_account_and_cascade_on_delete(self):
        self.add("one", unread=False, starred=True)
        self.add("two", aid="b", unread=False, starred=True)
        self.upgrade()
        self.assertEqual(store.merge_legacy(self.db,"a"), {"changed":2, "syncAccounts":["a"]})
        self.assertEqual(store.merge_legacy(self.db,"a"), {"changed":0, "syncAccounts":[]})
        self.assertEqual(self.jobs(), {("one","imap:19:7","unread",False),
                                      ("one","imap:19:7","starred",True)})
        self.assertEqual(self.legacy(), 0)
        self.assertEqual(self.legacy("b"), 2)
        self.assertEqual(self.jobs("b"), set())
        with self.db:
            self.db.execute("DELETE FROM accounts")
        for table in ("flag_queue", "legacy_flags"):
            self.assertEqual(self.db.execute("SELECT count(*) FROM "+table).fetchone()[0], 0)
