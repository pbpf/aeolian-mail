# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""Private JSON pipe used by the Qt UI and its tray service."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import store
import startup
import vault
from store import Problem


def credentials(db, aid, *, interactive=False):
    a = store.account(db, aid)
    a["password"], a["smtpPassword"] = vault.read(aid, interactive=interactive)
    return a


def specification(db, args):
    old = store.account(db, args["id"]) if args.get("id") else {}
    cfg = {k: str(args.get(k, "")).strip() for k in (
        "name","email","host","protocol","security","username","smtpHost","smtpSecurity","smtpUsername")}
    cfg["id"] = old.get("id") or store.new_id()
    cfg["samePassword"] = bool(args.get("samePassword", True))
    cfg["username"] = cfg["username"] or cfg["email"]
    cfg["smtpUsername"] = cfg["smtpUsername"] or cfg["username"]
    cfg["interval"] = max(60, min(3600, int(args.get("interval", 300))))
    if cfg["protocol"] not in ("imap", "pop3") or "@" not in cfg["email"]:
        raise Problem("请填写有效的邮箱地址并选择收信协议。")
    if old and any(old[k] != cfg[k] for k in ("email","host","protocol","username")):
        raise Problem("收信服务器或账户身份已改变，请创建新账户以免混合邮件。")
    for host, port, mode in (("host","port","security"),("smtpHost","smtpPort","smtpSecurity")):
        cfg[port] = int(args[port])
        if not cfg[host] or cfg[mode] not in ("tls","starttls") or not 1 <= cfg[port] <= 65535:
            raise Problem("请检查服务器地址、端口和加密方式。")
    pw, smtp = args.get("password"), args.get("smtpPassword")
    if old and old["smtpHost"] != cfg["smtpHost"] and not (pw if cfg["samePassword"] else smtp):
        raise Problem("发信服务器已更改，请重新输入发信密码。")
    if old and (not pw or (not cfg["samePassword"] and not smtp)):
        a,b = vault.read(old["id"], interactive=True)
        pw = pw or a
        smtp = smtp or (b if not old["samePassword"] else None)
    if cfg["samePassword"]:
        smtp = pw
    if not pw or not smtp:
        raise Problem("请填写邮箱密码或客户端授权码。")
    return cfg, pw, smtp


def download(db, args):
    message = store.get(db, args["id"])
    index = int(args["index"])
    if not 0 <= index < len(message["attachments"]):
        raise Problem("附件不存在。")
    attachment = message["attachments"][index]
    path = Path(args["path"])
    if not path.is_absolute() or path.resolve().is_relative_to(store.root().resolve()):
        raise Problem("请将附件保存到邮件缓存目录以外。")
    if message["remoteId"]:
        import transport
        data = transport.attachment(credentials(db, message["accountId"], interactive=True), message["remoteId"], index)
    else:
        source = Path(attachment["path"])
        if not source.is_file() or source.stat().st_size > 32 * 1024 * 1024:
            raise Problem("原文件已移动或过大，无法另存。")
        data = source.read_bytes()
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
            temp = Path(stream.name)
            stream.write(data)
        os.replace(temp, path)
    except OSError:
        raise Problem("无法保存附件，请检查目录权限及可用空间。") from None
    finally:
        if temp:
            temp.unlink(missing_ok=True)


def mail_output(db, op, args, progress):
    import eml
    import transport
    text_only = args.get("textOnly") is True
    if op == "printMail" and "path" in args:
        if "id" in args or text_only:
            raise Problem("请选择一封邮件或一个本地 EML 文件。")
        raw = eml.read_file(args["path"])
        return {"message": transport.printable_message(raw), "mode": "file"}

    if not args.get("id"):
        raise Problem("请先选择要导出或打印的邮件。")
    message = store.get(db, args["id"])
    target = eml.Destination(args["path"], message) if op == "exportEml" else None
    # A failed download or missing attachment must never trigger a silent downgrade.
    cached = bool(message["body"].strip())
    if message["remoteId"] and message["body"] in (transport.TOO_LARGE, transport.UNREADABLE):
        cached = False
    if text_only and not cached:
        raise Problem("本地没有可用的正文。")
    try:
        if not text_only and message["remoteId"]:
            if progress:
                progress("正在读取邮箱凭据…")
            account = credentials(db, message["accountId"], interactive=True)
            raw = transport.original_message(account, message["remoteId"], progress=progress)
            mode = "original"
        else:
            raw = eml.local_message(message, text_only=text_only)
            mode = "textOnly" if text_only else "reconstructed"
        if op == "printMail":
            return {"message": transport.printable_message(raw), "mode": mode}
    except Exception as exc:
        if not text_only and cached and (message["remoteId"] or message["attachments"]) and (
                op != "printMail" or len(message["body"]) <= transport.MAX_PRINT_TEXT):
            return {"error": friendly(exc), "canExportText": True}
        raise
    if progress:
        progress("正在保存 EML 文件…")
    target.save(raw)
    return {"mode": mode}


