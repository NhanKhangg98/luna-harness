"""Capability Audit & Registration Engine for External Tools.

Audits external open-source code for security vulnerabilities and license compliance,
computes cryptographic SHA-256 hashes, and registers passing tools into Private Registry.
Addresses:
- Q-04: Grounded, vetted code replacing hallucinated dependencies
"""

from typing import Any

from luna.capability.audit.license_auditor import LicenseAuditor
from luna.capability.audit.security_scanner import SecurityScanner
from luna.capability.models import CapabilityManifest
from luna.capability.registry.store import CapabilityRegistry
from luna.core.watchdog import WatchdogTimer


class CapabilityAdapterEngine:
    """Audits and registers external code snippets into the Private Vetted Registry."""

    def __init__(
        self,
        registry: CapabilityRegistry | None = None,
        scanner: SecurityScanner | None = None,
        watchdog: WatchdogTimer | None = None,
    ) -> None:
        self.registry = registry or CapabilityRegistry()
        self.scanner = scanner or SecurityScanner()
        self.watchdog = watchdog or WatchdogTimer(default_timeout_seconds=60)

    def adapt_and_register(
        self,
        capability_id: str,
        name: str,
        description: str,
        source_repo: str,
        code_str: str,
        license_spdx: str,
        task_profiles: list[str],
        parameters_schema: dict[str, Any] | None = None,
        commit_sha: str = "main-latest",
    ) -> tuple[CapabilityManifest | None, bool, str]:
        """Audits and registers capability if security and license criteria pass."""
        # 1. Run Security & License Audit
        audit = self.scanner.scan_code(code_str, license_spdx=license_spdx)
        if not audit.is_safe:
            msg = f"❌ Từ chối đăng ký: {audit.details} (Điểm an ninh: {audit.score}/5.0)"
            return None, False, msg

        # 2. Build Capability Manifest
        license_class = LicenseAuditor.classify(license_spdx)
        manifest = CapabilityManifest(
            capability_id=capability_id,
            name=name,
            version="1.0.0",
            description=description,
            source_repo=source_repo,
            commit_sha=commit_sha,
            license=license_spdx,
            license_class=license_class,
            task_profiles=task_profiles,
            parameters_schema=parameters_schema or {},
            entrypoint_code=code_str,
            content_hash=CapabilityRegistry.compute_hash(code_str),
            audit_verdict=audit.verdict,
            audit_score=audit.score,
        )

        # 3. Persist into Private Vetted Registry
        self.registry.register(manifest)
        success_msg = f"✅ Đã kiểm toán an ninh ({audit.score}/5.0) và lưu vào Private Registry: {capability_id}"
        return manifest, True, success_msg
