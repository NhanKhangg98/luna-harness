"""BL-23: ZeroTrustDLP.sanitize is linear in the number of matches, not quadratic."""

from __future__ import annotations

import re
import time

import pytest

from luna.core.security.dlp import ZeroTrustDLP

PRIVATE_KEY_HEADER = "-----BEGIN PRIVATE KEY-----"
TIME_BUDGET_S = 1.0


def _only(entity: str) -> ZeroTrustDLP:
    dlp = ZeroTrustDLP()
    dlp.patterns = {entity: ZeroTrustDLP.PATTERNS[entity]}
    return dlp


# Backlog BL-23 measured 0.77 s at 400k, 3.3 s at 800k, and 51 s at 1.6M chars on repeated headers
# because sanitize() rebuilt the full string per match. Linear piece-join must stay well under 1 s
# even at 1.6M chars (~59k matches).
@pytest.mark.parametrize("length", [400_000, 1_600_000])
def test_many_private_key_matches_stay_linear(length: int) -> None:
    text = (PRIVATE_KEY_HEADER * (length // len(PRIVATE_KEY_HEADER) + 1))[:length]
    assert len(text) == length
    start = time.perf_counter()
    result = _only("PRIVATE_KEY").sanitize(text)
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"PRIVATE_KEY sanitize on {length} chars took {elapsed:.3f} s"
    assert result.redacted_count > 10_000


def test_many_email_matches_stay_linear() -> None:
    unit = "u@example.com "
    count = 30_000  # 420k chars, 30,000 matches
    text = unit * count
    start = time.perf_counter()
    result = _only("EMAIL").sanitize(text)
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"EMAIL sanitize on {count} matches took {elapsed:.3f} s"
    assert result.redacted_count == count
    assert "u@example.com" not in result.clean_text
    assert result.clean_text == "[REDACTED_EMAIL] " * count


def test_mixed_valid_and_non_luhn_credit_cards_preserve_surrounding_text() -> None:
    # 4111-1111-1111-1111 passes Luhn; 4111-1111-1111-1112 fails Luhn and must stay untouched.
    raw = "order=4111-1111-1111-1112 card1=4111-1111-1111-1111 ref=4111-1111-1111-1113 card2=4111 1111 1111 1111 end"
    result = ZeroTrustDLP().sanitize(raw)
    assert result.redacted_count == 2
    assert result.clean_text == (
        "order=4111-1111-1111-1112 card1=[REDACTED_CREDIT_CARD] "
        "ref=4111-1111-1111-1113 card2=[REDACTED_CREDIT_CARD] end"
    )
    assert [i.entity_type for i in result.items] == ["CREDIT_CARD", "CREDIT_CARD"]


def test_non_luhn_numbers_only_return_verbatim_with_zero_redactions() -> None:
    raw = "order 4111-1111-1111-1112 and batch 4111-1111-1111-1113"
    result = ZeroTrustDLP().sanitize(raw)
    assert result.redacted_count == 0
    assert result.items == []
    assert result.clean_text == raw


def test_multiple_capturing_group_matches_keep_exact_boundaries_and_order() -> None:
    raw = (
        "https://api.test/a?key=secretAlpha1&token=secretBeta2 "
        "CCCD: 012345678901 and CMND 987654321"
    )
    result = ZeroTrustDLP().sanitize(raw)
    assert result.clean_text == (
        "https://api.test/a?key=[REDACTED_URL_SECRET]&token=[REDACTED_URL_SECRET] "
        "CCCD: [REDACTED_VN_CCCD] and CMND [REDACTED_VN_CCCD]"
    )
    assert [i.preview for i in result.items] == ["se...a1", "se...a2", "01...01", "98...21"]


def test_custom_pattern_with_unmatched_optional_group1_falls_back_to_full_match() -> None:
    # When group(1) is optional and unmatched while group(2) matched, lastindex is 2 and start(1) is -1.
    dlp = ZeroTrustDLP(custom_patterns={"CUSTOM_TOK": re.compile(r"(OPT_)?(TOK_[0-9]{6})")})
    result = dlp.sanitize("prefix TOK_123456 suffix")
    assert result.redacted_count == 1
    assert result.clean_text == "prefix [REDACTED_CUSTOM_TOK] suffix"
