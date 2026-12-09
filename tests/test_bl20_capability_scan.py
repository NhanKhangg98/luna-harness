"""BL-20 and BL-22 (found at checkpoint 36, Owner choice 4A, 2026-12-07).

BL-20: `luna register-capability` (SecurityScanner) and `luna break` (SASTScanner) used different rules, so code with
`os.system(x)` that `luna break` fails as CRITICAL was admitted to the Private Registry. The capability audit now runs
every SASTScanner rule (S-04, M-03).

BL-22: opening a Knowledge Base file that is not a SQLite database left the connection open until garbage collection.
"""
from __future__ import annotations

import gc
import json
import sqlite3
import warnings
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.capability.audit.security_scanner import SecurityScanner
from luna.cli import app
from luna.core.errors import KBDatabaseCorruptError
from luna.core.kb import SQLiteKBStore
from luna.phases.b5_breaker.sast import SASTScanner

#: One sample per SASTScanner rule that has an AST or regex trigger, plus mixed and clean code.
SAMPLES: dict[str, str] = {
    "command injection os.system": "import os\n\ndef run(x):\n    os.system(x)\n",
    "command injection shell=True": "import subprocess\n\ndef run(x):\n    subprocess.run(x, shell=True)\n",
    "sql injection": "def q(cur, name):\n    cur.execute(f\"SELECT * FROM t WHERE n = '{name}'\")\n",
    "insecure pickle": "import pickle\n\ndef load(b):\n    return pickle.loads(b)\n",
    "unsafe yaml": "import yaml\n\ndef load(s):\n    return yaml.load(s)\n",
    "weak hash": "import hashlib\n\ndef h(b):\n    return hashlib.md5(b).hexdigest()\n",
    "hardcoded credential": "password = \"hunter2-very-secret\"\n",
    "aws key": "KEY = \"AKIA" + "ABCDEFGHIJKLMNOP\"\n",
    "syntax error": "def broken(:\n",
    "two high findings": "import subprocess\n\ndef a(x):\n    subprocess.run(x, shell=True)\n\ndef b(x):\n    subprocess.call(x, shell=True)\n",
    "clean": "def add(a, b):\n    return a + b\n",
}


@pytest.mark.parametrize("name", list(SAMPLES))
def test_capability_audit_reports_every_rule_break_reports(name: str) -> None:
    """Every finding of `luna break` on a file is also a finding of the capability audit, with the same severity."""
    code = SAMPLES[name]
    sast = {(f.rule_id, f.severity, f.line_number) for f in SASTScanner.scan_source(code, "f.py")}
    audit = {(f.rule_id, f.severity, f.line_number) for f in SecurityScanner().scan_code(code, file_name="f.py").findings}
    assert sast <= audit, sorted(sast - audit)


@pytest.mark.parametrize("name", list(SAMPLES))
def test_code_that_break_fails_with_a_critical_finding_is_refused_by_the_registry(name: str) -> None:
    """BL-20: a CRITICAL finding of `luna break` means the capability audit refuses the code (not WARN)."""
    code = SAMPLES[name]
    critical = any(f.severity == "CRITICAL" for f in SASTScanner.scan_source(code, "f.py"))
    verdict = SecurityScanner().scan_code(code, file_name="f.py")
    if critical:
        assert verdict.verdict == "FAIL" and verdict.is_safe is False, (name, verdict.score)
    if name == "clean":
        assert verdict.verdict == "PASS" and verdict.is_safe is True


def test_register_capability_refuses_os_system(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """End to end: the file that `luna break` fails is no longer registered (it was, before BL-20)."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_REGISTRY_DIR", str(tmp_path / "registry"))
    target = tmp_path / "vuln.py"
    target.write_text(SAMPLES["command injection os.system"], encoding="utf-8")
    runner = CliRunner()
    broken = runner.invoke(app, ["break", str(target), "--json"])
    assert broken.exit_code == 1 and json.loads(broken.stdout)["verdict"] == "FAIL"
    result = runner.invoke(
        app, ["register-capability", str(target), "--id", "vuln", "--name", "Vuln", "--desc", "x", "--json"]
    )
    assert result.exit_code == 1
    error = json.loads(result.stdout)["error"]
    assert error["code"] == "SECURITY_AUDIT_FAILED" and error["verdict"] == "FAIL"
    assert any(f["rule_id"] == "LUNA-SAST-COMMAND-INJECTION" for f in error["findings"])
    assert not (tmp_path / "registry" / "items" / "vuln").exists()


def test_eval_and_exec_are_still_refused() -> None:
    """The capability audit keeps the checks SASTScanner does not have (eval/exec, SEC-02)."""
    for code in ("x = eval(input())\n", "exec(open('a').read())\n"):
        verdict = SecurityScanner().scan_code(code)
        assert verdict.is_safe is False and any(f.rule_id == "SEC-02" for f in verdict.findings)


def test_opening_a_corrupt_kb_closes_its_connection(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """BL-22: KB_DB_CORRUPT on a file that is not a database leaves no open connection behind."""
    db = tmp_path / "kb.sqlite"
    db.write_bytes(b"this is not a sqlite database" * 10)
    opened: list[sqlite3.Connection] = []
    real_connect = sqlite3.connect

    def tracking_connect(*args: object, **kwargs: object) -> sqlite3.Connection:
        conn = real_connect(*args, **kwargs)  # type: ignore[arg-type]
        opened.append(conn)
        return conn

    monkeypatch.setattr(sqlite3, "connect", tracking_connect)
    with warnings.catch_warnings():
        warnings.simplefilter("error", ResourceWarning)
        with pytest.raises(KBDatabaseCorruptError):
            SQLiteKBStore(db)
        gc.collect()
    assert opened, "the store did not try to open the file"
    for conn in opened:
        with pytest.raises(sqlite3.ProgrammingError):  # a closed connection refuses any statement
            conn.execute("SELECT 1")

@pytest.mark.parametrize("name", list(SAMPLES))
def test_registry_is_never_laxer_than_break(name: str) -> None:
    """4A (2026-12-07): whatever `luna break` fails (score below 3.5 or a CRITICAL finding), the registry audit refuses.
    Two HIGH findings score 3.0: `break` fails it, and before 4A the registry (threshold 3.0) admitted it as WARN."""
    code = SAMPLES[name]
    _score, break_verdict, *_ = SASTScanner.calculate_robustness_score(SASTScanner.scan_source(code, "f.py"))
    registry = SecurityScanner().scan_code(code, file_name="f.py")
    if break_verdict == "FAIL":
        assert registry.verdict == "FAIL" and registry.is_safe is False, (name, registry.score)
    if name == "two high findings":
        assert break_verdict == "FAIL" and registry.verdict == "FAIL"


def test_registry_thresholds_equal_break_defaults() -> None:
    import inspect

    from luna.capability.audit import security_scanner

    defaults = inspect.signature(SASTScanner.calculate_robustness_score).parameters
    assert security_scanner.REGISTRY_FAIL_BELOW == defaults["threshold"].default
    assert security_scanner.REGISTRY_WARN_BELOW == defaults["warn_threshold"].default
