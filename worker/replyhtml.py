# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Keep passive mail formatting when sending a reply from the text editor."""
from html import escape
from html.parser import HTMLParser
import re
from urllib.parse import urlsplit


MAX_HTML = 512 * 1024
_TAGS = frozenset("""
    a b big blockquote br caption center code dd del div dl dt em font
    h1 h2 h3 h4 h5 h6 hr i li ol p pre s small span strike strong sub sup
    table tbody td tfoot th thead tr u ul
""".split())
_VOID = {'br', 'hr'}
_BLOCKED = {'head', 'script', 'style', 'iframe', 'object', 'applet', 'template',
            'svg', 'math', 'noscript', 'textarea', 'button'}
_COLOR = re.compile(r'(?:#[0-9a-f]{3}|#[0-9a-f]{6}|[a-z]{1,20})', re.I)
_SIZE = re.compile(r'(?:0|[0-9]{1,2}(?:\.[0-9]{1,2})?(?:px|pt|em|ex|%))')
_BORDER = re.compile(r'(?:0|[0-9]{1,2}(?:px|pt) (?:solid|dashed|dotted) ' + _COLOR.pattern + r')', re.I)
_MESSAGE_ID = re.compile(r'<[^<>\s\x00-\x1f\x7f@]{1,200}@[^<>\s\x00-\x1f\x7f@]{1,200}>')
_QUOTE_STYLE = 'margin:0 0 0 .8ex;border-left:1px solid #ccc;padding-left:1ex'


def _link(value):
    if not 0 < len(value) <= 2048 or re.search(r'[\x00-\x20\x7f\\]', value):
        return False
    try:
        url = urlsplit(value)
        return ((url.scheme in ('http', 'https') and bool(url.hostname) and not url.username)
                or (url.scheme == 'mailto' and bool(url.path)))
    except ValueError:
        return False


def _style(value):
    props = []
    for part in value.split(';'):
        name, _, val = part.partition(':')
        name, val = name.strip().lower(), val.strip().lower()
        if ((name in ('color', 'background-color') and _COLOR.fullmatch(val))
                or (name == 'text-align' and val in ('left', 'center', 'right', 'justify'))
                or (name == 'font-style' and val in ('normal', 'italic'))
                or (name == 'font-weight' and val in ('normal', 'bold', '400', '600', '700'))
                or (name == 'white-space' and val in ('normal', 'pre', 'pre-wrap'))
                or (name == 'text-decoration' and val in ('underline', 'line-through'))
                or (name in ('margin-left', 'padding-left', 'font-size') and _SIZE.fullmatch(val))
                or (name in ('border', 'border-left', 'border-bottom') and _BORDER.fullmatch(val))
                or (name == 'border-collapse' and val in ('collapse', 'separate'))):
            props.append(f'{name}:{val}')
    return ';'.join(props)


def _attributes(tag, attrs):
    for name, value in dict(attrs).items():
        if not value or len(value) > 2048:
            continue
        if name == 'style':
            style = _style(value)
            if style:
                yield name, style
        elif name == 'href' and tag == 'a' and _link(value):
            yield name, value
        elif name == 'type' and tag == 'blockquote' and value.lower() == 'cite':
            yield name, 'cite'
        elif name == 'color' and tag == 'font' and _COLOR.fullmatch(value):
            yield name, value
        elif name == 'align' and value.lower() in ('left', 'center', 'right', 'justify'):
            yield name, value
        elif (tag in ('td', 'th', 'table', 'ol') and
              name in ('colspan', 'rowspan', 'border', 'cellpadding', 'cellspacing', 'start') and
              re.fullmatch(r'[0-9]{1,3}', value)):
            yield name, value


class _Fragment(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.tags = []
        self.hidden = []

    def handle_starttag(self, tag, attrs):
        if tag in _BLOCKED:
            self.hidden.append(tag)
        elif not self.hidden and tag in _TAGS:
            fields = ''.join(f' {k}="{escape(v, quote=True)}"' for k, v in _attributes(tag, attrs))
            self.parts.append(f'<{tag}{fields}>')
            if tag not in _VOID:
                if len(self.tags) >= 128:
                    raise ValueError('Mail markup nested too deeply')
                self.tags.append(tag)

    def handle_startendtag(self, tag, attrs):
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_endtag(self, tag):
        if self.hidden:
            if tag == self.hidden[-1]:
                self.hidden.pop()
        elif tag in _TAGS and tag not in _VOID and self.tags and tag in self.tags:
            while self.tags:
                last = self.tags.pop()
                self.parts.append(f'</{last}>')
                if last == tag:
                    break

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(escape(data.replace('\x00', ''), quote=False))

    def fragment(self):
        return ''.join(self.parts + [f'</{t}>' for t in reversed(self.tags)]).strip()


def safe_fragment(source):
    if not isinstance(source, str) or not source or len(source.encode('utf-8')) > MAX_HTML:
        return ''
    parser = _Fragment()
    try:
        parser.feed(source)
        parser.close()
    except (ValueError, AssertionError):
        return ''
    result = parser.fragment()
    return result if len(result.encode('utf-8')) <= MAX_HTML else ''


def reference_ids(*headers):
    """Retain wire-safe ancestors, with the newest IDs at the end."""
    seen = {}
    for header in headers:
        for item in _MESSAGE_ID.findall(str(header or '')[:32768]):
            seen.pop(item, None)
            seen[item] = None
    return list(seen)[-20:]


def add_thread_headers(mail, message):
    parent = str(message.get('inReplyTo') or '')
    if _MESSAGE_ID.fullmatch(parent):
        context = message.get('replyContext') or {}
        mail['In-Reply-To'] = parent
        mail['References'] = ' '.join(reference_ids(context.get('references'), parent))


def _blockquote(cite=''):
    return (f'<blockquote type="cite" style="{_QUOTE_STYLE}">' + cite)


def plain_html(text):
    """Keep typed '>' replies editable, including nested and inline replies."""
    parts, depth = [], 0
    for line in text.split('\n'):
        prefix = re.match(r'^[ \t]*(?:>[ \t]*)+', line)
        level = min(16, prefix[0].count('>')) if prefix else 0
        if level < depth:
            parts.extend(['</blockquote>'] * (depth - level))
        elif level > depth:
            parts.extend([_blockquote()] * (level - depth))
        if prefix:
            line = line[prefix.end():]
        parts.append('<div style="white-space:pre-wrap">' +
                     (escape(line, quote=False) if line else '<br>') + '</div>')
        depth = level
    parts.extend(['</blockquote>'] * depth)
    return ''.join(parts)


def set_body(mail, message, *, text_only=False):
    body = str(message.get('body') or '')
    mail.set_content(body, charset='utf-8', cte='quoted-printable')
    context = message.get('replyContext') or {}
    if text_only or not (context or message.get('inReplyTo')):
        return
    quoted = context.get('quotedText') or ''
    citation = context.get('citation') or ''
    html = None
    if quoted and citation and body.endswith(quoted):
        fragment = safe_fragment(context.get('html'))
        if fragment:
            answer = body[:-len(quoted)].strip('\n')
            html = (plain_html(answer) if answer else '') + plain_html(citation)
            html += _blockquote(fragment) + '</blockquote>'
    if html is None:
        html = plain_html(body)
    mail.add_alternative('<html><body>' + html + '</body></html>', subtype='html',
                         charset='utf-8', cte='quoted-printable')
