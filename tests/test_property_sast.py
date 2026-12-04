"""Req 16.4 (D22): property test for the SAST fixed-prefix secret rules."""

from __future__ import annotations

import ast
import string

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
    # Last character is a word character on purpose: the rule ends with `\b`, so a key ending in "-"
    # is not found at all (finding BL-10, pinned below).
    "AIza": (
        "HARDCODED_GEMINI_KEY",
        st.builds("AIza{}{}".format, _chars(KEY_CHARS, 34), _chars(WORD, 1)),
    ),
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


# ---- BL-10: found while writing the property above --------------------------------------------
@pytest.mark.xfail(strict=True, reason="BL-10: the AIza rule ends with \\b and misses a key that ends in '-'")
def test_gemini_key_ending_in_hyphen_is_flagged() -> None:
    source = 'API_KEY = "AIza' + "a" * 34 + '-"\n'
    findings = SASTScanner.scan_source(source, "generated.py")
    assert any(f.rule_id == "HARDCODED_GEMINI_KEY" for f in findings)
