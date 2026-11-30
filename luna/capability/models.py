"""Pydantic Models for Capability Harvester & Private Registry.

Addresses:
- S-04: Supply Chain - Fake/Malicious packages, SBOM, version pinning
- C-04: Skill Shadowing - Excessive skills degrade agent performance (up to 21%)
- Q-04: Slopsquatting & Package Hallucination
- M-05: Unvetted external agents / skills
"""

from datetime import UTC, datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class LicenseClassification(str, Enum):
    """License categories for enterprise commercial viability."""
    PERMISSIVE = "PERMISSIVE"         # MIT, Apache-2.0, BSD-2/3, ISC (Safe for SaaS & Enterprise)
    COPYLEFT_WEAK = "COPYLEFT_WEAK"   # LGPL, MPL (Requires isolated linking)
    COPYLEFT_STRONG = "COPYLEFT_STRONG" # GPL, AGPL (High legal contamination risk)
    PROPRIETARY = "PROPRIETARY"       # Commercial / Restricted
    UNKNOWN = "UNKNOWN"               # Missing or unrecognized license


class SecurityFinding(BaseModel):
    """Specific vulnerability or security defect discovered during audit."""
    rule_id: str
    severity: str = "HIGH"  # CRITICAL, HIGH, MEDIUM, LOW
    description: str
    file_path: str = ""
    line_number: int = 0
    snippet: str = ""


class SecurityAuditVerdict(BaseModel):
    """Comprehensive safety and license audit evaluation."""
    is_safe: bool
    license_name: str
    license_class: LicenseClassification
    score: float = Field(ge=0.0, le=5.0, description="Readiness score from 0.0 to 5.0")
    findings: list[SecurityFinding] = Field(default_factory=list)
    verdict: str = "FAIL"  # PASS, WARN, FAIL
    details: str = ""


class RepoCandidate(BaseModel):
    """Metadata of an open-source repository candidate from GitHub."""
    full_name: str  # e.g. "owner/repo"
    url: str
    description: str = ""
    stars: int = 0
    forks: int = 0
    open_issues: int = 0
    last_updated: str = ""  # ISO format
    license_spdx: str = "UNKNOWN"
    default_branch: str = "main"
    language: str = "Python"


class CapabilityManifest(BaseModel):
    """Vetted capability manifest stored in the Private Registry (SBOM metadata)."""
    capability_id: str = Field(description="Unique capability slug, e.g. vietqr-helper")
    name: str
    version: str = "1.0.0"
    description: str
    source_repo: str
    commit_sha: str
    license: str
    license_class: LicenseClassification
    task_profiles: list[str] = Field(
        default_factory=list,
        description="Task domains where this capability is active (e.g. ['payment', 'banking'])",
    )
    parameters_schema: dict[str, Any] = Field(
        default_factory=dict,
        description="JSON schema for parameters accepted by the capability",
    )
    entrypoint_code: str = Field(description="Source code or adapter function")
    content_hash: str = Field(description="SHA-256 hash of capability payload")
    audit_verdict: str = "PASS"
    audit_score: float = 5.0
    created_at: str = Field(default_factory=lambda: datetime.now(UTC).isoformat())


class TaskProfileQuery(BaseModel):
    """Query used by Task Profile Router to select relevant capabilities without bloating context."""
    domain: str  # e.g. "payment", "database", "auth", "http"
    required_tags: list[str] = Field(default_factory=list)
    max_tools: int = 5
