"""Typer CLI Entrypoint for Luna Harness."""

import asyncio
import functools
import json
import os
import sys
from pathlib import Path
from typing import Any, NoReturn

import typer
from dotenv import load_dotenv
from pydantic import ValidationError
from rich.markup import escape
from rich.table import Table

from luna import __version__
from luna.adapters.approval import wiring
from luna.adapters.cli import settings_context
from luna.adapters.cli.approval_flow import (
    CredentialAttempt,
    denial_text,
    obtain_credential,
    print_approval_request,
    warn_if_strict_tty_env,
)
from luna.adapters.cli.approver_commands import approver_app
from luna.adapters.cli.console import (
    console,
    console_event_listener,
    display_intake_result,
    display_planning_result,
    display_sessions_list,
    display_tasks_table,
    display_tickets_table,
    print_banner,
)
from luna.adapters.cli.docs_commands import docs_app
from luna.adapters.cli.errors import wrap_luna_errors
from luna.adapters.cli.governance_commands import bug_app, cr_app, task_app
from luna.adapters.cli.json_output import emit_json
from luna.adapters.cli.kb_commands import kb_app
from luna.adapters.cli.settings_context import session_storage, ticket_storage
from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.tiering import ModelTierRegistry
from luna.agents import BusinessQAAgent, RedTeamHackerAgent
from luna.agents.delivery_manager import DeliveryManager
from luna.capability import (
    CapabilityManifest,
    CapabilityRegistry,
    GitHubHarvester,
    LicenseAuditor,
    SecurityScanner,
    validate_capability_id,
)
from luna.core.errors import HumanApprovalRequiredError
from luna.core.gates import record_gate_result
from luna.core.persistence import SessionStorage, atomic_write_text, create_session_event_bus
from luna.core.ports.approver import ApproverUnavailableError
from luna.core.ports.llm import BaseLLMProvider
from luna.core.rework import HITLAction, HITLCheckpoint, ReworkCircuitBreaker, ReworkRoundRecord
from luna.core.security.approval_requests import session_approval_request, session_is_type1_pending
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data
from luna.core.security.test_integrity import (
    APPROVER_KEY_NOT_REGISTERED,
    BASELINE_OK,
    TAMPERED_BASELINE,
    TestIntegrityGuard,
    baseline_object_id,
    baseline_request,
    check_baseline_signature,
    sign_baseline,
)
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tasks import TaskExecutionRecord
from luna.core.tickets import TicketManager
from luna.core.watchdog import WatchdogTimer
from luna.execution import (
    APIEndpointSpec,
    AttackRiskSeverity,
    LiveHTTPDispatcher,
    OpenAPIScanner,
    ServiceConfig,
    ServiceRunner,
)
from luna.execution.lifecycle.runtime import DockerSandboxRuntime, resolve_sandbox_runtime
from luna.flywheel import (
    DatasetExporter,
    GoldenDataHarvester,
    PainBenchmarkRunner,
)
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import IntakeAnalysisResult
from luna.phases.b0_planning.models import PlanningSpec
from luna.phases.b5_breaker import BreakerReport, SASTScanner
from luna.settings import LunaSettings, describe_validation_error, reveal

load_dotenv()


def _ensure_utf8_console_streams() -> None:
    """Prevents `UnicodeEncodeError` on legacy Windows consoles (cp1252) for emoji/Vietnamese help text.

    Only the text layer of stdout/stderr is reconfigured; `luna mcp serve` is unaffected because the
    MCP SDK wraps `sys.stdout.buffer` with its own UTF-8 writer.
    """
    for stream in (sys.stdout, sys.stderr):
        encoding = (getattr(stream, "encoding", None) or "").replace("-", "").lower()
        if encoding == "utf8" or not hasattr(stream, "reconfigure"):
            continue
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (ValueError, OSError):  # closed/detached stream — leave as is
            pass


_ensure_utf8_console_streams()

app = typer.Typer(
    name="luna",
    help="🌙 LUNA-HARNESS: Lukas Native AI Delivery & Control Engine",
    add_completion=False,
)
mcp_app = typer.Typer(
    help="🔌 MCP Server Wrapper (stdio local) kết nối IDE Agents vào Control Plane của Luna (T-04/T-05).",
    add_completion=False,
)


@app.callback()
def _load_settings(ctx: typer.Context) -> None:
    # Loads Luna_Settings once per invocation (Requirement 19.3). An invalid value is reported by
    # variable name and reason, and the CLI stops before the command runs. No docstring: it would
    # replace the application help text.
    try:
        settings = LunaSettings()
    except ValidationError as err:
        console.print("[bold red]❌ Cấu hình không hợp lệ: lệnh không được chạy.[/bold red]")
        for name, reason in describe_validation_error(err):
            console.print(f"  • [bold]{name}[/bold]: {reason}", highlight=False, markup=True)
        raise typer.Exit(code=1) from None
    settings_context.activate(settings)
    ctx.call_on_close(lambda: settings_context.activate(None))


app.add_typer(task_app, name="task")
app.add_typer(cr_app, name="cr")
app.add_typer(bug_app, name="bug")
app.add_typer(mcp_app, name="mcp")
app.add_typer(docs_app, name="docs")
app.add_typer(kb_app, name="kb")
app.add_typer(approver_app, name="approver")


@mcp_app.command("serve")
def mcp_serve_command(
    workspace: Path = typer.Option(
        Path("."),
        "--workspace",
        "-w",
        help="Thư mục gốc workspace được phép truy cập (khóa cứng chống path traversal T-03)",
    ),
    allow_exec: bool = typer.Option(
        False,
        "--allow-exec",
        help="Tùy chọn tường minh cho phép thao tác thực thi (mặc định: TẮT / Governance-only)",
    ),
    timeout: float = typer.Option(
        60.0,
        "--timeout",
        help="Ngưỡng WatchdogTimer cho mỗi lời gọi MCP tool (giây, mặc định: 60.0)",
    ),
) -> None:
    """Khởi chạy LUNA MCP Server trên giao thức stdio (KHÔNG ghi banner ra stdout)."""
    from luna.adapters.mcp.server import run_stdio_server

    try:
        run_stdio_server(
            workspace_root=workspace,
            allow_exec=allow_exec,
            watchdog_timeout=timeout,
            settings=settings_context.current(),
        )
    except (RuntimeError, ValueError) as err:
        typer.echo(f"ERROR: {err}", err=True)
        raise typer.Exit(code=1) from None


@app.command()
def version() -> None:
    """Show Luna Harness version."""
    print_banner()
    console.print(f"[bold green]v{__version__}[/bold green]")


@app.command()
def doctor() -> None:  # listed in complexity-baseline.json
    """Pre-flight system verification (real checks — eliminates O-05 false sense of control)."""
    import sys

    print_banner()
    console.print("[bold cyan]🔍 Đang kiểm toán trạng thái hệ thống thực tế (Real Pre-flight Verification)...[/bold cyan]\n")

    critical_failures: list[str] = []

    # 1. Check Gemini API Key
    settings = settings_context.current()
    gemini_key = reveal(settings.gemini_api_key).strip()
    if gemini_key:
        masked_key = gemini_key[:4] + "..." + gemini_key[-4:] if len(gemini_key) > 8 else "****"
        console.print(f"  ✅ [green]LLM Gateway (Gemini):[/green] GEMINI_API_KEY đã thiết lập ({masked_key})")
    else:
        console.print("  ⚠️ [yellow]LLM Gateway (Gemini):[/yellow] GEMINI_API_KEY chưa set (fail-closed khi chạy `luna run`, cần key hoặc `luna evaluate`)")

    # 2. Check active Gemini 4 Tier Profile & Matrix
    tier_profile = settings.luna_tier_profile
    active_tiers = ModelTierRegistry.get_active_tiers(profile=tier_profile)
    tier_summary = ", ".join(f"{r}={cfg['model']}" for r, cfg in active_tiers.items())
    console.print(f"  ℹ️ [cyan]Model Tier Profile ({tier_profile}):[/cyan] {tier_summary}")

    # 3. Check Antigravity Bridge file realistically (no hardcoded green check!)
    bridge_path = settings.luna_bridge_file
    if bridge_path.is_file():
        console.print(f"  ✅ [green]Native IDE Bridge:[/green] Tìm thấy payload tại {bridge_path}")
    else:
        console.print(f"  ℹ️ [dim]Native IDE Bridge:[/dim] Chưa có file {bridge_path} (dùng `luna evaluate <json>` khi chạy qua IDE Agent)")

    # 4. Check Watchdog timeout config realistically
    # Luna_Settings rejects a non-numeric or non-positive timeout before any command runs (19.3),
    # so a value that reaches this point is valid.
    console.print(
        f"  ✅ [green]Watchdog Engine:[/green] Hợp lệ (Timeout cứng = {settings.luna_watchdog_timeout}s)"
    )

    # 5. Check Session Storage writability
    try:
        storage = session_storage()
        probe_file = storage.storage_dir / ".doctor_write_probe"
        probe_file.write_text("ok", encoding="utf-8")
        probe_file.unlink()
        console.print(f"  ✅ [green]Session Storage:[/green] Đọc/ghi tốt tại {storage.storage_dir.resolve()}")
    except OSError as err:
        console.print(f"  ❌ [red]Session Storage:[/red] Không thể ghi vào thư mục lưu phiên ({err})")
        critical_failures.append("Session storage unwritable")

    # 6. Check Sandbox Runtime mode
    sandbox_mode = settings.luna_sandbox_mode
    docker_ok = DockerSandboxRuntime.is_docker_available()
    try:
        runtime = resolve_sandbox_runtime(sandbox_mode, settings=settings)
        if runtime.mode_name == "docker-sandbox" and not docker_ok:
            console.print("  ❌ [red]Execution Sandbox:[/red] LUNA_SANDBOX_MODE=docker nhưng Docker daemon không khả dụng (fail-closed)")
            critical_failures.append("Docker unavailable for docker sandbox mode")
        else:
            docker_note = "Docker sẵn sàng" if docker_ok else "Docker chưa bật (dùng local-hardened cho nội bộ)"
            console.print(f"  ✅ [green]Execution Sandbox:[/green] mode={runtime.mode_name} ({docker_note})")
    except ValueError as err:
        console.print(f"  ❌ [red]Execution Sandbox:[/red] {err}")
        critical_failures.append(str(err))

    # 7. Check Python Runtime
    console.print(f"  ✅ [green]Python Runtime:[/green] {sys.version.split()[0]}")

    _print_settings(settings)

    if critical_failures:
        console.print(f"\n[bold red]❌ Phát hiện {len(critical_failures)} lỗi cấu hình nghiêm trọng: {', '.join(critical_failures)}[/bold red]")
        raise typer.Exit(code=1)

    console.print("\n[bold green]✨ Kiểm toán cấu hình hoàn tất — không phát hiện lỗi chặn vận hành.[/bold green]")


def _print_settings(settings: LunaSettings) -> None:
    """Lists every Luna_Settings entry for `luna doctor`; secrets are masked (Requirement 19.4)."""
    console.print("\n[bold cyan]⚙️ Cấu hình (Luna_Settings):[/bold cyan]")
    for line in settings.describe():
        origin = "đặt" if line.explicit else "mặc định"
        console.print(
            f"  • {line.name} = {escape(line.shown)}  [dim]({origin})[/dim]", highlight=False, soft_wrap=True
        )


def _display_hitl_checkpoint(session: SessionState) -> None:
    """Displays pending HITL checkpoint details, debate transcript, and next CLI commands."""
    cp = session.pending_checkpoint or {}
    console.print("\n[bold yellow]🛑 PIPELINE TẠM DỪNG — CHỜ PHÊ DUYỆT CON NGƯỜI (HITL_PENDING)[/bold yellow]")
    console.print(f"  • Session ID: [bold cyan]{session.session_id}[/bold cyan]")
    console.print(f"  • Checkpoint: [bold]{cp.get('checkpoint_id', 'unknown')}[/bold] ({cp.get('gate_type', '')})")
    console.print(f"  • Tiêu đề: {cp.get('title', '')}")
    console.print(f"  • Lý do: {cp.get('description', '')}")

    debate_summary = cp.get("debate_summary", "")
    if debate_summary:
        console.print("\n[bold magenta]🗣️ Tóm tắt phản biện Producer ↔ Reviewer:[/bold magenta]")
        for line in debate_summary.splitlines():
            console.print(f"  {line}")

    console.print("\n[bold]👉 Lệnh tiếp theo (Async Resume từ đúng Checkpoint):[/bold]")
    console.print(f"  • Bổ sung thông tin & rework: [cyan]luna feedback {session.session_id} \"<nội dung bổ sung>\"[/cyan]")
    console.print(f"  • Phê duyệt / Override:       [green]luna approve {session.session_id} --reason \"<lý do duyệt>\"[/green]")
    console.print(f"  • Hủy phiên:                  [red]luna reject {session.session_id} --reason \"<lý do hủy>\"[/red]")
    console.print(f"  • Xem biên bản phản biện:     [dim]luna show {session.session_id} --debate[/dim]")


