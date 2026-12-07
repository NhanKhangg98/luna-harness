"""Pydantic Models for 6-Dimension Intake Analysis."""

from enum import Enum

from pydantic import BaseModel, Field

DIMENSION_WEIGHTS: dict[str, float] = {
    "scope_context": 0.20,
    "business_flow": 0.20,
    "data_validation": 0.15,
    "integration_api": 0.15,
    "security_nfr": 0.15,
    "ui_behavior": 0.15,
}


class IntakeVerdict(str, Enum):
    PASS = "PASS"
    WARN = "WARN"
    FAIL = "FAIL"


class DimensionScore(BaseModel):
    dimension_key: str
    dimension_name: str
    score: float = Field(ge=1.0, le=5.0, description="Score from 1.0 (empty) to 5.0 (complete)")
    captured: list[str] = Field(description="Concrete details identified in input")
    gaps: list[str] = Field(description="Missing details or ambiguities")
    # Set by the deterministic gate (Intake_Scaffold), never by the model: a value the model sends is reset.
    integrity_warnings: list[str] = Field(
        default_factory=list, description="Scaffold notes about this dimension; written by Python, not the model"
    )
    capped_from: float | None = Field(
        default=None, description="The score the model claimed when the scaffold capped it; None if not capped"
    )


class FollowUpQuestion(BaseModel):
    topic: str
    question: str
    reason: str


class IntakeAnalysisResult(BaseModel):
    topic: str
    dimensions: list[DimensionScore]
    weighted_score: float = Field(default=1.0, ge=1.0, le=5.0)
    verdict: IntakeVerdict = IntakeVerdict.FAIL
    follow_up_questions: list[FollowUpQuestion] = Field(default_factory=list)
    next_steps: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:
        """Generates standardized Helix-compliant Markdown artifact."""
        lines = [
            f"# 📋 Báo Cáo Phân Tích Intake — {self.topic}",
            "",
            f"**Điểm Sẵn Sàng (Readiness Score):** `{self.weighted_score:.2f} / 5.00`",
            f"**Trạng Thái Gate:** `{self.verdict.value}` (Ngưỡng PASS: ≥ 3.50)",
            "",
            "---",
            "",
            "## 1. Chi Tiết 6 Chiều Đánh Giá (6 Dimensions)",
            "",
        ]

        for dim in self.dimensions:
            weight = DIMENSION_WEIGHTS.get(dim.dimension_key, 0.15) * 100
            lines.append(f"### {dim.dimension_name} `[Điểm: {dim.score:.1f}/5.0 - Trọng số: {weight:.0f}%]`")
            lines.append("**Đã xác định:**")
            if dim.captured:
                for cap in dim.captured:
                    lines.append(f"- ✅ {cap}")
            else:
                lines.append("- *(Chưa có dữ kiện)*")

            lines.append("**Còn thiếu / Cần làm rõ:**")
            if dim.gaps:
                for gap in dim.gaps:
                    lines.append(f"- ⚠️ {gap}")
            else:
                lines.append("- *(Không có khoảng trống lớn)*")
            lines.append("")

        lines.extend([
            "---",
            "",
            "## 2. Câu Hỏi Làm Rõ (Follow-up Questions)",
            "",
        ])

        if self.follow_up_questions:
            for i, q in enumerate(self.follow_up_questions, 1):
                lines.append(f"{i}. **[{q.topic}]** {q.question}")
                lines.append(f"   *Lý do:* {q.reason}")
        else:
            lines.append("*(Yêu cầu đã đầy đủ chi tiết, không cần hỏi thêm)*")

        lines.extend([
            "",
            "---",
            "",
            "## 3. Hành Động Tiếp Theo (Next Steps)",
            "",
        ])
        for step in self.next_steps:
            lines.append(f"- {step}")

        return "\n".join(lines)
