"""Typer CLI sub-application for Luna Knowledge Base (`luna kb ...`, CR-003).

Adapter layer wrapping headless `luna.core.kb` (`SQLiteKBStore`, `KBWorker`, `build_context_pack`).
All commands support `--json` for CI/Agent consumption with zero stdout pollution.
"""

from __future__ import annotations

import json
from pathlib import Path

import typer
from rich.table import Table

from luna.adapters.cli.console import console
from luna.adapters.cli.settings_context import current as current_settings
from luna.core.kb import (
    KBSearchRequest,
    KBWorker,
    KnowledgeTier,
    ProposalStatus,
    SQLiteKBStore,
    build_context_pack,
)

kb_app = typer.Typer(
    help="🧠 Knowledge Base 4 tầng (System Judgment KB — Worker CRUD, Inbox & Contextual Search, CR-003).",
    add_completion=False,
)


def _resolve_kb_path(workspace: Path) -> Path:
    configured = current_settings().luna_kb_path
    if configured is not None:
        return configured
    return workspace.resolve() / ".luna" / "kb" / "kb.sqlite"


def _emit_json(payload: dict) -> None:
    typer.echo(json.dumps(payload, ensure_ascii=False, indent=2))


@kb_app.command("sync")
def kb_sync_command(
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    bootstrap: bool = typer.Option(False, "--bootstrap", help="Nạp vốn ban đầu từ AGENTS.md + docs/ + .luna/."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Đồng bộ theo lô (Batch Sync) docs/, .luna/plans/, tickets/, AST facts và kiểm tra drift."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            worker = KBWorker(workspace_root=workspace, store=store)
            report = worker.sync(bootstrap=bootstrap)
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ KB Sync thất bại:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "db_path": str(db_path), "report": report.model_dump()})
        return

    console.print(
        f"[bold green]✅ KB Sync hoàn tất[/bold green] ({db_path})\n"
        f"  ADD: {report.added} | UPDATE: {report.updated} | SUPERSEDE: {report.superseded} | "
        f"NOOP: {report.noop} | DRIFTED: {report.drifted} | SKIPPED_UNVERIFIED: {report.skipped_unverified}"
    )
    console.print(
        f"  📥 Proposal đang chờ duyệt: [bold]{report.proposals_pending}[/bold] "
        f"(mới: {report.proposals_created}) — xem bằng `luna kb inbox`, duyệt bằng `luna kb accept <id>`."
    )
    if report.legacy_tier1_staled:
        console.print(
            f"  [yellow]⚠️ {report.legacy_tier1_staled} đơn vị Tier 1 cũ từ AGENTS.md đã chuyển stale và được đề xuất lại.[/yellow]"
        )
    if report.warnings:
        for w in report.warnings:
            console.print(f"  [yellow]⚠️ {w}[/yellow]")


@kb_app.command("search")
def kb_search_command(
    query: str = typer.Argument(..., help="Truy vấn tìm kiếm ngữ cảnh quyết định."),
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    domain: str | None = typer.Option(None, "--domain", help="Lọc theo domain (architecture, governance, ...)."),
    tier: list[int] | None = typer.Option(None, "--tier", help="Lọc theo tầng 1-4 (lặp được nhiều lần)."),
    top_k: int = typer.Option(8, "--top-k", help="Số kết quả tối đa (1..10)."),
    include_stale: bool = typer.Option(False, "--include-stale", help="Bao gồm cả bản ghi đã đánh dấu stale."),
    max_tokens: int = typer.Option(1800, "--max-tokens", help="Ngân sách token tối đa (200..4000)."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Truy vấn Decision Context Pack phân 4 tầng (Contextual BM25 + Authority Precedence)."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            req = KBSearchRequest(
                query=query,
                domain=domain,
                tiers=tier or None,
                top_k=top_k,
                include_stale=include_stale,
                max_tokens=max_tokens,
            )
            pack = build_context_pack(store, req)
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ KB Search thất bại:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "pack": pack.model_dump()})
        return

    table = Table(title=f"🧠 KB Decision Context Pack — '{pack.query}' (~{pack.estimated_tokens} tokens)")
    table.add_column("Tier", justify="center", style="cyan", no_wrap=True)
    table.add_column("Type", style="magenta", no_wrap=True)
    table.add_column("Title", style="bold")
    table.add_column("Score", justify="right", style="green")
    table.add_column("Source", style="dim")

    for h in pack.active_principles + pack.system_reality + pack.inferred_notes:
        table.add_row(f"T{h.tier}", h.doc_type, h.title, f"{h.score:.2f}", h.source_uri)
    for item in pack.external_references.get("items", []):
        table.add_row("T4*", item["doc_type"], item["title"], f"{item['score']:.2f}", item["source_uri"])

    console.print(table)
    if pack.revisit_alerts:
        console.print("[bold yellow]🔔 Revisit Alerts:[/bold yellow]")
        for a in pack.revisit_alerts:
            console.print(f"  • {a['title']}: {a['revisit_when']}")
    if pack.stale_warnings:
        console.print("[bold red]⚠️ Stale Warnings:[/bold red]")
        for w in pack.stale_warnings:
            console.print(f"  • {w['title']} ({w['source_uri']}): {w['warning']}")


