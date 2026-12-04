"""CLI side of a Type-1 approval: show what is approved, then obtain a credential.

Two paths converge on the same `ApprovalGuard.authorize` call in the core:
a Presigned_Approval_Token (`--approval-token` or the environment), or an
interactive passphrase prompt on the console device (D5: 300 s credential).
"""
from __future__ import annotations

from dataclasses import dataclass

from luna.adapters.approval import wiring
from luna.adapters.cli.console import console
from luna.core.ports.approver import (
    ApprovalCredential,
    ApprovalRequest,
    Approver,
    ApproverUnavailableError,
    CredentialInvalidError,
)
from luna.core.security.approval_audit import CredentialSource

INTERACTIVE_TTL_SECONDS = 300


@dataclass
class CredentialAttempt:
    credential: ApprovalCredential | None
    source: CredentialSource
    unavailable: bool = False
    message: str = ""


def print_approval_request(request: ApprovalRequest, *, to_stderr: bool = False) -> None:
    """Shows id, summary and content hash before any passphrase prompt (2.16)."""
    target = console
    if to_stderr:
        from rich.console import Console

        target = Console(stderr=True)
    target.print("[bold yellow]🔏 Yêu cầu duyệt Type-1[/bold yellow]")
    target.print(f"  • ID: [bold]{request.object_id}[/bold] ({request.object_type})")
    target.print(f"  • Tóm tắt: {request.summary or '-'}", markup=False, highlight=False)
    target.print(f"  • Hash nội dung (SHA-256): {request.content_sha256}")


def obtain_credential(
    request: ApprovalRequest,
    *,
    token_option: str | None,
    approver: Approver | None,
    ttl_seconds: int = INTERACTIVE_TTL_SECONDS,
    quiet: bool = False,
) -> CredentialAttempt:
    token = wiring.token_from_option_or_env(token_option)
    if token:
        try:
            return CredentialAttempt(credential=wiring.parse_token(token), source="presigned_token")
        except CredentialInvalidError as err:
            return CredentialAttempt(credential=None, source="presigned_token", message=err.message)
    print_approval_request(request, to_stderr=quiet)
    if approver is None:
        return CredentialAttempt(None, "signed_key", unavailable=True, message="Không có adapter duyệt.")
    try:
        return CredentialAttempt(credential=approver.issue(request, ttl_seconds=ttl_seconds), source="signed_key")
    except ApproverUnavailableError as err:
        return CredentialAttempt(None, "signed_key", unavailable=True, message=err.message)
    except (OSError, ValueError) as err:
        return CredentialAttempt(None, "signed_key", unavailable=True, message=f"{type(err).__name__}: {err}")


__all__ = ["INTERACTIVE_TTL_SECONDS", "CredentialAttempt", "obtain_credential", "print_approval_request"]
