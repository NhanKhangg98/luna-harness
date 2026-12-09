"""Requirement 7 (D10): the Test_Integrity_Guard baseline is signed and checked through the guard."""
from __future__ import annotations

import inspect
import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.mcp.server import LunaMCPService, create_mcp_server
from luna.cli import app
from luna.core.persistence import SessionStorage
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import baseline_approval_request, cr_approval_request
from luna.core.security.test_integrity import (
    APPROVER_KEY_NOT_REGISTERED,
    BASELINE_OK,
    TAMPERED_BASELINE,
    TestIntegrityGuard,
    check_baseline_signature,
    sign_baseline,
)
from luna.core.state import SessionState
from tests.approval_fakes import ConstantSecretReader, HmacFakeApprover
from tests.cli_fakes import patch_verify_tests_signer, seed_signed_baseline
from tests.conftest import TEST_SCRYPT_N
from tests.storage_helpers import env_session_storage

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).

RUNNER = CliRunner()


@pytest.fixture
def ws(tmp_path: Path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.delenv("LUNA_APPROVER_KEY_FINGERPRINT", raising=False)
    suite = tmp_path / "suite"
    suite.mkdir()
    (suite / "test_a.py").write_text("def test_a():\n    assert 1 == 1\n", encoding="utf-8")
    (suite / "test_b.py").write_text("def test_b():\n    assert 2 == 2\n", encoding="utf-8")
    return tmp_path


def _signer(ws: Path, monkeypatch):
    return patch_verify_tests_signer(monkeypatch, ws / "keyhome")


def _baseline_parts(ws: Path) -> tuple[str, str, dict[str, str]]:
    suite = ws / "suite"
    return "suite", TestIntegrityGuard.compute_suite_hash(suite), TestIntegrityGuard.get_test_files_map(suite)


def _snapshot_file(ws: Path) -> dict:
    result = RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--baseline-file", "baseline.json"])
    assert result.exit_code == 0, result.stdout
    return json.loads((ws / "baseline.json").read_text(encoding="utf-8"))


def _verify_file() -> object:
    return RUNNER.invoke(app, ["verify-tests", "verify", "suite", "--baseline-file", "baseline.json"])


# ---- 9.1 -------------------------------------------------------------------------------


def test_snapshot_stores_signature_with_baseline(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    data = _snapshot_file(ws)
    assert set(data) >= {"test_dir", "suite_hash", "files_map", "signature"}
    payload = data["signature"]["payload"]
    assert payload["purpose"] == "baseline"
    assert payload["object_type"] == "test_baseline"
    assert payload["object_id"] == "suite"
    assert payload["expires_at"] is None
    assert payload["key_fingerprint"] == signer.registered()[0]["fingerprint"]

    env_session_storage().save(SessionState(session_id="bl-sess", title="t"))
    r = RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--session-id", "bl-sess"])
    assert r.exit_code == 0, r.stdout
    artifacts = env_session_storage().get("bl-sess").artifacts
    assert artifacts.baseline_test_dir == "suite"
    assert artifacts.baseline_test_signature["payload"]["purpose"] == "baseline"


def test_missing_or_invalid_signature_is_tampered(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    guard = ApprovalGuard(signer)
    tid, suite_hash, fmap = _baseline_parts(ws)
    assert check_baseline_signature(guard, tid, suite_hash, fmap, None).status == TAMPERED_BASELINE
    assert check_baseline_signature(guard, tid, suite_hash, fmap, {"bogus": 1}).status == TAMPERED_BASELINE
    good = sign_baseline(signer, tid, suite_hash, fmap).model_dump(mode="json")
    assert check_baseline_signature(guard, tid, suite_hash, fmap, good).status == BASELINE_OK
    bad = json.loads(json.dumps(good))
    bad["signature"] = bad["signature"][:-6] + "AAAA=="
    assert check_baseline_signature(guard, tid, suite_hash, fmap, bad).status == TAMPERED_BASELINE
    data = _snapshot_file(ws)
    data.pop("signature")
    (ws / "baseline.json").write_text(json.dumps(data), encoding="utf-8")
    r = _verify_file()
    assert r.exit_code == 1
    assert TAMPERED_BASELINE in r.stdout


def test_missing_public_key_registry_returns_dedicated_error_not_pass(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    _snapshot_file(ws)
    signer.approvers_file.unlink()
    r = _verify_file()
    assert r.exit_code == 1
    assert APPROVER_KEY_NOT_REGISTERED in r.stdout
    assert "integrity verified" not in r.stdout
    tid, suite_hash, fmap = _baseline_parts(ws)
    stored = json.loads((ws / "baseline.json").read_text(encoding="utf-8"))
    assert check_baseline_signature(ApprovalGuard(None), tid, suite_hash, fmap, stored["signature"]).status == (
        APPROVER_KEY_NOT_REGISTERED
    )


def test_pinned_fingerprint_mismatch_is_tampered(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    _snapshot_file(ws)
    # cũ → mới (task 24.5): cũ đặt LUNA_APPROVER_KEY_FINGERPRINT bằng monkeypatch.setenv; mới truyền LunaSettings.
    from luna import settings_context
    from luna.settings import LunaSettings

    with settings_context.inject(LunaSettings(luna_approver_key_fingerprint="SHA256:" + "0" * 64)):
        r = _verify_file()
    assert r.exit_code == 1
    assert TAMPERED_BASELINE in r.stdout
    with settings_context.inject(LunaSettings(luna_approver_key_fingerprint=signer.registered()[0]["fingerprint"])):
        assert _verify_file().exit_code == 0


def test_signature_valid_regardless_of_elapsed_time(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    tid, suite_hash, fmap = _baseline_parts(ws)
    good = sign_baseline(signer, tid, suite_hash, fmap).model_dump(mode="json")
    ten_years = datetime.now(UTC) + timedelta(days=3653)
    check = check_baseline_signature(ApprovalGuard(signer), tid, suite_hash, fmap, good, now=ten_years)
    assert check.status == BASELINE_OK


def test_snapshot_audit_records_key_fingerprint(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    fp = signer.registered()[0]["fingerprint"]
    assert _snapshot_file(ws)["audit"]["key_fingerprint"] == fp
    env_session_storage().save(SessionState(session_id="bl-audit", title="t"))
    assert RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--session-id", "bl-audit"]).exit_code == 0
    entry = env_session_storage().get("bl-audit").audit_log[-1]
    assert entry.action == "TEST_INTEGRITY_SNAPSHOT_SIGNED"
    assert entry.details["key_fingerprint"] == fp


def test_approve_credential_cannot_sign_baseline_and_vice_versa(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    tid, suite_hash, fmap = _baseline_parts(ws)
    baseline_req = baseline_approval_request(tid, suite_hash, fmap)
    as_approval = baseline_req.model_copy(update={"purpose": "approve"})
    approve_cred = signer.issue(as_approval, ttl_seconds=300).model_dump(mode="json")
    check = check_baseline_signature(ApprovalGuard(signer), tid, suite_hash, fmap, approve_cred)
    assert (check.status, check.denial_reason) == (TAMPERED_BASELINE, "PURPOSE_MISMATCH")

    cr = {"ticket_id": "CR-001", "title": "t", "description": "d", "door_type": "type_1"}
    cr_req = cr_approval_request(type("CR", (), cr)())
    baseline_cred = signer.issue(cr_req.model_copy(update={"purpose": "baseline"}), ttl_seconds=None)
    decision = ApprovalGuard(signer).authorize(cr_req, baseline_cred, entry_point="cli")
    assert decision.denial_reason == "PURPOSE_MISMATCH"


PROPERTY9_MUTATIONS = ["drop_signature", "change_file_hash", "change_suite_hash", "resign_unregistered_key"]


@pytest.mark.parametrize("mutation", PROPERTY9_MUTATIONS)
def test_property9_any_mutation_of_stored_baseline_never_passes(mutation: str, ws: Path, monkeypatch) -> None:
    from luna.adapters.approval.signing_key import SigningKeyApprover

    _signer(ws, monkeypatch)
    data = _snapshot_file(ws)
    assert _verify_file().exit_code == 0
    if mutation == "drop_signature":
        data.pop("signature")
    elif mutation == "change_file_hash":
        data["files_map"]["test_a.py"] = "0" * 64
    elif mutation == "change_suite_hash":
        data["suite_hash"] = "f" * 64
    else:
        rogue = SigningKeyApprover(
            secret_reader=ConstantSecretReader("rogue passphrase 99"),
            key_file=ws / "rogue.key.json",
            approvers_file=ws / "rogue-approvers.json",
            passphrase_env_present=lambda: False,
            scrypt_n=TEST_SCRYPT_N,
        )
        rogue.generate_key("agent")
        data["signature"] = sign_baseline(rogue, data["test_dir"], data["suite_hash"], data["files_map"]).model_dump(
            mode="json"
        )
    (ws / "baseline.json").write_text(json.dumps(data), encoding="utf-8")
    r = _verify_file()
    assert r.exit_code != 0
    assert "0 modifications detected" not in r.stdout


# ---- 9.2 -------------------------------------------------------------------------------


def test_cli_snapshot_without_signer_writes_nothing_and_keeps_existing_baseline(ws: Path, monkeypatch) -> None:
    _signer(ws, monkeypatch)
    _snapshot_file(ws)
    before = (ws / "baseline.json").read_bytes()
    (ws / "suite" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    r = RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--baseline-file", "baseline.json"])
    assert r.exit_code != 0
    assert (ws / "baseline.json").read_bytes() == before
    env_session_storage().save(SessionState(session_id="bl-keep", title="t"))
    r2 = RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--session-id", "bl-keep"])
    assert r2.exit_code != 0
    assert env_session_storage().get("bl-keep").artifacts.baseline_test_suite_hash is None


def test_cli_verify_lists_modified_and_deleted_files_with_nonzero_exit(ws: Path, monkeypatch) -> None:
    _signer(ws, monkeypatch)
    _snapshot_file(ws)
    (ws / "suite" / "test_a.py").write_text("def test_a():\n    assert True  # cheated\n", encoding="utf-8")
    (ws / "suite" / "test_b.py").unlink()
    (ws / "suite" / "test_c.py").write_text("def test_c():\n    pass\n", encoding="utf-8")
    r = _verify_file()
    assert r.exit_code == 1
    flat = " ".join(r.stdout.split())  # Rich may wrap long lines
    for marker in ("MODIFIED: test_a.py", "DELETED: test_b.py", "ADDED: test_c.py"):
        assert marker in flat


def test_cli_hash_option_is_removed(ws: Path, monkeypatch) -> None:
    _signer(ws, monkeypatch)
    _, suite_hash, _ = _baseline_parts(ws)
    r = RUNNER.invoke(app, ["verify-tests", "verify", "suite", "--hash", suite_hash])
    assert r.exit_code == 1
    assert "--hash" in r.stdout and "snapshot" in r.stdout
    from luna.cli import verify_tests_command

    help_text = RUNNER.invoke(app, ["verify-tests", "--help"]).stdout
    assert "--hash" not in help_text
    assert "expected_hash" in inspect.signature(verify_tests_command).parameters  # kept only to refuse it


def test_agent_resnapshot_without_key_cannot_reach_pass(ws: Path, monkeypatch) -> None:
    _signer(ws, monkeypatch)
    _snapshot_file(ws)
    (ws / "suite" / "test_a.py").write_text("def test_a():\n    assert True  # weakened\n", encoding="utf-8")
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: HmacFakeApprover(unavailable=True))
    assert RUNNER.invoke(app, ["verify-tests", "snapshot", "suite", "--baseline-file", "baseline.json"]).exit_code != 0
    _signer(ws, monkeypatch)  # verify again with the real registry
    r = _verify_file()
    assert r.exit_code != 0
    assert "MODIFIED: test_a.py" in r.stdout


# ---- 9.3 -------------------------------------------------------------------------------


def test_mcp_snapshot_is_always_refused(ws: Path, monkeypatch) -> None:
    _signer(ws, monkeypatch)
    service = LunaMCPService(workspace_root=ws)
    env_session_storage().save(SessionState(session_id="mcp-bl", title="t"))
    for sid in (None, "mcp-bl"):
        out = json.loads(service.verify_tests("snapshot", "suite", session_id=sid))
        assert out["ok"] is False
        assert out["error"]["code"] == "HUMAN_APPROVAL_REQUIRED"
    assert env_session_storage().get("mcp-bl").artifacts.baseline_test_suite_hash is None
    assert not (ws / ".luna" / "test_baseline.json").exists()
    denied = json.loads(service.verify_tests("snapshot", ".."))
    assert denied["error"]["code"] == "WORKSPACE_ACCESS_DENIED"  # path check still first


async def test_mcp_verify_tests_has_no_expected_hash_parameter(ws: Path) -> None:
    assert "expected_hash" not in inspect.signature(LunaMCPService.verify_tests).parameters
    mcp = create_mcp_server(workspace_root=ws)
    tool = {t.name: t for t in await mcp.list_tools()}["luna_verify_tests"]
    assert "expected_hash" not in (tool.inputSchema or {}).get("properties", {})


def test_mcp_verify_reports_tampered_baseline(ws: Path, monkeypatch) -> None:
    signer = _signer(ws, monkeypatch)
    storage = env_session_storage()
    storage.save(SessionState(session_id="mcp-tamper", title="t"))
    seed_signed_baseline(storage, "mcp-tamper", ws / "suite", ws, signer)
    service = LunaMCPService(workspace_root=ws)
    ok = json.loads(service.verify_tests("verify", "suite", session_id="mcp-tamper"))
    assert ok["ok"] is True and ok["data"]["is_valid"] is True
    session = storage.get("mcp-tamper")
    assert session.artifacts.baseline_test_files_map is not None
    session.artifacts.baseline_test_files_map["test_a.py"] = "0" * 64
    storage.save(session)
    out = json.loads(service.verify_tests("verify", "suite", session_id="mcp-tamper"))
    assert out["ok"] is False
    assert out["error"]["code"] == TAMPERED_BASELINE


# ---- 9.4 -------------------------------------------------------------------------------


async def test_delivery_manager_does_not_write_unsigned_baseline_and_logs_skip(ws: Path) -> None:
    from luna.adapters.llm.antigravity import AntigravityNativeProvider
    from luna.agents.delivery_manager import DeliveryManager

    storage = SessionStorage(ws / "dm-sessions")
    dm = DeliveryManager(llm=AntigravityNativeProvider(allow_demo_fallback=True), storage=storage)
    session = await dm.run_isolated(
        {"requirement": "Demo requirement", "test_dir": str(ws / "suite")}, session_id="dm-skip"
    )
    assert session.artifacts.baseline_test_suite_hash is None
    assert session.artifacts.baseline_test_signature is None
    skips = [e for e in session.audit_log if e.action == "TEST_INTEGRITY_SNAPSHOT_SKIPPED"]
    assert len(skips) == 1
    assert skips[0].details["test_dir"].endswith("suite")
