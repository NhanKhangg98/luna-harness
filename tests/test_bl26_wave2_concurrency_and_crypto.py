"""BL-26 Wave 2 regression, concurrency & crypto adversarial tests: M2, M3, and M4 (Decision 2A)."""

from __future__ import annotations

import json
import logging
import subprocess
import sys
import time
from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.adapters.approval.signing_key import SigningKeyApprover
from luna.cli import app
from luna.core.errors import ConcurrentModificationError, InternalStateError
from luna.core.events import EventBus
from luna.core.ports.approver import MAX_APPROVAL_TTL_SECONDS, ApprovalRequest
from luna.core.security.approval_guard import ApprovalGuard
from luna.core.security.nonce_store import FileNonceStore, InMemoryNonceStore
from luna.core.tickets import BugTicket, ChangeRequest, DoorType, TicketManager, TicketStorage
from tests.approval_fakes import ConstantSecretReader, HmacFakeApprover, build_payload
from tests.conftest import FIXED_NOW, TEST_PASSPHRASE, TEST_SCRYPT_N

RUNNER = CliRunner()

# ---- M2: TicketStorage revision optimistic locking & corrupt file protection --------------------


def test_m2_ticket_revision_increments_and_blocks_stale_writer(tmp_path: Path) -> None:
    storage = TicketStorage(tmp_path / "tickets")
    manager = TicketManager(storage=storage, event_bus=EventBus())

    cr = manager.create_cr(title="Change schema", description="d", door_type=DoorType.TYPE_1)
    assert cr.revision == 1

    copy_a = storage.get_cr(cr.ticket_id)
    copy_b = storage.get_cr(cr.ticket_id)
    assert copy_a is not None and copy_b is not None
    assert copy_a.revision == copy_b.revision == 1

    copy_a.title = "Writer A wins"
    storage.save(copy_a)
    assert copy_a.revision == 2

    disk_before = (tmp_path / "tickets" / f"{cr.ticket_id}.json").read_text(encoding="utf-8")
    copy_b.title = "Writer B stale"
    with pytest.raises(ConcurrentModificationError) as err:
        storage.save(copy_b)
    assert err.value.code == "CONCURRENT_MODIFICATION"
    assert err.value.details == {
        "ticket_id": cr.ticket_id,
        "expected_revision": 1,
        "disk_revision": 2,
    }
    assert (tmp_path / "tickets" / f"{cr.ticket_id}.json").read_text(encoding="utf-8") == disk_before


def test_m2_bug_ticket_also_enforces_revision_and_legacy_upgrade(tmp_path: Path) -> None:
    storage = TicketStorage(tmp_path / "tickets")
    legacy_path = tmp_path / "tickets" / "BUG-001.json"
    legacy_bug = BugTicket(ticket_id="BUG-001", title="legacy", description="d")
    raw = legacy_bug.model_dump(mode="json")
    raw.pop("revision", None)
    legacy_path.write_text(json.dumps(raw), encoding="utf-8")

    loaded = storage.get_bug("BUG-001")
    assert loaded is not None and loaded.revision == 0
    loaded.title = "upgraded"
    storage.save(loaded)
    assert loaded.revision == 1
    reloaded = storage.get_bug("BUG-001")
    assert reloaded is not None and reloaded.revision == 1 and reloaded.title == "upgraded"


@pytest.mark.parametrize(
    ("label", "raw_bytes"),
    [
        ("broken_json", b"{not json"),
        ("json_array", b"[1, 2]"),
        ("empty_dict", b"{}"),
        ("rev_bool", b'{"ticket_id": "CR-001", "revision": false}'),
        ("rev_str", b'{"ticket_id": "CR-001", "revision": "bad"}'),
        ("rev_neg", b'{"ticket_id": "CR-001", "revision": -1}'),
        ("bad_utf8", b"\xff\xfe"),
    ],
)
def test_m2_save_refuses_to_overwrite_corrupt_ticket_file(tmp_path: Path, label: str, raw_bytes: bytes) -> None:
    storage = TicketStorage(tmp_path / "tickets")
    corrupt = tmp_path / "tickets" / "CR-001.json"
    corrupt.write_bytes(raw_bytes)
    fresh = ChangeRequest(ticket_id="CR-001", title=label, description="d")
    with pytest.raises(InternalStateError):
        storage.save(fresh)
    assert corrupt.read_bytes() == raw_bytes


