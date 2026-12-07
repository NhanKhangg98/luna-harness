"""Rich Console Display Adapter for Luna CLI."""

from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from luna.core.events import BaseEvent, GateEvaluatedEvent
from luna.phases.b0_intake.models import DimensionScore, IntakeAnalysisResult, IntakeVerdict

console = Console()
_banner_enabled = True


def set_banner_enabled(enabled: bool) -> None:
    """`luna --quiet` switches the banner off for the whole invocation (requirement 25.3)."""
    global _banner_enabled
    _banner_enabled = enabled


def print_banner() -> None:
    if not _banner_enabled:
        return
    banner_text = Text()
    banner_text.append("🌙 LUNA-HARNESS ", style="bold magenta")
    banner_text.append("• Lukas Native AI Delivery & Control Engine\n", style="cyan")
    banner_text.append("Deterministic Computational Scaffolding for Enterprise Agents", style="dim")
    console.print(Panel(banner_text, border_style="magenta", expand=False))


def console_event_listener(event: BaseEvent) -> None:
    """Listens to EventBus and pretty-prints events."""
    if isinstance(event, GateEvaluatedEvent):
        color = "green" if event.passed else ("yellow" if event.score >= 2.5 else "red")
        status_text = "PASSED" if event.passed else "FAILED / BLOCKED"
        console.print(
            f"[{color}]◈ Gate [{event.gate_name}]: {status_text} (Score: {event.score:.2f} / Ngưỡng: {event.threshold:.2f})[/{color}]"
        )


def _cap_note(dim: DimensionScore) -> str:
    """Why the Intake_Scaffold lowered the claimed score of `dim` (the rule is in `_compute_deterministic_gate`)."""
    if not any(item.strip() for item in dim.captured):
        why = "chưa có bằng chứng ở mục Đã xác định"
    elif sum(1 for item in dim.gaps if item.strip()) >= 3 and (dim.capped_from or 0) >= 4.0:
        why = "còn từ 3 khoảng trống chưa giải quyết trở lên"
    else:
        why = "còn khoảng trống chưa giải quyết"
    return f"⚠ {dim.dimension_name}: điểm khai {dim.capped_from:.1f} bị cap xuống {dim.score:.1f} ({why})."


def display_intake_result(result: IntakeAnalysisResult) -> None:
    """Renders 6-dimension table, score, and follow-ups."""
    table = Table(title=f"📊 KẾT QUẢ INTAKE READINESS — {result.topic}", border_style="cyan")
    table.add_column("Chiều Đánh Giá (Dimension)", style="bold white", width=25)
    table.add_column("Điểm", justify="center", width=8)
    table.add_column("Đã Xác Định (Captured)", style="green", width=35)
    table.add_column("Còn Thiếu / Gaps", style="yellow", width=35)

    cap_notes: list[str] = []
    for dim in result.dimensions:
        score_color = "green" if dim.score >= 4.0 else ("yellow" if dim.score >= 3.0 else "red")
        cap_text = "\n".join([f"• {c}" for c in dim.captured]) if dim.captured else "-"
        gap_text = "\n".join([f"• {g}" for g in dim.gaps]) if dim.gaps else "-"
        name_cell = dim.dimension_name
        if dim.capped_from is not None:  # the scaffold lowered this score: say so on the row itself (26.4)
            name_cell += f"\n[yellow]⚠ bị cap {dim.capped_from:.1f}→{dim.score:.1f}[/yellow]"
            cap_notes.append(_cap_note(dim))
        table.add_row(
            name_cell,
            f"[{score_color}]{dim.score:.1f}/5.0[/{score_color}]",
            cap_text,
            gap_text,
        )

    console.print(table)
    for note in cap_notes:
        console.print(f"[yellow]{note}[/yellow]", highlight=False)

    # Verdict panel
    if result.verdict == IntakeVerdict.PASS:
        v_color = "green"
        v_msg = f"🎉 PASS (Điểm tổng hợp: {result.weighted_score:.2f}/5.0) — ĐỦ ĐIỀU KIỆN SANG PLANNING!"
    elif result.verdict == IntakeVerdict.WARN:
        v_color = "yellow"
        v_msg = f"⚠️ WARN (Điểm tổng hợp: {result.weighted_score:.2f}/5.0) — CẦN LÀM RÕ CÁC CÂU HỎI TRƯỚC KHI PLANNING"
    else:
        v_color = "red"
        v_msg = f"🛑 FAIL (Điểm tổng hợp: {result.weighted_score:.2f}/5.0) — THIẾU QUÁ NHIỀU THÔNG TIN ĐỂ THỰC THI"

    console.print(Panel(f"[{v_color} bold]{v_msg}[/{v_color} bold]", border_style=v_color))

    # Follow-up questions
    if result.follow_up_questions:
        console.print("\n[bold cyan]❓ Câu Hỏi Cần Khách Hàng / Nghiệp Vụ Bổ Sung:[/bold cyan]")
        for i, q in enumerate(result.follow_up_questions, 1):
            console.print(f"  {i}. [bold]{q.topic}:[/bold] {q.question}")
            console.print(f"     [dim]Lý do: {q.reason}[/dim]")


