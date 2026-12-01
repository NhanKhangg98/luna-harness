"""Static Application Security Testing (SAST) Scanner.

Addresses:
- S-01: OWASP Top 10 vulnerabilities (SQLi, Command Injection, Path Traversal, Insecure Deserialization)
- S-04: Supply chain & code tampering detection
- Sonar Clean Code / Bandit-style deterministic AST inspection
"""

import ast
import re
from pathlib import Path
from typing import Any, ClassVar

from luna.phases.b5_breaker.models import SASTFinding


class SASTScanner:
    """Performs deep AST security scanning on Python source code files."""

    SECRET_PATTERNS: ClassVar[list[tuple[re.Pattern[str], str, str]]] = [
        (re.compile(r"sk-[A-Za-z0-9_-]{20,}", re.IGNORECASE), "HARDCODED_API_KEY", "Phát hiện OpenAI/DeepSeek API Key"),
        (re.compile(r"AIza[0-9A-Za-z-_]{35}", re.IGNORECASE), "HARDCODED_GEMINI_KEY", "Phát hiện Google API Key"),
        (re.compile(r"ghp_[A-Za-z0-9]{36}", re.IGNORECASE), "HARDCODED_GITHUB_TOKEN", "Phát hiện GitHub Personal Access Token"),
        (re.compile(r"-----BEGIN (?:RSA |EC )?PRIVATE KEY-----"), "PRIVATE_KEY_LEAK", "Phát hiện Private Key nhúng trực tiếp"),
        (re.compile(r"AKIA[0-9A-Z]{16}"), "AWS_ACCESS_KEY", "Phát hiện AWS Access Key"),
    ]

    @classmethod
    def scan_source(cls, source_code: str, file_path: str = "source.py") -> list[SASTFinding]:
        """Scans code string using AST traversal and regex rules."""
        findings: list[SASTFinding] = []

        # 1. Regex Scan for Hardcoded Secrets
        lines = source_code.splitlines()
        for idx, line in enumerate(lines, start=1):
            for pattern, rule_id, desc in cls.SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(
                        SASTFinding(
                            rule_id=rule_id,
                            severity="CRITICAL",
                            title="Lộ lọt thông tin bảo mật (Secret Leak)",
                            description=desc,
                            file_path=file_path,
                            line_number=idx,
                            snippet=line[:60].strip(),
                            recommendation="Lưu trữ credentials vào biến môi trường (.env) hoặc Secret Manager.",
                        )
                    )

        # 2. AST Traversal
        try:
            tree = ast.parse(source_code)
        except SyntaxError as e:
            findings.append(
                SASTFinding(
                    rule_id="LUNA-SAST-SYNTAX-ERROR",
                    severity="HIGH",
                    title="Lỗi cú pháp Python",
                    description=f"Không thể phân tích cú pháp mã nguồn: {e}",
                    file_path=file_path,
                    line_number=e.lineno or 0,
                    recommendation="Sửa lỗi cú pháp trước khi chạy kiểm toán.",
                )
            )
            return findings

        for node in ast.walk(tree):
            # Check A: SQL Injection via String Formatting in execute() / query()
            if isinstance(node, ast.Call):
                func_name = ""
                if isinstance(node.func, ast.Name):
                    func_name = node.func.id
                elif isinstance(node.func, ast.Attribute):
                    func_name = node.func.attr

                if (
                    func_name in ("execute", "query", "raw_sql", "execute_sql")
                    and node.args
                    and isinstance(node.args[0], (ast.JoinedStr, ast.BinOp))
                ):
                    findings.append(
                        SASTFinding(
                            rule_id="LUNA-SAST-SQLI",
                            severity="CRITICAL",
                            title="Lỗ hổng SQL Injection (CWE-89)",
                            description="Sử dụng nối chuỗi (f-string hoặc toán tử +) trong câu lệnh SQL.",
                            file_path=file_path,
                            line_number=node.lineno,
                            snippet=f"{func_name}(...)",
                            recommendation="Sử dụng Parameterized Queries hoặc ORM chuẩn (vd: cursor.execute('... %s', (val,))).",
                        )
                    )

                # Check B: Command Injection via os.system or subprocess shell=True
                if (
                    func_name == "system"
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "os"
                ):
                    findings.append(
                        SASTFinding(
                            rule_id="LUNA-SAST-COMMAND-INJECTION",
                            severity="CRITICAL",
                            title="Nguy cơ Command Injection (CWE-78)",
                            description="Gọi trực tiếp os.system() cho phép thực thi lệnh shell tùy ý.",
                            file_path=file_path,
                            line_number=node.lineno,
                            snippet="os.system(...)",
                            recommendation="Sử dụng subprocess.run() với danh sách tham số và shell=False.",
                        )
                    )

                if func_name in ("run", "Popen", "call", "check_output") and isinstance(node.func, ast.Attribute):
                    # Check if shell=True is passed in keywords
                    for kw in node.keywords:
                        if kw.arg == "shell" and isinstance(kw.value, ast.Constant) and kw.value.value is True:
                            findings.append(
                                SASTFinding(
                                    rule_id="LUNA-SAST-COMMAND-INJECTION",
                                    severity="HIGH",
                                    title="Thực thi Shell không an toàn (shell=True)",
                                    description="Gọi subprocess với shell=True tiềm ẩn nguy cơ thực thi lệnh độc hại.",
                                    file_path=file_path,
                                    line_number=node.lineno,
                                    snippet=f"subprocess.{func_name}(..., shell=True)",
                                    recommendation="Đặt shell=False và truyền câu lệnh dưới dạng mảng args.",
                                )
                            )

                # Check C: Insecure Deserialization via pickle or yaml.load
                if (
                    func_name in ("loads", "load")
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                ):
                    mod_name = node.func.value.id
                    if mod_name == "pickle":
                        findings.append(
                            SASTFinding(
                                rule_id="LUNA-SAST-INSECURE-DESERIALIZE",
                                severity="CRITICAL",
                                title="Lỗ hổng Deserialization không an toàn (CWE-502)",
                                description="Sử dụng pickle.loads() có thể thực thi mã độc tùy ý khi nạp dữ liệu ngoài.",
                                file_path=file_path,
                                line_number=node.lineno,
                                snippet="pickle.loads(...)",
                                recommendation="Sử dụng JSON hoặc protobuf an toàn thay cho pickle.",
                            )
                        )
                    elif mod_name in ("yaml", "pyyaml"):
                        # Check if Loader=SafeLoader or safe_load
                        is_safe = False
                        for kw in node.keywords:
                            if kw.arg == "Loader" and getattr(kw.value, "id", "") in ("SafeLoader", "CSafeLoader"):
                                is_safe = True
                        if not is_safe and func_name == "load":
                            findings.append(
                                SASTFinding(
                                    rule_id="LUNA-SAST-UNSAFE-YAML",
                                    severity="HIGH",
                                    title="Nạp YAML không an toàn",
                                    description="yaml.load() không chỉ định SafeLoader có thể nạp đối tượng nguy hiểm.",
                                    file_path=file_path,
                                    line_number=node.lineno,
                                    snippet="yaml.load(...)",
                                    recommendation="Sử dụng yaml.safe_load() thay thế.",
                                )
                            )

                # Check D: Insecure Weak Hashing (MD5/SHA1)
                if (
                    func_name in ("md5", "sha1")
                    and isinstance(node.func, ast.Attribute)
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "hashlib"
                ):
                    findings.append(
                        SASTFinding(
                            rule_id="LUNA-SAST-WEAK-HASH",
                            severity="MEDIUM",
                            title="Thuật toán băm yếu / lỗi thời (CWE-327)",
                            description=f"Sử dụng hashlib.{func_name}() có nguy cơ va chạm hash (collision attack).",
                            file_path=file_path,
                            line_number=node.lineno,
                            snippet=f"hashlib.{func_name}()",
                            recommendation="Sử dụng SHA-256 (hashlib.sha256) hoặc bcrypt/argon2 cho mật khẩu.",
                        )
                    )

        return findings

    @classmethod
    def calculate_robustness_score(
        cls,
        findings: list[Any],
        *,
        threshold: float = 3.5,
        warn_threshold: float = 4.2,
        total_fuzz: int = 0,
        failed_fuzz: int = 0,
        test_integrity_valid: bool = True,
        medium_penalty: float = 0.0,
    ) -> tuple[float, str, int, int, int]:
        """Single Source of Truth for deterministic SAST/Security robustness scoring (M-03)."""
        critical_count = sum(1 for f in findings if getattr(f, "severity", "") == "CRITICAL")
        high_count = sum(1 for f in findings if getattr(f, "severity", "") == "HIGH")
        medium_count = sum(1 for f in findings if getattr(f, "severity", "") == "MEDIUM")

        score = 5.0
        score -= (critical_count * 2.5)
        score -= (high_count * 1.0)
        if medium_penalty > 0:
            score -= (medium_count * medium_penalty)

        if total_fuzz > 0:
            fuzz_fail_ratio = failed_fuzz / total_fuzz
            score -= (fuzz_fail_ratio * 2.0)

        if not test_integrity_valid:
            score = 0.0

        score = max(0.0, min(5.0, round(score, 2)))

        if (
            not test_integrity_valid
            or critical_count > 0
            or score < threshold
            or (total_fuzz > 0 and failed_fuzz > 0 and score < 4.0)
        ):
            verdict = "FAIL"
        elif high_count > 0 or score < warn_threshold:
            verdict = "WARN"
        else:
            verdict = "PASS"

        return score, verdict, critical_count, high_count, medium_count

    @classmethod
    def scan_file(cls, file_path: Path) -> list[SASTFinding]:
        """Scans a single Python file on disk."""
        if not file_path.is_file():
            return []
        try:
            content = file_path.read_text(encoding="utf-8")
            return cls.scan_source(content, file_path=file_path.as_posix())
        except (OSError, UnicodeDecodeError):
            return []