TICKET_RACE_WORKER = """
import os, sys, time
from pathlib import Path
from luna.core.errors import ConcurrentModificationError
from luna.core.tickets import TicketStorage

tickets_dir, sync_dir, name, rounds = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3], int(sys.argv[4])
storage = TicketStorage(tickets_dir)

def write_atomic(path: Path, text: str) -> None:
    tmp = path.with_suffix(".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)

for r in range(rounds):
    cr = storage.get_cr("CR-001")
    write_atomic(sync_dir / f"loaded-{r}-{name}", str(cr.revision))
    deadline = time.monotonic() + 30
    while not (sync_dir / f"go-{r}").exists():
        if time.monotonic() > deadline:
            sys.exit(2)
        time.sleep(0.005)
    cr.title = f"round-{r}-{name}"
    try:
        storage.save(cr)
        outcome = "OK"
    except ConcurrentModificationError:
        outcome = "CONCURRENT_MODIFICATION"
    write_atomic(sync_dir / f"result-{r}-{name}", outcome)
"""


def test_m2_two_processes_same_ticket_revision_exactly_one_wins(tmp_path: Path) -> None:
    tickets_dir = tmp_path / "tickets"
    sync_dir = tmp_path / "sync"
    sync_dir.mkdir()
    storage = TicketStorage(tickets_dir)
    storage.save(ChangeRequest(ticket_id="CR-001", title="seed", description="d"))
    script = tmp_path / "ticket_worker.py"
    script.write_text(TICKET_RACE_WORKER, encoding="utf-8")
    rounds = 10
    procs = {
        name: subprocess.Popen([sys.executable, str(script), str(tickets_dir), str(sync_dir), name, str(rounds)])
        for name in ("a", "b")
    }

    def wait_for(path: Path, name: str) -> None:
        deadline = time.monotonic() + 45
        while not path.exists():
            assert time.monotonic() < deadline, f"timeout waiting for {path.name}"
            if procs[name].poll() is not None and not path.exists():
                raise AssertionError(f"worker {name} exited ({procs[name].returncode}) before {path.name}")
            time.sleep(0.005)

    try:
        for r in range(rounds):
            for name in ("a", "b"):
                wait_for(sync_dir / f"loaded-{r}-{name}", name)
            loaded = {(sync_dir / f"loaded-{r}-{n}").read_text(encoding="utf-8") for n in ("a", "b")}
            assert len(loaded) == 1
            before = int(loaded.pop())
            (sync_dir / f"go-{r}").write_text("go", encoding="utf-8")
            for name in ("a", "b"):
                wait_for(sync_dir / f"result-{r}-{name}", name)
            results = sorted((sync_dir / f"result-{r}-{n}").read_text(encoding="utf-8") for n in ("a", "b"))
            assert results == ["CONCURRENT_MODIFICATION", "OK"], f"round {r}: {results}"
            after = storage.get_cr("CR-001")
            assert after is not None and after.revision == before + 1
    finally:
        for p in procs.values():
            p.wait(timeout=15)


# ---- M3: ApprovalGuard nonce replay protection & 168h TTL ceiling -------------------------------


def test_m3_replaying_same_credential_is_denied_in_memory_and_across_file_guards(tmp_path: Path) -> None:
    approver = HmacFakeApprover()
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    cred = approver.sign_payload(build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW))

    mem_guard = ApprovalGuard(approver, nonce_store=InMemoryNonceStore())
    assert mem_guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).accepted is True
    replay = mem_guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW + timedelta(seconds=10))
    assert replay.accepted is False
    assert replay.denial_reason == "CREDENTIAL_REPLAYED"

    # Durable cross-instance replay detection via FileNonceStore (e.g. separate CLI invocations).
    nonce_file = tmp_path / "used-nonces.json"
    cred2 = approver.sign_payload(build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW))
    g1 = ApprovalGuard(approver, nonce_store=FileNonceStore(nonce_file))
    g2 = ApprovalGuard(approver, nonce_store=FileNonceStore(nonce_file))
    assert g1.authorize(req, cred2, entry_point="cli", now=FIXED_NOW).accepted is True
    replay2 = g2.authorize(req, cred2, entry_point="cli", now=FIXED_NOW + timedelta(seconds=5))
    assert replay2.accepted is False
    assert replay2.denial_reason == "CREDENTIAL_REPLAYED"


