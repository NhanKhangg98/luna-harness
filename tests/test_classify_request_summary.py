"""Classification request shown to the approver (summary) and the default TTL of a presigned classify token."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.adapters.approval import wiring
from luna.cli import app
from luna.core.events import EventBus
from luna.core.ports.approver import decode_token, parse_utc
from luna.core.security.approval_requests import (
    CLASSIFY_SUMMARY_DESCRIPTION_CHARS,
    cr_classification_request,
)
from luna.core.security.content_hash import cr_classification_sha256
from luna.core.tickets import ChangeRequest, DoorType, TicketManager, TicketStorage

RUNNER = CliRunner()


def _cr(description: str = "Đổi tên hàm nội bộ.", session_id: str | None = "s1") -> ChangeRequest:
    return ChangeRequest(
        ticket_id="CR-001", title="Rename helper", description=description, door_type=DoorType.TYPE_1, session_id=session_id
    )


def test_the_summary_shows_the_description_and_the_linked_session() -> None:
    summary = cr_classification_request(_cr()).summary
    assert "Rename helper" in summary
    assert "Đổi tên hàm nội bộ." in summary
    assert "Phiên liên kết: s1" in summary


def test_a_cr_without_a_session_says_so() -> None:
    assert "Phiên liên kết: -" in cr_classification_request(_cr(session_id=None)).summary


def test_a_long_description_is_cut_and_whitespace_is_collapsed() -> None:
    long = "dòng\n\n" + "x" * (CLASSIFY_SUMMARY_DESCRIPTION_CHARS * 2)
    summary = cr_classification_request(_cr(description=long)).summary
    assert "\n" not in summary
    assert "x" * CLASSIFY_SUMMARY_DESCRIPTION_CHARS not in summary
    assert "..." in summary


def test_the_signed_hash_is_unchanged_by_the_new_summary() -> None:
    cr = _cr()
    assert cr_classification_request(cr).content_sha256 == cr_classification_sha256(cr)


# ------------------------------------------------------------------------------------------- presign TTL
@pytest.fixture
def cli(tmp_path: Path, signing_kit, monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "tickets"))
    monkeypatch.delenv("LUNA_APPROVAL_TOKEN", raising=False)
    monkeypatch.setattr(wiring, "make_approver", lambda workspace=None: signing_kit.approver)
    manager = TicketManager(storage=TicketStorage(tickets_dir=tmp_path / "tickets"), event_bus=EventBus())
    return manager.create_cr("Rename helper", "Internal rename only.").ticket_id


def _token_lifetime(stdout: str) -> timedelta:
    token = next(line for line in stdout.splitlines() if line.startswith("luna-appr-v1."))
    payload = decode_token(token).payload
    assert payload.expires_at is not None
    return parse_utc(payload.expires_at) - parse_utc(payload.issued_at)


def test_a_classify_token_lives_one_hour_by_default(cli: str) -> None:
    res = RUNNER.invoke(app, ["approver", "presign", "classify", cli])
    assert res.exit_code == 0, res.stdout
    assert _token_lifetime(res.stdout) == timedelta(hours=1)


def test_an_approval_token_still_lives_24_hours_by_default(cli: str) -> None:
    res = RUNNER.invoke(app, ["approver", "presign", "cr", cli])
    assert res.exit_code == 0, res.stdout
    assert _token_lifetime(res.stdout) == timedelta(hours=24)


def test_an_explicit_ttl_still_wins_for_classify(cli: str) -> None:
    res = RUNNER.invoke(app, ["approver", "presign", "classify", cli, "--ttl", "3h"])
    assert res.exit_code == 0, res.stdout
    assert _token_lifetime(res.stdout) == timedelta(hours=3)
