"""BL-26 Wave 1 regression & adversarial tests: M1, M5, M6, and LOW-1 through LOW-6 (+ Decision 1A)."""

from __future__ import annotations

import asyncio
import logging
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from luna.application.governance import GovernanceService
from luna.core.errors import (
    EventLogWriteError,
    HumanApprovalRequiredError,
    InvalidInputError,
    SessionSchemaInvalidError,
)
from luna.core.events import BaseEvent, EventBus, EventType
from luna.core.persistence import SessionStorage
from luna.core.rework import HITLAction
from luna.core.security.dlp import ZeroTrustDLP, sanitize_data
from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel
from luna.execution.dispatcher import LiveHTTPDispatcher
from luna.execution.lifecycle.runtime import (
    SAFE_HOST_ENV_ALLOWLIST,
    DockerSandboxRuntime,
    build_sanitized_env,
    filter_extra_env,
)
from luna.execution.models import AdversarialPersona, HTTPTestScenario, ServiceConfig
from luna.phases.b5_breaker.sast import SASTScanner
from tests.dlp_samples import SECRET

# ---- M1: resolve_session_checkpoint blocks MCP on ALL actions and ALL checkpoint types ----------


def _seed_pending(storage: SessionStorage, sid: str, gate_type: str, *, door_type: str | None = None) -> None:
    artifacts: dict[str, Any] = {"requirement": "original requirement"}
    if door_type is not None:
        artifacts["bezos_door_classification"] = {"door_type": door_type, "reasons": ["test"]}
    session = SessionState(
        session_id=sid,
        title="Pending session",
        status=PipelineStatus.HITL_PENDING,
        trust_level=SessionTrustLevel.SELF_EVALUATED,
        artifacts=artifacts,
        pending_checkpoint={
            "checkpoint_id": f"hitl-{gate_type}-{sid}",
            "phase": "b0_intake" if "intake" in gate_type else "b0_planning",
            "gate_type": gate_type,
            "title": "Pending gate",
            "description": "d",
        },
    )
    storage.save(session)


