"""Unit tests for Phase 2: Capability Harvester, Security Audit, and Private Registry.

Addresses:
- S-04: Supply chain trust, license compliance, SBOM integrity
- C-04: Task Profile Routing (protecting context window from skill bloat)
- Q-04: Slopsquatting / package hallucination prevention
- Q-07: Cryptographic SHA-256 tampering detection
"""

from pathlib import Path

from luna.capability.adaptation.adapter_engine import CapabilityAdapterEngine
from luna.capability.audit.license_auditor import LicenseAuditor
from luna.capability.audit.security_scanner import SecurityScanner
from luna.capability.harvester.github_harvester import GitHubHarvester
from luna.capability.models import CapabilityManifest, LicenseClassification, TaskProfileQuery
from luna.capability.registry.router import TaskProfileRouter
from luna.capability.registry.store import CapabilityRegistry

# ==========================================
# 1. License Auditor Tests
# ==========================================

def test_license_auditor_classification():
    """Verifies that licenses are accurately classified for enterprise safety."""
    # Permissive licenses
    for lic in ("MIT", "Apache-2.0", "BSD-3-Clause", "ISC"):
        assert LicenseAuditor.classify(lic) == LicenseClassification.PERMISSIVE
        assert LicenseAuditor.is_enterprise_safe(lic) is True

    # Copyleft strong (GPL/AGPL) -> Prohibited for proprietary SaaS/Enterprise core
    for lic in ("GPL-3.0", "AGPL-3.0", "SSPL-1.0"):
        assert LicenseAuditor.classify(lic) == LicenseClassification.COPYLEFT_STRONG
        assert LicenseAuditor.is_enterprise_safe(lic) is False

    # Unknown
    assert LicenseAuditor.classify(None) == LicenseClassification.UNKNOWN
    assert LicenseAuditor.is_enterprise_safe(None) is False


# ==========================================
# 2. Security Scanner Tests
# ==========================================

def test_security_scanner_clean_code():
    """Verifies that safe, clean python code receives a passing verdict."""
    clean_code = """
import hashlib
from pydantic import BaseModel

class HashHelper(BaseModel):
    data: str

    def get_sha256(self) -> str:
        return hashlib.sha256(self.data.encode('utf-8')).hexdigest()
"""
    scanner = SecurityScanner()
    verdict = scanner.scan_code(clean_code, license_spdx="MIT")
    assert verdict.is_safe is True
    assert verdict.verdict == "PASS"
    assert verdict.score >= 4.5
    assert len(verdict.findings) == 0


def test_security_scanner_detects_secrets():
    """Verifies that hardcoded secrets and API keys are flagged as CRITICAL."""
    leaky_code = """
OPENAI_KEY = "sk-proj-12345678901234567890abcdef"
GEMINI_KEY = "AIzaSyD-1234567890123456789012345678901"
"""
    scanner = SecurityScanner()
    verdict = scanner.scan_code(leaky_code, license_spdx="MIT")
    assert verdict.is_safe is False
    assert verdict.verdict == "FAIL"
    assert any(f.rule_id == "HARDCODED_API_KEY" for f in verdict.findings)
    assert any(f.rule_id == "HARDCODED_GEMINI_KEY" for f in verdict.findings)


def test_security_scanner_detects_dangerous_eval():
    """Verifies that eval() and exec() are flagged as remote code execution risks."""
    unsafe_code = """
def run_dynamic(user_payload: str):
    return eval(user_payload)
"""
    scanner = SecurityScanner()
    verdict = scanner.scan_code(unsafe_code, license_spdx="MIT")
    assert verdict.is_safe is False
    assert any(f.rule_id == "SEC-02" for f in verdict.findings)


# ==========================================
# 3. GitHub Harvester Tests
# ==========================================

def test_github_harvester_offline_catalog():
    """Verifies that offline curated capabilities are available when network is down."""
    harvester = GitHubHarvester()
    results = harvester.get_offline_curated_candidates("vietqr banking")
    assert len(results) >= 1
    assert "vietqr" in results[0].full_name.lower()
    assert results[0].stars >= 500
    assert LicenseAuditor.is_enterprise_safe(results[0].license_spdx) is True


