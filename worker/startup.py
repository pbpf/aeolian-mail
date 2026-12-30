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


def configure(want):
    if enabled() == want:
        return
    def ctl(*args):
        subprocess.run(["systemctl", "--user", *args], check=True, timeout=12,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        if want:
            if (unit_dir()/"graphical-session.target.wants/qingyou.service").exists():
                raise Problem("旧版轻邮仍已设置自启。请先关闭旧版的登录自启，再启用风铃邮件。")
            exe = Path(os.environ["AEOLIAN_EXE"]).resolve(strict=True)
            path = unit_dir()/"aeolian.service"
            if path.is_symlink() or (path.exists() and not path.read_text().startswith("# Managed by Aeolian")):
                raise Problem("已存在自定义 aeolian.service，请通过 systemctl --user 管理它。")
            if any(ord(c)<32 for c in str(exe)):
                raise Problem("程序路径不适合用作登录服务，请将风铃邮件移到其他目录。")
            quoted = str(exe).replace('\\','\\\\').replace('"','\\"').replace('%','%%').replace('$','$$')
            # NoNewPrivileges can prevent fusermount from mounting the image.
            extract = ('Environment=APPIMAGE_EXTRACT_AND_RUN=1\n'
                       if os.getenv("AEOLIAN_APPIMAGE") == str(exe) else '')
            path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as f:
                f.write('# Managed by Aeolian\n[Unit]\nDescription=Aeolian mail service\n'
                        'After=graphical-session-pre.target\nPartOf=graphical-session.target\n'
                        '[Service]\nType=dbus\nBusName=org.aeolian.Mail\n'
                        + extract + 'ExecStart="'+quoted+'" --service\nRestart=on-failure\nRestartSec=8\n'
                        'TimeoutStopSec=10\nUMask=0077\nNoNewPrivileges=yes\n'
                        '[Install]\nWantedBy=graphical-session.target\n')
            os.replace(f.name, path)
            ctl("daemon-reload")
        ctl("enable" if want else "disable", "aeolian.service")
        if enabled() != want:
            raise Problem("系统未能完成登录自启设置，请检查 systemd 用户服务。")
    except (KeyError, OSError, subprocess.SubprocessError):
        raise Problem("无法设置登录自启，请检查 systemd 用户服务是否可用。") from None
