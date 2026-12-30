# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline mail server tests. No account, network or persistent certificate."""
import contextlib
import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'worker'))
import transport as t


ACCOUNT = dict(host='mail.example.test', port=993, security='tls', protocol='imap',
               smtpHost='mail.example.test', smtpPort=587, smtpSecurity='starttls',
               username='test@example.test', password='offline', email='test@example.test',
               name='林夏')
HEADER = (b'From: =?utf-8?b?5p6X5aSP?= <test@example.test>\r\n'
          b'Cc: editor@example.test\r\nTo: team@example.test\r\n'
          b'Message-ID: <42@example.test>\r\nSubject: Revised proof\r\n'
          b'Date: Fri, 21 Nov 1997 09:55:06 -0600\r\n\r\n')


class ContentTests(unittest.TestCase):
    def test_inbox_rejections_keep_server_text_private(self):
        from unittest.mock import Mock
        c = Mock()
        for code, label in [(b'NOPERM', '权限'), (b'NONEXISTENT', '找不到'),
                            (b'UNAVAILABLE', '稍后重试'), (b'ALERT', 'EXAMINE')]:
            with self.subTest(code=code):
                c.select.return_value = ('NO', [b'[' + code + b'] secret@example.test'])
                with self.assertRaisesRegex(t._MailError, label) as failure:
                    t._open_inbox(c)
                self.assertNotIn('secret', t.error_text(failure.exception))
                c.select.assert_called_with('INBOX', readonly=True)

    def test_id_disconnect_aborts_without_opening_inbox(self):
        from unittest.mock import Mock
        c = Mock(capabilities=('IMAP4REV1', 'ID'), untagged_responses={})
        c.xatom.side_effect = t.imaplib.IMAP4.abort('lost connection')
        with self.assertRaises(t.imaplib.IMAP4.abort):
            t._identify_imap(c, {})
        c.select.assert_not_called()

    def test_pop3_large_inbox_and_legacy_uidl(self):
        from unittest.mock import Mock
        c = Mock()
        c.uidl.side_effect = [t.poplib.error_proto('-ERR'), (b'+OK',[],0)]
        t._probe_pop(c)
        self.assertEqual(c.uidl.call_count, 2)
        c.list.return_value = b'+OK 12345 5678'
        self.assertEqual(t._pop_sizes(c, [(12345,'new')], 12345), {12345:5678})
        c.list.assert_called_once_with(12345)

    def test_unknown_smtp_delivery_never_retried(self):
        with patch.object(t, '_smtp') as smtp:
            client = smtp.return_value.__enter__.return_value
            client.send_message.side_effect = t.smtplib.SMTPServerDisconnected('secret')
            with self.assertRaisesRegex(t._MailError, '投递结果未知'):
                t.send(ACCOUNT, dict(recipients='editor@example.test', subject='test'))
            client.send_message.assert_called_once()
            smtp.assert_called_once()

    def test_smtp_quit_timeout_preserves_acceptance(self):
        with patch.object(t, '_Smtp') as constructor:
            c = constructor.return_value
            c.send_message.return_value = {}
            c.quit.side_effect = TimeoutError
            events = []
            mid = t.send(ACCOUNT, dict(recipients='editor@example.test'), progress=events.append)
            self.assertIn('@example.test>', mid)
            c.sock.settimeout.assert_called_once_with(.5)
            c.close.assert_called_once()
            c.send_message.assert_called_once()
            self.assertIn('正在提交邮件…', events)

    def test_parallel_failures_include_safe_labels_only(self):
        with patch.object(t, '_pop', side_effect=socket.gaierror('secret')), \
                patch.object(t, '_smtp', side_effect=t.smtplib.SMTPAuthenticationError(535,b'secret')):
            with self.assertRaises(t._MailError) as error:
                t.check(dict(ACCOUNT, protocol='pop3'))
            self.assertIn('POP3', str(error.exception))
            self.assertIn('SMTP', str(error.exception))
            self.assertNotIn('secret', str(error.exception))

    def test_utf8_and_link_text(self):
        msg = ('From: 林夏 <l@example.test>\r\nSubject: 山海\r\n'
               'Content-Type: text/html; charset=UTF-8\r\n\r\n'
               '<a href="https://example.test/open">查看</a><a href="file:///bad">忽略</a>')
        parsed = t._mime(msg.encode(), 'pop3:demo')
        self.assertEqual(parsed['sender'], '林夏')
        self.assertEqual(parsed['subject'], '山海')
        self.assertIn('https://example.test/open', parsed['body'])
        self.assertNotIn('file:', parsed['body'])

    def test_mime_structure(self):
        message = EmailMessage(policy=policy.SMTP)
        message['Subject'] = '稿件'
        message.set_content('纯文本')
        message.add_alternative('<b>备用</b>', subtype='html')
        message.add_attachment(b'\x00abc', maintype='application',
                               subtype='pdf', filename='../../附件.pdf')
        raw = message.as_bytes()
        item = t._mime(raw, 'pop3:demo')
        self.assertEqual(item['subject'], '稿件')
        self.assertEqual(item['body'], '纯文本')
        self.assertEqual(item['attachments'], [{'name': '附件.pdf', 'size': 4}])
        self.assertEqual(t._mime(raw, 'pop3:demo', index=0), b'\x00abc')
        with self.assertRaises(t._MailError):
            t._mime(raw, 'pop3:demo', index=1)

    def test_html_only(self):
        raw = (b'Content-Type: text/html; charset=gb2312\r\n\r\n' +
               '<head><style>hide</style></head><script>hide</script>'
               '<div>你好 &amp; 谢谢<img src="https://example.test/"></div>'.encode('gbk'))
        self.assertEqual(t._mime(raw, '1')['body'], '你好 & 谢谢')

    def test_html_reply_preserves_lines_and_quote_level_in_cache(self):
        msg = EmailMessage(policy=policy.SMTP)
        msg.set_content('<div>已确认。<br/><br>谢谢！</div>\n'
                        '<blockquote><div>前一封邮件</div><blockquote>较早的回复</blockquote>'
                        '<div>前一封邮件结尾</div></blockquote><div>本次补充：</div>'
                        '<script>hidden()</script><img src="https://example.test/pixel">',
                        subtype='html', cte='quoted-printable')
        self.assertEqual(t._mime(msg.as_bytes(), 'pop3:test')['body'],
                         '已确认。\n\n谢谢！\n> 前一封邮件\n>> 较早的回复\n> 前一封邮件结尾\n本次补充：')

    def test_validation_and_redaction(self):
        with self.assertRaises(t._MailError):
            t.send(ACCOUNT, {'recipients': 'a@example.test\nBcc: b@example.test'})
        with self.assertRaises(t._MailError):
            t.send(ACCOUNT, {'recipients': 'a@example.test', 'subject': 'a\nBcc: x'})
        with self.assertRaises(t._MailError):
            t.receive(dict(ACCOUNT, security='plaintext'), set(), None)
        for exc in [t.imaplib.IMAP4.error('secret'), t.poplib.error_proto('secret'),
                    t.smtplib.SMTPAuthenticationError(535, b'secret'), ValueError('secret')]:
            self.assertNotIn('secret', t.error_text(exc))

    def test_oversized_messages(self):
        from unittest.mock import Mock
        client = Mock()
        client.uidl.return_value = (b'+OK', [b'1 small', b'2 big'], 1)
        client.list.return_value = (b'+OK', [b'1 9', b'2 98765432'], 1)
        client.top.return_value = client.retr.return_value = (b'+OK', [b'Subject: Cover', b'', b'OK'], 1)
        rows = []
        t._pop_receive(client, set(), rows.append, 10)
        self.assertEqual(len(rows), 2)
        self.assertIn('32 MiB', rows[0]['body'])
        self.assertEqual(rows[1]['body'], 'OK')
        client.retr.assert_called_once_with(1)
        m = t._imap_message(client, 1, 'imap:2:1',
                            {b'RFC822.SIZE': b'98765432', b'BODY[HEADER]': HEADER})
        self.assertIn('32 MiB', m['body'])


