# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Temporary cache tests. No real secrets or mail service."""
from pathlib import Path
from unittest.mock import patch
import os
import sys
import subprocess
import tempfile
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"worker"))
import bridge
import monitor
import startup
import store
import transport
import vault

ACCOUNT=dict(email="test@example.test",name="测试",protocol="pop3",host="pop.example.test",
             port=995,security="tls",smtpHost="smtp.example.test",smtpPort=587,smtpSecurity="starttls",
             password="only-in-memory",smtpPassword="separate-smtp-pass",samePassword=False)


class Cache(unittest.TestCase):
    def setUp(self):
        td=tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.path=Path(td.name)
        env=patch.dict(os.environ,XDG_DATA_HOME=td.name,XDG_CONFIG_HOME=td.name)
        env.start()
        self.addCleanup(env.stop)
        self.db=store.connect()
        self.addCleanup(self.db.close)
        with patch.object(vault,"write") as save:
            self.aid=self.rpc("accountSave",ACCOUNT)["id"]
            save.assert_called_once_with(self.aid,ACCOUNT["email"],ACCOUNT["password"],ACCOUNT["smtpPassword"])
        self.account=store.account(self.db,self.aid)
        self.mail=dict(subject="新年计划",body="邮件内容 100% '测试'",sender="Sam",
                       remoteId="pop3:UID001",timestamp=1700000000,unread=True,attachments=[])
        self.draft=dict(subject="信件",body="你好",accountId=self.aid,recipients="user@example.test",attachments=[])

    def rpc(self,op,args=None):
        return bridge.dispatch(self.db,op,args or {})

    def test_credentials(self):
        for f in store.root().glob("mail.sqlite3*"):
            self.assertNotIn(ACCOUNT["password"].encode(),f.read_bytes())
            self.assertNotIn(ACCOUNT["smtpPassword"].encode(),f.read_bytes())
        self.assertNotIn("password",self.rpc("state")["accounts"][0])
        with patch.object(vault,"read",return_value=("in","out")),patch.object(transport,"check") as check:
            self.rpc("accountCheck",self.account)
            self.assertEqual(check.call_args.args[0]["smtpPassword"],"out")
            with self.assertRaises(store.Problem):
                self.rpc("accountSave",dict(self.account,host="changed.example.test"))

    def test_duplicate_and_folder_actions(self):
        mid=store.insert(self.db,self.aid,"inbox",self.mail)
        self.assertIsNone(store.insert(self.db,self.aid,"inbox",self.mail))
        self.assertEqual(self.rpc("state")["unread"],1)
        self.assertEqual(self.rpc("list",{"query":"100% '"})["messages"][0]["id"],mid)
        self.rpc("update",dict(id=mid,unread=False,starred=True,folder="archive"))
        self.assertEqual(self.rpc("list")["total"],0)
        self.assertEqual(self.rpc("list",dict(folder="starred"))["total"],1)
        self.rpc("update",dict(id=mid,folder="trash"))
        self.rpc("update",dict(id=mid,folder="restore"))
        self.assertEqual(self.rpc("get",dict(id=mid))["message"]["folder"],"archive")
        self.assertIn(self.mail["remoteId"],store.known(self.db,self.aid))

    def test_separate_accounts_and_removal(self):
        other=dict(self.account,id="second",email="other@example.test")
        store.save_account(self.db,other)
        for aid in (self.aid,"second"):
            store.insert(self.db,aid,"inbox",self.mail)
        self.assertEqual(self.rpc("list")["total"],2)
        self.assertEqual(self.rpc("list",dict(accountId="second"))["total"],1)
        with patch.object(vault,"forget") as forget:
            self.rpc("accountDelete",dict(id=self.aid))
            forget.assert_called_once_with(self.aid)
        self.assertEqual(self.rpc("list")["total"],1)

    def test_failed_send_keeps_draft(self):
        draft=dict(self.draft,id=self.rpc("draft",self.draft)["id"])
        draft["body"]="已修改"
        self.rpc("draft",draft)
        with patch.object(vault,"read",return_value=("in","out")):
            with patch.object(transport,"send",side_effect=TimeoutError):
                with self.assertRaises(TimeoutError):
                    self.rpc("send",draft)
            self.assertEqual(self.rpc("get",draft)["message"]["body"],draft["body"])
            with patch.object(transport,"send",return_value="<sent@example.test>"):
                sent=self.rpc("send",draft)
        self.assertEqual(self.rpc("list")["counts"]["drafts"],0)
        self.assertEqual(self.rpc("get",sent)["message"]["folder"],"sent")

    def test_no_history_alerts(self):
        events=[]
        def feed(account,known,emit,limit,**kwargs):
            emit(self.mail)
            return False
        with patch.object(transport,"receive",side_effect=feed):
            monitor.sync_batch(self.db,self.account,lambda **event:events.append(event))
            monitor.sync_batch(self.db,self.account,lambda **event:events.append(event))
            self.mail["remoteId"]="pop3:new"
            monitor.sync_batch(self.db,self.account,lambda **event:events.append(event))
        self.assertEqual(len([e for e in events if e["event"]=="mail"]),1)
        self.assertEqual(self.rpc("state")["unread"],2)

    def test_download(self):
        mid=store.insert(self.db,self.aid,"inbox",dict(self.mail,attachments=[{"name":"abc","size":3}]))
        target=self.path/"download"
        target.write_bytes(b"old")
        with patch.object(vault,"read",return_value=("in","out")),patch.object(transport,"attachment") as fetch:
            fetch.side_effect=TimeoutError
            with self.assertRaises(TimeoutError):
                self.rpc("download",dict(id=mid,path=str(target),index=0))
            self.assertEqual(target.read_bytes(),b"old")
            fetch.side_effect=None
            fetch.return_value=b"new"
            self.rpc("download",dict(id=mid,path=str(target),index=0))
            self.assertEqual(target.read_bytes(),b"new")

    def test_settings(self):
        self.rpc("settingsSave",dict(closeToTray=False,private=True))
        self.rpc("settingsSave",dict(pauseUntil=111))
        settings=self.rpc("state")["settings"]
        self.assertTrue(settings["private"])
        self.assertFalse(settings["closeToTray"])
        self.assertEqual(settings["pauseUntil"],111)
        self.assertFalse(startup.enabled())

    def test_detects_enabled_prior_version(self):
        link=startup.unit_dir()/"graphical-session.target.wants/qingyou.service"
        link.parent.mkdir(parents=True)
        link.touch()
        with patch.object(startup.subprocess,"run") as ctl:
            with self.assertRaisesRegex(store.Problem, "旧版"):
                startup.configure(True)
            ctl.assert_not_called()
            self.assertTrue(link.exists())

    def test_portable_unit(self):
        exe=self.path/'my app % $ "x"'
        exe.touch()
        link=startup.unit_dir()/"graphical-session.target.wants/aeolian.service"
        def ctl(command,**kw):
            if "enable" in command:
                link.parent.mkdir(exist_ok=True)
                link.symlink_to(startup.unit_dir()/"aeolian.service")
            elif "disable" in command:
                link.unlink()
        with patch.dict(os.environ,AEOLIAN_EXE=str(exe)),patch.object(startup.subprocess,"run",side_effect=ctl):
            startup.configure(True)
            self.assertIn('my app %% $$ ',link.read_text())
            self.assertNotIn("APPIMAGE_EXTRACT_AND_RUN", link.read_text())
            self.assertTrue(startup.enabled())
            startup.configure(False)
            self.assertFalse(startup.enabled())
            with patch.dict(os.environ, AEOLIAN_APPIMAGE=str(exe)):
                startup.configure(True)
                self.assertIn("Environment=APPIMAGE_EXTRACT_AND_RUN=1", link.read_text())
                startup.configure(False)

    def test_ensure_service_keeps_custom_unit_and_recovers_reload_failure(self):
        current = self.path/"aeolian"
        current.touch()
        unit = startup.unit_dir()/"aeolian.service"
        link = unit.parent/"graphical-session.target.wants/aeolian.service"
        link.parent.mkdir(parents=True)
        link.symlink_to(unit)
        custom = 'ExecStart="/custom/aeolian" --service\n'
        unit.write_text(custom)
        with patch.dict(os.environ, AEOLIAN_EXE=str(current)), \
             patch.object(startup.subprocess, "run") as ctl:
            startup.ensure_service()
            self.assertEqual(unit.read_text(), custom)
            self.assertEqual(ctl.call_args.args[0], ["systemctl","--user","start","aeolian.service"])
            managed = '# Managed by Aeolian\n[Service]\n' + custom
            unit.write_text(managed)
            ctl.reset_mock(side_effect=True)
            ctl.side_effect = subprocess.CalledProcessError(1, ["systemctl", "--user", "daemon-reload"])
            with self.assertRaises(store.Problem):
                startup.ensure_service()
            self.assertEqual(ctl.call_count, 1)
            self.assertEqual(unit.read_text(), managed)
            self.assertTrue(startup.enabled())
