# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Exercise AppImage desktop integration without updating the host's caches."""
from contextlib import redirect_stdout
import io
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

PACKAGING = Path(__file__).resolve().parents[1]/"packaging"
sys.path.insert(0, str(PACKAGING))
import integrate


def put(path, content):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content)
    return path


class DesktopIntegrationTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home, self.data, self.system = root/"测试 90%", root/"user data", root/"system"
        self.enterContext(patch.dict(os.environ, HOME=str(self.home), XDG_DATA_HOME=str(self.data),
                                     XDG_DATA_DIRS=str(self.system)))
        self.refresh = self.enterContext(patch.object(integrate, "refresh"))
        self.appdir = root/"AppDir"
        self.source = put(root/"Aeolian.AppImage", "old")
        self.target = self.home/".local/opt/aeolian/Aeolian.AppImage"
        share = self.appdir/"usr/share"
        self.version = put(share/"aeolian/version", "0.1.9\n")
        self.desktop = self.data/"applications/org.aeolian.Mail.desktop"
        put(share/"applications"/self.desktop.name, (PACKAGING/self.desktop.name).read_text())
        self.icons = []
        for size, extension in (("scalable", "svg"), ("128x128", "png")):
            relative = Path("icons/hicolor")/size/"apps"/("org.aeolian.Mail." + extension)
            put(share/relative, size)
            self.icons.append(self.data/relative)

    def invoke(self, mode="--auto"):
        with redirect_stdout(io.StringIO()) as output:
            integrate.integrate(mode, self.appdir, self.source, self.home, self.data)
        return output.getvalue().strip()

    def test_auto_install_repeat_upgrade_and_no_downgrade(self):
        self.assertEqual(self.invoke(), str(self.target))
        self.assertTrue(self.target.stat().st_mode & 0o100)
        self.assertEqual(self.target.read_text(), "old")
        entry = self.desktop.read_text().splitlines()
        self.assertIn('Exec="' + str(self.target).replace("%", "%%") + '"', entry)
        self.assertIn('Exec="' + str(self.target).replace("%", "%%") + '" --print-eml', entry)
        self.assertIn("Icon=org.aeolian.Mail", entry)
        self.assertIn("StartupWMClass=aeolian", entry)
        self.assertEqual([p.read_text() for p in self.icons], ["scalable", "128x128"])
        self.assertEqual(self.invoke(), str(self.target))
        self.refresh.assert_called_once_with(self.data)
        self.version.write_text("0.1.10")
        self.source.write_text("new")
        self.invoke()
        self.assertIn(integrate.MARKER + "0.1.10", self.desktop.read_text())
        self.version.write_text("0.1.9")
        self.source.write_text("old")
        self.assertEqual(self.invoke(), "")
        self.assertEqual(self.target.read_text(), "new")
        self.assertEqual(self.refresh.call_count, 2)

    def test_uninstall_preserves_mail_and_modified_icon(self):
        mail = put(self.data/"aeolian/mail.sqlite3", "sample")
        self.invoke("--install")
        self.icons[1].write_text("custom")
        self.invoke("--uninstall")
        self.invoke("--uninstall")
        for path in (self.desktop, self.target, self.icons[0]):
            self.assertFalse(path.exists())
        self.assertEqual(mail.read_text(), "sample")
        self.assertEqual(self.icons[1].read_text(), "custom")
        self.assertEqual(self.source.read_text(), "old")
        self.assertEqual(self.refresh.call_count, 2)

    def test_existing_custom_files_are_not_overwritten(self):
        for path in (self.desktop, self.target, self.icons[1]):
            with self.subTest(path=path):
                put(path, "custom")
                with self.assertRaises(ValueError):
                    self.invoke("--install")
                self.assertEqual(path.read_text(), "custom")
                path.unlink()
                for other in (self.desktop, self.target, *self.icons):
                    self.assertFalse(other.exists())
        self.refresh.assert_not_called()

    def test_auto_skips_system_installation(self):
        put(self.system/"applications"/self.desktop.name, "system launcher")
        self.assertEqual(self.invoke(), "")
        self.assertFalse(self.desktop.exists())
        self.assertFalse(self.target.exists())
        self.refresh.assert_not_called()
