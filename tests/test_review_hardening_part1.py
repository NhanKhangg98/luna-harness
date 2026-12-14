"""Regression tests for Tech Lead review hardening (P1-P5 on fix/backlog-part1-waves)."""
from __future__ import annotations

import json
import logging
import tempfile
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.approval.signing_key import SigningKeyApprover
from luna.adapters.llm.antigravity import AntigravityNativeProvider
from luna.adapters.llm.gemini import GeminiProvider
from luna.adapters.llm.openai_compatible import OpenAICompatibleProvider
from luna.application.container import build_container
from luna.application.governance import GovernanceService
from luna.cli import app
from luna.core.errors import (
    ConcurrentModificationError,
    LLMCallError,
    SessionSchemaInvalidError,
)
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.ports.approver import ApproverUnavailableError
from luna.core.rework import HITLAction, HITLCheckpoint
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.approval_requests import cr_approval_request, session_approval_request
from luna.core.security.nonce_store import FileNonceStore
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import ChangeRequest, DoorType, TicketManager, TicketStorage
from luna.core.watchdog import WatchdogTimer, _reconstruct_subprocess_error
from luna.execution.lifecycle.runtime import _is_sensitive_name
from luna.settings import LunaSettings
from tests.approval_fakes import ConstantSecretReader

RUNNER = CliRunner()
TEST_PASSPHRASE = "correct horse battery staple"
SECRET = "AIzaSy" + "Z" * 33
EMAIL = "reviewer@corp.example"


class _TinySchema(BaseModel):
    answer: str


def _raise_builtin_value_error_with_secrets() -> None:
    raise ValueError(f"builtin failure with {SECRET} and {EMAIL}")


# ---- P1: DLP-safe Watchdog IPC & luna docs ------------------------------------------------------


def test_p1_watchdog_builtin_error_ipc_redacts_secrets() -> None:
    wd = WatchdogTimer(5.0)
    with pytest.raises(ValueError) as err:
        wd.run_sync_in_subprocess(
            _raise_builtin_value_error_with_secrets,
            task_name="BuiltinIPC",
            timeout_seconds=5.0,
        )
    assert SECRET not in str(err.value)
    assert EMAIL not in str(err.value)
    assert "[REDACTED_" in str(err.value)


def test_p1_watchdog_reconstruct_redacts_raw_err_and_preserves_port_errors() -> None:
    rebuilt = _reconstruct_subprocess_error(("err", "RuntimeError", f"raw leak {SECRET} {EMAIL}"))
    assert isinstance(rebuilt, RuntimeError)
    assert SECRET not in str(rebuilt)
    assert EMAIL not in str(rebuilt)

    port_err = _reconstruct_subprocess_error(
        ("luna_err", "ApproverUnavailableError", f"no tty {SECRET}", {"owner": EMAIL})
    )
    assert isinstance(port_err, ApproverUnavailableError)
    assert port_err.code == "APPROVER_UNAVAILABLE"
    assert SECRET not in str(port_err)
    assert EMAIL not in str(port_err.details)


def test_p1_docs_check_error_json_and_text_redact_secrets(monkeypatch: pytest.MonkeyPatch) -> None:
    def _boom(*_args: Any, **_kwargs: Any) -> Any:
        raise RuntimeError(f"worker crash with {SECRET} and {EMAIL}")

    monkeypatch.setattr(WatchdogTimer, "run_sync_in_subprocess", _boom)

    res_json = RUNNER.invoke(app, ["docs", "check", "--json"])
    assert res_json.exit_code == 2
    assert SECRET not in res_json.stdout and EMAIL not in res_json.stdout
    parsed = json.loads(res_json.stdout)
    assert parsed["status"] == "error"
    assert parsed["error_kind"] == "watchdog_or_runtime"

    res_text = RUNNER.invoke(app, ["docs", "check"])
    assert res_text.exit_code == 2
    assert SECRET not in res_text.stdout and EMAIL not in res_text.stdout


# ---- P2: Save-before-publish & safe nonce rollback ---------------------------------------------


def _make_pending_type1_session(storage: SessionStorage, session_id: str) -> SessionState:
    session = SessionState(
        session_id=session_id,
        title="Type-1 Plan",
        status=PipelineStatus.HITL_PENDING,
    )
    session.pending_checkpoint = HITLCheckpoint(
        checkpoint_id="cp-type1",
        phase="b0_planning",
        gate_type="type1_door",
        title="Type-1 Architecture",
        description="Schema migration",
        pending=True,
    )
    storage.save(session)
    return storage.load(session_id)


