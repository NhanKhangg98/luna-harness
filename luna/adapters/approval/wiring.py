"""Start-up wiring of the default Approver_Port adapter and the Approval_Guard.

CLI and MCP call these factories (through the module, so tests can patch them).
"""
from __future__ import annotations

from pathlib import Path

from luna.core.ports.approver import ApprovalCredential, Approver, decode_token
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.nonce_store import FileNonceStore, NonceStore
from luna.settings import LunaSettings
from luna.settings_context import current as current_settings


def make_approver(workspace: Path | None = None) -> Approver:
    """Default adapter: Signing_Key_Approver reading the passphrase from the console (2.12)."""
    from luna.adapters.approval.signing_key import default_signing_key_approver

    return default_signing_key_approver(workspace=workspace)


def make_guard(
    approver: Approver | None,
    settings: LunaSettings | None = None,
    *,
    workspace: Path | None = None,
    nonce_store: NonceStore | None = None,
) -> ApprovalGuard:
    active = settings or current_settings()
    store = (
        nonce_store
        if nonce_store is not None
        else FileNonceStore(active.approval_state_dir(workspace) / "used-nonces.json")
    )
    return ApprovalGuard(approver, pinned_fingerprints=active.pinned_fingerprints(), nonce_store=store)


def token_from_option_or_env(option_value: str | None, settings: LunaSettings | None = None) -> str | None:
    """`--approval-token` wins over the environment variable."""
    if option_value and option_value.strip():
        return option_value.strip()
    return (settings or current_settings()).approval_token()


def parse_token(token: str) -> ApprovalCredential:
    return decode_token(token)


__all__ = ["make_approver", "make_guard", "parse_token", "token_from_option_or_env"]
