"""Pydantic models of every `--json` output of Luna_CLI (Requirement 29.1, 29.2).

Each command with `--json` builds one of these models and prints it through `emit_model`
(`luna/adapters/cli/json_output.py`). `luna schema` publishes a JSON Schema per command from the same
models, so the published contract and the printed output cannot drift apart.

The models describe the shapes the commands already printed; they add no key and rename none. Wrappers
forbid unknown keys. A nested domain model (a ticket, a task, Session_State, a KB record) keeps its own
configuration, so the schema of that part is exactly the schema of the domain model.

Every command can also end in the shared error boundary (`luna/adapters/cli/errors.py`), whose output is
`ErrorEnvelope`; `COMMAND_OUTPUTS` lists the other shapes per command.
"""
from __future__ import annotations

import json
from typing import Any, ClassVar, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    SerializerFunctionWrapHandler,
    field_serializer,
    model_serializer,
)

from luna.capability.models import CapabilityManifest, SecurityFinding
from luna.core.docsync.manifest import Manifest
from luna.core.docsync.sync import CheckOutcome, SyncOutcome
from luna.core.kb.models import (
    CompactReport,
    KBContextPack,
    KBProposal,
    KBStatusReport,
    KBWriteResult,
)
from luna.core.kb.worker import SyncReport
from luna.core.session_models import TaskExecutionRecord
from luna.core.state import SessionState
from luna.core.tickets import BugTicket, ChangeRequest
from luna.phases.b5_breaker.models import SASTFinding

#: Version of the published `--json` contract. Raise it when a shape changes in a way a reader must notice.
OUTPUT_SCHEMA_VERSION = 1


