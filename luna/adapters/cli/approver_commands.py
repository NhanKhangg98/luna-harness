"""CLI sub-commands `luna approver keygen|register|show|presign` (Requirement 2, D6).

No command accepts the passphrase as an option; it is only typed on the console.

Addresses Pain Points: A-01 (agent cannot self-approve Type-1), O-05.
"""
from __future__ import annotations

import getpass
import re
from typing import Any

import typer

from luna.adapters.approval import wiring
from luna.adapters.cli.approval_flow import print_approval_request
from luna.adapters.cli.console import console
from luna.adapters.cli.json_output import emit_model
from luna.adapters.cli.messages import (
    REASON_TTL_ABOVE_MAX,
    REASON_TTL_INVALID,
    REASON_TTL_NOT_POSITIVE,
    display_message,
)
from luna.adapters.cli.output_models import (
    ApproverEntry,
    ApproverShowOutput,
    ErrorEnvelope,
    ErrorObject,
)
from luna.core.errors import InvalidInputError, LunaError
from luna.core.ports.approver import (
    MAX_APPROVAL_TTL_SECONDS,
    ApprovalRequest,
    ApproverUnavailableError,
    encode_token,
)
from luna.core.security.approval_requests import (
    cr_approval_request,
    cr_classification_request,
    cr_is_type1,
    session_approval_request,
    session_is_type1_pending,
)
from luna.core.tickets import TicketManager
from luna.settings import FINGERPRINT_PIN_VAR
from luna.settings_context import current as current_settings
from luna.settings_context import session_storage, ticket_storage

approver_app = typer.Typer(
    help="🔏 Quản lý khoá ký của người duyệt Type-1 (keygen, register, show, presign).",
    add_completion=False,
)

DEFAULT_PRESIGN_TTL = "24h"
#: A classification lowers a CR's door once; its token lives shorter than an approval token.
DEFAULT_CLASSIFY_PRESIGN_TTL = "1h"
MAX_PRESIGN_TTL_SECONDS = MAX_APPROVAL_TTL_SECONDS
_TTL_PATTERN = re.compile(r"^\s*(\d+)\s*([smhd]?)\s*$", re.IGNORECASE)
_TTL_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}


def parse_ttl(raw: str) -> int:
    """`24h`, `90m`, `3600s`, `2d` or a bare number of seconds."""
    match = _TTL_PATTERN.match(raw or "")
    if not match:
        raise InvalidInputError(
            f"Invalid TTL: '{raw}'. Valid examples: 24h, 90m, 3600s, 2d.",
            details={"reason": REASON_TTL_INVALID, "value": raw},
        )
    seconds = int(match.group(1)) * _TTL_UNITS[match.group(2).lower()]
    if seconds <= 0:
        raise InvalidInputError("TTL must be greater than 0.", details={"reason": REASON_TTL_NOT_POSITIVE})
    if seconds > MAX_PRESIGN_TTL_SECONDS:
        raise InvalidInputError(
            "TTL exceeds the 168 hour (7 day) ceiling.", details={"reason": REASON_TTL_ABOVE_MAX}
        )
    return seconds


def _fail(
    message: str, *, json_output: bool = False, code: str = "VALIDATION_ERROR", details: dict[str, Any] | None = None
) -> None:
    if json_output:
        error = ErrorObject(code=code, message=message, details=details or None)
        emit_model(ErrorEnvelope(ok=False, error=error), indent=None, dlp=False)
    else:
        console.print(f"[red]❌ {message}[/red]", markup=True, highlight=False)
    raise typer.Exit(code=1)


def _signing_approver(*, json_output: bool = False) -> Any:
    approver = wiring.make_approver()
    if not hasattr(approver, "generate_key"):
        _fail("Adapter duyệt hiện tại không hỗ trợ quản lý khoá.", json_output=json_output)
    return approver


