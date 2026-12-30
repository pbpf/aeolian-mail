# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""End-to-end flag reconciliation with a local IMAP peer and a temporary cache."""
from contextlib import closing
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))
import bridge
import flags
import monitor
import store
import test_flag_wire as wire
import transport


SCAN = (b'UID SEARCH ALL', b'* SEARCH 7\r\n% OK list\r\n')
READ = (b'UID STORE 7 +FLAGS.SILENT (\\Seen)', b'% OK applied\r\n')
FETCH = b'UID FETCH 7 (UID FLAGS)'
SEEN = (FETCH, b'* 1 FETCH (UID 7 FLAGS (\\Seen))\r\n% OK flags\r\n')
STAR = (FETCH, b'* 1 FETCH (UID 7 FLAGS (\\Flagged))\r\n% OK flags\r\n')


class FlagSyncTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=tmp))
        self.db = self.enterContext(closing(store.connect()))
        self.acc = {"id":"a", "protocol":"imap"}
        store.save_account(self.db, self.acc)
        store.health(self.db, "a", "已同步", synced=True)
        store.insert(self.db, "a", "inbox", dict(remoteId="imap:19:7", unread=True), "m")
        self.session = wire.FlagWireTests().session
        self.events = []

    def sync(self, c, only=True):
        return monitor.sync_batch(self.db, self.acc, lambda **e: self.events.append(e),
                                  session=c, flags_only=only)

    def edit(self, **changes):
        return bridge.dispatch(self.db, "update", dict(id="m", **changes))

    def jobs(self):
        return [(j[2], j[3]) for j in store.flag_jobs(self.db, "a")]

    def state(self, mid="m"):
        m = store.get(self.db, mid)
        return m["unread"], m["starred"]

    def test_refusal_then_restart_and_remote_changes_without_echo(self):
        self.assertEqual(self.edit(unread=False), {"syncAccounts":["a"]})
        with self.session(wire.SELECT, (READ[0], b'% NO denied\r\n'),
                          (b'UID SEARCH UID 7', b'* SEARCH 7\r\n% OK exists\r\n')) as c:
            self.sync(c)
        self.assertTrue(self.events[-1]["error"])
        self.db.close()
        self.db = self.enterContext(closing(store.connect()))
        self.assertEqual(self.jobs(), [("unread", False)])
        self.assertEqual(self.state(), (False, False))
        with self.session(wire.SELECT, READ, SEEN) as c:
            self.assertFalse(self.sync(c))
        self.assertEqual(self.jobs(), [])
        with self.session(SCAN, STAR, SCAN, SEEN) as c:
            c.untagged_responses['FETCH'] = [b'1 (FLAGS (\\Flagged))']
            self.assertTrue(transport._mailbox_changed(c))
            self.sync(c, only=False)
            self.assertEqual(self.state(), (True, True))
            self.assertFalse(transport._mailbox_changed(c))
            self.sync(c, only=False)
            self.assertEqual(self.state(), (False, False))
        self.assertEqual(self.jobs(), [])
        self.assertTrue(all(e["event"] == "status" for e in self.events))

    def test_partial_confirmation_only_retries_unconfirmed_uid(self):
        store.insert(self.db, "a", "inbox", dict(remoteId="imap:19:8", unread=True), "n")
        bridge.dispatch(self.db, "markRead", {"ids":["m","n"]})
        with self.session(wire.SELECT, (b'UID STORE 7,8 +FLAGS.SILENT (\\Seen)', READ[1]),
                          (b'UID FETCH 7,8 (UID FLAGS)', b'* 1 FETCH (UID 7 FLAGS (\\Seen))\r\n'
                           b'* 2 FETCH (UID 8 FLAGS (\\Flagged))\r\n% OK flags\r\n')) as c:
            self.sync(c)
        self.assertTrue(self.events[-1]["error"])
        self.assertEqual([j[0] for j in store.flag_jobs(self.db, "a")], ["n"])
        self.assertEqual(self.state("n"), (False, True))

    def test_changed_uidvalidity_and_vanished_message(self):
        store.insert(self.db, "a", "inbox", dict(remoteId="imap:18:7", unread=True), "old")
        bridge.dispatch(self.db, "update", dict(id="old", starred=True))
        with self.session() as c:
            self.sync(c)
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.state("old"), (True, True))
        self.assertEqual(self.state(), (True, False))
        self.edit(unread=False)
        with self.session(wire.SELECT, READ, (FETCH, b'% OK missing\r\n'),
                          (b'UID SEARCH UID 7', b'* SEARCH\r\n% OK gone\r\n')) as c:
            self.sync(c)
        self.assertEqual(self.jobs(), [])
        self.assertIn("仅保存在本机", self.events[-1]["text"])

    def test_newer_local_edit_during_store_wins(self):
        self.edit(unread=False)
        fetch = transport.fetch_flags
        def interleave(*args):
            actual = fetch(*args)
            with closing(store.connect()) as other:
                bridge.dispatch(other, "update", dict(id="m", unread=True))
            return actual
        with self.session(wire.SELECT, READ, SEEN) as c, patch.object(transport, "fetch_flags", interleave):
            self.sync(c)
        self.assertEqual(self.jobs(), [("unread", True)])
        self.assertEqual(self.state(), (True, False))
        with self.session(wire.SELECT, (b'UID STORE 7 -FLAGS.SILENT (\\Seen)', READ[1]), STAR) as c:
            self.sync(c)
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.state(), (True, True))

    def test_readonly_keeps_incoming_changes_and_preserves_unsent_flag(self):
        self.edit(unread=False)
        with self.session(SCAN, STAR, (b'SELECT INBOX', b'% NO read only\r\n'),
                          (b'EXAMINE INBOX', b'* OK [UIDVALIDITY 19] ids\r\n% OK [READ-ONLY] selected\r\n'),
                          SCAN, SEEN, wire.SELECT, READ, SEEN) as c:
            self.assertFalse(self.sync(c, only=False))
            self.assertEqual(self.jobs(), [("unread", False)])
            self.assertEqual(self.state(), (False, True))
            self.assertTrue(self.events[-1]["error"])
            self.assertTrue(c.is_readonly)
            self.assertFalse(self.sync(c, only=False))
        self.assertEqual(self.jobs(), [])
        self.assertEqual(self.state(), (False, False))
        self.assertFalse(self.events[-1]["error"])

    def test_rejected_bulk_retries_surviving_uid(self):
        store.insert(self.db, "a", "inbox", dict(remoteId="imap:19:8", unread=True), "n")
        bridge.dispatch(self.db, "markRead", {"ids":["m","n"]})
        with self.session(wire.SELECT, (b'UID STORE 7,8 +FLAGS.SILENT (\\Seen)', b'% NO gone\r\n'),
                          (b'UID SEARCH UID 7,8', b'* SEARCH 7\r\n% OK list\r\n'), READ, SEEN) as c:
            self.sync(c)
        self.assertEqual(self.jobs(), [])
        self.assertIn("仅保存在本机", self.events[-1]["text"])

    def test_bulk_writes_bounded_and_large_mailbox_refresh(self):
        ids = ["m"]
        for n in range(8,408):
            ids.append(store.insert(self.db, "a", "inbox", dict(remoteId=f"imap:19:{n}", unread=True)))
        self.assertEqual(bridge.dispatch(self.db, "markRead", {"ids":ids})["changed"], 401)
        def readback(c, validity, batch):
            return {n:(False, False) for n in batch}
        with self.session(wire.SELECT) as c, patch.object(transport, "write_flags") as write, \
                patch.object(transport, "fetch_flags", readback):
            self.sync(c)
        self.assertEqual([len(call.args[2]) for call in write.call_args_list], [200,200,1])
        self.assertTrue(all(call.args[3:] == ("unread",False) for call in write.call_args_list))
        self.assertEqual(self.jobs(), [])
        self.edit(starred=True)
        with self.session((b'UID SEARCH UNSEEN', b'* SEARCH 7 8\r\n% OK unseen\r\n'),
                          (b'UID SEARCH FLAGGED', b'* SEARCH 8\r\n% OK stars\r\n')) as c:
            c._mail_scan = (19, list(range(7,408)))
            flags.refresh(self.db, "a", c)
        self.assertEqual(self.jobs(), [("starred",True)])
        self.assertEqual(self.state(), (True, True))
        self.assertEqual(self.state(ids[1]), (True, True))
        self.assertEqual(self.state(ids[2]), (False, False))

    def test_manual_wake_has_priority(self):
        wake = monitor.Wake()
        wake.set(flags_only=True)
        self.assertTrue(wake.take_flags_only())
        self.assertFalse(wake.is_set())
        wake.set(flags_only=True)
        wake.set()
        wake.set(flags_only=True)
        self.assertFalse(wake.take_flags_only())
        self.assertFalse(wake.is_set())
