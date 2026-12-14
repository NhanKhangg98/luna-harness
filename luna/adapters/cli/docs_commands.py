"""Typer CLI sub-application for Doc-Sync (`luna docs check | sync | manifest`).

Adapter layer (CR-001 / DS-05):
- Wraps headless `luna.core.docsync` in `WatchdogTimer(300s)` with OS subprocess kill switch.
- Publishes `GateEvaluatedEvent` on `EventBus`.
- Strict CI exit codes: 0 = clean, 1 = drift, 2 = config/security/timeout error.
- Zero stdout pollution when `--json` is passed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import typer
from pydantic import BaseModel
from rich.table import Table

from luna.adapters.cli.console import console, console_event_listener
from luna.adapters.cli.json_output import emit_model
from luna.adapters.cli.output_models import (
    DocsCheckOutput,
    DocsErrorOutput,
    DocsManifestOutput,
    DocsSyncOutput,
)
from luna.core.docsync import (
    DEFAULT_MANIFEST_PATH,
    DocSyncError,
    extract_facts,
    run_check,
    run_sync,
    write_manifest,
)
from luna.core.errors import LunaError
from luna.core.events import EventBus, GateEvaluatedEvent
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.watchdog import WatchdogTimer

_dlp = ZeroTrustDLP()

docs_app = typer.Typer(
    help="📄 Doc-Sync: Kiểm chứng docs-vs-code tất định & xuất manifest công khai (CR-001).",
    add_completion=False,
)


def _worker_check(
    workspace_str: str,
    files: list[str] | None,
    manifest_path: str,
    check_manifest: bool,
) -> tuple[str, Any]:
    try:
        outcome = run_check(
            Path(workspace_str),
            files,
            manifest_path=manifest_path,
            check_manifest=check_manifest,
        )
        return ("ok", outcome.model_dump())
    except DocSyncError as err:
        return ("err", {"kind": err.kind, "detail": err.detail})


def _worker_sync(
    workspace_str: str,
    files: list[str] | None,
    write: bool,
    manifest_out: str,
) -> tuple[str, Any]:
    try:
        outcome = run_sync(
            Path(workspace_str),
            files,
            write=write,
            manifest_out=manifest_out,
        )
        return ("ok", outcome.model_dump())
    except DocSyncError as err:
        return ("err", {"kind": err.kind, "detail": err.detail})


def _worker_manifest(workspace_str: str, out_rel: str) -> tuple[str, Any]:
    try:
        root = Path(workspace_str)
        facts = extract_facts(root)
        manifest, target = write_manifest(root, facts, out_rel)
        return ("ok", {"manifest": manifest.model_dump(), "output": str(target.relative_to(root.resolve()))})
    except DocSyncError as err:
        return ("err", {"kind": err.kind, "detail": err.detail})


def _emit_gate_event(
    *,
    gate_name: str,
    passed: bool,
    summary: str,
    evidence: dict[str, Any],
    json_output: bool,
) -> None:
    bus = EventBus()
    if not json_output:
        bus.subscribe(console_event_listener)
    bus.publish_sync(
        GateEvaluatedEvent(
            session_id="docsync-cli",
            gate_name=gate_name,
            passed=passed,
            score=5.0 if passed else 0.0,
            threshold=5.0,
            summary=summary,
            evidence=evidence,
        )
    )


def _emit(model: BaseModel) -> None:
    # One line, no DLP pass: hashes and file names only, printed exactly as before (29.2).
    emit_model(model, indent=None, dlp=False)


def _print_error(kind: str, detail: str, *, json_output: bool) -> None:
    safe_detail = _dlp.sanitize(detail).clean_text
    if json_output:
        _emit(DocsErrorOutput(status="error", error_kind=kind, detail=safe_detail, drifts=[]))
    else:
        console.print(f"[bold red]🛑 Lỗi Doc-Sync [{kind}]:[/bold red] {safe_detail}")


def _print_drifts_table(drifts: list[dict[str, Any]]) -> None:
    table = Table(title="📄 Doc-Sync Drift Report", show_lines=True)
    table.add_column("File", style="cyan")
    table.add_column("Line", justify="right", style="magenta")
    table.add_column("Marker", style="yellow")
    table.add_column("Kind", style="red")
    table.add_column("Expected vs Actual")
    for item in drifts:
        exp = str(item.get("expected", ""))[:120]
        act = str(item.get("actual", ""))[:120]
        table.add_row(
            str(item.get("file", "")),
            str(item.get("line", "")),
            str(item.get("marker_id", "")),
            str(item.get("kind", "")),
            f"expected: {exp}\nactual:   {act}",
        )
    console.print(table)


@docs_app.command("check")
def docs_check_command(
    workspace: Path = typer.Option(
        Path("."),
        "--workspace",
        "-w",
        help="Thư mục gốc workspace (mặc định: thư mục hiện tại).",
    ),
    file: list[str] | None = typer.Option(
        None,
        "--file",
        "-f",
        help="Chỉ định danh sách file docs cần kiểm tra (lặp lại flag cho nhiều file).",
    ),
    manifest_path: str = typer.Option(
        DEFAULT_MANIFEST_PATH,
        "--manifest",
        help="Đường dẫn tương đối của manifest cần kiểm tra độ tươi.",
    ),
    no_manifest: bool = typer.Option(
        False,
        "--no-manifest",
        help="Bỏ qua kiểm tra tệp manifest (chỉ kiểm tra vùng marker trong docs).",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Xuất kết quả JSON thuần (zero stdout pollution cho CI/Agent).",
    ),
    timeout: float = typer.Option(
        300.0,
        "--timeout",
        help="Ngưỡng WatchdogTimer (giây, mặc định: 300.0, fail-closed nếu <= 0).",
    ),
) -> None:
    """Kiểm tra docs-vs-code ở chế độ chỉ đọc. Exit: 0 sạch, 1 có drift, 2 lỗi cấu hình."""
    try:
        watchdog = WatchdogTimer(default_timeout_seconds=timeout)
        tag, payload = watchdog.run_sync_in_subprocess(
            _worker_check,
            str(workspace),
            file,
            manifest_path,
            not no_manifest,
            task_name="luna docs check",
            timeout_seconds=timeout,
        )
    except (LunaError, ValueError, RuntimeError) as err:
        _print_error("watchdog_or_runtime", str(err), json_output=json_output)
        raise typer.Exit(code=2) from None

    if tag == "err":
        _print_error(payload["kind"], payload["detail"], json_output=json_output)
        raise typer.Exit(code=2)

    passed = payload["status"] == "clean"
    _emit_gate_event(
        gate_name="DocSync_Check_Gate",
        passed=passed,
        summary=f"status={payload['status']} drifts={len(payload['drifts'])}",
        evidence={"facts_hash": payload["facts_hash"], "drift_count": len(payload["drifts"])},
        json_output=json_output,
    )

    if json_output:
        _emit(DocsCheckOutput.model_validate(payload))
    else:
        for warn in payload.get("warnings", []):
            console.print(f"[yellow]⚠️  {warn}[/yellow]")
        if passed:
            console.print(
                f"[bold green]✅ Docs & Manifest đồng bộ (facts_hash={payload['facts_hash'][:12]}).[/bold green]"
            )
        else:
            _print_drifts_table(payload["drifts"])
            console.print("[bold red]❌ Phát hiện drift. Chạy `python -m luna.cli docs sync --write` để đồng bộ.[/bold red]")

    raise typer.Exit(code=0 if passed else 1)


@docs_app.command("sync")
def docs_sync_command(
    write: bool = typer.Option(
        False,
        "--write",
        help="Ghi thật vào vùng marker LUNA:SYNC và xuất manifest (mặc định: dry-run chỉ đọc).",
    ),
    workspace: Path = typer.Option(
        Path("."),
        "--workspace",
        "-w",
        help="Thư mục gốc workspace.",
    ),
    file: list[str] | None = typer.Option(
        None,
        "--file",
        "-f",
        help="Chỉ định danh sách file docs cần đồng bộ (chặn --write với file rule AGENTS.md/SKILL.md).",
    ),
    manifest_out: str = typer.Option(
        DEFAULT_MANIFEST_PATH,
        "--manifest-out",
        help="Đường dẫn tương đối xuất manifest JSON.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Xuất kết quả JSON thuần.",
    ),
    timeout: float = typer.Option(
        300.0,
        "--timeout",
        help="Ngưỡng WatchdogTimer (giây, mặc định: 300.0).",
    ),
) -> None:
    """Đồng bộ vùng marker LUNA:SYNC + manifest (mặc định dry-run). Exit: 0 sạch, 1 còn drift, 2 lỗi."""
    try:
        watchdog = WatchdogTimer(default_timeout_seconds=timeout)
        tag, payload = watchdog.run_sync_in_subprocess(
            _worker_sync,
            str(workspace),
            file,
            write,
            manifest_out,
            task_name="luna docs sync",
            timeout_seconds=timeout,
        )
    except (LunaError, ValueError, RuntimeError) as err:
        _print_error("watchdog_or_runtime", str(err), json_output=json_output)
        raise typer.Exit(code=2) from None

    if tag == "err":
        _print_error(payload["kind"], payload["detail"], json_output=json_output)
        raise typer.Exit(code=2)

    passed = payload["status"] == "clean"
    _emit_gate_event(
        gate_name="DocSync_Sync_Gate",
        passed=passed,
        summary=f"dry_run={payload['dry_run']} changed={len(payload['changed_files'])} status={payload['status']}",
        evidence={"facts_hash": payload["facts_hash"], "changed_files": payload["changed_files"]},
        json_output=json_output,
    )

    if json_output:
        _emit(DocsSyncOutput.model_validate(payload))
    else:
        mode = "DRY-RUN" if payload["dry_run"] else "WRITE"
        console.print(
            f"[bold cyan]📄 Doc-Sync ({mode})[/bold cyan] · facts_hash={payload['facts_hash'][:12]}"
        )
        if payload["changed_files"]:
            verb = "Sẽ cập nhật" if payload["dry_run"] else "Đã cập nhật"
            console.print(f"  {verb}: {', '.join(payload['changed_files'])}")
        if payload["manifest_changed"]:
            verb = "Sẽ xuất" if payload["dry_run"] else "Đã xuất"
            console.print(f"  {verb} manifest: {payload['manifest_path']}")
        if passed:
            console.print("[bold green]✅ Trạng thái sau đồng bộ: CLEAN.[/bold green]")
        else:
            _print_drifts_table(payload["drifts"])

    raise typer.Exit(code=0 if passed else 1)


@docs_app.command("manifest")
def docs_manifest_command(
    out: str = typer.Option(
        DEFAULT_MANIFEST_PATH,
        "--out",
        "-o",
        help="Đường dẫn tương đối xuất manifest công khai (khóa trong workspace_root).",
    ),
    workspace: Path = typer.Option(
        Path("."),
        "--workspace",
        "-w",
        help="Thư mục gốc workspace.",
    ),
    json_output: bool = typer.Option(
        False,
        "--json",
        help="Xuất kết quả JSON thuần.",
    ),
    timeout: float = typer.Option(
        300.0,
        "--timeout",
        help="Ngưỡng WatchdogTimer (giây, mặc định: 300.0).",
    ),
) -> None:
    """Xuất tệp manifest công khai `docs/luna-manifest.json` (atomic + DLP guard). Exit: 0 / 2."""
    try:
        watchdog = WatchdogTimer(default_timeout_seconds=timeout)
        tag, payload = watchdog.run_sync_in_subprocess(
            _worker_manifest,
            str(workspace),
            out,
            task_name="luna docs manifest",
            timeout_seconds=timeout,
        )
    except (LunaError, ValueError, RuntimeError) as err:
        _print_error("watchdog_or_runtime", str(err), json_output=json_output)
        raise typer.Exit(code=2) from None

    if tag == "err":
        _print_error(payload["kind"], payload["detail"], json_output=json_output)
        raise typer.Exit(code=2)

    if json_output:
        _emit(DocsManifestOutput.model_validate({"status": "ok", **payload}))
    else:
        h = payload["manifest"]["facts_hash"][:12]
        console.print(f"[bold green]✅ Đã xuất manifest:[/bold green] {payload['output']} (facts_hash={h})")

    raise typer.Exit(code=0)