@approver_app.command("keygen")
def approver_keygen(
    label: str | None = typer.Option(None, "--label", help="Nhãn người duyệt (mặc định: tên tài khoản OS)"),
    force: bool = typer.Option(False, "--force", help="Ghi đè tệp khoá đang có"),
) -> None:
    """Tạo cặp khoá Ed25519; hỏi passphrase hai lần trên console (tối thiểu 12 ký tự)."""
    approver = _signing_approver()
    clean_label = (label or getpass.getuser() or "approver").strip()
    try:
        fingerprint = approver.generate_key(clean_label, force=force)
    except FileExistsError as err:
        _fail(f"{err}", code="KEY_FILE_EXISTS")
    except (ApproverUnavailableError, ValueError) as err:
        _fail(str(getattr(err, "message", err)), code="APPROVER_UNAVAILABLE")
    console.print(f"[green]✅ Đã tạo khoá cho '{clean_label}' tại {approver.key_file}[/green]")
    typer.echo(f"Key_Fingerprint: {fingerprint}")
    console.print("Bước kế tiếp: `luna approver register` rồi commit tệp luna-approvers.json.")


@approver_app.command("register")
def approver_register(
    label: str | None = typer.Option(None, "--label", help="Nhãn ghi vào luna-approvers.json"),
) -> None:
    """Ghi khoá công khai của tệp khoá vào luna-approvers.json của workspace."""
    approver = _signing_approver()
    try:
        entry = approver.register(label)
    except (ApproverUnavailableError, ValueError) as err:
        _fail(str(getattr(err, "message", err)), code="APPROVER_UNAVAILABLE")
    console.print(f"[green]✅ Đã đăng ký '{entry['label']}' vào {approver.approvers_file}[/green]")
    typer.echo(f"Key_Fingerprint: {entry['fingerprint']}")


def _approver_show_warnings(
    entries: list[dict[str, Any]],
    pinned: list[str],
    *,
    approver_file_name: str,
    changed: bool,
    malformed: bool,
) -> list[str]:
    warnings: list[str] = []
    if entries and not pinned:
        warnings.append(
            f"Chưa ghim {FINGERPRINT_PIN_VAR}: mọi khoá có trong {approver_file_name} đều được chấp nhận."
        )
    elif entries and pinned and not (set(pinned) & {e["fingerprint"] for e in entries}):
        warnings.append(
            f"{FINGERPRINT_PIN_VAR} không khớp bất kỳ khoá nào trong {approver_file_name}: "
            "mọi lệnh duyệt Type-1 sẽ bị từ chối."
        )
    if malformed:
        warnings.append(
            f"Tệp {approver_file_name} có định dạng hỏng hoặc mục không hợp lệ — kiểm tra lại danh sách khoá."
        )
    if changed:
        warnings.append(
            f"Tệp {approver_file_name} đã thay đổi so với lần ghi nhận gần nhất — kiểm tra lại danh sách khoá."
        )
    return warnings


