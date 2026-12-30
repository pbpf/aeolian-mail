# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in a private dbus-run-session. Fake mail goes through the real service and UI."""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time
import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

DBusGMainLoop(set_as_default=True)
bus = dbus.SessionBus()
exe = Path(sys.argv[1]).resolve()
NOTIFY = "org.freedesktop.Notifications"
SERVICE = "org.aeolian.Mail"
UI = "org.aeolian.Window"
assert not bus.name_has_owner(NOTIFY) and not bus.name_has_owner(SERVICE), "Use a private D-Bus session"


class Notifier(dbus.service.Object):
    def __init__(self):
        super().__init__(dbus.service.BusName(NOTIFY,bus=bus),"/org/freedesktop/Notifications")
        self.messages=[]

    @dbus.service.method(NOTIFY,in_signature="susssasa{sv}i",out_signature="u")
    def Notify(self, app, replace, icon, title, body, actions, hints, ms):
        self.messages.append((title,body,list(actions)))
        return len(self.messages)

    @dbus.service.signal(NOTIFY,signature="us")
    def ActionInvoked(self, token, key):
        pass


def wait(test, limit=6):
    end=time.monotonic()+limit
    ctx=GLib.MainContext.default()
    while time.monotonic()<end:
        while ctx.pending():
            ctx.iteration(False)
        if test():
            return
        time.sleep(.04)
    raise AssertionError("Timed out waiting for desktop event: "+str(test.__code__.co_firstlineno))


def check_flag_wakeups(temp, binary, notify, db, store):
    # The test worker records wake-ups instead of connecting to an IMAP host.
    # Keep the existing POP3 account alongside the new one to test routing.
    store.save_account(db, dict(id="imap-a", email="imap@example.test", protocol="imap", interval=900))
    for seq in (1, 2):
        store.insert(db,"imap-a","inbox",dict(remoteId=f"imap:10:{seq}", unread=True,
                                             subject="Test flags"),mid=f"flag{seq}")
    (temp/"worker/monitor.py").write_text('''
import json, sys
from pathlib import Path
def run(*args):
    print(json.dumps(dict(event="mail", account="imap-a", id="flag2")),flush=True)
    with (Path.home()/"wakeups").open("w") as log:
        for line in sys.stdin:
            request=json.loads(line)
            print(request.get("account"), request.get("flags"), file=log,flush=True)
''')
    before=len(notify.messages)
    path=temp/"HOME/wakeups"
    svc=subprocess.Popen([binary,"--service"])
    window=None
    try:
        wait(path.exists)
        window=subprocess.Popen([binary,"--open","flag1"])
        wait(lambda:path.read_text().splitlines()==["imap-a True"])
        assert not store.get(db,"flag1")["unread"]
        wait(lambda:len(notify.messages)==before+1)
        notify.ActionInvoked(before+1,"read")
        wait(lambda:path.read_text().splitlines()==["imap-a True","imap-a True"])
        assert not store.get(db,"flag2")["unread"]
        assert len(store.flag_jobs(db,"imap-a"))==2
        subprocess.run([binary,"--quit"],check=True,timeout=4)
        wait(lambda:window.poll() is not None and svc.poll() is not None)
        assert window.returncode==svc.returncode==0
    finally:
        for p in (window,svc):
            if p and p.poll() is None:
                p.terminate()
                p.wait(4)


def check_appimage(temp):
    # Simulate AppRun and its temporary mount. Neither command may use real mail.
    root = temp/"mock mount"
    bindir = root/"usr/bin"
    bindir.mkdir(parents=True)
    shutil.copy2(exe, bindir/"aeolian")
    shutil.copytree(temp/"worker", root/"usr/share/aeolian/worker")
    image = temp/"风铃 Mail.AppImage"
    image.write_text('''#!/bin/sh
echo "$*" >> "$HOME/launches"
exec "$APPDIR/usr/bin/aeolian" "$@"
''')
    python = bindir/"python3"
    python.write_text('''#!/bin/sh
echo "$AEOLIAN_EXE" >> "$HOME/worker-launcher"
exec /usr/bin/python3 "$@"
''')
    for script in (image, python):
        script.chmod(0o700)
    launches, worker = temp/"HOME/launches", temp/"HOME/worker-launcher"
    env = dict(os.environ, APPDIR=str(root), AEOLIAN_APPIMAGE=str(image),
               XDG_DATA_HOME=str(temp/"isolated-mail"))
    # An inherited APPDIR must not redirect a regular installation.
    for binary in (temp/"aeolian", image):
        window = subprocess.Popen([binary], env=env)
        try:
            wait(lambda:bus.name_has_owner(UI) and bus.name_has_owner(SERVICE))
            if binary == image:
                wait(lambda:worker.exists() and len(worker.read_text().splitlines()) >= 2)
                assert set(worker.read_text().splitlines()) == {str(image)}
                assert launches.read_text().splitlines() == ["", "--service"]
        finally:
            subprocess.run([temp/"aeolian", "--quit"], check=True, timeout=4)
            wait(lambda:not bus.name_has_owner(UI) and not bus.name_has_owner(SERVICE))
            assert window.wait(timeout=4)==0
        if binary != image:
            assert not worker.exists() and not launches.exists()