def _resolve_cli_provider(
    provider_name: str,
    offline_demo: bool = False,
    model: str | None = None,
) -> BaseLLMProvider:
    """Fail-closed provider resolution (C1/C2): never silently returns fake data when API key is missing."""
    if offline_demo:
        console.print(
            "[bold yellow]⚠️ [SYNTHETIC DEMO MODE] Đang chạy mô phỏng (--offline-demo). "
            "Phiên sẽ gắn nhãn synthetic và bị loại khỏi Golden Dataset.[/bold yellow]"
        )
        return AntigravityNativeProvider(allow_demo_fallback=True)

    normalized = provider_name.strip().lower()
    if normalized in ("native", "antigravity"):
        return AntigravityNativeProvider(allow_demo_fallback=False)

    if normalized in ("auto", "gemini"):
        api_key = reveal(settings_context.current().gemini_api_key).strip()
        if not api_key:
            console.print(
                "[bold red]❌ Fail-Closed: GEMINI_API_KEY chưa được cấu hình.[/bold red]\n"
                "  Luna từ chối tự động trả dữ liệu giả. Chọn 1 trong 3 cách:\n"
                "  1. Thiết lập `GEMINI_API_KEY` trong `.env`.\n"
                "  2. Dùng `luna evaluate <payload.json>` từ IDE Agent.\n"
                "  3. Truyền tường minh `--offline-demo` để xem mô phỏng."
            )
            raise typer.Exit(code=1)
        return GeminiProvider(api_key=api_key, model=model)

    console.print(f"[red]❌ Provider không hợp lệ: '{provider_name}'. Dùng 'auto', 'gemini', hoặc 'native'.[/red]")
    raise typer.Exit(code=1)


def _make_delivery_manager(llm: BaseLLMProvider, **kwargs: Any) -> DeliveryManager:
    """Composition root for the pipeline (Requirement 18.3, D24).

    Role tiering used to run inside `DeliveryManager.__init__` through the adapter
    `ModelTierRegistry`; it now runs here so `luna.agents` imports no adapter. Each role
    gets `ModelTierRegistry.get_provider_for_role(role, default_llm=llm)` exactly as before.
    """
    roles = ModelTierRegistry.pipeline_providers(llm)
    return DeliveryManager(
        llm=llm,
        intake_llm=roles["intake_llm"],
        reviewer_llm=roles["reviewer_llm"],
        planning_llm=roles["planning_llm"],
        planning_reviewer_llm=roles["planning_reviewer_llm"],
        **kwargs,
    )