@approver_app.command("show")
def approver_show(
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """In nhãn và Key_Fingerprint các khoá đã đăng ký, kèm dòng cấu hình ghim mẫu cho CI."""
    approver = _signing_approver(json_output=json_output)
    entries = approver.registered()
    pin_line = f"{FINGERPRINT_PIN_VAR}=" + ",".join(e["fingerprint"] for e in entries)
    pinned = sorted(current_settings().pinned_fingerprints())
    changed, _, digest = (
        approver.check_registry_changed(record_if_missing=False)
        if hasattr(approver, "check_registry_changed")
        else (False, "", "")
    )
    malformed = bool(approver.registry_is_malformed()) if hasattr(approver, "registry_is_malformed") else False
    warnings = _approver_show_warnings(
        entries,
        pinned,
        approver_file_name=approver.approvers_file.name,
        changed=changed,
        malformed=malformed,
    )
    if json_output:
        output = ApproverShowOutput(
            ok=True,
            approvers_file=str(approver.approvers_file),
            approvers=[ApproverEntry(**entry) for entry in entries],
            ci_pin=pin_line,
            pinned=bool(pinned),
            pinned_fingerprints=pinned,
            registry_sha256=digest,
            registry_changed=changed,
            warnings=warnings,
        )
        emit_model(output, indent=2, dlp=False)  # fingerprints are public; printed as before
        return
    if not entries:
        console.print(f"[yellow]Chưa có khoá nào trong {approver.approvers_file}.[/yellow]")
        for warn in warnings:
            console.print(f"[yellow]⚠️ {warn}[/yellow]")
        return
    for e in entries:
        typer.echo(f"{e['label']}\t{e['fingerprint']}")
    typer.echo(f"# Ghim ở CI: {pin_line}")
    if pinned:
        console.print(f"[green]🔒 Đã ghim {len(pinned)} khoá qua {FINGERPRINT_PIN_VAR}.[/green]")
    for warn in warnings:
        console.print(f"[yellow]⚠️ {warn}[/yellow]")


def _presign_cr_request(object_id: str, *, classify: bool) -> tuple[ApprovalRequest, str]:
    """The request to sign for a Type-1 CR: its approval, or (`classify`) its classification as Type-2."""
    try:
        cr = ticket_storage().get_cr(object_id)
    except ValueError as err:
        _fail(str(err))
    if cr is None:
        _fail(f"Không tìm thấy Change Request '{object_id}'.", code="NOT_FOUND")
    if not cr_is_type1(cr):
        _fail(f"{object_id} không phải CR Type-1; không cần token.")
    if classify:
        try:  # 1D: do not sign a token the session floor will refuse
            TicketManager(storage=ticket_storage(), session_storage=session_storage()).check_door_floor(object_id)
        except LunaError as err:
            _fail(display_message(err), code=err.code, details=err.details)
        return cr_classification_request(cr), "🔏 Yêu cầu phân loại Type-2"
    return cr_approval_request(cr), "🔏 Yêu cầu duyệt Type-1"


def _presign_session_request(object_id: str) -> tuple[ApprovalRequest, str]:
    try:
        session = session_storage().get(object_id)
    except ValueError as err:
        _fail(str(err))
    if session is None:
        _fail(
            f"Không tìm thấy phiên '{object_id}'.",
            code="NOT_FOUND",
            details={"session_id": object_id, "kind": "session"},
        )
    if not session_is_type1_pending(session):
        _fail(f"Phiên '{object_id}' không có checkpoint Type-1 đang chờ duyệt.")
    return session_approval_request(session), "🔏 Yêu cầu duyệt Type-1"


@approver_app.command("presign")
def approver_presign(
    kind: str = typer.Argument(..., help="Loại đối tượng: cr, session hoặc classify (phân loại CR sang Type-2)"),
    object_id: str = typer.Argument(..., help="Mã CR (CR-001) hoặc session ID"),
    ttl: str | None = typer.Option(
        None, "--ttl", help="Hạn token (mặc định 24h, riêng classify là 1h; trần 168h)"
    ),
) -> None:
    """Ký sẵn Presigned_Approval_Token cho một đối tượng Type-1 (dùng ở shell không tương tác/CI)."""
    try:
        default_ttl = DEFAULT_CLASSIFY_PRESIGN_TTL if kind.strip().lower() == "classify" else DEFAULT_PRESIGN_TTL
        ttl_seconds = parse_ttl(ttl if ttl is not None else default_ttl)
    except ValueError as err:
        _fail(display_message(err) if isinstance(err, LunaError) else str(err))
    kind_clean = kind.strip().lower()
    if kind_clean in ("cr", "classify"):
        request, heading = _presign_cr_request(object_id, classify=kind_clean == "classify")
    elif kind_clean == "session":
        request, heading = _presign_session_request(object_id)
    else:
        _fail("Loại đối tượng phải là 'cr', 'session' hoặc 'classify'.")
    print_approval_request(request, heading=heading)
    approver = wiring.make_approver()
    try:
        credential = approver.issue(request, ttl_seconds=ttl_seconds)
    except ApproverUnavailableError as err:
        _fail(err.message, code="APPROVER_UNAVAILABLE")
    console.print(f"[green]✅ Token hết hạn lúc {credential.payload.expires_at}[/green]")
    typer.echo(encode_token(credential))


__all__ = ["approver_app", "parse_ttl"]
