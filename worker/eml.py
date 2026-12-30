# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Create local MIME copies and atomically save complete EML files."""
from email import policy
from email.errors import MessageError
from email.headerregistry import Address
from email.message import EmailMessage
from email.utils import formatdate
import os
from pathlib import Path
import re
import stat
import tempfile

import store
from store import Problem


def remember_attachments(message):
    """Record file metadata without reading every attachment on draft saves."""
    for item in message.get("attachments", []):
        try:
            info = Path(item["path"]).stat()
            item.update(size=info.st_size, mtimeNs=info.st_mtime_ns)
        except (OSError, KeyError):
            # A missing file must never prevent saving the rest of a draft.
            item["mtimeNs"] = None


def _clean(value):
    return re.sub(r'[\x00-\x1f\x7f\x85\u2028\u2029]+', ' ', value).strip()


def local_message(message, *, text_only):
    """Build from an explicit allowlist. Never serialize account or path data."""
    import transport
    mail = EmailMessage(policy=policy.SMTP)
    author, address = _clean(message["sender"]), _clean(message["senderEmail"])
    if author or address:
        try:
            mail["From"] = Address("" if author == address else author, addr_spec=address)
        except (ValueError, IndexError, MessageError):
            mail["From"] = Address(author or address)
    for field, key in (("To", "recipients"), ("Cc", "cc")):
        value = _clean(message[key])
        if value:
            if not message["remoteId"]:
                value = value.replace("；", ",").replace(";", ",")
            mail[field] = value
    mail["Subject"] = _clean(message["subject"])
    mail["Date"] = formatdate(message["timestamp"], localtime=True)
    for field, key in (("Message-ID", "messageId"), ("In-Reply-To", "inReplyTo")):
        value = message[key]
        if re.fullmatch(r'<[^<>\s\x00-\x1f\x7f]+@[^<>\s\x00-\x1f\x7f]+>', value):
            mail[field] = value
    if "In-Reply-To" in mail:
        mail["References"] = mail["In-Reply-To"]
    mail["X-Aeolian-Export"] = "text-only" if text_only else "reconstructed"
    mail.set_content(message["body"], charset="utf-8", cte="quoted-printable")
    if not text_only:
        transport.add_attachments(mail, message, reconstruct=True)
    raw = mail.as_bytes()
    if len(raw) > transport.MAX_RAW:
        raise Problem("重建的邮件超过 32 MiB 限制。")
    return raw


def _version(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode):
        raise Problem("请选择普通文件，不可覆盖目录、符号链接或设备。")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_file(filename):
    """Read a local EML without creating a database or following a file link."""
    import transport
    path = Path(filename)
    if not path.is_absolute() or path.suffix.lower() != ".eml":
        raise Problem("请选择本地 .eml 邮件文件。")
    try:
        if not stat.S_ISREG(path.lstat().st_mode):
            raise Problem("只能打开普通 EML 文件。")
        with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
            info = os.fstat(f.fileno())
            if not stat.S_ISREG(info.st_mode):
                raise Problem("只能打开普通 EML 文件。")
            if info.st_size > transport.MAX_RAW:
                raise Problem("EML 文件超过 32 MiB，无法打开。")
            raw = f.read(info.st_size + 1)
            if len(raw) != info.st_size or os.fstat(f.fileno()).st_mtime_ns != info.st_mtime_ns:
                raise Problem("读取期间 EML 文件已变化，请重试。")
            return raw
    except (OSError, ValueError):
        raise Problem("无法读取 EML 文件，请检查路径和访问权限。") from None


class Destination:
    def __init__(self, filename, message):
        path = Path(filename)
        if not path.is_absolute() or path.suffix.lower() != ".eml":
            raise Problem("请选择扩展名为 .eml 的完整保存路径。")
        try:
            self.path = path.parent.resolve(strict=True) / path.name
            data = store.root().parent
            if any(self.path.is_relative_to((data / app).resolve()) for app in ("aeolian", "qingyou")):
                raise Problem("请将邮件导出到邮件缓存目录以外。")
            self.version = _version(self.path)
            if not message["remoteId"]:
                for item in message["attachments"]:
                    if item.get("path") and Path(item["path"]).resolve() == self.path:
                        raise Problem("导出文件不能覆盖邮件的原附件。")
        except (OSError, ValueError):
            raise Problem("无法访问导出目录，请检查路径和访问权限。") from None

    def save(self, raw):
        temp = None
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(raw)
                stream.flush()
                os.fsync(stream.fileno())
            if _version(self.path) != self.version:
                raise Problem("导出期间目标文件已变化，请重新选择保存位置。")
            os.replace(temp, self.path)
            temp = None
        except OSError:
            raise Problem("无法导出邮件，请检查目录权限及可用空间。") from None
        finally:
            if temp:
                temp.unlink(missing_ok=True)
