# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise IMAP UID flag commands against isolated, scripted local sockets."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, nullcontext
from pathlib import Path
import socket
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'worker'))
import transport as t


SELECT = (b'SELECT INBOX', b'* OK [UIDVALIDITY 19] ids\r\n'
          b'* OK [PERMANENTFLAGS (\\Seen \\Flagged \\Deleted \\*)] allowed\r\n'
          b'% OK [READ-WRITE] selected\r\n')


class FlagWireTests(unittest.TestCase):
    @contextmanager
    def session(self, *steps):
        client, server = socket.socketpair()
        client.settimeout(3)
        server.settimeout(3)

        def serve():
            with server, server.makefile('rb') as stream:
                server.sendall(b'* PREAUTH test mailbox\r\n')
                for command, response in (
                    (b'CAPABILITY', b'* CAPABILITY IMAP4rev1\r\n% OK done\r\n'),
                    (b'EXAMINE INBOX', b'* OK [UIDVALIDITY 19] ids\r\n% OK [READ-ONLY] selected\r\n'),
                    *steps,
                ):
                    tag, _, actual = stream.readline().rstrip(b'\r\n').partition(b' ')
                    self.assertEqual(actual, command)
                    server.sendall(response.replace(b'%', tag))
                self.assertEqual(stream.readline(), b'')  # Especially no CLOSE or EXPUNGE.

        with client, ThreadPoolExecutor(1) as pool, patch.object(t.dial, 'connect', return_value=client):
            future = pool.submit(serve)
            c = t._Imap('mail.example.test', timeout=3)
            try:
                t._open_inbox(c)
                yield c
            finally:
                c.shutdown()
                future.result(timeout=4)

    def test_only_targeted_flags_and_stable_uids(self):
        ok = b'% OK stored\r\n'
        with self.session(
                SELECT,
                (b'UID STORE 5,10 +FLAGS.SILENT (\\Seen)', ok),
                (b'UID STORE 10 -FLAGS.SILENT (\\Seen)', ok),
                (b'UID STORE 5 +FLAGS.SILENT (\\Flagged)', ok),
                (b'UID STORE 10 -FLAGS.SILENT (\\Flagged)', ok),
                (b'UID FETCH 5,10,12 (UID FLAGS)',
                 b'* 1 FETCH (FLAGS (\\Seen))\r\n'
                 b'* 2 FETCH (UID 333 FLAGS (\\Seen))\r\n'
                 b'* 3 FETCH (UID 10 FLAGS (\\Deleted custom))\r\n'
                 b'* 4 FETCH (FLAGS (\\SEEN \\Flagged \\Answered custom) UID 5)\r\n% OK done\r\n'),
        ) as c:
            validity = t._validity(c)
            t.flag_writer(c, validity)
            t.write_flags(c, validity, [5, 10, 5], 'unread', False)
            t.write_flags(c, validity, [10], 'unread', True)
            t.write_flags(c, validity, [5], 'starred', True)
            t.write_flags(c, validity, [10], 'starred', False)
            c.untagged_responses['FETCH'] = [b'8 (UID 12 FLAGS (\\Seen))']
            self.assertEqual(t.fetch_flags(c, validity, [5, 10, 12]),
                             {5: (False, True), 10: (True, False)})

    def test_readback_does_not_require_writable_selection(self):
        with self.session((b'UID FETCH 4 (UID FLAGS)',
                           b'* 1 FETCH (UID 4 FLAGS ())\r\n% OK done\r\n')) as c:
            self.assertEqual(t.fetch_flags(c, 19, [4]), {4: (True, False)})
            self.assertTrue(c.is_readonly)

    def test_original_literal_in_readonly_session(self):
        raw = b"Subject: demo\r\n\r\nBody\r\n"
        size = str(len(raw)).encode()
        with self.session((b'UID FETCH 4 (UID RFC822.SIZE BODY.PEEK[])',
                           b'* 1 FETCH (UID 4 RFC822.SIZE ' + size + b' BODY[] {' +
                           size + b'}\r\n' + raw + b')\r\n% OK done\r\n')) as c:
            with patch.object(t, '_incoming', return_value=nullcontext(c)):
                self.assertEqual(t.original_message({'protocol':'imap'}, 'imap:19:4'), raw)
            self.assertTrue(c.is_readonly)

    def test_no_store_when_selection_unusable(self):
        for response in [
            b'* OK [UIDVALIDITY 20] changed\r\n% OK [READ-WRITE] selected\r\n',
            b'% OK [READ-WRITE] no validity\r\n',
            b'* OK [UIDVALIDITY 19] ids\r\n% OK [READ-ONLY] selected\r\n',
            b'* OK [UIDVALIDITY 19] ids\r\n* OK [UIDNOTSTICKY] volatile\r\n% OK done\r\n',
            b'* OK [UIDVALIDITY 19] ids\r\n* OK [PERMANENTFLAGS (\\Seen \\*)] allowed\r\n% OK done\r\n',
            b'% NO [NOPERM] private@example.test\r\n',
            b'% BAD [ALERT] private@example.test\r\n',
        ]:
            with self.subTest(response=response), self.session((b'SELECT INBOX', response)) as c:
                with self.assertRaises(t._MailError) as issue:
                    t.write_flags(c, 19, [7], 'starred', True)
                self.assertNotIn('private@example.test', str(issue.exception))

    def test_stale_validity_or_bad_input_sends_no_commands(self):
        with self.session() as c:
            for args in [(18, [1], 'unread', False), (19, [], 'unread', True), (19, None, 'unread', True),
                         (19, [0], 'starred', True), (19, [2**32], 'unread', False),
                         (19, [True], 'unread', True), (19, ['1:*'], 'unread', True),
                         (19, range(1, 202), 'starred', False), (19, [1], 'deleted', True),
                         (19, [1], 'unread', 'false')]:
                with self.subTest(args=args), self.assertRaises(t._MailError):
                    t.write_flags(c, *args)
            with self.assertRaises(t._MailError):
                t.fetch_flags(c, 18, [1])

    def test_server_refusal_does_not_return_success(self):
        for status in (b'NO', b'BAD'):
            with self.subTest(status=status), self.session(
                    SELECT, (b'UID STORE 7 +FLAGS.SILENT (\\Flagged)',
                             b'% ' + status + b' private@example.test\r\n')) as c:
                with self.assertRaises(t._MailError) as issue:
                    t.write_flags(c, 19, [7], 'starred', True)
                self.assertNotIn('private@example.test', str(issue.exception))

    def test_changed_validity_and_invalid_flags_never_become_readback(self):
        for reply in [b'* 2 FETCH (UID 7 FLAGS NIL)\r\n% OK done\r\n',
                      b'* 2 FETCH (UID 7)\r\n% OK done\r\n',
                      b'* OK [UIDVALIDITY 20] reset\r\n* 2 FETCH (UID 7 FLAGS ())\r\n% OK done\r\n',
                      b'% NO private@example.test\r\n']:
            with self.subTest(reply=reply), self.session((b'UID FETCH 7 (UID FLAGS)', reply)) as c:
                with self.assertRaises(t._MailError):
                    t.fetch_flags(c, 19, [7])