class _Output(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---- errors ---------------------------------------------------------------------------------------------


class ErrorObject(_Output):
    """The error of a failed command: a stable code (docs/ERRORS.md), a message and optional details."""

    #: Keys printed only when they have a value (the commands never printed them as `null`).
    _OMIT_WHEN_NONE: ClassVar[frozenset[str]] = frozenset({"details", "reason"})

    code: str
    message: str
    details: dict[str, Any] | None = None
    reason: str | None = None

    @field_serializer("details")
    def _plain_details(self, details: dict[str, Any] | None) -> dict[str, Any] | None:
        # `details` may hold any value an exception carried (a Path, an enum...): printed as text, as before.
        return None if details is None else json.loads(json.dumps(details, default=str))

    @model_serializer(mode="wrap")
    def _drop_absent(self, handler: SerializerFunctionWrapHandler) -> dict[str, Any]:
        data: dict[str, Any] = handler(self)
        return {key: value for key, value in data.items() if not (key in self._OMIT_WHEN_NONE and value is None)}


class ErrorEnvelope(_Output):
    """`{"ok": false, "error": {...}}`: every failed command with `--json`, including the shared error boundary."""

    ok: Literal[False]
    error: ErrorObject


class CapabilityRejectError(ErrorObject):
    """`register-capability` adds the audit result next to the code when it refuses a capability."""

    _OMIT_WHEN_NONE: ClassVar[frozenset[str]] = frozenset(
        {"details", "reason", "license", "license_class", "score", "verdict", "findings"}
    )

    license: str | None = None
    license_class: str | None = None
    score: float | None = None
    verdict: str | None = None
    findings: list[SecurityFinding] | None = None


class CapabilityRejectEnvelope(_Output):
    ok: Literal[False]
    error: CapabilityRejectError


class DocsErrorOutput(_Output):
    """`luna docs check|sync|manifest` on a configuration error (exit 2); a shape of its own since CR-001."""

    status: Literal["error"]
    error_kind: str
    detail: str
    drifts: list[dict[str, Any]]


# ---- tasks and tickets (`luna task`, `luna cr`, `luna bug`) ----------------------------------------------


class TaskOutput(_Output):
    ok: Literal[True]
    session_id: str
    task: TaskExecutionRecord


class TaskInitOutput(_Output):
    ok: Literal[True]
    session_id: str
    count: int
    tasks: list[TaskExecutionRecord]


class TaskSummary(_Output):
    session_id: str
    total: int
    done: int
    in_progress: int
    blocked: int
    pending: int
    completion_percent: float


class TaskListOutput(_Output):
    ok: Literal[True]
    session_id: str
    summary: TaskSummary
    tasks: list[TaskExecutionRecord]


class ChangeRequestOutput(_Output):
    ok: Literal[True]
    ticket: ChangeRequest


class ChangeRequestListOutput(_Output):
    ok: Literal[True]
    count: int
    tickets: list[ChangeRequest]


class BugOutput(_Output):
    ok: Literal[True]
    ticket: BugTicket


class BugListOutput(_Output):
    ok: Literal[True]
    count: int
    tickets: list[BugTicket]


# ---- sessions (`luna sessions`, `luna show`) ---------------------------------------------------------------


class SessionSummary(_Output):
    session_id: str
    title: str
    status: str
    current_phase: str
    updated_at: str


class SessionListOutput(_Output):
    ok: Literal[True]
    count: int
    sessions: list[SessionSummary]


class SessionDeleteOutput(_Output):
    ok: Literal[True]
    deleted: str
    forced: bool


class TaskCounts(_Output):
    total: int
    done: int
    in_progress: int
    blocked: int
    pending: int


class TelemetrySummary(_Output):
    calls: int
    models: list[str]
    prompt_tokens: int
    output_tokens: int
    thought_tokens: int
    total_tokens: int
    estimated_cost_usd: float
    avg_latency_ms: float


class ShowOutput(_Output):
    ok: Literal[True]
    session: SessionState
    task_summary: TaskCounts
    open_tickets: list[ChangeRequest | BugTicket]
    telemetry: TelemetrySummary | None
    event_count: int


# ---- verification and capability (`luna break`, `luna register-capability`) -------------------------------


class BreakOutput(_Output):
    ok: Literal[True]
    file: str
    robustness_score: float
    verdict: str
    threshold: float
    rules_checked: int
    rule_groups: dict[str, int]
    critical_count: int
    high_count: int
    findings: list[SASTFinding]


class CapabilityRegisterOutput(_Output):
    ok: Literal[True]
    capability: CapabilityManifest
    path: str


# ---- Doc-Sync (`luna docs`) ---------------------------------------------------------------------------------


class DocsCheckOutput(CheckOutcome):
    model_config = ConfigDict(extra="forbid")


class DocsSyncOutput(SyncOutcome):
    model_config = ConfigDict(extra="forbid")


class DocsManifestOutput(_Output):
    status: Literal["ok"]
    manifest: Manifest
    output: str


# ---- Knowledge Base (`luna kb`) -----------------------------------------------------------------------------


class KbSyncOutput(_Output):
    ok: Literal[True]
    db_path: str
    report: SyncReport


class KbSearchOutput(_Output):
    ok: Literal[True]
    pack: KBContextPack


class KbInboxOutput(_Output):
    ok: Literal[True]
    count: int
    proposals: list[KBProposal]


class KbAcceptOutput(_Output):
    ok: Literal[True]
    proposal: KBProposal
    write_result: KBWriteResult | None


class KbDismissOutput(_Output):
    ok: Literal[True]
    proposal: KBProposal


class KbWriteOutput(_Output):
    ok: Literal[True]
    write_result: KBWriteResult


class KbCompactOutput(_Output):
    ok: Literal[True]
    report: CompactReport


class KbStatusOutput(_Output):
    ok: Literal[True]
    status: KBStatusReport


# ---- approver (`luna approver show`) --------------------------------------------------------------------------


class ApproverEntry(_Output):
    label: str
    fingerprint: str


class ApproverShowOutput(_Output):
    ok: Literal[True]
    approvers_file: str
    approvers: list[ApproverEntry]
    ci_pin: str
    pinned: bool = False
    pinned_fingerprints: list[str] = Field(default_factory=list)
    registry_sha256: str = ""
    registry_changed: bool = False
    warnings: list[str] = Field(default_factory=list)


# ---- registry -----------------------------------------------------------------------------------------------

_CR = (ChangeRequestOutput,)
_BUG = (BugOutput,)
_TASK = (TaskOutput,)

#: Every command with `--json` and the shapes it prints besides `ErrorEnvelope` (which every command can print).
COMMAND_OUTPUTS: dict[str, tuple[type[BaseModel], ...]] = {
    "approver show": (ApproverShowOutput,),
    "break": (BreakOutput,),
    "bug close": _BUG,
    "bug create": _BUG,
    "bug list": (BugListOutput,),
    "bug show": _BUG,
    "bug start": _BUG,
    "bug triage": _BUG,
    "bug verify": _BUG,
    "cr apply": _CR,
    "cr approve": _CR,
    "cr assess": _CR,
    "cr create": _CR,
    "cr list": (ChangeRequestListOutput,),
    "cr reject": _CR,
    "cr show": _CR,
    "docs check": (DocsCheckOutput, DocsErrorOutput),
    "docs manifest": (DocsManifestOutput, DocsErrorOutput),
    "docs sync": (DocsSyncOutput, DocsErrorOutput),
    "kb accept": (KbAcceptOutput,),
    "kb add-decision": (KbWriteOutput,),
    "kb add-ref": (KbWriteOutput,),
    "kb compact": (KbCompactOutput,),
    "kb dismiss": (KbDismissOutput,),
    "kb inbox": (KbInboxOutput,),
    "kb search": (KbSearchOutput,),
    "kb status": (KbStatusOutput,),
    "kb sync": (KbSyncOutput,),
    "register-capability": (CapabilityRegisterOutput, CapabilityRejectEnvelope),
    "sessions": (SessionListOutput, SessionDeleteOutput),
    "show": (ShowOutput,),
    "task add": _TASK,
    "task block": _TASK,
    "task done": _TASK,
    "task init": (TaskInitOutput,),
    "task list": (TaskListOutput,),
    "task start": _TASK,
}


def output_models(command: str) -> tuple[type[BaseModel], ...]:
    """Every shape `luna <command> --json` can print, the shared `ErrorEnvelope` last."""
    return (*COMMAND_OUTPUTS[command], ErrorEnvelope)


__all__ = [
    "COMMAND_OUTPUTS",
    "OUTPUT_SCHEMA_VERSION",
    "ApproverEntry",
    "ApproverShowOutput",
    "BreakOutput",
    "BugListOutput",
    "BugOutput",
    "CapabilityRegisterOutput",
    "CapabilityRejectEnvelope",
    "CapabilityRejectError",
    "ChangeRequestListOutput",
    "ChangeRequestOutput",
    "DocsCheckOutput",
    "DocsErrorOutput",
    "DocsManifestOutput",
    "DocsSyncOutput",
    "ErrorEnvelope",
    "ErrorObject",
    "KbAcceptOutput",
    "KbCompactOutput",
    "KbDismissOutput",
    "KbInboxOutput",
    "KbSearchOutput",
    "KbStatusOutput",
    "KbSyncOutput",
    "KbWriteOutput",
    "SessionDeleteOutput",
    "SessionListOutput",
    "SessionSummary",
    "ShowOutput",
    "TaskCounts",
    "TaskInitOutput",
    "TaskListOutput",
    "TaskOutput",
    "TaskSummary",
    "TelemetrySummary",
    "output_models",
]
