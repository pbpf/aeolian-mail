# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Autostart is opt-in. A portable copy pins the current executable, never a shell."""
import os
from pathlib import Path
import subprocess
import tempfile

from store import Problem


def unit_dir():
    return Path(os.environ.get("XDG_CONFIG_HOME") or Path.home()/".config")/"systemd/user"


def enabled():
    return (unit_dir()/"graphical-session.target.wants/aeolian.service").exists()


def _ctl(*args):
    subprocess.run(["systemctl", "--user", *args], check=True, timeout=12,
                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _launch_lines():
    exe = Path(os.environ["AEOLIAN_EXE"]).resolve(strict=True)
    if any(ord(c)<32 for c in str(exe)):
        raise Problem("程序路径不适合用作登录服务，请将风铃邮件移到其他目录。")
    quoted = str(exe).replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$')
    # NoNewPrivileges can prevent fusermount from mounting the image.
    lines = ['Environment=APPIMAGE_EXTRACT_AND_RUN=1\n'] if os.getenv("AEOLIAN_APPIMAGE") == str(exe) else []
    return lines + ['ExecStart="'+quoted+'" --service\n']


def _write_unit(path, text):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    temp = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
            temp = Path(f.name)
            f.write(text)
        os.replace(temp, path)
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def _update_launcher(path):
    """Update only the managed command, preserving unrelated unit settings."""
    if path.is_symlink() or not path.is_file():
        return False
    old = path.read_text()
    if not old.startswith("# Managed by Aeolian\n"):
        return False
    lines = old.splitlines(keepends=True)
    starts = [line for line in lines if line.startswith('ExecStart=')]
    if len(starts) != 1 or not starts[0].rstrip().endswith('" --service'):
        return False
    launch = _launch_lines()
    new = ''.join(''.join(launch) if line == starts[0] else line for line in lines
                  if line != 'Environment=APPIMAGE_EXTRACT_AND_RUN=1\n')
    if old == new:
        return False
    _write_unit(path, new)
    try:
        _ctl("daemon-reload")
    except (OSError, subprocess.SubprocessError):
        _write_unit(path, old)
        raise
    return True


def ensure_service():
    """Start the enabled user service with the current managed launcher."""
    if not enabled():
        return
    try:
        updated = _update_launcher(unit_dir()/"aeolian.service")
        _ctl("restart" if updated else "start", "aeolian.service")
    except (KeyError, OSError, subprocess.SubprocessError):
        raise Problem("无法启动登录服务，请检查 systemd 用户服务是否可用。") from None


def configure(want):
    if enabled() == want:
        return
    try:
        if want:
            if (unit_dir()/"graphical-session.target.wants/qingyou.service").exists():
                raise Problem("旧版轻邮仍已设置自启。请先关闭旧版的登录自启，再启用风铃邮件。")
            path = unit_dir()/"aeolian.service"
            if path.is_symlink() or (path.exists() and not path.read_text().startswith("# Managed by Aeolian")):
                raise Problem("已存在自定义 aeolian.service，请通过 systemctl --user 管理它。")
            _write_unit(path, '# Managed by Aeolian\n[Unit]\nDescription=Aeolian mail service\n'
                        'After=graphical-session-pre.target\nPartOf=graphical-session.target\n'
                        '[Service]\nType=dbus\nBusName=org.aeolian.Mail\n'
                        + ''.join(_launch_lines()) + 'Restart=on-failure\nRestartSec=8\n'
                        'TimeoutStopSec=10\nUMask=0077\nNoNewPrivileges=yes\n'
                        '[Install]\nWantedBy=graphical-session.target\n')
            _ctl("daemon-reload")
        _ctl("enable" if want else "disable", "aeolian.service")
        if enabled() != want:
            raise Problem("系统未能完成登录自启设置，请检查 systemd 用户服务。")
    except (KeyError, OSError, subprocess.SubprocessError):
        raise Problem("无法设置登录自启，请检查 systemd 用户服务是否可用。") from None
