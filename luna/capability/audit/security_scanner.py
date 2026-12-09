"""AST and Pattern-based Security and Anti-Malware Auditor.

Addresses:
- S-03: Dangerous remote execution and data leaks
- S-04: Malicious backdoors, supply chain attacks
- Q-04: Slopsquatting & package hallucination
"""

import ast
import re
from typing import ClassVar

from luna.capability.audit.license_auditor import LicenseAuditor
from luna.capability.models import LicenseClassification, SecurityAuditVerdict, SecurityFinding
from luna.core.security.registry_audit import DependencyRegistryAudit
from luna.phases.b5_breaker.sast import SASTScanner

#: Thresholds of the registry audit; equal to the defaults of `SASTScanner.calculate_robustness_score` (`luna break`).
REGISTRY_FAIL_BELOW = 3.5
REGISTRY_WARN_BELOW = 4.2


class SecurityScanner:
    """Performs static analysis on source code prior to admitting capability into Private Registry."""

    # Reuse canonical secret patterns from SASTScanner (M-03 Single Source of Truth)
    SECRET_PATTERNS: ClassVar[list[tuple[re.Pattern[str], str, str]]] = SASTScanner.SECRET_PATTERNS

    # Dangerous execution AST calls
    DANGEROUS_CALLS: ClassVar[dict[str, tuple[str, str, str]]] = {
        "eval": ("CRITICAL", "SEC-02", "Sử dụng hàm eval() tiềm ẩn nguy cơ Remote Code Execution"),
        "exec": ("CRITICAL", "SEC-02", "Sử dụng hàm exec() tiềm ẩn nguy cơ thực thi mã độc tùy ý"),
    }

    def __init__(self) -> None:
        self.dependency_audit = DependencyRegistryAudit()

    def scan_code(  # listed in complexity-baseline.json
        self,
        code_str: str,
        license_spdx: str = "MIT",
        file_name: str = "entrypoint.py",
    ) -> SecurityAuditVerdict:
        """Audits code and license compliance, calculating a deterministic quality score."""
        findings: list[SecurityFinding] = []

        # 1. License Check
        license_class = LicenseAuditor.classify(license_spdx)
        if license_class == LicenseClassification.COPYLEFT_STRONG:
            findings.append(
                SecurityFinding(
                    rule_id="LIC-01",
                    severity="CRITICAL",
                    description=f"Giấy phép {license_spdx} thuộc nhóm Copyleft Strong (GPL/AGPL) - nguy cơ lây nhiễm mã nguồn doanh nghiệp",
                    file_path="LICENSE",
                )
            )
        elif license_class == LicenseClassification.UNKNOWN:
            findings.append(
                SecurityFinding(
                    rule_id="LIC-02",
                    severity="HIGH",
                    description="Không tìm thấy thông tin giấy phép bản quyền rõ ràng (Unlicensed / Unknown)",
                    file_path="LICENSE",
                )
            )

        # 2. Every SASTScanner rule (secrets, credentials, SQL/command injection, deserialization, weak hash):
        # the same rules and severities as `luna break` (M-03, BL-20). Before, this scanner kept its own copy and
        # rated `os.system(x)` HIGH, so code that `luna break` fails as CRITICAL was admitted to the registry.
        sast_findings = SASTScanner.scan_source(code_str, file_name)
        findings.extend(
            SecurityFinding(
                rule_id=f.rule_id,
                severity=f.severity,
                description=f.description,
                file_path=f.file_path,
                line_number=f.line_number,
                snippet=f.snippet,
            )
            for f in sast_findings
        )

        # 3. Calls only this scanner checks (eval/exec). A syntax error is already a SAST finding.
        try:
            tree = ast.parse(code_str)
            for node in ast.walk(tree):
                if isinstance(node, ast.Call):
                    func_name = ""
                    if isinstance(node.func, ast.Name):
                        func_name = node.func.id
                    elif isinstance(node.func, ast.Attribute):
                        func_name = node.func.attr

                    if func_name in self.DANGEROUS_CALLS:
                        severity, rule_id, desc = self.DANGEROUS_CALLS[func_name]
                        findings.append(
                            SecurityFinding(
                                rule_id=rule_id,
                                severity=severity,
                                description=desc,
                                file_path=file_name,
                                line_number=getattr(node, "lineno", 0),
                            )
                        )
        except SyntaxError:
            pass  # reported by SASTScanner as LUNA-SAST-SYNTAX-ERROR

        # 4. Dependency & Slopsquatting Audit (Q-04)
        imports = self.dependency_audit.extract_imports_from_code(code_str)
        dep_audit = self.dependency_audit.audit_packages(imports)
        if not dep_audit.passed:
            for f in dep_audit.findings:
                findings.append(
                    SecurityFinding(
                        rule_id="Q-04-SLOPSQUAT",
                        severity=f.risk_level,
                        description=f.reason,
                        file_path=file_name,
                    )
                )

        # 5. Deterministic Score Calculation (M-03 Single Source of Truth via SASTScanner)
        # Same thresholds as `luna break` (FAIL below 3.5, WARN below 4.2): the registry keeps code for reuse, so it is
        # never laxer than the single-file gate (Owner choice 4A, 2026-12-07). MEDIUM findings cost extra here only.
        score, verdict, critical_count, high_count, _ = SASTScanner.calculate_robustness_score(
            findings,
            threshold=REGISTRY_FAIL_BELOW,
            warn_threshold=REGISTRY_WARN_BELOW,
            medium_penalty=0.4,
        )
        is_safe = verdict != "FAIL"

        return SecurityAuditVerdict(
            is_safe=is_safe,
            license_name=license_spdx,
            license_class=license_class,
            score=score,
            findings=findings,
            verdict=verdict,
            details=f"Đã phát hiện {len(findings)} cảnh báo an ninh ({critical_count} Critical, {high_count} High).",
        )
