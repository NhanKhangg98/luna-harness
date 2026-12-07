"""N2: what `luna test-live` prints and writes to `--save-report` is DLP-filtered, not only what goes into the session."""

from __future__ import annotations

from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.execution.models import AttackRiskSeverity, LiveExecutionReport
from tests.cli_fakes import fake_report, patch_test_live
from tests.dlp_samples import SECRET

RUNNER = CliRunner()
EMAIL = "a.b@example.com"


def _failing_report() -> LiveExecutionReport:
    report = fake_report(
        body_snippet='{"token": "' + SECRET + '", "email": "' + EMAIL + '"}',
        failure_reason="server leaked " + SECRET + " to " + EMAIL,
    )
    failed = report.scenarios_results[0].model_copy(
        update={"passed": False, "failure_severity": AttackRiskSeverity.CRITICAL_EXPLOIT}
    )
    return report.model_copy(update={"scenarios_results": [failed], "passed_count": 0, "failed_count": 1})


@pytest.fixture
def run_live(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    patch_test_live(monkeypatch, _failing_report())
    target = tmp_path / "svc.py"
    target.write_text("def app():\n    return 1\n", encoding="utf-8")
    saved = tmp_path / "out" / "report.md"
    result = RUNNER.invoke(app, ["test-live", str(target), "--save-report", str(saved)])
    return result, saved


def test_saved_markdown_report_holds_no_secret_or_email(run_live) -> None:
    result, saved = run_live
    assert result.exit_code in (0, 1), result.stdout
    text = saved.read_text(encoding="utf-8")
    assert SECRET not in text
    assert EMAIL not in text
    assert "REDACTED" in text


def test_console_defect_table_shows_no_secret_or_email(run_live) -> None:
    result, _ = run_live
    assert "server leaked" in result.stdout  # the defect row is printed, so the check below means something
    assert SECRET not in result.stdout
    assert EMAIL not in result.stdout


def test_report_keeps_its_verdict_and_counts_after_filtering(run_live) -> None:
    result, saved = run_live
    text = saved.read_text(encoding="utf-8")
    expected = _failing_report()
    assert expected.target_name in text
    assert f"{expected.overall_score:.2f}" in text or str(expected.overall_score) in text
    assert expected.verdict in text
    assert "- **Số ca thất bại (Failed):** `1`" in text  # the failed scenario is still counted
    assert "[CRITICAL_EXPLOIT]" in text  # and keeps its severity
    assert result.exit_code == 0  # the gate verdict is unchanged by the filtering
