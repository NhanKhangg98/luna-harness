"""Requirement 10 (D16): SAST says what it checked, and catches generic hard-coded credentials."""
from __future__ import annotations

import json
import re
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.phases.b5_breaker import SASTScanner

REPO = Path(__file__).resolve().parent.parent
RUNNER = CliRunner()


def _ids(source: str) -> list[str]:
    return [f.rule_id for f in SASTScanner.scan_source(textwrap.dedent(source))]


def _cred_lines(source: str) -> list[int]:
    return [f.line_number for f in SASTScanner.scan_source(textwrap.dedent(source)) if f.rule_id == "HARDCODED_CREDENTIAL"]


# ---- 13.1 -------------------------------------------------------------------------------

PREFIX_CASES = [
    ("HARDCODED_API_KEY", "sk-" + "a" * 24, "SK-" + "a" * 24),
    ("HARDCODED_GEMINI_KEY", "AIza" + "B" * 35, "aiza" + "B" * 35),
    ("HARDCODED_GITHUB_TOKEN", "ghp_" + "c" * 36, "GHP_" + "c" * 36),
    ("AWS_ACCESS_KEY", "AKIA" + "ABCDEFGHIJKLMNOP", "akia" + "ABCDEFGHIJKLMNOP"),
]


@pytest.mark.parametrize(("rule", "good", "wrong_case"), PREFIX_CASES, ids=[c[0] for c in PREFIX_CASES])
def test_fixed_prefix_rules_are_case_sensitive(rule: str, good: str, wrong_case: str) -> None:
    assert rule in _ids(f'X = "{good}"\n')
    assert rule not in _ids(f'X = "{wrong_case}"\n')


@pytest.mark.parametrize(
    ("rule", "text"),
    [
        ("HARDCODED_API_KEY", "xsk-" + "a" * 24),
        ("HARDCODED_GEMINI_KEY", "XAIza" + "B" * 35),
        ("HARDCODED_GITHUB_TOKEN", "ghp_" + "c" * 40),
        ("AWS_ACCESS_KEY", "AKIA" + "ABCDEFGHIJKLMNOPQRS"),
        ("AWS_ACCESS_KEY", "XAKIA" + "ABCDEFGHIJKLMNOP"),
    ],
)
def test_fixed_prefix_rules_respect_word_boundary(rule: str, text: str) -> None:
    assert rule not in _ids(f'X = "{text}"\n')


def test_sk_2024_0001_yields_no_sk_finding() -> None:
    assert "HARDCODED_API_KEY" not in _ids('ticket = "SK-2024-0001"\nother = "sk-2024-0001"\n')


# ---- 13.2 -------------------------------------------------------------------------------

POSITIVE = {
    "bearer": 'HEADERS = {"Authorization": "Bearer admin-secret-key-123"}\n',
    "assignment": 'db_password = "hunter22"\n',
    "annotated": 'API_KEY: str = "abcd1234"\n',
    "attribute": 'self.secret = "s3cr3t!!"\n',
    "keyword_arg": 'connect(host="db", password="hunter22")\n',
    "param_default": 'def login(user, token="tok-abcdef"):\n    return user\n',
    "dict_key": 'cfg = {"apiKey": "abcd1234"}\n',
    "collection": 'valid_tokens = {"tok-one", "tok-two"}\n',
}


@pytest.mark.parametrize("name", sorted(POSITIVE))
def test_hardcoded_credential_positive_cases(name: str) -> None:
    assert _cred_lines(POSITIVE[name]) == [1], name


def test_comments_and_docstrings_are_not_flagged() -> None:
    source = '''
    """Module docstring: password = "hunter22" and Bearer abcdefghij."""
    # password = "hunter22"
    # Authorization: Bearer abcdefghijkl
    def f():
        """token = "abcdefgh"; Bearer zzzzzzzzzz"""
        return 1
    '''
    assert _cred_lines(source) == []


def test_short_values_and_non_literals_are_not_flagged() -> None:
    source = '''
    password = "abc"
    token = os.getenv("TOKEN")
    secret = make_secret()
    api_key = f"{prefix}-value"
    header = "Bearer short"
    count = "hunter22"
    '''
    assert _cred_lines(source) == []