def test_m3_failed_authorization_does_not_burn_nonce_and_baseline_verify_is_repeatable() -> None:
    approver = HmacFakeApprover()
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    wrong_req = req.model_copy(update={"object_id": "CR-999"})
    cred = approver.sign_payload(build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW))
    guard = ApprovalGuard(approver)

    assert guard.authorize(wrong_req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == "OBJECT_ID_MISMATCH"
    assert guard.authorize(req, cred, entry_point="mcp", now=FIXED_NOW).denial_reason == "ENTRY_POINT_FORBIDDEN"
    # Nonce must remain usable for the real object on CLI, then rejected on second valid call.
    assert guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).accepted is True
    assert guard.authorize(req, cred, entry_point="cli", now=FIXED_NOW).denial_reason == "CREDENTIAL_REPLAYED"

    # Repeatable baseline verification never consumes a nonce.
    base_req = ApprovalRequest(purpose="baseline", object_type="test_baseline", object_id="tests", content_sha256="b" * 64)
    base_cred = approver.sign_payload(
        build_payload(base_req, fingerprint=approver.fingerprint, ttl_seconds=None, issued_at=FIXED_NOW)
    )
    for _ in range(3):
        assert guard.verify_signature(base_req, base_cred, entry_point="mcp", now=FIXED_NOW).accepted is True


def test_m3_guard_enforces_168h_ttl_ceiling_clock_skew_and_non_empty_nonce() -> None:
    approver = HmacFakeApprover()
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    guard = ApprovalGuard(approver)

    # Exact 168h ceiling is accepted.
    at_limit = approver.sign_payload(
        build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=MAX_APPROVAL_TTL_SECONDS, issued_at=FIXED_NOW)
    )
    assert guard.authorize(req, at_limit, entry_point="cli", now=FIXED_NOW).accepted is True

    # 168h + 1s is denied even at issuance time.
    over_limit = approver.sign_payload(
        build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=MAX_APPROVAL_TTL_SECONDS + 1, issued_at=FIXED_NOW)
    )
    assert guard.authorize(req, over_limit, entry_point="cli", now=FIXED_NOW).denial_reason == "CREDENTIAL_TTL_EXCEEDED"

    # expires_at <= issued_at is denied.
    inverted = approver.sign_payload(
        build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW).model_copy(
            update={"expires_at": FIXED_NOW.strftime("%Y-%m-%dT%H:%M:%SZ")}
        )
    )
    assert guard.authorize(req, inverted, entry_point="cli", now=FIXED_NOW).denial_reason == "SIGNATURE_INVALID"

    # Future-dated issued_at (> 60s skew) cannot be used to stretch effective lifetime.
    future_issued = approver.sign_payload(
        build_payload(
            req,
            fingerprint=approver.fingerprint,
            ttl_seconds=MAX_APPROVAL_TTL_SECONDS,
            issued_at=FIXED_NOW + timedelta(minutes=5),
        )
    )
    assert guard.authorize(req, future_issued, entry_point="cli", now=FIXED_NOW).denial_reason == "SIGNATURE_INVALID"

    # Blank nonce is denied.
    blank_nonce = approver.sign_payload(
        build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW).model_copy(
            update={"nonce": "   "}
        )
    )
    assert guard.authorize(req, blank_nonce, entry_point="cli", now=FIXED_NOW).denial_reason == "SIGNATURE_INVALID"


def test_m3_file_nonce_store_prunes_expired_and_fails_closed_on_corruption(tmp_path: Path) -> None:
    nonce_file = tmp_path / "used-nonces.json"
    store = FileNonceStore(nonce_file)
    assert store.consume("n1", FIXED_NOW + timedelta(seconds=60), now=FIXED_NOW) is True
    assert store.consume("n1", FIXED_NOW + timedelta(seconds=60), now=FIXED_NOW + timedelta(seconds=30)) is False
    # After n1 expires, writing n2 prunes n1 from disk.
    later = FIXED_NOW + timedelta(seconds=120)
    assert store.consume("n2", later + timedelta(seconds=60), now=later) is True
    raw = json.loads(nonce_file.read_text(encoding="utf-8"))
    assert list(raw["nonces"]) == ["n2"]

    # Corrupt nonce store refuses fail-closed instead of wiping history.
    nonce_file.write_text("{corrupt", encoding="utf-8")
    with pytest.raises(InternalStateError):
        store.consume("n3", later + timedelta(seconds=60), now=later)


