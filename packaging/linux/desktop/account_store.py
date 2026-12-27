"""Account-only login Secret Service custody; never a filesystem fallback."""
from __future__ import annotations

import base64
import hashlib
import json
import re
import threading

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

SCHEMA = "ai.happyranch.LinuxAccount.v1"
LOGIN = "/org/freedesktop/secrets/collection/login"


class StoreError(Exception):
    """Closed categories only; never propagate provider diagnostics."""


class SecretRecord(dict):
    """Explicit JSON serialization remains available; ordinary repr is closed."""
    def __repr__(self) -> str:
        return "AccountRecord(<redacted>)"

    __str__ = __repr__


def encode64(value: bytes) -> str:
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def decode64(value: str, size: int = 32) -> bytes:
    if type(value) is not str or re.fullmatch(r"[A-Za-z0-9_-]+", value) is None:
        raise ValueError("invalid account data")
    raw = base64.urlsafe_b64decode(value + "=" * (-len(value) % 4))
    if len(raw) != size or encode64(raw) != value:
        raise ValueError("invalid account data")
    return raw


def strict_json(raw: bytes, *, max_bytes: int = 8192) -> dict:
    def pairs(items: list) -> dict:
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("invalid account data")
            result[key] = value
        return result
    if not 0 < len(raw) <= max_bytes:
        raise ValueError("invalid account data")
    value = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
                       parse_constant=lambda _v: (_ for _ in ()).throw(ValueError()))
    def depth(node: object, level: int = 0) -> None:
        if level > 16:
            raise ValueError("invalid account data")
        if isinstance(node, (dict, list)):
            for child in node.values() if isinstance(node, dict) else node:
                depth(child, level + 1)
    depth(value)
    if type(value) is not dict:
        raise ValueError("invalid account data")
    return value


class AccountStore:
    def __init__(self, environment: str, origin: str) -> None:
        self.environment, self.origin = environment, origin
        self.attrs = {k: hashlib.sha256(v.encode()).hexdigest()
                      for k, v in (("environment", environment), ("origin", origin))}
        self.lock = threading.Lock()

    def __repr__(self) -> str:
        return "AccountStore(<redacted>)"

    def _run(self, operation: object) -> object:
        with self.lock:
            timer = None
            try:
                import gi
                gi.require_version("Secret", "1")
                from gi.repository import Gio, Secret
                cancel = Gio.Cancellable()
                timer = threading.Timer(15, cancel.cancel)
                timer.start()
                service = Secret.Service.get_sync(Secret.ServiceFlags.OPEN_SESSION, cancel)
                collection = Secret.Collection.for_alias_sync(
                    service, "default", Secret.CollectionFlags.LOAD_ITEMS, cancel)
                if collection is None or collection.get_object_path() != LOGIN:
                    raise StoreError("unavailable")
                if collection.get_locked():
                    raise StoreError("locked")
                schema = Secret.Schema.new(SCHEMA, Secret.SchemaFlags.NONE,
                    {k: Secret.SchemaAttributeType.STRING for k in self.attrs})
                return operation(Secret, collection, schema, cancel)
            except StoreError:
                raise
            except Exception:
                pass
            finally:
                if timer is not None:
                    timer.cancel()
            raise StoreError("unavailable")

    def _items(self, secret: object, collection: object, cancel: object) -> list:
        # Fresh collection-scoped discovery, including after deletion. Never
        # UNLOCK, create a collection, or search an alternate/session collection.
        items = collection.search_sync(None, {"xdg:schema": SCHEMA}, secret.SearchFlags.ALL, cancel)
        if len(items) > 256:
            raise StoreError("unavailable")
        matches = []
        for item in items:
            attrs = item.get_attributes()
            if (set(attrs) == {"xdg:schema", *self.attrs}
                    and all(type(attrs[k]) is str and re.fullmatch(r"[0-9a-f]{64}", attrs[k]) for k in self.attrs)):
                if attrs == {"xdg:schema": SCHEMA, **self.attrs}:
                    matches.append(item)
            elif not any(type(attrs.get(k)) is str and re.fullmatch(r"[0-9a-f]{64}", attrs[k])
                         and attrs[k] != value for k, value in self.attrs.items()):
                # An unreadable/missing identity could be ours. Never claim
                # absence or silently overwrite it; known other profiles stay.
                raise StoreError("invalid")
        return matches

    def _decode(self, raw: str) -> dict:
        try:
            value = strict_json(raw.encode("utf-8"))
            if (set(value) != {"version", "environment", "origin", "private_key", "public_key", "label", "session"}
                    or type(value["version"]) is not int or value["version"] != 1
                    or value["environment"] != self.environment or value["origin"] != self.origin
                    or type(value["label"]) is not str
                    or len(value["label"].encode()) > 128
                    or any(not c.isprintable() for c in value["label"])
                    or value["session"] is not None and type(value["session"]) is not dict):
                raise ValueError()
            key = Ed25519PrivateKey.from_private_bytes(decode64(value["private_key"]))
            public = key.public_key().public_bytes(serialization.Encoding.Raw, serialization.PublicFormat.Raw)
            if public != decode64(value["public_key"]):
                raise ValueError()
            if value["session"] is not None:
                value["session"] = SecretRecord(value["session"])
            return SecretRecord(value)
        except Exception:
            pass
        raise StoreError("invalid")

    def _read(self, item: object, cancel: object) -> dict:
        if item.get_attributes() != {"xdg:schema": SCHEMA, **self.attrs}:
            raise StoreError("invalid")
        if item.get_locked() or not item.load_secret_sync(cancel) or item.get_secret() is None:
            raise StoreError("unavailable")
        return self._decode(item.get_secret().get_text())

    def load(self) -> dict | None:
        def read(secret: object, collection: object, _schema: object, cancel: object) -> dict | None:
            items = self._items(secret, collection, cancel)
            if not items:
                return None
            if len(items) != 1:
                raise StoreError("invalid")
            return self._read(items[0], cancel)
        return self._run(read)

    def save(self, value: dict) -> None:
        raw = json.dumps(value, separators=(",", ":"), ensure_ascii=True)
        self._decode(raw)
        def write(secret: object, collection: object, schema: object, cancel: object) -> None:
            self._items(secret, collection, cancel)
            item = secret.Item.create_sync(collection, schema, self.attrs, "HappyRanch account",
                secret.Value.new(raw, -1, "text/plain"), secret.ItemCreateFlags.REPLACE, cancel)
            if item is None or self._read(item, cancel) != value:
                raise StoreError("saveFailed")
            items = self._items(secret, collection, cancel)
            if len(items) != 1 or self._read(items[0], cancel) != value:
                raise StoreError("saveFailed")
        self._run(write)

    def delete(self) -> None:
        def remove(secret: object, collection: object, _schema: object, cancel: object) -> None:
            for item in self._items(secret, collection, cancel):
                if not item.delete_sync(cancel):
                    raise StoreError("removalIncomplete")
            if self._items(secret, collection, cancel):
                raise StoreError("removalIncomplete")
        self._run(remove)