def check_managed_autostart_switch(temp, binary, notify):
    old = temp/"old-install"
    old.mkdir()
    shutil.copy2(binary, old/"aeolian")
    (old/"worker").symlink_to(temp/"worker")
    unit = temp/"XDG_CONFIG_HOME/systemd/user/aeolian.service"
    link = unit.parent/"graphical-session.target.wants/aeolian.service"
    link.parent.mkdir(parents=True)
    link.symlink_to(unit)
    unit.write_text('# Managed by Aeolian\n[Service]\nEnvironment=APPIMAGE_EXTRACT_AND_RUN=1\n'
                    f'ExecStart="{old}/aeolian" --service\nRestartSec=8\n')
    # Stand-in for the user service manager on this private test bus.
    bin_dir = temp/"fake-bin"
    bin_dir.mkdir()
    ctl = bin_dir/"systemctl"
    ctl.write_text('''#!/usr/bin/python3
import dbus
from pathlib import Path
import shlex, subprocess, sys, time
root = Path(__file__).resolve().parents[1]
with (root/"systemctl.log").open("a") as log:
    log.write(" ".join(sys.argv[1:])+"\\n")
if sys.argv[1:] == ["--user", "daemon-reload"]:
    sys.exit(0)
bus = dbus.SessionBus()
name = "org.aeolian.Mail"
if sys.argv[1:] == ["--user", "start", "aeolian.service"] and bus.name_has_owner(name):
    sys.exit(0)
assert sys.argv[1:] == ["--user", "restart", "aeolian.service"]
bus.get_object(name,"/Mail").Stop(dbus_interface=name,timeout=2)
for _ in range(80):
    if not bus.name_has_owner(name): break
    time.sleep(.03)
else: sys.exit(1)
unit = root/"XDG_CONFIG_HOME/systemd/user/aeolian.service"
cmd = next(line[10:] for line in unit.read_text().splitlines() if line.startswith("ExecStart="))
subprocess.Popen(shlex.split(cmd), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
for _ in range(80):
    if bus.name_has_owner(name): sys.exit(0)
    time.sleep(.03)
sys.exit(1)
''')
    ctl.chmod(0o700)
    def owner_path(name):
        try:
            daemon = bus.get_object("org.freedesktop.DBus","/org/freedesktop/DBus")
            pid = daemon.GetConnectionUnixProcessID(name, dbus_interface="org.freedesktop.DBus")
        except dbus.DBusException:
            return None
        return (Path("/proc")/str(pid)/"exe").resolve()

    stale = subprocess.Popen([old/"aeolian", "--service"])
    window = None
    try:
        wait(lambda:owner_path(SERVICE) == old/"aeolian")
        window = subprocess.Popen([binary], env=dict(os.environ, PATH=f"{bin_dir}:{os.environ['PATH']}"))
        wait(lambda:owner_path(UI) == Path(binary) and owner_path(SERVICE) == Path(binary))
        assert stale.wait(3) == 0
        assert link.resolve(strict=True) == unit
        assert 'APPIMAGE_EXTRACT_AND_RUN' not in unit.read_text()
        assert (temp/"systemctl.log").read_text().splitlines() == [
            "--user daemon-reload", "--user restart aeolian.service"]
        window.terminate()
        window.wait(3)
        wait(lambda:not bus.name_has_owner(UI))
        count = len(notify.messages)
        dbus.Interface(bus.get_object(SERVICE,"/Mail"),SERVICE).TestNotification()
        wait(lambda:len(notify.messages)>count)
        notify.ActionInvoked(len(notify.messages),"default")
        wait(lambda:owner_path(UI) == Path(binary))
        wait(lambda:(temp/"systemctl.log").read_text().endswith("--user start aeolian.service\n"))
    finally:
        subprocess.run([binary,"--quit"],check=True,timeout=5)
        for p in (window, stale):
            if p and p.poll() is None:
                p.terminate()
                p.wait(3)
        wait(lambda:not bus.name_has_owner(UI) and not bus.name_has_owner(SERVICE))
        link.unlink()


