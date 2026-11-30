"""Rich Console Display Adapter for Luna CLI."""

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich.text import Text

from luna.core.events import BaseEvent, GateEvaluatedEvent
from luna.phases.b0_intake.models import IntakeAnalysisResult, IntakeVerdict

console = Console()


def print_banner() -> None:
    banner_text = Text()
    banner_text.append("🌙 LUNA-HARNESS ", style="bold magenta")
    banner_text.append("• Lukas Native AI Delivery & Control Engine\n", style="cyan")
    banner_text.append("Deterministic Computational Scaffolding for Enterprise Agents", style="dim")
    console.print(Panel(banner_text, border_style="magenta", expand=False))


async def console_event_listener(event: BaseEvent) -> None:
    """Listens to EventBus and pretty-prints events."""
    if isinstance(event, GateEvaluatedEvent):
        color = "green" if event.passed else ("yellow" if event.score >= 2.5 else "red")
        status_text = "PASSED" if event.passed else "FAILED / BLOCKED"
        console.print(
            f"[{color}]◈ Gate [{event.gate_name}]: {status_text} (Score: {event.score:.2f} / Ngưỡng: {event.threshold:.2f})[/{color}]"
        )


def display_intake_result(result: IntakeAnalysisResult) -> None:
    """Renders 6-dimension table, score, and follow-ups."""
    table = Table(title=f"📊 KẾT QUẢ INTAKE READINESS — {result.topic}", border_style="cyan")
    table.add_column("Chiều Đánh Giá (Dimension)", style="bold white", width=25)
    table.add_column("Điểm", justify="center", width=8)
    table.add_column("Đã Xác Định (Captured)", style="green", width=35)
    table.add_column("Còn Thiếu / Gaps", style="yellow", width=35)

    for dim in result.dimensions:
        score_color = "green" if dim.score >= 4.0 else ("yellow" if dim.score >= 3.0 else "red")
        cap_text = "\n".join([f"• {c}" for c in dim.captured]) if dim.captured else "-"
        gap_text = "\n".join([f"• {g}" for g in dim.gaps]) if dim.gaps else "-"
        table.add_row(
            dim.dimension_name,
            f"[{score_color}]{dim.score:.1f}/5.0[/{score_color}]",
            cap_text,
            gap_text,
        )

    console.print(table)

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
