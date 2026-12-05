"""Requirement 24 (docs tell the truth about the code): prose claims in README.md.

These claims live outside the Doc-Sync marker regions, so `test_docs_in_sync`
does not cover them.
"""
from __future__ import annotations

from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
README = REPO / "README.md"


def _readme() -> str:
    return README.read_text(encoding="utf-8")


def test_readme_describes_approver_mechanism_and_known_limits() -> None:
    """24.5 (rewritten in task 14): cũ -> mới. Cũ: README nêu cổng dựa trên TTY và agent vượt được
    (24.4). Mới: README mô tả cơ chế Approver_Port + Signing_Key_Approver và đủ ba giới hạn, không
    còn câu cũ."""
    text = _readme()
    for mechanism in (
        "Approval_Guard",
        "Approver_Port",
        "Signing_Key_Approver",
        "passphrase trên console",
        "Presigned_Approval_Token",
        "luna approver presign",
    ):
        assert mechanism in text, mechanism
    # Limit 1: key replacement is not prevented, only detected later
    assert "Thay khoá không bị ngăn trước, chỉ được phát hiện sau" in text
    assert "luna-approvers.json" in text and "Key_Fingerprint" in text
    assert "LUNA_APPROVER_KEY_FINGERPRINT" in text and "git diff" in text
    # Limit 2: a console prompt does not prove a human
    assert "không chứng minh có người" in text
    # Limit 3: offline guessing of a weak passphrase
    assert "dò ngoại tuyến" in text
    assert "cùng một tài khoản hệ điều hành" in text
    # The old TTY sentence is gone
    assert "dựa trên phát hiện TTY" not in text
    assert "Giới hạn hiện tại của cổng duyệt Type-1" not in text


def test_readme_says_test_live_targets_need_their_own_dependencies() -> None:
    """17.2 (Owner option a, 2026-12-05): fastapi is no longer installed with Luna, so the README
    says a `test-live` target and its libraries must live in Luna's environment."""
    text = README.read_text(encoding="utf-8")
    assert "python -m uvicorn" in text
    assert "phải được cài cùng môi trường với Luna" in text
    assert "`fastapi`" in text