def run(temp):
    for key in ("HOME","XDG_CONFIG_HOME","XDG_DATA_HOME","XDG_CACHE_HOME","XDG_RUNTIME_DIR"):
        folder=temp/key
        folder.mkdir(mode=0o700)
        os.environ[key]=str(folder)
    os.environ.update(QT_QPA_PLATFORM="offscreen",QT_QPA_PLATFORMTHEME="generic",QT_ACCESSIBILITY="0")
    os.environ.pop("SESSION_MANAGER",None)
    shutil.copy2(exe,temp/"aeolian")
    shutil.copytree(exe.parent/"worker",temp/"worker")
    # Isolate both credentials and network. Protocol tests exercise the real transports.
    (temp/"worker/vault.py").write_text('def read(aid, *, interactive=False):return "fake","fake"\n'
                                      'def unlock(aids, progress): pass\n')
    (temp/"worker/transport.py").write_text('''
def receive(account, known, emit, limit, **kwargs):
    seq=len(known)+1
    emit(dict(remoteId="pop3:"+str(seq),sender="Demo",subject="Test"+str(seq),
              body="Offline test",timestamp=1700000000+seq, unread=True,attachments=[]))
    return False
''')
    sys.path.insert(0,str(temp/"worker"))
    import store
    db=store.connect()
    store.save_account(db,dict(id="test",email="mail@example.test",protocol="pop3",interval=900))
    notify=Notifier()
    binary=str(temp/"aeolian")
    config=temp/"XDG_CONFIG_HOME"
    legacy=config/"QingYou/qingyou.conf"
    legacy.parent.mkdir()
    legacy.write_text("[window]\ncompact=true\n[General]\ntrayHintShown=true\n")
    current=config/"Aeolian/aeolian.conf"
    current.parent.mkdir()
    current.write_text("[window]\ncompact=false\n")
    # A concurrent receiver using the same database should be avoided.
    assert bus.request_name("org.qingyou.Mail")==1
    assert subprocess.run([binary,"--service"],timeout=4).returncode==0
    bus.release_name("org.qingyou.Mail")
    svc=subprocess.Popen([binary,"--service"])
    window=None
    try:
        wait(lambda:bus.name_has_owner(SERVICE))
        assert "compact=false" in current.read_text() and "trayHintShown=true" in current.read_text()
        assert "compact=true" in legacy.read_text()
        api=dbus.Interface(bus.get_object(SERVICE,"/Mail"),SERVICE)
        wait(lambda:store.state(db)["unread"]==1)
        assert not notify.messages
        api.TestNotification()
        wait(lambda:len(notify.messages)==1)
        assert "测试通知" in notify.messages[0][0]
        assert not api.CanHide(), "Headless desktop must never hide the last window"
        window=subprocess.Popen([binary])
        wait(lambda:bus.name_has_owner(UI))
        statuses = []
        signal = api.connect_to_signal("StatusChanged", lambda *args: statuses.append(args))
        api.Sync("test")
        wait(lambda:len(notify.messages)==2)
        assert ("test", "已同步", False) in statuses
        assert not any(failed for _, _, failed in statuses), statuses
        signal.remove()
        assert "1 封" in notify.messages[-1][1] and "read" in notify.messages[-1][2]
        notify.ActionInvoked(2,"default")
        wait(lambda:store.state(db)["unread"]==1)
        assert not store.listing(db,{})["messages"][0]["unread"]
        api.Sync("test")
        wait(lambda:len(notify.messages)==3)
        notify.ActionInvoked(3,"read")
        wait(lambda:store.state(db)["unread"]==1)
        assert subprocess.run([binary],timeout=4).returncode==0
        subprocess.run([binary,"--quit"],check=True,timeout=4)
        wait(lambda:window.poll() is not None and svc.poll() is not None)
        assert window.returncode==svc.returncode==0
        wait(lambda:not bus.name_has_owner(SERVICE) and not bus.name_has_owner(UI))
        check_flag_wakeups(temp, binary, notify, db, store)
        check_appimage(temp)
        check_managed_autostart_switch(temp, binary, notify)
        print("Private desktop session: notification routing, mark-read, single instance and quit OK")
    finally:
        for p in (window,svc):
            if p and p.poll() is None:
                p.terminate()
                p.wait(4)
        db.close()


with tempfile.TemporaryDirectory() as td:
    run(Path(td))
