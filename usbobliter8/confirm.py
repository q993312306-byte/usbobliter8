"""Safety confirmations for destructive actions."""

from __future__ import annotations

ERASE_CONFIRM_TEXT = "ERASE"


def erase_confirmation_valid(owner_checked: bool, typed: str) -> bool:
    """Return True when ownership is affirmed and the typed token matches."""
    return bool(owner_checked) and typed.strip() == ERASE_CONFIRM_TEXT