NONCE_RACE_WORKER = """
import os, sys, time
from datetime import datetime, timezone
from pathlib import Path
from luna.core.security.nonce_store import FileNonceStore

nonce_path, sync_dir, name = Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3]
store = FileNonceStore(nonce_path)
now = datetime(2026, 12, 13, 12, 0, 0, tzinfo=timezone.utc)
exp = datetime(2026, 12, 13, 13, 0, 0, tzinfo=timezone.utc)
tmp = sync_dir / f"ready-{name}.tmp"
tmp.write_text("ready", encoding="utf-8")
os.replace(tmp, sync_dir / f"ready-{name}")
deadline = time.monotonic() + 30
while not (sync_dir / "go").exists():
    if time.monotonic() > deadline:
        sys.exit(2)
    time.sleep(0.002)
ok = store.consume("shared-race-nonce", exp, now=now)
print("OK" if ok else "REPLAY")
"""


def test_m3_file_nonce_store_two_processes_same_nonce_exactly_one_wins(tmp_path: Path) -> None:
    nonce_file = tmp_path / "used-nonces.json"
    sync_dir = tmp_path / "sync"
    sync_dir.mkdir()
    script = tmp_path / "nonce_worker.py"
    script.write_text(NONCE_RACE_WORKER, encoding="utf-8")
    p1 = subprocess.Popen([sys.executable, str(script), str(nonce_file), str(sync_dir), "a"], stdout=subprocess.PIPE, text=True)
    p2 = subprocess.Popen([sys.executable, str(script), str(nonce_file), str(sync_dir), "b"], stdout=subprocess.PIPE, text=True)
    deadline = time.monotonic() + 30
    while not ((sync_dir / "ready-a").exists() and (sync_dir / "ready-b").exists()):
        assert time.monotonic() < deadline, "timeout waiting for nonce workers"
        time.sleep(0.005)
    (sync_dir / "go").write_text("go", encoding="utf-8")
    out1, _ = p1.communicate(timeout=20)
    out2, _ = p2.communicate(timeout=20)
    assert p1.returncode == 0 and p2.returncode == 0
    assert sorted([out1.strip(), out2.strip()]) == ["OK", "REPLAY"]


def test_m3_file_nonce_store_preserves_subsecond_expiry_and_rejects_replay(tmp_path: Path) -> None:
    """BLOCKER-1 regression: sub-second expires_at (.900000Z) must not allow replay at .100000Z."""
    approver = HmacFakeApprover()
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    exp_subsec = FIXED_NOW + timedelta(seconds=60, microseconds=900_000)
    payload = build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=60, issued_at=FIXED_NOW).model_copy(
        update={"expires_at": exp_subsec.isoformat().replace("+00:00", "Z")}
    )
    cred = approver.sign_payload(payload)
    nonce_file = tmp_path / "used-nonces.json"
    g1 = ApprovalGuard(approver, nonce_store=FileNonceStore(nonce_file))
    g2 = ApprovalGuard(approver, nonce_store=FileNonceStore(nonce_file))
    assert g1.authorize(req, cred, entry_point="cli", now=FIXED_NOW).accepted is True
    # Replay at +60.1s (still valid before +60.9s): must still be detected as CREDENTIAL_REPLAYED.
    probe_time = FIXED_NOW + timedelta(seconds=60, microseconds=100_000)
    replay = g2.authorize(req, cred, entry_point="cli", now=probe_time)
    assert replay.accepted is False
    assert replay.denial_reason == "CREDENTIAL_REPLAYED"