@unittest.skipUnless(shutil.which('openssl'), 'requires OpenSSL to generate a temporary test certificate')
class ServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        cls.cert = root / 'ca.pem'
        key = root / 'key.pem'
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                        '-days', '1', '-subj', '/CN=mail.example.test',
                        '-addext', 'subjectAltName=DNS:mail.example.test',
                        '-keyout', str(key), '-out', str(cls.cert)],
                       check=True, capture_output=True, timeout=12)
        cls.ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        cls.ctx.load_cert_chain(str(cls.cert), str(key))

    @contextlib.contextmanager
    def server(self, handler, *, starttls=False):
        a, b = socket.socketpair()
        a.settimeout(4)
        b.settimeout(4)

        def run():
            with b:
                if starttls:
                    handler(b)
                else:
                    with self.ctx.wrap_socket(b, server_side=True) as tls:
                        handler(tls)

        with a, ThreadPoolExecutor(1) as pool, \
                patch.dict(os.environ, SSL_CERT_FILE=str(self.cert)), \
                patch('socket.getfqdn', side_effect=AssertionError('Unexpected local DNS lookup')), \
                patch('dial.connect', return_value=a):
            future = pool.submit(run)
            yield a
            future.result(timeout=6)

    def imap_server(self, sock, *, idle=False, greeting=True, advertise_id=None,
                    reject_id=False, unsafe_login=False):
        logged_in = identified = examined = False
        if greeting:
            sock.sendall(b'* OK IMAP4rev1 ready\r\n')
        with sock.makefile('rb') as stream:
            while line := stream.readline():
                tag, cmd = line.strip().split(b' ', 1)
                if cmd == b'CAPABILITY':
                    extra = b' ID' if advertise_id == 'initial' else b''
                    sock.sendall(b'* CAPABILITY IMAP4rev1 IDLE' + extra + b'\r\n')
                elif cmd.startswith(b'LOGIN '):
                    self.assertFalse(logged_in)
                    logged_in = True
                    if advertise_id == 'login':
                        sock.sendall(tag + b' OK [CAPABILITY IMAP4rev1 IDLE ID] logged in\r\n')
                        continue
                elif cmd.startswith(b'ID '):
                    self.assertTrue(logged_in and advertise_id)
                    self.assertFalse(identified or examined)
                    self.assertNotIn(b'@', cmd)
                    self.assertNotIn(ACCOUNT['password'].encode(), cmd)
                    self.assertNotIn(ACCOUNT['name'].encode(), cmd)
                    fields = re.findall(rb'"([^"]+)" "([^"]+)"', cmd)
                    self.assertEqual(len(fields), 3)
                    self.assertEqual(set(dict(fields)), {b'name', b'version', b'vendor'})
                    self.assertEqual(dict(fields)[b'name'], b'Aeolian')
                    self.assertEqual(dict(fields)[b'version'], b'0.1.10')
                    identified = True
                    if reject_id:
                        sock.sendall(tag + b' BAD unsupported extension\r\n')
                        continue
                    sock.sendall(b'* ID ("name" "test server")\r\n')
                elif cmd == b'EXAMINE INBOX':
                    self.assertTrue(logged_in)
                    self.assertEqual(identified, bool(advertise_id))
                    self.assertFalse(examined)
                    examined = True
                    if unsafe_login:
                        sock.sendall(tag + b' NO EXAMINE Unsafe Login. Contact private@example.test. secret\r\n')
                        continue
                    sock.sendall(b'* 3 EXISTS\r\n* OK [UIDVALIDITY 19] IDs valid\r\n')
                elif cmd == b'IDLE':
                    sock.sendall(b'+ idling\r\n' + (b'* 4 EXISTS\r\n' if idle else b''))
                    self.assertEqual(stream.readline(), b'DONE\r\n')
                elif cmd == b'UID SEARCH ALL':
                    sock.sendall(b'* SEARCH 6 7 9\r\n')
                elif cmd.startswith(b'UID FETCH 9 ') and b'BODYSTRUCTURE' in cmd:
                    structure = (b'(("TEXT" "PLAIN" ("CHARSET" "UTF-8") NIL NIL "BASE64" 8 1)'
                                 b'("APPLICATION" "PDF" NIL NIL NIL "BASE64" 4 NIL '
                                 b'("ATTACHMENT" ("FILENAME" {7}\r\nabc.pdf))) "MIXED")')
                    sock.sendall(b'* 3 FETCH (UID 9 FLAGS (\\Seen \\Flagged) RFC822.SIZE 450 '
                                 b'BODYSTRUCTURE ' + structure + b' BODY[HEADER] {'
                                 + str(len(HEADER)).encode() + b'}\r\n' + HEADER + b')\r\n')
                elif cmd == b'UID FETCH 9 (UID BODY.PEEK[1])':
                    sock.sendall(b'* 3 FETCH (UID 9 BODY[1] {8}\r\n5L2g5aW9)\r\n')
                elif cmd == b'UID FETCH 9 (UID BODY.PEEK[2])':
                    sock.sendall(b'* 3 FETCH (UID 9 BODY[2] {4}\r\nYWJj)\r\n')
                elif cmd == b'LOGOUT':
                    sock.sendall(b'* BYE goodbye\r\n' + tag + b' OK logout\r\n')
                    return
                else:
                    self.fail(f'unexpected IMAP command {cmd!r}')
                sock.sendall(tag + b' OK done\r\n')

    def test_imap_identifies_after_authentication(self):
        rows = []
        with self.server(lambda s: self.imap_server(s, advertise_id='initial')):
            t.receive(ACCOUNT, set(), rows.append, limit=1)
        self.assertEqual(rows[0]['body'], '你好')
        with self.server(lambda s: self.imap_server(s, advertise_id='login')):
            self.assertEqual(t.attachment(ACCOUNT, rows[0]['remoteId'], 0), b'abc')

    def test_imap_optional_id_bad_still_examines_readonly(self):
        with self.server(lambda s: self.imap_server(s, advertise_id='initial', reject_id=True)):
            with t.imap_session(ACCOUNT) as c:
                self.assertTrue(c.is_readonly)
                self.assertEqual(t._validity(c), 19)

    def test_imap_unsafe_login_is_sanitized(self):
        with self.server(lambda s: self.imap_server(s, advertise_id='initial', unsafe_login=True)):
            with self.assertRaises(t._MailError) as result:
                t.receive(ACCOUNT, set(), self.fail)
        message = t.error_text(result.exception)
        self.assertIn('Unsafe Login', message)
        self.assertNotIn('private@example.test', message)
        self.assertNotIn('secret', message)

    def test_imap_check_reports_separate_login_and_open_results(self):
        for refused in (True, False):
            timings = {}
            with self.subTest(refused=refused), self.server(
                    lambda s: self.imap_server(s, advertise_id='initial', unsafe_login=refused)
                    ) as incoming, self.server(self.smtp_server, starttls=True) as outgoing, \
                    patch('dial.connect', side_effect=lambda h,p,*a,**kw: {993:incoming,587:outgoing}[p]):
                if refused:
                    with self.assertRaisesRegex(t._MailError, 'Unsafe Login'):
                        t.check(ACCOUNT, timings=timings)
                else:
                    t.check(ACCOUNT, timings=timings)
                self.assertTrue({'auth', 'id', 'open'} <= timings['IMAP'].keys())
                summary = t.timing_text(timings)
                self.assertIn('IMAP  未通过' if refused else 'IMAP  通过', summary)
                self.assertIn('打开收件箱', summary)
                self.assertIn('SMTP  通过', summary)
                self.assertNotIn('private', summary)

    def test_imap_full_transaction(self):
        rows = []
        with self.server(self.imap_server):
            more = t.receive(ACCOUNT, {'imap:19:6', 'imap:18:9'}, rows.append, limit=1)
        self.assertTrue(more)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]['remoteId'], 'imap:19:9')
        self.assertFalse(rows[0]['unread'])
        self.assertTrue(rows[0]['starred'])
        self.assertEqual(rows[0]['body'], '你好')
        self.assertEqual(rows[0]['sender'], '林夏')
        self.assertEqual(rows[0]['timestamp'], 880127706)
        self.assertEqual(rows[0]['attachments'], [{'name': 'abc.pdf', 'size': 3}])
        with self.server(self.imap_server):
            self.assertEqual(t.attachment(ACCOUNT, 'imap:19:9', 0), b'abc')
        with self.server(self.imap_server):
            with self.assertRaises(t._MailError):
                t.attachment(ACCOUNT, 'imap:18:9', 0)
        with self.server(self.imap_server):
            known = {'imap:19:6', 'imap:19:7', 'imap:19:9'}
            self.assertFalse(t.receive(ACCOUNT, known, rows.append))
            self.assertEqual(len(rows), 1)

    def test_imap_idle(self):
        with self.server(lambda sock: self.imap_server(sock, idle=True)):
            self.assertTrue(t.idle(ACCOUNT, 2))
        with self.server(self.imap_server):
            self.assertFalse(t.idle(ACCOUNT, 0.08))
        with self.server(self.imap_server):
            wake = threading.Event()
            timer = threading.Timer(0.2, wake.set)
            timer.start()
            tick = time.monotonic()
            self.assertFalse(t.idle(ACCOUNT, 8, wake))
            self.assertLess(time.monotonic() - tick, 3.0)
            timer.join()

    def test_imap_resync_on_same_selected_connection(self):
        with self.server(lambda s: self.imap_server(s, idle=True)), t.imap_session(ACCOUNT) as c:
            known = {'imap:19:6', 'imap:19:7', 'imap:19:9'}
            for _ in range(2):
                self.assertFalse(t.receive(ACCOUNT, known, self.fail, session=c))
                c.untagged_responses['EXISTS'] = [b'3']
                self.assertFalse(t._mailbox_changed(c))
                self.assertTrue(t.idle(ACCOUNT, 2, session=c))

    def test_imap_starttls(self):
        def upgrade(sock):
            sock.sendall(b'* OK IMAP4rev1 ready\r\n')
            with sock.makefile('rb') as stream:
                tag, cmd = stream.readline().strip().split(b' ', 1)
                self.assertEqual(cmd, b'CAPABILITY')
                sock.sendall(b'* CAPABILITY IMAP4rev1 STARTTLS\r\n' + tag + b' OK done\r\n')
                tag, cmd = stream.readline().strip().split(b' ', 1)
                self.assertEqual(cmd, b'STARTTLS')
                sock.sendall(tag + b' OK begin\r\n')
            with self.ctx.wrap_socket(sock, server_side=True) as tls:
                self.imap_server(tls, greeting=False)
        with self.server(upgrade, starttls=True):
            rows = []
            t.receive(dict(ACCOUNT, security='starttls', port=143), set(), rows.append, limit=1)
            self.assertEqual(rows[0]['body'], '你好')


    def pop_server(self, sock, *, greeting=True):
        msg = EmailMessage(policy=policy.SMTP)
        msg['From'] = 'Test <test@example.test>'
        msg.set_content('阳光\n.second line')
        msg.add_attachment(b'hello', maintype='application', subtype='pdf', filename='附件.pdf')
        raw = msg.as_bytes()
        if greeting:
            sock.sendall(b'+OK POP3 server ready\r\n')
        with sock.makefile('rb') as stream:
            while line := stream.readline():
                cmd = line.strip()
                if cmd == b'UIDL':
                    sock.sendall(b'+OK list\r\n1 ONE\r\n2 TWO\r\n.\r\n')
                elif cmd == b'LIST':
                    sock.sendall(b'+OK sizes\r\n1 240\r\n2 %d\r\n.\r\n' % len(raw))
                elif cmd == b'RETR 2':
                    sock.sendall(b'+OK mail\r\n' + raw.replace(b'\r\n.', b'\r\n..') + b'.\r\n')
                elif cmd == b'QUIT':
                    sock.sendall(b'+OK goodbye\r\n')
                    return
                elif cmd.startswith((b'USER ', b'PASS ')):
                    sock.sendall(b'+OK\r\n')
                else:
                    self.fail(f'unexpected POP3 command {cmd!r}')

    def test_pop3_transaction(self):
        acc = dict(ACCOUNT, protocol='pop3', port=995)
        rows = []
        with self.server(self.pop_server):
            self.assertFalse(t.receive(acc, {'pop3:ONE'}, rows.append))
        self.assertEqual(rows[0]['body'], '阳光\n.second line')
        self.assertEqual(rows[0]['remoteId'], 'pop3:TWO')
        self.assertTrue(rows[0]['unread'])
        self.assertEqual(rows[0]['attachments'][0]['name'], '附件.pdf')
        with self.server(self.pop_server):
            self.assertEqual(t.attachment(acc, 'pop3:TWO', 0), b'hello')
        with self.server(self.pop_server):
            self.assertFalse(t.receive(acc, {'pop3:ONE', 'pop3:TWO'}, rows.append))
        self.assertEqual(len(rows), 1)
        self.assertIsNone(t.idle(acc, 30))

    def test_pop3_ordered_replies(self):
        def pipeline(sock):
            sock.sendall(b'+OK ready\r\n')
            with sock.makefile('rb') as stream:
                for cmd, reply in [(b'USER ', b''), (b'PASS ', b''),
                                   (b'UIDL', b'1 A\r\n2 B\r\n3 C\r\n.\r\n'),
                                   (b'LIST', b'1 30\r\n2 30\r\n3 30\r\n.\r\n'),
                                   (b'CAPA', b'PIPELINING\r\n.\r\n')]:
                    self.assertTrue(stream.readline().startswith(cmd))
                    sock.sendall(b'+OK\r\n' + reply)
                # Withhold all replies until all three commands have arrived.
                for n in [3, 2, 1]:
                    self.assertEqual(stream.readline(), b'RETR %d\r\n' % n)
                for n in [3, 2, 1]:
                    sock.sendall(b'+OK\r\nSubject: %d\r\n\r\nmail\r\n.\r\n' % n)
                self.assertEqual(stream.readline(), b'QUIT\r\n')
                sock.sendall(b'+OK\r\n')

        rows, steps = [], []
        with self.server(pipeline):
            self.assertFalse(t.receive(dict(ACCOUNT, protocol='pop3'), set(), rows.append,
                                       progress=steps.append))
        self.assertEqual([(m['remoteId'], m['subject']) for m in rows],
                         [('pop3:C','3'), ('pop3:B','2'), ('pop3:A','1')])
        self.assertIn('正在收取 3 封邮件…', steps)

    def test_pop3_and_smtp_probe_in_parallel(self):
        ready = threading.Barrier(2, timeout=3)
        def pop(sock):
            ready.wait()
            sock.sendall(b'+OK ready\r\n')
            with sock.makefile('rb') as stream:
                for cmd in [b'USER ', b'PASS ', b'UIDL 1\r\n', b'QUIT\r\n']:
                    self.assertTrue(stream.readline().startswith(cmd))
                    sock.sendall(b'+OK 1 A\r\n' if cmd.startswith(b'UIDL') else b'+OK\r\n')

        def smtp(sock):
            ready.wait()
            sock.sendall(b'220 ready\r\n')
            with sock.makefile('rb') as stream:
                self.assertTrue(stream.readline().startswith(b'ehlo '))
                sock.sendall(b'250-server\r\n250 AUTH PLAIN\r\n')
                self.assertTrue(stream.readline().startswith(b'AUTH PLAIN '))
                sock.sendall(b'235 accepted\r\n')
                self.assertEqual(stream.readline().lower(), b'quit\r\n')
                sock.sendall(b'221 goodbye\r\n')

        with self.server(pop) as incoming, self.server(smtp) as outgoing, \
                patch('dial.connect', side_effect=lambda h,p,*a,**kw: {995:incoming,465:outgoing}[p]):
            phases, timings = [], {}
            t.check(dict(ACCOUNT, protocol='pop3', port=995, smtpPort=465, smtpSecurity='tls'),
                    progress=phases.append, timings=timings)
            self.assertEqual(set(timings), {'POP3', 'SMTP'})
            self.assertIn('index', timings['POP3'])
            self.assertNotIn(ACCOUNT['username'], t.timing_text(timings))
            self.assertNotIn(ACCOUNT['password'], str(phases))

    def test_pop3_starttls(self):
        def upgrade(sock):
            sock.sendall(b'+OK POP3 server ready\r\n')
            with sock.makefile('rb') as stream:
                self.assertEqual(stream.readline(), b'CAPA\r\n')
                sock.sendall(b'+OK\r\nSTLS\r\n.\r\n')
                self.assertEqual(stream.readline(), b'STLS\r\n')
                sock.sendall(b'+OK begin\r\n')
            with self.ctx.wrap_socket(sock, server_side=True) as tls:
                self.pop_server(tls, greeting=False)
        with self.server(upgrade, starttls=True):
            rows = []
            acc = dict(ACCOUNT, protocol='pop3', security='starttls', port=110)
            t.receive(acc, set(), rows.append, limit=1)
            self.assertEqual(rows[0]['body'], '阳光\n.second line')

    def smtp_server(self, sock):
        sock.sendall(b'220 mail.example.test ESMTP\r\n')
        with sock.makefile('rb') as stream:
            self.assertTrue(stream.readline().upper().startswith(b'EHLO '))
            sock.sendall(b'250-example\r\n250 STARTTLS\r\n')
            self.assertEqual(stream.readline().strip().upper(), b'STARTTLS')
            sock.sendall(b'220 Begin TLS\r\n')
        with self.ctx.wrap_socket(sock, server_side=True) as tls, tls.makefile('rb') as stream:
            while line := stream.readline():
                cmd = line.strip().upper()
                if cmd.startswith(b'EHLO '):
                    tls.sendall(b'250-example\r\n250 AUTH PLAIN\r\n')
                elif cmd.startswith(b'AUTH PLAIN '):
                    tls.sendall(b'235 success\r\n')
                elif cmd.startswith((b'MAIL FROM:', b'RCPT TO:')):
                    tls.sendall(b'250 OK\r\n')
                elif cmd == b'DATA':
                    tls.sendall(b'354 Ready\r\n')
                    lines = []
                    while part := stream.readline():
                        if part == b'.\r\n':
                            break
                        lines.append(part[1:] if part.startswith(b'..') else part)
                    self.delivery = BytesParser(policy=policy.default).parsebytes(b''.join(lines))
                    tls.sendall(b'250 Accepted\r\n')
                elif cmd == b'QUIT':
                    tls.sendall(b'221 Goodbye\r\n')
                    return
                else:
                    self.fail('unexpected SMTP command')

    def test_smtp_starttls(self):
        with tempfile.TemporaryDirectory() as d, self.server(self.smtp_server, starttls=True):
            attachment = Path(d) / '插图.jpg'
            attachment.write_bytes(b'abc')
            mid = t.send(ACCOUNT, dict(recipients='editor@example.test; b@example.test',
                                      cc='press@example.test', subject='书稿', body='请审阅。',
                                      inReplyTo='<x@example.test>',
                                      attachments=[dict(path=str(attachment), name=attachment.name)]))
        self.assertEqual(self.delivery['Message-ID'], mid)
        self.assertEqual(self.delivery['In-Reply-To'], '<x@example.test>')
        self.assertEqual(self.delivery['Subject'], '书稿')
        self.assertEqual(self.delivery.get_body(('plain',)).get_content().strip(), '请审阅。')
        self.assertIn('请审阅。', self.delivery.get_body(('html',)).get_content())
        part = next(self.delivery.iter_attachments())
        self.assertEqual(part.get_filename(), '插图.jpg')
        self.assertEqual(part.get_payload(decode=True), b'abc')

    def test_reject_hostname_mismatch(self):
        with self.assertRaises(ssl.SSLCertVerificationError):
            with self.server(self.pop_server):
                t.receive(dict(ACCOUNT, host='wrong.example.test', protocol='pop3'), set(), None)


if __name__ == '__main__':
    unittest.main()
