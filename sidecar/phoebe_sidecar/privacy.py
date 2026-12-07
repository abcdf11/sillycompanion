"""Privacy filter for the active-window title the user may opt in to share.

Dependency-free (cheap to import). The desktop shell filters too; the sidecar re-checks
every title it receives so a misbehaving client cannot leak a sensitive one into prompts.
"""

from __future__ import annotations

import re

PRIVATE_PLACEHOLDER = "a private window"
MAX_TITLE_CHARS = 200

# Same intent as the original Phoebe watcher, extended: password managers, banking,
# sign-in / 2FA, private browsing, payments and secrets.
SENSITIVE_KEYWORDS = (
    "password",
    "1password",
    "bitwarden",
    "keepass",
    "lastpass",
    "dashlane",
    "proton pass",
    "keychain",
    "credential",
    "incognito",
    "inprivate",
    "private browsing",
    "private window",
    "bank",
    "banking",
    "paypal",
    "wallet",
    "checkout",
    "payment",
    "sign in",
    "sign-in",
    "signin",
    "log in",
    "login",
    "two-factor",
    "2fa",
    "authenticator",
    "verification code",
    "one-time code",
    "otp",
    "recovery code",
    "secret",
)

# The companion's own windows are never reported.
OWN_WINDOW_MARKERS = ("sillycompanion", "phoebe chubby", "phoebe studio")

_CONTROL = re.compile(r"[\x00-\x1f\x7f]+")
# keywords must start a word ("Passwords", "Banking" match; "hotpot" does not match "otp")
_SENSITIVE = re.compile(r"(?<![a-z0-9])(?:" + "|".join(re.escape(k) for k in SENSITIVE_KEYWORDS) + ")")


def is_sensitive_title(title: str) -> bool:
    low = (title or "").strip().lower()
    return bool(low) and _SENSITIVE.search(low) is not None


def sanitize_window_title(title: object) -> str:
    """Title safe to show the model: '' for nothing/own windows, a placeholder for private ones."""
    text = _CONTROL.sub(" ", str(title or "")).strip()
    text = re.sub(r"\s+", " ", text)[:MAX_TITLE_CHARS]
    if not text:
        return ""
    low = text.lower()
    if any(marker in low for marker in OWN_WINDOW_MARKERS):
        return ""
    if is_sensitive_title(text):
        return PRIVATE_PLACEHOLDER
    return text


__all__ = ["sanitize_window_title", "is_sensitive_title", "PRIVATE_PLACEHOLDER", "SENSITIVE_KEYWORDS"]