def test_m3_concurrent_save_failure_releases_nonce_for_retry(tmp_path: Path, signing_kit) -> None:
    """MAJOR-1 regression: a CONCURRENT_MODIFICATION on save must not permanently burn the Owner's token."""
    from luna.core.security.approval_requests import cr_approval_request

    storage = TicketStorage(tmp_path / "tickets")
    nonce_store = FileNonceStore(tmp_path / "used-nonces.json")
    guard = ApprovalGuard(signing_kit.approver, nonce_store=nonce_store)
    manager = TicketManager(storage=storage, event_bus=EventBus(), approval_guard=guard)
    cr = manager.create_cr(title="Schema change", description="d", door_type=DoorType.TYPE_1)
    manager.assess_cr(cr.ticket_id, impact_summary="breaks v1")
    pending = storage.get_cr(cr.ticket_id)
    assert pending is not None
    cred = signing_kit.approver.issue(cr_approval_request(pending), ttl_seconds=300)

    # Simulate another process bumping ticket revision right before save() runs inside approve_cr.
    original_save = storage.save
    conflict_once = {"triggered": False}

    def racing_save(ticket: ChangeRequest | BugTicket) -> Path:
        if not conflict_once["triggered"] and getattr(ticket, "status", None) and str(ticket.status.value) == "APPROVED":
            conflict_once["triggered"] = True
            rival = storage.get_cr(cr.ticket_id)
            assert rival is not None
            rival.record_history("rival", "CONCURRENT_NOTE", {})
            original_save(rival)
        return original_save(ticket)

    storage.save = racing_save  # type: ignore[method-assign]
    with pytest.raises(ConcurrentModificationError):
        manager.approve_cr(cr.ticket_id, reason="owner ok", credential=cred)

    # Reload and retry with the SAME credential: succeeds because the failed write released the nonce.
    approved = manager.approve_cr(cr.ticket_id, reason="owner ok retry", credential=cred)
    assert approved.status.value == "APPROVED"
    # After a real persisted approval, replaying the same nonce on guard MUST fail.
    assert guard.authorize(cr_approval_request(pending), cred, entry_point="cli").denial_reason == "CREDENTIAL_REPLAYED"


