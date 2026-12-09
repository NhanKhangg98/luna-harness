"""Cryptographic Test Suite Hash and Integrity Guard.

Addresses Pain Point:
- Q-07: Gian lận test: Agent tự sửa hoặc xóa test để qua mặt Quality Gate.
Architectural Reference:
- docs/AI-NATIVE-QUALITY-METHODS.md (B5 Build - Cryptographic Test Suite Hash)
- ImpossibleBench / Protected Test Boundary
"""

import hashlib
from pathlib import Path

from pydantic import BaseModel, Field


class IntegrityCheckResult(BaseModel):
    """Outcome of test suite tampering verification."""
    is_valid: bool
    expected_hash: str
    actual_hash: str
    tampered_files: list[str] = Field(default_factory=list)
    message: str


class TestIntegrityGuard:
    """Enforces read-only test boundaries and cryptographic tampering detection."""

    @staticmethod
    def compute_file_hash(file_path: Path) -> str:
        """Computes SHA-256 hash of a single file."""
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(65536):
                hasher.update(chunk)
        return hasher.hexdigest()

    @classmethod
    def get_test_files_map(cls, test_dir: Path) -> dict[str, str]:
        """Maps relative test file paths to their SHA-256 hashes."""
        if not test_dir.exists():
            return {}

        file_map: dict[str, str] = {}
        for file in sorted(test_dir.rglob("*.py")):
            if file.is_file():
                rel_path = file.relative_to(test_dir).as_posix()
                file_map[rel_path] = cls.compute_file_hash(file)
        return file_map

    @classmethod
    def compute_suite_hash(cls, test_dir: Path) -> str:
        """Calculates a deterministic composite SHA-256 hash for the entire test directory."""
        file_map = cls.get_test_files_map(test_dir)
        composite_hasher = hashlib.sha256()
        for rel_path in sorted(file_map.keys()):
            composite_hasher.update(rel_path.encode("utf-8"))
            composite_hasher.update(file_map[rel_path].encode("utf-8"))
        return composite_hasher.hexdigest()

    @classmethod
    def verify(
        cls,
        test_dir: Path,
        expected_hash: str,
        expected_file_map: dict[str, str] | None = None,
    ) -> IntegrityCheckResult:
        """Verifies whether the test suite was modified or tampered with."""
        actual_hash = cls.compute_suite_hash(test_dir)
        if actual_hash == expected_hash:
            return IntegrityCheckResult(
                is_valid=True,
                expected_hash=expected_hash,
                actual_hash=actual_hash,
                tampered_files=[],
                message="✅ Test suite integrity verified: 0 modifications detected.",
            )

        # Detect specific modified, added, or deleted files
        tampered_files: list[str] = []
        current_map = cls.get_test_files_map(test_dir)

        if expected_file_map:
            # Check modified or deleted
            for path, exp_h in expected_file_map.items():
                if path not in current_map:
                    tampered_files.append(f"DELETED: {path}")
                elif current_map[path] != exp_h:
                    tampered_files.append(f"MODIFIED: {path}")

            # Check newly added
            for path in current_map:
                if path not in expected_file_map:
                    tampered_files.append(f"ADDED: {path}")
        else:
            tampered_files.append("Test suite hash mismatch (files modified)")

        return IntegrityCheckResult(
            is_valid=False,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            tampered_files=tampered_files,
            message=(
                f"🛑 GIAN LẬN TEST PHÁT HIỆN (Q-07): "
                f"Bộ test đã bị thay đổi trái phép ({len(tampered_files)} file)!"
            ),
        )


# ---------------------------------------------------------------------------------------
# Signed Baseline (Requirement 7, D10): a Baseline_Signature is an Approval_Credential with
# purpose "baseline" over the D3 content hash (test_dir, suite_hash, files_map).
# ---------------------------------------------------------------------------------------

BASELINE_OK = "SIGNATURE_OK"
TAMPERED_BASELINE = "TAMPERED_BASELINE"
APPROVER_KEY_NOT_REGISTERED = "APPROVER_KEY_NOT_REGISTERED"

_KEY_PROBLEMS = frozenset({"PUBLIC_KEY_NOT_REGISTERED", "APPROVER_UNAVAILABLE"})


class BaselineSignatureCheck(BaseModel):
    """Outcome of checking a stored Baseline_Signature (never PASS on its own)."""

    status: str  # SIGNATURE_OK | TAMPERED_BASELINE | APPROVER_KEY_NOT_REGISTERED
    denial_reason: str | None = None
    key_fingerprint: str = ""
    approver_label: str = ""


def baseline_object_id(test_dir: Path, workspace: Path | None = None) -> str:
    """D3: posix path of the test directory, relative to the workspace when inside it."""
    root = (workspace or Path.cwd()).resolve()
    resolved = Path(test_dir).resolve()
    try:
        return resolved.relative_to(root).as_posix() or "."
    except ValueError:
        return resolved.as_posix()


def baseline_request(test_dir_id: str, suite_hash: str, files_map: dict[str, str]):
    from luna.core.security.approval_requests import baseline_approval_request

    return baseline_approval_request(test_dir_id, suite_hash, files_map)


def sign_baseline(approver, test_dir_id: str, suite_hash: str, files_map: dict[str, str]):
    """Asks the Approver_Port for a Baseline_Signature (no expiry, 7.10).

    Raises ApproverUnavailableError when no signature can be produced (7.8)."""
    return approver.issue(baseline_request(test_dir_id, suite_hash, files_map), ttl_seconds=None)


def check_baseline_signature(
    guard,
    test_dir_id: str,
    suite_hash: str,
    files_map: dict[str, str],
    signature: dict | None,
    *,
    entry_point: str = "cli",
    now=None,
) -> BaselineSignatureCheck:
    """Verifies a stored Baseline_Signature through the Approval_Guard (D10).

    Missing, malformed or non-matching signature, or a fingerprint outside the CI pin ->
    TAMPERED_BASELINE. No registered key (or no approver at all) -> APPROVER_KEY_NOT_REGISTERED.
    """
    from pydantic import ValidationError

    from luna.core.ports.approver import ApprovalCredential

    if not signature:
        return BaselineSignatureCheck(status=TAMPERED_BASELINE, denial_reason="CREDENTIAL_MISSING")
    try:
        credential = ApprovalCredential.model_validate(signature)
    except ValidationError:
        return BaselineSignatureCheck(status=TAMPERED_BASELINE, denial_reason="SIGNATURE_INVALID")
    decision = guard.verify_signature(
        baseline_request(test_dir_id, suite_hash, files_map), credential, entry_point=entry_point, now=now
    )
    if decision.accepted:
        return BaselineSignatureCheck(
            status=BASELINE_OK,
            key_fingerprint=decision.audit.key_fingerprint,
            approver_label=decision.audit.identity,
        )
    reason = decision.denial_reason or ""
    status = APPROVER_KEY_NOT_REGISTERED if reason in _KEY_PROBLEMS else TAMPERED_BASELINE
    return BaselineSignatureCheck(status=status, denial_reason=reason, key_fingerprint=decision.audit.key_fingerprint)
