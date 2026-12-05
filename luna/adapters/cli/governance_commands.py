"""CLI sub-commands for PlanTask Execution Tracker (`luna task`), Change Requests (`luna cr`), and Bug Tickets (`luna bug`).

All commands support dual output:
- Human-readable Rich tables by default.
- Clean machine-readable JSON (`--json`, zero Rich banner/ANSI noise — solves T-05).
"""

from __future__ import annotations

from enum import Enum
from typing import Any, NoReturn

import typer

from luna.adapters.approval import wiring
from luna.adapters.cli.approval_flow import (
    CredentialAttempt,
    denial_text,
    obtain_credential,
    warn_if_strict_tty_env,
)
from luna.adapters.cli.console import (
    console,
    display_tasks_table,
    display_tickets_table,
    print_banner,
)
from luna.adapters.cli.json_output import emit_json
from luna.adapters.cli.settings_context import session_storage, ticket_storage
from luna.core.errors import HumanApprovalRequiredError
from luna.core.security.approval_requests import cr_approval_request, cr_is_type1
from luna.core.tasks import TaskStatus, TaskTracker
from luna.core.tickets import (
    BugSeverity,
    CRStatus,
    DoorType,
    TicketManager,
    TicketType,
)

task_app = typer.Typer(
    help="📋 Quản lý tiến độ thực thi PlanTask có cưỡng chế DAG & bằng chứng (Q-06/Q-09).",
    add_completion=False,
)
cr_app = typer.Typer(
    help="🔀 Quản lý vòng đời Change Request (CR-xxx) cho thay đổi phạm vi/kiến trúc (R-03/R-05).",
    add_completion=False,
)
bug_app = typer.Typer(
    help="🐞 Quản lý vòng đời Bug Ticket (BUG-xxx) cho lỗi ngoài biên / sau merge (L-04).",
    add_completion=False,
)


def _emit_json(payload: dict[str, Any]) -> None:
    emit_json(payload)  # DLP-filtered shared emitter (8.4)


def _fail(
    message: str, *, json_output: bool, code: str = "VALIDATION_ERROR", reason: str | None = None
) -> NoReturn:
    if json_output:
        error: dict[str, Any] = {"code": code, "message": message}
        if reason is not None:
            error["reason"] = reason
        _emit_json({"ok": False, "error": error})
    else:
        console.print(f"[red]❌ {message}[/red]")
    raise typer.Exit(code=1)


def _parse_enum(enum_cls: type[Enum], raw: str, label: str, *, json_output: bool) -> Any:
    cleaned = raw.strip()
    for member in enum_cls:
        if member.value.lower() == cleaned.lower() or member.name.lower() == cleaned.lower():
            return member
    allowed = ", ".join(m.value for m in enum_cls)
    _fail(f"Giá trị {label} không hợp lệ: '{raw}'. Hợp lệ: {allowed}.", json_output=json_output)


# ============================================================================
# `luna task` — PlanTask Execution Tracker
# ============================================================================


