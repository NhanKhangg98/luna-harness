"""License Compliance Auditor for Enterprise & SaaS viability.

Addresses:
- S-04: Supply Chain legal & license compliance
- Prevents GPL/AGPL copyleft contamination in proprietary enterprise deployments
"""

from typing import ClassVar

from luna.capability.models import LicenseClassification


class LicenseAuditor:
    """Audits repository license for commercial viability."""

    PERMISSIVE_LICENSES: ClassVar[set[str]] = {
        "mit",
        "apache-2.0",
        "bsd-2-clause",
        "bsd-3-clause",
        "isc",
        "unlicense",
        "cc0-1.0",
    }

    WEAK_COPYLEFT_LICENSES: ClassVar[set[str]] = {
        "lgpl-2.1",
        "lgpl-3.0",
        "mpl-2.0",
        "epl-2.0",
    }

    STRONG_COPYLEFT_LICENSES: ClassVar[set[str]] = {
        "gpl-2.0",
        "gpl-3.0",
        "agpl-3.0",
        "sspl-1.0",
        "osl-3.0",
    }

    @classmethod
    def classify(cls, license_spdx: str | None) -> LicenseClassification:
        """Classifies an SPDX license identifier into compliance tiers."""
        if not license_spdx or license_spdx.strip() in ("", "NONE", "NOASSERTION", "UNKNOWN"):
            return LicenseClassification.UNKNOWN

        clean_id = license_spdx.strip().lower()

        if clean_id in cls.PERMISSIVE_LICENSES:
            return LicenseClassification.PERMISSIVE
        if clean_id in cls.WEAK_COPYLEFT_LICENSES:
            return LicenseClassification.COPYLEFT_WEAK
        if clean_id in cls.STRONG_COPYLEFT_LICENSES or any(g in clean_id for g in ("gpl", "agpl", "sspl")):
            return LicenseClassification.COPYLEFT_STRONG

        return LicenseClassification.PROPRIETARY

    @classmethod
    def is_enterprise_safe(cls, license_spdx: str | None) -> bool:
        """Returns True if the license can be incorporated without copyleft obligations."""
        return cls.classify(license_spdx) == LicenseClassification.PERMISSIVE
