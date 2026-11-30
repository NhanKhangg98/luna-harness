"""Slopsquatting & Dependency Registry Allowlist Audit Gate.

Addresses Pain Point:
- Q-04: Bịa tên package; kẻ tấn công đăng ký package trùng tên (slopsquatting).
Architectural Reference:
- docs/AI-NATIVE-QUALITY-METHODS.md (B5 Build - Slopsquatting & Registry Allowlist)
- Sonar Way for Agentic AI 2025/2026
"""

import ast
import re
import sys
from typing import ClassVar

from pydantic import BaseModel, Field


class PackageAuditFinding(BaseModel):
    package_name: str
    risk_level: str = "HIGH"
    reason: str


class RegistryAuditResult(BaseModel):
    passed: bool
    vetted_packages: list[str] = Field(default_factory=list)
    unvetted_packages: list[str] = Field(default_factory=list)
    findings: list[PackageAuditFinding] = Field(default_factory=list)
    message: str


class DependencyRegistryAudit:
    """Guards against LLM package hallucination and malicious slopsquatted packages."""

    # Built-in Standard Library modules in Python 3.11+
    STDLIB_MODULES: ClassVar[set[str]] = set(sys.stdlib_module_names) | {
        "os", "sys", "re", "json", "math", "pathlib", "typing", "collections",
        "datetime", "asyncio", "abc", "uuid", "hashlib", "enum", "logging",
        "time", "dataclasses", "unittest", "inspect", "shutil", "tempfile",
    }

    # Default Approved Enterprise Ecosystem Packages for Luna
    DEFAULT_ALLOWLIST: ClassVar[set[str]] = {
        "luna",
        "pydantic", "pydantic_settings", "pydantic_core",
        "fastapi", "uvicorn", "starlette",
        "httpx", "httpcore",
        "rich", "typer", "click",
        "pytest", "pytest_asyncio", "ruff",
        "dotenv", "python_dotenv", "yaml", "pyyaml",
    }

    def __init__(self, allowlist: set[str] | None = None) -> None:
        self.allowlist: set[str] = set(self.DEFAULT_ALLOWLIST)
        if allowlist:
            self.allowlist.update(allowlist)

    @staticmethod
    def extract_imports_from_code(code_str: str) -> set[str]:
        """Parses Python source code and extracts top-level imported package names."""
        packages: set[str] = set()
        try:
            tree = ast.parse(code_str)
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        top_pkg = alias.name.split(".")[0]
                        packages.add(top_pkg)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    top_pkg = node.module.split(".")[0]
                    packages.add(top_pkg)
        except SyntaxError:
            # Fallback to regex if syntax is partial
            for match in re.finditer(r"^(?:import|from)\s+([A-Za-z0-9_]+)", code_str, re.MULTILINE):
                packages.add(match.group(1))

        return packages

    def audit_packages(self, package_names: set[str]) -> RegistryAuditResult:
        """Audits a collection of package names against StdLib and Allowlist."""
        vetted: list[str] = []
        unvetted: list[str] = []
        findings: list[PackageAuditFinding] = []

        for pkg in sorted(package_names):
            clean_pkg = pkg.lower().replace("-", "_")

            # Check if standard library
            if clean_pkg in self.STDLIB_MODULES:
                vetted.append(pkg)
                continue

            # Check if in vetted allowlist
            if clean_pkg in self.allowlist or pkg in self.allowlist:
                vetted.append(pkg)
                continue

            # Unvetted package detected: Potential Slopsquatting / Hallucination Risk!
            unvetted.append(pkg)
            findings.append(
                PackageAuditFinding(
                    package_name=pkg,
                    risk_level="HIGH",
                    reason=(
                        f"Gói '{pkg}' chưa có trong Allowlist nội bộ đã duyệt. "
                        f"Nguy cơ cao là package ảo giác do AI tự đặt tên (Slopsquatting Q-04) "
                        f"hoặc chuỗi cung ứng chưa kiểm toán bảo mật!"
                    ),
                )
            )

        passed = len(unvetted) == 0
        message = (
            "✅ Registry Audit Passed: 100% dependencies verified in Allowlist."
            if passed
            else f"🛑 CẢNH BÁO SLOPSQUATTING (Q-04): Phát hiện {len(unvetted)} package chưa kiểm định: {', '.join(unvetted)}"
        )

        return RegistryAuditResult(
            passed=passed,
            vetted_packages=vetted,
            unvetted_packages=unvetted,
            findings=findings,
            message=message,
        )

    def audit_source_code(self, code_str: str) -> RegistryAuditResult:
        """Convenience method to parse and audit imports directly from code text."""
        imports = self.extract_imports_from_code(code_str)
        return self.audit_packages(imports)