@pytest.mark.asyncio
async def test_p2_governance_conflict_skips_ghost_hitl_event_and_releases_nonce(
    tmp_path: Path, signing_kit
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    session = _make_pending_type1_session(storage, "s-p2-order")
    nonce_store = FileNonceStore(tmp_path / "used-nonces.json")
    guard = ApprovalGuard(signing_kit.approver, nonce_store=nonce_store)
    bus = EventBus()
    published: list[BaseEvent] = []
    bus.subscribe(published.append)

    service = GovernanceService(
        session_storage=storage,
        ticket_storage=TicketStorage(tmp_path / "tickets"),
        event_bus=bus,
        approval_guard=guard,
    )
    cred = signing_kit.approver.issue(session_approval_request(session), ttl_seconds=300)

    original_save = storage.save
    triggered = {"done": False}

    def racing_save(sess: SessionState) -> Path:
        if not triggered["done"]:
            triggered["done"] = True
            rival = storage.load(session.session_id)
            rival.title = "Rival edit"
            original_save(rival)
        return original_save(sess)

    storage.save = racing_save  # type: ignore[method-assign]
    with pytest.raises(ConcurrentModificationError):
        await service.resolve_session_checkpoint(
            session.session_id, HITLAction.APPROVE, reason="ok", credential=cred, entry_point="cli"
        )

    assert not any(ev.event_type == EventType.HITL_RESOLVED for ev in published)

    # Retrying with the same credential succeeds because the failed save released the nonce.
    resolved = await service.resolve_session_checkpoint(
        session.session_id, HITLAction.APPROVE, reason="ok retry", credential=cred, entry_point="cli"
    )
    assert resolved.action == HITLAction.APPROVE
    assert sum(1 for ev in published if ev.event_type == EventType.HITL_RESOLVED) == 1


@pytest.mark.asyncio
async def test_p2_governance_and_tickets_preserve_primary_error_when_nonce_release_fails(
    tmp_path: Path, signing_kit, caplog: pytest.LogCaptureFixture
) -> None:
    class _BrokenReleaseStore(FileNonceStore):
        def release(self, nonce: str) -> None:
            raise OSError("disk full during rollback")

    # 1. GovernanceService path
    sess_storage = SessionStorage(tmp_path / "sessions")
    session = _make_pending_type1_session(sess_storage, "s-p2-mask")
    guard = ApprovalGuard(signing_kit.approver, nonce_store=_BrokenReleaseStore(tmp_path / "n1.json"))
    service = GovernanceService(
        session_storage=sess_storage,
        ticket_storage=TicketStorage(tmp_path / "tickets1"),
        event_bus=EventBus(),
        approval_guard=guard,
    )
    cred = signing_kit.approver.issue(session_approval_request(session), ttl_seconds=300)
    sess_storage.save = lambda _s: (_ for _ in ()).throw(ConcurrentModificationError("stale session"))  # type: ignore[method-assign]
    with caplog.at_level(logging.WARNING, logger="luna.application.governance"):
        with pytest.raises(ConcurrentModificationError, match="stale session"):
            await service.resolve_session_checkpoint(
                session.session_id, HITLAction.APPROVE, reason="ok", credential=cred, entry_point="cli"
            )
    assert "Could not release consumed approval nonce" in caplog.text

    # 2. TicketManager path
    t_storage = TicketStorage(tmp_path / "tickets2")
    t_guard = ApprovalGuard(signing_kit.approver, nonce_store=_BrokenReleaseStore(tmp_path / "n2.json"))
    tm = TicketManager(storage=t_storage, event_bus=EventBus(), approval_guard=t_guard)
    cr = tm.create_cr(title="T1", description="d", door_type=DoorType.TYPE_1)
    tm.assess_cr(cr.ticket_id, impact_summary="big")
    pending = t_storage.get_cr(cr.ticket_id)
    assert pending is not None
    cr_cred = signing_kit.approver.issue(cr_approval_request(pending), ttl_seconds=300)
    t_storage.save = lambda _t: (_ for _ in ()).throw(ConcurrentModificationError("stale ticket"))  # type: ignore[method-assign]
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="luna.core.tickets"):
        with pytest.raises(ConcurrentModificationError, match="stale ticket"):
            tm.approve_cr(cr.ticket_id, reason="ok", credential=cr_cred)
    assert "Could not release consumed approval nonce" in caplog.text


# ---- P3: Malformed registry & empty digest file warnings ---------------------------------------


