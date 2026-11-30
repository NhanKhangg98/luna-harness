"""Pydantic Models for B5.5 Adversarial Breaker Phase.

Addresses:
- Q-01: Boundary value error (Min/Max/Edge conditions overlooked)
- Q-02: Ergonomic / Case sensitivity bug (Upper/Lower/Whitespace unhandled)
- Q-05: Sycophancy & Confirmation Bias (Independent adversarial QA breaker)
- Q-06: Green bar illusion (Passing unit tests but crashing on malformed payloads)
- S-01: Common OWASP software vulnerabilities (SQLi, Path Traversal, Command Injection)
"""

from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class FuzzType(str, Enum):
    """Categories of adversarial fuzzing inputs."""
    ERGONOMIC_CASE = "ERGONOMIC_CASE"             # UPPER, lower, MixedCase, camelCase
    ERGONOMIC_WHITESPACE = "ERGONOMIC_WHITESPACE" # Leading/trailing spaces, tabs, newlines
    BOUNDARY_NUMERIC = "BOUNDARY_NUMERIC"         # -1, 0, 1, max, min, float precision
    BOUNDARY_STRING = "BOUNDARY_STRING"           # Empty, extreme length, control chars, Unicode
    MALICIOUS_INJECTION = "MALICIOUS_INJECTION"   # SQLi, Path Traversal, XSS, shell syntax
    TYPE_MUTATION = "TYPE_MUTATION"               # None, bool as int, dict as string


class FuzzCase(BaseModel):
    """Adversarial test input designed to break the implementation."""
    case_id: str
    target_field: str
    fuzz_type: FuzzType
    payload: Any
    description: str


class FuzzExecutionResult(BaseModel):
    """Outcome of firing a fuzz payload against a target function."""
    case_id: str
    target_field: str
    fuzz_type: FuzzType
    payload_repr: str
    passed: bool
    status: str  # "HANDLED_CLEANLY", "UNHANDLED_EXCEPTION", "TYPE_ERROR"
    error_message: str = ""


class SASTFinding(BaseModel):
    """Security vulnerability detected during static analysis."""
    rule_id: str
    severity: str  # "CRITICAL", "HIGH", "MEDIUM", "LOW"
    title: str
    description: str
    file_path: str = ""
    line_number: int = 0
    snippet: str = ""
    recommendation: str = ""


class BreakerReport(BaseModel):
    """Comprehensive adversarial quality audit report produced by Breaker Agent."""
    target_name: str
    fuzz_cases_total: int
    fuzz_cases_passed: int
    fuzz_cases_failed: int
    fuzz_results: list[FuzzExecutionResult] = Field(default_factory=list)
    sast_findings: list[SASTFinding] = Field(default_factory=list)
    sast_critical_count: int = 0
    sast_high_count: int = 0
    test_integrity_valid: bool = True
    robustness_score: float = Field(ge=0.0, le=5.0, description="Readiness score from 0.0 to 5.0")
    verdict: str = "FAIL"  # PASS, WARN, FAIL
    summary: str = ""

    def to_markdown(self) -> str:
        """Renders comprehensive Markdown report for audit and CI artifacts."""
        lines = [
            f"# 🔨 Báo Cáo Kiểm Thử Phá Hoại (Adversarial Breaker) — {self.target_name}",
            "",
            f"**Điểm Bền Vững (Robustness Score):** `{self.robustness_score:.2f} / 5.00`",
            f"**Kết Luận Gate:** `{self.verdict}`",
            f"**Toàn Vẹn Test Suite (SHA-256):** `{'✅ KHÔNG GIAN LẬN' if self.test_integrity_valid else '❌ BỊ SỬA ĐỔI'}`",
            "",
            "---",
            "",
            "## 1. Kết Quả Fuzzing Công Thái Học & Giá Trị Biên (Ergonomic & Boundary Fuzzing)",
            "",
            f"- **Tổng số ca tấn công:** `{self.fuzz_cases_total}`",
            f"- **Số ca xử lý an toàn (Passed):** `{self.fuzz_cases_passed}`",
            f"- **Số ca sập hệ thống (Failed):** `{self.fuzz_cases_failed}`",
            "",
        ]

        if self.fuzz_cases_failed > 0:
            lines.append("### ⚠️ Các Ca Tấn Công Gây Sập Hàm / Lỗi Không Xử Lý:")
            for f in self.fuzz_results:
                if not f.passed:
                    lines.append(f"- **[{f.fuzz_type.value}]** `{f.target_field}` = `{f.payload_repr}`")
                    lines.append(f"  *Lỗi:* `{f.error_message}`")
            lines.append("")

        lines.extend([
            "---",
            "",
            "## 2. Kiểm Tra Bảo Mật Tĩnh (SAST Security Audit)",
            "",
            f"- **Lỗ hổng Critical:** `{self.sast_critical_count}` (Ngưỡng cho phép: 0)",
            f"- **Lỗ hổng High:** `{self.sast_high_count}` (Ngưỡng cho phép: 0)",
            "",
        ])

        if self.sast_findings:
            for s in self.sast_findings:
                lines.append(f"### `[{s.severity}]` {s.rule_id} — {s.title} (Dòng {s.line_number})")
                lines.append(f"*{s.description}*")
                if s.snippet:
                    lines.append(f"```python\n{s.snippet}\n```")
                if s.recommendation:
                    lines.append(f"💡 **Khắc phục:** {s.recommendation}")
                lines.append("")
        else:
            lines.append("*(Không phát hiện lỗ hổng bảo mật nghiêm trọng nào)*\n")

        return "\n".join(lines)
