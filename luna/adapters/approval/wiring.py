"""Start-up wiring of the default Approver_Port adapter and the Approval_Guard.

CLI and MCP call these factories (through the module, so tests can patch them).
"""
from __future__ import annotations

from pathlib import Path

from luna.adapters.approval import env
from luna.core.ports.approver import ApprovalCredential, Approver, decode_token
from luna.core.security.approval_guard import ApprovalGuard


def make_approver(workspace: Path | None = None) -> Approver:
    """Default adapter: Signing_Key_Approver reading the passphrase from the console (2.12)."""
    from luna.adapters.approval.signing_key import default_signing_key_approver

    return default_signing_key_approver(workspace=workspace)


def make_guard(approver: Approver | None) -> ApprovalGuard:
    return ApprovalGuard(approver, pinned_fingerprints=env.pinned_fingerprints())


def token_from_option_or_env(option_value: str | None) -> str | None:
    """`--approval-token` wins over the environment variable."""
    if option_value and option_value.strip():
        return option_value.strip()
    return env.approval_token()


def parse_token(token: str) -> ApprovalCredential:
    return decode_token(token)


__all__ = ["make_approver", "make_guard", "parse_token", "token_from_option_or_env"]