def test_p3_malformed_registry_and_missing_fields_warn_without_prior_digest(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    approvers_file = tmp_path / "luna-approvers.json"
    approver = SigningKeyApprover(
        secret_reader=ConstantSecretReader(TEST_PASSPHRASE),
        key_file=tmp_path / "keys" / "approver.key.json",
        approvers_file=approvers_file,
        passphrase_env_present=lambda: False,
        scrypt_n=2**10,
    )
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: approver)
    monkeypatch.delenv("LUNA_APPROVER_KEY_FINGERPRINT", raising=False)

    # Corrupt JSON with no prior digest snapshot must still warn in both `approver show` and `doctor`.
    approvers_file.write_text("{broken json", encoding="utf-8")
    res_bad_json = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res_bad_json.exit_code == 0, res_bad_json.stdout
    payload = json.loads(res_bad_json.stdout)
    assert payload["approvers"] == []
    assert any("định dạng hỏng" in w for w in payload["warnings"])

    doc = RUNNER.invoke(app, ["--quiet", "doctor"])
    assert "định dạng hỏng" in doc.stdout

    # Entry dict missing required fields is rejected as malformed instead of polluting entries.
    approvers_file.write_text(
        json.dumps({"version": 1, "approvers": [{"label": "broken-only"}]}),
        encoding="utf-8",
    )
    assert approver.registered() == []
    assert approver.registry_is_malformed() is True
    res_missing = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res_missing.exit_code == 0, res_missing.stdout
    assert any("định dạng hỏng" in w for w in json.loads(res_missing.stdout)["warnings"])


def test_p3_empty_digest_file_flagged_as_changed_and_approvers_file_anchors_digest(
    tmp_path: Path,
) -> None:
    custom_approvers = tmp_path / "custom-ws" / "luna-approvers.json"
    settings = LunaSettings(luna_storage_dir=tmp_path / "other" / "sessions")
    approver = SigningKeyApprover(
        secret_reader=ConstantSecretReader(TEST_PASSPHRASE),
        key_file=tmp_path / "keys" / "approver.key.json",
        approvers_file=custom_approvers,
        settings=settings,
        passphrase_env_present=lambda: False,
        scrypt_n=2**10,
    )
    assert approver.registry_digest_file == custom_approvers.parent / ".luna" / "approvers-registry.sha256"

    approver.generate_key("owner")
    approver.register("owner")
    assert approver.check_registry_changed()[0] is False

    # Truncating the digest snapshot file to 0 bytes must be detected as a change/tamper.
    approver.registry_digest_file.write_text("", encoding="utf-8")
    changed, prev, curr = approver.check_registry_changed()
    assert changed is True
    assert prev == ""
    assert len(curr) == 64


# ---- P4: LLM adapter decode/parse hardening & API key redaction order --------------------------


@pytest.mark.asyncio
async def test_p4_antigravity_invalid_utf8_bridge_raises_llm_call_error(tmp_path: Path) -> None:
    bridge = tmp_path / "bridge.json"
    bridge.write_bytes(b"\xff\xfe\x00invalid-utf8")
    provider = AntigravityNativeProvider(bridge_file=bridge, allow_demo_fallback=False)

    with pytest.raises(LLMCallError) as e_gen:
        await provider.generate("hi")
    assert e_gen.value.code == "LLM_CALL_FAILED"
    assert e_gen.value.details["reason"] == "BRIDGE_READ_FAILED"

    with pytest.raises(LLMCallError) as e_struct:
        await provider.generate_structured("hi", _TinySchema)
    assert e_struct.value.code == "LLM_CALL_FAILED"
    assert e_struct.value.details["reason"] == "BRIDGE_READ_FAILED"


@pytest.mark.asyncio
async def test_p4_openai_and_gemini_null_content_and_non_dict_payload_raise_llm_call_error() -> None:
    bad_openai_payloads: list[Any] = [
        {"choices": [{"message": {"content": None}}]},
        {"choices": "not-a-list"},
        ["unexpected-list"],
    ]
    for body in bad_openai_payloads:
        transport = httpx.MockTransport(lambda _req, b=body: httpx.Response(200, json=b))
        client = httpx.AsyncClient(transport=transport)
        provider = OpenAICompatibleProvider(
            base_url="http://localhost:8000/v1",
            api_key="sk-test",
            model="test-model",
            max_retries=0,
            client=client,
        )
        with pytest.raises(LLMCallError) as err1:
            await provider.generate("hello")
        assert err1.value.code == "LLM_CALL_FAILED"
        with pytest.raises(LLMCallError) as err2:
            await provider.generate_structured("hello", _TinySchema)
        assert err2.value.code == "LLM_CALL_FAILED"
        await client.aclose()

    bad_gemini_payloads: list[Any] = [
        {"candidates": [{"content": None}]},
        {"candidates": [{"content": {"parts": None}}]},
        {"candidates": "not-a-list"},
        ["unexpected-list"],
    ]
    for body in bad_gemini_payloads:
        transport = httpx.MockTransport(lambda _req, b=body: httpx.Response(200, json=b))
        client = httpx.AsyncClient(transport=transport)
        provider = GeminiProvider(
            api_key="AIza" + "A" * 35,
            model="gemini-4-hydrogen",
            max_retries=0,
            client=client,
        )
        with pytest.raises(LLMCallError) as err1:
            await provider.generate("hello")
        assert err1.value.code == "LLM_CALL_FAILED"
        with pytest.raises(LLMCallError) as err2:
            await provider.generate_structured("hello", _TinySchema)
        assert err2.value.code == "LLM_CALL_FAILED"
        await client.aclose()


