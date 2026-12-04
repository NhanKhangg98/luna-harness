"""Shared fixtures for approval tests (Wave A)."""
from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any

import pytest

from luna.core.ports.approver import ApprovalRequest
from luna.core.security.approval_guard import ApprovalGuard
from tests.approval_fakes import HmacFakeApprover

FIXED_NOW = datetime(2026, 12, 4, 3, 0, 0, tzinfo=UTC)


@pytest.fixture
def make_request() -> Callable[..., ApprovalRequest]:
    def _make(**overrides: Any) -> ApprovalRequest:
        data: dict[str, Any] = {
            "purpose": "approve",
            "object_type": "cr",
            "object_id": "CR-001",
            "content_sha256": "a" * 64,
            "summary": "Type-1 CR",
        }
        data.update(overrides)
        return ApprovalRequest(**data)

    return _make


@pytest.fixture
def fake_approver() -> HmacFakeApprover:
    return HmacFakeApprover()


@pytest.fixture
def guard(fake_approver: HmacFakeApprover) -> ApprovalGuard:
    return ApprovalGuard(fake_approver)


TEST_PASSPHRASE = "correct horse battery staple"
TEST_SCRYPT_N = 2**14  # fast for tests; production default is 2**17


@pytest.fixture
def signing_kit(tmp_path, monkeypatch):
    """A registered SigningKeyApprover backed by a fake console reader."""
    from types import SimpleNamespace

    from luna.adapters.approval.signing_key import SigningKeyApprover
    from tests.approval_fakes import ConstantSecretReader

    reader = ConstantSecretReader(TEST_PASSPHRASE)
    key_file = tmp_path / "keys" / "approver.key.json"
    approvers_file = tmp_path / "luna-approvers.json"
    approver = SigningKeyApprover(
        secret_reader=reader,
        key_file=key_file,
        approvers_file=approvers_file,
        passphrase_env_present=lambda: False,
        scrypt_n=TEST_SCRYPT_N,
    )
    fingerprint = approver.generate_key("lukas")
    approver.register()
    reader.prompts.clear()
    return SimpleNamespace(
        approver=approver,
        reader=reader,
        fingerprint=fingerprint,
        key_file=key_file,
        approvers_file=approvers_file,
        passphrase=TEST_PASSPHRASE,
    )
