"""Unit tests for B5.5 Adversarial Breaker Phase.

Addresses:
- Q-01: Boundary value testing (Numeric min/max/zero/overflow)
- Q-02: Ergonomic / Case sensitivity testing (Case & Whitespace fuzzing)
- Q-05: Dual-Agent Adversarial QA (Breaker vs Builder)
- Q-06: Green bar illusion / Unhandled runtime crashes
- S-01: SAST Security Gate (SQLi, Command Injection, Insecure Deserialization)
"""


from luna.agents.breaker_agent import BreakerAgent
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.phases.b5_breaker.fuzzer import ErgonomicFuzzer
from luna.phases.b5_breaker.models import FuzzType
from luna.phases.b5_breaker.sast import SASTScanner

# ==========================================
# 1. Ergonomic & Boundary Fuzzer Tests
# ==========================================

def test_ergonomic_fuzzer_case_generation():
    """Verifies that string fuzz generator produces case, whitespace, boundary, and injection cases."""
    cases = ErgonomicFuzzer.generate_string_cases("user_role", base_value="admin")
    types = {c.fuzz_type for c in cases}

    assert FuzzType.ERGONOMIC_CASE in types
    assert FuzzType.ERGONOMIC_WHITESPACE in types
    assert FuzzType.BOUNDARY_STRING in types
    assert FuzzType.MALICIOUS_INJECTION in types

    payloads = [c.payload for c in cases]
    assert "ADMIN" in payloads
    assert "admin" in payloads
    assert "  admin" in payloads
    assert "admin  " in payloads
    assert "" in payloads
    assert "admin' OR '1'='1" in payloads


def test_ergonomic_fuzzer_numeric_generation():
    """Verifies 6-point boundary value generation for numeric inputs."""
    cases = ErgonomicFuzzer.generate_numeric_cases("amount", min_val=10, max_val=100)
    payloads = {c.payload for c in cases}

    # 6-point boundary check: min-1, min, min+1, max-1, max, max+1
    assert 9 in payloads
    assert 10 in payloads
    assert 11 in payloads
    assert 99 in payloads
    assert 100 in payloads
    assert 101 in payloads
    assert 0 in payloads


def test_ergonomic_fuzzer_detects_unhandled_crash():
    """Verifies fuzzer catches unhandled IndexError/TypeError on malformed input (Q-06)."""
    # Flawed function that naively assumes input is at least 3 chars long
    def vulnerable_func(input_val: str) -> str:
        return input_val[2]  # Crashes on "" or "A" with IndexError!

    cases = ErgonomicFuzzer.generate_string_cases("input_val", base_value="DEV")
    results = ErgonomicFuzzer.execute_fuzz_on_callable(vulnerable_func, cases)

    # Must detect unhandled crashes
    failed_results = [r for r in results if not r.passed]
    assert len(failed_results) > 0
    assert any(r.status == "UNHANDLED_EXCEPTION" for r in failed_results)
    assert any("IndexError" in r.error_message for r in failed_results)


def test_ergonomic_fuzzer_passes_well_guarded_function():
    """Verifies fuzzer passes functions with robust input validation."""
    def robust_func(input_val: str) -> str:
        clean = (input_val or "").strip()
        if not clean:
            raise ValueError("Input cannot be empty")
        return clean.upper()

    cases = ErgonomicFuzzer.generate_string_cases("input_val", base_value="DEV")
    results = ErgonomicFuzzer.execute_fuzz_on_callable(robust_func, cases)

    # Handled ValueError is treated as clean rejection (PASSED)
    failed = [r for r in results if not r.passed]
    assert len(failed) == 0


# ==========================================
# 2. SAST Security Scanner Tests (S-01)
# ==========================================

def test_sast_scanner_detects_sqli():
    """Verifies that SQL Injection string interpolation is caught as CRITICAL."""
    sqli_code = """
def get_user(cursor, user_id):
    cursor.execute(f"SELECT * FROM users WHERE id = '{user_id}'")
"""
    findings = SASTScanner.scan_source(sqli_code)
    assert len(findings) == 1
    assert findings[0].rule_id == "LUNA-SAST-SQLI"
    assert findings[0].severity == "CRITICAL"


def test_sast_scanner_detects_command_injection():
    """Verifies that os.system and shell=True are caught as vulnerabilities."""
    cmd_code = """
import os
import subprocess

def run_backup(folder):
    os.system(f"tar -czf backup.tar.gz {folder}")
    subprocess.run(f"cp backup.tar.gz /tmp", shell=True)
"""
    findings = SASTScanner.scan_source(cmd_code)
    rule_ids = {f.rule_id for f in findings}
    assert "LUNA-SAST-COMMAND-INJECTION" in rule_ids
    assert any(f.severity == "CRITICAL" for f in findings)


def test_sast_scanner_detects_pickle_deserialization():
    """Verifies that insecure pickle.loads is flagged as CRITICAL."""
    pickle_code = """
import pickle

def load_payload(raw_data):
    return pickle.loads(raw_data)
"""
    findings = SASTScanner.scan_source(pickle_code)
    assert any(f.rule_id == "LUNA-SAST-INSECURE-DESERIALIZE" for f in findings)


def test_sast_scanner_clean_code():
    """Verifies that secure clean code passes with zero security defects."""
    safe_code = """
import json
from pathlib import Path

def read_config(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))
"""
    findings = SASTScanner.scan_source(safe_code)
    assert len(findings) == 0


# ==========================================
# 3. Breaker Agent Adversarial Audit Tests
# ==========================================

def test_breaker_agent_audit_pipeline():
    """Verifies BreakerAgent combines SAST, Fuzzing, and Test Integrity into a unified score."""
    bus = EventBus()
    watchdog = WatchdogTimer(default_timeout_seconds=0, allow_disable=True)
    agent = BreakerAgent(event_bus=bus, watchdog=watchdog, pass_threshold=3.5)

    # Sample safe code with robust callable
    safe_code = """
def parse_amount(val: str) -> int:
    clean = str(val).strip()
    return int(clean) if clean.isdigit() else 0
"""
    def target_callable(val: str) -> int:
        clean = str(val).strip()
        return int(clean) if clean.isdigit() else 0

    payload = {
        "target_name": "AmountParser",
        "source_code": safe_code,
        "target_callable": target_callable,
    }

    report = agent.execute_sync(payload, session_id="test-breaker-session")

    assert report.target_name == "AmountParser"
    assert report.sast_critical_count == 0
    assert report.robustness_score >= 4.0
    assert report.verdict in ("PASS", "WARN")
    assert report.to_markdown() is not None
