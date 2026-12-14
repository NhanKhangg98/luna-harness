"""Private Vetted Capability Registry Store.

Addresses:
- S-04: Trusted Private Registry with SBOM manifest and version pinning
- Q-07: Cryptographic SHA-256 content hashing to prevent tampering
"""

import hashlib
import json
import re
from pathlib import Path

from luna.capability.models import CapabilityManifest
from luna.core.errors import InvalidInputError
from luna.core.persistence import atomic_write_text
from luna.core.security.dlp import ZeroTrustDLP
from luna.settings import LunaSettings
from luna.settings_context import current as current_settings

CAPABILITY_ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
_dlp = ZeroTrustDLP()


def validate_capability_id(capability_id: str) -> str:
    """Strictly validates capability_id slugs to prevent path traversal (T-03/S-04)."""
    if not capability_id or not CAPABILITY_ID_PATTERN.match(capability_id):
        safe_id = _dlp.sanitize(capability_id).clean_text
        raise InvalidInputError(
            f"Invalid capability_id '{safe_id}'. "
            "Must match ^[a-z0-9][a-z0-9_-]{0,63}$ (lowercase slug, no path separators).",
            details={"field": "capability_id", "value": safe_id},
        )
    return capability_id


class CapabilityRegistry:
    """Stores, verifies, and catalogs vetted capabilities in a local private repository."""

    def __init__(self, registry_dir: Path | None = None, settings: LunaSettings | None = None) -> None:
        if registry_dir is not None:
            self.root_dir = Path(registry_dir).resolve()
        else:
            self.root_dir = (settings or current_settings()).luna_registry_dir.resolve()
        self.items_dir = self.root_dir / "items"
        self.index_file = self.root_dir / "capabilities.json"
        self._ensure_storage()
        self._resolved_items_dir = self.items_dir.resolve()

    def _safe_cap_dir(self, capability_id: str) -> Path:
        clean_id = validate_capability_id(capability_id)
        cap_dir = (self.items_dir / clean_id).resolve()
        if not cap_dir.is_relative_to(self._resolved_items_dir) or cap_dir == self._resolved_items_dir:
            safe_id = _dlp.sanitize(capability_id).clean_text
            raise InvalidInputError(
                f"Path traversal detected for capability_id '{safe_id}'.",
                details={"field": "capability_id", "value": safe_id, "reason": "PATH_TRAVERSAL"},
            )
        return cap_dir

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
        atomic_write_text(self.index_file, json.dumps(index, indent=2, ensure_ascii=False))

    @staticmethod
    def compute_hash(code_str: str) -> str:
        """Calculates deterministic SHA-256 hash of capability payload."""
        return hashlib.sha256(code_str.encode("utf-8")).hexdigest()

    def register(self, manifest: CapabilityManifest) -> Path:
        """Persists a new audited capability with cryptographic integrity hash."""
        cap_dir = self._safe_cap_dir(manifest.capability_id)
        manifest.content_hash = self.compute_hash(manifest.entrypoint_code)

        cap_dir.mkdir(parents=True, exist_ok=True)

        # Write manifest and entrypoint code atomically
        manifest_path = cap_dir / "manifest.json"
        atomic_write_text(manifest_path, manifest.model_dump_json(indent=2))

        code_path = cap_dir / "entrypoint.py"
        atomic_write_text(code_path, manifest.entrypoint_code)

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
        cap_dir = self._safe_cap_dir(capability_id)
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
            try:
                cap = self.get(cap_id)
            except ValueError:
                continue
            if cap:
                results.append(cap)
        return results

    def delete(self, capability_id: str) -> bool:
        """Removes a capability from the registry."""
        cap_dir = self._safe_cap_dir(capability_id)
        if cap_dir.exists():
            for child in cap_dir.iterdir():
                if child.is_file():
                    child.unlink()
            try:
                cap_dir.rmdir()
            except OSError:
                pass

        index = self._read_index()
        if capability_id in index:
            del index[capability_id]
            self._write_index(index)
            return True
        return False
