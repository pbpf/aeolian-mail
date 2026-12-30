# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Test locked metadata without asking a real keyring to unlock."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]/"worker"))
import bridge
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

    def test_login_copy_takes_precedence_over_original(self):
        login_path = "/test/collection/login"
        login = self.secret.Collection.for_alias_sync.return_value = Mock()
        login.get_object_path.return_value = login_path
        original = self.item
        original.get_object_path.return_value = "/test/collection/default/old"
        copy = Mock()
        copy.get_locked.return_value = False
        copy.get_object_path.return_value = login_path + "/new"
        copy.get_secret.return_value.get_text.return_value = json.dumps(dict(incoming="in", outgoing="out"))
        self.service.search_sync.side_effect = lambda schema, *_: {
            None: [original, copy], vault.SCHEMA: [original, copy], vault.LEGACY_SCHEMA: [],
        }[schema]
        self.assertEqual(vault.read("sample"), ("in", "out"))
        vault.unlock(["sample"])
        self.service.unlock_sync.assert_not_called()
        self.secret.password_store_sync.return_value = True
        vault.write("sample", "test@example.test", "new-in", "new-out")
        self.assertEqual(self.secret.password_store_sync.call_args.args[2], login_path)
        self.secret.password_clear_sync.assert_not_called()
        original.load_secret_sync.assert_not_called()

        # If the preferred collection is locked, never use an older copy.
        copy.get_locked.return_value = True
        original.get_locked.return_value = False
        self.service.search_sync.side_effect = lambda schema, *_: {
            None: [original, copy], vault.SCHEMA: [original], vault.LEGACY_SCHEMA: [],
        }[schema]
        with self.assertRaises(vault.Locked):
            vault.read("sample")
        original.load_secret_sync.assert_not_called()


class StartupRequestTests(unittest.TestCase):
    def test_ensure_service_returns_success(self):
        with patch.object(bridge.startup, "ensure_service") as ensure:
            self.assertEqual(bridge.dispatch(None, "ensureService", {}), {})
        ensure.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
