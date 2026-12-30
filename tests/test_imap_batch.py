# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise a multi-message FETCH using imaplib-style literal responses."""
import base64
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'worker'))
import transport as t


PLAIN = b'("TEXT" "PLAIN" NIL NIL NIL "7BIT" 20 1)'
ALT = (b'(("TEXT" "HTML" NIL NIL NIL "7BIT" 10 1)'
       b'("TEXT" "PLAIN" NIL NIL NIL "BASE64" 20 1)'
       b'("APPLICATION" "PDF" NIL NIL NIL "BASE64" 4 NIL '
       b'("ATTACHMENT" ("FILENAME" "report.pdf"))) "MIXED")')


class Mailbox:
    def __init__(self, trees, problem=None):
        self.trees = trees
        self.problem = problem
        self.peeks = []

    def response(self, key):
        return key, [b'19' if key == 'UIDVALIDITY' else None]

    def uid(self, method, ids, items):
        if method == 'SEARCH':
            return 'OK', [b' '.join(str(n).encode() for n in self.trees)]
        assert method == 'FETCH'
        uids = list(map(int, ids.split(',')))
        headers = 'BODYSTRUCTURE' in items
        if not headers:
            self.peeks.append((uids, items))
            if len(uids) > 1:
                if self.problem == 'reject':
                    return 'NO', [b'unsupported']
                if self.problem == 'missing':
                    uids = uids[:-1]
                if self.problem == 'abort':
                    raise t.imaplib.IMAP4.abort('lost connection')
        data = []
        for uid in sorted(uids):  # deliberately return the opposite order
            prefix = b'%d (UID %d ' % (uid, uid)
            if headers:
                prefix += b'FLAGS (\\Seen) RFC822.SIZE 320 BODYSTRUCTURE ' + self.trees[uid]
                prefix += b' BODY[HEADER]'
                literal = b'Subject: Mail %d\r\n\r\n' % uid
            else:
                literal = b'Message %d' % uid
                if self.trees[uid] == ALT:
                    assert items == '(UID BODY.PEEK[2])'
                    prefix += b'BODY[2]'
                    literal = base64.b64encode(literal)
                else:
                    assert items.startswith('(UID BODY.PEEK[1]')
                    prefix += b'BODY[1]'
            data.extend([(prefix + b' {%d}' % len(literal), literal), b')'])
        return 'OK', data


class BatchTests(unittest.TestCase):
    def receive(self, mailbox, count):
        messages = []
        more = t._imap_receive(mailbox, set(), messages.append, count)
        self.assertEqual(more, len(mailbox.trees) > count)
        expected = sorted(mailbox.trees, reverse=True)[:count]
        self.assertEqual([m['subject'] for m in messages], [f'Mail {n}' for n in expected])
        self.assertTrue(all(not m['unread'] for m in messages))
        return messages

    def test_order_and_request_count(self):
        mailbox = Mailbox(dict.fromkeys(range(1, 28), PLAIN))
        messages = self.receive(mailbox, 25)
        self.assertEqual([m['body'] for m in messages], [f'Message {n}' for n in range(27, 2, -1)])
        self.assertEqual([len(ids) for ids, _ in mailbox.peeks], [12, 12, 1])

    def test_preferred_section_and_attachment(self):
        mailbox = Mailbox({1: PLAIN, 2: ALT, 3: PLAIN, 4: ALT})
        messages = self.receive(mailbox, 4)
        self.assertEqual([ids for ids, _ in mailbox.peeks], [[4, 2], [3, 1]])
        self.assertEqual([m['body'] for m in messages], [f'Message {n}' for n in range(4, 0, -1)])
        self.assertEqual(messages[0]['attachments'], [{'name': 'report.pdf', 'size': 3}])

    def test_missing_or_rejected_group(self):
        for problem, retries in [('reject', [[2], [1]]), ('missing', [[1]])]:
            with self.subTest(problem=problem):
                mailbox = Mailbox({1: PLAIN, 2: PLAIN}, problem)
                messages = self.receive(mailbox, 2)
                self.assertEqual([m['body'] for m in messages], ['Message 2', 'Message 1'])
                self.assertEqual([ids for ids, _ in mailbox.peeks], [[2, 1], *retries])
        with self.assertRaises(t.imaplib.IMAP4.abort):
            self.receive(Mailbox({1: PLAIN, 2: PLAIN}, 'abort'), 2)

    def test_large_body_keeps_partial_fetch(self):
        large = PLAIN.replace(b'20 1', b'8000000 1')
        mailbox = Mailbox({1: large, 2: PLAIN, 3: PLAIN})
        messages = self.receive(mailbox, 3)
        self.assertEqual(mailbox.peeks, [([3, 2], '(UID BODY.PEEK[1])'),
                                        ([1], f'(UID BODY.PEEK[1]<0.{t.MAX_TEXT_WIRE}>)')])
        self.assertIn('已截断', messages[-1]['body'])
