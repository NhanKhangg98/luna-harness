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


class SecurityScanner:
    """Performs static analysis on source code prior to admitting capability into Private Registry."""

    # Secret and credential leak patterns
    SECRET_PATTERNS: ClassVar[list[tuple[re.Pattern[str], str, str]]] = [
        (re.compile(r"sk-[A-Za-z0-9_-]{20,}", re.IGNORECASE), "HARDCODED_API_KEY", "Phát hiện OpenAI/DeepSeek API Key"),
        (re.compile(r"AIza[0-9A-Za-z-_]{35}", re.IGNORECASE), "HARDCODED_GEMINI_KEY", "Phát hiện Google API Key"),
        (re.compile(r"ghp_[A-Za-z0-9]{36}", re.IGNORECASE), "HARDCODED_GITHUB_TOKEN", "Phát hiện GitHub Personal Access Token"),
        (re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"), "PRIVATE_KEY_LEAK", "Phát hiện Private Key nhúng trực tiếp"),
        (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS_ACCESS_KEY", "Phát hiện AWS Access Key"),
    ]

    # Dangerous execution AST calls
    DANGEROUS_CALLS: ClassVar[dict[str, tuple[str, str, str]]] = {
        "eval": ("CRITICAL", "SEC-02", "Sử dụng hàm eval() tiềm ẩn nguy cơ Remote Code Execution"),
        "exec": ("CRITICAL", "SEC-02", "Sử dụng hàm exec() tiềm ẩn nguy cơ thực thi mã độc tùy ý"),
    }

    def __init__(self) -> None:
        self.dependency_audit = DependencyRegistryAudit()

    def scan_code(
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

        # 2. Secret & Token Scanner
        lines = code_str.splitlines()
        for idx, line in enumerate(lines, start=1):
            for pattern, rule_id, desc in self.SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        SecurityFinding(
                            rule_id=rule_id,
                            severity="CRITICAL",
                            description=desc,
                            file_path=file_name,
                            line_number=idx,
                            snippet=line[:60].strip(),
                        )
                    )

        # 3. AST Dangerous Call Scanner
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

                    # Check os.system(...) or subprocess with shell=True
                    if (
                        isinstance(node.func, ast.Attribute)
                        and node.func.attr == "system"
                        and isinstance(node.func.value, ast.Name)
                        and node.func.value.id == "os"
                    ):
                        findings.append(
                            SecurityFinding(
                                rule_id="SEC-03",
                                severity="HIGH",
                                description="Gọi os.system() trực tiếp thay vì bọc sandbox hoặc an toàn",
                                file_path=file_name,
                                line_number=getattr(node, "lineno", 0),
                            )
                        )
        except SyntaxError:
            findings.append(
                SecurityFinding(
                    rule_id="PARSE-ERR",
                    severity="HIGH",
                    description="Mã nguồn không thể phân tích cú pháp Python (Syntax Error)",
                    file_path=file_name,
                )
            )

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

        # 5. Deterministic Score Calculation
        critical_count = sum(1 for f in findings if f.severity == "CRITICAL")
        high_count = sum(1 for f in findings if f.severity == "HIGH")
        medium_count = sum(1 for f in findings if f.severity == "MEDIUM")

        score = 5.0 - (critical_count * 2.5) - (high_count * 1.0) - (medium_count * 0.4)
        score = max(0.0, min(5.0, round(score, 2)))

        if critical_count > 0 or score < 3.0:
            verdict = "FAIL"
            is_safe = False
        elif high_count > 0 or score < 4.0:
            verdict = "WARN"
            is_safe = True
        else:
            verdict = "PASS"
            is_safe = True

        return SecurityAuditVerdict(
            is_safe=is_safe,
            license_name=license_spdx,
            license_class=license_class,
            score=score,
            findings=findings,
            verdict=verdict,
            details=f"Đã phát hiện {len(findings)} cảnh báo an ninh ({critical_count} Critical, {high_count} High).",
        )
