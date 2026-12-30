#!/bin/sh
# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
# Isolate all user files, desktop caches and session services.
set -eu
image=$(realpath "$1")
sandbox=$(mktemp -d)
trap 'rm -rf -- "$sandbox"' EXIT
export HOME="$sandbox/测试 User" XDG_CONFIG_HOME="$sandbox/config" XDG_DATA_HOME="$sandbox/data"
export XDG_CACHE_HOME="$sandbox/cache" XDG_RUNTIME_DIR="$sandbox/run" TMPDIR="$sandbox/tmp"
export QT_QPA_PLATFORM=offscreen QT_QPA_PLATFORMTHEME=generic QT_ACCESSIBILITY=0
unset SESSION_MANAGER DBUS_SESSION_BUS_ADDRESS
mkdir -m700 "$HOME" "$XDG_CONFIG_HOME" "$XDG_DATA_HOME" "$XDG_RUNTIME_DIR" "$XDG_CACHE_HOME" "$TMPDIR"
dbus-run-session -- /usr/bin/python3 -I -B - "$image" <<'PY'
import dbus
import os
from pathlib import Path
import subprocess
import sys
import time
from gi.repository import Gio

image = Path(sys.argv[1])
data = Path(os.environ["XDG_DATA_HOME"])
desktop = data/"applications/org.aeolian.Mail.desktop"
installed = Path.home()/".local/opt/aeolian/Aeolian.AppImage"
bus = dbus.SessionBus()
def run(*args):
    subprocess.run([image, "--appimage-extract-and-run", *args], check=True, timeout=40)
def wait(predicate):
    end = time.monotonic() + 10
    while time.monotonic() < end:
        if predicate():
            return
        time.sleep(.08)
    raise RuntimeError("Timed out waiting for the isolated desktop")
def active():
    return [bus.name_has_owner(name) for name in ("org.aeolian.Window","org.aeolian.Mail")]
run("--version")
assert not installed.exists()
run("--install")
assert installed.is_file() and desktop.exists()
subprocess.run(["desktop-file-validate", desktop], check=True)
app = Gio.DesktopAppInfo.new("org.aeolian.Mail.desktop")
assert app.get_startup_wm_class() == "aeolian"
assert app.get_string("Icon") == "org.aeolian.Mail"
assert "PrintEml" in app.list_actions()
assert '--appimage-extract-and-run --print-eml' in desktop.read_text()
assert (data/"icons/hicolor/scalable/apps/org.aeolian.Mail.svg").exists()
assert "--appimage-extract-and-run" in app.get_commandline()
try:
    assert app.launch([], None)
    wait(lambda:all(active()) and (data/"aeolian/mail.sqlite3").exists())
    print("AppImage application menu, desktop identity, UI, service and worker OK")
finally:
    run("--quit")
    wait(lambda:not any(active()))
run("--uninstall")
assert not installed.exists() and not desktop.exists()
assert not list((data/"icons").rglob("org.aeolian.Mail.*"))
assert (data/"aeolian/mail.sqlite3").exists()
print("AppImage removed, temporary user data preserved")
PY
