"""Approval environment variables are declared in exactly one module: luna/settings.py (Requirement 19)."""

from __future__ import annotations

from pathlib import Path

import pytest

from luna import settings as luna_settings
from luna.settings import LunaSettings, parse_pinned_fingerprints

LUNA_DIR = Path(__file__).resolve().parent.parent / "luna"
FOUR_VARS = (
    "LUNA_APPROVER_KEY_FILE",
    "LUNA_APPROVERS_FILE",
    "LUNA_APPROVER_KEY_FINGERPRINT",
    "LUNA_APPROVAL_TOKEN",
)


# cũ → mới (task 24.2): cũ `test_approval_env_vars_read_in_exactly_one_module` — bốn biến chỉ được đọc ở
# luna/adapters/approval/env.py; mới — chỉ được khai báo ở luna/settings.py (env.py đã chuyển vào Luna_Settings).
def test_approval_env_vars_declared_only_in_settings() -> None:
    settings_py = (LUNA_DIR / "settings.py").resolve()
    hits: list[str] = []
    for path in LUNA_DIR.rglob("*.py"):
        if path.resolve() == settings_py:
            continue
        text = path.read_text(encoding="utf-8")
        for name in (*FOUR_VARS, "LUNA_APPROVER_PASSPHRASE", "LUNA_STRICT_TTY_APPROVAL"):
            if name in text:
                hits.append(f"{path.relative_to(LUNA_DIR)}: {name}")
    assert hits == []
    src = settings_py.read_text(encoding="utf-8")
    assert all(name in src for name in FOUR_VARS)
    assert luna_settings.APPROVALS_VARS == FOUR_VARS


def test_old_env_module_is_gone() -> None:
    assert not (LUNA_DIR / "adapters" / "approval" / "env.py").exists()


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, frozenset()),
        ("", frozenset()),
        ("SHA256:aa", frozenset({"SHA256:aa"})),
        ("SHA256:aa, SHA256:bb ,,", frozenset({"SHA256:aa", "SHA256:bb"})),
    ],
)
def test_pinned_fingerprints_parse_comma_separated(raw: str | None, expected: frozenset[str], monkeypatch) -> None:
    assert parse_pinned_fingerprints(raw) == expected
    if raw is None:
        monkeypatch.delenv(luna_settings.FINGERPRINT_PIN_VAR, raising=False)
    else:
        monkeypatch.setenv(luna_settings.FINGERPRINT_PIN_VAR, raw)
    assert LunaSettings().pinned_fingerprints() == expected


def test_env_paths_and_token(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(luna_settings.KEY_FILE_VAR, str(tmp_path / "k.json"))
    monkeypatch.setenv(luna_settings.APPROVERS_FILE_VAR, str(tmp_path / "a.json"))
    monkeypatch.setenv(luna_settings.APPROVAL_TOKEN_VAR, "  luna-appr-v1.abc ")
    monkeypatch.setenv(luna_settings.PASSPHRASE_VAR, "x")
    s = LunaSettings()
    assert s.approver_key_file() == tmp_path / "k.json"
    assert s.approvers_file() == tmp_path / "a.json"
    assert s.approval_token() == "luna-appr-v1.abc"
    assert s.passphrase_env_present() is True
    monkeypatch.delenv(luna_settings.APPROVERS_FILE_VAR)
    monkeypatch.delenv(luna_settings.APPROVAL_TOKEN_VAR)
    monkeypatch.delenv(luna_settings.PASSPHRASE_VAR)
    s = LunaSettings()
    assert s.approvers_file(tmp_path) == tmp_path / "luna-approvers.json"
    assert s.approval_token() is None
    assert s.passphrase_env_present() is False


def test_whitespace_only_passphrase_still_counts_as_present(monkeypatch) -> None:
    """2.15: handing the passphrase over through the environment is refused, even a blank one."""
    monkeypatch.setenv(luna_settings.PASSPHRASE_VAR, "   ")
    assert LunaSettings().passphrase_env_present() is True
