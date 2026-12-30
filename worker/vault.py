# SPDX-FileCopyrightText: 2026 Aeolian contributors
# SPDX-License-Identifier: GPL-3.0-or-later
"""One Secret Service item per account. No passwords in SQLite or argv."""
import json
from store import Problem

ERROR = "无法使用系统密钥环。请解锁 KWallet 或启动 Secret Service，再重试。"
LOCKED = "系统密钥环已锁定。请解锁后重试，或点「立即同步」打开系统解锁提示。"
MISSING = "密钥环中无此账户的凭据，请重新填写密码或授权码。"
SCHEMA = "org.aeolian.Mail.Account"
LEGACY_SCHEMA = "org.qingyou.Mail.Account"


class Locked(Problem):
    def __init__(self):
        super().__init__(LOCKED)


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


def _search(secret, service, schema, aid):
    return service.search_sync(schema, {"account": aid}, secret.SearchFlags.ALL, None) or ()


def _locked_items(secret, service, aid):
    # Some providers mask schema attributes until a collection is unlocked.
    # Search by account for lock state only. Never load a secret this way.
    return [item for item in _search(secret, service, None, aid) if item.get_locked()]


def _locked_default(secret, service):
    collection = secret.Collection.for_alias_sync(service, "default", secret.CollectionFlags.NONE, None)
    return collection if collection and collection.get_locked() else None


def _read(aid):
    try:
        secret, _ = backend()
        service = secret.Service.get_sync(secret.ServiceFlags.NONE, None)
        for name in (SCHEMA, LEGACY_SCHEMA):
            _, schema = backend(name)
            items = _search(secret, service, schema, aid)
            for item in items:
                if not item.get_locked() and item.load_secret_sync(None):
                    pair = json.loads(item.get_secret().get_text())
                    return pair["incoming"], pair["outgoing"]
            # Respect the current schema's precedence when it is locked.
            if any(item.get_locked() for item in items):
                raise Locked()
        if _locked_items(secret, service, aid) or _locked_default(secret, service):
            raise Locked()
    except Problem:
        raise
    except Exception:
        raise Problem(ERROR) from None
    raise Problem(MISSING)


def read(aid, *, interactive=False):
    try:
        return _read(aid)
    except Locked:
        if not interactive:
            raise
        unlock([aid])
        return _read(aid)


def unlock(aids, progress=None):
    """Ask the platform to unlock matching items after a manual sync click."""
    if not aids:
        return
    try:
        secret, _ = backend()
        service = secret.Service.get_sync(secret.ServiceFlags.NONE, None)
        matched = [_search(secret, service, None, aid) for aid in aids]
        items = [item for matches in matched for item in matches if item.get_locked()]
        if not items and any(not matches for matches in matched):
            # Some providers do not expose enough item metadata while locked.
            if collection := _locked_default(secret, service):
                items.append(collection)
        if not items:
            return
        if progress:
            progress("等待系统密钥环解锁…")
        count, _ = service.unlock_sync(items, None)
        if not count:
            raise Locked()
    except Problem:
        raise
    except Exception:
        raise Problem(ERROR) from None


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
