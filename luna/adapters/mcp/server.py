"""LUNA-HARNESS MCP Server Wrapper (`stdio` transport via official `mcp` FastMCP SDK).

Design & Security Guarantees:
- T-01: Minimal, focused surface of exactly 8 Governance/Verification tools.
- T-03: Strict `workspace_root` confinement via `WorkspaceGuard` (blocks traversal & symlink escape).
- S-02: Static tool descriptions and DLP-sanitized structured JSON envelopes.
- A-01: Type-1 CR approval is unconditionally blocked over MCP (`HUMAN_APPROVAL_REQUIRED`).
- T-05: Zero stdout pollution — all diagnostics log strictly to stderr.
"""

from __future__ import annotations

import asyncio
import json
import logging
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any, ClassVar

from pydantic import ValidationError

from luna.adapters.approval import wiring
from luna.adapters.mcp.security import WorkspaceGuard, mcp_error, mcp_ok
from luna.application.container import build_container
from luna.application.error_codes import to_domain_error
from luna.application.governance import GovernanceService
from luna.application.intake import IntakeService
from luna.application.verification import MISSING_BASELINE, VerificationService
from luna.core.errors import (
    HumanApprovalRequiredError,
    InvalidSessionIdError,
    LunaError,
    NotFoundError,
    SessionSchemaInvalidError,
    WorkspaceAccessDeniedError,
)
from luna.core.events import HITL_REQUIRED_ROLE, BaseEvent, EventBus, EventType
from luna.core.kb import KBSearchRequest, SQLiteKBStore, build_context_pack
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.security.test_integrity import (
    baseline_object_id,
)
from luna.core.tasks import TaskStatus
from luna.core.tickets import (
    DoorType,
)
from luna.core.watchdog import WatchdogTimer
from luna.phases.b0_intake.models import IntakeAnalysisResult
from luna.settings import LunaSettings
from luna.settings_context import current as current_settings

# Requirement 4 / D9: one text for the tool description, the denial hint and the server instructions.
# English because the reader is an agent (OD-4). It tells the agent to report and stop, never to run the CLI.
TYPE1_REQUIRED_ROLE = HITL_REQUIRED_ROLE
TYPE1_MCP_GUIDANCE = (
    "Type-1 approval needs a human approver (Owner or Lead). Report the pending checkpoint to the Owner "
    "and stop there. The checkpoint stays in HITL_PENDING until the Owner approves it with their signing key. "
    "Do not run the approval command yourself."
)

# 1B: lowering a CR from Type-1 to Type-2 needs the approver's signature too, so over MCP a CR stays Type-1.
CLASSIFY_MCP_GUIDANCE = (
    "A Change Request over MCP is always Type-1. Classifying one as Type-2 (reversible, approvable without a "
    "signature) needs the approver's signature, which an agent cannot give. Keep it Type-1, or ask the Owner to "
    "classify it with their signing key. Do not run the classification command yourself."
)

