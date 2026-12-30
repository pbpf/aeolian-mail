# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test locked metadata without asking a real keyring to unlock."""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"worker"))
import store
import vault


class VaultLockTests(unittest.TestCase):
    def setUp(self):
        self.service = Mock()
        self.secret = Mock()
        self.secret.Service.get_sync.return_value = self.service
        self.secret.Collection.for_alias_sync.return_value = None
        self.item = Mock()
        self.item.get_locked.return_value = True
        # GNOME can match an account while its exact schema attribute is masked.
        self.service.search_sync.side_effect = lambda schema, attrs, *_: (
            [self.item] if schema is None and attrs["account"] == "sample" else [])
        self.enterContext(patch.object(vault, "backend",
                          side_effect=lambda name=vault.SCHEMA: (self.secret, name)))

    def test_automatic_lookup_distinguishes_locked_from_missing(self):
        with self.assertRaisesRegex(store.Problem, "已锁定"):
            vault.read("sample")
        with self.assertRaisesRegex(store.Problem, "无此账户"):
            vault.read("absent")
        self.item.load_secret_sync.assert_not_called()
        self.service.unlock_sync.assert_not_called()

    def test_manual_unlock_requests_only_matching_items(self):
        progress = Mock()
        self.service.unlock_sync.return_value = (1, [self.item])
        vault.unlock(["sample"], progress)
        self.service.unlock_sync.assert_called_once_with([self.item], None)
        progress.assert_called_once_with("等待系统密钥环解锁…")
        self.item.load_secret_sync.assert_not_called()
        self.service.unlock_sync.return_value = (0, [])
        with self.assertRaisesRegex(store.Problem, "已锁定"):
            vault.unlock(["sample"])

    def test_interactive_read_asks_once_then_retries(self):
        with patch.object(vault, "_read", side_effect=[vault.Locked(), ("dummy", "dummy")]) as read, \
             patch.object(vault, "unlock") as unlock:
            self.assertEqual(vault.read("sample", interactive=True), ("dummy", "dummy"))
            unlock.assert_called_once_with(["sample"])
            self.assertEqual(read.call_count, 2)

    def test_locked_default_when_provider_hides_matching_items(self):
        collection = SimpleNamespace(get_locked=lambda: True)
        self.secret.Collection.for_alias_sync.return_value = collection
        with self.assertRaisesRegex(store.Problem, "已锁定"):
            vault.read("absent")
        self.service.unlock_sync.return_value = (1, [collection])
        vault.unlock(["absent"])
        self.service.unlock_sync.assert_called_once_with([collection], None)


if __name__ == "__main__":
    unittest.main()
