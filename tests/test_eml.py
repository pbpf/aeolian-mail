# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline EML export and print tests with a disposable cache and fake servers."""
from contextlib import nullcontext
from email import policy
from email.message import EmailMessage
from email.parser import BytesParser
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "worker"))
import bridge
import eml
import store
import transport
import vault


def original():
    mail = EmailMessage(policy=policy.SMTP)
    mail["Subject"] = "会议记录"
    mail["From"] = "林夏 <author@example.test>"
    mail["To"] = "user@example.test"
    mail["Cc"] = "team@example.test"
    mail["Date"] = "Tue, 14 Nov 2023 22:13:20 +0000"
    mail["X-Custom"] = "Keep this header exactly"
    mail.set_content("原始正文\n.带点的行\n结尾", cte="8bit")
    mail.add_alternative("<p>HTML</p>", subtype="html")
    mail.add_attachment(b"\x00\xffabc", maintype="application", subtype="octet-stream",
                        filename="附件.bin")
    return mail.as_bytes()


class EmlTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, XDG_DATA_HOME=str(self.folder)))
        self.db = store.connect()
        self.addCleanup(self.db.close)
        self.account = dict(id="a", name="发件人", email="user@example.test", protocol="imap",
                            host="imap.example.test", port=993, security="tls")
        store.save_account(self.db, self.account)
        self.dest = self.folder / "中文 文件.EML"
        self.secret = self.enterContext(patch.object(vault, "read", return_value=("secret", "other-secret")))
        self.conn = Mock(untagged_responses={}, capabilities=())
        self.conn.response.return_value = ("UIDVALIDITY", [b"45"])
        self.conn.select.return_value = ("OK", [b"8"])
        self.enterContext(patch.object(transport, "_ImapSSL", return_value=self.conn))
        self.enterContext(patch.object(transport, "_pop", return_value=nullcontext(self.conn)))
        self.raw = original()
        self.fetch(self.raw)

    def fetch(self, raw, uid=9, size=None):
        size = len(raw) if size is None else size
        head = f"3 (UID {uid} RFC822.SIZE {size} BODY[] {{{len(raw)}}}".encode()
        self.conn.uid.return_value = ("OK", [(head, raw), b")"])

    def remote(self, rid="imap:45:9", **options):
        item = dict(remoteId=rid, subject="缓存主题", body="缓存正文", unread=True,
                    sender="来信人", attachments=[dict(name="附件.bin", size=5)])
        return store.insert(self.db, "a", "inbox", dict(item, **options))

    def export(self, mid, **options):
        args = dict(id=mid, path=str(self.dest))
        return bridge.dispatch(self.db, "exportEml", dict(args, **options))

    def test_imap_original_and_print_use_examine_peek_without_changing_flags(self):
        mid = self.remote()
        store.update(self.db, dict(id=mid, folder="archive"))
        self.dest.write_bytes(b"previous copy")
        self.assertEqual(self.export(mid), {"mode": "original"})
        self.conn.select.assert_called_once_with("INBOX", readonly=True)
        self.conn.uid.assert_called_once_with("FETCH", "9", "(UID RFC822.SIZE BODY.PEEK[])")
        self.assertEqual(self.dest.read_bytes(), self.raw)
        self.assertEqual(self.dest.stat().st_mode & 0o777, 0o600)
        self.assertNotIn(b"secret", self.dest.read_bytes())
        result = bridge.dispatch(self.db, "printMail", dict(id=mid))
        self.assertEqual(result["mode"], "original")
        self.assertEqual(result["message"], dict(
            subject="会议记录", sender="林夏", senderEmail="author@example.test",
            recipients="user@example.test", cc="team@example.test", timestamp=1700000000,
            body="原始正文\n.带点的行\n结尾", attachments=[dict(name="附件.bin", size=5)]))
        self.assertTrue(store.get(self.db, mid)["unread"])
        self.assertEqual(self.conn.uid.call_count, 2)

    def test_imap_uidvalidity_and_uid_checks(self):
        for rid in ("imap:44:9", "imap:45:0", "imap:45:9:*", "imap:45:4294967296", "pop3:X"):
            with self.subTest(rid=rid):
                self.assertTrue(self.export(self.remote(rid))["canExportText"])
        mid = self.remote()
        self.conn.untagged_responses = {"UIDNOTSTICKY": [b""]}
        self.assertTrue(self.export(mid)["canExportText"])
        self.conn.uid.assert_not_called()
        self.conn.untagged_responses = {}
        self.conn.response.side_effect = [("UIDVALIDITY", [b"45"]), ("UIDVALIDITY", [b"46"])]
        self.assertTrue(self.export(mid)["canExportText"])
        self.assertFalse(self.dest.exists())

    def test_missing_wrong_truncated_and_oversized_original(self):
        mid = self.remote()
        self.conn.uid.return_value = ("OK", [None])
        self.assertIn("error", self.export(mid))
        self.fetch(self.raw, uid=11)
        self.assertIn("error", self.export(mid))
        self.fetch(self.raw, size=len(self.raw)+3)
        self.assertIn("error", self.export(mid))
        self.fetch(self.raw)
        with patch.object(transport, "MAX_RAW", len(self.raw)-1):
            self.assertIn("error", self.export(mid))
        self.assertFalse(self.dest.exists())

    def test_pop3_uses_current_uidl_without_dele(self):
        store.save_account(self.db, dict(self.account, protocol="pop3"))
        mid = self.remote("pop3:XYZ-9")
        self.conn.uidl.return_value = (b"+OK", [b"9 different", b"42 XYZ-9"], 0)
        self.conn.retr.return_value = (b"+OK", self.raw[:-2].split(b"\r\n"), len(self.raw))
        self.assertEqual(self.export(mid)["mode"], "original")
        self.assertEqual(self.dest.read_bytes(), self.raw)
        self.conn.retr.assert_called_once_with(42)
        self.conn.dele.assert_not_called()
        self.conn.uidl.return_value = (b"+OK", [b"9 different"], 0)
        self.assertTrue(self.export(mid)["canExportText"])
        self.assertEqual(self.conn.retr.call_count, 1)

    def test_offline_only_uses_cache_with_explicit_consent(self):
        mid = self.remote(subject="测试\r\nBcc: injected@example.test",
                          messageId="<bad@example.test>\r\nX-Bad: yes")
        self.dest.write_bytes(b"old")
        self.secret.side_effect = TimeoutError("secret")
        error = self.export(mid, textOnly="false")
        self.assertTrue(error["canExportText"])
        self.assertNotIn("secret", error["error"])
        self.assertEqual(self.dest.read_bytes(), b"old")
        self.assertTrue(bridge.dispatch(self.db, "printMail", dict(id=mid))["canExportText"])
        self.secret.reset_mock()
        self.assertEqual(self.export(mid, textOnly=True), {"mode": "textOnly"})
        parsed = BytesParser(policy=policy.default).parsebytes(self.dest.read_bytes())
        self.assertEqual(parsed["X-Aeolian-Export"], "text-only")
        self.assertNotIn("Bcc", parsed)
        self.assertNotIn("X-Bad", parsed)
        self.assertEqual(parsed.get_content().strip(), "缓存正文")
        result = bridge.dispatch(self.db, "printMail", dict(id=mid, textOnly=True))
        self.assertEqual(result["mode"], "textOnly")
        self.assertEqual(result["message"]["attachments"], [])
        self.secret.assert_not_called()

    def test_no_fake_body_fallback(self):
        mid = self.remote(body=transport.TOO_LARGE)
        self.secret.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.export(mid)
        with self.assertRaises(store.Problem):
            self.export(mid, textOnly=True)
        self.assertFalse(self.dest.exists())

    def outgoing(self, source):
        return dict(accountId="a", recipients="team@example.test;other@example.test",
                    cc="copy@example.test", subject="草稿", body="原文", inReplyTo="<prev@example.test>",
                    attachments=[dict(name=source.name, path=str(source), size=source.stat().st_size)])

    def test_reconstructed_draft_and_changed_file(self):
        source = self.folder / "原始附件.bin"
        source.write_bytes(b"data")
        mid = bridge.dispatch(self.db, "draft", self.outgoing(source))["id"]
        self.assertEqual(self.export(mid)["mode"], "reconstructed")
        raw = self.dest.read_bytes()
        self.assertNotIn(str(self.folder).encode(), raw)
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(parsed["Subject"], "草稿")
        self.assertEqual(parsed["From"].addresses[0].display_name, "发件人")
        self.assertEqual(len(parsed["To"].addresses), 2)
        self.assertEqual(parsed["Cc"], "copy@example.test")
        self.assertEqual(parsed["In-Reply-To"], "<prev@example.test>")
        part = next(parsed.iter_attachments())
        self.assertEqual(part.get_filename(), source.name)
        self.assertEqual(part.get_payload(decode=True), b"data")
        printed = bridge.dispatch(self.db, "printMail", dict(id=mid))
        self.assertEqual(printed["mode"], "reconstructed")
        self.assertEqual(printed["message"]["attachments"], [dict(name=source.name, size=4)])
        source.write_bytes(b"diff")
        os.utime(source, (100, 100))
        self.assertTrue(self.export(mid)["canExportText"])
        self.assertEqual(self.dest.read_bytes(), raw)
        source.rename(self.folder / "changed")
        self.assertTrue(bridge.dispatch(self.db, "printMail", dict(id=mid))["canExportText"])
        self.assertEqual(self.export(mid, textOnly=True)["mode"], "textOnly")
        self.secret.assert_not_called()

    def test_sent_mail_checks_contents_even_if_size_and_date_unchanged(self):
        source = self.folder / "out.bin"
        source.write_bytes(b"abc")
        stamp = source.stat().st_mtime_ns
        client = Mock()
        client.send_message.return_value = {}
        with patch.object(transport, "_smtp", return_value=nullcontext(client)):
            mid = bridge.dispatch(self.db, "send", self.outgoing(source))["id"]
        self.assertEqual(self.export(mid)["mode"], "reconstructed")
        raw = self.dest.read_bytes()
        parsed = BytesParser(policy=policy.default).parsebytes(raw)
        self.assertEqual(parsed["Message-ID"], client.send_message.call_args.args[0]["Message-ID"])
        self.assertNotIn(b"secret", raw)
        source.write_bytes(b"def")
        os.utime(source, ns=(stamp, stamp))
        self.assertTrue(self.export(mid)["canExportText"])
        self.assertEqual(self.dest.read_bytes(), raw)

    def test_legacy_attachment_size_date_and_limit(self):
        source = self.folder / "old.txt"
        source.write_bytes(b"abc")
        mid = store.put_outgoing(self.db, self.account, self.outgoing(source), sent=True)
        self.assertEqual(self.export(mid)["mode"], "reconstructed")
        with patch.object(transport, "MAX_SEND", 2):
            self.assertTrue(self.export(mid)["canExportText"])
        future = store.get(self.db, mid)["timestamp"] + 10
        os.utime(source, (future, future))
        self.assertTrue(self.export(mid)["canExportText"])
        source.write_bytes(b"abcd")
        os.utime(source, (100, 100))
        self.assertTrue(self.export(mid)["canExportText"])

    def test_reject_bad_destinations_before_contacting_server(self):
        mid = self.remote()
        source = self.folder / "original.eml"
        source.write_bytes(b"abc")
        local = store.put_outgoing(self.db, self.account, self.outgoing(source))
        self.dest.symlink_to(source)
        directory = self.folder / "subdir.eml"
        directory.mkdir()
        for path in ("relative.eml", self.folder/"other.txt", store.root()/"message.eml",
                     self.dest, directory):
            with self.subTest(path=path), self.assertRaises(store.Problem):
                self.export(mid, path=str(path))
        with self.assertRaises(store.Problem):
            self.export(local, path=str(source), textOnly=True)
        self.secret.assert_not_called()
        self.assertEqual(source.read_bytes(), b"abc")

    def test_failed_save_cleans_temp_and_protects_target(self):
        mid = self.remote()
        self.dest.write_bytes(b"old")
        entries = set(self.folder.iterdir())
        with patch.object(os, "replace", side_effect=OSError("private/path")):
            with self.assertRaisesRegex(store.Problem, "空间"):
                self.export(mid)
        self.assertEqual(self.dest.read_bytes(), b"old")
        self.assertEqual(set(self.folder.iterdir()), entries)
        dest = eml.Destination(self.dest, store.get(self.db, mid))
        self.dest.write_bytes(b"later edit")
        with self.assertRaisesRegex(store.Problem, "已变化"):
            dest.save(self.raw)
        self.assertEqual(self.dest.read_bytes(), b"later edit")
        self.assertEqual(set(self.folder.iterdir()), entries)


