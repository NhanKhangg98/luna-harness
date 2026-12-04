"""Pydantic Models for B0 Technical Planning & Specification."""

from pydantic import BaseModel, Field


class APIContract(BaseModel):
    """Specification of an API endpoint to be built."""
    method: str = Field(description="HTTP Method: GET, POST, PUT, DELETE, PATCH")
    endpoint: str = Field(description="URL Path, e.g. /api/v1/payments/vietqr")
    description: str = Field(description="Business and technical purpose")
    request_fields: list[str] = Field(default_factory=list, description="Key payload request fields")
    response_fields: list[str] = Field(default_factory=list, description="Key payload response fields")
    error_codes: list[str] = Field(default_factory=list, description="Error codes (400, 404, 429, 500)")


class DataModelChange(BaseModel):
    """Database schema or entity state changes."""
    entity_name: str = Field(description="Table or Document collection name")
    change_type: str = Field(description="create, alter, or index")
    fields: list[str] = Field(description="Field names and types (e.g. order_id: UUID)")
    constraints: list[str] = Field(default_factory=list, description="PK, FK, Unique, Not Null")


class PlanTask(BaseModel):
    """Granular Work Breakdown Structure (WBS) implementation task."""
    task_id: str = Field(description="e.g. TASK-01")
    title: str = Field(description="Imperative task title")
    layer: str = Field(description="core, api, db, or ui")
    dependencies: list[str] = Field(default_factory=list, description="task_ids required before this task")
    acceptance_criteria: list[str] = Field(description="Verifiable checklist items")


class PlanningSpec(BaseModel):
    """Complete technical blueprint produced during B0 Planning."""
    feature_name: str
    architecture_overview: str
    api_contracts: list[APIContract] = Field(default_factory=list)
    data_model_changes: list[DataModelChange] = Field(default_factory=list)
    tasks_breakdown: list[PlanTask] = Field(default_factory=list)
    edge_cases: list[str] = Field(default_factory=list)
    definition_of_done: list[str] = Field(default_factory=list)

    def to_markdown(self) -> str:  # noqa: PLR0912  # listed in complexity-baseline.json
        """Formats the planning specification into a comprehensive Markdown artifact."""
        lines = [
            f"# 📐 Kế Hoạch Kỹ Thuật (Technical Spec) — {self.feature_name}",
            "",
            "## 1. Tổng Quan Kiến Trúc (Architecture Overview)",
            self.architecture_overview,
            "",
            "---",
            "",
            "## 2. Thiết Kế API Contracts",
            "",
        ]

        if self.api_contracts:
            for api in self.api_contracts:
                lines.append(f"### `{api.method.upper()}` `{api.endpoint}`")
                lines.append(f"*{api.description}*")
                if api.request_fields:
                    lines.append("- **Request Fields:** " + ", ".join(api.request_fields))
                if api.response_fields:
                    lines.append("- **Response Fields:** " + ", ".join(api.response_fields))
                if api.error_codes:
                    lines.append("- **Error Codes:** " + ", ".join(api.error_codes))
                lines.append("")
        else:
            lines.append("*(Không có endpoint API mới)*\n")

        lines.extend([
            "---",
            "",
            "## 3. Thay Đổi Mô Hình Dữ Liệu (Data Models)",
            "",
        ])

        if self.data_model_changes:
            for dm in self.data_model_changes:
                lines.append(f"### Thực Thể: `{dm.entity_name}` `[{dm.change_type.upper()}]`")
                lines.append("**Các trường:**")
                for f in dm.fields:
                    lines.append(f"- `{f}`")
                if dm.constraints:
                    lines.append("**Ràng buộc:**")
                    for c in dm.constraints:
                        lines.append(f"- 🔒 {c}")
                lines.append("")
        else:
            lines.append("*(Không thay đổi schema database)*\n")

        lines.extend([
            "---",
            "",
            "## 4. Phân Rã Công Việc (Work Breakdown Structure - WBS)",
            "",
        ])

        for task in self.tasks_breakdown:
            deps = f" *(Phụ thuộc: {', '.join(task.dependencies)})*" if task.dependencies else ""
            lines.append(f"### [{task.task_id}] {task.title} `{task.layer.upper()}`{deps}")
            lines.append("**Tiêu chí hoàn thành (Acceptance Criteria):**")
            for ac in task.acceptance_criteria:
                lines.append(f"- [ ] {ac}")
            lines.append("")

        lines.extend([
            "---",
            "",
            "## 5. Xử Lý Ca Biên & Rủi Ro (Edge Cases)",
            "",
        ])
        for ec in self.edge_cases:
            lines.append(f"- ⚠️ {ec}")

        lines.extend([
            "",
            "---",
            "",
            "## 6. Tiêu Chuẩn Nghiệm Thu Chung (Definition of Done - DoD)",
            "",
        ])
        for dod in self.definition_of_done:
            lines.append(f"- ✅ {dod}")

        return "\n".join(lines)
