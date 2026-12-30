# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Race only TCP handshakes. The caller performs TLS and login once."""
import errno
import os
import socket
from collections import deque
from contextlib import suppress
from selectors import DefaultSelector, EVENT_WRITE
from time import monotonic

STAGGER = 0.25


def _start(selector, address):
    family, kind, proto, _, target = address
    sock = socket.socket(family, kind, proto)
    try:
        sock.setblocking(False)
        code = sock.connect_ex(target)
        if code not in (0, errno.EINPROGRESS, errno.EWOULDBLOCK, errno.EINTR):
            raise OSError(code, os.strerror(code))
        selector.register(sock, EVENT_WRITE)
    except BaseException:
        sock.close()
        raise


def connect(host, port, timeout, *, timing=None):
    """Prefer the resolver's first address, then try the other family promptly."""
    started = monotonic()
    try:
        addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    finally:
        resolved = monotonic()
        if timing is not None:
            timing['dns'] = resolved - started
    if not addresses:
        raise socket.gaierror(socket.EAI_NONAME, 'No stream addresses')
    addresses = list(dict.fromkeys(addresses))
    for index, address in enumerate(addresses):
        if address[0] != addresses[0][0]:
            addresses.insert(1, addresses.pop(index))
            break

    remaining = deque(addresses)
    deadline, next_try = resolved + timeout, resolved
    with DefaultSelector() as selector:
        try:
            while remaining or selector.get_map():
                now = monotonic()
                if now >= deadline:
                    raise TimeoutError('TCP connection timed out')
                if remaining and now >= next_try:
                    try:
                        _start(selector, remaining.popleft())
                    except OSError as exc:
                        last_error = exc
                        continue
                    next_try = now + STAGGER
                until = min(deadline, next_try) if remaining else deadline
                for key, _ in selector.select(max(0, until - monotonic())):
                    sock = key.fileobj
                    code = sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR)
                    if code == 0:
                        sock.settimeout(timeout)
                        selector.unregister(sock)
                        return sock
                    last_error = OSError(code, os.strerror(code))
                    selector.unregister(sock)
                    sock.close()
                    next_try = now
            raise last_error
        finally:
            for key in selector.get_map().values():
                with suppress(OSError):
                    key.fileobj.close()
            if timing is not None:
                timing['tcp'] = monotonic() - resolved
