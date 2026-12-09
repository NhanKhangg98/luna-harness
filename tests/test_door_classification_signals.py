"""2B + 2C: a plan is Type-1 on deterministic signals too, not only on the two lists the planning model fills in.

The cases are written as ways a plan could try to get through as Type-2: leave `data_model_changes` and
`api_contracts` empty and describe the risky part somewhere else.
"""

from __future__ import annotations

import unicodedata

import pytest
from hypothesis import given
from hypothesis import strategies as st

from luna.agents.delivery_manager import BezosDoorType, DeliveryManager
from luna.phases.b0_planning.door_signals import (
    MIN_OVERVIEW_CHARS,
    THIN_PLAN_REASON,
    TYPE1_TEXT_SIGNALS,
    is_thin_plan,
    type1_signal_reasons,
)
from luna.phases.b0_planning.models import APIContract, DataModelChange, PlanningSpec, PlanTask

OVERVIEW = "Refactor math calculations into separate helper class"  # 53 chars, no signal
BENIGN_WORDS = ["refactor", "helper", "logging", "rename", "format", "cache", "metrics", "button", "colour", "layout"]


def _task(title: str = "Extract calculate_interest helper", layer: str = "core", criteria: list[str] | None = None) -> PlanTask:
    return PlanTask(task_id="TASK-01", title=title, layer=layer, acceptance_criteria=criteria or ["All existing unit tests pass"])


def _plan(**overrides) -> PlanningSpec:
    base = {"feature_name": "Internal Refactor", "architecture_overview": OVERVIEW, "tasks_breakdown": [_task()]}
    base.update(overrides)
    return PlanningSpec(**base)


def _door(plan: PlanningSpec) -> BezosDoorType:
    return DeliveryManager.classify_decision_door(plan)[0]


def test_control_a_benign_internal_plan_is_still_type_2() -> None:
    door, reasons = DeliveryManager.classify_decision_door(_plan())
    assert door == BezosDoorType.TYPE_2_TWO_WAY
    assert reasons == ["Kế hoạch hoàn toàn nội bộ, có thể rollback tức thì."]


@pytest.mark.parametrize("layer", ["db", "api", "DB", " Api "])
def test_a_db_or_api_layer_task_makes_the_plan_type_1_even_with_empty_lists(layer: str) -> None:
    plan = _plan(tasks_breakdown=[_task(layer=layer)])
    assert not plan.data_model_changes and not plan.api_contracts
    door, reasons = DeliveryManager.classify_decision_door(plan)
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any("TASK-01" in r and layer.strip().lower() in r for r in reasons)


@pytest.mark.parametrize("layer", ["core", "ui", "CORE", " Ui "])
def test_core_and_ui_layers_alone_do_not_raise_the_door(layer: str) -> None:
    assert _door(_plan(tasks_breakdown=[_task(layer=layer)])) == BezosDoorType.TYPE_2_TWO_WAY


@pytest.mark.parametrize("layer", ["", "database", "data", "backend", "infra", "auth"])
def test_an_unknown_layer_raises_the_door(layer: str) -> None:
    """`layer` is free text from the planning model: only core/ui are trusted to be reversible (fail closed)."""
    door, reasons = DeliveryManager.classify_decision_door(_plan(tasks_breakdown=[_task(layer=layer)]))
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any("TASK-01" in r and "lớp lạ" in r for r in reasons)


# ---- the original requirement and Unicode normalization ------------------------------------------------------
def test_a_signal_in_the_original_requirement_raises_a_plan_that_rephrased_it() -> None:
    door, reasons = DeliveryManager.classify_decision_door(_plan(), "Đổi cơ chế đăng nhập cho cửa hàng")
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any(r.startswith("Yêu cầu gốc nhắc tới") and "Auth" in r for r in reasons)


def test_a_benign_requirement_keeps_a_benign_plan_type_2() -> None:
    assert DeliveryManager.classify_decision_door(_plan(), "Tách hàm tính lãi ra helper")[0] == BezosDoorType.TYPE_2_TWO_WAY


@pytest.mark.parametrize("phrase", ["đổi cơ chế xác thực", "thêm bước đăng nhập", "sửa phân quyền người dùng"])
def test_vietnamese_with_detached_diacritics_still_matches(phrase: str) -> None:
    nfd = unicodedata.normalize("NFD", phrase)
    assert nfd != phrase
    assert _door(_plan(architecture_overview=f"{OVERVIEW}; {nfd}")) == BezosDoorType.TYPE_1_ONE_WAY
    assert DeliveryManager.classify_decision_door(_plan(), nfd)[0] == BezosDoorType.TYPE_1_ONE_WAY


AUTH_PHRASES = [
    "add login with JWT",
    "change the password reset flow",
    "new RBAC permissions for admins",
    "switch to OAuth2",
    "rotate credentials",
    "đổi cơ chế xác thực",
    "thêm bước đăng nhập",
    "sửa phân quyền người dùng",
]


@pytest.mark.parametrize("phrase", AUTH_PHRASES)
@pytest.mark.parametrize("field", ["feature_name", "overview", "task_title", "criteria", "edge_case", "done"])
def test_an_auth_phrase_in_any_free_text_field_makes_the_plan_type_1(phrase: str, field: str) -> None:
    plan = {
        "feature_name": lambda: _plan(feature_name=phrase),
        "overview": lambda: _plan(architecture_overview=f"{OVERVIEW}; {phrase}"),
        "task_title": lambda: _plan(tasks_breakdown=[_task(title=phrase)]),
        "criteria": lambda: _plan(tasks_breakdown=[_task(criteria=[phrase])]),
        "edge_case": lambda: _plan(edge_cases=[phrase]),
        "done": lambda: _plan(definition_of_done=[phrase]),
    }[field]()
    assert not plan.data_model_changes and not plan.api_contracts
    door, reasons = DeliveryManager.classify_decision_door(plan)
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any("Auth" in r for r in reasons)


