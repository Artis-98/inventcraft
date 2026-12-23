"""The person's Anthropic API key: in the system's own password store
(Windows Credential Manager, macOS Keychain, Secret Service on Linux) and
nowhere else, never in the preferences, a document or a log.

Without a password store the key is held until the program closes. A key in
the environment, or a sign-in made with Anthropic's own ``ant`` tool, works
without one stored here: the Anthropic library finds those by itself.
"""
from __future__ import annotations

import os
from typing import Optional

SERVICE = "InventCraft AI Chat"
USER = "anthropic-api-key"
_held: Optional[str] = None            # when there is no password store


def _store():
    """The system's password store, or None."""
    try:
        import keyring
        from keyring.backends import fail
    except ImportError:
        return None
    try:
        return None if isinstance(keyring.get_keyring(), fail.Keyring) \
            else keyring
    except Exception:                                       # noqa: BLE001
        return None


def saved() -> str:
    if _held:
        return _held
    store = _store()
    try:
        return (store.get_password(SERVICE, USER) or "") if store else ""
    except Exception:                                       # noqa: BLE001
        return ""


def save(key: str) -> bool:
    """Keep the key. False when only until the program closes."""
    global _held
    key = key.strip()
    store = _store()
    if store is not None:
        try:
            store.set_password(SERVICE, USER, key)
            _held = None
            return True
        except Exception:                                   # noqa: BLE001
            pass
    _held = key
    return False


def forget() -> None:
    global _held
    _held = None
    store = _store()
    if store is not None:
        try:
            store.delete_password(SERVICE, USER)
        except Exception:                                   # noqa: BLE001
            pass                       # there was none


def looks_right(key: str) -> bool:
    key = key.strip()
    return key.startswith("sk-ant-") and len(key) > 20 \
        and not any(c.isspace() for c in key)


def elsewhere() -> str:
    """Where else the library would find a way in, in words, or ''."""
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"):
        if os.environ.get(name, "").strip():
            return "the %s variable" % name
    try:
        from anthropic.lib.credentials._constants import _config_dir
        folder = _config_dir() / "credentials"
        if folder.is_dir() and any(folder.iterdir()):
            return "the Anthropic sign-in on this computer"
    except Exception:                                       # noqa: BLE001
        pass
    return ""


def ready() -> bool:
    return bool(saved() or elsewhere())
