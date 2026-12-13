from __future__ import annotations

import re

_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{3,31}$")


def normalize_tg_username(raw: str) -> str | None:
    """Normalize ``@user``, ``user``, or ``https://t.me/user`` to ``@user``; return ``None`` if invalid."""
    text = raw.strip()
    for prefix in ("https://t.me/", "http://t.me/", "t.me/"):
        if text.lower().startswith(prefix):
            text = text[len(prefix) :]
            break
    text = text.lstrip("@").strip()
    if "/" in text or "?" in text:
        return None
    if not _USERNAME_RE.match(text):
        return None
    return f"@{text}"
