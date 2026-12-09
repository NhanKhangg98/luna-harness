"""Shared recording of gate results on a session (Requirement 11.2, D17).

`break`, `test-live` and `verify-tests` (CLI and MCP) set `gate_results[...]` through this
function so every gate evaluation also emits a GateEvaluatedEvent with the gate name and
verdict. Verdicts are computed by the caller in pure Python (AGENTS.md principle 1).
"""
from __future__ import annotations

from collections.abc import Callable

from luna.core.events import BaseEvent, GateEvaluatedEvent
from luna.core.session_models import GateResult
from luna.core.state import SessionState


def record_gate_result(
    session: SessionState,
    gate_name: str,
    result: GateResult,
    *,
    verdict: str,
    score: float = 0.0,
    threshold: float = 0.0,
    summary: str = "",
    sink: Callable[[BaseEvent], None] | None = None,
) -> GateEvaluatedEvent:
    """Sets `session.gate_results[gate_name]` (with `verdict`) and emits the gate event to `sink`."""
    session.gate_results[gate_name] = result.model_copy(update={"verdict": verdict})
    event = GateEvaluatedEvent(
        session_id=session.session_id,
        gate_name=gate_name,
        passed=verdict == "PASS",
        score=float(score),
        threshold=float(threshold),
        summary=summary or f"{gate_name}: {verdict}",
        evidence={"verdict": verdict},
        payload={"gate": gate_name, "verdict": verdict},
    )
    if sink is not None:
        sink(event)
    return event


__all__ = ["record_gate_result"]