def test_m2_ticket_get_and_list_survive_corrupt_files_and_save_checks_id_mismatch(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    """BLOCKER-5 regression: corrupt ticket files never crash get() or list_tickets()."""
    storage = TicketStorage(tmp_path / "tickets")
    storage.save(ChangeRequest(ticket_id="CR-001", title="valid", description="d"))
    (tmp_path / "tickets" / "CR-002.json").write_text("[1, 2, 3]", encoding="utf-8")
    (tmp_path / "tickets" / "CR-003.json").write_bytes(b"\xff\xfe")
    (tmp_path / "tickets" / "CR-004.json").write_text("{broken", encoding="utf-8")
    (tmp_path / "tickets" / "CR-005.json").write_text(
        json.dumps({"ticket_id": "CR-999", "title": "wrong id", "description": "d"}), encoding="utf-8"
    )

    with caplog.at_level(logging.WARNING, logger="luna.core.tickets"):
        assert storage.get("CR-002") is None
        assert storage.get("CR-003") is None
        assert storage.get("CR-004") is None
        listed = storage.list_tickets()
    assert {t.ticket_id for t in listed} == {"CR-001", "CR-999"}
    assert "CR-002.json" in caplog.text and "CR-003.json" in caplog.text

    # Mismatched stored ticket_id refuses overwrite on save().
    with pytest.raises(InternalStateError):
        storage.save(ChangeRequest(ticket_id="CR-005", title="overwrite", description="d"))


def test_m2_apply_cr_does_not_mutate_session_when_ticket_save_conflicts(tmp_path: Path) -> None:
    from luna.core.persistence import SessionStorage
    from luna.core.state import SessionState

    sess_storage = SessionStorage(tmp_path / "sessions")
    sess_storage.save(SessionState(session_id="s-apply", title="t", spec_version="1.0"))
    t_storage = TicketStorage(tmp_path / "tickets")
    cr = ChangeRequest(ticket_id="CR-001", title="t", description="d", session_id="s-apply", door_type=DoorType.TYPE_2)
    cr.status = cr.status.APPROVED
    t_storage.save(cr)

    manager = TicketManager(storage=t_storage, event_bus=EventBus(), session_storage=sess_storage)
    real_save = t_storage.save

    def conflict_save(ticket: ChangeRequest | BugTicket) -> Path:
        raise ConcurrentModificationError("conflict", details={"ticket_id": ticket.ticket_id})

    t_storage.save = conflict_save  # type: ignore[method-assign]
    with pytest.raises(ConcurrentModificationError):
        manager.apply_cr("CR-001")
    t_storage.save = real_save  # type: ignore[method-assign]

    unchanged = sess_storage.get("s-apply")
    assert unchanged is not None and unchanged.spec_version == "1.0"


# ---- M4: Approver registry change detection & pinning warnings (Decision 2A) --------------------


def test_m4_registry_change_emits_warning_on_check_and_verify(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    approver = SigningKeyApprover(
        secret_reader=ConstantSecretReader(TEST_PASSPHRASE),
        key_file=tmp_path / "keys" / "approver.key.json",
        approvers_file=tmp_path / "luna-approvers.json",
        passphrase_env_present=lambda: False,
        scrypt_n=TEST_SCRYPT_N,
    )
    approver.generate_key("owner")
    approver.register()
    changed, _, digest_before = approver.check_registry_changed()
    assert changed is False and len(digest_before) == 64

    # Simulate external tampering of luna-approvers.json (appending a rogue public key).
    data = json.loads(approver.approvers_file.read_text(encoding="utf-8"))
    data["approvers"].append(
        {"label": "rogue", "algorithm": "ed25519", "public_key": "AAAA", "fingerprint": "SHA256:" + "0" * 64}
    )
    approver.approvers_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    with caplog.at_level(logging.WARNING, logger="luna.adapters.approval.signing_key"):
        changed_after, prev, curr = approver.check_registry_changed()
    assert changed_after is True
    assert prev == digest_before and curr != prev
    assert "changed since last recorded digest" in caplog.text

    # Also triggers on verify().
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)
    cred = approver.issue(req, ttl_seconds=300)
    caplog.clear()
    with caplog.at_level(logging.WARNING, logger="luna.adapters.approval.signing_key"):
        verified = approver.verify(cred)
    assert verified.approver_label == "owner"
    assert "changed since last recorded digest" in caplog.text


def test_m4_unpinned_guard_logs_warning_and_pinned_guard_stays_quiet(caplog: pytest.LogCaptureFixture) -> None:
    approver = HmacFakeApprover()
    req = ApprovalRequest(purpose="approve", object_type="cr", object_id="CR-001", content_sha256="a" * 64)

    cred1 = approver.sign_payload(build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW))
    with caplog.at_level(logging.WARNING, logger="luna.core.security.approval_guard"):
        assert ApprovalGuard(approver).authorize(req, cred1, entry_point="cli", now=FIXED_NOW).accepted is True
    assert "without pinned_fingerprints configured" in caplog.text

    caplog.clear()
    cred2 = approver.sign_payload(build_payload(req, fingerprint=approver.fingerprint, ttl_seconds=300, issued_at=FIXED_NOW))
    pinned_guard = ApprovalGuard(approver, pinned_fingerprints=frozenset({approver.fingerprint}))
    with caplog.at_level(logging.WARNING, logger="luna.core.security.approval_guard"):
        assert pinned_guard.authorize(req, cred2, entry_point="cli", now=FIXED_NOW).accepted is True
    assert "without pinned_fingerprints configured" not in caplog.text


