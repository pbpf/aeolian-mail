# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Verify the actual outgoing MIME and the local copies without a real mailbox."""
from contextlib import nullcontext
from email import policy
from email.parser import BytesParser
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch
from email.message import EmailMessage

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'worker'))
import bridge
import eml
import replyhtml
import store
import transport


ACCOUNT = dict(id='sample', name='林舟', email='lin@example.test', protocol='imap')


class ReplyHtmlTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(self.folder)))
        self.db = store.connect()
        self.addCleanup(self.db.close)
        store.save_account(self.db, ACCOUNT)
        self.smtp = Mock()
        self.smtp.send_message.return_value = {}
        self.enterContext(patch.object(transport, '_smtp', return_value=nullcontext(self.smtp)))
        self.enterContext(patch.object(bridge, 'credentials', return_value=ACCOUNT))
        self.citation = '在 2026-12-28 15:22，周宁 <zhou@example.test> 写道：'
        self.quote = f'\n\n{self.citation}\n> 最新安排\n> > 旧安排'
        self.reply = dict(
            accountId='sample', recipients='zhou@example.test', cc='', subject='Re: 安排',
            body='收到 <明天>。' + self.quote, inReplyTo='<second@example.test>',
            replyContext=dict(citation=self.citation, quotedText=self.quote,
                              references='<first@example.test> <second@example.test>',
                              html='<p><strong>最新安排</strong></p><blockquote>旧安排</blockquote>'
                                   '<table><tr><td>上午</td><td>下午</td></tr></table>'))

    def sent_body(self, mail):
        return BytesParser(policy=policy.default).parsebytes(mail.as_bytes())

    def test_smtp_and_reopened_draft_preserve_mime_and_references(self):
        draft = bridge.dispatch(self.db, 'draft', self.reply)
        saved = store.get(self.db, draft['id'])
        self.assertEqual(saved['replyContext'], self.reply['replyContext'])
        attachment = self.folder / 'test.txt'
        attachment.write_bytes(b'Test attachment.')
        saved['attachments'] = [dict(name=attachment.name, path=str(attachment), size=attachment.stat().st_size)]
        sent_id = bridge.dispatch(self.db, 'send', saved)['id']
        sent = self.sent_body(self.smtp.send_message.call_args.args[0])
        self.assertEqual(sent.get_content_type(), 'multipart/mixed')
        self.assertEqual(sent.get_payload()[0].get_content_type(), 'multipart/alternative')
        self.assertEqual(sent.get_body(('plain',)).get_content().rstrip('\r\n'),
                         self.reply['body'].replace('\n', '\r\n'))
        html = sent.get_body(('html',)).get_content()
        self.assertIn('收到 &lt;明天&gt;。', html)
        self.assertIn('<p><strong>最新安排</strong></p><blockquote>旧安排</blockquote>', html)
        self.assertEqual(html.count('<blockquote'), 2)
        self.assertIn('<table><tr><td>上午</td><td>下午</td></tr></table>', html)
        self.assertEqual(str(sent['References']), '<first@example.test> <second@example.test>')
        self.assertEqual(str(sent['In-Reply-To']), '<second@example.test>')
        self.assertEqual(list(sent.iter_attachments())[0].get_payload(decode=True), attachment.read_bytes())
        copy = BytesParser(policy=policy.default).parsebytes(eml.local_message(store.get(self.db, sent_id),
                                                                            text_only=False))
        self.assertEqual(copy.get_body(('html',)).get_content(), html)
        plain = BytesParser(policy=policy.default).parsebytes(eml.local_message(store.get(self.db, sent_id),
                                                                             text_only=True))
        self.assertIsNone(plain.get_body(('html',)))

    def test_edited_or_deleted_quote_does_not_reinsert_original(self):
        self.reply['body'] = '逐条回复\n> 已改第一层\n> > 编辑后的第二层\n补充内容'
        transport.send(ACCOUNT, self.reply)
        html = self.sent_body(self.smtp.send_message.call_args.args[0]).get_body(('html',)).get_content()
        self.assertEqual(html.count('<blockquote'), 2)
        self.assertIn('编辑后的第二层', html)
        self.assertNotIn('最新安排', html)
        self.assertIn('</blockquote></blockquote><div style="white-space:pre-wrap">补充内容', html.replace('\r\n',''))
        self.reply['body'] = '只发当前内容。'
        transport.send(ACCOUNT, self.reply)
        html = self.sent_body(self.smtp.send_message.call_args.args[0]).get_body(('html',)).get_content()
        self.assertNotIn('<blockquote', html)
        self.assertNotIn('旧安排', html)

    def test_original_markup_keeps_layout_and_strips_remote_resources(self):
        raw = ('<head><style>body{}</style></head><div onclick="bad()" style="color:#333;'
               'background-image:url(https://example.test/pixel)"><b>正文</b>'
               '<script>alert(0)</script><iframe src="https://example.test/frame">hidden</iframe>'
               '<img src="cid:tracking"><a href="jav&#x61;script:evil()">标签</a>'
               '<ul><li><a href="https://example.test/page">安全链接</a></li></ul></div>')
        self.assertEqual(replyhtml.safe_fragment(raw),
                         '<div style="color:#333"><b>正文</b><a>标签</a><ul><li>'
                         '<a href="https://example.test/page">安全链接</a></li></ul></div>')

    def test_imap_gets_html_part_without_attachment_or_mailbox_mutations(self):
        conn = Mock(untagged_responses={})
        conn.response.return_value = ('UIDVALIDITY', [b'45'])
        html = '<p>较新的回复</p><blockquote>原问题</blockquote>'.encode()
        plain = [b'TEXT', b'PLAIN', [], None, None, b'8BIT', b'10', b'1']
        rich = [b'TEXT', b'HTML', [b'CHARSET', b'UTF-8'], None, None, b'8BIT', str(len(html)).encode(), b'1']
        headers = {b'BODYSTRUCTURE': [plain, rich, b'ALTERNATIVE'],
                   b'BODY[HEADER]': b'References: <start@example.test>\r\n\r\n'}
        with patch.object(transport, '_incoming', return_value=nullcontext(conn)), \
             patch.object(transport, '_fetch', side_effect=[{9: headers}, {9: {b'BODY[2]': html}}]) as fetch:
            result = transport.reply_format(ACCOUNT, 'imap:45:9')
        self.assertEqual(result['text'], '较新的回复\n> 原问题')
        self.assertEqual(result['references'], '<start@example.test>')
        self.assertEqual(fetch.call_args_list[1].args, (conn, [9], 'UID BODY.PEEK[2]'))
        self.assertEqual(fetch.call_count, 2)

    def test_pop3_format_uses_the_original_by_uidl(self):
        mail = EmailMessage(policy=policy.SMTP)
        mail['References'] = '<start@example.test>'
        mail.set_content('纯文本备用正文')
        mail.add_alternative('<p>原邮件格式</p><blockquote>前一封邮件</blockquote>', subtype='html')
        mail.add_attachment(b'ignored', maintype='application', subtype='octet-stream', filename='example.bin')
        conn = Mock()
        conn.uidl.return_value = (b'+OK', [b'3 other', b'9 expected'], 0)
        raw = mail.as_bytes()
        conn.retr.return_value = (b'+OK', raw.rstrip(b'\r\n').split(b'\r\n'), len(raw))
        with patch.object(transport, '_incoming', return_value=nullcontext(conn)):
            result = transport.reply_format(dict(ACCOUNT, protocol='pop3'), 'pop3:expected')
        self.assertEqual(result['text'], '原邮件格式\n> 前一封邮件')
        self.assertIn('<blockquote>前一封邮件</blockquote>', result['html'])
        self.assertEqual(result['references'], '<start@example.test>')
        conn.retr.assert_called_once_with(9)
        conn.dele.assert_not_called()

    def test_normal_mail_and_plain_reply_fallback(self):
        body = dict(recipients='zhou@example.test', subject='demo', body='纯文本')
        transport.send(ACCOUNT, body)
        sent = self.smtp.send_message.call_args.args[0]
        self.assertEqual(sent.get_content_type(), 'text/plain')
        body.update(inReplyTo='<source@example.test>', body='回复\n> 第一层\n>> 第二层')
        transport.send(ACCOUNT, body)
        sent = self.smtp.send_message.call_args.args[0]
        self.assertIn('> 第一层', sent.get_body(('plain',)).get_content())
        self.assertEqual(sent.get_body(('html',)).get_content().count('<blockquote'), 2)


if __name__ == '__main__':
    unittest.main()