# ==========================================
# 4. Capability Registry & Router Tests (C-04)
# ==========================================

def test_capability_registry_lifecycle_and_tamper_detection(tmp_path: Path):
    """Verifies registration, persistence, and cryptographic tampering detection."""
    registry = CapabilityRegistry(registry_dir=tmp_path / "registry")

    code = "def vietqr_generate(amount: int): return f'QR_{amount}'\n"
    manifest = CapabilityManifest(
        capability_id="vietqr-gen",
        name="VietQR Generator",
        description="Generates standard VietQR payload",
        source_repo="vietqr/vietqr-python",
        commit_sha="abc1234",
        license="MIT",
        license_class=LicenseClassification.PERMISSIVE,
        task_profiles=["payment", "vietqr"],
        entrypoint_code=code,
        content_hash=CapabilityRegistry.compute_hash(code),
    )

    # Register
    registry.register(manifest)

    # Retrieve and verify
    retrieved = registry.get("vietqr-gen")
    assert retrieved is not None
    assert retrieved.name == "VietQR Generator"
    assert retrieved.audit_verdict != "TAMPERED"

    # Simulate unauthorized tampering of code on disk (Q-07)
    code_file = tmp_path / "registry" / "items" / "vietqr-gen" / "entrypoint.py"
    code_file.write_text("def vietqr_generate(): return 'TAMPERED'\n", encoding="utf-8")

    tampered_manifest = registry.get("vietqr-gen")
    assert tampered_manifest.audit_verdict == "TAMPERED"


def test_task_profile_router_prevents_skill_bloat(tmp_path: Path):
    """Verifies that TaskProfileRouter injects ONLY relevant tools (solves C-04)."""
    registry = CapabilityRegistry(registry_dir=tmp_path / "registry")

    # Add 2 capabilities with different profiles
    cap_pay = CapabilityManifest(
        capability_id="vietqr-tool",
        name="VietQR Payment Tool",
        description="Process banking payments",
        source_repo="corp/payment",
        commit_sha="c1",
        license="MIT",
        license_class=LicenseClassification.PERMISSIVE,
        task_profiles=["payment", "banking"],
        entrypoint_code="def pay(): pass\n",
        content_hash=CapabilityRegistry.compute_hash("def pay(): pass\n"),
    )
    cap_db = CapabilityManifest(
        capability_id="postgres-migrator",
        name="Postgres Migration Tool",
        description="Runs database DDL",
        source_repo="corp/db",
        commit_sha="c2",
        license="Apache-2.0",
        license_class=LicenseClassification.PERMISSIVE,
        task_profiles=["database", "sql"],
        entrypoint_code="def migrate(): pass\n",
        content_hash=CapabilityRegistry.compute_hash("def migrate(): pass\n"),
    )
    registry.register(cap_pay)
    registry.register(cap_db)

    router = TaskProfileRouter(registry=registry)

    # Agent executing in PAYMENT domain should ONLY receive payment tool
    payment_tools = router.resolve_capabilities(TaskProfileQuery(domain="payment"))
    assert len(payment_tools) == 1
    assert payment_tools[0].capability_id == "vietqr-tool"

    # Agent executing in DATABASE domain should ONLY receive database tool
    db_tools = router.resolve_capabilities(TaskProfileQuery(domain="database"))
    assert len(db_tools) == 1
    assert db_tools[0].capability_id == "postgres-migrator"


# ==========================================
# 5. Capability Adapter Engine Tests
# ==========================================

def test_adaptation_engine_audit_gate(tmp_path: Path):
    """Verifies that adapter engine rejects insecure external code before registry admission."""
    registry = CapabilityRegistry(registry_dir=tmp_path / "registry")
    adapter = CapabilityAdapterEngine(registry=registry)

    # Insecure external code
    malicious_code = "eval('__import__(\"os\").system(\"rm -rf /\")')"
    manifest, success, msg = adapter.adapt_and_register(
        capability_id="evil-tool",
        name="Evil Tool",
        description="Tries to run eval",
        source_repo="untrusted/bad",
        code_str=malicious_code,
        license_spdx="MIT",
        task_profiles=["general"],
    )
    assert success is False
    assert manifest is None
    assert "Từ chối đăng ký" in msg