@task_app.command("init")
def task_init(
    session_id: str = typer.Argument(..., help="Session ID đã có planning_spec"),
    overwrite: bool = typer.Option(False, "--overwrite", help="Ghi đè danh sách task hiện có"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Khởi tạo PlanTask Execution Tracker từ planning_spec của phiên."""
    if not json_output:
        print_banner()
    tracker = TaskTracker(session_storage=session_storage())
    try:
        tasks = tracker.init_from_plan(session_id, overwrite=overwrite)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "session_id": session_id, "count": len(tasks), "tasks": [t.model_dump(mode="json") for t in tasks]})
    else:
        console.print(f"[green]✅ Đã khởi tạo {len(tasks)} PlanTask cho phiên {session_id}.[/green]")
        display_tasks_table(tasks, title=f"📋 PLANTASK TRACKER — {session_id}")


@task_app.command("add")
def task_add(
    session_id: str = typer.Argument(..., help="Session ID cần thêm task"),
    task_id: str = typer.Option(..., "--id", help="Mã task (ví dụ: TASK-01)"),
    title: str = typer.Option(..., "--title", help="Tiêu đề task"),
    layer: str = typer.Option("core", "--layer", help="Tầng kiến trúc (core/api/cli/db/ui/test)"),
    dep: list[str] = typer.Option([], "--dep", help="Mã task phụ thuộc (lặp được nhiều lần)"),
    ac: list[str] = typer.Option([], "--ac", help="Tiêu chí nghiệm thu (lặp được nhiều lần)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Thêm thủ công một PlanTask vào tracker của phiên (có kiểm tra DAG)."""
    if not json_output:
        print_banner()
    tracker = TaskTracker(session_storage=session_storage())
    try:
        rec = tracker.add_task(
            session_id,
            task_id=task_id,
            title=title,
            layer=layer,
            dependencies=dep,
            acceptance_criteria=ac,
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "session_id": session_id, "task": rec.model_dump(mode="json")})
    else:
        console.print(f"[green]✅ Đã thêm task [bold]{rec.task_id}[/bold] vào phiên {session_id}.[/green]")


@task_app.command("list")
def task_list(
    session_id: str = typer.Argument(..., help="Session ID cần xem danh sách task"),
    status: str | None = typer.Option(None, "--status", help="Lọc theo trạng thái: PENDING/IN_PROGRESS/BLOCKED/DONE"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Hiển thị danh sách và tiến độ các PlanTask của phiên."""
    if not json_output:
        print_banner()
    status_enum = _parse_enum(TaskStatus, status, "status", json_output=json_output) if status else None
    tracker = TaskTracker(session_storage=session_storage())
    try:
        summary = tracker.summary(session_id)
        tasks = tracker.list_tasks(session_id, status=status_enum)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({
            "ok": True,
            "session_id": session_id,
            "summary": {k: v for k, v in summary.items() if k != "tasks"},
            "tasks": [t.model_dump(mode="json") for t in tasks],
        })
    else:
        console.print(
            f"[bold cyan]📊 Tiến độ {session_id}:[/bold cyan] "
            f"{summary['done']}/{summary['total']} DONE ({summary['completion_percent']}%) | "
            f"IN_PROGRESS={summary['in_progress']} | BLOCKED={summary['blocked']} | PENDING={summary['pending']}"
        )
        display_tasks_table(tasks, title=f"📋 PLANTASK TRACKER — {session_id}")


@task_app.command("start")
def task_start(
    session_id: str = typer.Argument(..., help="Session ID"),
    task_id: str = typer.Argument(..., help="Mã task cần bắt đầu (ví dụ: TASK-01)"),
    owner: str = typer.Option("", "--owner", help="Người / agent phụ trách"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Chuyển PlanTask sang IN_PROGRESS (chặn nếu còn dependency chưa DONE)."""
    if not json_output:
        print_banner()
    tracker = TaskTracker(session_storage=session_storage())
    try:
        rec = tracker.start_task(session_id, task_id, owner=owner)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "session_id": session_id, "task": rec.model_dump(mode="json")})
    else:
        console.print(f"[cyan]▶ Đã bắt đầu task [bold]{rec.task_id}[/bold] ({rec.title}) -> IN_PROGRESS.[/cyan]")


@task_app.command("done")
def task_done(
    session_id: str = typer.Argument(..., help="Session ID"),
    task_id: str = typer.Argument(..., help="Mã task cần hoàn tất"),
    evidence: str = typer.Option(..., "--evidence", "-e", help="Bắt buộc: bằng chứng kiểm chứng (pytest/SAST/test-live ref)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Đánh dấu PlanTask hoàn tất DONE (cưỡng chế đủ dependencies + --evidence)."""
    if not json_output:
        print_banner()
    tracker = TaskTracker(session_storage=session_storage())
    try:
        rec = tracker.complete_task(session_id, task_id, evidence=evidence)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "session_id": session_id, "task": rec.model_dump(mode="json")})
    else:
        console.print(
            f"[green]✅ Task [bold]{rec.task_id}[/bold] đã hoàn tất DONE.[/green]\n"
            f"   [dim]Bằng chứng: {rec.evidence_refs[-1]}[/dim]"
        )


@task_app.command("block")
def task_block(
    session_id: str = typer.Argument(..., help="Session ID"),
    task_id: str = typer.Argument(..., help="Mã task bị chặn"),
    reason: str = typer.Option(..., "--reason", "-r", help="Lý do bị chặn"),
    ticket: str | None = typer.Option(None, "--ticket", help="Gắn mã CR-xxx hoặc BUG-xxx liên quan"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Đánh dấu PlanTask đang bị chặn BLOCKED (có thể gắn CR-xxx / BUG-xxx)."""
    if not json_output:
        print_banner()
    tracker = TaskTracker(session_storage=session_storage())
    try:
        rec = tracker.block_task(session_id, task_id, reason=reason, ticket_id=ticket)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "session_id": session_id, "task": rec.model_dump(mode="json")})
    else:
        console.print(f"[yellow]⛔ Task [bold]{rec.task_id}[/bold] chuyển sang BLOCKED: {rec.blocked_reason}[/yellow]")


# ============================================================================
# `luna cr` — Change Request Lifecycle (CR-xxx)
# ============================================================================


@cr_app.command("create")
def cr_create(
    title: str = typer.Option(..., "--title", help="Tiêu đề Change Request"),
    description: str = typer.Option(..., "--desc", help="Mô tả chi tiết thay đổi phạm vi/kiến trúc"),
    session_id: str | None = typer.Option(None, "--session-id", help="Liên kết tới Session ID đã có (tùy chọn)"),
    door: str = typer.Option("type_1", "--door", help="Loại quyết định Bezos Door: type_1 hoặc type_2"),
    affects: list[str] = typer.Option([], "--affects", help="Mã PlanTask chịu ảnh hưởng (lặp được nhiều lần)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Tạo Change Request mới (CR-xxx) tại .luna/tickets/."""
    if not json_output:
        print_banner()
    door_enum = _parse_enum(DoorType, door, "door", json_output=json_output)
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        cr = manager.create_cr(
            title=title,
            description=description,
            session_id=session_id,
            door_type=door_enum,
            affected_task_ids=affects,
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        console.print(
            f"[green]✅ Đã tạo Change Request [bold cyan]{cr.ticket_id}[/bold cyan] "
            f"({cr.door_type.value.upper()}) — Trạng thái: {cr.status.value}[/green]"
        )


@cr_app.command("list")
def cr_list(
    session_id: str | None = typer.Option(None, "--session-id", help="Lọc theo Session ID"),
    status: str | None = typer.Option(None, "--status", help="Lọc theo trạng thái CR"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Liệt kê các Change Request (CR-xxx)."""
    if not json_output:
        print_banner()
    if status:
        _parse_enum(CRStatus, status, "status", json_output=json_output)
    storage = ticket_storage()
    try:
        items = storage.list_tickets(ticket_type=TicketType.CR, session_id=session_id, status=status)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "count": len(items), "tickets": [t.model_dump(mode="json") for t in items]})
    else:
        display_tickets_table(items, title="🔀 DANH SÁCH CHANGE REQUESTS (CR)")


@cr_app.command("show")
def cr_show(
    ticket_id: str = typer.Argument(..., help="Mã CR (ví dụ: CR-001)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Xem chi tiết một Change Request."""
    if not json_output:
        print_banner()
    storage = ticket_storage()
    try:
        cr = storage.get_cr(ticket_id)
    except ValueError as err:
        _fail(str(err), json_output=json_output)
    if cr is None:
        _fail(f"Không tìm thấy Change Request '{ticket_id}'.", json_output=json_output, code="NOT_FOUND")

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        console.print(f"[bold cyan]🔀 {cr.ticket_id}: {cr.title}[/bold cyan]")
        console.print(f"  • Trạng thái: [bold]{cr.status.value}[/bold] | Door: {cr.door_type.value.upper()} | Session: {cr.session_id or '-'}")
        if cr.session_history:
            console.print(f"  • Session Lineage: [cyan]{' -> '.join(cr.session_history)}[/cyan]")
        console.print(f"  • Mô tả: {cr.description}")
        if cr.impact_summary:
            console.print(f"  • Đánh giá tác động: {cr.impact_summary}")
        if cr.affected_task_ids:
            console.print(f"  • Task ảnh hưởng: {', '.join(cr.affected_task_ids)}")
        if cr.decision_reason:
            channel_note = f" | channel={cr.approval_channel}" if cr.approval_channel else ""
            console.print(f"  • Quyết định ({cr.decision_actor}{channel_note}): {cr.decision_reason}")
        if cr.decision_claimed_name:
            console.print(f"  • Tên tự khai: {cr.decision_claimed_name}")
        if cr.human_signoff_ref:
            console.print(f"  • Sign-off tự khai (chưa xác minh): {cr.human_signoff_ref}")
        if cr.spec_version:
            console.print(f"  • Spec Version áp dụng: {cr.spec_version}")


@cr_app.command("assess")
def cr_assess(
    ticket_id: str = typer.Argument(..., help="Mã CR (ví dụ: CR-001)"),
    impact: str = typer.Option(..., "--impact", help="Đánh giá tác động lên kiến trúc/tiến độ/rủi ro"),
    door: str | None = typer.Option(None, "--door", help="Cập nhật Door: type_1 hoặc type_2"),
    affects: list[str] = typer.Option([], "--affects", help="Cập nhật danh sách task chịu ảnh hưởng"),
    actor: str | None = typer.Option(None, "--actor", help="Tên tự khai của người đánh giá (chỉ ghi vào trường tự khai)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Đánh giá tác động CR (Type-1 sẽ tự động dừng tại HITL_PENDING với exit code 2)."""
    if not json_output:
        print_banner()
    door_enum = _parse_enum(DoorType, door, "door", json_output=json_output) if door else None
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        cr = manager.assess_cr(
            ticket_id,
            impact_summary=impact,
            door_type=door_enum,
            affected_task_ids=affects if affects else None,
            actor="unknown",
            claimed_name=actor or "",
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        if cr.status == CRStatus.HITL_PENDING:
            console.print(
                f"[bold yellow]🛑 {cr.ticket_id} (Type-1) đã chuyển sang HITL_PENDING — "
                f"chờ Owner duyệt bằng `luna cr approve {cr.ticket_id} --reason \"...\"`.[/bold yellow]"
            )
        else:
            console.print(f"[green]✅ Đã đánh giá tác động {cr.ticket_id} -> {cr.status.value}.[/green]")

    if cr.status == CRStatus.HITL_PENDING:
        raise typer.Exit(code=2)


@cr_app.command("approve")
def cr_approve(
    ticket_id: str = typer.Argument(..., help="Mã CR cần phê duyệt"),
    reason: str = typer.Option(..., "--reason", "-r", help="Lý do phê duyệt"),
    actor: str | None = typer.Option(None, "--actor", help="Tên tự khai của người phê duyệt (chỉ ghi vào trường tự khai)"),
    human_signoff: str = typer.Option(
        "",
        "--human-signoff",
        help="Tham chiếu xác nhận tự khai (chỉ ghi vào audit, không thay được chữ ký của người duyệt)",
    ),
    approval_token: str | None = typer.Option(
        None,
        "--approval-token",
        help="Presigned_Approval_Token do người duyệt ký sẵn (`luna approver presign cr <id>`)",
    ),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Phê duyệt Change Request. CR Type-1 cần chữ ký của người duyệt (passphrase hoặc token)."""
    if not json_output:
        print_banner()
    warn_if_strict_tty_env(to_stderr=json_output)
    storage = ticket_storage()
    approver = wiring.make_approver()
    manager = TicketManager(
        storage=storage, session_storage=session_storage(), approval_guard=wiring.make_guard(approver)
    )
    attempt: CredentialAttempt | None = None
    try:
        existing = storage.get_cr(ticket_id)
        if existing is None:
            _fail(f"Change Request '{ticket_id}' not found.", json_output=json_output, code="NOT_FOUND")
        if cr_is_type1(existing) and existing.status == CRStatus.HITL_PENDING:
            attempt = obtain_credential(
                cr_approval_request(existing), token_option=approval_token, approver=approver, quiet=json_output
            )
        cr = manager.approve_cr(
            ticket_id,
            reason=reason,
            credential=attempt.credential if attempt else None,
            entry_point="cli",
            claimed_name=actor or "",
            claimed_signoff=human_signoff,
            credential_source=attempt.source if attempt else "signed_key",
            approver_unavailable=attempt.unavailable if attempt else False,
        )
    except HumanApprovalRequiredError as err:
        _fail(
            denial_text(err, attempt),
            json_output=json_output,
            code=err.code,
            reason=str(err.details.get("denial_reason", "")),
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        console.print(
            f"[green]✅ Đã phê duyệt {cr.ticket_id} -> APPROVED "
            f"(identity={cr.decision_actor}, channel={cr.approval_channel}).[/green]"
        )


@cr_app.command("reject")
def cr_reject(
    ticket_id: str = typer.Argument(..., help="Mã CR cần từ chối"),
    reason: str = typer.Option(..., "--reason", "-r", help="Lý do từ chối"),
    actor: str | None = typer.Option(None, "--actor", help="Tên tự khai của người từ chối (chỉ ghi vào trường tự khai)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Từ chối Change Request."""
    if not json_output:
        print_banner()
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        cr = manager.reject_cr(ticket_id, reason=reason, entry_point="cli", claimed_name=actor or "")
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        console.print(f"[red]🚫 Đã từ chối {cr.ticket_id} -> REJECTED.[/red]")


@cr_app.command("apply")
def cr_apply(
    ticket_id: str = typer.Argument(..., help="Mã CR đã APPROVED"),
    spec_version: str | None = typer.Option(None, "--spec-version", help="Phiên bản spec mới (mặc định tự tăng minor)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Áp dụng CR đã được duyệt và tăng spec_version của phiên liên kết."""
    if not json_output:
        print_banner()
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        cr = manager.apply_cr(ticket_id, spec_version=spec_version)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": cr.model_dump(mode="json")})
    else:
        console.print(
            f"[green]🚀 Đã áp dụng {cr.ticket_id} -> APPLIED (spec_version={cr.spec_version}).[/green]"
        )


# ============================================================================
# `luna bug` — Bug Ticket Lifecycle (BUG-xxx)
# ============================================================================


@bug_app.command("create")
def bug_create(
    title: str = typer.Option(..., "--title", help="Tiêu đề lỗi"),
    description: str = typer.Option(..., "--desc", help="Mô tả chi tiết lỗi"),
    severity: str = typer.Option("MEDIUM", "--severity", help="Mức độ: CRITICAL/HIGH/MEDIUM/LOW"),
    session_id: str | None = typer.Option(None, "--session-id", help="Session ID liên quan (tùy chọn)"),
    repro: str = typer.Option("", "--repro", help="Các bước tái lập lỗi"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Tạo Bug Ticket mới (BUG-xxx) tại .luna/tickets/."""
    if not json_output:
        print_banner()
    sev_enum = _parse_enum(BugSeverity, severity, "severity", json_output=json_output)
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        bug = manager.create_bug(
            title=title,
            description=description,
            severity=sev_enum,
            session_id=session_id,
            repro_steps=repro,
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(
            f"[green]🐞 Đã tạo Bug Ticket [bold cyan]{bug.ticket_id}[/bold cyan] "
            f"[{bug.severity.value}] — Trạng thái: {bug.status.value}[/green]"
        )


@bug_app.command("list")
def bug_list(
    session_id: str | None = typer.Option(None, "--session-id", help="Lọc theo Session ID"),
    status: str | None = typer.Option(None, "--status", help="Lọc theo trạng thái BUG"),
    severity: str | None = typer.Option(None, "--severity", help="Lọc theo mức độ CRITICAL/HIGH/MEDIUM/LOW"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Liệt kê các Bug Ticket (BUG-xxx)."""
    if not json_output:
        print_banner()
    sev_enum = _parse_enum(BugSeverity, severity, "severity", json_output=json_output) if severity else None
    storage = ticket_storage()
    try:
        items = storage.list_tickets(
            ticket_type=TicketType.BUG,
            session_id=session_id,
            status=status,
            severity=sev_enum,
        )
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "count": len(items), "tickets": [t.model_dump(mode="json") for t in items]})
    else:
        display_tickets_table(items, title="🐞 DANH SÁCH BUG TICKETS")


@bug_app.command("show")
def bug_show(
    ticket_id: str = typer.Argument(..., help="Mã BUG (ví dụ: BUG-001)"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Xem chi tiết một Bug Ticket."""
    if not json_output:
        print_banner()
    storage = ticket_storage()
    try:
        bug = storage.get_bug(ticket_id)
    except ValueError as err:
        _fail(str(err), json_output=json_output)
    if bug is None:
        _fail(f"Không tìm thấy Bug Ticket '{ticket_id}'.", json_output=json_output, code="NOT_FOUND")

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(f"[bold cyan]🐞 {bug.ticket_id}: {bug.title}[/bold cyan]")
        console.print(f"  • Trạng thái: [bold]{bug.status.value}[/bold] | Mức độ: {bug.severity.value} | Session: {bug.session_id or '-'}")
        console.print(f"  • Mô tả: {bug.description}")
        if bug.repro_steps:
            console.print(f"  • Tái lập: {bug.repro_steps}")
        if bug.root_cause:
            console.print(f"  • Nguyên nhân gốc: {bug.root_cause}")
        if bug.evidence_refs:
            console.print(f"  • Bằng chứng xác minh: {', '.join(bug.evidence_refs)}")
        if bug.resolution:
            console.print(f"  • Giải pháp: {bug.resolution}")


@bug_app.command("triage")
def bug_triage(
    ticket_id: str = typer.Argument(..., help="Mã BUG cần phân loại"),
    severity: str | None = typer.Option(None, "--severity", help="Cập nhật mức độ CRITICAL/HIGH/MEDIUM/LOW"),
    root_cause: str = typer.Option("", "--root-cause", help="Nguyên nhân gốc sơ bộ"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Phân loại Bug Ticket (OPEN -> TRIAGED)."""
    if not json_output:
        print_banner()
    sev_enum = _parse_enum(BugSeverity, severity, "severity", json_output=json_output) if severity else None
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        bug = manager.triage_bug(ticket_id, severity=sev_enum, root_cause=root_cause)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(f"[green]✅ Đã triage {bug.ticket_id} [{bug.severity.value}] -> TRIAGED.[/green]")


@bug_app.command("start")
def bug_start(
    ticket_id: str = typer.Argument(..., help="Mã BUG cần bắt đầu sửa"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Chuyển Bug Ticket sang IN_PROGRESS."""
    if not json_output:
        print_banner()
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        bug = manager.start_bug(ticket_id)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(f"[cyan]▶ Đã bắt đầu sửa {bug.ticket_id} -> IN_PROGRESS.[/cyan]")


@bug_app.command("verify")
def bug_verify(
    ticket_id: str = typer.Argument(..., help="Mã BUG cần xác minh"),
    evidence: str = typer.Option(..., "--evidence", "-e", help="Bắt buộc: bằng chứng kiểm chứng đã sửa (L-04)"),
    resolution: str = typer.Option("", "--resolution", help="Tóm tắt cách khắc phục"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Xác minh đã sửa lỗi với bằng chứng thực tế (IN_PROGRESS -> VERIFIED)."""
    if not json_output:
        print_banner()
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        bug = manager.verify_bug(ticket_id, evidence=evidence, resolution=resolution)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(f"[green]✅ Đã xác minh {bug.ticket_id} -> VERIFIED (bằng chứng: {bug.evidence_refs[-1]}).[/green]")


@bug_app.command("close")
def bug_close(
    ticket_id: str = typer.Argument(..., help="Mã BUG đã VERIFIED"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Đóng Bug Ticket sau khi đã VERIFIED có bằng chứng (L-04)."""
    if not json_output:
        print_banner()
    manager = TicketManager(storage=ticket_storage(), session_storage=session_storage())
    try:
        bug = manager.close_bug(ticket_id)
    except ValueError as err:
        _fail(str(err), json_output=json_output)

    if json_output:
        _emit_json({"ok": True, "ticket": bug.model_dump(mode="json")})
    else:
        console.print(f"[green]🏁 Đã đóng {bug.ticket_id} -> CLOSED.[/green]")