@pytest.mark.parametrize(
    ("gate_type", "door_type"),
    [
        ("intake_gate", None),
        ("intake_self_evaluated", None),
        ("planning_gate", "type_2_two_way"),
        ("dependency_audit", "type_2_two_way"),
        ("type1_door", "type_1_one_way"),
    ],
)
@pytest.mark.parametrize("action", [HITLAction.APPROVE, HITLAction.FEEDBACK, HITLAction.EDIT, HITLAction.REJECT])
def test_m1_all_checkpoint_actions_reject_mcp_without_mutating_state(
    tmp_path: Path, gate_type: str, door_type: str | None, action: HITLAction
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    bus = EventBus()
    events: list[BaseEvent] = []
    bus.subscribe(events.append)
    sid = f"m1-{gate_type}-{action.value}"
    _seed_pending(storage, sid, gate_type, door_type=door_type)
    service = GovernanceService(session_storage=storage, event_bus=bus)

    with pytest.raises(HumanApprovalRequiredError) as err:
        asyncio.run(
            service.resolve_session_checkpoint(
                sid,
                action,
                reason="mcp attempt",
                feedback="try to rewrite requirement",
                entry_point="mcp",
            )
        )
    assert err.value.details["denial_reason"] == "ENTRY_POINT_FORBIDDEN"
    reloaded = storage.get(sid)
    assert reloaded is not None
    assert reloaded.status == PipelineStatus.HITL_PENDING
    assert reloaded.pending_checkpoint is not None
    assert reloaded.trust_level == SessionTrustLevel.SELF_EVALUATED
    assert reloaded.artifacts.requirement == "original requirement"
    assert reloaded.human_feedback_history == []
    assert reloaded.audit_log[-1].action == "HITL_APPROVAL_DENIED"
    assert reloaded.audit_log[-1].details["entry_point"] == "mcp"
    assert any(ev.event_type == EventType.APPROVAL_DENIED for ev in events)
    assert not any(ev.event_type == EventType.HITL_RESOLVED for ev in events)


@pytest.mark.parametrize("bad_channel", ["MCP", "agent", ""])
def test_m1_invalid_entry_point_is_rejected_fail_closed(tmp_path: Path, bad_channel: str) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    _seed_pending(storage, "m1-bad", "intake_gate")
    service = GovernanceService(session_storage=storage, event_bus=EventBus())
    with pytest.raises(InvalidInputError):
        asyncio.run(
            service.resolve_session_checkpoint(
                "m1-bad",
                HITLAction.FEEDBACK,
                feedback="x",
                entry_point=bad_channel,  # type: ignore[arg-type]
            )
        )


def test_m1_mcp_denial_records_credential_ref_when_credential_supplied(tmp_path: Path, signing_kit) -> None:
    from luna.core.ports.approver import credential_ref
    from luna.core.security.approval_requests import session_approval_request

    storage = SessionStorage(tmp_path / "sessions")
    _seed_pending(storage, "m1-credref", "intake_gate")
    sess = storage.get("m1-credref")
    assert sess is not None and sess.pending_checkpoint is not None
    req = session_approval_request(sess, sess.pending_checkpoint.model_dump(mode="json"))
    cred = signing_kit.approver.issue(req, ttl_seconds=300)
    service = GovernanceService(session_storage=storage, event_bus=EventBus())

    with pytest.raises(HumanApprovalRequiredError):
        asyncio.run(
            service.resolve_session_checkpoint(
                "m1-credref", HITLAction.APPROVE, reason="mcp with cred", credential=cred, entry_point="mcp"
            )
        )
    reloaded = storage.get("m1-credref")
    assert reloaded is not None
    assert reloaded.audit_log[-1].details["credential_ref"] == credential_ref(cred.signature)


def test_m1_cli_positive_control_still_approves_non_type1_and_records_feedback_entry_point(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    _seed_pending(storage, "m1-cli-ok", "intake_gate")
    _seed_pending(storage, "m1-cli-fb", "intake_gate")
    service = GovernanceService(session_storage=storage, event_bus=EventBus())

    approved = asyncio.run(
        service.resolve_session_checkpoint("m1-cli-ok", HITLAction.APPROVE, reason="ok", entry_point="cli")
    )
    assert approved.session.status == PipelineStatus.RUNNING

    fb = asyncio.run(
        service.resolve_session_checkpoint(
            "m1-cli-fb", HITLAction.FEEDBACK, feedback="add timeout", claimed_name="Lukas", entry_point="cli"
        )
    )
    assert fb.session.human_feedback_history[-1].entry_point == "cli"
    assert fb.session.audit_log[-1].details["entry_point"] == "cli"


# ---- M5: SessionStorage.save never overwrites corrupt or future-schema session files ------------


@pytest.mark.parametrize(
    ("label", "raw_bytes"),
    [
        ("broken_json", b"{not valid json"),
        ("json_array", b"[1, 2, 3]"),
        ("json_scalar", b'"just a string"'),
        ("invalid_utf8", b"\xff\xfe\x00\x80"),
        ("empty_dict", b"{}"),
        ("missing_sid", b'{"title": "no sid", "revision": 0}'),
        ("rev_str", b'{"session_id": "s", "revision": "corrupt"}'),
        ("rev_bool", b'{"session_id": "s", "revision": false}'),
        ("rev_null", b'{"session_id": "s", "revision": null}'),
        ("rev_neg", b'{"session_id": "s", "revision": -1}'),
        ("schema_future", b'{"session_id": "s", "schema_version": 99}'),
        ("schema_bool", b'{"session_id": "s", "schema_version": true}'),
    ],
)
def test_m5_save_refuses_to_overwrite_corrupt_or_newer_session_file(
    tmp_path: Path, label: str, raw_bytes: bytes
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    corrupt_path = tmp_path / "sessions" / f"corrupt-{label}.json"
    corrupt_path.write_bytes(raw_bytes)

    fresh = SessionState(session_id=f"corrupt-{label}", title="fresh replacement")
    assert fresh.revision == 0
    with pytest.raises(SessionSchemaInvalidError) as err:
        storage.save(fresh)
    assert err.value.code == "SESSION_SCHEMA_INVALID"
    assert corrupt_path.read_bytes() == raw_bytes


def test_m5_save_rejects_directory_occupying_session_path(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    dir_path = tmp_path / "sessions" / "corrupt-dir.json"
    dir_path.mkdir()

    with pytest.raises(SessionSchemaInvalidError):
        storage.save(SessionState(session_id="corrupt-dir", title="x"))
    assert dir_path.is_dir()


def test_m5_save_still_allows_legacy_dict_without_revision(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    legacy_path = tmp_path / "sessions" / "legacy-v030.json"
    legacy_path.write_text('{"session_id": "legacy-v030", "title": "old"}', encoding="utf-8")

    updated = SessionState(session_id="legacy-v030", title="migrated")
    storage.save(updated)
    assert updated.revision == 1
    reloaded = storage.get("legacy-v030")
    assert reloaded is not None and reloaded.title == "migrated"


# ---- M6: HardenedLocalRuntime & DockerSandboxRuntime fail-closed AUTH + no HOME/USERPROFILE -----


def test_m6_build_sanitized_env_excludes_home_and_userprofile(monkeypatch: pytest.MonkeyPatch) -> None:
    assert "HOME" not in SAFE_HOST_ENV_ALLOWLIST
    assert "USERPROFILE" not in SAFE_HOST_ENV_ALLOWLIST
    monkeypatch.setenv("HOME", "/home/secret-host-user")
    monkeypatch.setenv("USERPROFILE", r"C:\Users\SecretHostUser")
    env = build_sanitized_env(port=8123, host="127.0.0.1")
    assert "HOME" not in env
    assert "USERPROFILE" not in env


BENIGN_AUTHOR_NAMES = [
    "AUTHOR",
    "AUTHOR_NAME",
    "authorName",
    "author_email",
    "COAUTHOR_LIST",
    "BOOK_AUTHORS",
    "AUTHORED_BY",
    "AUTHORING_TOOL",
    "AUTHORSHIP",
    "AUTHORIAL",
]

SENSITIVE_AUTH_NAMES = [
    "AUTH",
    "API_AUTH",
    "AUTH_HEADER",
    "X-Auth-Header",
    "OAUTH",
    "OAUTH2_CLIENT",
    "AUTHN_MODE",
    "AUTHZ_POLICY",
    "AUTHENTICATION_URL",
    "AUTHORIZATION",
    "HTTP_AUTHORIZATION",
    "AUTHORISATION",
    "HTTP_AUTHORISATION",
    "AUTHOR_AUTH",
    "basicAuth",
    "BASICAUTH",
    "HTTPAUTH",
    "APIAUTH",
    "XAUTH",
    "proxyAuthorization",
    "authHeader",
    "AUTHHEADER",
    "AUTHPASS",
    "AUTHCREDS",
    "OAUTHHEADER",
    "OAUTHBEARER",
    "AuTh",
    "aUth",
    "author_AuTh",
    "passWord",
    "dbPassWord",
    "passWd",
    "secRet",
    "toKen",
    "priVate",
    "coOkie",
    "credEntial",
]


@pytest.mark.parametrize("benign", BENIGN_AUTHOR_NAMES)
def test_m6_auth_marker_keeps_benign_author_names_in_both_runtimes(tmp_path: Path, benign: str) -> None:
    kept, dropped = filter_extra_env({benign: "Lukas"})
    assert kept == {benign: "Lukas"} and dropped == []
    docker = DockerSandboxRuntime(image="python:3.12-slim")
    cmd = docker.build_docker_command(
        ServiceConfig(entrypoint="app.py", working_dir=str(tmp_path), env_vars={benign: "Lukas"}),
        port=8000,
        container_name="luna-m6-benign",
    )
    assert f"{benign}=Lukas" in cmd
    assert docker.dropped_env_names == []


@pytest.mark.parametrize("sensitive", SENSITIVE_AUTH_NAMES)
def test_m6_auth_marker_blocks_all_auth_variants_in_both_runtimes(tmp_path: Path, sensitive: str) -> None:
    kept, dropped = filter_extra_env({sensitive: "top-secret"})
    assert sensitive not in kept and dropped == [sensitive]
    docker = DockerSandboxRuntime(image="python:3.12-slim")
    cmd = docker.build_docker_command(
        ServiceConfig(entrypoint="app.py", working_dir=str(tmp_path), env_vars={sensitive: "top-secret"}),
        port=8000,
        container_name="luna-m6-sensitive",
    )
    assert not any(part.startswith(f"{sensitive}=") for part in cmd)
    assert docker.dropped_env_names == [sensitive]


# ---- LOW-1: VN_PHONE left boundary --------------------------------------------------------------


@pytest.mark.parametrize("safe_num", ["990912345678", "1230987654321", "09123456789", "ID0912345678", "++84912345678"])
def test_low1_vn_phone_does_not_match_inside_longer_numbers_or_ids(safe_num: str) -> None:
    res = ZeroTrustDLP().sanitize(f"code={safe_num} end")
    assert res.clean_text == f"code={safe_num} end"
    assert res.redacted_count == 0


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0912345678", "[REDACTED_VN_PHONE]"),
        ("+84912345678", "[REDACTED_VN_PHONE]"),
        ("(0912345678)", "([REDACTED_VN_PHONE])"),
        ("tel:+84912345678", "tel:[REDACTED_VN_PHONE]"),
        ("phone:0987654321", "phone:[REDACTED_VN_PHONE]"),
        ("phone_0912345678", "phone_[REDACTED_VN_PHONE]"),
    ],
)
def test_low1_vn_phone_redacts_exact_vietnam_numbers(raw: str, expected: str) -> None:
    res = ZeroTrustDLP().sanitize(raw)
    assert res.redacted_count == 1
    assert res.clean_text == expected


# ---- LOW-2: sanitize_data filters str & tuple dict keys losslessly and idempotently -------------


def test_low2_sanitize_data_redacts_str_and_tuple_keys_without_collision_loss() -> None:
    data: dict[Any, Any] = {
        SECRET: "ok",
        "alice@example.com": {"amount": 100},
        "bob@example.com": {"amount": 200},
        "nested": {("user", SECRET): "tuple-val", 42: "int-key"},
    }
    cleaned = sanitize_data(data)
    assert SECRET not in repr(cleaned)
    assert "alice@example.com" not in repr(cleaned)
    assert "bob@example.com" not in repr(cleaned)
    assert cleaned["[REDACTED_OPENAI_API_KEY]"] == "ok"
    assert cleaned["[REDACTED_EMAIL]"] == {"amount": 100}
    assert cleaned["[REDACTED_EMAIL]#2"] == {"amount": 200}
    assert cleaned["nested"][("user", "[REDACTED_OPENAI_API_KEY]")] == "tuple-val"
    assert cleaned["nested"][42] == "int-key"
    # Property 10: idempotency must hold even with disambiguated keys.
    assert sanitize_data(cleaned) == cleaned


# ---- LOW-3: SAST patterns aligned with DLP (OPENSSH, gho/ghs/ghu/ghr 36/76, AQ., AWS) ----------


@pytest.mark.parametrize(
    ("secret", "expected_rule"),
    [
        ("-----BEGIN OPENSSH PRIVATE KEY-----", "PRIVATE_KEY_LEAK"),
        ("gho_" + "A" * 36, "HARDCODED_GITHUB_TOKEN"),
        ("ghs_" + "B" * 36, "HARDCODED_GITHUB_TOKEN"),
        ("ghu_" + "C" * 36, "HARDCODED_GITHUB_TOKEN"),
        ("ghr_" + "D" * 36, "HARDCODED_GITHUB_TOKEN"),
        ("ghr_" + "E" * 76, "HARDCODED_GITHUB_TOKEN"),
        ("AQ." + "a" * 40 + "-", "HARDCODED_GEMINI_KEY"),
        ("ASIAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
        ("ABIAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
        ("ACCAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
    ],
)
def test_low3_sast_detects_all_aligned_secret_variants(secret: str, expected_rule: str) -> None:
    findings = SASTScanner.scan_source(f'VALUE = "{secret}"\n', "sample.py")
    assert any(f.rule_id == expected_rule for f in findings), (expected_rule, findings)
    assert SASTScanner.rules_checked() == 11


@pytest.mark.parametrize(
    ("non_secret", "rule"),
    [
        ("xghs_" + "A" * 36, "HARDCODED_GITHUB_TOKEN"),
        ("ghs_" + "A" * 40, "HARDCODED_GITHUB_TOKEN"),
        ("XAQ." + "a" * 40, "HARDCODED_GEMINI_KEY"),
        ("aq." + "a" * 40, "HARDCODED_GEMINI_KEY"),
        ("XASIAIOSFODNN7EXAMPLE", "AWS_ACCESS_KEY"),
        ("-----BEGIN FAKE PRIVATE KEY-----", "PRIVATE_KEY_LEAK"),
    ],
)
def test_low3_sast_aligned_rules_respect_word_and_case_boundaries(non_secret: str, rule: str) -> None:
    findings = SASTScanner.scan_source(f'VALUE = "{non_secret}"\n', "sample.py")
    assert all(f.rule_id != rule for f in findings), (rule, findings)


# ---- LOW-4: list_sessions handles non-dict JSON, bad updated_at, and directory entries ----------


def test_low4_list_sessions_handles_corrupt_types_and_non_string_updated_at(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    storage.save(SessionState(session_id="good-1", title="Valid"))
    (tmp_path / "sessions" / "bad-list.json").write_text("[1, 2, 3]", encoding="utf-8")
    (tmp_path / "sessions" / "bad-json.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "sessions" / "bad-utf8.json").write_bytes(b"\xff\xfe")
    (tmp_path / "sessions" / "bad-ts.json").write_text(
        '{"session_id": "bad-ts", "title": "Null ts", "updated_at": null}', encoding="utf-8"
    )
    (tmp_path / "sessions" / "bad-dir.json").mkdir()

    with caplog.at_level(logging.WARNING, logger="luna.core.persistence"):
        items = storage.list_sessions()

    ids = [i["session_id"] for i in items]
    assert ids == ["good-1", "bad-ts"]
    assert items[1]["updated_at"] == ""
    for fname in ("bad-list.json", "bad-json.json", "bad-utf8.json", "bad-ts.json", "bad-dir.json"):
        assert fname in caplog.text


# ---- LOW-5: LiveHTTPDispatcher uses perf_counter on both success and network-error paths --------


@pytest.mark.parametrize("raise_net_err", [False, True])
def test_low5_dispatcher_uses_perf_counter_on_success_and_error_paths(
    monkeypatch: pytest.MonkeyPatch, raise_net_err: bool
) -> None:
    from types import SimpleNamespace

    def forbid_wall_clock() -> float:
        raise AssertionError("execute_scenario must not call time.time()")

    ticks = iter([10.0, 10.25])
    # Replace only the `time` reference inside dispatcher module so httpx/stdlib keep real `time`.
    monkeypatch.setattr(
        "luna.execution.dispatcher.time",
        SimpleNamespace(time=forbid_wall_clock, perf_counter=lambda: next(ticks)),
    )

    def handler(req: httpx.Request) -> httpx.Response:
        if raise_net_err:
            raise httpx.ConnectError("connection refused")
        return httpx.Response(200, text="ok")

    dispatcher = LiveHTTPDispatcher(client=httpx.Client(transport=httpx.MockTransport(handler)))
    scenario = HTTPTestScenario(
        scenario_id="S-CLOCK",
        persona=AdversarialPersona.BUSINESS_QA,
        method="GET",
        path="/ping",
        expected_status_codes=[200],
        description="monotonic clock test",
    )
    res = dispatcher.execute_scenario("http://mock", scenario)
    assert res.latency_ms == 250.0
    assert res.is_network_error is raise_net_err


# ---- LOW-6 + Decision 1A: append_event flushes BEFORE fsync, and delete removes both files ------


def test_low6_append_event_flushes_before_fsync_and_surfaces_oserror(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    call_order: list[str] = []
    real_open = open
    real_fsync = os.fsync

    class _TrackingFile:
        def __init__(self, inner: Any) -> None:
            self._inner = inner

        def write(self, data: str) -> int:
            call_order.append("write")
            return int(self._inner.write(data))

        def flush(self) -> None:
            call_order.append("flush")
            self._inner.flush()

        def fileno(self) -> int:
            return int(self._inner.fileno())

        def __enter__(self) -> _TrackingFile:
            self._inner.__enter__()
            return self

        def __exit__(self, *args: Any) -> None:
            self._inner.__exit__(*args)

    def spy_open(file: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        fh = real_open(file, mode, *args, **kwargs)
        return _TrackingFile(fh) if "a" in mode else fh

    def spy_fsync(fd: int) -> None:
        call_order.append("fsync")
        real_fsync(fd)

    monkeypatch.setattr("builtins.open", spy_open)
    monkeypatch.setattr("luna.core.persistence.os.fsync", spy_fsync)
    storage.append_event("ev-sync", BaseEvent(session_id="ev-sync", event_type=EventType.TASK_STARTED, payload={}))
    assert call_order == ["write", "flush", "fsync"]

    def fail_fsync(fd: int) -> None:
        raise OSError("disk flush failed")

    monkeypatch.setattr("luna.core.persistence.os.fsync", fail_fsync)
    with pytest.raises(EventLogWriteError) as err:
        storage.append_event("ev-sync", BaseEvent(session_id="ev-sync", event_type=EventType.TASK_STARTED, payload={}))
    assert err.value.code == "EVENT_LOG_WRITE_FAILED"


def test_decision_1a_delete_removes_both_session_and_event_log(tmp_path: Path) -> None:
    storage = SessionStorage(tmp_path / "sessions")
    storage.save(SessionState(session_id="del-1a", title="to delete"))
    assert (tmp_path / "sessions" / "del-1a.json").is_file()
    assert (tmp_path / "sessions" / "del-1a.events.jsonl").is_file()
    assert storage.delete("del-1a") is True
    assert not (tmp_path / "sessions" / "del-1a.json").exists()
    assert not (tmp_path / "sessions" / "del-1a.events.jsonl").exists()
