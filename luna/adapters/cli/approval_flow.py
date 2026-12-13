"""CLI side of a Type-1 approval: show what is approved, then obtain a credential.

Two paths converge on the same `ApprovalGuard.authorize` call in the core:
a Presigned_Approval_Token (`--approval-token` or the environment), or an
interactive passphrase prompt on the console device (D5: 300 s credential).
"""
from __future__ import annotations

from dataclasses import dataclass

from luna.adapters.approval import wiring
from luna.adapters.cli.console import console
from luna.core.errors import HumanApprovalRequiredError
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


def print_approval_request(
    request: ApprovalRequest, *, to_stderr: bool = False, heading: str = "🔏 Yêu cầu duyệt Type-1"
) -> None:
    """Shows id, summary and content hash before any passphrase prompt (2.16)."""
    target = console
    if to_stderr:
        from rich.console import Console

        target = Console(stderr=True)
    target.print(f"[bold yellow]{heading}[/bold yellow]")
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
    heading: str = "🔏 Yêu cầu duyệt Type-1",
) -> CredentialAttempt:
    token = wiring.token_from_option_or_env(token_option)
    if token:
        try:
            return CredentialAttempt(credential=wiring.parse_token(token), source="presigned_token")
        except CredentialInvalidError as err:
            return CredentialAttempt(credential=None, source="presigned_token", message=err.message)
    print_approval_request(request, to_stderr=quiet, heading=heading)
    if approver is None:
        return CredentialAttempt(None, "signed_key", unavailable=True, message="Không có adapter duyệt.")
    try:
        return CredentialAttempt(credential=approver.issue(request, ttl_seconds=ttl_seconds), source="signed_key")
    except ApproverUnavailableError as err:
        return CredentialAttempt(None, "signed_key", unavailable=True, message=err.message)
    except (OSError, ValueError) as err:
        return CredentialAttempt(None, "signed_key", unavailable=True, message=f"{type(err).__name__}: {err}")


def warn_if_strict_tty_env(*, to_stderr: bool = False) -> None:
    """The legacy strict-TTY switch is still accepted but has no effect (D6)."""
    from luna.settings import STRICT_TTY_VAR
    from luna.settings_context import current

    if not current().strict_tty_env_set():
        return
    from rich.console import Console

    target = Console(stderr=True) if to_stderr else console
    target.print(
        f"[yellow]⚠️ {STRICT_TTY_VAR} không còn tác dụng: duyệt Type-1 nay cần chữ ký của người duyệt "
        "(passphrase trên console hoặc --approval-token).[/yellow]"
    )


def denial_text(err: HumanApprovalRequiredError, attempt: CredentialAttempt | None) -> str:
    reason = str(err.details.get("denial_reason", ""))
    text = (
        f"Duyệt Type-1 bị từ chối ({err.code}, lý do: {reason}). Đối tượng vẫn ở HITL_PENDING. "
        "Cần người duyệt gõ passphrase trên console, hoặc truyền --approval-token do người duyệt ký sẵn "
        "(`luna approver presign`)."
    )
    if attempt is not None and attempt.message:
        text += f" Chi tiết: {attempt.message}"
    if reason == "APPROVER_UNAVAILABLE":
        text += " Chưa có khoá thì chạy `luna approver keygen` rồi `luna approver register`."
    elif reason == "CREDENTIAL_REPLAYED":
        text += " Token đã được sử dụng trước đó; cần ký token mới (`luna approver presign`)."
    elif reason == "CREDENTIAL_TTL_EXCEEDED":
        text += " Hạn token vượt trần 168 giờ (7 ngày); cần ký lại với --ttl <= 168h."
    return text


def classify_denial_text(err: HumanApprovalRequiredError, attempt: CredentialAttempt | None) -> str:
    """Why a Type-1 to Type-2 classification was refused, and what the approver does about it."""
    reason = str(err.details.get("denial_reason", ""))
    text = (
        f"Phân loại sang Type-2 bị từ chối ({err.code}, lý do: {reason}). CR vẫn là Type-1. "
        "Cần người duyệt gõ passphrase trên console, hoặc truyền --approval-token do người duyệt ký sẵn "
        "(`luna approver presign classify <mã CR>`)."
    )
    if attempt is not None and attempt.message:
        text += f" Chi tiết: {attempt.message}"
    if reason == "APPROVER_UNAVAILABLE":
        text += " Chưa có khoá thì chạy `luna approver keygen` rồi `luna approver register`."
    elif reason == "CREDENTIAL_REPLAYED":
        text += " Token đã được sử dụng trước đó; cần ký token mới (`luna approver presign classify <mã CR>`)."
    elif reason == "CREDENTIAL_TTL_EXCEEDED":
        text += " Hạn token vượt trần 168 giờ (7 ngày); cần ký lại với --ttl <= 168h."
    return text


__all__ = [
    "INTERACTIVE_TTL_SECONDS",
    "CredentialAttempt",
    "classify_denial_text",
    "denial_text",
    "obtain_credential",
    "print_approval_request",
    "warn_if_strict_tty_env",
]
