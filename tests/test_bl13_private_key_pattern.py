"""BL-13: the PRIVATE_KEY pattern bounds its body, so repeated headers without an END stay fast."""

from __future__ import annotations

import time

import pytest

from luna.core.security.dlp import ZeroTrustDLP

HEADER = "-----BEGIN PRIVATE KEY-----"
TIME_BUDGET_S = 1.0
BODY_LIMIT = 16384


def _only_private_key() -> ZeroTrustDLP:
    dlp = ZeroTrustDLP()
    dlp.patterns = {"PRIVATE_KEY": ZeroTrustDLP.PATTERNS["PRIVATE_KEY"]}
    return dlp


def _key(kind: str, body_length: int) -> str:
    body = ("A" * 63 + "\n") * (body_length // 64)
    return f"-----BEGIN {kind}PRIVATE KEY-----\n{body}-----END {kind}PRIVATE KEY-----"


# 80k is the size the backlog measured (1.1 s before). 400k tells apart a pattern that is only bounded
# (about 3 s: every header still scans 16384 characters) from one that also stops at the next header.
@pytest.mark.parametrize("length", [80_000, 400_000])
def test_repeated_headers_without_end_finish_within_budget(length: int) -> None:
    text = (HEADER * (length // len(HEADER) + 1))[:length]
    assert len(text) == length
    start = time.perf_counter()
    _only_private_key().sanitize(text)
    assert time.perf_counter() - start < TIME_BUDGET_S


@pytest.mark.parametrize("kind", ["", "RSA ", "EC ", "OPENSSH "])
@pytest.mark.parametrize("body_length", [64, 3_200, 6_400, 12_800])
def test_real_size_keys_are_still_redacted_whole(kind: str, body_length: int) -> None:
    key = _key(kind, body_length)
    out = _only_private_key().sanitize(f"before {key} after").clean_text
    assert "AAAAAAAA" not in out
    assert out.startswith("before ") and out.endswith(" after")


def test_a_body_of_exactly_the_limit_is_redacted_and_one_more_is_not() -> None:
    at_limit = f"{HEADER}{'A' * BODY_LIMIT}-----END PRIVATE KEY-----"
    over_limit = f"{HEADER}{'A' * (BODY_LIMIT + 1)}-----END PRIVATE KEY-----"
    assert "AAAA" not in _only_private_key().sanitize(at_limit).clean_text
    # Documented trade-off (dlp.py, BL-13): a body past the limit is not matched.
    assert "AAAA" in _only_private_key().sanitize(over_limit).clean_text


def test_a_key_cut_off_before_its_end_is_redacted_when_another_block_follows() -> None:
    text = f"a {HEADER}\nsecretpart1\n{HEADER}\nfull\n-----END PRIVATE KEY----- b"
    out = _only_private_key().sanitize(text).clean_text
    assert "secretpart1" not in out and "full" not in out
    assert out.startswith("a ") and out.endswith(" b")


def test_header_inside_a_bounded_text_still_pairs_with_its_own_end() -> None:
    text = f"x {HEADER}\nabc\n-----END PRIVATE KEY----- y {HEADER}\ndef\n-----END PRIVATE KEY----- z"
    out = _only_private_key().sanitize(text).clean_text
    assert "abc" not in out and "def" not in out
    assert out.startswith("x ") and out.endswith(" z") and " y " in out
