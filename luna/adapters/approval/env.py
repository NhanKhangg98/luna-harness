"""The only module that reads the approval environment variables (Wave A).

Moves into Luna_Settings with Requirement 19 (task 24.2). Until then every
other module imports the helpers or the variable-name constants from here.
"""
from __future__ import annotations

import os
from pathlib import Path

KEY_FILE_VAR = "LUNA_APPROVER_KEY_FILE"
APPROVERS_FILE_VAR = "LUNA_APPROVERS_FILE"
FINGERPRINT_PIN_VAR = "LUNA_APPROVER_KEY_FINGERPRINT"
APPROVAL_TOKEN_VAR = "LUNA_APPROVAL_TOKEN"
PASSPHRASE_VAR = "LUNA_APPROVER_PASSPHRASE"
APPROVALS_VARS = (KEY_FILE_VAR, APPROVERS_FILE_VAR, FINGERPRINT_PIN_VAR, APPROVAL_TOKEN_VAR)

DEFAULT_KEY_FILE = Path("~/.luna/keys/approver.key.json")
DEFAULT_APPROVERS_FILE_NAME = "luna-approvers.json"


def approver_key_file() -> Path:
    """Encrypted signing key location (D2). Outside the workspace by default."""
    raw = os.getenv(KEY_FILE_VAR, "").strip()
    return Path(raw).expanduser() if raw else DEFAULT_KEY_FILE.expanduser()


def approvers_file(workspace: Path | None = None) -> Path:
    """Registered public keys (`luna-approvers.json`), committed at the workspace root (D2)."""
    raw = os.getenv(APPROVERS_FILE_VAR, "").strip()
    if raw:
        return Path(raw).expanduser()
    return (workspace or Path.cwd()) / DEFAULT_APPROVERS_FILE_NAME


def parse_pinned_fingerprints(raw: str | None) -> frozenset[str]:
    return frozenset(part.strip() for part in (raw or "").split(",") if part.strip())


def pinned_fingerprints() -> frozenset[str]:
    """Key_Fingerprint values pinned in the CI environment (D7). Comma separated."""
    return parse_pinned_fingerprints(os.getenv(FINGERPRINT_PIN_VAR))


def approval_token() -> str | None:
    """Presigned_Approval_Token passed through the environment (not a secret, D4)."""
    raw = os.getenv(APPROVAL_TOKEN_VAR, "").strip()
    return raw or None


STRICT_TTY_VAR = "LUNA_STRICT_TTY_APPROVAL"


def strict_tty_env_set() -> bool:
    """Legacy switch, still accepted but without effect since Requirement 2 (D6)."""
    return os.getenv(STRICT_TTY_VAR, "").strip().lower() in ("1", "true", "yes")


def passphrase_env_present() -> bool:
    """True when someone tried to hand the passphrase over through the environment (2.15)."""
    return bool(os.getenv(PASSPHRASE_VAR))


__all__ = [
    "APPROVALS_VARS",
    "APPROVAL_TOKEN_VAR",
    "APPROVERS_FILE_VAR",
    "FINGERPRINT_PIN_VAR",
    "KEY_FILE_VAR",
    "PASSPHRASE_VAR",
    "STRICT_TTY_VAR",
    "approval_token",
    "approver_key_file",
    "approvers_file",
    "parse_pinned_fingerprints",
    "passphrase_env_present",
    "pinned_fingerprints",
    "strict_tty_env_set",
]