@app.command()
def intake(
    input_text: str = typer.Argument(
        ...,
        help="Nội dung yêu cầu tính năng, transcript cuộc họp, hoặc đường dẫn file .txt / .md",
    ),
    save_to: Path | None = typer.Option(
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
    session_id: str | None = typer.Option(
        None,
        "--session-id",
        help="ID phiên làm việc (nếu bỏ qua sẽ tự động khởi tạo mới)",
    ),
    provider_name: str = typer.Option(
        "auto",
        "--provider",
        "-p",
        help="LLM Provider: 'auto', 'gemini', hoặc 'native'",
    ),
    offline_demo: bool = typer.Option(
        False,
        "--offline-demo",
        help="Chạy mô phỏng offline không cần API key (gắn nhãn synthetic)",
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

    llm_provider = _resolve_cli_provider(provider_name, offline_demo=offline_demo)

    async def _run() -> int:
        storage = session_storage()
        session = SessionState(title=content[:50].strip() + ("..." if len(content) > 50 else ""))
        if session_id:
            session.session_id = session_id
            # Deliberate overwrite of an existing session: carry its current revision (task 7.4).
            existing = storage.get(session_id)
            if existing is not None:
                session.revision = existing.revision

        event_bus = create_session_event_bus(storage, lambda: session.session_id)
        event_bus.subscribe(console_event_listener)

        if hasattr(llm_provider, "bind_telemetry"):
            llm_provider.bind_telemetry(event_bus, session.session_id)

        watchdog = WatchdogTimer(default_timeout_seconds=settings_context.current().luna_watchdog_timeout)
        analyzer = IntakeAnalyzer(llm=llm_provider, event_bus=event_bus, threshold=threshold)

        with console.status("[bold magenta]🌙 Luna Agent đang phân tích 6 chiều yêu cầu...[/bold magenta]"):
            result = await watchdog.run_with_timeout(
                analyzer.analyze(content, session_id=session.session_id),
                task_name="B0-Intake-Analysis",
            )

        display_intake_result(result)

        # Update and persist session state (DLP-sanitized requirement & title)
        dlp = ZeroTrustDLP()
        session.title = dlp.sanitize(session.title).clean_text or "Untitled Intake"
        session.status = PipelineStatus.COMPLETED if result.verdict.value == "PASS" else PipelineStatus.RUNNING
        session.artifacts["requirement"] = dlp.sanitize(content).clean_text
        if getattr(llm_provider, "is_synthetic", False):
            session.is_synthetic = True
            session.artifacts["synthetic"] = True
        session.artifacts["intake_analysis"] = sanitize_data(result.model_dump())  # 8.1: DLP before storing
        session.gate_results["Readiness_Gate_6Dim"] = {
            "score": result.weighted_score,
            "verdict": result.verdict.value,
            "threshold": threshold,
        }
        session.log_action("IntakeAnalyzer", "B0_INTAKE_ANALYZED", {"verdict": result.verdict.value, "score": result.weighted_score})
        saved_path = storage.save(session)
        console.print(f"[dim]📁 Đã lưu trạng thái phiên: {session.session_id} ([bold]{saved_path}[/bold])[/dim]")

        tel_summary = _aggregate_session_telemetry(storage.get_events(session.session_id))
        if tel_summary:
            console.print(f"[dim]{_format_telemetry_line(tel_summary)}[/dim]")

        if save_to:
            saved_report = await asyncio.to_thread(_write_text_creating_parents, save_to, result.to_markdown())
            console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{saved_report}[/bold][/green]")

        return 1 if result.verdict.value == "FAIL" else 0

    exit_code = asyncio.run(_run())
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


def _apply_self_eval_outcome(session: SessionState, result: IntakeAnalysisResult, threshold: float) -> None:
    """`luna evaluate`: PASS stops at the unverified self-evaluated HITL checkpoint; FAIL fails the session."""
    if result.verdict.value == "PASS":
        checkpoint = HITLCheckpoint(
            checkpoint_id=f"intake-self-eval-{session.session_id}",
            phase=PhaseName.INTAKE.value,
            gate_type="intake_self_evaluated",
            title="B0 Intake Self-Evaluated (Unverified) — Chờ Owner Xác Nhận",
            description=(
                f"Phiên '{session.session_id}' đạt {result.weighted_score:.2f}/{threshold:.2f} qua `luna evaluate` "
                "(chưa qua Blind Reviewer độc lập). Dừng tại HITL_PENDING — chỉ mở khóa Gate 2 sau khi Owner xác nhận "
                "hoặc chạy `luna run` qua Blind Reviewer."
            ),
        )
        session.status = PipelineStatus.HITL_PENDING
        session.pending_checkpoint = checkpoint.model_dump()
    elif result.verdict.value == "FAIL":
        session.status = PipelineStatus.FAILED
        session.pending_checkpoint = None
    else:
        session.status = PipelineStatus.RUNNING
        session.pending_checkpoint = None


def _carry_existing_revision(storage: SessionStorage, session: SessionState) -> None:
    """Overwriting an existing session on purpose: adopt its current revision so the save is accepted."""
    existing_session = storage.get(session.session_id)
    if existing_session is not None:
        session.revision = existing_session.revision


@app.command()
def evaluate(  # noqa: PLR0915  # listed in complexity-baseline.json
    payload: str = typer.Argument(
        ...,
        help="Chuỗi JSON hoặc đường dẫn file .json chứa dữ liệu trích xuất 6 chiều từ Antigravity/Native Agent",
    ),
    threshold: float = typer.Option(
        3.5,
        "--threshold",
        "-t",
        help="Ngưỡng điểm để pass Intake Gate (mặc định: 3.5)",
    ),
    session_id: str | None = typer.Option(
        None,
        "--session-id",
        help="ID phiên làm việc",
    ),
    ticket: str | None = typer.Option(
        None,
        "--ticket",
        help="Liên kết chặt phiên với Change Request (ví dụ: CR-002) để cưỡng chế session lineage",
    ),
    supersede: str | None = typer.Option(
        None,
        "--supersede",
        help="Session ID cũ của cùng ticket cần thay thế hợp lệ (bảo toàn lịch sử phiên cũ)",
    ),
    supersede_reason: str = typer.Option(
        "",
        "--supersede-reason",
        help="Lý do bắt buộc khi thay thế phiên cũ của cùng ticket",
    ),
    save_to: Path | None = typer.Option(
        None,
        "--save-to",
        "-s",
        help="Đường dẫn lưu file kết quả markdown",
    ),
) -> None:
    """Tính toán tất định điểm Readiness Gate từ dữ liệu trích xuất của Antigravity (0 cần API Key)."""
    import json
    print_banner()

    # Read from file or raw JSON string
    raw_json = payload
    path = Path(payload)
    if path.is_file():
        console.print(f"[dim]Đọc payload từ file: {path.resolve()}[/dim]")
        raw_json = path.read_text(encoding="utf-8")

    try:
        data = json.loads(raw_json)
        extracted_result = IntakeAnalysisResult.model_validate(data)
    except (json.JSONDecodeError, ValidationError) as err:
        console.print(f"[red]❌ Dữ liệu đầu vào không hợp lệ với schema IntakeAnalysisResult: {err}[/red]")
        raise typer.Exit(code=1) from err

    storage = session_storage()
    dlp = ZeroTrustDLP()
    clean_topic = dlp.sanitize(extracted_result.topic).clean_text or "Untitled Intake"
    session = SessionState(title=clean_topic)
    if session_id:
        session.session_id = session_id

    ticket_manager: TicketManager | None = None
    if ticket:
        ticket_manager = TicketManager(storage=ticket_storage(), session_storage=storage)
        try:
            bound_cr = ticket_manager.bind_session(
                ticket,
                session.session_id,
                supersede_session_id=supersede,
                reason=supersede_reason,
                actor="NativeScaffold",
            )
            session.ticket_id = bound_cr.ticket_id
            if supersede:
                session.parent_session_id = supersede.strip()
        except ValueError as err:
            console.print(f"[bold red]🛑 {err}[/bold red]")
            raise typer.Exit(code=1) from None

    # Deliberate overwrite of an existing session: carry its current revision, read after
    # bind_session (which may itself save the session) (task 7.4).
    _carry_existing_revision(storage, session)

    event_bus = create_session_event_bus(storage, lambda: session.session_id)
    event_bus.subscribe(console_event_listener)

    analyzer = IntakeAnalyzer(event_bus=event_bus, threshold=threshold)

    # DETERMINISTIC RE-CALCULATION ONLY (NO LLM CALL):
    result = analyzer.evaluate_verdict_sync(extracted_result, session_id=session.session_id)

    display_intake_result(result)

    # Update and persist session with explicit SELF_EVALUATED trust label (CR-002)
    session.trust_level = SessionTrustLevel.SELF_EVALUATED
    session.artifacts["intake_analysis"] = sanitize_data(result.model_dump())  # 8.1: DLP before storing
    session.gate_results["Readiness_Gate_6Dim"] = {
        "score": result.weighted_score,
        "verdict": result.verdict.value,
        "threshold": threshold,
        "trust_level": SessionTrustLevel.SELF_EVALUATED.value,
        "verified": False,
    }
    _apply_self_eval_outcome(session, result, threshold)

    session.log_action(
        "NativeScaffold",
        "B0_EVALUATED_DETERMINISTICALLY",
        {
            "verdict": result.verdict.value,
            "score": result.weighted_score,
            "trust_level": session.trust_level.value,
            "verified": False,
        },
    )
    saved_path = storage.save(session)
    console.print(f"[dim]📁 Đã lưu trạng thái phiên: {session.session_id} ([bold]{saved_path}[/bold])[/dim]")
    console.print(
        "[bold yellow]⚠️ Nhãn tin cậy: SELF-EVALUATED / UNVERIFIED "
        "(không ngang hàng Blind Reviewer của DeliveryManager).[/bold yellow]"
    )

    if save_to:
        save_to.parent.mkdir(parents=True, exist_ok=True)
        save_to.write_text(result.to_markdown(), encoding="utf-8")
        console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{save_to.resolve()}[/bold][/green]")

    if result.verdict.value == "PASS":
        _display_hitl_checkpoint(session)
        raise typer.Exit(code=2)

    if result.verdict.value == "FAIL":
        raise typer.Exit(code=1)



@app.command()
def sessions(  # noqa: PLR0912  # listed in complexity-baseline.json
    delete: str | None = typer.Option(
        None,
        "--delete",
        help="Xóa phiên làm việc theo Session ID (chặn xóa phiên HITL_PENDING / còn CR-BUG mở trừ khi truyền --force)",
    ),
    force: bool = typer.Option(
        False,
        "--force",
        "-f",
        help="Bắt buộc xóa kể cả khi phiên đang HITL_PENDING hoặc còn CR/BUG mở",
    ),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Danh sách hoặc xóa phiên làm việc đã lưu (solves C-02 & A-01)."""
    if not json_output:
        print_banner()
    storage = session_storage()

    if delete is not None:
        try:
            existing = storage.get(delete)
        except ValueError as err:
            if json_output:
                emit_json({"ok": False, "error": {"code": "INVALID_SESSION_ID", "message": str(err)}}, indent=None)
            else:
                console.print(f"[red]❌ {err}[/red]")
            raise typer.Exit(code=1) from err

        if existing is None:
            msg = f"Không tìm thấy phiên làm việc '{delete}'."
            if json_output:
                emit_json({"ok": False, "error": {"code": "NOT_FOUND", "message": msg}}, indent=None)
            else:
                console.print(f"[red]❌ {msg}[/red]")
            raise typer.Exit(code=1)

        blockers: list[str] = []
        if existing.status == PipelineStatus.HITL_PENDING:
            blockers.append("status=HITL_PENDING")
        open_tickets = ticket_storage().list_open_for_session(existing.session_id)
        if open_tickets:
            open_ids = ", ".join(t.ticket_id for t in open_tickets)
            blockers.append(f"open_tickets=[{open_ids}]")

        if blockers and not force:
            msg = (
                f"Fail-Closed (A-01): Từ chối xóa phiên '{existing.session_id}' vì đang có "
                f"{'; '.join(blockers)}. Truyền `--force` nếu bạn chắc chắn muốn xóa."
            )
            if json_output:
                emit_json({"ok": False, "error": {"code": "DELETE_BLOCKED", "message": msg}}, indent=None)
            else:
                console.print(f"[bold red]🛑 {msg}[/bold red]")
            raise typer.Exit(code=1)

        storage.delete(existing.session_id)
        if json_output:
            emit_json({"ok": True, "deleted": existing.session_id, "forced": force}, indent=None)
        else:
            console.print(f"[green]🗑️ Đã xóa phiên làm việc [bold]{existing.session_id}[/bold].[/green]")
        return

    all_sessions = storage.list_sessions()
    if json_output:
        emit_json({"ok": True, "count": len(all_sessions), "sessions": all_sessions}, indent=2)
    else:
        display_sessions_list(all_sessions)


def _write_text_creating_parents(path: Path, text: str) -> Path:
    """Blocking helper kept out of async code: writes `text` to `path` and returns the resolved path."""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path.resolve()


def _aggregate_session_telemetry(events: list[dict]) -> dict | None:
    """Aggregates TELEMETRY_RECORDED events from session .events.jsonl (M-04)."""
    tel_events = [ev for ev in events if ev.get("event_type") == "telemetry_recorded"]
    if not tel_events:
        return None
    prompt_t = 0
    output_t = 0
    thought_t = 0
    total_t = 0
    cost_usd = 0.0
    latencies: list[float] = []
    models: set[str] = set()
    for ev in tel_events:
        payload = ev.get("payload") or {}
        prompt_t += int(ev.get("prompt_tokens", payload.get("prompt_tokens", 0)) or 0)
        output_t += int(ev.get("output_tokens", payload.get("output_tokens", 0)) or 0)
        thought_t += int(ev.get("thought_tokens", payload.get("thought_tokens", 0)) or 0)
        total_t += int(ev.get("total_tokens", payload.get("total_tokens", 0)) or 0)
        cost_usd += float(ev.get("estimated_cost_usd", payload.get("estimated_cost_usd", 0.0)) or 0.0)
        lat = float(ev.get("latency_ms", payload.get("latency_ms", 0.0)) or 0.0)
        if lat > 0:
            latencies.append(lat)
        model_name = ev.get("model") or payload.get("model")
        if model_name:
            models.add(str(model_name))
    return {
        "calls": len(tel_events),
        "models": sorted(models),
        "prompt_tokens": prompt_t,
        "output_tokens": output_t,
        "thought_tokens": thought_t,
        "total_tokens": total_t,
        "estimated_cost_usd": round(cost_usd, 6),
        "avg_latency_ms": round(sum(latencies) / len(latencies), 1) if latencies else 0.0,
    }


def _format_telemetry_line(summary: dict) -> str:
    """Formats a compact 1-line token & estimated cost summary for CLI output."""
    return (
        f"📊 Telemetry: {summary['calls']} LLM call(s) | "
        f"in={summary['prompt_tokens']:,}, out={summary['output_tokens']:,}, "
        f"thought={summary['thought_tokens']:,}, total={summary['total_tokens']:,} tokens | "
        f"Est. cost: ${summary['estimated_cost_usd']:.6f}"
    )


@app.command()
def show(  # noqa: C901, PLR0912, PLR0915  # listed in complexity-baseline.json
    session_id: str = typer.Argument(..., help="Session ID cần xem chi tiết"),
    debate: bool = typer.Option(False, "--debate", "-d", help="Hiển thị chi tiết biên bản phản biện và các vòng rework"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Xem chi tiết trạng thái, tiến độ PlanTask, CR/BUG mở và lịch sử audit của một phiên làm việc."""
    if not json_output:
        print_banner()
    storage = session_storage()
    try:
        session = storage.get(session_id)
    except ValueError as err:
        if json_output:
            emit_json({"ok": False, "error": {"code": "INVALID_SESSION_ID", "message": str(err)}}, indent=None)
        else:
            console.print(f"[red]❌ {err}[/red]")
        raise typer.Exit(code=1) from err

    if not session:
        if json_output:
            emit_json({"ok": False, "error": {"code": "NOT_FOUND", "message": f"Session '{session_id}' not found."}}, indent=None)
        else:
            console.print(f"[red]❌ Không tìm thấy phiên làm việc với ID: [bold]{session_id}[/bold][/red]")
        raise typer.Exit(code=1)

    events = storage.get_events(session_id)
    tel_summary = _aggregate_session_telemetry(events)
    tracked_tasks = [TaskExecutionRecord.model_validate(raw) for raw in session.task_executions.values()]
    open_tickets = ticket_storage().list_open_for_session(session.session_id)

    if json_output:
        done_count = sum(1 for t in tracked_tasks if t.status.value == "DONE")
        payload = {
            "ok": True,
            "session": session.model_dump(mode="json"),
            "task_summary": {
                "total": len(tracked_tasks),
                "done": done_count,
                "in_progress": sum(1 for t in tracked_tasks if t.status.value == "IN_PROGRESS"),
                "blocked": sum(1 for t in tracked_tasks if t.status.value == "BLOCKED"),
                "pending": sum(1 for t in tracked_tasks if t.status.value == "PENDING"),
            },
            "open_tickets": [t.model_dump(mode="json") for t in open_tickets],
            "telemetry": tel_summary,
            "event_count": len(events),
        }
        emit_json(payload, indent=2)
        return

    console.print(f"[bold cyan]🔍 Chi tiết phiên: {session.session_id}[/bold cyan]")
    console.print(f"  • Tiêu đề: [bold white]{session.title}[/bold white]")
    console.print(f"  • Trạng thái: [green]{session.status.value}[/green] | Spec Version: [bold]{session.spec_version}[/bold]")
    trust_color = (
        "green"
        if session.trust_level in (SessionTrustLevel.HUMAN_VERIFIED, SessionTrustLevel.BLIND_REVIEWED)
        else "yellow"
    )
    console.print(f"  • Mức tin cậy: [{trust_color}]{session.trust_level.value.upper()}[/{trust_color}]")
    if session.ticket_id or session.parent_session_id or session.superseded_by:
        lineage_parts: list[str] = []
        if session.ticket_id:
            lineage_parts.append(f"Ticket={session.ticket_id}")
        if session.parent_session_id:
            lineage_parts.append(f"Parent={session.parent_session_id}")
        if session.superseded_by:
            lineage_parts.append(f"SupersededBy={session.superseded_by}")
        console.print(f"  • Lineage: [cyan]{' | '.join(lineage_parts)}[/cyan]")
    console.print(f"  • Phase hiện tại: [blue]{session.current_phase.value}[/blue] (Đã hoàn tất: {', '.join(session.completed_phases) or 'chưa có'})")
    if session.is_synthetic or session.artifacts.get("synthetic"):
        console.print("  • Nhãn dữ liệu: [bold yellow]SYNTHETIC / OFFLINE DEMO[/bold yellow]")
    console.print(f"  • Cập nhật: [dim]{session.updated_at.isoformat()}[/dim]")

    if session.gate_results:
        console.print("\n[bold]Quality Gates:[/bold]")
        for gate_name, gate_info in session.gate_results.items():
            console.print(f"  • {gate_name}: {gate_info}")

    if session.pending_checkpoint and session.status == PipelineStatus.HITL_PENDING:
        _display_hitl_checkpoint(session)

    if tracked_tasks:
        done_count = sum(1 for t in tracked_tasks if t.status.value == "DONE")
        blocked_count = sum(1 for t in tracked_tasks if t.status.value == "BLOCKED")
        console.print(
            f"\n[bold cyan]📋 Tiến độ PlanTask:[/bold cyan] {done_count}/{len(tracked_tasks)} DONE"
            + (f" ([bold red]{blocked_count} BLOCKED[/bold red])" if blocked_count else "")
        )
        display_tasks_table(tracked_tasks, title=f"📋 PLANTASK — {session.session_id}")

    if open_tickets:
        console.print(f"\n[bold yellow]⚠️ Phiên đang có {len(open_tickets)} CR / BUG ticket chưa đóng:[/bold yellow]")
        display_tickets_table(open_tickets, title=f"🎫 OPEN CR / BUG — {session.session_id}")

    if debate and session.rework_history:
        console.print("\n[bold magenta]🗣️ BIÊN BẢN PHẢN BIỆN & REWORK HISTORY:[/bold magenta]")
        rounds = [ReworkRoundRecord.model_validate(r) for r in session.rework_history]
        console.print(ReworkCircuitBreaker.summarize_debate(rounds))

    if tel_summary:
        console.print("\n[bold cyan]📊 Telemetry (Token Usage & Estimated Cost):[/bold cyan]")
        console.print(f"  • {_format_telemetry_line(tel_summary)}")
        console.print(f"  • Models: {', '.join(tel_summary['models']) or '-'} | Avg latency: {tel_summary['avg_latency_ms']}ms")

    if events:
        console.print(f"\n[bold]Sự kiện đã ghi ({len(events)} events):[/bold]")
        for ev in events:
            console.print(f"  • [{ev.get('timestamp', '')[:19]}] [magenta]{ev.get('event_type')}[/magenta]")


def _render_pipeline_outcome(session: SessionState, save_plan: Path | None = None) -> int:
    """Renders pipeline summary and returns CI-compatible exit code (0=OK, 2=HITL, 1=FAIL)."""
    console.print(f"\n[bold green]🏁 Quá trình điều phối kết thúc! Trạng thái: {session.status.value}[/bold green]")
    console.print(f"  • Phase đạt được: [bold cyan]{session.current_phase.value}[/bold cyan]")

    diversity = session.artifacts.get("model_diversity", {})
    for pair_name, info in diversity.items():
        if isinstance(info, dict) and info.get("warning"):
            console.print(f"  [yellow]⚠️ [{pair_name}] {info['warning']}[/yellow]")

    if "planning_spec" in session.artifacts:
        spec = PlanningSpec.model_validate(session.artifacts["planning_spec"])
        display_planning_result(spec)
        if save_plan:
            save_plan.parent.mkdir(parents=True, exist_ok=True)
            save_plan.write_text(spec.to_markdown(), encoding="utf-8")
            console.print(f"\n[green]💾 Đã lưu artifact kế hoạch tại: [bold]{save_plan.resolve()}[/bold][/green]")

    tel_summary = _aggregate_session_telemetry(session_storage().get_events(session.session_id))
    if tel_summary:
        console.print(f"\n[dim]{_format_telemetry_line(tel_summary)}[/dim]")

    if session.status == PipelineStatus.HITL_PENDING:
        _display_hitl_checkpoint(session)
        return 2
    if session.status in (PipelineStatus.FAILED, PipelineStatus.CANCELLED):
        return 1
    return 0


async def _drive_interactive_hitl(
    manager: DeliveryManager,
    storage: SessionStorage,
    sess: SessionState,
    target_session_id: str,
    approver,
) -> SessionState:
    """`luna run -i`: asks the user at each HITL checkpoint until the session leaves HITL_PENDING."""
    while sess.status == PipelineStatus.HITL_PENDING:
        _display_hitl_checkpoint(sess)
        choice = typer.prompt("\nChọn hành động [approve / feedback / reject]", default="feedback").strip().lower()
        if choice in ("a", "approve"):
            reason = typer.prompt("Lý do phê duyệt / override (bắt buộc cho audit trail)")
            attempt: CredentialAttempt | None = None
            if session_is_type1_pending(sess):
                attempt = obtain_credential(
                    session_approval_request(sess), token_option=None, approver=approver
                )
            try:
                sess = await manager.resolve_hitl(
                    target_session_id,
                    HITLAction.APPROVE,
                    reason=reason,
                    credential=attempt.credential if attempt else None,
                    entry_point="cli",
                    credential_source=attempt.source if attempt else "signed_key",
                    approver_unavailable=attempt.unavailable if attempt else False,
                    resume=True,
                )
            except HumanApprovalRequiredError as denied:
                console.print(f"[bold red]❌ {denial_text(denied, attempt)}[/bold red]", highlight=False)
                reloaded = storage.get(target_session_id)
                if reloaded is not None:
                    sess = reloaded
        elif choice in ("r", "reject"):
            reason = typer.prompt("Lý do từ chối / hủy phiên", default="Hủy bởi Lead")
            sess = await manager.resolve_hitl(target_session_id, HITLAction.REJECT, reason=reason, resume=False)
        else:
            fb = typer.prompt("Nhập thông tin bổ sung / chỉ thị sửa cho Agent")
            sess = await manager.resolve_hitl(target_session_id, HITLAction.FEEDBACK, feedback=fb, resume=True)
    return sess


@app.command()
def run(
    requirement: str = typer.Argument(
        ...,
        help="Nội dung yêu cầu tính năng cần Delivery Manager điều phối toàn diện",
    ),
    threshold: float = typer.Option(3.5, "--threshold", "-t", help="Ngưỡng điểm chất lượng (Quality Gate Threshold)"),
    max_rework: int = typer.Option(2, "--max-rework", help="Số vòng phản biện/rework tối đa cho mỗi pha (chống A-02)"),
    session_id: str | None = typer.Option(None, "--session-id", help="ID phiên làm việc"),
    ticket: str | None = typer.Option(
        None,
        "--ticket",
        help="Liên kết chặt phiên với Change Request (ví dụ: CR-002) để cưỡng chế session lineage",
    ),
    supersede: str | None = typer.Option(
        None,
        "--supersede",
        help="Session ID cũ của cùng ticket cần thay thế hợp lệ (bảo toàn lịch sử phiên cũ)",
    ),
    supersede_reason: str = typer.Option(
        "",
        "--supersede-reason",
        help="Lý do bắt buộc khi thay thế phiên cũ của cùng ticket",
    ),
    save_plan: Path | None = typer.Option(None, "--save-plan", help="Đường dẫn lưu file markdown kế hoạch kỹ thuật"),
    provider: str = typer.Option("auto", "--provider", "-p", help="Nhà cung cấp LLM: 'gemini', 'native', hoặc 'auto'"),
    offline_demo: bool = typer.Option(False, "--offline-demo", help="Chạy mô phỏng offline không cần API key (gắn nhãn synthetic)"),
    interactive: bool = typer.Option(False, "--interactive", "-i", help="Hỏi đáp trực tiếp trên terminal khi gặp HITL_PENDING"),
) -> None:
    """Delivery Manager điều phối luồng Multi-Agent với Bounded Rework, Blind Review và HITL Checkpoint."""
    print_banner()

    content = requirement
    path = Path(requirement)
    if path.is_file():
        console.print(f"[dim]Đọc yêu cầu từ file: {path.resolve()}[/dim]")
        content = path.read_text(encoding="utf-8")

    llm = _resolve_cli_provider(provider, offline_demo=offline_demo)

    async def _run() -> SessionState:
        storage = session_storage()
        target_session_id = session_id or f"luna-{os.urandom(4).hex()}"

        if ticket:
            tm = TicketManager(storage=ticket_storage(), session_storage=storage)
            tm.bind_session(
                ticket,
                target_session_id,
                supersede_session_id=supersede,
                reason=supersede_reason,
                actor="DeliveryManager",
            )

        event_bus = create_session_event_bus(storage, target_session_id)
        event_bus.subscribe(console_event_listener)

        approver = wiring.make_approver() if interactive else None
        manager = _make_delivery_manager(
            llm,
            event_bus=event_bus,
            storage=storage,
            threshold=threshold,
            max_rework_rounds=max_rework,
            approval_guard=wiring.make_guard(approver) if interactive else None,
        )

        with console.status("[bold magenta]🌙 Delivery Manager đang điều phối các Agent (Bounded Rework + Blind Review)...[/bold magenta]"):
            sess = await manager.run_isolated(
                {"requirement": content, "title": content[:50].strip()},
                session_id=target_session_id,
            )

        if ticket:
            sess.ticket_id = ticket.strip()
            if supersede:
                sess.parent_session_id = supersede.strip()
            storage.save(sess)

        if interactive:
            sess = await _drive_interactive_hitl(manager, storage, sess, target_session_id, approver)
        return sess

    try:
        session = asyncio.run(_run())
    except Exception as exc:  # noqa: BLE001 — CLI entrypoint boundary renders clean error & exits 1
        console.print(f"[bold red]❌ Pipeline thất bại:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    exit_code = _render_pipeline_outcome(session, save_plan=save_plan)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command("approve")
def approve_command(
    session_id: str = typer.Argument(..., help="Session ID đang ở trạng thái HITL_PENDING"),
    reason: str = typer.Option(..., "--reason", "-r", help="Lý do phê duyệt hoặc override (bắt buộc cho audit trail)"),
    actor: str | None = typer.Option(
        None, "--actor", help="Tên tự khai của người phê duyệt (chỉ ghi vào trường tự khai)"
    ),
    approval_token: str | None = typer.Option(
        None,
        "--approval-token",
        help="Presigned_Approval_Token do người duyệt ký sẵn (`luna approver presign session <id>`)",
    ),
    provider: str = typer.Option("auto", "--provider", "-p", help="LLM Provider khi resume sang pha kế"),
    offline_demo: bool = typer.Option(False, "--offline-demo", help="Chạy resume ở chế độ synthetic demo"),
    no_resume: bool = typer.Option(False, "--no-resume", help="Chỉ ghi nhận phê duyệt, chưa chạy tiếp ngay"),
) -> None:
    """Phê duyệt HITL checkpoint (Type-1 Bezos Door / Override) và tiếp tục pipeline từ đúng điểm dừng."""
    print_banner()
    storage = session_storage()
    existing = storage.get(session_id)
    if not existing:
        console.print(f"[red]❌ Không tìm thấy phiên: {session_id}[/red]")
        raise typer.Exit(code=1)

    event_bus = create_session_event_bus(storage, session_id)
    event_bus.subscribe(console_event_listener)

    cp_gate_type = (existing.pending_checkpoint or {}).get("gate_type", "")
    effective_no_resume = no_resume or (cp_gate_type == "intake_self_evaluated")
    use_demo = offline_demo or existing.is_synthetic
    llm = AntigravityNativeProvider(allow_demo_fallback=True) if effective_no_resume else _resolve_cli_provider(provider, offline_demo=use_demo)
    warn_if_strict_tty_env()
    approver = wiring.make_approver()
    manager = _make_delivery_manager(llm, event_bus=event_bus, storage=storage, approval_guard=wiring.make_guard(approver))

    attempt: CredentialAttempt | None = None
    if existing.status == PipelineStatus.HITL_PENDING and session_is_type1_pending(existing):
        attempt = obtain_credential(
            session_approval_request(existing), token_option=approval_token, approver=approver
        )

    try:
        session = asyncio.run(
            manager.resolve_hitl(
                session_id,
                HITLAction.APPROVE,
                reason=reason,
                credential=attempt.credential if attempt else None,
                entry_point="cli",
                claimed_name=actor or "",
                credential_source=attempt.source if attempt else "signed_key",
                approver_unavailable=attempt.unavailable if attempt else False,
                resume=not effective_no_resume,
            )
        )
    except HumanApprovalRequiredError as denied:
        console.print(f"[bold red]❌ {denial_text(denied, attempt)}[/bold red]", highlight=False)
        raise typer.Exit(code=1) from None
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        console.print(f"[bold red]❌ Không thể phê duyệt phiên {session_id}:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    exit_code = _render_pipeline_outcome(session)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command("feedback")
def feedback_command(
    session_id: str = typer.Argument(..., help="Session ID đang ở trạng thái HITL_PENDING"),
    message: str = typer.Argument(..., help="Thông tin bổ sung hoặc yêu cầu chỉnh sửa cho Agent"),
    actor: str = typer.Option("Lead", "--actor", help="Người phản hồi"),
    provider: str = typer.Option("auto", "--provider", "-p", help="LLM Provider"),
    offline_demo: bool = typer.Option(False, "--offline-demo", help="Chạy ở chế độ synthetic demo"),
) -> None:
    """Gửi phản hồi bổ sung vào HITL checkpoint và tự động rework lại ĐÚNG pha bị dừng."""
    print_banner()
    storage = session_storage()
    existing = storage.get(session_id)
    if not existing:
        console.print(f"[red]❌ Không tìm thấy phiên: {session_id}[/red]")
        raise typer.Exit(code=1)

    event_bus = create_session_event_bus(storage, session_id)
    event_bus.subscribe(console_event_listener)

    use_demo = offline_demo or existing.is_synthetic
    llm = _resolve_cli_provider(provider, offline_demo=use_demo)
    manager = _make_delivery_manager(llm, event_bus=event_bus, storage=storage)

    try:
        session = asyncio.run(
            manager.resolve_hitl(session_id, HITLAction.FEEDBACK, feedback=message, claimed_name=actor, resume=True)
        )
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        console.print(f"[bold red]❌ Không thể gửi feedback cho phiên {session_id}:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    exit_code = _render_pipeline_outcome(session)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command("reject")
def reject_command(
    session_id: str = typer.Argument(..., help="Session ID cần từ chối / hủy"),
    reason: str = typer.Option("Từ chối bởi Lead", "--reason", "-r", help="Lý do từ chối"),
    actor: str | None = typer.Option(
        None, "--actor", help="Tên tự khai của người quyết định (chỉ ghi vào trường tự khai)"
    ),
) -> None:
    """Từ chối HITL checkpoint và chuyển phiên sang trạng thái CANCELLED."""
    print_banner()
    storage = session_storage()
    event_bus = create_session_event_bus(storage, session_id)
    manager = _make_delivery_manager(
        AntigravityNativeProvider(allow_demo_fallback=True),
        event_bus=event_bus,
        storage=storage,
    )

    try:
        session = asyncio.run(
            manager.resolve_hitl(session_id, HITLAction.REJECT, reason=reason, claimed_name=actor or "", resume=False)
        )
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        console.print(f"[bold red]❌ Không thể từ chối phiên {session_id}:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    console.print(f"[yellow]🛑 Đã hủy phiên {session.session_id} (status={session.status.value}, lý do: {reason}).[/yellow]")


@app.command("resume")
def resume_command(
    session_id: str = typer.Argument(..., help="Session ID cần chạy tiếp từ checkpoint gần nhất"),
    provider: str = typer.Option("auto", "--provider", "-p", help="LLM Provider"),
    offline_demo: bool = typer.Option(False, "--offline-demo", help="Chạy ở chế độ synthetic demo"),
) -> None:
    """Tiếp tục chạy một phiên từ đúng pha chưa hoàn tất (không chạy lại các pha đã PASS)."""
    print_banner()
    storage = session_storage()
    existing = storage.get(session_id)
    if not existing:
        console.print(f"[red]❌ Không tìm thấy phiên: {session_id}[/red]")
        raise typer.Exit(code=1)

    if existing.status == PipelineStatus.HITL_PENDING:
        _display_hitl_checkpoint(existing)
        raise typer.Exit(code=2)

    event_bus = create_session_event_bus(storage, session_id)
    event_bus.subscribe(console_event_listener)

    use_demo = offline_demo or existing.is_synthetic
    llm = _resolve_cli_provider(provider, offline_demo=use_demo)
    manager = _make_delivery_manager(llm, event_bus=event_bus, storage=storage)

    try:
        session = asyncio.run(
            manager.run_isolated(
                {"requirement": existing.artifacts.get("requirement", ""), "title": existing.title},
                session_id=session_id,
            )
        )
    except Exception as exc:  # noqa: BLE001 — CLI boundary
        console.print(f"[bold red]❌ Resume thất bại:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    exit_code = _render_pipeline_outcome(session)
    if exit_code != 0:
        raise typer.Exit(code=exit_code)


@app.command("harvest")
def harvest_command(
    query: str = typer.Argument(..., help="Từ khóa bài toán kỹ thuật (ví dụ: 'vietqr', 'jwt auth', 'rate limiter')"),
    min_stars: int = typer.Option(500, "--stars", "-s", help="Số lượng stars tối thiểu"),
    language: str = typer.Option("python", "--lang", "-l", help="Ngôn ngữ lập trình"),
    limit: int = typer.Option(5, "--limit", "-n", help="Số lượng repo tối đa"),
) -> None:
    """Thu hoạch kho mã nguồn mở GitHub chất lượng cao theo bài toán kỹ thuật (Phase 2)."""
    print_banner()
    console.print(f"[bold cyan]🔍 Đang tìm kiếm ứng viên trên GitHub cho bài toán: '[bold white]{query}[/bold white]'...[/bold cyan]")

    harvester = GitHubHarvester(min_stars=min_stars, settings=settings_context.current())
    candidates = harvester.search_repositories_sync(query=query, language=language, limit=limit)

    if not candidates:
        console.print("[yellow]⚠️ Không tìm thấy kho nguồn mở nào thỏa mãn tiêu chuẩn an toàn.[/yellow]")
        return

    table = Table(title=f"📦 KẾT QUẢ THU HOẠCH GITHUB (STARS ≥ {min_stars})")
    table.add_column("Repository", style="bold cyan")
    table.add_column("Stars", justify="right", style="green")
    table.add_column("Giấy Phép", style="magenta")
    table.add_column("An Toàn SaaS", justify="center")
    table.add_column("Mô Tả", style="dim")

    for c in candidates:
        is_safe = LicenseAuditor.is_enterprise_safe(c.license_spdx)
        safe_badge = "[green]✅ PASS[/green]" if is_safe else "[red]❌ RỦI RO[/red]"
        table.add_row(
            c.full_name,
            f"{c.stars:,}",
            c.license_spdx,
            safe_badge,
            c.description[:60] + "..." if len(c.description) > 60 else c.description,
        )

    console.print(table)


@app.command("audit-code")
def audit_code_command(
    file_path: Path = typer.Argument(..., help="Đường dẫn file mã nguồn cần kiểm toán an ninh"),
    license_spdx: str = typer.Option("MIT", "--license", "-l", help="Mã giấy phép bản quyền (SPDX)"),
) -> None:
    """Kiểm toán an ninh, lỗ hổng, secret leak và giấy phép trước khi đưa vào Private Registry."""
    print_banner()
    if not file_path.is_file():
        console.print(f"[red]❌ File không tồn tại: {file_path}[/red]")
        raise typer.Exit(code=1)

    code_str = file_path.read_text(encoding="utf-8")
    scanner = SecurityScanner()
    verdict = scanner.scan_code(code_str, license_spdx=license_spdx, file_name=file_path.name)

    console.print(f"🔍 [bold]BÁO CÁO KIỂM TOÁN AN NINH MÃ NGUỒN — {file_path.name}[/bold]")
    console.print(f"  • Điểm An Ninh (Security Score): [bold]{verdict.score}/5.0[/bold]")
    console.print(f"  • Kết luận Gate: [bold]{verdict.verdict}[/bold] (Giấy phép: {verdict.license_name} - {verdict.license_class.value})")

    if verdict.findings:
        table = Table(title="⚠️ DANH SÁCH CẢNH BÁO AN NINH & BẢN QUYỀN")
        table.add_column("Mức Độ", style="bold")
        table.add_column("Mã Lỗi", style="yellow")
        table.add_column("Dòng", justify="right")
        table.add_column("Mô Tả")

        for f in verdict.findings:
            sev_color = "red" if f.severity == "CRITICAL" else "yellow"
            table.add_row(
                f"[{sev_color}]{f.severity}[/{sev_color}]",
                f.rule_id,
                str(f.line_number) if f.line_number else "-",
                f.description,
            )
        console.print(table)
    else:
        console.print("[green]✨ 0 cảnh báo an ninh! Mã nguồn an toàn tuyệt đối.[/green]")

    if not verdict.is_safe:
        raise typer.Exit(code=1)


@app.command("registry-list")
def registry_list_command() -> None:
    """Liệt kê các công cụ/capabilities đã được kiểm toán an toàn trong Private Registry (solves S-04, C-04)."""
    print_banner()
    registry = CapabilityRegistry()
    caps = registry.list_all()

    if not caps:
        console.print("[yellow]Chưa có capability nào được lưu trong Private Registry (.luna/registry).[/yellow]")
        return

    table = Table(title="🏛️ PRIVATE VETTED REGISTRY (KHO CÔNG CỤ NỘI BỘ LUNA)")
    table.add_column("ID", style="bold cyan")
    table.add_column("Tên Công Cụ", style="white")
    table.add_column("Version", justify="center")
    table.add_column("Task Profiles", style="magenta")
    table.add_column("Audit Score", justify="right", style="green")
    table.add_column("Trạng Thái", justify="center")

    for c in caps:
        status = "[green]VERIFIED[/green]" if c.audit_verdict == "PASS" else f"[red]{c.audit_verdict}[/red]"
        table.add_row(
            c.capability_id,
            c.name,
            c.version,
            ", ".join(c.task_profiles),
            f"{c.audit_score:.1f}/5.0",
            status,
        )

    console.print(table)


@app.command("register-capability")
def register_capability_command(
    file_path: Path = typer.Argument(..., help="Đường dẫn tệp Python (.py) cần đăng ký vào Private Registry"),
    capability_id: str = typer.Option(..., "--id", help="Slug định danh duy nhất (chữ thường, số, '-', '_')"),
    name: str = typer.Option(..., "--name", help="Tên hiển thị của capability"),
    description: str = typer.Option(..., "--desc", help="Mô tả chức năng"),
    license_spdx: str = typer.Option("MIT", "--license", "-l", help="Mã giấy phép SPDX (chỉ chấp nhận PERMISSIVE)"),
    profile: list[str] = typer.Option([], "--profile", "-p", help="Task profiles áp dụng (lặp được nhiều lần)"),
    version_str: str = typer.Option("1.0.0", "--version", help="Phiên bản capability"),
    source_repo: str = typer.Option("local", "--repo", help="Kho mã nguồn gốc"),
    commit_sha: str = typer.Option("HEAD", "--commit", help="Commit SHA ghim phiên bản"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent"),
) -> None:
    """Kiểm toán bắt buộc (LicenseAuditor + SecurityScanner) và đăng ký capability vào Private Registry (S-04)."""
    if not json_output:
        print_banner()

    def _reject(code: str, msg: str, extra: dict | None = None) -> None:
        if json_output:
            err_body: dict = {"code": code, "message": msg}
            if extra:
                err_body.update(extra)
            emit_json({"ok": False, "error": err_body}, indent=2)
        else:
            console.print(f"[bold red]❌ {msg}[/bold red]")
        raise typer.Exit(code=1)

    try:
        clean_id = validate_capability_id(capability_id.strip())
    except ValueError as err:
        _reject("INVALID_CAPABILITY_ID", str(err))

    if not file_path.is_file():
        _reject("FILE_NOT_FOUND", f"Tệp nguồn không tồn tại: {file_path}")
    if file_path.suffix.lower() != ".py":
        _reject("UNSUPPORTED_FILE", f"Chỉ chấp nhận tệp Python (.py), nhận được: {file_path.name}")

    license_class = LicenseAuditor.classify(license_spdx)
    if not LicenseAuditor.is_enterprise_safe(license_spdx):
        _reject(
            "LICENSE_REJECTED",
            f"Fail-Closed (S-04): Giấy phép '{license_spdx}' ({license_class.value}) không thuộc nhóm PERMISSIVE cho SaaS/Enterprise.",
            {"license": license_spdx, "license_class": license_class.value},
        )

    code_str = file_path.read_text(encoding="utf-8")
    scanner = SecurityScanner()
    verdict = scanner.scan_code(code_str, license_spdx=license_spdx, file_name=file_path.name)
    if not verdict.is_safe or verdict.verdict == "FAIL":
        _reject(
            "SECURITY_AUDIT_FAILED",
            f"Fail-Closed (S-04): Mã nguồn không vượt qua SecurityScanner (Score: {verdict.score}/5.0, Verdict: {verdict.verdict}).",
            {
                "score": verdict.score,
                "verdict": verdict.verdict,
                "findings": [f.model_dump() for f in verdict.findings],
            },
        )

    dlp = ZeroTrustDLP()
    clean_name = dlp.sanitize(name).clean_text.strip()
    clean_desc = dlp.sanitize(description).clean_text.strip()
    if not clean_name or not clean_desc:
        _reject("VALIDATION_ERROR", "Tên (--name) và mô tả (--desc) không được để trống.")

    registry = CapabilityRegistry()
    manifest = CapabilityManifest(
        capability_id=clean_id,
        name=clean_name,
        version=version_str.strip() or "1.0.0",
        description=clean_desc,
        source_repo=dlp.sanitize(source_repo).clean_text.strip() or "local",
        commit_sha=commit_sha.strip() or "HEAD",
        license=license_spdx.strip(),
        license_class=license_class,
        task_profiles=[p.strip() for p in profile if p.strip()],
        entrypoint_code=code_str,
        content_hash=CapabilityRegistry.compute_hash(code_str),
        audit_verdict=verdict.verdict,
        audit_score=verdict.score,
    )
    saved_dir = registry.register(manifest)

    if json_output:
        emit_json(
            {
                "ok": True,
                "capability": manifest.model_dump(mode="json"),
                "path": str(saved_dir),
            }
        )
    else:
        console.print(
            f"[bold green]✅ Đã kiểm toán & đăng ký capability [cyan]{manifest.capability_id}[/cyan] "
            f"(Score: {manifest.audit_score}/5.0, SHA-256: {manifest.content_hash[:12]}...)[/bold green]\n"
            f"[dim]   Lưu tại: {saved_dir}[/dim]"
        )


def _load_existing_session_or_exit(session_id: str) -> tuple[SessionStorage, SessionState]:
    """Fail-closed helper: validates session_id and requires an existing persisted session."""
    storage = session_storage()
    try:
        existing = storage.get(session_id)
    except ValueError as err:
        console.print(f"[red]❌ Session ID không hợp lệ: {err}[/red]")
        raise typer.Exit(code=1) from None
    if existing is None:
        console.print(f"[red]❌ Fail-closed: Không tìm thấy phiên '{session_id}' trong {storage.storage_dir}.[/red]")
        raise typer.Exit(code=1)
    return storage, existing


def _dlp_sanitize_data(value, dlp: ZeroTrustDLP):
    """Recursively DLP-sanitizes string fields before persisting reports into SessionState.

    Kept as a name for existing callers; delegates to the core `sanitize_data` (D14)."""
    return sanitize_data(value, dlp)


@app.command("break")
def break_command(
    file_path: Path = typer.Argument(..., help="Đường dẫn file Python cần chạy kiểm thử phá hoại (Adversarial QA)"),
    threshold: float = typer.Option(3.5, "--threshold", "-t", help="Ngưỡng điểm an toàn và bền vững tối thiểu"),
    session_id: str | None = typer.Option(
        None,
        "--session-id",
        help="Gắn báo cáo SAST/Breaker vào phiên đã có (fail-closed nếu phiên chưa tồn tại)",
    ),
    save_report: Path | None = typer.Option(None, "--save-report", "-s", help="Đường dẫn lưu file markdown báo cáo"),
    json_output: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc (gồm rules_checked, rule_groups)"),
) -> None:
    """QA Breaker độc lập: Quét SAST Security Gate theo nguồn tính điểm thống nhất (Phase 3)."""
    if not json_output:
        print_banner()
    if not file_path.is_file():
        if json_output:
            emit_json({"ok": False, "error": {"code": "NOT_FOUND", "message": f"File not found: {file_path}"}})
        else:
            console.print(f"[red]❌ File không tồn tại: {file_path}[/red]")
        raise typer.Exit(code=1)

    target_storage: SessionStorage | None = None
    target_session: SessionState | None = None
    if session_id:
        target_storage, target_session = _load_existing_session_or_exit(session_id)

    if not json_output:
        console.print(f"[bold cyan]🔨 Đang khởi chạy QA Lead Breaker để phân tích SAST file: [white]{file_path.name}[/white]...[/bold cyan]")

    sast_findings = SASTScanner.scan_file(file_path)
    rules_checked = SASTScanner.rules_checked()
    rule_groups = SASTScanner.rule_groups()
    groups_text = ", ".join(f"{name}: {count}" for name, count in rule_groups.items())

    # Single Source of Truth deterministic scoring (M-03)
    score, verdict, critical_count, high_count, _ = SASTScanner.calculate_robustness_score(
        sast_findings,
        threshold=threshold,
    )

    report = BreakerReport(
        target_name=file_path.stem,
        fuzz_cases_total=0,
        fuzz_cases_passed=0,
        fuzz_cases_failed=0,
        sast_findings=sast_findings,
        sast_critical_count=critical_count,
        sast_high_count=high_count,
        robustness_score=score,
        verdict=verdict,
        summary=f"SAST phát hiện {len(sast_findings)} lỗ hổng ({critical_count} Critical, {high_count} High).",
    )

    if not json_output:
        _print_breaker_report(report, sast_findings, threshold=threshold, rules_checked=rules_checked, groups_text=groups_text)
        _print_sast_findings(sast_findings, rules_checked=rules_checked, groups_text=groups_text)

    if target_storage and target_session:
        _attach_breaker_report(
            target_storage,
            target_session,
            report,
            target_name=file_path.name,
            threshold=threshold,
            json_output=json_output,
        )

    if save_report:
        save_report.parent.mkdir(parents=True, exist_ok=True)
        save_report.write_text(report.to_markdown(), encoding="utf-8")
        if not json_output:
            console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{save_report.resolve()}[/bold][/green]")

    if json_output:
        emit_json(
            {
                "ok": True,
                "file": file_path.as_posix(),
                "robustness_score": report.robustness_score,
                "verdict": report.verdict,
                "threshold": threshold,
                "rules_checked": rules_checked,
                "rule_groups": rule_groups,
                "critical_count": critical_count,
                "high_count": high_count,
                "findings": [f.model_dump(mode="json") for f in sast_findings],
            }
        )

    if report.verdict == "FAIL":
        raise typer.Exit(code=1)


def _print_sast_findings(sast_findings, *, rules_checked: int, groups_text: str) -> None:
    """Prints the SAST findings table, or the scope statement when nothing was found."""
    if not sast_findings:
        console.print(
            f"[green]✨ Không phát hiện theo {rules_checked} rule đã kiểm ({groups_text}). "
            "Đây là bộ rule regex/AST giới hạn, không phải bảo đảm an toàn tuyệt đối.[/green]"
        )
        return
    table = Table(title="\u26a0\ufe0f LỖ HỔNG BẢO MẬT PHÁT HIỆN QUA SAST")
    table.add_column("Mức Độ", style="bold")
    table.add_column("Mã Lỗi", style="yellow")
    table.add_column("Dòng", justify="right")
    table.add_column("Tiêu Đề", style="white")
    table.add_column("Khuyến Nghị", style="dim")

    for f in sast_findings:
        sev_color = "red" if f.severity == "CRITICAL" else ("yellow" if f.severity == "HIGH" else "cyan")
        table.add_row(
            f"[{sev_color}]{f.severity}[/{sev_color}]",
            f.rule_id,
            str(f.line_number) if f.line_number else "-",
            f.title,
            f.recommendation,
        )
    console.print(table)


def _attach_breaker_report(
    storage: SessionStorage,
    session: SessionState,
    report,
    *,
    target_name: str,
    threshold: float,
    json_output: bool,
) -> None:
    """Stores the breaker report in the session, records the gate result and saves the session."""
    session.artifacts["breaker_report"] = _dlp_sanitize_data(report.model_dump(), ZeroTrustDLP())
    record_gate_result(
        session,
        "Adversarial_Breaker_Gate",
        {"score": report.robustness_score, "threshold": threshold, "target": target_name},
        verdict=report.verdict,
        score=report.robustness_score,
        threshold=threshold,
        sink=functools.partial(storage.append_event, session.session_id),
    )
    session.log_action(
        "BreakerCLI",
        "BREAKER_REPORT_ATTACHED",
        {"target": target_name, "score": report.robustness_score, "verdict": report.verdict},
    )
    saved_path = storage.save(session)
    if not json_output:
        console.print(f"[green]📎 Đã đính kèm breaker_report vào phiên {session.session_id} ({saved_path})[/green]")


def _print_breaker_report(report, findings, *, threshold: float, rules_checked: int, groups_text: str) -> None:
    console.print("\n🔍 [bold]KẾT QUẢ KIỂM THỬ PHÁ HOẠI (ADVERSARIAL BREAKER REPORT)[/bold]")
    console.print(
        f"  • Điểm Bền Vững (Robustness Score): [bold]{report.robustness_score}/5.0[/bold] (Ngưỡng PASS: {threshold}) "
        f"— theo {rules_checked} rule đã kiểm ({groups_text})"
    )
    verdict_color = "green" if report.verdict == "PASS" else ("yellow" if report.verdict == "WARN" else "red")
    console.print(f"  • Trạng Thái Gate: [{verdict_color}][bold]{report.verdict}[/bold][/{verdict_color}]")


@app.command("verify-tests")
def verify_tests_command(
    action: str = typer.Argument(..., help="Hành động: 'snapshot' (chụp và ký baseline) hoặc 'verify' (đối chiếu chống sửa test Q-07)"),
    test_dir: Path = typer.Argument(..., help="Đường dẫn thư mục test mục tiêu (ví dụ: tests)"),
    session_id: str | None = typer.Option(
        None,
        "--session-id",
        help="Lưu hoặc đọc baseline đã ký từ phiên đã có trong .luna/sessions/ (fail-closed nếu không tồn tại)",
    ),
    expected_hash: str | None = typer.Option(
        None,
        "--hash",
        hidden=True,
        help="Đã bỏ: baseline không ký do người gọi tự truyền không còn được chấp nhận",
    ),
    baseline_file: Path = typer.Option(
        Path(".luna/test_baseline.json"),
        "--baseline-file",
        help="File JSON lưu baseline đã ký khi không dùng --session-id (CI: commit tệp này, chỉ chạy verify)",
    ),
) -> None:
    """Chụp, ký và kiểm chứng tính toàn vẹn SHA-256 của bộ test (chống gian lận sửa test Q-07).

    `snapshot` cần người duyệt gõ passphrase để ký Baseline (Baseline_Signature, Yêu cầu 7).
    `verify` chỉ chấp nhận Baseline có chữ ký hợp lệ của khoá đã đăng ký.
    """
    print_banner()
    normalized_action = action.strip().lower()
    if normalized_action not in ("snapshot", "verify"):
        console.print("[red]❌ Hành động không hợp lệ. Chỉ chấp nhận 'snapshot' hoặc 'verify'.[/red]")
        raise typer.Exit(code=1)

    if expected_hash is not None:
        console.print(
            "[red]❌ Tùy chọn --hash đã bị bỏ: baseline không ký do người gọi tự truyền không chứng minh được gì. "
            "Người duyệt chạy `luna verify-tests snapshot <dir> --baseline-file luna-test-baseline.json` (ký bằng "
            "passphrase), commit tệp đó, rồi CI chạy `luna verify-tests verify <dir> --baseline-file ...`.[/red]"
        )
        raise typer.Exit(code=1)

    if not test_dir.is_dir():
        console.print(f"[red]❌ Thư mục test không tồn tại: {test_dir}[/red]")
        raise typer.Exit(code=1)

    target_storage: SessionStorage | None = None
    target_session: SessionState | None = None
    if session_id:
        target_storage, target_session = _load_existing_session_or_exit(session_id)

    test_dir_id = baseline_object_id(test_dir)

    if normalized_action == "snapshot":
        _snapshot_signed_baseline(test_dir, test_dir_id, target_storage, target_session, baseline_file)
        return

    # Action: verify — only a signed baseline counts (D10).
    stored = _load_stored_baseline(target_session, baseline_file, test_dir_id)
    if not stored or not stored.get("suite_hash"):
        console.print(
            "[red]❌ Fail-closed: Chưa có baseline đã ký để đối chiếu. "
            "Người duyệt chạy `luna verify-tests snapshot <dir>` trước (cần passphrase).[/red]"
        )
        raise typer.Exit(code=1)

    raw_files_map = stored.get("files_map")
    stored_map: dict[str, str] = raw_files_map if isinstance(raw_files_map, dict) else {}
    check = check_baseline_signature(
        wiring.make_guard(wiring.make_approver()),
        test_dir_id,
        str(stored.get("suite_hash")),
        stored_map,
        stored.get("signature"),
    )
    if check.status != BASELINE_OK:
        _reject_baseline(check, target_storage, target_session)

    result = TestIntegrityGuard.verify(
        test_dir=test_dir,
        expected_hash=str(stored.get("suite_hash")),
        expected_file_map=stored_map,
    )
    if target_storage and target_session:
        _record_integrity_verdict(result, check, target_storage, target_session)

    if result.is_valid:
        console.print(f"[bold green]{result.message}[/bold green]")
        console.print(f"  • SHA-256: [cyan]{result.actual_hash}[/cyan] | Baseline ký bởi {check.approver_label} ({check.key_fingerprint})")
        return

    console.print(f"[bold red]{result.message}[/bold red]")
    console.print(f"  • Expected: [dim]{result.expected_hash}[/dim]")
    console.print(f"  • Actual:   [red]{result.actual_hash}[/red]")
    if result.tampered_files:
        console.print(f"  • Chi tiết thay đổi: [yellow]{', '.join(result.tampered_files)}[/yellow]")
    raise typer.Exit(code=1)


def _snapshot_signed_baseline(
    test_dir: Path,
    test_dir_id: str,
    target_storage: SessionStorage | None,
    target_session: SessionState | None,
    baseline_file: Path,
) -> None:
    """`verify-tests snapshot`: hash the suite, have the approver sign it, store it (session or file)."""
    suite_hash = TestIntegrityGuard.compute_suite_hash(test_dir)
    file_map = TestIntegrityGuard.get_test_files_map(test_dir)
    print_approval_request(baseline_request(test_dir_id, suite_hash, file_map))
    try:
        signature = sign_baseline(wiring.make_approver(), test_dir_id, suite_hash, file_map)
    except (ApproverUnavailableError, OSError, ValueError) as err:
        detail = getattr(err, "message", str(err))
        console.print(
            f"[red]❌ Không ký được Baseline ({detail}). Không ghi gì; Baseline đang có giữ nguyên. "
            "Cần người duyệt gõ passphrase trên console; chưa có khoá thì chạy `luna approver keygen` "
            "rồi `luna approver register`.[/red]",
            highlight=False,
        )
        raise typer.Exit(code=1) from None
    fingerprint = signature.payload.key_fingerprint
    signature_data = signature.model_dump(mode="json")
    if target_storage and target_session:
        target_session.artifacts["baseline_test_dir"] = test_dir_id
        target_session.artifacts["baseline_test_suite_hash"] = suite_hash
        target_session.artifacts["baseline_test_files_map"] = file_map
        target_session.artifacts["baseline_test_signature"] = signature_data
        target_session.log_action(
            "TestIntegrityCLI",
            "TEST_INTEGRITY_SNAPSHOT_SIGNED",
            {"test_dir": test_dir_id, "suite_hash": suite_hash, "file_count": len(file_map), "key_fingerprint": fingerprint},
        )
        saved_path = target_storage.save(target_session)
        console.print(
            f"[green]🔒 Đã ký baseline SHA-256 ({len(file_map)} file test) vào phiên {target_session.session_id}:[/green] [bold]{suite_hash}[/bold]\n"
            f"[dim]   Key_Fingerprint: {fingerprint} | File phiên: {saved_path}[/dim]"
        )
        return
    baseline_payload = {
        "test_dir": test_dir_id,
        "suite_hash": suite_hash,
        "files_map": file_map,
        "signature": signature_data,
        "audit": {"key_fingerprint": fingerprint, "signed_at": signature.payload.issued_at},
    }
    atomic_write_text(baseline_file, json.dumps(baseline_payload, indent=2, ensure_ascii=False))
    console.print(
        f"[green]🔒 Đã ký baseline SHA-256 ({len(file_map)} file test):[/green] [bold]{suite_hash}[/bold]\n"
        f"[dim]   Key_Fingerprint: {fingerprint} | Lưu tại: {baseline_file.resolve()}[/dim]"
    )


def _load_stored_baseline(
    target_session: SessionState | None, baseline_file: Path, test_dir_id: str
) -> dict[str, Any] | None:
    """Reads the stored baseline from the session artifacts, or from `baseline_file` without a session."""
    if target_session:
        if not target_session.artifacts.get("baseline_test_suite_hash"):
            return None
        return {
            "test_dir": target_session.artifacts.get("baseline_test_dir", test_dir_id),
            "suite_hash": target_session.artifacts.get("baseline_test_suite_hash"),
            "files_map": target_session.artifacts.get("baseline_test_files_map") or {},
            "signature": target_session.artifacts.get("baseline_test_signature"),
        }
    if not baseline_file.is_file():
        return None
    try:
        return json.loads(baseline_file.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as err:
        console.print(f"[red]❌ Không đọc được file baseline {baseline_file}: {err}[/red]")
        raise typer.Exit(code=1) from None


def _reject_baseline(check, target_storage: SessionStorage | None, target_session: SessionState | None) -> NoReturn:
    """Records a failed Test_Integrity_Gate for an unsigned or altered baseline, prints why, and exits 1."""
    if target_storage and target_session:
        record_gate_result(
            target_session,
            "Test_Integrity_Gate",
            {"passed": False, "baseline_status": check.status, "denial_reason": check.denial_reason},
            verdict="FAIL",
            sink=functools.partial(target_storage.append_event, target_session.session_id),
        )
        target_session.log_action(
            "TestIntegrityCLI", "TEST_INTEGRITY_BASELINE_REJECTED", {"status": check.status, "reason": check.denial_reason}
        )
        target_storage.save(target_session)
    if check.status == APPROVER_KEY_NOT_REGISTERED:
        console.print(
            f"[bold red]🛑 {APPROVER_KEY_NOT_REGISTERED}: không có khoá công khai đã đăng ký khớp chữ ký Baseline "
            f"({check.denial_reason}). Không kiểm được nên không có PASS. Kiểm luna-approvers.json.[/bold red]"
        )
    else:
        console.print(
            f"[bold red]🛑 {TAMPERED_BASELINE}: Baseline thiếu chữ ký, chữ ký sai hoặc nội dung đã bị sửa "
            f"({check.denial_reason}).[/bold red]"
        )
    raise typer.Exit(code=1)


def _record_integrity_verdict(result, check, target_storage: SessionStorage, target_session: SessionState) -> None:
    """Records the Test_Integrity_Gate result of a `verify` run in the session and saves it."""
    record_gate_result(
        target_session,
        "Test_Integrity_Gate",
        {
            "passed": result.is_valid,
            "expected_hash": result.expected_hash,
            "actual_hash": result.actual_hash,
            "tampered_files": result.tampered_files,
            "key_fingerprint": check.key_fingerprint,
        },
        verdict="PASS" if result.is_valid else "FAIL",
        sink=functools.partial(target_storage.append_event, target_session.session_id),
    )
    target_session.log_action(
        "TestIntegrityCLI",
        "TEST_INTEGRITY_VERIFIED",
        {"passed": result.is_valid, "actual_hash": result.actual_hash, "key_fingerprint": check.key_fingerprint},
    )
    target_storage.save(target_session)


def _print_live_defects(report) -> None:
    """`test-live`: table of the scenarios that failed or broke the server."""
    if report.failed_count > 0:
        console.print("\n[bold red]⚠️ DANH SÁCH CÁC ĐÒN TẤN CÔNG ĐÃ HẠ GỤC HOẶC GÂY LỖI SERVER:[/bold red]")
        defect_table = Table()
        defect_table.add_column("Persona", style="magenta")
        defect_table.add_column("Severity", style="bold")
        defect_table.add_column("Method / Path", style="cyan")
        defect_table.add_column("Status", justify="center")
        defect_table.add_column("Lý Do Thất Bại & Khuyến Nghị", style="white")

        for r in report.scenarios_results:
            if not r.passed:
                sev_col = "red" if r.failure_severity in (AttackRiskSeverity.CRITICAL_EXPLOIT, AttackRiskSeverity.REPUTATION_DISASTER) else "yellow"
                defect_table.add_row(
                    r.persona.value,
                    f"[{sev_col}]{r.failure_severity.value}[/{sev_col}]",
                    f"{r.method} {r.path}",
                    str(r.response_status),
                    r.failure_reason,
                )
        console.print(defect_table)


@app.command("test-live")
def test_live_command(  # noqa: PLR0915  # listed in complexity-baseline.json
    entrypoint: str = typer.Argument(..., help="File script Python hoặc module server (ví dụ: 'server.py' hoặc 'main:app')"),
    port: int | None = typer.Option(None, "--port", "-p", help="Cổng TCP chạy server (nếu để trống, PortManager tự cấp phát cổng ngẫu nhiên khả dụng)"),
    timeout: float = typer.Option(5.0, "--timeout", "-t", help="Timeout (giây) tối đa cho mỗi HTTP request thử nghiệm"),
    threshold: float = typer.Option(3.5, "--threshold", help="Ngưỡng điểm Robustness tối thiểu để PASS gate"),
    sandbox: str = typer.Option("local", "--sandbox", help="Chế độ sandbox thực thi: 'local' (env allowlist + kill tree) hoặc 'docker' (container cô lập, fail-closed)"),
    session_id: str | None = typer.Option(
        None,
        "--session-id",
        help="Gắn báo cáo Live Execution vào phiên đã có (fail-closed nếu phiên chưa tồn tại)",
    ),
    save_report: Path | None = typer.Option(None, "--save-report", "-s", help="Đường dẫn lưu file markdown báo cáo nghiệm thu"),
) -> None:
    """Khởi chạy Live Service Sandbox, quét OpenAPI, tập kích bằng Business QA & Red Team Hacker."""
    print_banner()
    target_storage: SessionStorage | None = None
    target_session: SessionState | None = None
    if session_id:
        target_storage, target_session = _load_existing_session_or_exit(session_id)

    console.print(f"[bold cyan]🚀 Đang khởi động môi trường Live Execution Sandbox ({sandbox}) cho mục tiêu: [bold white]{entrypoint}[/bold white]...[/bold cyan]")

    config = ServiceConfig(
        entrypoint=entrypoint,
        port=port,
        startup_timeout_seconds=10.0,
    )
    runner = ServiceRunner(config, sandbox_mode=sandbox)

    try:
        with console.status("[bold magenta]⏳ Đang khởi động tiến trình server và kiểm tra TCP socket...[/bold magenta]"):
            instance = runner.start()
        dropped_env = list(getattr(runner, "dropped_env_names", []) or [])
        if dropped_env:
            console.print(
                f"[yellow]⚠️ Sandbox đã loại {len(dropped_env)} biến môi trường nhạy cảm khỏi tiến trình con: "
                f"{', '.join(dropped_env)} (không in giá trị).[/yellow]"
            )

        console.print(f"[bold green]✅ Server đã trực chiến thành công![/bold green] (PID: {instance.pid}, URL: [bold underline cyan]{instance.base_url}[/bold underline cyan], Khởi động trong: {instance.startup_time_seconds}s)")

        # 1. Endpoint Discovery
        with console.status("[bold cyan]🔍 Đang khám phá bề mặt API (OpenAPI Schema & Code Introspection)...[/bold cyan]"):
            endpoints = OpenAPIScanner.fetch_live_openapi(instance.base_url)
            if not endpoints and Path(entrypoint).is_file():
                endpoints = OpenAPIScanner.inspect_python_routes(Path(entrypoint))

            if not endpoints:
                # Fallback to root endpoint
                endpoints = [APIEndpointSpec(method="GET", path="/", summary="Default root healthcheck")]

        console.print(f"  • Đã phát hiện [bold yellow]{len(endpoints)}[/bold yellow] API endpoints cần thẩm định chiến thuật.")

        # 2. Dual Adversarial Agents generate scenarios
        console.print("\n[bold magenta]⚔️ Triệu hồi Dual Adversarial Agents:[/bold magenta]")
        qa_agent = BusinessQAAgent()
        hacker_agent = RedTeamHackerAgent()

        qa_scenarios = qa_agent.generate_scenarios_sync(endpoints)
        console.print(f"  • [cyan]{qa_agent.name}[/cyan] ({qa_agent.role}): Sinh ra [bold]{len(qa_scenarios)}[/bold] ca thử nghiệm công thái học & nghiệp vụ (Việt hóa, dấu phẩy/chấm tiền tệ, double-click).")

        hacker_scenarios = hacker_agent.generate_scenarios_sync(endpoints)
        console.print(f"  • [red]{hacker_agent.name}[/red] ({hacker_agent.role}): Sinh ra [bold]{len(hacker_scenarios)}[/bold] đòn tấn công xâm nhập (Mass Assignment, IDOR, SQLi injection).")

        all_scenarios = qa_scenarios + hacker_scenarios

        # 3. Live Dispatching
        console.print(f"\n[bold yellow]⚡ Bắt đầu bắn đạn thật ({len(all_scenarios)} requests) vào live service...[/bold yellow]")
        dispatcher = LiveHTTPDispatcher(timeout_seconds=timeout)
        dlp = ZeroTrustDLP()
        safe_logs = [dlp.sanitize(line).clean_text for line in runner.server_logs]
        report = dispatcher.dispatch_suite(
            base_url=instance.base_url,
            scenarios=all_scenarios,
            target_name=entrypoint,
            server_logs=safe_logs,
            threshold=threshold,
        )

        # 4. Display Results
        console.print("\n🔍 [bold]BÁO CÁO NGHIỆM THU THỰC CHIẾN (LIVE ADVERSARIAL QA & RED TEAM REPORT)[/bold]")
        score_color = "green" if report.overall_score >= 4.0 else ("yellow" if report.overall_score >= 3.0 else "red")
        console.print(f"  • Điểm Bền Vững Thực Chiến: [{score_color}][bold]{report.overall_score:.2f} / 5.00[/bold][/{score_color}] (Ngưỡng PASS: {threshold})")
        verdict_color = "green" if report.verdict == "PASS" else ("yellow" if report.verdict == "WARN" else "red")
        console.print(f"  • Kết Luận Gate: [{verdict_color}][bold]{report.verdict}[/bold][/{verdict_color}]")
        console.print(f"  • Tóm tắt: {report.summary}")

        # Metrics Table
        table = Table(title="📊 THỐNG KÊ KẾT QUẢ THỬ NGHIỆM ĐẠN THẬT")
        table.add_column("Chỉ Số", style="bold")
        table.add_column("Số Lượng", justify="right")
        table.add_column("Mức Độ Đe Dọa")

        table.add_row("Tổng số ca thử nghiệm", str(report.total_scenarios), "[cyan]INFO[/cyan]")
        table.add_row("Ca an toàn (Passed)", str(report.passed_count), "[green]SAFE[/green]")
        table.add_row("Ca lỗi phát hiện (Failed)", str(report.failed_count), "[yellow]WARNING[/yellow]" if report.failed_count > 0 else "[green]SAFE[/green]")
        table.add_row("🚨 Lỗ hổng Hacker Khai Thác", str(report.critical_exploits), "[red]CRITICAL[/red]" if report.critical_exploits > 0 else "[green]CLEAN[/green]")
        table.add_row("🚨 Thảm họa Mất Uy Tín / Tiền tệ", str(report.reputation_disasters), "[bold red]DISASTER[/bold red]" if report.reputation_disasters > 0 else "[green]CLEAN[/green]")
        table.add_row("💥 Lỗi Sập Server Unhandled 500", str(report.unhandled_500_errors), "[red]CRITICAL[/red]" if report.unhandled_500_errors > 0 else "[green]CLEAN[/green]")
        table.add_row("🌐 Lỗi Kết Nối / Timeout Mạng", str(report.network_errors), "[red]ERROR[/red]" if report.network_errors > 0 else "[green]CLEAN[/green]")
        console.print(table)

        _print_live_defects(report)

        if target_storage and target_session:
            target_session.artifacts["live_execution_report"] = _dlp_sanitize_data(report.model_dump(), dlp)
            record_gate_result(
                target_session,
                "Live_Execution_Gate",
                {
                    "score": report.overall_score,
                    "threshold": threshold,
                    "target": entrypoint,
                    "unhandled_500_errors": report.unhandled_500_errors,
                    "network_errors": report.network_errors,
                },
                verdict=report.verdict,
                score=report.overall_score,
                threshold=threshold,
                sink=functools.partial(target_storage.append_event, target_session.session_id),
            )
            target_session.log_action(
                "LiveExecutionCLI",
                "LIVE_EXECUTION_REPORT_ATTACHED",
                {"target": entrypoint, "score": report.overall_score, "verdict": report.verdict},
            )
            saved_path = target_storage.save(target_session)
            console.print(f"[green]📎 Đã đính kèm live_execution_report vào phiên {target_session.session_id} ({saved_path})[/green]")

        if save_report:
            save_report.parent.mkdir(parents=True, exist_ok=True)
            save_report.write_text(report.to_markdown(), encoding="utf-8")
            console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{save_report.resolve()}[/bold][/green]")

        if report.verdict == "FAIL":
            raise typer.Exit(code=1)

    except Exception as exc:
        if isinstance(exc, typer.Exit):
            raise
        console.print(f"\n[bold red]❌ Quá trình Live Testing gặp lỗi sự cố:[/bold red] {exc}")
        raise typer.Exit(code=1) from exc
    finally:
        runner.stop()
        console.print("[dim]🛑 Đã tắt sạch tiến trình live service trong sandbox an toàn.[/dim]")


@app.command("harvest-golden")
def harvest_golden_command(
    min_score: float = typer.Option(3.8, "--min-score", "-m", help="Ngưỡng điểm chất lượng tối thiểu để coi là Golden Sample"),
    output_dir: Path = typer.Option(Path(".luna/golden_dataset"), "--output", "-o", help="Thư mục lưu trữ các mẫu dữ liệu vàng"),
) -> None:
    """Tự động thu hoạch các phiên chạy đạt Quality Gate (PASS) thành bộ dữ liệu vàng SFT (Phase 5)."""
    print_banner()
    console.print("[bold cyan]🌾 Đang quét kho phiên làm việc (.luna/sessions) để thu hoạch Golden Trajectories...[/bold cyan]")

    harvester = GoldenDataHarvester(output_dir=output_dir, min_quality_score=min_score)
    new_samples = harvester.harvest_all()
    stats = harvester.get_stats()

    console.print(f"✨ Thu hoạch thành công [bold green]{len(new_samples)}[/bold green] mẫu dữ liệu vàng mới!")
    console.print(f"📦 Tổng số mẫu tích lũy hiện có trong kho: [bold white]{stats['total_samples']}[/bold white] (Điểm trung bình: [bold yellow]{stats['average_quality_score']}/5.0[/bold yellow])")

    if stats["task_distribution"]:
        table = Table(title="📊 PHÂN BỔ DỮ LIỆU VÀNG THEO TÁC VỤ (SFT DISTRIBUTION)")
        table.add_column("Loại Tác Vụ (Task Type)", style="cyan")
        table.add_column("Số Lượng Mẫu", justify="right", style="green")
        for task_type, count in stats["task_distribution"].items():
            table.add_row(task_type, str(count))
        console.print(table)
    else:
        console.print("[yellow]Chưa có phiên chạy nào đạt đủ chuẩn chất lượng để thu hoạch. Hãy chạy thêm các pipeline đạt PASS.[/yellow]")


@app.command("export-dataset")
def export_dataset_command(
    format_type: str = typer.Option("chatml", "--format", "-f", help="Định dạng dữ liệu huấn luyện: 'chatml' (Unsloth/TRL/Axolotl) hoặc 'alpaca'"),
    target_dir: Path = typer.Option(Path("datasets/golden"), "--target", "-t", help="Thư mục xuất file dataset và script train"),
    eval_ratio: float = typer.Option(0.1, "--eval-ratio", "-r", help="Tỷ lệ chia tập kiểm thử (Validation split)"),
) -> None:
    """Đóng gói dữ liệu vàng thành file JSONL (train/eval) và tự động tạo script Fine-Tuning 1-click (Phase 5)."""
    print_banner()
    console.print(f"[bold cyan]📦 Đang đóng gói tập dữ liệu huấn luyện SFT (Format: [bold white]{format_type.upper()}[/bold white])...[/bold cyan]")

    harvester = GoldenDataHarvester()
    samples = harvester.get_all_samples()

    if not samples:
        console.print("[yellow]⚠️ Kho dữ liệu vàng trống! Đang thử thu hoạch tự động từ các session hiện có...[/yellow]")
        samples = harvester.harvest_all()

    if not samples:
        console.print("[red]❌ Chưa có dữ liệu vàng nào để xuất. Hãy hoàn thành ít nhất một phiên chạy Quality Gate PASS.[/red]")
        raise typer.Exit(code=1)

    exporter = DatasetExporter(target_dir=target_dir)
    manifest = exporter.export_sft(samples, format_type=format_type, eval_split_ratio=eval_ratio)

    console.print(f"[bold green]✅ Xuất tập dữ liệu thành công tại: [bold underline white]{target_dir.resolve()}[/bold underline white][/bold green]")
    console.print(f"  • Tập Train: [bold cyan]{manifest.train_count}[/bold cyan] samples (`train.jsonl`)")
    console.print(f"  • Tập Eval: [bold magenta]{manifest.eval_count}[/bold magenta] samples (`eval.jsonl`)")
    console.print(f"  • Điểm chất lượng trung bình: [bold yellow]{manifest.average_quality_score}/5.0[/bold yellow]")
    console.print(f"  • Script huấn luyện 1-click: [bold green]{target_dir / 'train_lora.py'}[/bold green]")
    console.print("\n[dim]💡 Bạn có thể chạy ngay lệnh sau để fine-tune model cá nhân:\n   python datasets/golden/train_lora.py[/dim]")


@app.command("benchmark")
def benchmark_model_command(
    provider: str = typer.Option("gemini", "--provider", "-p", help="Nhà cung cấp model: 'gemini', 'openai', 'vllm', 'ollama', 'deepseek' hoặc 'antigravity'"),
    model: str = typer.Option("gemini-4-hydrogen", "--model", "-m", help="Tên model cần đánh giá (mặc định: gemini-4-hydrogen)"),
    base_url: str | None = typer.Option(None, "--base-url", "-u", help="URL máy chủ local (ví dụ: 'http://localhost:8000/v1' cho vLLM)"),
    save_report: Path | None = typer.Option(None, "--save-report", "-s", help="Đường dẫn lưu file markdown báo cáo"),
) -> None:
    """Đánh giá đối chứng model (Fine-Tuned hoặc Frontier) trực tiếp với bộ 90 nỗi đau (Phase 5)."""
    print_banner()
    console.print(f"[bold cyan]🎯 Đang khởi động bộ kiểm chuẩn đối chứng 90-Pain cho model: [bold white]{model}[/bold white] ({provider})...[/bold cyan]")

    from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider

    llm: BaseLLMProvider
    if provider in ("openai", "vllm", "ollama", "deepseek"):
        target_url = base_url or ("http://localhost:8000/v1" if provider == "vllm" else "http://localhost:11434/v1")
        llm = OpenAICompatibleProvider(api_key=reveal(settings_context.current().openai_api_key) or "dummy", model=model, base_url=target_url)
    elif provider == "antigravity":
        llm = AntigravityNativeProvider(allow_demo_fallback=False)
    else:
        api_key = reveal(settings_context.current().gemini_api_key).strip()
        if not api_key:
            console.print(
                "[bold red]❌ Fail-Closed: GEMINI_API_KEY chưa được cấu hình.[/bold red]\n"
                "  Benchmark từ chối tự chuyển sang câu trả lời dựng sẵn. Hãy cấu hình GEMINI_API_KEY hoặc dùng `-p ollama/vllm`."
            )
            raise typer.Exit(code=1)
        llm = GeminiProvider(api_key=api_key, model=model)

    runner = PainBenchmarkRunner()

    with console.status("[bold magenta]⏳ Đang chạy các ca kiểm chuẩn đối chứng áp lực cao...[/bold magenta]"):
        report = runner.run_benchmark_sync(llm)

    console.print("\n🔍 [bold]BÁO CÁO KẾT QUẢ ĐỐI CHỨNG (90-PAIN BENCHMARK REPORT)[/bold]")
    pass_col = "green" if report.pass_rate_percent >= 80.0 else ("yellow" if report.pass_rate_percent >= 50.0 else "red")
    console.print(f"  • Tỷ Lệ Đạt (Pass Rate): [{pass_col}][bold]{report.pass_rate_percent:.1f}%[/bold][/{pass_col}] ({report.passed_cases}/{report.total_cases})")
    console.print(f"  • Độ Trễ Trung Bình: [bold cyan]{report.average_latency_ms:.1f}ms[/bold cyan]")
    console.print(f"  • Kết Luận Sẵn Sàng: [{pass_col}][bold]{report.verdict}[/bold][/{pass_col}]")
    console.print(f"  • Nhận xét: {report.summary}")

    table = Table(title="📋 KẾT QUẢ TỪNG MÃ NỖI ĐAU ĐÃ ĐƯỢC ĐỐI CHIẾU")
    table.add_column("Mã Lỗi", style="yellow")
    table.add_column("Tiêu Đề", style="white")
    table.add_column("Kết Quả", justify="center")
    table.add_column("Độ Trễ", justify="right")
    table.add_column("Lý Do / Bằng Chứng", style="dim")

    for r in report.results:
        badge = "[green]✅ PASS[/green]" if r.passed else "[red]❌ FAIL[/red]"
        table.add_row(
            r.pain_code,
            r.title,
            badge,
            f"{r.latency_ms:.1f}ms",
            r.reason,
        )
    console.print(table)

    if save_report:
        save_report.parent.mkdir(parents=True, exist_ok=True)
        save_report.write_text(report.to_markdown(), encoding="utf-8")
        console.print(f"\n[green]💾 Đã lưu artifact báo cáo tại: [bold]{save_report.resolve()}[/bold][/green]")

    if report.verdict == "FAILED":
        raise typer.Exit(code=1)


# Wave A catch point: LunaError escaping any command prints its code and exits 1 (6.5, 11.6).
wrap_luna_errors(app)


if __name__ == "__main__":
    app()
