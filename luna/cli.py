"""Typer CLI Entrypoint for Luna Harness."""

import asyncio
import os
from pathlib import Path
from typing import Optional
import typer
from dotenv import load_dotenv

from luna import __version__
from luna.adapters.cli.console import (
    console,
    console_event_listener,
    display_intake_result,
    print_banner,
)
from luna.adapters.llm.gemini import GeminiProvider
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.analyzer import IntakeAnalyzer

load_dotenv()

app = typer.Typer(
    name="luna",
    help="🌙 LUNA-HARNESS: Lukas Native AI Delivery & Control Engine",
    add_completion=False,
)


@app.command()
def version() -> None:
    """Show Luna Harness version."""
    print_banner()
    console.print(f"[bold green]v{__version__}[/bold green]")


@app.command()
def doctor() -> None:
    """Pre-flight system verification (solves pain O-05: misconfigured harness false-sense of control)."""
    print_banner()
    console.print("[bold cyan]🔍 Đang kiểm toán trạng thái hệ thống (Pre-flight Verification)...[/bold cyan]\n")

    # Check Gemini API Key
    gemini_key = os.getenv("GEMINI_API_KEY")
    if gemini_key:
        masked_key = gemini_key[:4] + "..." + gemini_key[-4:]
        console.print(f"  ✅ [green]LLM Gateway:[/green] GEMINI_API_KEY đã thiết lập ({masked_key})")
    else:
        console.print("  ⚠️ [yellow]LLM Gateway:[/yellow] GEMINI_API_KEY chưa được set trong .env (chạy ở chế độ Mock/Offline)")

    # Check Watchdog
    timeout = os.getenv("LUNA_WATCHDOG_TIMEOUT", "300")
    console.print(f"  ✅ [green]Watchdog Engine:[/green] Đang kích hoạt (Timeout cứng = {timeout}s)")

    # Check Python version
    import sys
    console.print(f"  ✅ [green]Python Runtime:[/green] {sys.version.split()[0]}")

    console.print("\n[bold green]✨ Hệ thống LUNA-HARNESS sẵn sàng vận hành![/bold green]")


@app.command()
def intake(
    input_text: str = typer.Argument(
        ...,
        help="Nội dung yêu cầu tính năng, transcript cuộc họp, hoặc đường dẫn file .txt / .md",
    ),
    save_to: Optional[Path] = typer.Option(
        None,
        "--save-to",
        "-s",
        help="Đường dẫn lưu file kết quả markdown (ví dụ: artifacts/intake.md)",
    ),
    threshold: float = typer.Option(
        3.5,
        "--threshold",
        "-t",
        help="Ngưỡng điểm để pass Intake Gate (mặc định: 3.5)",
    ),
) -> None:
    """Phân tích yêu cầu đầu vào theo 6 chiều và kiểm tra Gate Readiness."""
    print_banner()

    # Read from file if path exists
    content = input_text
    path = Path(input_text)
    if path.is_file():
        console.print(f"[dim]Đọc yêu cầu từ file: {path.resolve()}[/dim]")
        content = path.read_text(encoding="utf-8")

    async def _run() -> None:
        event_bus = EventBus()
        event_bus.subscribe(console_event_listener)

        watchdog = WatchdogTimer(default_timeout_seconds=float(os.getenv("LUNA_WATCHDOG_TIMEOUT", 300)))
        provider = GeminiProvider()
        analyzer = IntakeAnalyzer(llm=provider, event_bus=event_bus, threshold=threshold)

        with console.status("[bold magenta]🌙 Luna Agent đang phân tích 6 chiều yêu cầu...[/bold magenta]"):
            result = await watchdog.run_with_timeout(
                analyzer.analyze(content),
                task_name="B0-Intake-Analysis",
            )

        display_intake_result(result)

        if save_to:
            save_to.parent.mkdir(parents=True, exist_ok=True)
            save_to.write_text(result.to_markdown(), encoding="utf-8")
            console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{save_to.resolve()}[/bold][/green]")

    asyncio.run(_run())


if __name__ == "__main__":
    app()