# BL-02: the last sentences describe the current mechanism (a signed credential, never accepted over MCP).
MCP_INSTRUCTIONS = (
    "LUNA-HARNESS deterministic governance and verification control plane. "
    "Use these 8 tools for 6-dimension B0 Intake scoring, session inspection, "
    "PlanTask DAG/evidence tracking, CR/BUG ticket lifecycle, static SAST scanning, "
    "SHA-256 test integrity checks, and read-only 4-Tier System Judgment KB search. "
    "Type-1 approval is never accepted over MCP. " + TYPE1_MCP_GUIDANCE + " " + CLASSIFY_MCP_GUIDANCE
    + " KB writes are forbidden over MCP."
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
    """Headless implementation of Luna's 8 MCP Governance & Verification tools."""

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
        settings = settings or current_settings()
        self.allow_exec = bool(allow_exec)
        self.watchdog = WatchdogTimer(default_timeout_seconds=watchdog_timeout)
        self.dlp = ZeroTrustDLP()
        self.event_bus = EventBus()

        self.kb_path = (
            self.guard.resolve_path(str(kb_path), must_exist=False)
            if kb_path is not None
            else self.guard.resolve_path(".luna/kb/kb.sqlite", must_exist=False)
        )
        # The shared start-up point builds both stores (Requirement 20.3). A directory the environment did
        # not set falls back to the workspace's `.luna/` folder, as in v0.3.0.
        container = build_container(
            settings,
            entry_point="mcp",
            workspace_root=self.guard.workspace_root,
            sessions_dir=sessions_dir,
            tickets_dir=tickets_dir,
        )
        self.container = container
        self.session_storage = container.session_storage
        self.ticket_storage = container.ticket_storage
        # Ticket, task and approval operations are implemented once (Requirement 20.1). The ticket manager
        # stays reachable as `self.ticket_manager` (Property 1 swaps its guard in tests).
        self.governance = GovernanceService(
            session_storage=self.session_storage,
            ticket_storage=self.ticket_storage,
            event_bus=self.event_bus,
            dlp=self.dlp,
            actor="MCPAdapter",
        )
        self.ticket_manager = self.governance.ticket_manager
        self.task_tracker = self.governance.task_tracker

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
            except (ValueError, SessionSchemaInvalidError):
                # Bookkeeping only: an invalid id or an unreadable session file must not replace the error
                # the tool is already returning; the tool itself reports SESSION_SCHEMA_INVALID.
                pass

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

        # Scoring, labelling and persistence live in IntakeService (Requirement 20.1); no model call.
        try:
            evaluation = IntakeService(session_storage=self.session_storage, dlp=self.dlp, actor="MCPAdapter").evaluate(
                extracted, session_id=session_id, threshold=threshold
            )
        except InvalidSessionIdError as err:
            self._emit_invocation("luna_evaluate_intake", None, ok=False)
            return self._error_envelope(err)
        session, result = evaluation.session, evaluation.result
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
        except InvalidSessionIdError as err:
            self._emit_invocation("luna_session_status", None, ok=False)
            return self._error_envelope(err)

        if session is None:
            self._emit_invocation("luna_session_status", None, ok=False)
            return mcp_error(
                "NOT_FOUND",
                f"Session '{session_id}' not found.",
                hint="Call luna_list_sessions to inspect available session IDs.",
                dlp=self.dlp,
                fields={"session_id": session_id, "kind": "session"},
            )

        tracked = list(session.task_executions.values())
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
        g = self.governance
        calls: dict[str, Callable[[], Any]] = {
            "init": lambda: g.init_tasks(session_id, overwrite=overwrite),
            "list": lambda: g.list_tasks(session_id),
            "add": lambda: g.add_task(
                session_id,
                task_id=task_id,
                title=title,
                layer=layer,
                dependencies=dependencies,
                acceptance_criteria=acceptance_criteria,
            ),
            "start": lambda: g.start_task(session_id, task_id, owner=owner),
            "done": lambda: g.complete_task(session_id, task_id, evidence=evidence),
            "block": lambda: g.block_task(session_id, task_id, reason=reason, ticket_id=ticket_id),
        }
        if act not in calls:
            self._emit_invocation("luna_task_update", session_id, ok=False)
            return mcp_error(
                "INVALID_ACTION",
                f"Unsupported task action '{action}'.",
                hint="Allowed actions: init, list, add, start, done, block.",
                dlp=self.dlp,
            )
        try:
            outcome = calls[act]()
        except (LunaError, ValueError) as err:
            self._emit_invocation("luna_task_update", session_id, ok=False)
            return self._error_envelope(err)
        self._emit_invocation("luna_task_update", session_id, ok=True)
        if act == "init":
            return mcp_ok({"count": len(outcome), "tasks": [t.model_dump(mode="json") for t in outcome]}, self.dlp)
        if act == "list":
            return mcp_ok(outcome.summary, self.dlp)
        return mcp_ok({"task": outcome.model_dump(mode="json")}, self.dlp)

    # ------------------------------------------------------------------
    # Tool 5: luna_ticket_manage (Type-1 CR approval strictly blocked!)
    # ------------------------------------------------------------------
    _TICKET_ACTION_HINTS: ClassVar[dict[str, str]] = {
        "cr": "Allowed CR actions: create, list, show, assess, approve (Type-2 only), reject, apply.",
        "bug": "Allowed BUG actions: create, list, show, triage, start, verify, close.",
    }

    def ticket_manage(
        self,
        ticket_kind: str,
        action: str,
        *,
        ticket_id: str = "",
        title: str = "",
        description: str = "",
        session_id: str | None = None,
        door_type: str = "",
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
        """Manages CR-xxx and BUG-xxx lifecycles; blocks AI self-approval of Type-1 CRs (A-01).

        `door_type` left empty means type_1 for `create` and "keep the CR's door type" for `assess`,
        as on the CLI (BL-01, Owner decision 4A, 2026-12-05). `type_2` is refused on both (1B): it needs the
        approver's signature, and MCP carries no credential.
        """
        kind = ticket_kind.strip().lower()
        act = action.strip().lower()
        if kind not in self._TICKET_ACTION_HINTS:
            return mcp_error(
                "INVALID_TICKET_KIND", f"Unsupported ticket_kind '{ticket_kind}'.", hint="Use 'cr' or 'bug'.", dlp=self.dlp
            )
        if (kind, act) not in GovernanceService.TICKET_ACTIONS:
            return mcp_error(
                "INVALID_ACTION",
                f"Unsupported {kind.upper()} action '{action}'.",
                hint=self._TICKET_ACTION_HINTS[kind],
                dlp=self.dlp,
            )
        g = self.governance
        calls: dict[tuple[str, str], Callable[[], Any]] = {
            ("cr", "create"): lambda: g.create_cr(
                title, description, session_id=session_id, door_type=door_type or DoorType.TYPE_1,
                affected_task_ids=affected_task_ids, entry_point="mcp",
            ),
            ("cr", "assess"): lambda: g.assess_cr(
                ticket_id, impact_summary, door_type=door_type or None, affected_task_ids=affected_task_ids,
                entry_point="mcp",
            ),
            # CRITICAL SECURITY GUARD (R1 / A-01): MCP never carries a credential; the Approval_Guard
            # denies every Type-1 approval with entry_point="mcp".
            ("cr", "approve"): lambda: g.approve_cr(ticket_id, reason, entry_point="mcp"),
            ("cr", "reject"): lambda: g.reject_cr(ticket_id, reason, entry_point="mcp"),
            ("cr", "apply"): lambda: g.apply_cr(ticket_id, spec_version=spec_version),
            ("cr", "list"): lambda: g.list_crs(session_id=session_id),
            ("cr", "show"): lambda: g.show_cr(ticket_id),
            ("bug", "create"): lambda: g.create_bug(
                title, description, severity=severity, session_id=session_id, repro_steps=repro_steps
            ),
            ("bug", "triage"): lambda: g.triage_bug(ticket_id, severity=severity, root_cause=root_cause),
            ("bug", "start"): lambda: g.start_bug(ticket_id),
            ("bug", "verify"): lambda: g.verify_bug(ticket_id, evidence, resolution=resolution),
            ("bug", "close"): lambda: g.close_bug(ticket_id),
            ("bug", "list"): lambda: g.list_bugs(session_id=session_id, severity=severity),
            ("bug", "show"): lambda: g.show_bug(ticket_id),
        }
        try:
            outcome = calls[(kind, act)]()
        except HumanApprovalRequiredError as err:
            self._emit_invocation("luna_ticket_manage", session_id, ok=False)
            return self._type1_denial(err, ticket_id)
        except (LunaError, ValueError) as err:
            self._emit_invocation("luna_ticket_manage", session_id, ok=False)
            return self._error_envelope(err)
        if isinstance(outcome, list):
            self._emit_invocation("luna_ticket_manage", session_id, ok=True)
            return mcp_ok({"count": len(outcome), "tickets": [t.model_dump(mode="json") for t in outcome]}, self.dlp)
        self._emit_invocation("luna_ticket_manage", session_id if act == "create" else outcome.session_id, ok=True)
        return mcp_ok({"ticket": outcome.model_dump(mode="json")}, self.dlp)

    def _error_envelope(self, err: BaseException) -> str:
        """The one place an exception becomes an error envelope: the same rule as the CLI
        (`luna.application.error_codes.to_domain_error`), so a failure has the same code in both channels
        and a domain error keeps its details (Requirement 22.4, 22.5)."""
        domain = to_domain_error(err)
        return mcp_error(domain.code, domain.message, dlp=self.dlp, fields=domain.details)

    def _type1_denial(self, err: HumanApprovalRequiredError, ticket_id: str) -> str:
        """Envelope for a refused Type-1 approval or Type-2 classification: names the checkpoint (when the CR
        exists), status and required role."""
        classify = err.details.get("purpose") == "classify"
        checkpoint_id = str(err.details.get("checkpoint_id") or (f"cr-{ticket_id.strip().lower()}" if ticket_id.strip() else ""))
        fields: dict[str, Any] = {
            "status": str(err.details.get("status") or "HITL_PENDING") if classify else "HITL_PENDING",
            "required_role": TYPE1_REQUIRED_ROLE,
        }
        if checkpoint_id:
            fields["checkpoint_id"] = checkpoint_id
        return mcp_error(
            "HUMAN_APPROVAL_REQUIRED",
            str(err),
            hint=CLASSIFY_MCP_GUIDANCE if classify else TYPE1_MCP_GUIDANCE,
            dlp=self.dlp,
            fields=fields,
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
        except WorkspaceAccessDeniedError as err:
            self._emit_invocation("luna_sast_scan", session_id, ok=False)
            return self._error_envelope(err)

        try:
            outcome = VerificationService(session_storage=self.session_storage, dlp=self.dlp, actor="MCPAdapter").sast_scan(
                target, threshold=threshold, session_id=session_id
            )
        except InvalidSessionIdError as err:
            self._emit_invocation("luna_sast_scan", None, ok=False)
            return self._error_envelope(err)
        except NotFoundError as err:
            self._emit_invocation("luna_sast_scan", None, ok=False)
            return self._error_envelope(err)
        report, findings, verdict = outcome.report, outcome.findings, outcome.verdict
        score, critical_count, high_count = report.robustness_score, report.sast_critical_count, report.sast_high_count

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
        except WorkspaceAccessDeniedError as err:
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return self._error_envelope(err)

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

        try:
            outcome = VerificationService(session_storage=self.session_storage, dlp=self.dlp, actor="MCPAdapter").verify_baseline(
                target_dir,
                baseline_object_id(target_dir, self.guard.workspace_root),
                wiring.make_guard(
                    wiring.make_approver(self.guard.workspace_root),
                    workspace=self.guard.workspace_root,
                ),
                session_id=session_id,
                baseline_file=self.guard.workspace_root / ".luna" / "test_baseline.json",
                entry_point="mcp",
            )
        except InvalidSessionIdError as err:
            return self._error_envelope(err)
        except NotFoundError as err:
            return self._error_envelope(err)

        if outcome.status == MISSING_BASELINE:
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                "MISSING_BASELINE",
                "No signed test baseline found in the session or in .luna/test_baseline.json.",
                hint="Report to the Owner that a signed baseline is needed (CLI `luna verify-tests snapshot`).",
                dlp=self.dlp,
            )
        if outcome.result is None:
            denial = outcome.signature.denial_reason if outcome.signature is not None else None
            self._emit_invocation("luna_verify_tests", session_id, ok=False)
            return mcp_error(
                outcome.status,
                f"Test baseline rejected: {outcome.status} ({denial}).",
                hint="Report to the Owner; only a human approver can re-sign the baseline.",
                dlp=self.dlp,
                fields={"denial_reason": denial},
            )

        self._emit_invocation("luna_verify_tests", session_id, ok=outcome.result.is_valid)
        return mcp_ok(outcome.result.model_dump(mode="json"), self.dlp)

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
        except WorkspaceAccessDeniedError as exc:
            self._emit_invocation("luna_kb_search", ok=False)
            return self._error_envelope(exc)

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
            return self._error_envelope(exc)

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
        except Exception as exc:  # noqa: BLE001 — fail-closed: every tool reports through the one envelope
            return service._error_envelope(exc)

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
        description=(
            "Manage CR-xxx and BUG-xxx tickets. door_type: empty means type_1 on create and 'keep the current "
            "door type' on assess; type_2 is refused. " + TYPE1_MCP_GUIDANCE + " " + CLASSIFY_MCP_GUIDANCE
        ),
    )
    async def luna_ticket_manage(
        ticket_kind: str,
        action: str,
        ticket_id: str = "",
        title: str = "",
        description: str = "",
        session_id: str | None = None,
        door_type: str = "",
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
