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
