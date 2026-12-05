"""LUNA-HARNESS MCP Server Wrapper (`stdio` transport via official `mcp` FastMCP SDK).

Design & Security Guarantees:
- T-01: Minimal, focused surface of exactly 7 Governance/Verification tools.
- T-03: Strict `workspace_root` confinement via `WorkspaceGuard` (blocks traversal & symlink escape).
- S-02: Static tool descriptions and DLP-sanitized structured JSON envelopes.
- A-01: Type-1 CR approval is unconditionally blocked over MCP (`HUMAN_APPROVAL_REQUIRED`).
- T-05: Zero stdout pollution — all diagnostics log strictly to stderr.
"""

from __future__ import annotations

import asyncio
import functools
import json
import logging
import sys
from enum import Enum
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from luna.adapters.approval import wiring
from luna.adapters.mcp.security import WorkspaceGuard, mcp_error, mcp_ok, sanitize_for_mcp
from luna.core.errors import HumanApprovalRequiredError, LunaError
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.gates import record_gate_result
from luna.core.kb import KBSearchRequest, SQLiteKBStore, build_context_pack
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLCheckpoint
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.security.test_integrity import (
    BASELINE_OK,
    TestIntegrityGuard,
    baseline_object_id,
    check_baseline_signature,
)
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.core.tasks import TaskExecutionRecord, TaskStatus, TaskTracker
from luna.core.tickets import (
    BugSeverity,
    DoorType,
    TicketManager,
    TicketStorage,
    TicketType,
)
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import IntakeAnalysisResult
from luna.phases.b5_breaker import BreakerReport, SASTScanner
from luna.settings import LunaSettings
from luna.settings_context import current as current_settings

MCP_INSTRUCTIONS = (
    "LUNA-HARNESS deterministic governance and verification control plane. "
    "Use these 8 tools for 6-dimension B0 Intake scoring, session inspection, "
    "PlanTask DAG/evidence tracking, CR/BUG ticket lifecycle, static SAST scanning, "
    "SHA-256 test integrity checks, and read-only 4-Tier System Judgment KB search. "
    "Type-1 CR approval requires a human via CLI; KB writes are forbidden over MCP."
)

# Requirement 4 / D9: one text for the tool description and the denial hint. English because
# the reader is an agent (OD-4). It tells the agent to report and stop, never to run the CLI.
TYPE1_REQUIRED_ROLE = "Owner or Lead"
TYPE1_MCP_GUIDANCE = (
    "Type-1 approval needs a human approver (Owner or Lead). Report the pending checkpoint to the Owner "
    "and stop there. The checkpoint stays in HITL_PENDING until the Owner approves it with their signing key. "
    "Do not run the approval command yourself."
)


def _import_fastmcp() -> Any:
    """Lazily imports FastMCP so core Luna works cleanly without optional `[mcp]` extra."""
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError as exc:
        raise RuntimeError(
            "Fail-Closed: Optional dependency 'mcp' is not installed. "
            'Install it with: pip install "luna-harness[mcp]"'
        ) from exc
    return FastMCP


