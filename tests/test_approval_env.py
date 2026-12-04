"""Approval environment variables are read in exactly one adapter module (Wave A)."""
from __future__ import annotations

from pathlib import Path

import pytest

from luna.adapters.approval import env

LUNA_DIR = Path(__file__).resolve().parent.parent / "luna"
FOUR_VARS = (
    "LUNA_APPROVER_KEY_FILE",
    "LUNA_APPROVERS_FILE",
    "LUNA_APPROVER_KEY_FINGERPRINT",
    "LUNA_APPROVAL_TOKEN",
)


def test_approval_env_vars_read_in_exactly_one_module() -> None:
    env_py = (LUNA_DIR / "adapters" / "approval" / "env.py").resolve()
    hits: list[str] = []
    for path in LUNA_DIR.rglob("*.py"):
        if path.resolve() == env_py:
            continue
        text = path.read_text(encoding="utf-8")
        for name in (*FOUR_VARS, "LUNA_APPROVER_PASSPHRASE"):
            if name in text:
                hits.append(f"{path.relative_to(LUNA_DIR)}: {name}")
    assert hits == []
    src = env_py.read_text(encoding="utf-8")
    assert all(name in src for name in FOUR_VARS)
    assert env.APPROVALS_VARS == FOUR_VARS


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
    assert env.parse_pinned_fingerprints(raw) == expected
    if raw is None:
        monkeypatch.delenv(env.FINGERPRINT_PIN_VAR, raising=False)
    else:
        monkeypatch.setenv(env.FINGERPRINT_PIN_VAR, raw)
    assert env.pinned_fingerprints() == expected


def test_env_paths_and_token(monkeypatch, tmp_path: Path) -> None:
    monkeypatch.setenv(env.KEY_FILE_VAR, str(tmp_path / "k.json"))
    monkeypatch.setenv(env.APPROVERS_FILE_VAR, str(tmp_path / "a.json"))
    monkeypatch.setenv(env.APPROVAL_TOKEN_VAR, "  luna-appr-v1.abc ")
    monkeypatch.setenv(env.PASSPHRASE_VAR, "x")
    assert env.approver_key_file() == tmp_path / "k.json"
    assert env.approvers_file() == tmp_path / "a.json"
    assert env.approval_token() == "luna-appr-v1.abc"
    assert env.passphrase_env_present() is True
    monkeypatch.delenv(env.APPROVERS_FILE_VAR)
    monkeypatch.delenv(env.APPROVAL_TOKEN_VAR)
    monkeypatch.delenv(env.PASSPHRASE_VAR)
    assert env.approvers_file(tmp_path) == tmp_path / "luna-approvers.json"
    assert env.approval_token() is None
    assert env.passphrase_env_present() is False
