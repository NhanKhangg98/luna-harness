"""Req 16.5-16.9 (D22): property tests for the Intake_Scaffold (deterministic Readiness Gate)."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from luna.adapters.llm.base import BaseLLMProvider
from luna.core.events import EventBus
from luna.phases.b0_intake.analyzer import IntakeAnalyzer
from luna.phases.b0_intake.models import (
    DIMENSION_WEIGHTS,
    DimensionScore,
    IntakeAnalysisResult,
    IntakeVerdict,
)

MAX_EXAMPLES = 100
THRESHOLD = 3.5
KEYS = list(DIMENSION_WEIGHTS)

scores = st.floats(min_value=1.0, max_value=5.0, allow_nan=False, allow_infinity=False)
# Items may be blank: the scaffold ignores blank strings when it counts evidence and gaps.
items = st.lists(st.sampled_from(["", "  ", "login flow", "VAT 10%", "retry 3 times", "role: admin"]), max_size=6)


def _dimension(key: str, score: float, captured: list[str], gaps: list[str]) -> DimensionScore:
    return DimensionScore(dimension_key=key, dimension_name=key, score=score, captured=captured, gaps=gaps)


@st.composite
def full_results(draw) -> list[DimensionScore]:
    return [_dimension(k, draw(scores), draw(items), draw(items)) for k in KEYS]


def _analyzer() -> IntakeAnalyzer:
    # The scaffold never calls the model; a stub keeps the constructor from building a real provider.
    return IntakeAnalyzer(llm=_Stub(), event_bus=EventBus(), threshold=THRESHOLD)


class _Stub(BaseLLMProvider):
    async def generate(self, *args, **kwargs):  # pragma: no cover
        raise AssertionError("not called")

    async def generate_structured(self, *args, **kwargs):  # pragma: no cover
        raise AssertionError("not called")


def _evaluate(dims: list[DimensionScore]) -> tuple[IntakeAnalysisResult, dict[str, float]]:
    """Runs the scaffold; returns the result and the effective (post-cap) score of each dimension."""
    analyzer = _analyzer()
    result = analyzer.evaluate_verdict_sync(
        IntakeAnalysisResult(topic="t", dimensions=[d.model_copy(deep=True) for d in dims])
    )
    effective = analyzer.event_bus.history[-1].evidence["dimension_scores"]
    return result, effective


# ---- 16.5 ---------------------------------------------------------------------------------
@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(dims=full_results())
def test_weighted_score_in_range_and_verdict_matches_thresholds(dims: list[DimensionScore]) -> None:
    result, _ = _evaluate(dims)
    assert 1.0 <= result.weighted_score <= 5.0
    if result.weighted_score >= THRESHOLD:
        assert result.verdict == IntakeVerdict.PASS
    elif result.weighted_score >= 2.5:
        assert result.verdict == IntakeVerdict.WARN
    else:
        assert result.verdict == IntakeVerdict.FAIL


# ---- 16.6, 16.7: the two caps --------------------------------------------------------------
@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(
    dims=full_results(),
    index=st.integers(min_value=0, max_value=len(KEYS) - 1),
    score=st.floats(min_value=3.5, max_value=5.0, allow_nan=False),
    gaps=items,
)
def test_high_score_with_empty_captured_is_capped_at_2(
    dims: list[DimensionScore], index: int, score: float, gaps: list[str]
) -> None:
    dims[index] = _dimension(KEYS[index], score, [], gaps)
    _, effective = _evaluate(dims)
    assert effective[KEYS[index]] <= 2.0


@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(
    dims=full_results(),
    index=st.integers(min_value=0, max_value=len(KEYS) - 1),
    score=st.floats(min_value=4.0, max_value=5.0, allow_nan=False),
    captured=items,
    gaps=st.lists(st.sampled_from(["no SLA", "no error codes", "who approves?", "limits?"]), min_size=3, max_size=6),
)
def test_high_score_with_three_gaps_is_capped_at_3(
    dims: list[DimensionScore], index: int, score: float, captured: list[str], gaps: list[str]
) -> None:
    dims[index] = _dimension(KEYS[index], score, captured, gaps)
    _, effective = _evaluate(dims)
    assert effective[KEYS[index]] <= 3.0


# ---- 16.8: a missing dimension counts as 1.0 -----------------------------------------------
@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(dims=full_results(), drop=st.integers(min_value=0, max_value=len(KEYS) - 1))
def test_missing_dimension_counts_as_1(dims: list[DimensionScore], drop: int) -> None:
    without = [d for i, d in enumerate(dims) if i != drop]
    with_one = [*without, _dimension(KEYS[drop], 1.0, ["x"], [])]  # 1.0 is below both caps
    missing_result, _ = _evaluate(without)
    one_result, _ = _evaluate(with_one)
    assert missing_result.weighted_score == one_result.weighted_score
    assert missing_result.verdict != IntakeVerdict.PASS  # a missing dimension can never pass


# ---- 16.9: monotonic in each dimension -----------------------------------------------------
def _pair_strategy():
    return st.tuples(
        full_results(),
        st.integers(min_value=0, max_value=len(KEYS) - 1),
        scores,
        scores,
    )


def _lower_never_raises(dims: list[DimensionScore], index: int, a: float, b: float) -> None:
    low, high = sorted((a, b))
    keep = dims[index]
    low_dims = [*dims[:index], _dimension(keep.dimension_key, low, keep.captured, keep.gaps), *dims[index + 1 :]]
    high_dims = [*dims[:index], _dimension(keep.dimension_key, high, keep.captured, keep.gaps), *dims[index + 1 :]]
    low_result, _ = _evaluate(low_dims)
    high_result, _ = _evaluate(high_dims)
    assert low_result.weighted_score <= high_result.weighted_score, (low, high, keep.captured, keep.gaps)


@pytest.mark.xfail(
    strict=True,
    reason="BL-11: the caps make the score drop at 3.5 (empty captured) and 4.0 (3+ gaps): a claim of "
    "3.5 scores 2.0, below an honest 3.4. Whether that is intended is the Owner's call.",
)
@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(pair=_pair_strategy())
def test_lower_dimension_score_never_raises_weighted_score(pair) -> None:
    _lower_never_raises(*pair)


def test_cap_cliff_counterexample_is_real() -> None:
    """Pins the counterexample of BL-11 so the xfail above cannot pass for the wrong reason."""
    base = [_dimension(k, 4.0, ["x"], []) for k in KEYS]
    honest = [_dimension(KEYS[0], 3.4, [], []), *base[1:]]
    claimed = [_dimension(KEYS[0], 3.5, [], []), *base[1:]]
    honest_result, _ = _evaluate(honest)
    claimed_result, _ = _evaluate(claimed)
    assert honest_result.weighted_score > claimed_result.weighted_score


@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(
    dims=full_results(),
    index=st.integers(min_value=0, max_value=len(KEYS) - 1),
    a=scores,
    b=scores,
)
def test_lower_dimension_score_never_raises_weighted_score_where_no_cap_applies(
    dims: list[DimensionScore], index: int, a: float, b: float
) -> None:
    """The same property on the part of the domain with no cliff: evidence present, no gaps."""
    dims[index] = _dimension(KEYS[index], 1.0, ["evidence"], [])
    _lower_never_raises(dims, index, a, b)
