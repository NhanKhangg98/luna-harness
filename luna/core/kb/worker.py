"""Headless Write-Path Worker (`KBWorker`) for Luna KB Layer (CR-003).

Single governed write gate for `.luna/kb/kb.sqlite`:
- Cold-start Bootstrap (`AGENTS.md` -> Tier 1 *proposals* in `kb_inbox`, `docs/` + `.luna/` +
  `docsync` AST -> Tier 2). No repo content reaches Tier 1 without `luna kb accept` (Requirement 5.4,
  5.7, D12); CRs read from `.luna/tickets/` are `verified_evidence`, not `human_approved`.
- Batch Sync (`luna kb sync`) with SHA-256 content-hash deduplication & Drift Detection.
- Passive EventBus Capture (`HITL_RESOLVED`, `TICKET_TRANSITIONED`, verified `PHASE_COMPLETED`)
  queueing Tier 1 proposals into `kb_inbox` (ZERO silent auto-writes into Tier 1).
- Enforces path confinement (symlink/traversal guard), WatchdogTimer, batch cap, and ZeroTrustDLP.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime
from pathlib import Path
from typing import Any

from pydantic import BaseModel, Field

from luna.core.errors import PathEscapeBlockedError
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.kb.models import (
    CompactReport,
    KBProposal,
    KBWriteResult,
    KnowledgeDocType,
    KnowledgeStatus,
    KnowledgeTier,
    KnowledgeTrustLevel,
    KnowledgeUnit,
    WriteDecision,
)
from luna.core.kb.ports import BaseKBStore
from luna.core.security.approval_audit import VERIFIED_CHANNELS
from luna.core.security.dlp import ZeroTrustDLP
from luna.core.watchdog import WatchdogTimer

DEFAULT_MAX_FILES_PER_SYNC = 200
DEFAULT_MAX_PROPOSALS_PER_BATCH = 3

_HEADING_RE = re.compile(r"(?m)^##\s+(.+)$")
_NUMBERED_INVARIANT_RE = re.compile(r"(?m)^(\d+)\.\s+\*\*(.+?)\*\*:?\s*(.+?)(?=\n\d+\.\s+\*\*|\n---|\Z)", re.DOTALL)


class SyncReport(BaseModel):
    """Structured audit summary returned by `KBWorker.sync()`."""

    added: int = 0
    updated: int = 0
    superseded: int = 0
    noop: int = 0
    drifted: int = 0
    skipped_unverified: int = 0
    redacted_count: int = 0
    files_scanned: int = 0
    proposals_created: int = 0
    proposals_pending: int = 0
    legacy_tier1_staled: int = 0
    warnings: list[str] = Field(default_factory=list)


def _confine_path(workspace_root: Path, candidate: Path) -> Path:
    """Resolves symlinks and raises PathEscapeBlockedError (a ValueError) if candidate escapes workspace_root."""
    root = workspace_root.resolve()
    resolved = candidate.resolve()
    try:
        resolved.relative_to(root)
    except ValueError as exc:
        raise PathEscapeBlockedError(f"PATH_ESCAPE_BLOCKED: '{candidate}' escapes workspace '{root}'.") from exc
    return resolved


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _rel_posix(workspace_root: Path, path: Path) -> str:
    return path.resolve().relative_to(workspace_root.resolve()).as_posix()


class KBWorker:
    """Governed Write-Path Worker for CRUD, Distillation, Drift Detection & Compaction."""

    def __init__(
        self,
        workspace_root: Path | str,
        store: BaseKBStore,
        *,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
        dlp: ZeroTrustDLP | None = None,
        max_files_per_sync: int = DEFAULT_MAX_FILES_PER_SYNC,
        max_proposals_per_batch: int = DEFAULT_MAX_PROPOSALS_PER_BATCH,
    ) -> None:
        self.workspace_root = Path(workspace_root).resolve()
        self.store = store
        self.event_bus = event_bus or EventBus()
        self.watchdog = watchdog or WatchdogTimer(default_timeout_seconds=60.0)
        self.dlp = dlp or ZeroTrustDLP()
        self.max_files_per_sync = max(1, max_files_per_sync)
        self.max_proposals_per_batch = max(1, max_proposals_per_batch)
        self._batch_proposals_created = 0

    def attach(self, event_bus: EventBus | None = None) -> None:
        """Subscribes passive capture handler onto an EventBus."""
        bus = event_bus or self.event_bus
        self.event_bus = bus
        bus.subscribe(self.handle_event)

    def _emit(self, event_type: EventType, payload: dict[str, Any], session_id: str = "kb-worker") -> None:
        self.event_bus.publish_sync(
            BaseEvent(session_id=session_id, event_type=event_type, payload=payload)
        )

    def _record_write(self, report: SyncReport, res: KBWriteResult) -> None:
        report.redacted_count += res.redacted_count
        if res.decision == WriteDecision.ADD:
            report.added += 1
        elif res.decision == WriteDecision.UPDATE:
            report.updated += 1
        elif res.decision == WriteDecision.SUPERSEDE:
            report.superseded += 1
        else:
            report.noop += 1

        if res.decision != WriteDecision.NOOP:
            self._emit(
                EventType.KB_UNIT_UPSERTED,
                {
                    "unit_id": res.unit.id,
                    "tier": int(res.unit.tier),
                    "decision": res.decision.value,
                    "source_uri": res.unit.source_uri,
                },
            )

    def _safe_files(self, base_dir: Path, pattern: str, report: SyncReport) -> list[Path]:
        if not base_dir.exists() or not base_dir.is_dir():
            return []
        collected: list[Path] = []
        for entry in sorted(base_dir.glob(pattern)):
            if report.files_scanned >= self.max_files_per_sync:
                warn = f"BATCH_LIMIT_REACHED: Stopped scanning at {self.max_files_per_sync} files."
                if warn not in report.warnings:
                    report.warnings.append(warn)
                break
            try:
                resolved = _confine_path(self.workspace_root, entry)
            except ValueError as err:
                report.warnings.append(str(err))
                continue
            if resolved.is_file():
                report.files_scanned += 1
                collected.append(resolved)
        return collected

    def _agents_md_principles(self, report: SyncReport) -> list[tuple[int, str, str]]:
        """Parses the numbered invariants of AGENTS.md: (number, title, body)."""
        agents_path = self.workspace_root / "AGENTS.md"
        if not agents_path.exists():
            return []
        try:
            resolved = _confine_path(self.workspace_root, agents_path)
        except ValueError as err:
            report.warnings.append(str(err))
            return []
        text = resolved.read_text(encoding="utf-8", errors="replace")
        out: list[tuple[int, str, str]] = []
        for m in list(_NUMBERED_INVARIANT_RE.finditer(text))[:10]:
            title = m.group(2).strip().rstrip(":")
            body = re.sub(r"\s+", " ", m.group(3)).strip()
            if title and body:
                out.append((int(m.group(1)), title, body))
        return out

    def _propose(self, proposal: KBProposal, report: SyncReport) -> None:
        """Creates a kb_inbox proposal (dedup by content hash; dismissed ones are not re-asked)."""
        saved, created = self.store.create_proposal(proposal)
        if created:
            report.proposals_created += 1
            self._emit(
                EventType.KB_PROPOSAL_CREATED,
                {
                    "proposal_id": saved.proposal_id,
                    "title": saved.title,
                    "source_event": saved.source_event,
                    "source_ref": saved.source_ref,
                },
            )

    def _bootstrap_agents_md(self, report: SyncReport) -> None:
        """D12 option a: AGENTS.md principles become Tier 1 proposals, never Tier 1 units."""
        for number, title, body in self._agents_md_principles(report):
            self._propose(
                KBProposal(
                    proposed_tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                    doc_type=KnowledgeDocType.PRINCIPLE,
                    title=title,
                    domain="architecture",
                    problem="Core architectural invariant from AGENTS.md",
                    content=body,
                    rationale="Proposed by `luna kb sync` from AGENTS.md; accept with `luna kb accept`.",
                    source_event="kb_sync",
                    source_ref=f"AGENTS.md#{number}",
                ),
                report,
            )

    def _retire_legacy_bootstrap_tier1(self, report: SyncReport) -> None:
        """D12: Tier 1 units written by the old bootstrap (source AGENTS.md, tag `bootstrap`) are
        marked stale and re-offered as proposals. Idempotent; human-created Tier 1 units untouched."""
        legacy = [
            u
            for u in self.store.list_units(
                tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE, status=KnowledgeStatus.ACTIVE, active_only=True, limit=500
            )
            if u.source_uri == "AGENTS.md" and "bootstrap" in (u.tags or [])
        ]
        for unit in legacy:
            reason = "Legacy bootstrap Tier 1 from AGENTS.md: needs Owner acceptance (luna kb accept)."
            if self.store.mark_stale(unit.id, reason=reason, actor="worker"):
                report.legacy_tier1_staled += 1
            self._propose(
                KBProposal(
                    proposed_tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                    doc_type=KnowledgeDocType.PRINCIPLE,
                    title=unit.title,
                    domain=unit.domain,
                    problem=unit.problem,
                    content=unit.content,
                    rationale="Re-proposed: this principle was written to Tier 1 by an older `kb sync` without acceptance.",
                    source_event="kb_sync",
                    source_ref=f"AGENTS.md#legacy:{unit.id}",
                ),
                report,
            )

    def _ingest_markdown_file(self, path: Path, *, domain: str, report: SyncReport) -> None:
        rel = _rel_posix(self.workspace_root, path)
        text = path.read_text(encoding="utf-8", errors="replace").strip()
        if not text:
            return
        file_hash = _file_sha256(path)
        headings = list(_HEADING_RE.finditer(text))

        sections: list[tuple[str, str]] = []
        if not headings:
            sections.append((path.stem, text))
        else:
            for idx, m in enumerate(headings):
                start = m.end()
                end = headings[idx + 1].start() if idx + 1 < len(headings) else len(text)
                sec_title = f"{path.stem}: {m.group(1).strip()}"
                sec_body = text[start:end].strip()
                if sec_body:
                    sections.append((sec_title, sec_body))

        for sec_title, sec_body in sections:
            unit = KnowledgeUnit(
                tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
                doc_type=KnowledgeDocType.DOC,
                trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
                title=sec_title,
                domain=domain,
                problem=f"Documentation section from {rel}",
                content=sec_body,
                tags=[domain, path.stem.lower()],
                source_uri=rel,
                linked_paths=[rel],
                linked_hash=file_hash,
            )
            res = self.store.upsert_unit(unit, actor="worker")
            self._record_write(report, res)

    def _ingest_ticket_file(self, path: Path, report: SyncReport) -> None:
        rel = _rel_posix(self.workspace_root, path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            report.warnings.append(f"TICKET_PARSE_ERROR: {rel}: {err}")
            return

        ticket_id = str(data.get("ticket_id", path.stem))
        ticket_type = str(data.get("ticket_type", "")).lower()
        status = str(data.get("status", "")).upper()
        title = str(data.get("title", ticket_id)).strip()
        desc = str(data.get("description", "")).strip()
        file_hash = _file_sha256(path)

        if ticket_type == "cr" and status in {"APPROVED", "APPLIED"}:
            impact = str(data.get("impact_summary", "")).strip()
            reason = str(data.get("decision_reason", "")).strip()
            body = "\n".join(p for p in [desc, f"Impact: {impact}" if impact else "", f"Decision: {reason}" if reason else ""] if p)
            unit = KnowledgeUnit(
                tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
                doc_type=KnowledgeDocType.DECISION_ADR,
                # G4 / D12: a ticket file is writable by an agent, so sync cannot tell a real human
                # approval from a forged file: verified_evidence, never human_approved (5.4).
                trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
                title=f"{ticket_id}: {title}",
                domain="governance",
                problem=title,
                content=body or title,
                chosen=impact or title,
                tags=["cr", ticket_id.lower(), str(data.get("door_type", "type_1"))],
                source_uri=rel,
                linked_paths=[rel],
                linked_hash=file_hash,
            )
            res = self.store.upsert_unit(unit, actor="worker")
            self._record_write(report, res)
        elif ticket_type == "bug" and status in {"VERIFIED", "CLOSED"}:
            evidence = data.get("evidence_refs") or []
            root_cause = str(data.get("root_cause", "")).strip()
            fix_summary = str(data.get("fix_summary", "")).strip()
            body = "\n".join(
                p
                for p in [
                    desc,
                    f"Root cause: {root_cause}" if root_cause else "",
                    f"Fix: {fix_summary}" if fix_summary else "",
                    f"Evidence: {', '.join(str(e) for e in evidence)}" if evidence else "",
                ]
                if p
            )
            unit = KnowledgeUnit(
                tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
                doc_type=KnowledgeDocType.BUG_LESSON,
                trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
                title=f"{ticket_id}: {title}",
                domain="quality",
                problem=title,
                content=body or title,
                tags=["bug", ticket_id.lower()],
                source_uri=rel,
                linked_paths=[rel],
                linked_hash=file_hash,
            )
            res = self.store.upsert_unit(unit, actor="worker")
            self._record_write(report, res)

    def _ingest_verified_session_file(self, path: Path, report: SyncReport) -> None:
        rel = _rel_posix(self.workspace_root, path)
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as err:
            report.warnings.append(f"SESSION_PARSE_ERROR: {rel}: {err}")
            return

        trust = str(data.get("trust_level", "unverified")).lower()
        if trust not in {"human_verified", "blind_reviewed"}:
            report.skipped_unverified += 1
            return

        session_id = str(data.get("session_id", path.stem))
        raw_req = str(data.get("raw_requirement", "")).strip()
        status = str(data.get("status", "")).lower()
        summary = f"Session {session_id} (trust={trust}, status={status}). Requirement: {raw_req[:1200]}"
        unit = KnowledgeUnit(
            tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
            doc_type=KnowledgeDocType.SYSTEM_FACT,
            trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
            title=f"Verified Session: {session_id}",
            domain="delivery",
            problem=raw_req[:240],
            content=summary,
            tags=["session", trust],
            source_uri=rel,
            linked_paths=[rel],
            linked_hash=_file_sha256(path),
        )
        res = self.store.upsert_unit(unit, actor="worker")
        self._record_write(report, res)

    def _ingest_docsync_facts(self, report: SyncReport) -> None:
        if not (self.workspace_root / "luna").is_dir() or not (self.workspace_root / "pyproject.toml").is_file():
            return
        try:
            from luna.core.docsync import compute_facts_hash, extract_facts

            facts = extract_facts(self.workspace_root)
            fhash = compute_facts_hash(facts)
        except Exception as err:  # noqa: BLE001 — non-Luna workspace may not have full docsync layout
            report.warnings.append(f"DOCSYNC_FACTS_SKIPPED: {err}")
            return

        content = (
            f"Luna Version: {facts.luna_version}\n"
            f"Modules ({len(facts.modules)}): {', '.join(facts.modules)}\n"
            f"CLI Commands ({len(facts.cli_commands)}): {', '.join(facts.cli_commands)}\n"
            f"MCP Tools ({len(facts.mcp_tools)}): {', '.join(facts.mcp_tools)}\n"
            f"Event Types ({len(facts.event_types)}): {', '.join(facts.event_types)}"
        )
        unit = KnowledgeUnit(
            tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
            doc_type=KnowledgeDocType.SYSTEM_FACT,
            trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
            title="Codebase AST Facts (DocSync)",
            domain="codebase",
            problem="Deterministic inventory of Luna modules, CLI commands, MCP tools, and EventBus events",
            content=content,
            tags=["ast", "docsync", "codebase", "inventory"],
            synonyms=["cli commands", "mcp tools", "event types", "modules"],
            source_uri="docsync:ast_facts",
            linked_paths=["pyproject.toml"],
            linked_hash=fhash,
        )
        res = self.store.upsert_unit(unit, actor="worker")
        self._record_write(report, res)

    def check_drift(self) -> int:
        """Verifies linked_paths SHA-256 hashes on active units; marks drifted units as stale."""
        drifted = 0
        active_units = self.store.list_units(status=KnowledgeStatus.ACTIVE, active_only=True, limit=500)
        for unit in active_units:
            if not unit.linked_paths or not unit.linked_hash:
                continue
            if unit.source_uri == "docsync:ast_facts":
                continue

            changed = False
            reason = ""
            for rel_path in unit.linked_paths:
                candidate = self.workspace_root / rel_path
                try:
                    resolved = _confine_path(self.workspace_root, candidate)
                except ValueError as err:
                    changed = True
                    reason = str(err)
                    break
                if not resolved.is_file():
                    changed = True
                    reason = f"Linked file deleted: {rel_path}"
                    break
                current_hash = _file_sha256(resolved)
                if current_hash != unit.linked_hash:
                    changed = True
                    reason = f"Linked file hash changed: {rel_path}"
                    break

            if changed and self.store.mark_stale(unit.id, reason=reason, actor="worker"):
                drifted += 1
                self._emit(
                    EventType.KB_DRIFT_DETECTED,
                    {"unit_id": unit.id, "title": unit.title, "reason": reason},
                )
        return drifted

    def sync(self, *, bootstrap: bool = False) -> SyncReport:
        """Executes governed Batch Sync (+ optional Cold-Start Bootstrap) and Drift Check."""

        def _run_sync() -> SyncReport:
            report = SyncReport()
            self._retire_legacy_bootstrap_tier1(report)  # every sync (task 10.4), idempotent
            if bootstrap or self.store.status().total_active == 0:
                self._bootstrap_agents_md(report)

            for doc_file in self._safe_files(self.workspace_root / "docs", "*.md", report):
                self._ingest_markdown_file(doc_file, domain="docs", report=report)

            for plan_file in self._safe_files(self.workspace_root / ".luna" / "plans", "*.md", report):
                self._ingest_markdown_file(plan_file, domain="planning", report=report)

            for ticket_file in self._safe_files(self.workspace_root / ".luna" / "tickets", "*.json", report):
                self._ingest_ticket_file(ticket_file, report)

            for sess_file in self._safe_files(self.workspace_root / ".luna" / "sessions", "*.json", report):
                self._ingest_verified_session_file(sess_file, report)

            self._ingest_docsync_facts(report)
            report.drifted = self.check_drift()
            report.proposals_pending = len(self.store.list_proposals(limit=10_000))
            return report

        return self.watchdog.run_sync_in_subprocess(_run_sync, task_name="kb_worker_sync")

    def handle_event(self, event: BaseEvent) -> None:
        """Passive EventBus capture: distills high-signal events without silent Tier 1 writes."""
        payload = event.payload or {}

        if event.event_type == EventType.HITL_RESOLVED:
            action = str(getattr(event, "action", payload.get("action", ""))).lower()
            reason = str(getattr(event, "reason", payload.get("reason", ""))).strip()
            feedback = str(getattr(event, "feedback_text", payload.get("feedback_text", ""))).strip()
            text = feedback or reason
            if action in {"approve", "reject", "feedback"} and text:
                self._queue_proposal(
                    KBProposal(
                        proposed_tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                        doc_type=KnowledgeDocType.PRINCIPLE,
                        title=f"Owner Decision ({action}): {text[:72]}",
                        domain="governance",
                        problem=f"Derived from HITL {action} on session {event.session_id}",
                        content=text,
                        rationale=f"Passive capture from HITL_RESOLVED ({action})",
                        source_event=event.event_type.value,
                        source_ref=event.session_id,
                    ),
                    session_id=event.session_id,
                )
            return

        if event.event_type == EventType.TICKET_TRANSITIONED:
            ticket_id = str(payload.get("ticket_id", "")).strip()
            new_status = str(payload.get("to_status", payload.get("status", ""))).upper()
            title = str(payload.get("title", ticket_id)).strip()
            summary = str(payload.get("reason", payload.get("impact_summary", title))).strip()
            if ticket_id.startswith("CR-") and new_status in {"APPROVED", "APPLIED"}:
                # N3: `human_approved` only when the approval was verified by a signature. Any other channel
                # (self-declared CLI, MCP, an event without a channel) is `verified_evidence`, as in sync (5.4).
                approver_verified = str(payload.get("approval_channel", "")) in VERIFIED_CHANNELS
                unit = KnowledgeUnit(
                    tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
                    doc_type=KnowledgeDocType.DECISION_ADR,
                    trust_level=(
                        KnowledgeTrustLevel.HUMAN_APPROVED if approver_verified else KnowledgeTrustLevel.VERIFIED_EVIDENCE
                    ),
                    title=f"{ticket_id}: {title}",
                    domain="governance",
                    problem=title,
                    content=summary or title,
                    chosen=summary or title,
                    source_uri=f"event:ticket:{ticket_id}",
                )
                self.store.upsert_unit(unit, actor="human" if approver_verified else "worker")
                if summary:
                    self._queue_proposal(
                        KBProposal(
                            proposed_tier=KnowledgeTier.TIER_1_OWNER_PRINCIPLE,
                            doc_type=KnowledgeDocType.PRINCIPLE,
                            title=f"Principle from {ticket_id}",
                            domain="governance",
                            problem=title,
                            content=summary,
                            rationale=f"Passive capture from {ticket_id} ({new_status})",
                            source_event=event.event_type.value,
                            source_ref=ticket_id,
                        ),
                        session_id=event.session_id,
                    )
            return

        if event.event_type == EventType.PHASE_COMPLETED:
            # Hard gate against Memory Poisoning (C-07): block SELF_EVALUATED / UNVERIFIED
            trust = str(payload.get("trust_level", "unverified")).lower()
            if trust not in {"human_verified", "blind_reviewed"}:
                return
            phase_name = str(payload.get("phase", "unknown"))
            summary = str(payload.get("summary", "")).strip()
            if not summary:
                return
            unit = KnowledgeUnit(
                tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
                doc_type=KnowledgeDocType.SYSTEM_FACT,
                trust_level=KnowledgeTrustLevel.VERIFIED_EVIDENCE,
                title=f"Phase Completed ({phase_name}): {event.session_id}",
                domain="delivery",
                content=summary,
                source_uri=f"event:phase:{event.session_id}:{phase_name}",
            )
            self.store.upsert_unit(unit, actor="worker")

    def _queue_proposal(self, proposal: KBProposal, *, session_id: str) -> None:
        if self._batch_proposals_created >= self.max_proposals_per_batch:
            return
        saved, created = self.store.create_proposal(proposal)
        if created:
            self._batch_proposals_created += 1
            self._emit(
                EventType.KB_PROPOSAL_CREATED,
                {
                    "proposal_id": saved.proposal_id,
                    "title": saved.title,
                    "source_event": saved.source_event,
                    "source_ref": saved.source_ref,
                },
                session_id=session_id,
            )

    def add_decision(
        self,
        *,
        title: str,
        problem: str,
        chosen: str,
        rejected_alternatives: list[str] | None = None,
        revisit_when: str = "",
        domain: str = "architecture",
        content: str = "",
        tags: list[str] | None = None,
        synonyms: list[str] | None = None,
        actor: str = "human",
    ) -> KBWriteResult:
        """Manually records a governed ADR decision (Tier 2 human_approved)."""
        body = content.strip() or f"Problem: {problem}. Chosen: {chosen}."
        unit = KnowledgeUnit(
            tier=KnowledgeTier.TIER_2_SYSTEM_REALITY,
            doc_type=KnowledgeDocType.DECISION_ADR,
            trust_level=KnowledgeTrustLevel.HUMAN_APPROVED,
            title=title,
            domain=domain,
            problem=problem,
            content=body,
            chosen=chosen,
            rejected_alternatives=rejected_alternatives or [],
            revisit_when=revisit_when,
            tags=tags or ["adr", domain],
            synonyms=synonyms or [],
            source_uri=f"manual:adr:{title.strip().lower().replace(' ', '-')[:48]}",
        )
        return self.store.upsert_unit(unit, actor=actor, supersede_on_conflict=True)

    def add_external_ref(
        self,
        *,
        title: str,
        content: str,
        source_uri: str,
        domain: str = "external",
        problem: str = "",
        tags: list[str] | None = None,
        synonyms: list[str] | None = None,
    ) -> KBWriteResult:
        """Manually ingests an external market reference (Tier 4 untrusted_reference)."""
        unit = KnowledgeUnit(
            tier=KnowledgeTier.TIER_4_EXTERNAL_REF,
            doc_type=KnowledgeDocType.EXTERNAL_REF,
            trust_level=KnowledgeTrustLevel.EXTERNAL,
            title=title,
            domain=domain,
            problem=problem,
            content=content,
            tags=tags or ["external", domain],
            synonyms=synonyms or [],
            source_uri=source_uri,
        )
        return self.store.upsert_unit(unit, actor="worker")

    def compact(self, *, now: datetime | None = None) -> CompactReport:
        """Runs backup-protected compaction under WatchdogTimer."""
        return self.watchdog.run_sync_in_subprocess(
            lambda: self.store.compact(now=now),
            task_name="kb_worker_compact",
        )