class LunaMCPService:
    """Headless implementation of Luna's 7 MCP Governance & Verification tools."""

    def __init__(
        self,
        workspace_root: Path | str | None = None,
        *,
        allow_exec: bool = False,
        watchdog_timeout: float = 60.0,
        sessions_dir: Path | None = None,
        tickets_dir: Path | None = None,
        kb_path: Path | None = None,
        settings: LunaSettings | None = None,
    ) -> None:
        self.guard = WorkspaceGuard(workspace_root or Path.cwd())
        # Loaded once here (Requirement 19). A directory counts as configured only when the environment
        # (or the caller) set it; otherwise the workspace default below applies, as in v0.3.0.
        settings = settings or current_settings()
        self.allow_exec = bool(allow_exec)
        self.watchdog = WatchdogTimer(default_timeout_seconds=watchdog_timeout)
        self.dlp = ZeroTrustDLP()
        self.event_bus = EventBus()

        resolved_sessions = sessions_dir or (
            settings.luna_storage_dir
            if "luna_storage_dir" in settings.model_fields_set
            else self.guard.workspace_root / ".luna" / "sessions"
        )
        resolved_tickets = tickets_dir or (
            settings.luna_tickets_dir
            if "luna_tickets_dir" in settings.model_fields_set
            else self.guard.workspace_root / ".luna" / "tickets"
        )
        self.kb_path = (
            self.guard.resolve_path(str(kb_path), must_exist=False)
            if kb_path is not None
            else self.guard.resolve_path(".luna/kb/kb.sqlite", must_exist=False)
        )
        self.session_storage = SessionStorage(storage_dir=resolved_sessions, entry_point="mcp")
        self.ticket_storage = TicketStorage(tickets_dir=resolved_tickets)
        self.ticket_manager = TicketManager(
            storage=self.ticket_storage,
            event_bus=self.event_bus,
            session_storage=self.session_storage,
            dlp=self.dlp,
        )
        self.task_tracker = TaskTracker(
            session_storage=self.session_storage,
            event_bus=self.event_bus,
            dlp=self.dlp,
        )

    def _emit_invocation(self, tool_name: str, session_id: str | None = None, ok: bool = True) -> None:
        ev = BaseEvent(
            session_id=session_id or "mcp-server",
            event_type=EventType.MCP_TOOL_INVOKED,
            payload={"tool": tool_name, "ok": ok},
        )
        self.event_bus.publish_sync(ev)
        if session_id:
            try:
                if self.session_storage.get(session_id) is not None:
                    self.session_storage.append_event(session_id, ev)
            except ValueError:
                pass

    @staticmethod
    def _parse_enum(enum_cls: type[Enum], raw: str, label: str) -> Any:
        cleaned = raw.strip()
        for member in enum_cls:
            if member.value.lower() == cleaned.lower() or member.name.lower() == cleaned.lower():
                return member
        allowed = ", ".join(m.value for m in enum_cls)
        raise ValueError(f"Invalid {label} '{raw}'. Allowed: {allowed}.")

    # ------------------------------------------------------------------
    # Tool 1: luna_evaluate_intake
    # ------------------------------------------------------------------
    def evaluate_intake(
        self,
        payload_json: str,
        *,
        session_id: str | None = None,
        threshold: float = 3.5,
    ) -> str:
        """Deterministically scores a 6-dimension B0 Intake payload and persists the session."""
        try:
            data = json.loads(payload_json)
            extracted = IntakeAnalysisResult.model_validate(data)
        except (json.JSONDecodeError, ValidationError) as err:
            self._emit_invocation("luna_evaluate_intake", session_id, ok=False)
            return mcp_error(
                "INVALID_INTAKE_PAYLOAD",
                f"Intake payload failed schema validation: {err}",
                hint="Provide valid IntakeAnalysisResult JSON with all 6 canonical dimension keys.",
                dlp=self.dlp,
            )

        clean_topic = self.dlp.sanitize(extracted.topic).clean_text or "Untitled Intake"
        session = SessionState(title=clean_topic)
        if session_id:
            session.session_id = session_id

        try:
            # Validate session_id early before mutating storage; a deliberate overwrite of an
            # existing session carries its current revision (task 7.4).
            existing = self.session_storage.get(session.session_id)
            if existing is not None:
                session.revision = existing.revision
        except ValueError as err:
            self._emit_invocation("luna_evaluate_intake", None, ok=False)
            return mcp_error("INVALID_SESSION_ID", str(err), dlp=self.dlp)

        analyzer = IntakeAnalyzer(event_bus=self.event_bus, threshold=threshold)
        result = analyzer.evaluate_verdict_sync(extracted, session_id=session.session_id)

        session.trust_level = SessionTrustLevel.SELF_EVALUATED
        session.artifacts["intake_analysis"] = sanitize_for_mcp(result.model_dump(), self.dlp)
        session.gate_results["Readiness_Gate_6Dim"] = {
            "score": result.weighted_score,
            "verdict": result.verdict.value,
            "threshold": threshold,
            "trust_level": SessionTrustLevel.SELF_EVALUATED.value,
            "verified": False,
        }
        if result.verdict.value == "PASS":
            checkpoint = HITLCheckpoint(
                checkpoint_id=f"intake-self-eval-{session.session_id}",
                phase=PhaseName.INTAKE.value,
                gate_type="intake_self_evaluated",
                title="B0 Intake Self-Evaluated (Unverified) — Human Sign-off Required",
                description=(
                    f"Session '{session.session_id}' scored {result.weighted_score:.2f}/{threshold:.2f} "
                    "via self-evaluation without an independent Blind Reviewer. "
                    "Requires Owner sign-off (`luna approve`) or `luna run` before Gate 2."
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

        session.log_action(
            "MCPAdapter",
            "B0_EVALUATED_DETERMINISTICALLY",
            {
                "verdict": result.verdict.value,
                "score": result.weighted_score,
                "trust_level": session.trust_level.value,
                "verified": False,
            },
        )
        self.session_storage.save(session)
        self._emit_invocation("luna_evaluate_intake", session.session_id, ok=True)

        return mcp_ok(
            {
                "session_id": session.session_id,
                "status": session.status.value,
                "trust_level": session.trust_level.value,
                "verified": False,
                "next_action": "HUMAN_SIGN_OFF_REQUIRED" if result.verdict.value == "PASS" else "CLARIFY_AND_RETRY",
                "weighted_score": result.weighted_score,
                "verdict": result.verdict.value,
                "threshold": threshold,
                "result": result.model_dump(mode="json"),
            },
            self.dlp,
        )

    # ------------------------------------------------------------------
    # Tool 2: luna_session_status
    # ------------------------------------------------------------------
    def session_status(self, session_id: str) -> str:
        """Returns full session state, quality gates, PlanTask progress, and open CR/BUG tickets."""
        try:
            session = self.session_storage.get(session_id)
        except ValueError as err:
            self._emit_invocation("luna_session_status", None, ok=False)
            return mcp_error("INVALID_SESSION_ID", str(err), dlp=self.dlp)

        if session is None:
            self._emit_invocation("luna_session_status", None, ok=False)
            return mcp_error(
                "NOT_FOUND",
                f"Session '{session_id}' not found.",
                hint="Call luna_list_sessions to inspect available session IDs.",
                dlp=self.dlp,
            )

        tracked = [TaskExecutionRecord.model_validate(raw) for raw in session.task_executions.values()]
        open_tickets = self.ticket_storage.list_open_for_session(session.session_id)
        self._emit_invocation("luna_session_status", session.session_id, ok=True)

        return mcp_ok(
            {
                "session": session.model_dump(mode="json"),
                "task_summary": {
                    "total": len(tracked),
                    "done": sum(1 for t in tracked if t.status == TaskStatus.DONE),
                    "in_progress": sum(1 for t in tracked if t.status == TaskStatus.IN_PROGRESS),
                    "blocked": sum(1 for t in tracked if t.status == TaskStatus.BLOCKED),
                    "pending": sum(1 for t in tracked if t.status == TaskStatus.PENDING),
                },
                "open_tickets": [t.model_dump(mode="json") for t in open_tickets],
            },
            self.dlp,
        )

    # ------------------------------------------------------------------
    # Tool 3: luna_list_sessions
    # ------------------------------------------------------------------
    def list_sessions(self, *, limit: int = 20) -> str:
        """Lists persisted Luna sessions ordered by most recently updated (max 100)."""
        clamped = max(1, min(int(limit), 100))
        sessions = self.session_storage.list_sessions()[:clamped]
        self._emit_invocation("luna_list_sessions", None, ok=True)
        return mcp_ok({"count": len(sessions), "sessions": sessions}, self.dlp)

    # ------------------------------------------------------------------
    # Tool 4: luna_task_update
    # ------------------------------------------------------------------
    def task_update(
        self,
        session_id: str,
        action: str,
        *,
        task_id: str = "",
        title: str = "",
        layer: str = "core",
        dependencies: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
        owner: str = "",
        evidence: str = "",
        reason: str = "",
        ticket_id: str | None = None,
        overwrite: bool = False,
    ) -> str:
        """Manages PlanTask execution records with deterministic DAG and evidence enforcement."""
        act = action.strip().lower()
        try:
            if act == "init":
                tasks = self.task_tracker.init_from_plan(session_id, overwrite=overwrite, actor="MCPAdapter")
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok({"count": len(tasks), "tasks": [t.model_dump(mode="json") for t in tasks]}, self.dlp)
            if act == "list":
                summary = self.task_tracker.summary(session_id)
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok(summary, self.dlp)
            if act == "add":
                rec = self.task_tracker.add_task(
                    session_id,
                    task_id=task_id,
                    title=title,
                    layer=layer,
                    dependencies=dependencies,
                    acceptance_criteria=acceptance_criteria,
                    actor="MCPAdapter",
                )
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok({"task": rec.model_dump(mode="json")}, self.dlp)
            if act == "start":
                rec = self.task_tracker.start_task(session_id, task_id, owner=owner, actor="MCPAdapter")
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok({"task": rec.model_dump(mode="json")}, self.dlp)
            if act == "done":
                rec = self.task_tracker.complete_task(session_id, task_id, evidence=evidence, actor="MCPAdapter")
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok({"task": rec.model_dump(mode="json")}, self.dlp)
            if act == "block":
                rec = self.task_tracker.block_task(
                    session_id,
                    task_id,
                    reason=reason,
                    ticket_id=ticket_id,
                    actor="MCPAdapter",
                )
                self._emit_invocation("luna_task_update", session_id, ok=True)
                return mcp_ok({"task": rec.model_dump(mode="json")}, self.dlp)

            self._emit_invocation("luna_task_update", session_id, ok=False)
            return mcp_error(
                "INVALID_ACTION",
                f"Unsupported task action '{action}'.",
                hint="Allowed actions: init, list, add, start, done, block.",
                dlp=self.dlp,
            )
        except ValueError as err:
            self._emit_invocation("luna_task_update", session_id, ok=False)
            return mcp_error("TASK_GUARD_BLOCKED", str(err), dlp=self.dlp)

    # ------------------------------------------------------------------
    # Tool 5: luna_ticket_manage (Type-1 CR approval strictly blocked!)
    # ------------------------------------------------------------------
    def ticket_manage(  # noqa: C901, PLR0912, PLR0915  # listed in complexity-baseline.json
        self,
        ticket_kind: str,
        action: str,
        *,
        ticket_id: str = "",
        title: str = "",
        description: str = "",
        session_id: str | None = None,
        door_type: str = "type_1",
        severity: str = "",
        impact_summary: str = "",
        affected_task_ids: list[str] | None = None,
        repro_steps: str = "",
        root_cause: str = "",
        evidence: str = "",
        resolution: str = "",
        reason: str = "",
        spec_version: str | None = None,
    ) -> str:
        """Manages CR-xxx and BUG-xxx lifecycles; blocks AI self-approval of Type-1 CRs (A-01)."""
        kind = ticket_kind.strip().lower()
        act = action.strip().lower()

        try:
            if kind == "cr":
                if act == "create":
                    door = self._parse_enum(DoorType, door_type, "door_type")
                    cr = self.ticket_manager.create_cr(
                        title=title,
                        description=description,
                        session_id=session_id,
                        door_type=door,
                        affected_task_ids=affected_task_ids,
                        actor="MCPAdapter",
                    )
                    self._emit_invocation("luna_ticket_manage", session_id, ok=True)
                    return mcp_ok({"ticket": cr.model_dump(mode="json")}, self.dlp)
                if act == "list":
                    items = self.ticket_storage.list_tickets(ticket_type=TicketType.CR, session_id=session_id)
                    self._emit_invocation("luna_ticket_manage", session_id, ok=True)
                    return mcp_ok({"count": len(items), "tickets": [t.model_dump(mode="json") for t in items]}, self.dlp)
                if act == "show":
                    shown_cr = self.ticket_storage.get_cr(ticket_id)
                    if shown_cr is None:
                        return mcp_error("NOT_FOUND", f"Change Request '{ticket_id}' not found.", dlp=self.dlp)
                    self._emit_invocation("luna_ticket_manage", shown_cr.session_id, ok=True)
                    return mcp_ok({"ticket": shown_cr.model_dump(mode="json")}, self.dlp)
                if act == "assess":
                    door = self._parse_enum(DoorType, door_type, "door_type") if door_type else None
                    cr = self.ticket_manager.assess_cr(
                        ticket_id,
                        impact_summary=impact_summary,
                        door_type=door,
                        affected_task_ids=affected_task_ids,
                        actor="MCPAdapter",
                    )
                    self._emit_invocation("luna_ticket_manage", cr.session_id, ok=True)
                    return mcp_ok({"ticket": cr.model_dump(mode="json")}, self.dlp)
                if act == "approve":
                    # CRITICAL SECURITY GUARD (R1 / A-01): MCP never carries a credential; the
                    # Approval_Guard denies every Type-1 approval with entry_point="mcp".
                    cr = self.ticket_manager.approve_cr(ticket_id, reason=reason, entry_point="mcp")
                    self._emit_invocation("luna_ticket_manage", cr.session_id, ok=True)
                    return mcp_ok({"ticket": cr.model_dump(mode="json")}, self.dlp)
                if act == "reject":
                    cr = self.ticket_manager.reject_cr(ticket_id, reason=reason, entry_point="mcp")
                    self._emit_invocation("luna_ticket_manage", cr.session_id, ok=True)
                    return mcp_ok({"ticket": cr.model_dump(mode="json")}, self.dlp)
                if act == "apply":
                    cr = self.ticket_manager.apply_cr(ticket_id, spec_version=spec_version, actor="MCPAdapter")
                    self._emit_invocation("luna_ticket_manage", cr.session_id, ok=True)
                    return mcp_ok({"ticket": cr.model_dump(mode="json")}, self.dlp)

                return mcp_error(
                    "INVALID_ACTION",
                    f"Unsupported CR action '{action}'.",
                    hint="Allowed CR actions: create, list, show, assess, approve (Type-2 only), reject, apply.",
                    dlp=self.dlp,
                )

            if kind == "bug":
                if act == "create":
                    sev = self._parse_enum(BugSeverity, severity, "severity") if severity.strip() else BugSeverity.MEDIUM
                    bug = self.ticket_manager.create_bug(
                        title=title,
                        description=description,
                        severity=sev,
                        session_id=session_id,
                        repro_steps=repro_steps,
                        actor="MCPAdapter",
                    )
                    self._emit_invocation("luna_ticket_manage", session_id, ok=True)
                    return mcp_ok({"ticket": bug.model_dump(mode="json")}, self.dlp)
                if act == "list":
                    sev = self._parse_enum(BugSeverity, severity, "severity") if severity.strip() else None
                    items = self.ticket_storage.list_tickets(
                        ticket_type=TicketType.BUG,
                        session_id=session_id,
                        severity=sev,
                    )
                    self._emit_invocation("luna_ticket_manage", session_id, ok=True)
                    return mcp_ok({"count": len(items), "tickets": [t.model_dump(mode="json") for t in items]}, self.dlp)
                if act == "show":
                    shown_bug = self.ticket_storage.get_bug(ticket_id)
                    if shown_bug is None:
                        return mcp_error("NOT_FOUND", f"Bug Ticket '{ticket_id}' not found.", dlp=self.dlp)
                    self._emit_invocation("luna_ticket_manage", shown_bug.session_id, ok=True)
                    return mcp_ok({"ticket": shown_bug.model_dump(mode="json")}, self.dlp)
                if act == "triage":
                    sev = self._parse_enum(BugSeverity, severity, "severity") if severity else None
                    bug = self.ticket_manager.triage_bug(
                        ticket_id, severity=sev, root_cause=root_cause, actor="MCPAdapter"
                    )
                    self._emit_invocation("luna_ticket_manage", bug.session_id, ok=True)
                    return mcp_ok({"ticket": bug.model_dump(mode="json")}, self.dlp)
                if act == "start":
                    bug = self.ticket_manager.start_bug(ticket_id, actor="MCPAdapter")
                    self._emit_invocation("luna_ticket_manage", bug.session_id, ok=True)
                    return mcp_ok({"ticket": bug.model_dump(mode="json")}, self.dlp)
                if act == "verify":
                    bug = self.ticket_manager.verify_bug(
                        ticket_id, evidence=evidence, resolution=resolution, actor="MCPAdapter"
                    )
                    self._emit_invocation("luna_ticket_manage", bug.session_id, ok=True)
                    return mcp_ok({"ticket": bug.model_dump(mode="json")}, self.dlp)
                if act == "close":
                    bug = self.ticket_manager.close_bug(ticket_id, actor="MCPAdapter")
                    self._emit_invocation("luna_ticket_manage", bug.session_id, ok=True)
                    return mcp_ok({"ticket": bug.model_dump(mode="json")}, self.dlp)

                return mcp_error(
                    "INVALID_ACTION",
                    f"Unsupported BUG action '{action}'.",
                    hint="Allowed BUG actions: create, list, show, triage, start, verify, close.",
                    dlp=self.dlp,
                )

            return mcp_error(
                "INVALID_TICKET_KIND",
                f"Unsupported ticket_kind '{ticket_kind}'.",
                hint="Use 'cr' or 'bug'.",
                dlp=self.dlp,
            )
        except HumanApprovalRequiredError as err:
            self._emit_invocation("luna_ticket_manage", session_id, ok=False)
            return self._type1_denial(err, ticket_id)
        except ValueError as err:
            self._emit_invocation("luna_ticket_manage", session_id, ok=False)
            return mcp_error("TICKET_GUARD_BLOCKED", str(err), dlp=self.dlp)

    def _type1_denial(self, err: HumanApprovalRequiredError, ticket_id: str) -> str:
        """Envelope for a refused Type-1 approval: names the checkpoint, status and required role."""
        checkpoint_id = str(err.details.get("checkpoint_id") or f"cr-{ticket_id.strip().lower()}")
        return mcp_error(
            "HUMAN_APPROVAL_REQUIRED",
            str(err),
            hint=TYPE1_MCP_GUIDANCE,
            dlp=self.dlp,
            fields={
                "checkpoint_id": checkpoint_id,
                "status": "HITL_PENDING",
                "required_role": TYPE1_REQUIRED_ROLE,
            },
        )

    # ------------------------------------------------------------------
    # Tool 6: luna_sast_scan (workspace_root confined, .py only)
    # ------------------------------------------------------------------
    def sast_scan(
        self,
        file_path: str,
        *,
        threshold: float = 3.5,
        session_id: str | None = None,
    ) -> str:
        """Runs deterministic SASTScanner on a Python file strictly inside workspace_root."""
        try:
            target = self.guard.resolve_path(file_path, must_exist=True, allowed_suffixes=(".py",))
        except ValueError as err:
            self._emit_invocation("luna_sast_scan", session_id, ok=False)
            return mcp_error("WORKSPACE_ACCESS_DENIED", str(err), dlp=self.dlp)

        target_session: SessionState | None = None
        if session_id:
            try:
                target_session = self.session_storage.get(session_id)
            except ValueError as err:
                self._emit_invocation("luna_sast_scan", None, ok=False)
                return mcp_error("INVALID_SESSION_ID", str(err), dlp=self.dlp)
            if target_session is None:
                self._emit_invocation("luna_sast_scan", None, ok=False)
                return mcp_error("NOT_FOUND", f"Fail-Closed: Session '{session_id}' does not exist.", dlp=self.dlp)

        findings = SASTScanner.scan_file(target)
        score, verdict, critical_count, high_count, _ = SASTScanner.calculate_robustness_score(
            findings, threshold=threshold
        )
        report = BreakerReport(
            target_name=target.stem,
            fuzz_cases_total=0,
            fuzz_cases_passed=0,
            fuzz_cases_failed=0,
            sast_findings=findings,
            sast_critical_count=critical_count,
            sast_high_count=high_count,
            robustness_score=score,
            verdict=verdict,
            summary=f"SAST found {len(findings)} finding(s) ({critical_count} Critical, {high_count} High).",
        )

        if target_session is not None:
            target_session.artifacts["breaker_report"] = sanitize_for_mcp(report.model_dump(), self.dlp)
            record_gate_result(
                target_session,
                "Adversarial_Breaker_Gate",
                {"score": report.robustness_score, "threshold": threshold, "target": target.name},
                verdict=report.verdict,
                score=report.robustness_score,
                threshold=threshold,
                sink=functools.partial(self.session_storage.append_event, target_session.session_id),
            )
            target_session.log_action(
                "MCPAdapter",
                "BREAKER_REPORT_ATTACHED",
                {"target": target.name, "score": report.robustness_score, "verdict": report.verdict},
            )
            self.session_storage.save(target_session)

        self._emit_invocation("luna_sast_scan", session_id, ok=(verdict != "FAIL"))
        return mcp_ok(
            {
                "file": str(target.relative_to(self.guard.workspace_root).as_posix()),
                "robustness_score": score,
                "verdict": verdict,
                "threshold": threshold,
                "critical_count": critical_count,
                "high_count": high_count,
                "findings": [f.model_dump(mode="json") for f in findings],
            },
            self.dlp,
        )

    # ------------------------------------------------------------------
    # Tool 7: luna_verify_tests (SHA-256 read-only, workspace_root confined)
    # ------------------------------------------------------------------
    def verify_tests(
        self,
        action: str,
        test_dir: str,
        *,
        session_id: str | None = None,
    ) -> str:
        """Verifies SHA-256 integrity of a test directory against a SIGNED baseline (Q-07, D10).

        `snapshot` is always refused over MCP: MCP cannot sign, and an unsigned baseline would be
        rejected by `verify` anyway (Requirement 7.6). The caller-supplied `expected_hash` path is
        gone (G5): only a Baseline_Signature checked through the Approval_Guard counts.
        """
        act = action.strip().lower()
        if act not in ("snapshot", "verify"):
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                "INVALID_ACTION",
                f"Unsupported verify_tests action '{action}'.",
                hint="Use 'verify'. 'snapshot' needs a human approver on the CLI.",
                dlp=self.dlp,
            )

        try:
            target_dir = self.guard.resolve_path(test_dir, must_exist=True, expect_dir=True)
        except ValueError as err:
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error("WORKSPACE_ACCESS_DENIED", str(err), dlp=self.dlp)

        if act == "snapshot":
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                "HUMAN_APPROVAL_REQUIRED",
                "Creating a test baseline needs a Baseline_Signature from a human approver; MCP cannot sign.",
                hint=(
                    "Report to the Owner that a signed test baseline is needed and stop there. "
                    "Do not run the snapshot command yourself."
                ),
                dlp=self.dlp,
                fields={"required_role": TYPE1_REQUIRED_ROLE},
            )

        target_session: SessionState | None = None
        if session_id:
            try:
                target_session = self.session_storage.get(session_id)
            except ValueError as err:
                return mcp_error("INVALID_SESSION_ID", str(err), dlp=self.dlp)
            if target_session is None:
                return mcp_error("NOT_FOUND", f"Fail-Closed: Session '{session_id}' does not exist.", dlp=self.dlp)

        test_dir_id = baseline_object_id(target_dir, self.guard.workspace_root)
        stored = self._load_stored_baseline(target_session)

        if not stored or not stored.get("suite_hash"):
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                "MISSING_BASELINE",
                "No signed test baseline found in the session or in .luna/test_baseline.json.",
                hint="Report to the Owner that a signed baseline is needed (CLI `luna verify-tests snapshot`).",
                dlp=self.dlp,
            )

        raw_files_map = stored.get("files_map")
        stored_map: dict[str, str] = raw_files_map if isinstance(raw_files_map, dict) else {}
        signature_check = check_baseline_signature(
            wiring.make_guard(wiring.make_approver(self.guard.workspace_root)),
            test_dir_id,
            str(stored.get("suite_hash")),
            stored_map,
            stored.get("signature"),
            entry_point="mcp",
        )
        if signature_check.status != BASELINE_OK:
            if target_session is not None:
                record_gate_result(
                    target_session,
                    "Test_Integrity_Gate",
                    {"passed": False, "baseline_status": signature_check.status, "denial_reason": signature_check.denial_reason},
                    verdict="FAIL",
                    sink=functools.partial(self.session_storage.append_event, target_session.session_id),
                )
                self.session_storage.save(target_session)
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                signature_check.status,
                f"Test baseline rejected: {signature_check.status} ({signature_check.denial_reason}).",
                hint="Report to the Owner; only a human approver can re-sign the baseline.",
                dlp=self.dlp,
                fields={"denial_reason": signature_check.denial_reason},
            )

        check = TestIntegrityGuard.verify(target_dir, str(stored.get("suite_hash")), expected_file_map=stored_map)
        if target_session is not None:
            record_gate_result(
                target_session,
                "Test_Integrity_Gate",
                {
                    "passed": check.is_valid,
                    "expected_hash": check.expected_hash,
                    "actual_hash": check.actual_hash,
                    "tampered_files": check.tampered_files,
                    "key_fingerprint": signature_check.key_fingerprint,
                },
                verdict="PASS" if check.is_valid else "FAIL",
                sink=functools.partial(self.session_storage.append_event, target_session.session_id),
            )
            target_session.log_action(
                "MCPAdapter",
                "TEST_INTEGRITY_VERIFIED",
                {"is_valid": check.is_valid, "tampered_count": len(check.tampered_files)},
            )
            self.session_storage.save(target_session)

        self._emit_invocation("luna_verify_tests", session_id, ok=check.is_valid)
        return mcp_ok(check.model_dump(mode="json"), self.dlp)

    def _load_stored_baseline(self, target_session: SessionState | None) -> dict[str, Any] | None:
        """Signed baseline from the session artifacts, or from `.luna/test_baseline.json` without a session."""
        if target_session is not None:
            if not target_session.artifacts.get("baseline_test_suite_hash"):
                return None
            return {
                "suite_hash": target_session.artifacts.get("baseline_test_suite_hash"),
                "files_map": target_session.artifacts.get("baseline_test_files_map") or {},
                "signature": target_session.artifacts.get("baseline_test_signature"),
            }
        default_file = self.guard.workspace_root / ".luna" / "test_baseline.json"
        if not default_file.is_file():
            return None
        try:
            return json.loads(default_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {"suite_hash": "", "signature": None}

    # ------------------------------------------------------------------
    # Tool 8: luna_kb_search (strictly read-only 4-Tier System Judgment KB)
    # ------------------------------------------------------------------

    def kb_search(
        self,
        query: str,
        *,
        domain: str | None = None,
        tiers: list[int] | None = None,
        top_k: int = 8,
        include_stale: bool = False,
        max_tokens: int = 1800,
    ) -> str:
        """Read-only search over `.luna/kb/kb.sqlite` inside workspace_root."""
        try:
            confined_kb = self.guard.resolve_path(str(self.kb_path), must_exist=False)
        except ValueError as exc:
            self._emit_invocation("luna_kb_search", ok=False)
            return mcp_error("WORKSPACE_CONFINEMENT_ERROR", str(exc), dlp=self.dlp)

        clean_query = self.dlp.sanitize(query or "").clean_text
        if not confined_kb.is_file():
            self._emit_invocation("luna_kb_search", ok=True)
            return mcp_ok(
                {
                    "query": clean_query,
                    "active_principles": [],
                    "system_reality": [],
                    "inferred_notes": [],
                    "external_references": {"untrusted_reference": True, "items": []},
                    "revisit_alerts": [],
                    "stale_warnings": [],
                    "estimated_tokens": 0,
                    "kb_initialized": False,
                },
                self.dlp,
            )

        try:
            req = KBSearchRequest(
                query=clean_query,
                domain=domain,
                tiers=tiers,
                top_k=top_k,
                include_stale=include_stale,
                max_tokens=max_tokens,
            )
            with SQLiteKBStore(confined_kb, dlp=self.dlp) as store:
                pack = build_context_pack(store, req, dlp=self.dlp)
        except Exception as exc:  # noqa: BLE001 — fail-closed on corrupt/unreadable KB
            self._emit_invocation("luna_kb_search", ok=False)
            return mcp_error("KB_SEARCH_ERROR", str(exc), dlp=self.dlp)

        self._emit_invocation("luna_kb_search", ok=True)
        return mcp_ok(pack.model_dump(mode="json"), self.dlp)


def create_mcp_server(
    workspace_root: Path | str | None = None,
    *,
    allow_exec: bool = False,
    watchdog_timeout: float = 60.0,
    sessions_dir: Path | None = None,
    tickets_dir: Path | None = None,
    kb_path: Path | None = None,
    settings: LunaSettings | None = None,
) -> Any:
    """Creates a configured FastMCP server exposing exactly 8 Luna Governance/Verification tools."""
    FastMCP = _import_fastmcp()
    service = LunaMCPService(
        workspace_root=workspace_root,
        allow_exec=allow_exec,
        watchdog_timeout=watchdog_timeout,
        sessions_dir=sessions_dir,
        tickets_dir=tickets_dir,
        kb_path=kb_path,
        settings=settings,
    )

    mcp = FastMCP(
        name="luna-harness",
        instructions=MCP_INSTRUCTIONS,
        log_level="WARNING",
    )

    async def _guarded(tool_name: str, fn: Any, *args: Any, **kwargs: Any) -> str:
        try:
            return await service.watchdog.run_with_timeout(
                asyncio.to_thread(fn, *args, **kwargs),
                task_name=f"MCP-{tool_name}",
            )
        except LunaError as exc:  # stable code + details (e.g. CONCURRENT_MODIFICATION + session_id)
            return mcp_error(exc.code, exc.message, dlp=service.dlp, fields=exc.details)
        except Exception as exc:  # noqa: BLE001 — fail-closed structured envelope
            return mcp_error("TOOL_EXECUTION_ERROR", str(exc), dlp=service.dlp)

    @mcp.tool(
        name="luna_evaluate_intake",
        description="Deterministically score a 6-dimension B0 Intake JSON payload and persist session.",
    )
    async def luna_evaluate_intake(
        payload_json: str,
        session_id: str | None = None,
        threshold: float = 3.5,
    ) -> str:
        return await _guarded(
            "luna_evaluate_intake",
            service.evaluate_intake,
            payload_json,
            session_id=session_id,
            threshold=threshold,
        )

    @mcp.tool(
        name="luna_session_status",
        description="Read Luna session status, quality gates, PlanTask summary, and open CR/BUG tickets.",
    )
    async def luna_session_status(session_id: str) -> str:
        return await _guarded("luna_session_status", service.session_status, session_id)

    @mcp.tool(
        name="luna_list_sessions",
        description="List stored Luna sessions sorted by recent update (max 100).",
    )
    async def luna_list_sessions(limit: int = 20) -> str:
        return await _guarded("luna_list_sessions", service.list_sessions, limit=limit)

    @mcp.tool(
        name="luna_task_update",
        description="Manage PlanTask execution records (init/list/add/start/done/block) with DAG & evidence gates.",
    )
    async def luna_task_update(
        session_id: str,
        action: str,
        task_id: str = "",
        title: str = "",
        layer: str = "core",
        dependencies: list[str] | None = None,
        acceptance_criteria: list[str] | None = None,
        owner: str = "",
        evidence: str = "",
        reason: str = "",
        ticket_id: str | None = None,
        overwrite: bool = False,
    ) -> str:
        return await _guarded(
            "luna_task_update",
            service.task_update,
            session_id,
            action,
            task_id=task_id,
            title=title,
            layer=layer,
            dependencies=dependencies,
            acceptance_criteria=acceptance_criteria,
            owner=owner,
            evidence=evidence,
            reason=reason,
            ticket_id=ticket_id,
            overwrite=overwrite,
        )

    @mcp.tool(
        name="luna_ticket_manage",
        description="Manage CR-xxx and BUG-xxx tickets. " + TYPE1_MCP_GUIDANCE,
    )
    async def luna_ticket_manage(
        ticket_kind: str,
        action: str,
        ticket_id: str = "",
        title: str = "",
        description: str = "",
        session_id: str | None = None,
        door_type: str = "type_1",
        severity: str = "",
        impact_summary: str = "",
        affected_task_ids: list[str] | None = None,
        repro_steps: str = "",
        root_cause: str = "",
        evidence: str = "",
        resolution: str = "",
        reason: str = "",
        spec_version: str | None = None,
    ) -> str:
        return await _guarded(
            "luna_ticket_manage",
            service.ticket_manage,
            ticket_kind,
            action,
            ticket_id=ticket_id,
            title=title,
            description=description,
            session_id=session_id,
            door_type=door_type,
            severity=severity,
            impact_summary=impact_summary,
            affected_task_ids=affected_task_ids,
            repro_steps=repro_steps,
            root_cause=root_cause,
            evidence=evidence,
            resolution=resolution,
            reason=reason,
            spec_version=spec_version,
        )

    @mcp.tool(
        name="luna_sast_scan",
        description="Run static SAST security scan on a Python file strictly inside workspace_root.",
    )
    async def luna_sast_scan(
        file_path: str,
        threshold: float = 3.5,
        session_id: str | None = None,
    ) -> str:
        return await _guarded(
            "luna_sast_scan",
            service.sast_scan,
            file_path,
            threshold=threshold,
            session_id=session_id,
        )

    @mcp.tool(
        name="luna_verify_tests",
        description=(
            "Verify SHA-256 integrity of a test directory inside workspace_root against a baseline signed by "
            "a human approver (no code execution). action='snapshot' is always refused over MCP."
        ),
    )
    async def luna_verify_tests(
        action: str,
        test_dir: str,
        session_id: str | None = None,
    ) -> str:
        return await _guarded(
            "luna_verify_tests",
            service.verify_tests,
            action,
            test_dir,
            session_id=session_id,
        )

    @mcp.tool(
        name="luna_kb_search",
        description=(
            "Read-only search over Luna's 4-Tier System Judgment KB "
            "(Owner Principles, System Reality/ADR, Inferred Notes, External References). "
            "Never writes or modifies KB."
        ),
    )
    async def luna_kb_search(
        query: str,
        domain: str | None = None,
        tiers: list[int] | None = None,
        top_k: int = 8,
        include_stale: bool = False,
        max_tokens: int = 1800,
    ) -> str:
        return await _guarded(
            "luna_kb_search",
            service.kb_search,
            query,
            domain=domain,
            tiers=tiers,
            top_k=top_k,
            include_stale=include_stale,
            max_tokens=max_tokens,
        )

    return mcp


def run_stdio_server(
    workspace_root: Path | str | None = None,
    *,
    allow_exec: bool = False,
    watchdog_timeout: float = 60.0,
    settings: LunaSettings | None = None,
) -> None:
    """Starts the Luna MCP Server on stdio transport (logs strictly to stderr, zero stdout noise)."""
    logging.basicConfig(stream=sys.stderr, level=logging.WARNING, force=True)
    server = create_mcp_server(
        workspace_root=workspace_root,
        allow_exec=allow_exec,
        watchdog_timeout=watchdog_timeout,
        settings=settings,
    )
    server.run(transport="stdio")
