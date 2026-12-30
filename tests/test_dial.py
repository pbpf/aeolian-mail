# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Deterministic DNS and TCP fixtures. No real sockets or sleeps."""
import errno
import socket
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'worker'))
import dial


class DialTests(unittest.TestCase):
    def setUp(self):
        self.now = 0
        self.live = {}
        self.attempts = []
        self.timing = {}
        self.v6 = (socket.AF_INET6, socket.SOCK_STREAM, 6, '', ('2001:db8::1', 995, 0, 0))
        self.v4 = (socket.AF_INET, socket.SOCK_STREAM, 6, '', ('192.0.2.1', 995))
        self.another = (*self.v6[:4], ('2001:db8::2', 995, 0, 0))
        self.addresses = [self.v6, self.another, self.v4]
        self.enterContext(patch.object(dial, 'monotonic', lambda: self.now))
        self.enterContext(patch.object(dial.socket, 'getaddrinfo', self.resolve))
        self.make_socket = self.enterContext(patch.object(dial.socket, 'socket'))
        selector = self.enterContext(patch.object(dial, 'DefaultSelector')).return_value.__enter__.return_value
        selector.get_map.return_value = self.live
        selector.register.side_effect = lambda s, event: self.live.update({s: SimpleNamespace(fileobj=s)})
        selector.unregister.side_effect = self.live.pop
        selector.select.side_effect = self.poll

    def resolve(self, host, port, **kwargs):
        self.now += .125
        return self.addresses

    def poll(self, delay):
        self.now = min(self.now + delay, min(sock.ready for sock in self.live))
        return [(key, dial.EVENT_WRITE) for sock, key in self.live.items() if sock.ready <= self.now]

    def candidate(self, delay=float('inf'), result=0, initial=errno.EINPROGRESS):
        sock = Mock()
        def start(address):
            self.attempts.append((address, self.now))
            sock.ready = self.now + delay
            return initial
        sock.connect_ex.side_effect = start
        sock.getsockopt.return_value = result
        return sock

    def connect(self, *sockets):
        self.make_socket.side_effect = sockets
        return dial.connect('mail.example.test', 995, 25, timing=self.timing)

    def test_blocked_ipv6_does_not_delay_ipv4_for_full_timeout(self):
        slow, ok = self.candidate(), self.candidate(.125)
        self.assertIs(self.connect(slow, ok), ok)
        self.assertEqual(self.attempts, [(self.v6[-1], .125), (self.v4[-1], .375)])
        self.assertEqual(self.timing, {'dns': .125, 'tcp': .375})
        ok.settimeout.assert_called_once_with(25)
        ok.close.assert_not_called()
        slow.close.assert_called_once()

    def test_immediate_and_async_failures_advance_without_delay(self):
        bad = self.candidate(initial=errno.ENETUNREACH)
        refused = self.candidate(.125, errno.ECONNREFUSED)
        ok = self.candidate(0, initial=0)
        self.assertIs(self.connect(bad, refused, ok), ok)
        self.assertEqual([t for _, t in self.attempts], [.125, .125, .25])
        bad.close.assert_called_once()
        refused.close.assert_called_once()
        ok.close.assert_not_called()

    def test_one_deadline_for_all_candidates(self):
        sockets = [self.candidate() for _ in self.addresses]
        with self.assertRaises(TimeoutError):
            self.connect(*sockets)
        self.assertEqual(self.timing['tcp'], 25)
        for sock in sockets:
            sock.close.assert_called_once()

    def test_resolver_preference_and_simultaneous_success(self):
        self.addresses = [self.v4, self.v4, self.v6]
        first, other = self.candidate(.5), self.candidate(.25)
        self.assertIs(self.connect(first, other), first)
        self.assertEqual([a for a, _ in self.attempts], [self.v4[-1], self.v6[-1]])
        first.close.assert_not_called()
        other.close.assert_called_once()

    def test_last_failure_propagates(self):
        self.addresses = [self.v4]
        refused = self.candidate(.125, errno.ECONNREFUSED)
        with self.assertRaises(ConnectionRefusedError):
            self.connect(refused)
        refused.close.assert_called_once()

    def test_no_addresses(self):
        self.addresses = []
        with self.assertRaises(socket.gaierror):
            self.connect()
        self.assertEqual(self.timing, {'dns': .125})
        self.make_socket.assert_not_called()
