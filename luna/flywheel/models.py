"""Pydantic Models for Phase 5: Golden Data Flywheel & Fine-Tuning Pipeline.

Addresses:
- L-01: No closed learning loop (Resolved via automatic extraction of verified Golden Samples)
- L-03: Poisoned eval/training sets (Resolved via strict Quality Gate verification filtering)
- P-01 / P-05: High model cost & vendor dependency (Resolved via SFT dataset export & local fine-tuning)
- O-01: Model drift & provider instability (Resolved via held-out 90-Pain Benchmarks)
"""

import hashlib
import time
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field


class TaskType(str, Enum):
    """Types of tasks represented in the golden dataset."""
    INTAKE_ANALYSIS = "intake_analysis"
    TECHNICAL_PLANNING = "technical_planning"
    ADVERSARIAL_TESTING = "adversarial_testing"
    CODE_IMPLEMENTATION = "code_implementation"


class GoldenSample(BaseModel):
    """A verified, high-quality interaction trajectory harvested from a PASS session."""
    sample_id: str = Field(description="SHA-256 fingerprint of the interaction")
    session_id: str
    task_type: TaskType
    instruction: str
    system_prompt: str = ""
    output: str
    quality_score: float = Field(ge=0.0, le=5.0)
    created_at: str = Field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))
    metadata: dict[str, Any] = Field(default_factory=dict)

    @classmethod
    def create(
        cls,
        session_id: str,
        task_type: TaskType,
        instruction: str,
        output: str,
        quality_score: float,
        system_prompt: str = "",
        metadata: dict[str, Any] | None = None,
    ) -> "GoldenSample":
        """Factory creating a GoldenSample with deterministic SHA-256 hash."""
        raw_fingerprint = f"{task_type.value}:{instruction.strip()}:{output.strip()}"
        sha = hashlib.sha256(raw_fingerprint.encode("utf-8")).hexdigest()[:16]

        return cls(
            sample_id=f"GS-{sha}",
            session_id=session_id,
            task_type=task_type,
            instruction=instruction.strip(),
            system_prompt=system_prompt.strip(),
            output=output.strip(),
            quality_score=round(quality_score, 2),
            metadata=metadata or {},
        )

    def to_chatml(self) -> dict[str, list[dict[str, str]]]:
        """Formats for Unsloth, HuggingFace TRL SFTTrainer, Axolotl, and Llama-Factory."""
        messages: list[dict[str, str]] = []
        if self.system_prompt:
            messages.append({"role": "system", "content": self.system_prompt})
        messages.append({"role": "user", "content": self.instruction})
        messages.append({"role": "assistant", "content": self.output})
        return {"messages": messages}

    def to_alpaca(self) -> dict[str, str]:
        """Formats for Stanford Alpaca style fine-tuning."""
        return {
            "instruction": self.system_prompt or "You are LUNA, an AI-Native Delivery & Control Engineer.",
            "input": self.instruction,
            "output": self.output,
        }


class DatasetManifest(BaseModel):
    """Metadata describing an exported Golden Dataset."""
    dataset_name: str = "luna-golden-sft"
    version: str = "1.0.0"
    total_samples: int
    train_count: int
    eval_count: int
    task_distribution: dict[str, int] = Field(default_factory=dict)
    average_quality_score: float = 0.0
    export_timestamp: str = Field(default_factory=lambda: time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()))


class BenchmarkCase(BaseModel):
    """A test case from the 90-Pain catalog for regression benchmarking."""
    case_id: str
    pain_code: str
    title: str
    category: str
    prompt: str
    expected_indicator: str = Field(description="Sub-string or concept that MUST be present in output")
    forbidden_indicator: str = Field(default="", description="Sub-string that MUST NOT be present (e.g. 500 error, eval)")


class BenchmarkCaseResult(BaseModel):
    """Result of running a benchmark case against a model."""
    case_id: str
    pain_code: str
    title: str
    passed: bool
    latency_ms: float
    model_output_snippet: str = ""
    reason: str = ""


class BenchmarkReport(BaseModel):
    """Aggregated evaluation report of a model tested against 90-Pain benchmark cases."""
    model_name: str
    provider: str
    total_cases: int
    passed_cases: int
    failed_cases: int
    pass_rate_percent: float
    average_latency_ms: float
    results: list[BenchmarkCaseResult] = Field(default_factory=list)
    verdict: str = "FAILED"  # READY_FOR_PRODUCTION, NEEDS_MORE_TUNING, FAILED
    summary: str = ""

    def to_markdown(self) -> str:
        """Renders comprehensive Markdown benchmark report."""
        lines = [
            f"# 🎯 Báo Cáo Đánh Giá Đối Chứng Model — {self.model_name}",
            "",
            f"**Nhà Cung Cấp / Endpoint:** `{self.provider}`",
            f"**Tỷ Lệ Đạt (Pass Rate):** `{self.pass_rate_percent:.1f}%` ({self.passed_cases}/{self.total_cases})",
            f"**Độ Trễ Trung Bình (Latency):** `{self.average_latency_ms:.1f}ms`",
            f"**Kết Luận Sẵn Sàng (Verdict):** `{self.verdict}`",
            "",
            "---",
            "",
            "## 1. Kết Quả Chi Tiết Từng Nỗi Đau (90 Pains Benchmark)",
            "",
            "| Mã Lỗi | Tiêu Đề | Trạng Thái | Độ Trễ | Nhận Xét / Nguyên Nhân |",
            "| :--- | :--- | :---: | :---: | :--- |",
        ]

        for r in self.results:
            status_badge = "✅ PASS" if r.passed else "❌ FAIL"
            lines.append(
                f"| `{r.pain_code}` | {r.title} | {status_badge} | {r.latency_ms:.1f}ms | {r.reason} |"
            )

        lines.extend([
            "",
            "## 2. Tóm Tắt & Khuyến Nghị Sản Xuất",
            self.summary,
            "",
        ])
        return "\n".join(lines)