def test_p4_custom_api_key_containing_dlp_subpattern_is_fully_redacted() -> None:
    # Contains a Vietnam phone sub-pattern; redacting api_key BEFORE DLP prevents partial-key leak.
    tricky_key = "custom-prefix-0912345678-secret-tail"
    raw_err = f"Upstream rejected key={tricky_key} for {EMAIL}"

    gp = GeminiProvider(api_key=tricky_key, model="gemini-4-hydrogen")
    g_clean = gp._sanitize_error_text(raw_err)
    assert "custom-prefix" not in g_clean
    assert "secret-tail" not in g_clean
    assert EMAIL not in g_clean
    assert "[REDACTED_GEMINI_API_KEY]" in g_clean

    op = OpenAICompatibleProvider(base_url="http://localhost:8000/v1", api_key=tricky_key, model="m")
    o_clean = op._sanitize_error_text(raw_err)
    assert "custom-prefix" not in o_clean
    assert "secret-tail" not in o_clean
    assert EMAIL not in o_clean
    assert "[REDACTED_API_KEY]" in o_clean


# ---- P5: Shared state dir, session ID mismatch, CR sync retry, AUTH regex ----------------------


def test_p5_build_container_uses_shared_tmp_root_guard() -> None:
    tmp_sessions = Path(tempfile.gettempdir()) / "sessions"
    container = build_container(LunaSettings(), sessions_dir=tmp_sessions)
    store = container.approval_guard.nonce_store
    assert isinstance(store, FileNonceStore)
    assert store.path == tmp_sessions / ".approval-state" / "used-nonces.json"


def test_p5_session_storage_save_rejects_mismatched_session_id(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    target = tmp_path / "sessions" / "s-target.json"
    original_payload = json.dumps({"session_id": "s-other", "revision": 0, "schema_version": 1})
    target.write_text(original_payload, encoding="utf-8")

    with pytest.raises(SessionSchemaInvalidError) as err:
        storage.save(SessionState(session_id="s-target", title="overwrite attempt"))
    assert err.value.code == "SESSION_SCHEMA_INVALID"
    assert err.value.details["field"] == "session_id"
    assert target.read_text(encoding="utf-8") == original_payload


def test_p5_apply_cr_retries_linked_session_on_concurrent_modification(tmp_path: Path) -> None:
    sess_storage = SessionStorage(tmp_path / "sessions")
    sess_storage.save(SessionState(session_id="s-retry", title="t", spec_version="1.0"))
    t_storage = TicketStorage(tmp_path / "tickets")
    cr = ChangeRequest(ticket_id="CR-001", title="t", description="d", session_id="s-retry", door_type=DoorType.TYPE_2)
    cr.status = cr.status.APPROVED
    t_storage.save(cr)

    tm = TicketManager(storage=t_storage, event_bus=EventBus(), session_storage=sess_storage)
    real_sess_save = sess_storage.save
    raced = {"done": False}

    def racing_sess_save(sess: SessionState) -> Path:
        if not raced["done"]:
            raced["done"] = True
            rival = sess_storage.load("s-retry")
            rival.title = "concurrent update"
            real_sess_save(rival)
        return real_sess_save(sess)

    sess_storage.save = racing_sess_save  # type: ignore[method-assign]
    applied = tm.apply_cr("CR-001", actor="owner")
    assert applied.status.value == "APPLIED"
    assert applied.spec_version == "1.1"

    updated_session = sess_storage.load("s-retry")
    assert updated_session.spec_version == "1.1"
    assert updated_session.title == "concurrent update"
    assert any(entry.action == "CR_APPLIED" for entry in updated_session.audit_log)


def test_p5_auth_regex_enforces_boundary_on_ship_and_ial() -> None:
    assert _is_sensitive_name("AUTHORSHIP") is False
    assert _is_sensitive_name("AUTHORSHIP_INFO") is False
    assert _is_sensitive_name("AUTHORIAL") is False
    assert _is_sensitive_name("AUTHORIAL_NOTE") is False
    assert _is_sensitive_name("AUTHORSHIPPING") is True
    assert _is_sensitive_name("AUTHORIALIZE") is True
