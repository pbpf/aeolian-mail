# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional, isolated Secret Service test. Never attach to a login keyring."""
import os
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time


def check(home):
    import dbus
    assert Path(os.environ["HOME"]) == home
    bus = dbus.SessionBus()
    assert not bus.name_has_owner("org.freedesktop.secrets")
    p = subprocess.Popen(["/usr/bin/gnome-keyring-daemon","--foreground","--unlock",
                          "--components=secrets","--control-directory="+str(home/"control")],
                         stdin=subprocess.PIPE,stdout=subprocess.DEVNULL)
    try:
        p.stdin.write(b"temporary-offline-keyring")
        p.stdin.close()
        for _ in range(100):
            if bus.name_has_owner("org.freedesktop.secrets"):
                break
            time.sleep(.04)
        assert bus.name_has_owner("org.freedesktop.secrets")
        sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"worker"))
        import vault, store
        aid=store.new_id()
        secret, current=vault.backend()
        _, old=vault.backend("org.qingyou.Mail.Account")
        attrs={"account":aid}
        def lookup(schema):
            return secret.password_lookup_sync(schema,attrs,None)
        def add_legacy():
            pair=json.dumps(dict(incoming="legacy-in",outgoing="legacy-out"))
            assert secret.password_store_sync(old,attrs,secret.COLLECTION_DEFAULT,
                                              "legacy example",pair,None)
        add_legacy()
        assert vault.read(aid)==("legacy-in","legacy-out")
        assert lookup(current) is None and lookup(old) is not None
        vault.forget(aid)
        assert lookup(old) is None
        add_legacy()
        vault.write(aid,"test@example.test","incoming","outgoing")
        assert vault.read(aid)==("incoming","outgoing")
        assert lookup(current) is not None and lookup(old) is None
        vault.write(aid,"test@example.test","changed","other")
        add_legacy()
        assert vault.read(aid)==("changed","other")
        vault.forget(aid)
        assert lookup(current) is None and lookup(old) is None
        try:
            vault.read(aid)
        except store.Problem as issue:
            assert str(issue) == vault.MISSING
        else:
            raise AssertionError("Secret still present")
        vault.write(aid,"locked@example.test","incoming","outgoing")
        names = "org.freedesktop.Secret.Service"
        broker = dbus.Interface(bus.get_object("org.freedesktop.secrets","/org/freedesktop/secrets"), names)
        collection = broker.ReadAlias("default")
        broker.Lock(dbus.Array([collection], signature="o"))
        try:
            vault.read(aid)
        except store.Problem as issue:
            assert str(issue) == vault.LOCKED
        else:
            raise AssertionError("Automatic read accessed a locked item")
        print("Secret Service current and legacy credentials, removal and locked collection: OK")
    finally:
        p.terminate()
        p.wait(4)


if __name__=="__main__":
    if len(sys.argv)==2 and os.environ.get("AEOLIAN_PRIVATE_TEST")=="yes":
        check(Path(sys.argv[1]))
    elif not shutil.which("gnome-keyring-daemon"):
        sys.exit(77)
    else:
        with tempfile.TemporaryDirectory() as tmp:
            env={"AEOLIAN_PRIVATE_TEST":"yes","PATH":"/usr/bin:/bin","LANG":"C.UTF-8","HOME":tmp,
                 "XDG_CONFIG_HOME":tmp+"/config","XDG_DATA_HOME":tmp+"/data",
                 "XDG_DATA_DIRS":tmp+"/share","XDG_RUNTIME_DIR":tmp,
                 "GNOME_KEYRING_CONTROL":tmp+"/control"}
            Path(tmp,"control").mkdir(mode=0o700)
            subprocess.run(["dbus-run-session","--","/usr/bin/python3","-B",__file__,tmp],
                           check=True,env=env,timeout=15)
