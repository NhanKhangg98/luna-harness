"""Deterministic signals that a technical plan is a Type-1 (one-way) door (A-06).

`DeliveryManager.classify_decision_door` used to look only at `data_model_changes` and `api_contracts`, two lists the
planning model fills in. A plan that left them empty was Type-2 and ran on without a human checkpoint. These signals
are computed in Python from other parts of the plan, and they can only RAISE the door to Type-1, never lower it.

They raise the cost of getting a risky plan through as Type-2; they do not make it impossible. Words are not
deterministic, so a plan that avoids every keyword still passes. Say so wherever this is documented.
"""

from __future__ import annotations

import re

from luna.phases.b0_planning.models import PlanningSpec

#: Task layers that always mean a one-way change (`PlanTask.layer`: core, api, db or ui).
TYPE1_LAYERS: frozenset[str] = frozenset({"db", "api"})

#: A plan with no task, or with a shorter overview than this, says too little to be classified (fail closed).
MIN_OVERVIEW_CHARS = 30

#: (label, pattern). Whole words only, so "author" or "authority" are not "auth". Vietnamese terms are included
#: because requirements are often written in Vietnamese.
TYPE1_TEXT_SIGNALS: tuple[tuple[str, re.Pattern[str]], ...] = (
    (
        "xác thực / phân quyền (Auth)",
        re.compile(
            r"\b(?:auth|authn|authz|authenticat\w*|authoriz\w*|oauth2?|sso|jwt|rbac|acl|login|logout|"
            r"password|passwd|credentials?|permissions?|access control)\b"
            r"|xác thực|đăng nhập|phân quyền|mật khẩu|quyền truy cập",
            re.IGNORECASE,
        ),
    ),
    (
        "migration / thay đổi schema",
        re.compile(
            r"\b(?:migrat(?:e|es|ed|ion|ions)|schema|ddl|alter table|drop table|drop column)\b"
            r"|di chuyển dữ liệu|cấu trúc bảng",
            re.IGNORECASE,
        ),
    ),
    (
        "hợp đồng API công khai / thay đổi phá vỡ",
        re.compile(
            r"\b(?:public api|breaking change|openapi|swagger|webhook)\b|api công khai",
            re.IGNORECASE,
        ),
    ),
)

THIN_PLAN_REASON = (
    "Không đủ thông tin để phân loại (kế hoạch không có task nào hoặc phần tổng quan quá ngắn): "
    "coi là Type-1 theo hướng an toàn"
)


def _scanned_text(plan: PlanningSpec) -> str:
    """Every free-text field of the plan the model wrote, joined; entities and endpoints included."""
    parts: list[str] = [plan.feature_name, plan.architecture_overview]
    for task in plan.tasks_breakdown:
        parts.append(task.title)
        parts.extend(task.acceptance_criteria)
    for api in plan.api_contracts:
        parts.extend([api.endpoint, api.description])
    for change in plan.data_model_changes:
        parts.extend([change.entity_name, *change.fields, *change.constraints])
    parts.extend(plan.edge_cases)
    parts.extend(plan.definition_of_done)
    return "\n".join(p for p in parts if p)


def is_thin_plan(plan: PlanningSpec) -> bool:
    """2C: not enough in the plan to tell whether it is reversible."""
    return not plan.tasks_breakdown or len(plan.architecture_overview.strip()) < MIN_OVERVIEW_CHARS


def type1_signal_reasons(plan: PlanningSpec) -> list[str]:
    """Reasons (Vietnamese, for the checkpoint text) the deterministic signals give for Type-1; empty when none."""
    reasons: list[str] = []
    for task in plan.tasks_breakdown:
        layer = task.layer.strip().lower()
        if layer in TYPE1_LAYERS:
            reasons.append(f"Task {task.task_id} thuộc lớp '{layer}' (thay đổi dữ liệu hoặc hợp đồng API)")
    text = _scanned_text(plan)
    for label, pattern in TYPE1_TEXT_SIGNALS:
        found = sorted({m.group(0).lower() for m in pattern.finditer(text)})
        if found:
            reasons.append(f"Kế hoạch nhắc tới {label}: {', '.join(found[:5])}")
    if is_thin_plan(plan):
        reasons.append(THIN_PLAN_REASON)
    return reasons


__all__ = [
    "MIN_OVERVIEW_CHARS",
    "THIN_PLAN_REASON",
    "TYPE1_LAYERS",
    "TYPE1_TEXT_SIGNALS",
    "is_thin_plan",
    "type1_signal_reasons",
]