class OfflinePrintTest(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.folder / "测试.eml"
        self.secret = self.enterContext(patch.object(vault, "read", side_effect=AssertionError))
        self.server = self.enterContext(patch.object(transport, "_incoming", side_effect=AssertionError))

    def read(self, raw):
        self.file.write_bytes(raw)
        result = bridge.dispatch(None, "printMail", {"path": str(self.file)})
        self.assertEqual(result["mode"], "file")
        return result["message"]

    def test_print_eml_offline_and_strip_html(self):
        body = ('Subject: 邮件\r\nContent-Type: text/html; charset=utf-8\r\n\r\n'
                '<head><style>style</style></head><p>第一行 &amp; 第二行</p>'
                '<script>alert("no")</script><img src="https://example.test/tracking">'
                '<a href="file:///forbidden">普通文字</a>').encode()
        msg = self.read(body)
        self.assertEqual(msg["body"], "第一行 & 第二行\n普通文字")
        self.assertEqual(msg["timestamp"], 0)
        self.assertEqual(self.read(b"Date: not-a-date\r\n" + body)["timestamp"], 0)
        self.assertEqual(self.read(original())["attachments"], [dict(name="附件.bin", size=5)])
        self.secret.assert_not_called()
        self.server.assert_not_called()

    def test_empty_plain_alternative_uses_html_without_loading_images(self):
        mail = EmailMessage(policy=policy.SMTP)
        mail.set_content("")
        mail.add_alternative('<b>唯一的正文</b><img src="https://example.test/">', subtype="html")
        self.assertEqual(self.read(mail.as_bytes())["body"], "唯一的正文")

    def test_html_list_and_table_with_source_whitespace(self):
        mail = EmailMessage(policy=policy.SMTP)
        mail.set_content('<p>A\n  B</p><ul><li>一</li><li>二</li></ul>'
                         '<table><tr><td>周五</td><td>14:00</td></tr></table>', subtype='html')
        self.assertEqual(self.read(mail.as_bytes())['body'], 'A B\n• 一\n• 二\n周五\t14:00')

    def test_html_print_preserves_explicit_breaks(self):
        mail = EmailMessage(policy=policy.SMTP)
        mail['Subject'] = 'Print line breaks'
        mail.set_content(
            '<html><body>开头<br />\r\n <br/>第一段带有\r\n'
            ' 源码折行<br>次行<br><br>第三段'
            '<table><tr><td>备注<br/><br/>内文</td></tr></table>'
            '<div>尾行</div><pre>  缩进\r\n\r\n  第二行</pre></body></html>',
            subtype='html', cte='quoted-printable')
        self.assertEqual(self.read(mail.as_bytes())['body'],
                         '开头\n\n第一段带有 源码折行\n次行\n\n第三段\n'
                         '备注\n\n内文\n尾行\n  缩进\n\n  第二行')

    def test_choose_one_source_and_only_regular_eml(self):
        self.file.write_bytes(original())
        link = self.folder / "alias.eml"
        link.symlink_to(self.file)
        fifo = self.folder / "pipe.eml"
        os.mkfifo(fifo)
        for args in [{}, dict(id="x", path=str(self.file)), dict(path=str(self.file), textOnly=True),
                     dict(path="relative.eml"), dict(path=str(link)), dict(path=str(fifo)),
                     dict(path=str(self.folder/"file.txt"))]:
            with self.subTest(args=args), self.assertRaises(store.Problem):
                bridge.dispatch(None, "printMail", args)
        with self.file.open("wb") as f:
            f.truncate(transport.MAX_RAW+1)
        with self.assertRaisesRegex(store.Problem, "32 MiB"):
            bridge.dispatch(None, "printMail", dict(path=str(self.file)))

    def test_bad_eml_never_prints_a_placeholder(self):
        for raw in (b"", b"not an EML file", b"\x00\x00\x01", b"X-Noise: x\r\n\r\njunk",
                    b"Content-Type: multipart/mixed; boundary=x\r\n\r\nbroken",
                    b"Subject: Bad\r\nContent-Transfer-Encoding: base64\r\n\r\n!!!!!!!!"):
            with self.subTest(raw=raw), self.assertRaises(transport._MailError):
                self.read(raw)

    def test_print_bypasses_cache_limit_and_rejects_excess_body(self):
        prefix = b"Subject: Long\r\n\r\n"
        original_text = b"A" * (transport.MAX_TEXT+1) + b" last line"
        self.assertEqual(self.read(prefix + original_text)["body"].encode(), original_text)
        with self.assertRaisesRegex(transport._MailError, "完整打印"):
            self.read(prefix + b"A" * (transport.MAX_PRINT_TEXT+1))


if __name__ == "__main__":
    unittest.main()
