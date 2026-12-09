"""Bounded Rework Loop, Structured Critique-Rebuttal, Reflexion & HITL Checkpoint Engine.

Implements industry-proven patterns in pure headless Python (Ports & Adapters):
- Anthropic Evaluator-Optimizer Pattern: bounded iterative critique & revision.
- Google ADK LoopAgent: deterministic programmatic loop control with hard iteration cap.
- LangGraph Checkpointer & Reflexion: episodic failure memory + exact-phase resume.
- LangGraph HumanInTheLoopMiddleware: 4 standard human actions (approve, edit, feedback, reject).

Addresses Pain Points:
- O1/O2/O3: Replaces linear one-shot waterfall with bounded Critique-Rebuttal-Revision.
- A-02: Deterministic Circuit Breaker eliminates infinite agent rework loops.
- H10: Persistent HITLCheckpoint & HITLAction enable true pause/resume without re-running passed phases.
"""

from collections.abc import Sequence
from datetime import UTC, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field

from luna.core.session_models import HumanFeedbackEntry


class HITLAction(str, Enum):
    """Four standardized Human-in-the-Loop resolution actions."""
    APPROVE = "approve"
    EDIT = "edit"
    FEEDBACK = "feedback"
    REJECT = "reject"


class CritiqueSeverity(str, Enum):
    BLOCKER = "blocker"
    MAJOR = "major"
    MINOR = "minor"


class CritiqueItem(BaseModel):
    """Structured finding emitted by an adversarial reviewer for targeted producer rework."""
    item_id: str
    severity: CritiqueSeverity = CritiqueSeverity.BLOCKER
    target: str = "general"
    finding: str
    required_fix: str = ""


class ReworkRoundRecord(BaseModel):
    """Audit record of one Producer <-> Adversarial Reviewer iteration.

    Scores must be finite: a NaN written to the session file comes back as `null` and the session no longer
    loads (Requirement 21.6, task 26.4).
    """

    model_config = ConfigDict(allow_inf_nan=False)
    phase: str
    round_number: int
    producer_score: float = 1.0
    reviewer_score: float = 1.0
    approved: bool = False
    critiques: list[CritiqueItem] = Field(default_factory=list)
    recommendations: list[str] = Field(default_factory=list)
    reflexion_note: str = ""
    circuit_breaker_triggered: bool = False
    stop_reason: str = ""
    timestamp: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class HITLCheckpoint(BaseModel):
    """Serializable pause-and-resume checkpoint saved into SessionState."""
    checkpoint_id: str
    phase: str
    gate_type: str  # intake_gate | planning_gate | type1_door | dependency_audit
    title: str
    description: str
    options: list[str] = Field(default_factory=lambda: ["approve", "edit", "feedback", "reject"])
    debate_summary: str = ""
    pending: bool = True
    resolved_action: HITLAction | None = None
    resolved_by: str = ""
    resolved_reason: str = ""
    human_feedback: str = ""
    resolved_at: str | None = None


class ReworkCircuitBreaker:
    """Deterministic Python Circuit Breaker preventing infinite agent debate loops (A-02)."""

    @staticmethod
    def should_stop(
        rounds: list[ReworkRoundRecord],
        max_rounds: int = 2,
    ) -> tuple[bool, str]:
        """Evaluates whether a rework loop must terminate and escalate to HITL."""
        if not rounds:
            return False, ""

        latest = rounds[-1]
        if latest.approved:
            return True, "PASSED"

        if len(rounds) >= max_rounds:
            return True, f"MAX_ROUNDS_REACHED ({len(rounds)}/{max_rounds})"

        if len(rounds) >= 2:
            prev = rounds[-2]
            prev_blockers = {c.finding.strip().lower() for c in prev.critiques if c.severity == CritiqueSeverity.BLOCKER}
            curr_blockers = {c.finding.strip().lower() for c in latest.critiques if c.severity == CritiqueSeverity.BLOCKER}
            score_stagnated = latest.reviewer_score <= prev.reviewer_score
            blockers_not_reduced = len(curr_blockers) >= len(prev_blockers) and len(curr_blockers) > 0
            if score_stagnated and blockers_not_reduced:
                return True, (
                    f"STAGNATION_DETECTED (score {prev.reviewer_score:.2f} -> {latest.reviewer_score:.2f}, "
                    f"blockers {len(prev_blockers)} -> {len(curr_blockers)})"
                )

        return False, ""

    @staticmethod
    def build_reflexion_context(
        rounds: list[ReworkRoundRecord],
        human_feedback: Sequence[HumanFeedbackEntry] | None = None,
    ) -> str:
        """Builds episodic Reflexion feedback instructing Producer to fix or rebut each finding."""
        lines: list[str] = []

        if human_feedback:
            lines.append("=== PHẢN HỒI / BỔ SUNG TRỰC TIẾP TỪ CON NGƯỜI (ƯU TIÊN CAO NHẤT) ===")
            for idx, entry in enumerate(human_feedback, 1):
                action = entry.action or "feedback"
                text = entry.feedback or entry.reason or ""
                if text:
                    lines.append(f"{idx}. [{action.upper()}] {text}")
            lines.append("")

        if rounds:
            lines.append("=== BIÊN BẢN PHẢN BIỆN TỪ INDEPENDENT REVIEWER (BẮT BUỘC XỬ LÝ) ===")
            for r in rounds:
                lines.append(
                    f"--- Vòng {r.round_number} (Reviewer Score: {r.reviewer_score:.2f}, Approved: {r.approved}) ---"
                )
                for c in r.critiques:
                    fix_hint = f" | Yêu cầu sửa: {c.required_fix}" if c.required_fix else ""
                    lines.append(f"- [{c.item_id}][{c.severity.value.upper()}] {c.finding}{fix_hint}")
                if r.recommendations:
                    lines.append("Khuyến nghị: " + "; ".join(r.recommendations[:3]))
            lines.append(
                "\nCHỈ THỊ REWORK: Hãy khắc phục triệt để TẤT CẢ các mục BLOCKER/MAJOR ở trên "
                "(hoặc giải trình kỹ thuật rõ ràng nếu bác bỏ). KHÔNG lặp lại lỗi của vòng trước."
            )

        return "\n".join(lines).strip()

    @staticmethod
    def summarize_debate(rounds: list[ReworkRoundRecord]) -> str:
        """Formats a concise debate audit transcript for human operators at HITL."""
        if not rounds:
            return "Không có vòng phản biện nào."

        lines: list[str] = []
        for r in rounds:
            status = "APPROVED" if r.approved else "REJECTED"
            findings_preview = "; ".join(c.finding for c in r.critiques[:3]) or "Không có lỗi nghiêm trọng"
            lines.append(
                f"Vòng {r.round_number} [{r.phase}]: Producer={r.producer_score:.2f} | "
                f"Reviewer={r.reviewer_score:.2f} ({status}) — {findings_preview}"
            )
            if r.stop_reason:
                lines.append(f"  ↳ Circuit Breaker: {r.stop_reason}")
        return "\n".join(lines)
