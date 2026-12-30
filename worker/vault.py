# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""One Secret Service item per account. No passwords in SQLite or argv."""
import json
from store import Problem

ERROR = "无法使用系统密钥环。请解锁 KWallet 或启动 Secret Service，再重试。"
SCHEMA = "org.aeolian.Mail.Account"
LEGACY_SCHEMA = "org.qingyou.Mail.Account"


def backend(name=SCHEMA):
    try:
        import gi
        gi.require_version("Secret", "1")
        from gi.repository import Secret
        schema = Secret.Schema.new(name, Secret.SchemaFlags.NONE,
                                   {"account": Secret.SchemaAttributeType.STRING})
        return Secret, schema
    except Exception:
        raise Problem(ERROR) from None


def read(aid):
    try:
        for name in (SCHEMA, LEGACY_SCHEMA):
            secret, schema = backend(name)
            data = secret.password_lookup_sync(schema, {"account": aid}, None)
            if data is not None:
                pair = json.loads(data)
                return pair["incoming"], pair["outgoing"]
    except Exception:
        raise Problem(ERROR) from None
    raise Problem("密钥环中无此账户的凭据，请重新填写密码或授权码。")


def write(aid, label, incoming, outgoing):
    secret, schema = backend()
    data = json.dumps({"incoming": incoming, "outgoing": outgoing})
    try:
        if secret.password_store_sync(schema, {"account": aid}, secret.COLLECTION_DEFAULT,
                                      "风铃邮件 · " + label, data, None):
            # Only retire the legacy entry after an explicit successful save.
            _, legacy = backend(LEGACY_SCHEMA)
            secret.password_clear_sync(legacy, {"account": aid}, None)
            return
    except Exception:
        pass
    raise Problem(ERROR)


def forget(aid):
    try:
        # If deletion fails part-way, the old credentials must not become active.
        for name in (LEGACY_SCHEMA, SCHEMA):
            secret, schema = backend(name)
            secret.password_clear_sync(schema, {"account": aid}, None)
    except Exception:
        raise Problem(ERROR) from None