def test_m4_approver_show_and_doctor_surface_pinning_and_registry_drift(
    signing_kit, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    monkeypatch.delenv("LUNA_APPROVER_KEY_FINGERPRINT", raising=False)

    # 1. Unpinned approver show (--json and console).
    res_unpinned = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res_unpinned.exit_code == 0, res_unpinned.stdout
    payload = json.loads(res_unpinned.stdout)
    assert payload["pinned"] is False
    assert payload["registry_changed"] is False
    assert len(payload["registry_sha256"]) == 64
    assert any("LUNA_APPROVER_KEY_FINGERPRINT" in w for w in payload["warnings"])

    # 2. Pinned approver show has zero warnings.
    monkeypatch.setenv("LUNA_APPROVER_KEY_FINGERPRINT", signing_kit.fingerprint)
    res_pinned = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res_pinned.exit_code == 0, res_pinned.stdout
    pinned_payload = json.loads(res_pinned.stdout)
    assert pinned_payload["pinned"] is True
    assert pinned_payload["pinned_fingerprints"] == [signing_kit.fingerprint]
    assert pinned_payload["warnings"] == []

    # 3. External registry modification surfaces registry_changed=True in approver show & doctor.
    data = json.loads(signing_kit.approver.approvers_file.read_text(encoding="utf-8"))
    data["approvers"].append(
        {"label": "extra", "algorithm": "ed25519", "public_key": "AAAA", "fingerprint": "SHA256:" + "1" * 64}
    )
    signing_kit.approver.approvers_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
    res_drift = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res_drift.exit_code == 0, res_drift.stdout
    drift_payload = json.loads(res_drift.stdout)
    assert drift_payload["registry_changed"] is True
    assert any("đã thay đổi" in w for w in drift_payload["warnings"])

    doc = RUNNER.invoke(app, ["--quiet", "doctor"])
    assert "đã thay đổi" in doc.stdout

    # 4. Deleted/emptied luna-approvers.json must STILL show drift warning in `luna doctor` (BLOCKER-3).
    signing_kit.approver.approvers_file.unlink()
    doc_deleted = RUNNER.invoke(app, ["--quiet", "doctor"])
    assert "đã thay đổi" in doc_deleted.stdout

    # 5. Corrupt approvers.json (non-list approvers & invalid UTF-8) never crashes show/doctor (BLOCKER-2).
    for raw_bad in (b'{"approvers": 123}', b'{"approvers": true}', b"\xff\xfe"):
        signing_kit.approver.approvers_file.write_bytes(raw_bad)
        res_bad = RUNNER.invoke(app, ["approver", "show", "--json"])
        assert res_bad.exit_code == 0, res_bad.stdout
        assert json.loads(res_bad.stdout)["registry_changed"] is True
        doc_bad = RUNNER.invoke(app, ["--quiet", "doctor"])
        assert "đã thay đổi" in doc_bad.stdout


def test_m4_default_approver_and_guard_isolate_workspace_state_dirs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """BLOCKER-4 & MAJOR-3 regression: real default_signing_key_approver & make_guard anchor to workspace."""
    from luna.adapters.approval.signing_key import default_signing_key_approver
    from luna.settings import LunaSettings

    repo_a = tmp_path / "repo-a"
    repo_b = tmp_path / "repo-b"
    repo_a.mkdir()
    repo_b.mkdir()
    monkeypatch.chdir(repo_a)
    settings = LunaSettings()  # no LUNA_STORAGE_DIR override

    approver_b = default_signing_key_approver(workspace=repo_b, settings=settings)
    guard_b = wiring.make_guard(approver_b, settings=settings, workspace=repo_b)
    assert approver_b.approvers_file == repo_b / "luna-approvers.json"
    assert approver_b.registry_digest_file == repo_b / ".luna" / "approvers-registry.sha256"
    assert isinstance(guard_b.nonce_store, FileNonceStore)
    assert guard_b.nonce_store.path == repo_b / ".luna" / "used-nonces.json"

    # One-level relative LUNA_STORAGE_DIR='sessions' must not drop files in repo root `.`.
    rel_settings = LunaSettings(luna_storage_dir=Path("sessions"))
    assert rel_settings.approval_state_dir() == Path("sessions") / ".approval-state"


def test_m4_pin_mismatch_warning_and_non_callable_registered_attr_in_doctor(
    signing_kit, monkeypatch: pytest.MonkeyPatch
) -> None:
    from tests.approval_fakes import LedgerFakeApprover

    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    monkeypatch.setenv("LUNA_APPROVER_KEY_FINGERPRINT", "SHA256:" + "f" * 64)
    res = RUNNER.invoke(app, ["approver", "show", "--json"])
    assert res.exit_code == 0, res.stdout
    data = json.loads(res.stdout)
    assert any("không khớp bất kỳ khoá nào" in w for w in data["warnings"])
    doc = RUNNER.invoke(app, ["--quiet", "doctor"])
    assert "không khớp bất kỳ khoá nào" in " ".join(doc.stdout.split())

    # Adapter whose `.registered` is a set (not callable) must not crash doctor.
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: LedgerFakeApprover())
    doc2 = RUNNER.invoke(app, ["--quiet", "doctor"])
    assert "TypeError" not in doc2.stdout