def send_progress(text):
    # Keep stdout reserved for the single JSON response.
    sys.stderr.buffer.write(('AEOLIAN ' + text + '\n').encode('utf-8'))
    sys.stderr.buffer.flush()


def dispatch(db, op, args, progress=None):
    if op == "ensureService":
        startup.ensure_service()
    elif op == "unlockForSync":
        aid = args.get("accountId")
        aids = [store.account(db, aid)["id"]] if aid else [account["id"] for account in store.accounts(db)]
        vault.unlock(aids, progress)
    elif op == "state":
        result = store.state(db)
        result["settings"]["autostart"] = startup.enabled()
        return result
    elif op == "settingsSave":
        if "autostart" in args:
            startup.configure(bool(args["autostart"]))
        store.save_settings(db, args)
    elif op in ("accountSave", "accountCheck"):
        if op == "accountCheck" and progress:
            progress("正在准备登录凭据…")
        start = time.monotonic()
        cfg, pw, smtp = specification(db, args)
        if op == "accountCheck":
            elapsed = time.monotonic() - start
            import transport
            timings = {}
            result = {"id": cfg["id"]}
            try:
                transport.check(dict(cfg, password=pw, smtpPassword=smtp),
                                progress=progress, timings=timings)
            except Exception as exc:
                result["error"] = friendly(exc)
            result["timing"] = f"准备凭据 {elapsed:.2f} 秒\n" + transport.timing_text(timings)
            return result
        vault.write(cfg["id"], cfg["email"], pw, smtp)
        store.save_account(db, cfg)
        return {"id":cfg["id"]}
    elif op == "accountDelete":
        aid = args["id"]
        store.account(db, aid)
        vault.forget(aid)
        with db:
            db.execute("DELETE FROM accounts WHERE id=?", (aid,))
    elif op == "list":
        return store.listing(db, args)
    elif op == "selectionIds":
        return store.selection_ids(db, args)
    elif op == "markRead":
        return store.mark_read(db, args)
    elif op == "mergeLegacy":
        return store.merge_legacy(db, args["accountId"])
    elif op == "get":
        return {"message":store.get(db,args["id"])}
    elif op == "replyFormat":
        import transport
        src = store.get(db, args["id"])
        if src["remoteId"]:
            return transport.reply_format(credentials(db, src["accountId"]), src["remoteId"], progress=progress)
        # A local sent reply already has its quoted formatting and ancestors.
        import replyhtml
        from email.message import EmailMessage
        mime = EmailMessage()
        replyhtml.set_body(mime, src)
        html = mime.get_body(preferencelist=("html",))
        source = replyhtml.safe_fragment(html.get_content()) if html else ""
        ctx = src["replyContext"]
        refs = replyhtml.reference_ids(ctx.get("references"), src["inReplyTo"])
        return {"html":source, "references":" ".join(refs),
                "text":transport._text(source.encode(), "utf-8", "text/html", for_print=True) if source else ""}
    elif op == "update":
        return store.update(db, args)
    elif op == "download":
        download(db, args)
    elif op in ("exportEml", "printMail"):
        return mail_output(db, op, args, progress)
    elif op in ("draft", "send"):
        aid = args["accountId"]
        acc = store.account(db, aid)
        if op == "send":
            import transport
            if progress:
                progress("正在读取邮箱凭据…")
            login = credentials(db, aid, interactive=True)
            if progress:
                progress("正在准备邮件…")
            args["messageId"] = transport.send(login, args, progress=progress)
        elif args.get("attachments"):
            import eml
            eml.remember_attachments(args)
        try:
            return {"id":store.put_outgoing(db, acc, args, op == "send")}
        except Exception:
            if op == "send":
                raise Problem("服务器已接受邮件，但本地副本未保存。请勿重复发送。") from None
            raise
    else:
        raise Problem("不支持的操作。")
    return {}


def friendly(exc):
    if isinstance(exc, Problem):
        return str(exc)
    if isinstance(exc, sqlite3.Error):
        return "本地邮件库操作失败，请检查磁盘空间和访问权限。"
    if isinstance(exc, ImportError):
        return "邮件组件不完整，请重新安装风铃邮件及运行依赖。"
    if "transport" in sys.modules:
        return sys.modules["transport"].error_text(exc)
    return "操作失败，请检查输入、文件路径和本地数据目录。"


if __name__ == "__main__":
    os.umask(0o077)
    if sys.argv[1:] == ["watch"]:
        import monitor
        monitor.run(credentials, friendly)
    else:
        try:
            payload = json.load(sys.stdin.buffer)
            op, args = payload["op"], payload.get("args", {})
            no_database = op == "ensureService" or (op == "printMail" and "path" in args)
            db = None if no_database else store.connect()
            result = dispatch(db, op, args, send_progress)
        except Exception as exc:
            result = {"error":friendly(exc)}
        sys.stdout.buffer.write(store.encode(result).encode("utf-8"))