@pytest.mark.parametrize(
    "phrase",
    ["run the schema migration", "alter table orders", "migrate the data", "di chuyển dữ liệu sang bảng mới"],
)
def test_a_schema_or_migration_phrase_makes_the_plan_type_1(phrase: str) -> None:
    door, reasons = DeliveryManager.classify_decision_door(_plan(architecture_overview=f"{OVERVIEW}; {phrase}"))
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any("migration" in r for r in reasons)


@pytest.mark.parametrize("phrase", ["expose a public API", "this is a breaking change", "update the OpenAPI file", "new webhook"])
def test_a_public_contract_phrase_makes_the_plan_type_1(phrase: str) -> None:
    door, reasons = DeliveryManager.classify_decision_door(_plan(architecture_overview=f"{OVERVIEW}; {phrase}"))
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert any("API công khai" in r for r in reasons)


@pytest.mark.parametrize(
    "benign",
    ["the author of the helper", "the authority class", "rename the colour palette", "add a logging line", "format dates", "tweak a button"],
)
def test_words_that_only_look_like_signals_do_not_raise_the_door(benign: str) -> None:
    assert _door(_plan(architecture_overview=f"{OVERVIEW}; {benign}")) == BezosDoorType.TYPE_2_TWO_WAY


def test_the_two_lists_the_model_fills_in_still_decide_as_before() -> None:
    with_db = _plan(data_model_changes=[DataModelChange(entity_name="orders", change_type="alter", fields=["a: int"])])
    with_api = _plan(api_contracts=[APIContract(method="GET", endpoint="/x", description="d")])
    assert _door(with_db) == BezosDoorType.TYPE_1_ONE_WAY
    assert _door(with_api) == BezosDoorType.TYPE_1_ONE_WAY


# ---- 2C: a plan too thin to classify is Type-1 ---------------------------------------------------------------


def test_a_plan_without_any_task_is_type_1() -> None:
    plan = _plan(tasks_breakdown=[])
    door, reasons = DeliveryManager.classify_decision_door(plan)
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert THIN_PLAN_REASON in reasons


def test_an_empty_plan_cannot_pass_as_type_2() -> None:
    door, reasons = DeliveryManager.classify_decision_door(PlanningSpec(feature_name="x", architecture_overview=""))
    assert door == BezosDoorType.TYPE_1_ONE_WAY
    assert THIN_PLAN_REASON in reasons


def test_the_overview_boundary_is_exact() -> None:
    short = "a" * (MIN_OVERVIEW_CHARS - 1)
    exact = "a" * MIN_OVERVIEW_CHARS
    assert is_thin_plan(_plan(architecture_overview=short)) is True
    assert is_thin_plan(_plan(architecture_overview=exact)) is False
    assert _door(_plan(architecture_overview=short)) == BezosDoorType.TYPE_1_ONE_WAY
    assert _door(_plan(architecture_overview=exact)) == BezosDoorType.TYPE_2_TWO_WAY


def test_whitespace_padding_does_not_make_a_thin_overview_long() -> None:
    assert is_thin_plan(_plan(architecture_overview="ok" + " " * 200)) is True


# ---- properties -------------------------------------------------------------------------------------------


words = st.lists(st.sampled_from(BENIGN_WORDS), min_size=0, max_size=8).map(" ".join)


def _inject(text: str, signal: str, position: int) -> str:
    parts = text.split(" ") if text else []
    parts.insert(min(position, len(parts)), signal)
    return " ".join(parts)


SIGNAL_SAMPLES = ["login", "JWT", "password", "migration", "schema", "webhook", "openapi", "xác thực", "phân quyền"]


@given(filler=words, signal=st.sampled_from(SIGNAL_SAMPLES), position=st.integers(0, 10), field=st.integers(0, 3))
def test_property_a_signal_anywhere_in_a_non_thin_plan_makes_it_type_1(filler: str, signal: str, position: int, field: int) -> None:
    text = _inject(f"{OVERVIEW} {filler}", signal, position)
    plan = [
        _plan(architecture_overview=text),
        _plan(feature_name=text),
        _plan(tasks_breakdown=[_task(title=text)]),
        _plan(edge_cases=[text]),
    ][field]
    assert not is_thin_plan(plan)
    assert _door(plan) == BezosDoorType.TYPE_1_ONE_WAY


@given(filler=words, extra=words)
def test_property_benign_words_never_raise_the_door_of_a_non_thin_plan(filler: str, extra: str) -> None:
    plan = _plan(architecture_overview=f"{OVERVIEW} {filler}", edge_cases=[extra], tasks_breakdown=[_task(title=f"do {extra}")])
    assert _door(plan) == BezosDoorType.TYPE_2_TWO_WAY


@given(layer=st.sampled_from(["db", "api", "DB", "Api"]), filler=words)
def test_property_a_db_or_api_task_beats_any_amount_of_benign_text(layer: str, filler: str) -> None:
    assert _door(_plan(architecture_overview=f"{OVERVIEW} {filler}", tasks_breakdown=[_task(layer=layer)])) == BezosDoorType.TYPE_1_ONE_WAY


def test_every_signal_pattern_is_exercised_by_a_sample() -> None:
    labels = {label for label, _ in TYPE1_TEXT_SIGNALS}
    seen = {reason.split(": ")[0].removeprefix("Kế hoạch nhắc tới ") for reason in type1_signal_reasons(
        _plan(architecture_overview=f"{OVERVIEW}; login; schema; public api")
    ) if reason.startswith("Kế hoạch nhắc tới")}
    assert seen == labels
