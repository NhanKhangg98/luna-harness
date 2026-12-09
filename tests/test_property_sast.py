"""Req 16.4 (D22): property test for the SAST fixed-prefix secret rules."""

from __future__ import annotations

import ast
import string
import time

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from luna.phases.b5_breaker.sast import SASTScanner

MAX_EXAMPLES = 100
WORD = string.ascii_letters + string.digits + "_"
KEY_CHARS = WORD + "-"


def _chars(alphabet: str, size: int) -> st.SearchStrategy[str]:
    return st.text(alphabet=alphabet, min_size=size, max_size=size)


# (prefix, rule_id, strategy for the secret). Exactly the case the rule expects: case-exact prefix.
FIXED_PREFIX_SECRETS = {
    "sk-": ("HARDCODED_API_KEY", _chars(KEY_CHARS, 20).map("sk-{}".format)),
    "AIza": ("HARDCODED_GEMINI_KEY", _chars(KEY_CHARS, 35).map("AIza{}".format)),
    "ghp_": ("HARDCODED_GITHUB_TOKEN", _chars(string.ascii_letters + string.digits, 36).map("ghp_{}".format)),
    "AKIA": ("AWS_ACCESS_KEY", _chars(string.ascii_uppercase + string.digits, 16).map("AKIA{}".format)),
}

# Valid Python in which the secret sits in a string literal, in different positions.
TEMPLATES = [
    'API_KEY = "{}"\n',
    'def connect():\n    return client("{}")\n',
    'HEADERS = {{"x-key": "{}"}}\n',
    'class Config:\n    value = "{}"  # inline comment\n',
    'print("{}")\n',
]


@pytest.mark.parametrize("prefix", sorted(FIXED_PREFIX_SECRETS))
def test_fixed_prefix_secret_in_python_source_is_flagged(prefix: str) -> None:
    rule_id, strategy = FIXED_PREFIX_SECRETS[prefix]

    @settings(max_examples=MAX_EXAMPLES, deadline=None)
    @given(secret=strategy, template=st.sampled_from(TEMPLATES))
    def run(secret: str, template: str) -> None:
        source = template.format(secret)
        ast.parse(source)  # the generated code is valid Python
        findings = SASTScanner.scan_source(source, "generated.py")
        assert any(f.rule_id == rule_id for f in findings), (rule_id, source, [f.rule_id for f in findings])

    run()


# ---- BL-10: a key ending in '-' (the property hits it only by chance: 1 key in 64) ---------------
# The AIza rule used to end with `\b` and missed such a key entirely.
@pytest.mark.parametrize("template", TEMPLATES)
def test_gemini_key_ending_in_hyphen_is_flagged(template: str) -> None:
    source = template.format("AIza" + "a" * 34 + "-")
    findings = SASTScanner.scan_source(source, "generated.py")
    assert any(f.rule_id == "HARDCODED_GEMINI_KEY" for f in findings)


# ---- 16.10: every pattern finishes within 1 s on 10,000 repeated characters -------------------
# One measurement per (pattern, input). Inputs: single characters repeated, including the first
# character of every prefix the patterns look for, plus a few repeated units that make a pattern
# start a match at many positions (the worst inputs found when probing, e.g. "a." for EMAIL).
REPEAT_LENGTH = 10_000
TIME_BUDGET_S = 1.0
REPEATED_CHARS = [
    "A", "s", "g", "B", "b", "?", "&", "-", "+", "0", "C", "c",  # first character of each prefix
    "a", "Z", "9", " ", "\n", ".", "@", "_", "=", "/",  # word, space, separators
]
REPEATED_UNITS = ["a.", "a-", "0-", "a@", "sk-", "AQ.", "ghp_", "AKIA", "Bearer ", "?key=", "+84", "CCCD ",
                  "-----BEGIN PRIVATE KEY-----"]  # fmt: skip


def _repeated_inputs() -> list[tuple[str, str]]:
    cases = [(f"char_{ord(ch):04x}", ch * REPEAT_LENGTH) for ch in REPEATED_CHARS]
    for unit in REPEATED_UNITS:
        text = (unit * (REPEAT_LENGTH // len(unit) + 1))[:REPEAT_LENGTH]
        cases.append((f"unit_{unit.strip()[:12]}", text))
    return cases


REPEATED_INPUTS = _repeated_inputs()


SAST_PATTERNS = [(rule_id, pattern) for pattern, rule_id, _ in SASTScanner.SECRET_PATTERNS]
SAST_PATTERNS += [
    ("CREDENTIAL_NAME_RE", SASTScanner.CREDENTIAL_NAME_RE),
    ("BEARER_LITERAL_RE", SASTScanner.BEARER_LITERAL_RE),
]


@pytest.mark.parametrize(("rule", "pattern"), SAST_PATTERNS, ids=[r for r, _ in SAST_PATTERNS])
@pytest.mark.parametrize(("label", "text"), REPEATED_INPUTS, ids=[c[0] for c in REPEATED_INPUTS])
def test_each_sast_pattern_finishes_within_1s_on_10k_repeated_chars(rule: str, pattern, label: str, text: str) -> None:
    assert len(text) == REPEAT_LENGTH
    start = time.perf_counter()
    list(pattern.finditer(text))  # every match, which bounds the single `search` the scanner runs per line
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"{rule} on {label}: {elapsed:.3f} s"


def test_sast_patterns_cover_every_regex_the_scanner_uses() -> None:
    import re

    import luna.phases.b5_breaker.sast as sast_module

    compiled = {v for v in vars(SASTScanner).values() if isinstance(v, re.Pattern)}
    compiled |= {p for p, _, _ in SASTScanner.SECRET_PATTERNS}
    module_level = {v for v in vars(sast_module).values() if isinstance(v, re.Pattern)}
    assert compiled | module_level == {p for _, p in SAST_PATTERNS}
