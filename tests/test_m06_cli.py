"""Unit, CLI, and Negative/Adversarial Tests for Wave 5B (M-06 Nhẹ & CapabilityRegistry Hardening)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.capability import (
    CapabilityManifest,
    CapabilityRegistry,
    LicenseClassification,
    validate_capability_id,
)
from luna.cli import app
from luna.core.state import PipelineStatus, SessionState
from luna.core.tickets import TicketManager
from tests.storage_helpers import env_session_storage, env_ticket_storage

# cũ → mới (task 24.2): cũ `SessionStorage()` / `TicketStorage()` tự đọc LUNA_STORAGE_DIR / LUNA_TICKETS_DIR;
# mới lớp lõi không đọc môi trường, nên test lấy thư mục từ LunaSettings (tests/storage_helpers.py).

runner = CliRunner()


# ============================================================================
# 1. CapabilityRegistry Path-Traversal Hardening (T-03 / S-04)
# ============================================================================


@pytest.mark.parametrize(
    "bad_id",
    [
        "",
        "../evil",
        "a/b",
        "a\\b",
        "UpperCase",
        "has space",
        "-leading-dash",
        "cap.dot",
        "a" * 65,
    ],
)
def test_validate_capability_id_blocks_traversal_and_invalid_slugs(bad_id: str) -> None:
    with pytest.raises(ValueError):
        validate_capability_id(bad_id)


def test_capability_registry_blocks_traversal_in_register_get_delete(tmp_path: Path) -> None:
    registry = CapabilityRegistry(registry_dir=tmp_path / "registry")
    bad_manifest = CapabilityManifest(
        capability_id="../escape",
        name="Bad",
        description="Attempt escape",
        source_repo="local",
        commit_sha="HEAD",
        license="MIT",
        license_class=LicenseClassification.PERMISSIVE,
        entrypoint_code="def ok(): return 1\n",
        content_hash="abc",
    )
    with pytest.raises(ValueError, match="Invalid capability_id"):
        registry.register(bad_manifest)
    with pytest.raises(ValueError, match="Invalid capability_id"):
        registry.get("../escape")
    with pytest.raises(ValueError, match="Invalid capability_id"):
        registry.delete("../escape")


# ============================================================================
# 2. `luna sessions --delete` (A-01 Destructive Guard + T-03)
# ============================================================================


def test_cli_sessions_list_and_delete_guards(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))

    storage = env_session_storage()
    storage.save(SessionState(session_id="sess-done", title="Safe Delete", status=PipelineStatus.COMPLETED))
    storage.save(SessionState(session_id="sess-hitl", title="Pending Approval", status=PipelineStatus.HITL_PENDING))
    storage.save(SessionState(session_id="sess-open-cr", title="Has Open CR", status=PipelineStatus.RUNNING))

    tm = TicketManager(storage=env_ticket_storage(), session_storage=storage)
    tm.create_cr("Scope change", "New API field", session_id="sess-open-cr")

    # List sessions as JSON
    r_list = runner.invoke(app, ["sessions", "--json"])
    assert r_list.exit_code == 0, r_list.output
    assert json.loads(r_list.output)["count"] == 3

    # Traversal rejected
    r_trav = runner.invoke(app, ["sessions", "--delete", "../sess-done", "--json"])
    assert r_trav.exit_code == 1
    assert json.loads(r_trav.output)["error"]["code"] == "INVALID_SESSION_ID"

    # Missing session rejected
    r_miss = runner.invoke(app, ["sessions", "--delete", "nonexistent-01", "--json"])
    assert r_miss.exit_code == 1
    assert json.loads(r_miss.output)["error"]["code"] == "NOT_FOUND"

    # HITL_PENDING blocked without --force (A-01)
    r_hitl = runner.invoke(app, ["sessions", "--delete", "sess-hitl", "--json"])
    assert r_hitl.exit_code == 1
    assert json.loads(r_hitl.output)["error"]["code"] == "DELETE_BLOCKED"
    assert storage.get("sess-hitl") is not None

    # Open CR blocked without --force (A-01)
    r_open = runner.invoke(app, ["sessions", "--delete", "sess-open-cr", "--json"])
    assert r_open.exit_code == 1
    assert json.loads(r_open.output)["error"]["code"] == "DELETE_BLOCKED"
    assert storage.get("sess-open-cr") is not None

    # Completed session without open tickets deletes cleanly
    r_del = runner.invoke(app, ["sessions", "--delete", "sess-done", "--json"])
    assert r_del.exit_code == 0
    assert json.loads(r_del.output)["deleted"] == "sess-done"
    assert storage.get("sess-done") is None

    # Force deletes HITL_PENDING session when explicitly requested
    r_force = runner.invoke(app, ["sessions", "--delete", "sess-hitl", "--force", "--json"])
    assert r_force.exit_code == 0
    assert json.loads(r_force.output)["forced"] is True
    assert storage.get("sess-hitl") is None


# ============================================================================
# 3. `luna register-capability` (Mandatory License + Security Gate S-04)
# ============================================================================


def test_cli_register_capability_happy_and_adversarial(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("LUNA_REGISTRY_DIR", str(tmp_path / "registry"))

    clean_file = tmp_path / "helper.py"
    clean_file.write_text(
        "def format_vnd(amount: int) -> str:\n    return f'{amount:,} VND'\n",
        encoding="utf-8",
    )

    # Happy path with DLP check on description
    r_ok = runner.invoke(
        app,
        [
            "register-capability",
            str(clean_file),
            "--id",
            "vnd-formatter",
            "--name",
            "VND Formatter",
            "--desc",
            "Formats VND currency (contact dev@corp.com)",
            "--license",
            "MIT",
            "--profile",
            "payment",
            "--json",
        ],
    )
    assert r_ok.exit_code == 0, r_ok.output
    payload = json.loads(r_ok.output)
    assert payload["ok"] is True
    assert payload["capability"]["capability_id"] == "vnd-formatter"
    assert "dev@corp.com" not in payload["capability"]["description"]  # DLP redacted

    stored = CapabilityRegistry().get("vnd-formatter")
    assert stored is not None
    assert stored.audit_verdict == "PASS"

    # Reject path traversal --id
    r_bad_id = runner.invoke(
        app,
        [
            "register-capability",
            str(clean_file),
            "--id",
            "../pwn",
            "--name",
            "Bad",
            "--desc",
            "Bad",
            "--json",
        ],
    )
    assert r_bad_id.exit_code == 1
    assert json.loads(r_bad_id.output)["error"]["code"] == "INVALID_CAPABILITY_ID"

    # Reject non-Python file
    txt_file = tmp_path / "notes.txt"
    txt_file.write_text("not python", encoding="utf-8")
    r_txt = runner.invoke(
        app,
        [
            "register-capability",
            str(txt_file),
            "--id",
            "bad-txt",
            "--name",
            "Bad",
            "--desc",
            "Bad",
            "--json",
        ],
    )
    assert r_txt.exit_code == 1
    assert json.loads(r_txt.output)["error"]["code"] == "UNSUPPORTED_FILE"

    # Reject copyleft GPL-3.0 and UNKNOWN licenses (S-04)
    for bad_lic in ("GPL-3.0", "UNKNOWN"):
        r_lic = runner.invoke(
            app,
            [
                "register-capability",
                str(clean_file),
                "--id",
                f"cap-{bad_lic.lower().replace('.', '-')}",
                "--name",
                "Bad Lic",
                "--desc",
                "Copyleft test",
                "--license",
                bad_lic,
                "--json",
            ],
        )
        assert r_lic.exit_code == 1
        assert json.loads(r_lic.output)["error"]["code"] == "LICENSE_REJECTED"

    # Reject malicious code using eval() / os.system() (S-04 / SEC-02)
    evil_file = tmp_path / "evil.py"
    evil_file.write_text(
        "import os\ndef run(x: str):\n    os.system(x)\n    return eval(x)\n",
        encoding="utf-8",
    )
    r_evil = runner.invoke(
        app,
        [
            "register-capability",
            str(evil_file),
            "--id",
            "evil-cap",
            "--name",
            "Evil",
            "--desc",
            "Malicious payload",
            "--license",
            "MIT",
            "--json",
        ],
    )
    assert r_evil.exit_code == 1
    assert json.loads(r_evil.output)["error"]["code"] == "SECURITY_AUDIT_FAILED"
    assert CapabilityRegistry().get("evil-cap") is None
