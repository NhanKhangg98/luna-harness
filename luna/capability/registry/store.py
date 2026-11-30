"""Private Vetted Capability Registry Store.

Addresses:
- S-04: Trusted Private Registry with SBOM manifest and version pinning
- Q-07: Cryptographic SHA-256 content hashing to prevent tampering
"""

import hashlib
import json
from pathlib import Path

from luna.capability.models import CapabilityManifest


class CapabilityRegistry:
    """Stores, verifies, and catalogs vetted capabilities in a local private repository."""

    def __init__(self, registry_dir: Path | None = None) -> None:
        self.root_dir = (registry_dir or Path(".luna/registry")).resolve()
        self.items_dir = self.root_dir / "items"
        self.index_file = self.root_dir / "capabilities.json"
        self._ensure_storage()

    def _ensure_storage(self) -> None:
        self.items_dir.mkdir(parents=True, exist_ok=True)
        if not self.index_file.exists():
            self._write_index({})

    def _read_index(self) -> dict[str, dict]:
        try:
            return json.loads(self.index_file.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _write_index(self, index: dict[str, dict]) -> None:
        self.index_file.write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")

    @staticmethod
    def compute_hash(code_str: str) -> str:
        """Calculates deterministic SHA-256 hash of capability payload."""
        return hashlib.sha256(code_str.encode("utf-8")).hexdigest()

    def register(self, manifest: CapabilityManifest) -> Path:
        """Persists a new audited capability with cryptographic integrity hash."""
        manifest.content_hash = self.compute_hash(manifest.entrypoint_code)

        cap_dir = self.items_dir / manifest.capability_id
        cap_dir.mkdir(parents=True, exist_ok=True)

        # Write manifest and entrypoint code
        manifest_path = cap_dir / "manifest.json"
        manifest_path.write_text(manifest.model_dump_json(indent=2), encoding="utf-8")

        code_path = cap_dir / "entrypoint.py"
        code_path.write_text(manifest.entrypoint_code, encoding="utf-8")

        # Update global catalog index
        index = self._read_index()
        index[manifest.capability_id] = {
            "name": manifest.name,
            "version": manifest.version,
            "description": manifest.description,
            "task_profiles": manifest.task_profiles,
            "license": manifest.license,
            "audit_verdict": manifest.audit_verdict,
            "content_hash": manifest.content_hash,
            "created_at": manifest.created_at,
        }
        self._write_index(index)

        return cap_dir

    def get(self, capability_id: str) -> CapabilityManifest | None:
        """Loads a capability by ID, checking cryptographic integrity."""
        cap_dir = self.items_dir / capability_id
        manifest_path = cap_dir / "manifest.json"
        code_path = cap_dir / "entrypoint.py"

        if not (manifest_path.is_file() and code_path.is_file()):
            return None

        try:
            manifest_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            manifest = CapabilityManifest.model_validate(manifest_data)

            # Integrity check
            actual_code = code_path.read_text(encoding="utf-8")
            if self.compute_hash(actual_code) != manifest.content_hash:
                manifest.audit_verdict = "TAMPERED"

            return manifest
        except (json.JSONDecodeError, OSError):
            return None

    def list_all(self) -> list[CapabilityManifest]:
        """Lists all registered capabilities in the registry."""
        results: list[CapabilityManifest] = []
        index = self._read_index()
        for cap_id in index:
            cap = self.get(cap_id)
            if cap:
                results.append(cap)
        return results

    def delete(self, capability_id: str) -> bool:
        """Removes a capability from the registry."""
        cap_dir = self.items_dir / capability_id
        if cap_dir.exists():
            for child in cap_dir.iterdir():
                child.unlink()
            cap_dir.rmdir()

        index = self._read_index()
        if capability_id in index:
            del index[capability_id]
            self._write_index(index)
            return True
        return False
