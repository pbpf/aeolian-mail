# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Offline fixture for the UI test only. Refuse to touch a nonempty mailbox."""
import os
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"worker"))
import store

if not (store.root().parent/".aeolian-test").is_file() or store.root().exists():
    sys.exit("Run via the UI test in a new temporary data directory")
db=store.connect()
account=dict(id="sample",name="林夏",email="lin@example.test",protocol="pop3")
store.save_account(db,account)
store.health(db,"sample","已同步",synced=True)
samples=[
    ("周宁","《沿岸》封面定稿","附件是送印前的最后一版。我把海边那张照片调亮了一点，也把书名往上移了两毫米，给浪花多留了一些空间。"),
    ("陈屿","周五的分享会改到二楼了","还是下午两点开始，地点换到二楼的阅览室。"),
    ("南风书店","新书上架时间确认","我们想把新书安排在下周六上架。"),
    ("顾遥","海边拍摄的照片已整理好","按地点分了三个文件夹，灯塔那组我单独挑了五张。"),
    ("城南图书馆","预约的图书已到馆","请在本周六前到一楼服务台取书。"),
    ("徐舟","下周工作室开放日","这次想在窗边留一张长桌。"),
    ("杨帆","下个月的校对排期","想先确认一下大家的时间。")]
for i,(author,subject,body) in enumerate(samples):
    mid=store.insert(db,"sample","inbox",dict(sender=author,subject=subject,
        senderEmail="zhou@example.test" if i==0 else f"reader{i}@example.test",
        recipients="林夏 <lin@example.test>",remoteId="pop3:sample"+str(i),
        body=body,unread=i in (1,2,4),starred=i==3,timestamp=store.now()-i*2800,
        attachments=[] if i else [dict(name="沿岸 · 封面定稿.pdf",size=2457600)]))
    if i==0:
        with db:
            db.execute("UPDATE messages SET body=? WHERE id=?",(
                "林夏，你好！\n\n"+body+"\n\n麻烦你今天下午三点前确认一下书脊上的文字。"
                "没问题的话，我就把这一版发给印厂。\n\n周宁 "
                "发件人：lin@example.test;2026/12/28 15:00收件人：zhou@example.test;"
                "抄送人：bookshop@example.test;主题：《沿岸》送印安排\n"
                "封面颜色已确认，等书脊的文字核对完就可以送印。"
                "在 2026-12-27 17:30:00，周宁 写道：我先去和印厂确认档期。",mid))
store.put_outgoing(db,account,dict(body="周六一起读《沿岸》吧。",subject="读书会邀请函"))
store.insert(db, "sample", "sent", dict(sender="林夏",senderEmail="lin@example.test",
    recipients="zhou@example.test",subject="送印复核",messageId="<review@example.test>",
    inReplyTo="<design@example.test>",body="初稿\n\n原邮件写道：\n> 复核稿 >",
    replyContext=dict(citation="原邮件写道：", quotedText="\n\n原邮件写道：\n> 复核稿 >",
                      references="<earlier@example.test>",
                      html="<table><tr><td><strong>复核稿</strong></td></tr></table>")), "quoted-sent")
if "--bulk" in sys.argv:
    for i in range(105):
        store.insert(db, "sample", "archive", dict(
            sender="测试", subject=f"分页面板 {i}", unread=True, timestamp=1700000000+i))
    store.save_account(db, dict(id="old", email="legacy@example.test", protocol="imap"))
    store.health(db, "old", "已同步", synced=True)
    store.insert(db, "old", "trash", dict(remoteId="imap:10:5", unread=False, starred=True), "old-msg")
    with db:
        db.executemany("INSERT INTO legacy_flags(mid,accountId,flag) VALUES('old-msg','old',?)",
                       [("unread",), ("starred",)])
db.close()
