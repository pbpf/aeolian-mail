# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""IMAP with explicit flag updates, read-only POP3 and authenticated SMTP over verified TLS.
Use error_text(exc) instead of exposing server responses to the user.
"""
from __future__ import annotations

import base64
import hashlib
import imaplib
import mimetypes
import os
import poplib
import quopri
import re
import select
import smtplib
import socket
import ssl
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import contextmanager, nullcontext, suppress
from datetime import timezone
from email import policy
from email.errors import MessageError
from email.header import decode_header
from email.headerregistry import Address
from email.message import EmailMessage, Message
from email.parser import BytesParser, BytesHeaderParser
from email.utils import formatdate, getaddresses, make_msgid, parsedate_to_datetime
from html.parser import HTMLParser
from itertools import islice
from pathlib import Path
from typing import Callable

import dial
import replyhtml

TIMEOUT = 25
MAX_RAW = 32 * 1024 * 1024
MAX_SEND = 20 * 1024 * 1024
MAX_TEXT = 512 * 1024
MAX_TEXT_WIRE = 3 * 1024 * 1024
MAX_PRINT_TEXT = 2 * 1024 * 1024
MAX_INDEX = 300_000

TOO_LARGE = '此邮件超过 32 MiB 下载限制，请在网页版邮箱中查看。'
UNREADABLE = '邮件格式异常，无法显示正文，请在网页版邮箱中查看。'

# RFC 2971. Never derive this string from account information or machine data.
IMAP_ID = '("name" "Aeolian" "version" "0.1.11" "vendor" "Aeolian Project")'


class _MailError(Exception):
    """Only for messages generated here, never for server-supplied data."""


class _StoreRefused(_MailError):
    """A tagged failure may be specific to one of the requested UIDs."""


class _StructureError(Exception):
    """Use whole-message fallback if the server returned unusual metadata."""


def error_text(exc: Exception) -> str:
    if isinstance(exc, _MailError):
        return str(exc)
    if isinstance(exc, ssl.SSLCertVerificationError):
        return '服务器证书验证失败，请检查服务器地址、系统时间和证书。'
    if isinstance(exc, ssl.SSLError):
        return 'TLS 连接失败，请检查端口和加密方式。'
    if isinstance(exc, socket.gaierror):
        return '无法解析服务器地址，请检查网络或主机名。'
    if isinstance(exc, TimeoutError):
        return '服务器响应超时，请检查网络后重试。'
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return 'SMTP 登录失败，请检查账号、授权码和发信权限。'
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        return 'SMTP 服务器拒绝了收件人，请检查邮件地址。'
    if isinstance(exc, smtplib.SMTPSenderRefused):
        return 'SMTP 服务器拒绝了发件人，请检查发件地址和发信权限。'
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return '服务器不支持所需的 SMTP 加密、认证或地址格式。'
    if isinstance(exc, smtplib.SMTPException):
        return 'SMTP 服务器未确认发信成功，请检查投递状态后再试。'
    if isinstance(exc, (imaplib.IMAP4.error, poplib.error_proto, _StructureError)):
        return '收信服务器响应异常，请检查协议、端口和邮箱服务权限。'
    if isinstance(exc, OSError):
        return '连接失败，请检查网络、服务器地址和端口。'
    return '邮件处理失败，请检查邮箱配置和邮件格式。'


def _tls_mode(mode: str) -> bool:
    if mode not in ('tls', 'starttls'):
        raise _MailError('仅支持 TLS 或 STARTTLS 连接。')
    return mode == 'tls'


def _credentials(account: dict, smtp=False) -> tuple[str, str]:
    user, secret = account.get('username') or account['email'], account.get('password')
    if smtp:
        user = account.get('smtpUsername') or user
        secret = account.get('smtpPassword') or secret
    if not user or not secret or re.search(r'[\r\n\0]', user + secret):
        raise _MailError('请填写有效的登录名和密码或授权码。')
    return user, secret


@contextmanager
def _phase(timing, key):
    started = time.monotonic()
    try:
        yield
    finally:
        if timing is not None:
            timing[key] = time.monotonic() - started


class _Connect:
    """Only race TCP addresses. Handshake, authentication and delivery happen once."""
    def __init__(self, *args, timing=None, **kwargs):
        self.timing = timing
        super().__init__(*args, **kwargs)

    def _create_socket(self, timeout):
        sock = dial.connect(self.host, self.port, timeout, timing=self.timing)
        if isinstance(self, imaplib.IMAP4_SSL):
            return self.ssl_context.wrap_socket(sock, server_hostname=self.host)
        if isinstance(self, poplib.POP3_SSL):
            return self.context.wrap_socket(sock, server_hostname=self.host)
        return sock


class _LiteralLimit(_Connect):
    """Check before imaplib allocates a server-provided literal."""
    def read(self, size):
        if size > MAX_RAW:
            raise _MailError('服务器返回的数据超过 32 MiB 限制。')
        return super().read(size)


class _Imap(_LiteralLimit, imaplib.IMAP4):
    pass


class _ImapSSL(_LiteralLimit, imaplib.IMAP4_SSL):
    pass


def _identify_imap(c, timing):
    # LOGIN may update CAPABILITY without updating imaplib's cached tuple.
    capabilities = c.untagged_responses.get('CAPABILITY')
    if capabilities and isinstance(capabilities[-1], bytes):
        supported = b'ID' in capabilities[-1].upper().split()
    else:
        supported = 'ID' in c.capabilities
    if not supported:
        return
    with _phase(timing, 'id'):
        try:
            c.xatom('ID', IMAP_ID)
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            # ID is optional. Some servers advertise it but reject the command.
            pass


def _open_inbox(c):
    c._mail_validity = None
    try:
        status, data = c.select('INBOX', readonly=True)
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        raise _MailError('登录成功，但服务器未接受只读打开收件箱的请求（EXAMINE）。') from None
    if status == 'OK':
        return
    # Classify actionable refusals without exposing raw server text.
    reason = b' '.join(v[:1024] for v in data if isinstance(v, bytes)).upper()
    if b'UNSAFE LOGIN' in reason:
        raise _MailError('登录成功，但服务器拦截了收件箱访问（Unsafe Login）。'
                         '请在网页版邮箱查看安全提示，确认已开启 IMAP 并使用客户端授权码。')
    if b'[NOPERM]' in reason or b'[AUTHORIZATIONFAILED]' in reason:
        raise _MailError('登录成功，但此账户没有读取收件箱的权限。请检查 IMAP 服务和账户权限。')
    if b'[NONEXISTENT]' in reason:
        raise _MailError('登录成功，但服务器找不到收件箱（INBOX）。请核对收信服务器和账户。')
    if b'[UNAVAILABLE]' in reason or b'[SERVERBUG]' in reason:
        raise _MailError('登录成功，但服务器暂时无法打开收件箱。请稍后重试。')
    raise _MailError('登录成功，但服务器拒绝只读打开收件箱（EXAMINE）。请检查 IMAP 服务和安全设置。')


@contextmanager
def imap_session(account, *, timing=None, progress=None):
    host, port = account['host'], int(account['port'])
    user, secret = _credentials(account)
    tls = _tls_mode(account['security'])
    ctx = ssl.create_default_context()
    c = (_ImapSSL(host, port, ssl_context=ctx, timeout=TIMEOUT, timing=timing) if tls
         else _Imap(host, port, timeout=TIMEOUT, timing=timing))
    try:
        if not tls:
            try:
                c.starttls(ssl_context=ctx)
            except imaplib.IMAP4.error:
                raise _MailError('IMAP 服务器未能启用 STARTTLS，已停止登录。') from None
        if progress:
            progress('正在登录收信服务器…')
        with _phase(timing, 'auth'):
            try:
                if 'AUTH=PLAIN' in c.capabilities and (
                        'LOGINDISABLED' in c.capabilities or not (user + secret).isascii()):
                    c.authenticate('PLAIN', lambda _: ('\0' + user + '\0' + secret).encode())
                else:
                    c.login(c._quote(user), secret)
            except imaplib.IMAP4.abort:
                raise
            except (imaplib.IMAP4.error, UnicodeError):
                raise _MailError('IMAP 登录失败，请检查账号、授权码和 IMAP 权限。') from None
        if progress:
            progress('正在打开收件箱…')
        _identify_imap(c, timing)
        with _phase(timing, 'open'):
            _open_inbox(c)
        yield c
    finally:
        with _phase(timing, 'quit'):
            with suppress(Exception):
                c.sock.settimeout(0.5)
                c.logout()
            with suppress(Exception):
                c.shutdown()


class _PopLimit(_Connect):
    # Long HTML lines can exceed poplib's normal 2048-byte line limit.
    def _getline(self):
        raw = self.file.readline(MAX_RAW + 1)
        if not raw or not raw.endswith(b'\n'):
            raise poplib.error_proto('Invalid POP3 line')
        return raw.removesuffix(b'\n').removesuffix(b'\r'), len(raw)

    def _getlongresp(self):
        status, lines, total = self._getresp(), [], 0
        while True:
            line, n = self._getline()
            if line == b'.':
                return status, lines, total
            total += n
            if total > MAX_RAW or len(lines) >= MAX_RAW // 32:
                raise _MailError('POP3 服务器返回的数据超过下载限制。')
            lines.append(line[1:] if line.startswith(b'..') else line)


class _Pop(_PopLimit, poplib.POP3):
    pass


class _PopSSL(_PopLimit, poplib.POP3_SSL):
    pass


@contextmanager
def _pop(account, *, timing=None, progress=None):
    host, port = account['host'], int(account['port'])
    user, secret = _credentials(account)
    tls = _tls_mode(account['security'])
    ctx = ssl.create_default_context()
    c = (_PopSSL(host, port, context=ctx, timeout=TIMEOUT, timing=timing) if tls
         else _Pop(host, port, timeout=TIMEOUT, timing=timing))
    try:
        if not tls:
            try:
                c.stls(context=ctx)
            except poplib.error_proto:
                raise _MailError('POP3 服务器未能启用 STARTTLS，已停止登录。') from None
        if progress:
            progress('正在登录收信服务器…')
        with _phase(timing, 'auth'):
            try:
                c.user(user)
                c.pass_(secret)
            except (poplib.error_proto, UnicodeError):
                raise _MailError('POP3 登录失败，请检查账号、授权码和 POP3 权限。') from None
        yield c
    finally:
        # No DELE, even when a message is moved to local trash.
        with _phase(timing, 'quit'):
            with suppress(Exception):
                c.sock.settimeout(0.5)
                c.quit()
            with suppress(Exception):
                c.close()


class _Smtp(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        sock = dial.connect(host, port, timeout, timing=self.timing)
        if self.tls_context is not None:
            return self.tls_context.wrap_socket(sock, server_hostname=host)
        return sock

    def __init__(self, host, port, context, timing):
        self.tls_context = context
        self.timing = timing
        # smtplib otherwise performs blocking forward and reverse local DNS.
        super().__init__(host, port, local_hostname='[127.0.0.1]', timeout=TIMEOUT)
        if self.sock.family == socket.AF_INET:
            self.local_hostname = f'[{self.sock.getsockname()[0]}]'
        elif self.sock.family == socket.AF_INET6:
            self.local_hostname = f'[IPv6:{self.sock.getsockname()[0]}]'


@contextmanager
def _smtp(account, *, timing=None, progress=None):
    host, port = account['smtpHost'], int(account['smtpPort'])
    tls = _tls_mode(account['smtpSecurity'])
    user, secret = _credentials(account, smtp=True)
    ctx = ssl.create_default_context()
    if progress:
        progress('正在连接发信服务器…')
    c = _Smtp(host, port, ctx if tls else None, timing)
    try:
        if not tls:
            c.starttls(context=ctx)
        if progress:
            progress('正在登录发信服务器…')
        with _phase(timing, 'auth'):
            try:
                c.login(user, secret)
            except UnicodeError:
                raise _MailError('SMTP 登录名或授权码含不支持的字符。') from None
        yield c
    finally:
        # A failure during QUIT must not turn a successful DATA into a retry.
        with _phase(timing, 'quit'):
            with suppress(Exception):
                c.sock.settimeout(0.5)
                c.quit()
            with suppress(Exception):
                c.close()


def _incoming(account, **options):
    if account['protocol'] == 'pop3':
        return _pop(account, **options)
    if account['protocol'] == 'imap':
        return imap_session(account, **options)
    raise _MailError('未知的收信协议。')


def _probe_pop(c):
    # A single UIDL proves support without downloading an entire large index.
    # Some providers only implement the multiline form.
    try:
        line = c.uidl(1)
    except poplib.error_proto:
        return _pop_index(c)  # also covers an empty mailbox
    if not re.fullmatch(rb'\+OK\s+1\s+[!-~]{1,512}\s*', line):
        return _pop_index(c)


def check(account: dict, *, progress=None, timings=None) -> None:
    """Test the two logins independently. Never send an SMTP envelope or message."""
    incoming = account['protocol'].upper()
    clocks = timings if timings is not None else {}
    clocks[incoming], clocks['SMTP'] = {}, {}

    def probe(protocol):
        spans = clocks[protocol]
        opener = _smtp if protocol == 'SMTP' else _incoming
        with _phase(spans, 'total'), opener(account, timing=spans) as c:
            if protocol == 'POP3':
                with _phase(spans, 'index'):
                    _probe_pop(c)
            elif protocol == 'IMAP':
                _validity(c)

    if progress:
        progress('正在测试收信和发信…')
    errors = []
    with ThreadPoolExecutor(max_workers=2) as pool:
        tests = {pool.submit(probe, name): name for name in (incoming, 'SMTP')}
        for future in as_completed(tests):
            name = tests[future]
            failure = future.exception()
            clocks[name]['passed'] = failure is None
            if failure:
                errors.append(f'{name}  {error_text(failure)}')
            if progress and any(not f.done() for f in tests):
                outcome = '失败' if failure else '正常'
                other = '收信' if name == 'SMTP' else '发信'
                progress(f'{name} 连接{outcome}，正在测试{other}…')
    if errors:
        raise _MailError('\n'.join(errors))


def timing_text(timings):
    """Local duration diagnostics only, never include server or account data."""
    lines = []
    for name, spans in timings.items():
        if 'total' not in spans:
            continue
        phases = dict(spans)
        result = '通过' if phases.pop('passed', False) else '未通过'
        # The remaining time is TLS negotiation, greeting and protocol setup.
        total = phases.pop('total')
        if 'tcp' in phases and ('auth' in phases or 'quit' in phases or total - sum(phases.values()) > .05):
            phases['setup'] = max(0, total - sum(phases.values()))
        lines.append(f'{name}  {result}  {total:.2f} 秒')
        network = [('dns', '解析'), ('tcp', '连接'), ('setup', '握手与应答')]
        mailbox = [('auth', '登录'), ('id', '客户端标识'), ('open', '打开收件箱'),
                   ('index', '检查'), ('quit', '退出')]
        for labels in ((network, mailbox) if 'open' in phases else (network + mailbox,)):
            parts = [f'{label} {phases[key]:.2f}' for key, label in labels
                     if key in phases and (key != 'quit' or phases[key] >= 0.1)]
            if parts:
                lines.append('  ·  '.join(parts))
    return '\n'.join(lines)


def _decode(data: bytes, charset=None) -> str:
    if charset and charset.lower() in ('gbk', 'gb2312', 'x-gbk', 'cp936'):
        charset = 'gb18030'
    for encoding in (charset, 'utf-8', 'gb18030'):
        if encoding:
            try:
                decoded = data.decode(encoding)
                return re.sub(r'[\ud800-\udfff]', '\ufffd', decoded)
            except (LookupError, UnicodeError, ValueError):
                pass
    return data.decode('utf-8', errors='replace')


def _header(text) -> str:
    text = str(text or '')
    try:
        text = ''.join(_decode(v, cs) if isinstance(v, bytes) else v
                       for v, cs in decode_header(text))
    except Exception:
        pass
    return re.sub(r'[\x00-\x1f\x7f\u202a-\u202e\u2066-\u2069]+', ' ', text).strip()[:4096]


def _name(filename, index: int) -> str:
    clean = _header(filename).replace('\\', '/').split('/')[-1].strip(' .')
    return clean[:240] or f'附件-{index + 1}'


class _TextHTML(HTMLParser):
    """Extract text without executing markup or loading external resources."""
    skip = {'style', 'script', 'head', 'svg', 'iframe', 'object', 'noscript', 'template'}
    blocks = {'div', 'p', 'table', 'tr', 'li', 'hr', 'h1', 'h2', 'h3', 'h4', 'blockquote'}

    def __init__(self):
        super().__init__()
        self.hidden = []
        self.parts = []
        self.link = ''
        self.preformatted = False
        self.block_break = False
        self.explicit_breaks = 0
        self.quote_depth = 0

    def _block_boundary(self):
        self.block_break = True

    def _append_text(self, text):
        breaks = max(self.explicit_breaks, int(self.block_break))
        if not self.preformatted:
            text = re.sub(r'[ \t\r\n\f]+', ' ', text)
            if breaks or not self.parts or self.parts[-1].endswith(' '):
                text = text.lstrip(' ')
        if not text:
            return
        if breaks and self.parts:
            self.parts.append('\n' * breaks)
        if self.quote_depth and (breaks or not self.parts):
            # Bound the indentation of deeply nested HTML replies.
            self.parts.append('>' * min(self.quote_depth, 3) + ' ')
        self.block_break = False
        self.explicit_breaks = 0
        self.parts.append(text)

    def handle_starttag(self, tag, attrs):
        if tag in self.skip:
            self.hidden.append(tag)
        elif not self.hidden and tag == 'br':
            self.explicit_breaks += 1
        elif not self.hidden and tag == 'pre':
            self.preformatted = True
            self._block_boundary()
        elif not self.hidden and tag == 'a':
            url = dict(attrs).get('href') or ''
            self.link = url if re.fullmatch(r'https?://[^\s]{1,2048}', url, re.I) else ''
        elif not self.hidden and tag in self.blocks:
            self._block_boundary()
            if tag == 'blockquote':
                self.quote_depth += 1
            if tag == 'li':
                self._append_text('• ')

    def handle_endtag(self, tag):
        if self.hidden:
            if self.hidden[-1] == tag:
                self.hidden.pop()
        elif tag == 'a' and self.link:
            if not self.parts or self.parts[-1].strip() != self.link:
                self._append_text(' (' + self.link + ')')
            self.link = ''
        elif tag in self.blocks:
            if tag == 'blockquote':
                self.quote_depth = max(0, self.quote_depth - 1)
            self._block_boundary()
        elif tag == 'pre':
            self.preformatted = False
            self._block_boundary()
        elif tag in ('td', 'th'):
            self.parts.append('\t')

    def handle_data(self, data):
        if not self.hidden:
            self._append_text(data)


def _text(data: bytes, charset, kind: str, clipped=False, *, for_print=False) -> str:
    text = _decode(data if for_print else data[:MAX_TEXT_WIRE], charset)
    if kind == 'text/html':
        html = _TextHTML()
        try:
            html.feed(text)
            html.close()
        except (ValueError, AssertionError):
            if for_print:
                raise _MailError('无法完整解析邮件的 HTML 正文。') from None
        # Retain explicit blank lines and preformatted indentation in the
        # cached reader text as well as in the independent print flow.
        text = '\n'.join(line.rstrip() for line in ''.join(html.parts).splitlines())
    text = text.replace('\x00', '').replace('\r\n', '\n')
    if for_print:
        text = text.strip('\n')
        if len(text) > MAX_PRINT_TEXT:
            raise _MailError('邮件正文超过 2,097,152 个字符，无法完整打印。')
        return text
    text = text.strip()
    if clipped or len(data) > MAX_TEXT_WIRE or len(text) > MAX_TEXT:
        return text[:MAX_TEXT] + '\n\n[正文过长，显示内容已截断。]'
    return text


def _metadata(headers: Message, remote_id: str, flags=(), *, for_print=False) -> dict:
    # compat32 converts unencoded UTF-8 headers into replacement characters
    # on normal lookup. Decode original octets first for SMTPUTF8 messages.
    raw = {}
    for key, text in headers.raw_items():
        if key.lower() in ('from', 'to', 'cc', 'subject', 'date', 'message-id'):
            value = _decode(text[:16384].encode('utf-8', 'surrogateescape'))
            raw.setdefault(key.lower(), []).append(re.sub(r'\r?\n[ \t]+', ' ', value))

    def fields(key):
        return ', '.join(_header(item) for item in raw.get(key.lower(), []))[:4096]

    author = fields('From')
    try:
        # Parse the encoded header before decoding commas in display names.
        display, address = getaddresses(raw.get('from', []), strict=False)[0]
        display, address = _header(display), _header(address)
    except (ValueError, IndexError):
        display, address = '', ''
    try:
        date = parsedate_to_datetime(fields('Date'))
        if date.tzinfo is None:
            date = date.replace(tzinfo=timezone.utc)
        stamp = int(date.timestamp())
    except (ValueError, OverflowError, TypeError, OSError):
        stamp = 0 if for_print else int(time.time())
    flags = {x.lower() for x in flags}
    return {'remoteId': remote_id, 'sender': display or address or author or '未知发件人',
            'senderEmail': address, 'recipients': fields('To'), 'cc': fields('Cc'),
            'subject': fields('Subject') or '（无主题）', 'timestamp': stamp,
            'messageId': fields('Message-ID'), 'unread': b'\\seen' not in flags,
            'starred': b'\\flagged' in flags, 'attachments': [], 'body': ''}


def _parts(m: Message):
    if m.get_content_maintype() == 'multipart' and m.is_multipart():
        for child in m.get_payload():
            yield from _parts(child)
    else:
        yield m


def _mime(raw: bytes, remote_id: str, flags=(), index=None, *, for_print=False):
    if len(raw) > MAX_RAW:
        raise _MailError('邮件超过 32 MiB 下载限制。')
    rules = policy.compat32.clone(raise_on_defect=True) if for_print else policy.compat32
    msg = BytesParser(policy=rules).parsebytes(raw)
    if for_print and not any(k in msg for k in ('From', 'To', 'Cc', 'Subject', 'Date',
                                                'Message-ID', 'Content-Type', 'MIME-Version')):
        raise _MailError('未找到有效的 EML 邮件头。')
    out = _metadata(msg, remote_id, flags, for_print=for_print)
    choices = {}
    for part in _parts(msg):
        typ = part.get_content_type()
        filename = part.get_filename()
        if typ in ('text/plain', 'text/html') and not filename and \
                part.get_content_disposition() != 'attachment':
            choices.setdefault(typ, part)
            continue
        i = len(out['attachments'])
        data = part.get_payload(decode=True)
        if data is None:
            nested = part.get_payload()
            data = b''.join(x.as_bytes() for x in nested) if isinstance(nested, list) else b''
        if i == index:
            return data
        out['attachments'].append({'name': _name(filename, i), 'size': len(data)})
    if index is not None:
        raise _MailError('找不到该附件，请重新同步邮件。')
    for kind in ('text/plain', 'text/html'):
        part = choices.get(kind)
        if part is None:
            continue
        out['body'] = _text(part.get_payload(decode=True) or b'', part.get_content_charset(),
                            part.get_content_type(), for_print=for_print)
        if not for_print or out['body'].strip():
            break
    return out


def printable_message(raw: bytes) -> dict:
    """Print only plain text and attachment metadata. Keep cache state private."""
    try:
        message = _mime(raw, '', for_print=True)
    except (MessageError, ValueError, TypeError, LookupError, RecursionError,
            AssertionError, IndexError, AttributeError):
        raise _MailError('EML 邮件格式无效或内容不完整，无法打印。') from None
    return {key: message[key] for key in ('subject', 'sender', 'senderEmail', 'recipients',
                                          'cc', 'timestamp', 'body', 'attachments')}


def _pop_index(c):
    try:
        lines = c.uidl()[1]
    except poplib.error_proto:
        raise _MailError('该 POP3 服务器不支持 UIDL，无法可靠识别新邮件。') from None
    result = {}
    for line in lines:
        parts = line.split()
        if len(parts) != 2 or not parts[0].isdigit() or not re.fullmatch(rb'[!-~]{1,512}', parts[1]):
            raise poplib.error_proto('Bad UIDL entry')
        num, remote = int(parts[0]), 'pop3:' + parts[1].decode('ascii')
        if num in result or num <= 0 or len(result) >= MAX_INDEX:
            raise poplib.error_proto('Bad UIDL index')
        result[num] = remote
    if len(result) != len(set(result.values())):
        raise _MailError('POP3 服务器返回重复 UIDL，已停止本次同步。')
    return result


def _pop_sizes(c, pending, total):
    if len(pending) == 1 and total > 128:
        # Don't fetch the entire size table to download one new message.
        number = pending[0][0]
        try:
            fields = c.list(number).split()
            if len(fields) >= 3 and fields[1] == str(number).encode() and fields[2].isdigit():
                return {number: int(fields[2])}
        except poplib.error_proto:
            pass
    return {int(n): int(size) for n, size in (line.split()[:2] for line in c.list()[1])}


def _pop_groups(pending, sizes, pipeline):
    group = []
    for number, rid in pending:
        if number not in sizes:
            raise _MailError('POP3 邮件列表不完整，请稍后重试。')
        if not pipeline or sizes[number] > 256 * 1024:
            if group:
                yield group
                group = []
            yield [(number, rid)]
            continue
        group.append((number, rid))
        if len(group) == 8:
            yield group
            group = []
    if group:
        yield group


def _pop_receive(c, known, emit, limit, progress=None):
    index = _pop_index(c)
    pending = [(n, rid) for n, rid in sorted(index.items(), reverse=True)
               if rid not in known]
    if not pending:
        return False
    page = pending[:limit]
    if progress:
        progress(f'正在收取 {len(page)} 封邮件…')
    sizes = _pop_sizes(c, page, len(index))
    pipeline = False
    if len(page) > 2:
        with suppress(poplib.error_proto, UnicodeError, IndexError):
            pipeline = any(k.upper() == 'PIPELINING' for k in c.capa())
    for group in _pop_groups(page, sizes, pipeline):
        if len(group) > 1:
            # The server promises ordered replies. Read only one message into
            # memory at a time. Any framing error discards the whole connection.
            for n, _ in group:
                c._putcmd(f'RETR {n}')
        for n, rid in group:
            if sizes[n] > MAX_RAW:
                try:
                    header = b'\r\n'.join(c.top(n, 0)[1])
                except poplib.error_proto:
                    header = b''
                m = _oversized(header, rid)
            else:
                try:
                    reply = c._getlongresp() if len(group) > 1 else c.retr(n)
                    raw = b'\r\n'.join(reply[1]) + b'\r\n'
                    m = _parse_raw(raw, rid)
                except _MailError:
                    # An inaccurate LIST response can leave RETR unread. Keep
                    # this UIDL, then resume on a fresh connection next batch.
                    emit(_oversized(b'', rid))
                    return True
            emit(m)
    return len(pending) > limit


def _oversized(header, rid, flags=()):
    m = _metadata(BytesHeaderParser().parsebytes(header), rid, flags)
    m['body'] = TOO_LARGE
    return m


def _parse_raw(raw, rid, flags=()):
    try:
        return _mime(raw, rid, flags)
    except (ValueError, TypeError, LookupError, RecursionError, AssertionError, MessageError):
        # A single malformed MIME tree must not permanently block the mailbox.
        head = raw.partition(b'\r\n\r\n')[0][:128 * 1024]
        m = _metadata(BytesHeaderParser().parsebytes(head), rid, flags)
        m['body'] = UNREADABLE
        return m


# imaplib returns each FETCH response as zero or more (prefix, literal)
# tuples followed by a final bytes line. Preserve literals as opaque bytes,
# including filenames, and never interpret text inside them as IMAP syntax.
_TOKEN = re.compile(rb'"(?:\\.|[^"\\])*"|[()]|[^\s()"]+')
_LIT = re.compile(rb'\{\d+\}$')
_BAD_TREE = (_StructureError, ValueError, TypeError, KeyError, AttributeError,
             IndexError, RecursionError, LookupError)


def _fetch_rows(data):
    stack = [[]]
    for row in data:
        if row is None:
            continue
        literal = isinstance(row, tuple)
        line = _LIT.sub(b'', row[0]) if literal else row
        for token in _TOKEN.findall(line):
            if token == b'(':
                if len(stack) > 48:
                    raise _StructureError()
                stack.append([])
            elif token == b')':
                if len(stack) < 2:
                    raise _StructureError()
                sublist = stack.pop()
                stack[-1].append(sublist)
            elif token.startswith(b'"'):
                stack[-1].append(re.sub(rb'\\(.)', rb'\1', token[1:-1]))
            else:
                stack[-1].append(None if token.upper() == b'NIL' else token)
        if literal:
            stack[-1].append(row[1])
        else:
            if len(stack) != 1 or len(stack[0]) != 2:
                raise _StructureError()
            values = stack[0][1]
            record = {k.upper(): v for k, v in zip(values[::2], values[1::2], strict=True)}
            if b'UID' in record:
                yield int(record[b'UID']), record
            stack = [[]]
    if stack != [[]]:
        raise _StructureError()


def _fetch(c, uids, items):
    status, data = c.uid('FETCH', ','.join(str(n) for n in uids), f'({items})')
    if status != 'OK':
        raise _StructureError()
    return dict(_fetch_rows(data))


def _params(pairs):
    pairs = pairs or []
    return {k.lower(): _decode(v) if v else ''
            for k, v in zip(pairs[::2], pairs[1::2], strict=True)}


def _filename(params, key):
    if key in params:
        return params[key]
    # RFC 2231 continuations or percent-encoded non-ASCII filenames.
    header = Message()
    header['Content-Disposition'] = 'attachment'
    for k, v in params.items():
        if k.startswith(key + b'*'):
            header.set_param(k.decode('ascii'), v, header='Content-Disposition')
    return header.get_param(key.decode('ascii'), '', header='Content-Disposition')


def _structure(tree, prefix=''):
    """Yield MIME part descriptors from RFC 3501 BODYSTRUCTURE."""
    if isinstance(tree[0], list):
        for i, child in enumerate(tree):
            if not isinstance(child, list):
                break
            yield from _structure(child, f'{prefix}.{i+1}' if prefix else str(i+1))
        return
    typ = (tree[0] + b'/' + tree[1]).lower().decode('ascii')
    params = _params(tree[2])
    pos = 9 if typ.startswith('text/') else 11 if typ == 'message/rfc822' else 8
    disposition = tree[pos] if len(tree) > pos and tree[pos] else [b'', None]
    filename = _filename(_params(disposition[1]), b'filename') or _filename(params, b'name')
    if isinstance(filename, tuple):
        from email.utils import collapse_rfc2231_value
        filename = collapse_rfc2231_value(filename)
    yield {'section': prefix or '1', 'type': typ, 'charset': params.get(b'charset'),
           'encoding': tree[5].lower(), 'size': int(tree[6]), 'name': filename,
           'body': typ in ('text/plain', 'text/html') and not filename and
           disposition[0].lower() != b'attachment'}


def _imap_parts(row, index=None):
    choices, attachments = {}, []
    for part in _structure(row[b'BODYSTRUCTURE']):
        if part['body']:
            choices.setdefault(part['type'], part)
        else:
            attachments.append(part)
            if index == len(attachments) - 1:
                break
    return choices.get('text/plain') or choices.get('text/html'), attachments


def _prefetch_parts(c, batch, rows):
    """Share one PEEK per common body section within this header batch."""
    parts, groups = {}, {}
    for uid in batch:
        try:
            body, attachments = _imap_parts(rows[uid])
        except _BAD_TREE:
            continue
        parts[uid] = body, attachments
        # Bound the combined advertised size. Large or clipped bodies keep
        # their individual fetch and are never retained in a batch.
        if body and 0 < body['size'] <= MAX_TEXT_WIRE // len(batch):
            groups.setdefault(body['section'], {})[uid] = body
    for section, bodies in groups.items():
        if len(bodies) < 2:
            continue
        try:
            results = _fetch(c, bodies.keys(), f'UID BODY.PEEK[{section}]')
        except imaplib.IMAP4.abort:
            raise
        except (imaplib.IMAP4.error, *_BAD_TREE):
            continue  # retry individually on servers rejecting grouped PEEK
        key = f'BODY[{section}]'.encode()
        for uid, body in bodies.items():
            row = results.get(uid, {})
            data = row.get(key, row.get(key + b'<0>'))
            if isinstance(data, bytes):
                body['prefetched'] = data
    return parts


def _imap_part(c, uid, part, *, binary=False):
    is_body = part['body']
    if not is_body and part['size'] > MAX_RAW:
        raise _MailError('附件超过 32 MiB 下载限制。')
    section = part['section']
    clip = is_body and part['size'] > MAX_TEXT_WIRE
    suffix = f'<0.{MAX_TEXT_WIRE}>' if clip else ''
    data = part.get('prefetched')
    if data is None:
        row = _fetch(c, [uid], f'UID BODY.PEEK[{section}]{suffix}')[uid]
        key = f'BODY[{section}]'.encode()
        data = row.get(key, row.get(key + b'<0>'))
    if not isinstance(data, bytes):
        raise _StructureError()
    enc = part['encoding']
    if enc == b'base64':
        data = base64.b64decode(data + b'===')
    elif enc == b'quoted-printable':
        data = quopri.decodestring(data)
    elif enc not in (b'7bit', b'8bit', b'binary'):
        raise _StructureError()
    return _text(data, part['charset'], part['type'], clip) if is_body and not binary else data


def _imap_message(c, uid, rid, row=None, index=None, *, parts=None):
    if row is not None:
        try:
            msg = _metadata(BytesHeaderParser().parsebytes(row[b'BODY[HEADER]']), rid,
                            row.get(b'FLAGS', []))
            body, attachments = parts or _imap_parts(row, index)
            for i, part in enumerate(attachments):
                if index == i:
                    return _imap_part(c, uid, part)
                size = part['size']
                if part['encoding'] == b'base64':
                    size = size * 3 // 4  # encoded octets give an upper estimate
                msg['attachments'].append({'name': _name(part['name'], i), 'size': size})
            if index is not None:
                raise _StructureError()
            if body is not None and body['size']:
                msg['body'] = _imap_part(c, uid, body)
            return msg
        except _BAD_TREE:
            pass

    # Unusual MIME structure or a server without usable BODYSTRUCTURE.
    if row is None or b'RFC822.SIZE' not in row:
        row = _fetch(c, [uid], 'UID FLAGS RFC822.SIZE BODY.PEEK[HEADER]').get(uid)
    if not row:
        if index is not None:
            raise _MailError('原始邮件已不在服务器收件箱中。')
        return None
    flags = row.get(b'FLAGS', [])
    if int(row[b'RFC822.SIZE']) > MAX_RAW:
        if index is not None:
            raise _MailError('邮件超过 32 MiB 下载限制。')
        return _oversized(row.get(b'BODY[HEADER]', b''), rid, flags)
    raw = _fetch(c, [uid], 'UID BODY.PEEK[]')[uid][b'BODY[]']
    return _parse_raw(raw, rid, flags) if index is None else _mime(raw, rid, flags, index)


def _validity(c):
    value = c.response('UIDVALIDITY')[1][-1]
    if value is None:
        value = getattr(c, '_mail_validity', None)
    if not isinstance(value, bytes) or not value.isdigit() or len(value) > 10 or not 0 < int(value) < 2**32:
        raise _MailError('服务器未提供有效的 UIDVALIDITY，无法可靠同步。')
    c._mail_validity = value
    return int(value)


def _check_flag_mailbox(c, validity):
    if 'UIDNOTSTICKY' in c.untagged_responses:
        raise _MailError('服务器未提供稳定的邮件编号，已停止同步已读和星标。')
    if type(validity) is not int or _validity(c) != validity:
        raise _MailError('收件箱的 UIDVALIDITY 已改变，已停止同步旧邮件的标记。')


def flag_writer(c, validity):
    """Upgrade EXAMINE to SELECT on the first write, without CLOSE or EXPUNGE."""
    _check_flag_mailbox(c, validity)
    if c.is_readonly:
        # SELECT clears server responses. The new selection must supply its own
        # UIDVALIDITY, even when it is selecting the same mailbox by name.
        c._mail_validity = None
        try:
            status, _ = c.select('INBOX', readonly=False)
        except imaplib.IMAP4.readonly:
            raise _MailError('IMAP 收件箱为只读，无法上传已读或星标。') from None
        except imaplib.IMAP4.abort:
            raise
        except imaplib.IMAP4.error:
            status = 'BAD'
        if status != 'OK':
            raise _MailError('无法以可写方式打开 IMAP 收件箱，请检查邮箱权限。')
        _check_flag_mailbox(c, validity)
    if c.state != 'SELECTED' or c.is_readonly or 'READ-ONLY' in c.untagged_responses:
        raise _MailError('IMAP 收件箱为只读，无法上传已读或星标。')


def _flag_uids(uids):
    try:
        batch = () if isinstance(uids, (bytes, bytearray, str)) else tuple(islice(uids, 201))
    except TypeError:
        raise _MailError('无效的 IMAP 邮件编号。') from None
    if not 1 <= len(batch) <= 200 or any(type(n) is not int or not 0 < n < 2**32 for n in batch):
        raise _MailError('无效的 IMAP 邮件编号或批量大小。')
    return tuple(dict.fromkeys(batch))


def write_flags(c, validity, uids, key, value):
    """Mutate exactly one system flag. Never replace unrelated flags or keywords."""
    batch = _flag_uids(uids)
    if key not in ('unread', 'starred') or type(value) is not bool:
        raise _MailError('无效的 IMAP 邮件标记。')
    flag, add = (r'\Seen', not value) if key == 'unread' else (r'\Flagged', value)
    flag_writer(c, validity)
    permanent = c.untagged_responses.get('PERMANENTFLAGS') or c.untagged_responses.get('FLAGS')
    if permanent:
        allowed = permanent[-1]
        if not isinstance(allowed, bytes) or flag.lower().encode() not in allowed.strip(b'() ').lower().split():
            raise _MailError('IMAP 服务器不支持保存此邮件标记。')
    try:
        status, _ = c.uid('STORE', ','.join(map(str, batch)),
                          '+FLAGS.SILENT' if add else '-FLAGS.SILENT', f'({flag})')
    except imaplib.IMAP4.readonly:
        raise _MailError('IMAP 收件箱为只读，无法上传已读或星标。') from None
    except imaplib.IMAP4.abort:
        raise
    except imaplib.IMAP4.error:
        status = 'BAD'
    if status != 'OK':
        raise _StoreRefused('IMAP 服务器拒绝修改已读或星标，请检查邮箱权限。')
    _check_flag_mailbox(c, validity)


def fetch_flags(c, validity, uids):
    """Only return flags addressed by a requested UID in this mailbox generation."""
    batch = _flag_uids(uids)
    _check_flag_mailbox(c, validity)
    c.response('FETCH')  # Drop any unsolicited responses buffered before this request.
    try:
        rows = _fetch(c, batch, 'UID FLAGS')
        _check_flag_mailbox(c, validity)
        result = {}
        for uid in batch:
            if uid not in rows:
                continue  # A vanished UID produces no FETCH row, even on tagged OK.
            flags = rows[uid].get(b'FLAGS')
            if rows[uid][b'UID'] != str(uid).encode() or not isinstance(flags, list):
                raise _StructureError()
            names = {flag.lower() for flag in flags}
            result[uid] = (b'\\seen' not in names, b'\\flagged' in names)
        return result
    except imaplib.IMAP4.abort:
        raise
    except (imaplib.IMAP4.error, *_BAD_TREE):
        raise _MailError('无法读取 IMAP 已读和星标状态，请稍后重试。') from None


def _imap_headers(c, uids):
    try:
        return _fetch(c, uids, 'UID FLAGS RFC822.SIZE BODYSTRUCTURE BODY.PEEK[HEADER]')
    except imaplib.IMAP4.abort:
        raise
    except (imaplib.IMAP4.error, *_BAD_TREE):
        return {}


def _imap_receive(c, known, emit, limit):
    validity = _validity(c)
    prefix = f'imap:{validity}:'
    # This search covers the previous notices. Preserve newer ones for IDLE.
    c.response('EXISTS')
    c.response('EXPUNGE')
    c.response('FETCH')
    status, data = c.uid('SEARCH', None, 'ALL')
    if status != 'OK' or not data or data[0] is None:
        raise _MailError('无法获取 IMAP 收件箱列表。')
    uids = sorted({int(n) for n in data[0].split()}, reverse=True)
    # Reuse this exact scan for flags, without touching any other UID generation.
    c._mail_scan = (validity, uids)
    # Some servers unconditionally repeat the current count during SEARCH.
    # Do not let a stale count trigger a tight search/IDLE loop.
    c._search_count = str(len(uids)).encode('ascii')
    pending = [n for n in uids if prefix + str(n) not in known]
    for i in range(0, min(limit, len(pending)), 12):
        batch = pending[i:min(i+12, limit)]
        rows = _imap_headers(c, batch)
        parts = _prefetch_parts(c, batch, rows)
        for uid in batch:
            item = _imap_message(c, uid, prefix + str(uid), rows.get(uid), parts=parts.get(uid))
            if item is not None:
                emit(item)
    return len(pending) > limit


def receive(account: dict, known: set[str], emit: Callable[[dict], None], limit=100,
            *, progress=None, session=None) -> bool:
    """Emit unseen messages newest first. True indicates another page."""
    with (nullcontext(session) if session is not None else _incoming(account, progress=progress)) as c:
        if progress:
            progress('正在检查新邮件…')
        limit = max(1, int(limit))
        if account['protocol'] == 'pop3':
            return _pop_receive(c, known, emit, limit, progress)
        return _imap_receive(c, known, emit, limit)


def _pop_original(c, remote_id):
    for number, rid in _pop_index(c).items():
        if rid == remote_id:
            # poplib already removed dot-stuffing and the line terminators.
            lines = c.retr(number)[1]
            if not lines:
                raise _MailError('服务器没有返回邮件原文。')
            raw = b'\r\n'.join(lines) + b'\r\n'
            if len(raw) > MAX_RAW:
                raise _MailError('邮件超过 32 MiB 下载限制。')
            return raw
    raise _MailError('原始邮件已不在服务器收件箱中。')


def _original_uid(c, remote_id):
    match = re.fullmatch(r'imap:([1-9][0-9]{0,9}):([1-9][0-9]{0,9})', remote_id)
    if not match or int(match[2]) >= 2**32:
        raise _MailError('无法识别原始邮件的 IMAP 编号。')
    validity, uid = map(int, match.groups())
    if 'UIDNOTSTICKY' in c.untagged_responses or _validity(c) != validity:
        raise _MailError('收件箱编号已改变或不稳定，无法确认原始邮件。')
    return validity, uid


def original_message(account: dict, remote_id: str, *, progress=None) -> bytes:
    """Retrieve unparsed MIME. The IMAP session uses EXAMINE throughout."""
    with _incoming(account, progress=progress) as c:
        if progress:
            progress('正在下载原始邮件…')
        if account['protocol'] == 'pop3':
            return _pop_original(c, remote_id)
        validity, uid = _original_uid(c, remote_id)
        # _LiteralLimit bounds the response before imaplib allocates the body.
        row = _fetch(c, [uid], 'UID RFC822.SIZE BODY.PEEK[]').get(uid)
        if not row:
            raise _MailError('原始邮件已不在服务器收件箱中。')
        if _validity(c) != validity or 'UIDNOTSTICKY' in c.untagged_responses:
            raise _MailError('下载期间收件箱编号已改变，无法确认原始邮件。')
        raw = row.get(b'BODY[]')
        if not isinstance(raw, bytes) or not raw or row.get(b'RFC822.SIZE') != str(len(raw)).encode():
            raise _MailError('服务器返回的邮件原文不完整。')
        if len(raw) > MAX_RAW:
            raise _MailError('邮件超过 32 MiB 下载限制。')
        return raw


def reply_format(account, remote_id, *, progress=None):
    """Request the quoting format only when composing a reply."""
    with _incoming(account, progress=progress) as c:
        if progress:
            progress('正在读取原邮件格式…')
        source = ''
        if account['protocol'] == 'pop3':
            headers = BytesParser(policy=policy.compat32).parsebytes(_pop_original(c, remote_id))
            for part in _parts(headers):
                if (part.get_content_type() == 'text/html' and not part.get_filename() and
                        part.get_content_disposition() != 'attachment'):
                    data = part.get_payload(decode=True) or b''
                    if len(data) <= replyhtml.MAX_HTML:
                        source = _decode(data, part.get_content_charset())
                    break
        else:
            validity, uid = _original_uid(c, remote_id)
            row = _imap_headers(c, [uid]).get(uid)
            if not row:
                raise _MailError('原始邮件已不在服务器收件箱中。')
            headers = BytesHeaderParser(policy=policy.compat32).parsebytes(row[b'BODY[HEADER]'])
            if row.get(b'BODYSTRUCTURE'):
                for part in _structure(row[b'BODYSTRUCTURE']):
                    if part['body'] and part['type'] == 'text/html':
                        # Allow MIME encoding overhead without fetching attachments
                        # or using a truncated quote.
                        if 0 < part['size'] <= replyhtml.MAX_HTML * 3:
                            data = _imap_part(c, uid, part, binary=True)
                            if len(data) <= replyhtml.MAX_HTML:
                                source = _decode(data, part['charset'])
                        break
            if _validity(c) != validity or 'UIDNOTSTICKY' in c.untagged_responses:
                raise _MailError('下载期间收件箱编号已改变，无法确认原始邮件。')
    fragment = replyhtml.safe_fragment(source)
    text = _text(fragment.encode(), 'utf-8', 'text/html', for_print=True) if fragment else ''
    refs = replyhtml.reference_ids(headers.get('References'), headers.get('In-Reply-To'))
    return {"html": fragment, "text": text, "references": " ".join(refs)}


def attachment(account: dict, remoteId: str, index: int) -> bytes:
    """Resolve a stable UID again rather than trusting a stale sequence number."""
    if not isinstance(index, int) or index < 0:
        raise _MailError('附件序号无效。')
    with _incoming(account) as c:
        if account['protocol'] == 'pop3':
            return _mime(_pop_original(c, remoteId), remoteId, index=index)
        else:
            fields = remoteId.split(':')
            if len(fields) == 3 and fields[:2] == ['imap', str(_validity(c))]:
                uid = int(fields[2])
                return _imap_message(c, uid, remoteId, _imap_headers(c, [uid]).get(uid), index)
    raise _MailError('原始邮件已不在服务器收件箱中，无法下载附件。')


def _has_buffered(c):
    # select() cannot see bytes already buffered by TLS or makefile().
    timeout = c.sock.gettimeout()
    try:
        c.sock.setblocking(False)
        return bool(c.file.peek(1))
    except (BlockingIOError, ssl.SSLWantReadError):
        return False
    finally:
        c.sock.settimeout(timeout)


def _mailbox_changed(c):
    if 'EXPUNGE' in c.untagged_responses or 'FETCH' in c.untagged_responses:
        return True
    exists = c.untagged_responses.get('EXISTS')
    if exists and exists[-1] == getattr(c, '_search_count', None):
        c.response('EXISTS')
        return False
    return bool(exists)


def _idle_wait(c, timeout, wake):
    # imaplib did not expose IDLE before Python 3.14. Keep all use of
    # private command framing here, on the selected INBOX connection.
    if _mailbox_changed(c):
        return True
    if not getattr(c, '_idle_supported', False):
        status, caps = c.capability()
        if status != 'OK' or not caps[0] or b'IDLE' not in caps[0].upper().split():
            return None
        c._idle_supported = True
    tag = c._new_tag()
    c.send(tag + b' IDLE\r\n')
    while c._get_response() is not None:  # wait for '+ idling'
        c._check_bye()
        if c.tagged_commands[tag] is not None:
            del c.tagged_commands[tag]
            return None
    deadline = time.monotonic() + min(28 * 60, timeout)
    while not (wake and wake.is_set()):
        if _mailbox_changed(c):
            break
        delay = deadline - time.monotonic()
        if delay <= 0:
            break
        if _has_buffered(c) or select.select([c.sock], [], [], min(delay, .25))[0]:
            c._get_response()
            c._check_bye()
            if c.tagged_commands[tag] is not None:
                del c.tagged_commands[tag]
                return None
    c.send(b'DONE\r\n')
    c._command_complete('IDLE', tag)
    return _mailbox_changed(c)


def idle(account: dict, timeout: int, wake=None, *, session=None) -> bool | None:
    if account['protocol'] != 'imap':
        return None
    if timeout <= 0 or (wake and wake.is_set()):
        return False
    if session is not None:
        return _idle_wait(session, timeout, wake)
    with imap_session(account) as c:
        c.response('EXISTS')
        return _idle_wait(c, timeout, wake)


def _addresses(value: str):
    if re.search(r'[\r\n\0]', value):
        raise _MailError('邮件地址含有非法字符。')
    addresses = []
    for name, address in getaddresses([value.replace('；', ',').replace(';', ',')]):
        try:
            parsed = Address(name, addr_spec=address)
            if not parsed.domain or not parsed.username:
                raise ValueError()
        except (ValueError, IndexError, MessageError):
            raise _MailError('邮件地址格式不正确，请用逗号分隔多个地址。') from None
        addresses.append(parsed)
    return addresses


def add_attachments(msg, message, *, reconstruct=False):
    """Use the same names, types and limits for SMTP and local EML copies."""
    remaining = MAX_SEND
    for i, spec in enumerate(message.get('attachments', [])):
        path = Path(spec.get('path') or '')
        try:
            if not path.is_file() or (reconstruct and not path.is_absolute()):
                raise FileNotFoundError()
            if path.stat().st_size > remaining:
                raise _MailError('附件合计不能超过 20 MiB。')
            with path.open('rb') as f:
                before = os.fstat(f.fileno())
                payload = f.read(remaining + 1)
                after = os.fstat(f.fileno())
        except OSError:
            raise _MailError('无法读取原附件，请检查文件和访问权限。') from None
        remaining -= len(payload)
        if remaining < 0:
            raise _MailError('附件合计不能超过 20 MiB。')
        if before.st_mtime_ns != after.st_mtime_ns or len(payload) != after.st_size:
            raise _MailError('读取期间附件已变化，请重试。')
        digest = hashlib.sha256(payload).hexdigest()
        if reconstruct:
            if 'sha256' in spec:
                unchanged = digest == spec['sha256']
            elif 'mtimeNs' in spec:
                unchanged = after.st_mtime_ns == spec['mtimeNs']
            else:
                # Older records only kept the size and a second-resolution date.
                unchanged = int(after.st_mtime) <= message['timestamp']
            if not unchanged or len(payload) != spec.get('size'):
                raise _MailError('原附件已变化，无法重建完整邮件。')
        else:
            # The sent copy stores a fingerprint of the exact bytes submitted.
            spec.update(size=len(payload), sha256=digest)
        name = _name(spec.get('name') or path.name, i)
        typ = mimetypes.guess_file_type(name)[0] or 'application/octet-stream'
        major, minor = typ.split('/', 1)
        msg.add_attachment(payload, maintype=major, subtype=minor, filename=name)


def send(account: dict, message: dict, *, progress=None) -> str:
    sender = _addresses(account['email'])
    to = _addresses(message.get('recipients', ''))
    cc = _addresses(message['cc']) if message.get('cc', '').strip() else []
    if len(sender) != 1 or not to:
        raise _MailError('请检查发件人和收件人地址。')
    msg = EmailMessage(policy=policy.SMTP)
    msg['From'] = Address(_header(account.get('name')), addr_spec=sender[0].addr_spec)
    msg['To'] = to
    if cc:
        msg['Cc'] = cc
    subject = message.get('subject', '')
    if re.search(r'[\r\n\0]', subject):
        raise _MailError('邮件主题不能含有换行符。')
    msg['Subject'] = subject
    msg['Date'] = formatdate(localtime=True)
    msg['Message-ID'] = make_msgid(domain=sender[0].domain)
    replyhtml.add_thread_headers(msg, message)
    replyhtml.set_body(msg, message)
    add_attachments(msg, message)
    recipients = list(dict.fromkeys(x.addr_spec for x in to + cc))
    with _smtp(account, progress=progress) as c:
        if progress:
            progress('正在提交邮件…')
        try:
            refused = c.send_message(msg, from_addr=sender[0].addr_spec, to_addrs=recipients)
        except (smtplib.SMTPServerDisconnected, TimeoutError, ConnectionError):
            raise _MailError('连接中断，投递结果未知。请先核对收件情况，避免重复发送。') from None
        if refused:
            raise _MailError('部分收件人已被拒绝，其他收件人可能已收到。请勿直接重复发送。')
        if progress:
            progress('服务器已接收，正在保存副本…')
    return str(msg['Message-ID'])