@kb_app.command("inbox")
def kb_inbox_command(
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    status: str = typer.Option("pending", "--status", help="Trạng thái: pending | accepted | dismissed."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Xem hộp thư đề xuất nguyên tắc thụ động (kb_inbox) chờ Owner duyệt 1 chạm."""
    db_path = _resolve_kb_path(workspace)
    try:
        st_enum = ProposalStatus(status.strip().lower())
        with SQLiteKBStore(db_path) as store:
            proposals = store.list_proposals(status=st_enum)
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Lỗi đọc KB Inbox:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "count": len(proposals), "proposals": [p.model_dump(mode="json") for p in proposals]})
        return

    table = Table(title=f"📥 KB Inbox ({st_enum.value}: {len(proposals)})")
    table.add_column("ID", style="cyan", no_wrap=True)
    table.add_column("Tier", justify="center")
    table.add_column("Title", style="bold")
    table.add_column("Source", style="dim")
    for p in proposals:
        table.add_row(p.proposal_id, f"T{int(p.proposed_tier)}", p.title, f"{p.source_event}:{p.source_ref}")
    console.print(table)


@kb_app.command("accept")
def kb_accept_command(
    proposal_id: str = typer.Argument(..., help="Mã proposal trong kb_inbox."),
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    tier: int = typer.Option(1, "--tier", help="Tầng mục tiêu (1 hoặc 2)."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Duyệt 1 chạm một proposal trong kb_inbox để nâng thành tri thức human_approved."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            prop, write_res = store.resolve_proposal(
                proposal_id,
                accept=True,
                target_tier=KnowledgeTier(tier),
                actor="human",
            )
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Không thể duyệt proposal:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json(
            {
                "ok": True,
                "proposal": prop.model_dump(mode="json"),
                "write_result": write_res.model_dump(mode="json") if write_res else None,
            }
        )
        return

    uid = write_res.unit.id if write_res else ""
    console.print(f"[bold green]✅ Đã duyệt {proposal_id} → Unit {uid} (Tier {tier}, human_approved).[/bold green]")


@kb_app.command("dismiss")
def kb_dismiss_command(
    proposal_id: str = typer.Argument(..., help="Mã proposal cần bỏ qua."),
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    reason: str = typer.Option("", "--reason", help="Lý do bỏ qua."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Bỏ qua một proposal trong kb_inbox (không hỏi lại bản trùng)."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            prop, _ = store.resolve_proposal(proposal_id, accept=False, actor="human", reason=reason)
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Không thể bỏ qua proposal:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "proposal": prop.model_dump(mode="json")})
        return
    console.print(f"[yellow]🗑️ Đã bỏ qua proposal {proposal_id}.[/yellow]")


@kb_app.command("add-decision")
def kb_add_decision_command(
    title: str = typer.Option(..., "--title", help="Tiêu đề quyết định kiến trúc (ADR)."),
    problem: str = typer.Option(..., "--problem", help="Bài toán cần giải quyết."),
    chosen: str = typer.Option(..., "--chosen", help="Phương án A2 được chọn."),
    rejected: list[str] | None = typer.Option(None, "--rejected", help="Phương án A1 đã loại & lý do (lặp được)."),
    revisit_when: str = typer.Option("", "--revisit-when", help="Điều kiện cần lật lại quyết định."),
    domain: str = typer.Option("architecture", "--domain", help="Miền kiến trúc."),
    content: str = typer.Option("", "--content", help="Mô tả chi tiết bổ sung."),
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Ghi nhận nhanh một quyết định ADR (Tầng 2, human_approved) kèm phương án loại & revisit trigger."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            worker = KBWorker(workspace_root=workspace, store=store)
            res = worker.add_decision(
                title=title,
                problem=problem,
                chosen=chosen,
                rejected_alternatives=rejected or [],
                revisit_when=revisit_when,
                domain=domain,
                content=content,
            )
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Lỗi ghi ADR:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "write_result": res.model_dump(mode="json")})
        return
    console.print(f"[bold green]✅ ADR [{res.decision.value}]: {res.unit.id} — {res.unit.title}[/bold green]")


@kb_app.command("add-ref")
def kb_add_ref_command(
    title: str = typer.Option(..., "--title", help="Tiêu đề tài liệu tham khảo ngoài."),
    content: str = typer.Option(..., "--content", help="Tóm tắt nội dung tham khảo."),
    source: str = typer.Option(..., "--source", help="URL hoặc nguồn trích dẫn."),
    domain: str = typer.Option("external", "--domain", help="Miền chủ đề."),
    problem: str = typer.Option("", "--problem", help="Bài toán liên quan."),
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Nạp tài liệu tham khảo ngoài thị trường vào Tầng 4 (gắn nhãn untrusted_reference)."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            worker = KBWorker(workspace_root=workspace, store=store)
            res = worker.add_external_ref(
                title=title,
                content=content,
                source_uri=source,
                domain=domain,
                problem=problem,
            )
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Lỗi nạp tham khảo ngoài:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "write_result": res.model_dump(mode="json")})
        return
    console.print(f"[bold green]✅ External Ref [{res.decision.value}]: {res.unit.id} (Tier 4)[/bold green]")


@kb_app.command("compact")
def kb_compact_command(
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Nén & dọn dẹp KB: tạo backup snapshot, archive Tier 3 hết hạn, tối ưu FTS5."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            worker = KBWorker(workspace_root=workspace, store=store)
            report = worker.compact()
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Lỗi KB Compact:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "report": report.model_dump()})
        return
    console.print(
        f"[bold green]✅ KB Compact hoàn tất[/bold green]\n"
        f"  Backup: {report.backup_path}\n"
        f"  Archived expired Tier 3: {report.archived_expired_tier3}"
    )


@kb_app.command("status")
def kb_status_command(
    workspace: Path = typer.Option(Path("."), "--workspace", help="Thư mục gốc của workspace."),
    json_out: bool = typer.Option(False, "--json", help="Xuất JSON có cấu trúc cho CI/Agent."),
) -> None:
    """Hiển thị tình trạng sức khỏe & thống kê các tầng tri thức trong KB."""
    db_path = _resolve_kb_path(workspace)
    try:
        with SQLiteKBStore(db_path) as store:
            st = store.status()
    except Exception as exc:  # noqa: BLE001
        if json_out:
            _emit_json({"ok": False, "error": str(exc)})
        else:
            console.print(f"[bold red]❌ Lỗi đọc KB Status:[/bold red] {exc}")
        raise typer.Exit(code=1) from None

    if json_out:
        _emit_json({"ok": True, "status": st.model_dump()})
        return

    console.print(
        f"[bold cyan]🧠 LUNA KB STATUS[/bold cyan] ({st.db_path}, mode={st.journal_mode})\n"
        f"  Active: {st.total_active} {st.by_tier}\n"
        f"  Stale: {st.stale_count} | Superseded: {st.superseded_count} | "
        f"Archived: {st.archived_count} | Inbox Pending: {st.pending_proposals}"
    )
