# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Install a stable AppImage launcher for this user. Never touch mail or settings."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
import tempfile


APP_ID = "org.aeolian.Mail"
MARKER = "X-Aeolian-AppImage-Version="


def write(path, src, mode=0o644):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        name = Path(tmp.name)
        try:
            if isinstance(src, Path):
                with src.open('rb') as stream:
                    shutil.copyfileobj(stream, tmp)
            else:
                tmp.write(src.encode())
            tmp.flush()
            os.fchmod(tmp.fileno(), mode)
            os.replace(name, path)
        finally:
            name.unlink(missing_ok=True)


def executable(path):
    # Exec first goes through desktop string unescaping, then argv unquoting.
    value = str(path)
    if any(ord(c) < 32 for c in value):
        raise ValueError("安装目录包含控制字符")
    value = ''.join('\\' + c if c in '"$\x60\\' else c for c in value)
    return '"' + value.replace('\\', '\\\\').replace('%', '%%') + '"'


def refresh(data):
    for cmd in (["update-desktop-database", str(data/"applications")],
                ["gtk-update-icon-cache", "-q", "-t", "-f", str(data/"icons/hicolor")],
                ["kbuildsycoca6", "--noincremental"]):
        if shutil.which(cmd[0]):
            try:
                subprocess.run(cmd, timeout=20, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except (OSError, subprocess.TimeoutExpired):
                pass  # Desktop environments can also discover entries on the next login.


def integrate(mode, appdir, source, home, data):
    desktop = data/"applications"/(APP_ID + ".desktop")
    target = home/".local/opt/aeolian/Aeolian.AppImage"
    share = appdir/"usr/share"
    template = share/"applications"/desktop.name
    version = (share/"aeolian/version").read_text().strip()
    icons = [(p, data/p.relative_to(share)) for p in
             (share/"icons/hicolor").glob("*/apps/" + APP_ID + ".*") if p.suffix in (".png",".svg")]
    old = desktop.read_text() if desktop.is_file() else ""
    managed = next((line[len(MARKER):] for line in old.splitlines() if line.startswith(MARKER)), "")
    if mode == "--auto":
        if any((Path(d)/"applications"/desktop.name).is_file() for d in
               (os.getenv("XDG_DATA_DIRS") or "/usr/local/share:/usr/share").split(":") if d):
            return
        if managed and target.is_file() and tuple(map(int, managed.split('.'))) >= tuple(map(int, version.split('.'))):
            if managed == version:
                print(target)
            return
    if desktop.is_symlink() or target.is_symlink() or ((desktop.exists() or target.exists()) and not managed):
        raise ValueError("已有其他安装或自定义快捷方式，未覆盖")
    if mode == "--uninstall":
        if not managed:
            return
        desktop.unlink()
        for src, dest in icons:
            if dest.is_file() and not dest.is_symlink() and dest.read_bytes() == src.read_bytes():
                dest.unlink()
        target.unlink(missing_ok=True)
        refresh(data)
        return
    if not source.is_absolute() or not source.is_file() or not icons:
        raise ValueError("请从完整的 AppImage 文件运行安装")
    cmd = executable(target)
    if os.getenv("APPIMAGE_EXTRACT_AND_RUN") == "1":
        cmd += " --appimage-extract-and-run"
    entry = template.read_text().replace("Exec=aeolian", "Exec=" + cmd)
    # Keep the installation marker in the main group, above any desktop actions.
    entry = entry.replace("[Desktop Entry]\n", "[Desktop Entry]\n" + MARKER + version + "\n", 1)
    for src, dest in icons:
        if dest.is_symlink() or (dest.exists() and not managed and dest.read_bytes() != src.read_bytes()):
            raise ValueError("已有自定义图标，未覆盖")
    if source.resolve() != target.resolve():
        write(target, source, 0o755)
    for src, dest in icons:
        write(dest, src)
    write(desktop, entry)
    refresh(data)
    print(target)


if __name__ == "__main__":
    try:
        home = Path.home()
        data = Path(os.getenv("XDG_DATA_HOME") or home/".local/share")
        if not data.is_absolute():
            data = home/".local/share"
        integrate(sys.argv[1], Path(os.environ["APPDIR"]), Path(os.getenv("AEOLIAN_APPIMAGE", "")), home, data)
    except (OSError, ValueError) as error:
        sys.exit(f"风铃邮件桌面集成失败，{error}")
