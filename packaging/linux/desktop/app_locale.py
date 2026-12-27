"""Native-owned, installation-local language preference; stdlib only.

Closed API: load() and current() lazily initialize once and return a fresh
{"current": "en" | "zh-CN", "persisted": bool} snapshot. set(value) returns
the same shape, retaining a session-only choice if persistence fails. Invalid
values raise ValueError without changing memory or disk. Repeated load() never
discards a session-only choice; restart the process to re-read saved state.

The file is $XDG_CONFIG_HOME/happyranch/locale (absolute XDG path only), else
~/.config/happyranch/locale: ASCII en or zh-CN, with an optional final newline.
Missing/invalid/unsafe/unreadable files fall back to the unchanged LANG rule:
LANG.lower().startswith("zh") -> zh-CN, otherwise en. Reads are bounded to 64
bytes, nonblocking, regular-file only, with no symlink traversal. Writes use a
private same-directory temporary file, flush/fsync, atomic replace and directory
fsync. Every write also fsyncs every containing directory from / through the
config parent after opening each child without following links, even if that
child already existed, confirming entries left by earlier failed writes. A
post-replace sync failure can leave new bytes visible, but returns persisted=False
because durability was not confirmed.

One native process owns this module with stable environment after first access.
A single lock covers state AND disk I/O: threaded calls are linearized in lock
acquisition order, so an older write cannot complete after a newer write. There
is no cross-process ordering guarantee. Callers receive snapshots, not shared
mutable state. The Main adapter serializes admission, replies and publication;
the shell reads the preference for native menus/dialogs at next launch. Live
web translation is owned by the web's native locale adapter.
"""
from __future__ import annotations

import os
from pathlib import Path
import secrets
import stat
import threading

_lock = threading.Lock()
_state: dict[str, str | bool] | None = None
_limit = 64

ACCOUNT_COPY = {
    "title": ("Account", "账户"),
    "signed_out": ("Signed out", "未登录"),
    "waiting": ("Waiting for browser", "等待浏览器完成登录"),
    "signed_in": ("Signed in", "已登录"),
    "checking": ("Checking account authorization…", "正在检查账户授权…"),
    "unavailable": ("authorization unavailable", "授权不可用"),
    "sign_in_again": ("Sign in again", "请重新登录"),
    "protocol": ("Sign-in could not be completed. Try again.", "无法完成登录。请重试。"),
    "rate_limited": ("Too many sign-in attempts. Try again later.", "登录尝试过于频繁。请稍后重试。"),
    "saved": ("Saved in the login keyring", "已保存到登录密钥环"),
    "memory_only": ("not saved — you'll need to sign in again after closing", "未保存 — 关闭后需要重新登录"),
    "local_sign_out": ("Sign-out finished locally; server confirmation was unavailable.", "已在本机退出登录；无法获得服务器确认。"),
    "removal_uncertain": ("Saved account removal could not be confirmed. Check your login keyring.", "无法确认已移除保存的账户。请检查登录密钥环。"),
    "sign_in": ("Sign in", "登录"), "sign_out": ("Sign out", "退出登录"),
    "cancel": ("Cancel", "取消"), "retry": ("Retry", "重试"),
    "recheck": ("Recheck authorization", "重新检查授权"),
}


def account_text(key: str) -> str:
    return ACCOUNT_COPY[key][1 if current()["current"] == "zh-CN" else 0]


def _config_directory() -> Path:
    xdg = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    base = xdg if xdg.is_absolute() else Path.home() / ".config"
    return base / "happyranch"


def _open_directory(create: bool) -> int:
    # Copy the desktop descriptor-relative O_NOFOLLOW traversal convention;
    # do not import session/window modules with GTK or credential dependencies.
    path = _config_directory()
    if not path.is_absolute():
        raise ValueError("nonabsolute config directory")
    fd = os.open("/", os.O_RDONLY | os.O_DIRECTORY | os.O_CLOEXEC)
    try:
        for component in path.parts[1:]:
            if component == "..":
                raise ValueError("nonliteral config directory")
            if create:
                try:
                    os.mkdir(component, 0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(component, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC,
                            dir_fd=fd)
            try:
                if create:
                    # Any entry may survive an earlier failed creation sync.
                    os.fsync(fd)
            except BaseException:
                os.close(child)
                raise
            os.close(fd)
            fd = child
        return fd
    except BaseException:
        os.close(fd)
        raise


def _read() -> str:
    directory = _open_directory(False)
    try:
        fd = os.open("locale", os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC,
                     dir_fd=directory)
        with os.fdopen(fd, "rb") as stream:
            before = os.fstat(stream.fileno())
            if not stat.S_ISREG(before.st_mode) or before.st_size > _limit:
                raise ValueError("invalid locale file")
            raw = stream.read(_limit + 1)
            after = os.fstat(stream.fileno())
            if (len(raw) != before.st_size or len(raw) > _limit
                    or (before.st_size, before.st_mtime_ns, before.st_ctime_ns)
                    != (after.st_size, after.st_mtime_ns, after.st_ctime_ns)):
                raise ValueError("locale file changed")
            if raw not in (b"en", b"en\n", b"zh-CN", b"zh-CN\n"):
                raise ValueError("unknown locale")
            return raw.decode("ascii").rstrip("\n")
    finally:
        os.close(directory)


def _write(value: str) -> None:
    directory = _open_directory(True)
    created = False
    try:
        pending = ".locale-" + secrets.token_hex(16)
        fd = os.open(pending, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW | os.O_CLOEXEC,
                     0o600, dir_fd=directory)
        created = True
        with os.fdopen(fd, "wb") as stream:
            stream.write((value + "\n").encode("ascii"))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(pending, "locale", src_dir_fd=directory, dst_dir_fd=directory)
        os.fsync(directory)
    finally:
        try:
            if created:
                try:
                    os.unlink(pending, dir_fd=directory)
                except FileNotFoundError:
                    pass
        finally:
            os.close(directory)


def _load_locked() -> dict[str, str | bool]:
    global _state
    if _state is None:
        try:
            value, persisted = _read(), True
        except (OSError, ValueError, RuntimeError):
            value = "zh-CN" if os.environ.get("LANG", "").lower().startswith("zh") else "en"
            persisted = False
        _state = {"current": value, "persisted": persisted}
    return dict(_state)


def load() -> dict[str, str | bool]:
    """Initialize once from disk/LANG, or return the existing session snapshot."""
    with _lock:
        return _load_locked()


def current() -> dict[str, str | bool]:
    """Return a fresh current snapshot, initializing on first access."""
    return load()


def set(value: str) -> dict[str, str | bool]:
    """Choose en/zh-CN; raise ValueError for anything else, without effects."""
    global _state
    if type(value) is not str or value not in ("en", "zh-CN"):
        raise ValueError("locale must be 'en' or 'zh-CN'")
    with _lock:
        _state = {"current": value, "persisted": False}
        try:
            _write(value)
        except (OSError, ValueError, RuntimeError):
            pass
        else:
            _state["persisted"] = True
        return dict(_state)