def display_sessions_list(sessions: list) -> None:
    """Renders a summary table of saved sessions."""
    if not sessions:
        console.print("[dim]Chưa có phiên làm việc (session) nào được lưu.[/dim]")
        return

    table = Table(title="📁 DANH SÁCH PHIÊN LÀM VIỆC (LUNA SESSIONS)", border_style="magenta")
    table.add_column("Session ID", style="bold cyan", width=18)
    table.add_column("Tiêu Đề / Task", style="white", width=30)
    table.add_column("Phase Hiện Tại", style="blue", width=16)
    table.add_column("Trạng Thái", justify="center", width=12)
    table.add_column("Cập Nhật Lúc", style="dim", width=22)

    for s in sessions:
        status_color = "green" if s.get("status") == "completed" else "yellow"
        table.add_row(
            s.get("session_id", ""),
            s.get("title", ""),
            s.get("current_phase", ""),
            f"[{status_color}]{s.get('status', '')}[/{status_color}]",
            s.get("updated_at", "")[:19].replace("T", " "),
        )

    console.print(table)


def display_planning_result(spec: Any) -> None:
    """Renders Planning Spec breakdown table."""
    table = Table(title=f"📐 BẢN KẾ HOẠCH KỸ THUẬT (PLAN) — {spec.feature_name}", border_style="cyan")
    table.add_column("Mã Task", style="bold cyan", width=12)
    table.add_column("Tiêu Đề Task", style="white", width=35)
    table.add_column("Tầng (Layer)", style="magenta", width=12)
    table.add_column("Phụ Thuộc", style="yellow", width=15)
    table.add_column("Tiêu Chí Nghiệm Thu", style="green", width=35)

    for task in spec.tasks_breakdown:
        deps = ", ".join(task.dependencies) if task.dependencies else "-"
        acs = "\n".join([f"• {ac}" for ac in task.acceptance_criteria])
        table.add_row(task.task_id, task.title, task.layer.upper(), deps, acs)

    console.print(table)

    if spec.api_contracts:
        api_table = Table(title="🔌 API CONTRACTS", border_style="blue")
        api_table.add_column("Method", style="bold green", width=8)
        api_table.add_column("Endpoint", style="bold white", width=30)
        api_table.add_column("Mô Tả", style="dim", width=40)
        api_table.add_column("Mã Lỗi", style="red", width=15)

        for api in spec.api_contracts:
            errs = ", ".join(api.error_codes) if api.error_codes else "-"
            api_table.add_row(api.method.upper(), api.endpoint, api.description, errs)

        console.print(api_table)


def display_tasks_table(tasks: list[Any], title: str = "📋 TIẾN ĐỘ THỰC THI PLANTASK") -> None:
    """Renders tracked PlanTask execution status table."""
    if not tasks:
        console.print("[dim]Chưa có PlanTask nào được theo dõi trong phiên này.[/dim]")
        return

    table = Table(title=title, border_style="cyan")
    table.add_column("Task ID", style="bold cyan", width=12)
    table.add_column("Tiêu Đề", style="white", width=32)
    table.add_column("Tầng", style="magenta", width=10)
    table.add_column("Trạng Thái", justify="center", width=14)
    table.add_column("Phụ Thuộc", style="yellow", width=16)
    table.add_column("Bằng Chứng / Ghi Chú", style="dim", width=30)

    status_styles = {
        "DONE": "green",
        "IN_PROGRESS": "cyan",
        "BLOCKED": "red",
        "PENDING": "yellow",
    }

    for t in tasks:
        status_val = t.status.value if hasattr(t.status, "value") else str(t.status)
        color = status_styles.get(status_val, "white")
        deps = ", ".join(t.dependencies) if t.dependencies else "-"
        if status_val == "BLOCKED" and getattr(t, "blocked_reason", ""):
            note = f"⛔ {t.blocked_reason}"
        elif getattr(t, "evidence_refs", None):
            note = f"✅ {t.evidence_refs[-1]}"
        else:
            note = "-"
        table.add_row(
            t.task_id,
            t.title,
            str(t.layer).upper(),
            f"[{color}]{status_val}[/{color}]",
            deps,
            note,
        )

    console.print(table)


def display_tickets_table(tickets: list[Any], title: str = "🎫 DANH SÁCH CR / BUG TICKETS") -> None:
    """Renders a summary table of Change Requests and Bug Tickets."""
    if not tickets:
        console.print("[dim]Không có ticket nào khớp điều kiện lọc.[/dim]")
        return

    table = Table(title=title, border_style="yellow")
    table.add_column("Ticket ID", style="bold cyan", width=11)
    table.add_column("Loại", style="magenta", width=6)
    table.add_column("Tiêu Đề", style="white", width=34)
    table.add_column("Trạng Thái", justify="center", width=16)
    table.add_column("Mức / Door", justify="center", width=12)
    table.add_column("Session", style="dim", width=20)

    for tk in tickets:
        ttype = tk.ticket_type.value.upper() if hasattr(tk.ticket_type, "value") else str(tk.ticket_type).upper()
        status_val = tk.status.value if hasattr(tk.status, "value") else str(tk.status)
        if status_val in ("APPLIED", "CLOSED", "APPROVED", "VERIFIED"):
            scolor = "green"
        elif status_val in ("HITL_PENDING", "BLOCKED", "REJECTED"):
            scolor = "red"
        else:
            scolor = "yellow"
        qualifier = (
            tk.door_type.value.upper()
            if hasattr(tk, "door_type")
            else (tk.severity.value if hasattr(tk, "severity") else "-")
        )
        table.add_row(
            tk.ticket_id,
            ttype,
            tk.title,
            f"[{scolor}]{status_val}[/{scolor}]",
            qualifier,
            tk.session_id or "-",
        )

    console.print(table)