def test_at_most_one_finding_per_source_line() -> None:
    assert _cred_lines('password = token = "hunter22"; d = {"secret": "abcd1234"}\n') == [1]


def test_rule_severity_is_high() -> None:
    findings = [f for f in SASTScanner.scan_source(POSITIVE["assignment"]) if f.rule_id == "HARDCODED_CREDENTIAL"]
    assert findings and all(f.severity == "HIGH" for f in findings)


# ---- 13.3 -------------------------------------------------------------------------------


def _write(tmp_path: Path, name: str, body: str) -> Path:
    path = tmp_path / name
    path.write_text(textwrap.dedent(body), encoding="utf-8")
    return path


def test_break_output_shows_rule_count_and_groups_next_to_score(tmp_path: Path) -> None:
    target = _write(tmp_path, "svc.py", 'password = "hunter22"\n')
    result = RUNNER.invoke(app, ["break", str(target)])
    flat = " ".join(result.stdout.split())
    n = SASTScanner.rules_checked()
    assert re.search(rf"Robustness Score\): .*?/5\.0.*theo {n} rule đã kiểm \(secrets: 6, injection: 2", flat)


def test_clean_file_message_names_number_of_rules_checked(tmp_path: Path) -> None:
    target = _write(tmp_path, "clean.py", "def add(a, b):\n    return a + b\n")
    result = RUNNER.invoke(app, ["break", str(target)])
    assert result.exit_code == 0
    flat = " ".join(result.stdout.split())
    assert f"Không phát hiện theo {SASTScanner.rules_checked()} rule đã kiểm" in flat


def test_break_json_contains_rules_checked_and_rule_groups(tmp_path: Path) -> None:
    target = _write(tmp_path, "clean.py", "def add(a, b):\n    return a + b\n")
    result = RUNNER.invoke(app, ["break", str(target), "--json"])
    assert result.exit_code == 0
    data = json.loads(result.stdout)
    assert data["rules_checked"] == SASTScanner.rules_checked() == sum(data["rule_groups"].values())
    assert set(data["rule_groups"]) == {"secrets", "injection", "deserialization", "crypto"}
    assert data["findings"] == []


TRIGGERS = """
import os, pickle, yaml, hashlib, subprocess
OPENAI = "sk-aaaaaaaaaaaaaaaaaaaaaaaa"
GEMINI = "AIzaBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBBB"
GH = "ghp_cccccccccccccccccccccccccccccccccccc"
PK = "-----BEGIN PRIVATE KEY-----"
AWS = "AKIAABCDEFGHIJKLMNOP"
db_password = "hunter22"
def f(cur, x, data):
    cur.execute(f"SELECT {x}")
    os.system(x)
    pickle.loads(data)
    yaml.load(data)
    hashlib.md5(data)
"""


def test_rule_catalog_matches_rules_actually_run() -> None:
    catalog = {rule for rule, _ in SASTScanner.RULE_CATALOG}
    found = {f.rule_id for f in SASTScanner.scan_source(TRIGGERS)}
    assert found == catalog
    src = (REPO / "luna" / "phases" / "b5_breaker" / "sast.py").read_text(encoding="utf-8")
    emitted = set(re.findall(r'rule_id="([A-Z0-9_-]+)"', src)) | {m[1] for m in re.findall(r'(re\.compile\(.*?\)), "([A-Z_]+)"', src)}
    assert emitted - {"LUNA-SAST-SYNTAX-ERROR"} <= catalog


# ---- 13.4 -------------------------------------------------------------------------------


def test_vietqr_example_reports_hardcoded_credential_and_score_below_5() -> None:
    path = REPO / "examples" / "vietqr_service.py"
    findings = SASTScanner.scan_file(path)
    assert any(f.rule_id == "HARDCODED_CREDENTIAL" and f.line_number == 42 for f in findings)
    score, verdict, *_ = SASTScanner.calculate_robustness_score(findings)
    assert score < 5.0
    assert (score, verdict) == (4.0, "WARN")
