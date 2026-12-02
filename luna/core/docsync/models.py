"""Typed models for Doc-Sync (CR-001). Headless: no UI, no LLM."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class DocSyncError(Exception):
    """Fail-closed error. `kind` is a stable machine-readable code (maps to exit code 2)."""

    def __init__(self, kind: str, detail: str) -> None:
        super().__init__(f"[{kind}] {detail}")
        self.kind = kind
        self.detail = detail


class Facts(BaseModel):
    """Ground-truth facts statically extracted from the Luna source tree."""

    model_config = ConfigDict(extra="forbid")

    luna_version: str
    cli_commands: list[str] = Field(description="Sorted full command paths, e.g. 'cr approve'")
    mcp_tools: list[str]
    event_types: list[str]
    modules: list[str]


class DriftItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file: str
    line: int
    marker_id: str
    kind: str = Field(description="content_mismatch | unknown_marker")
    expected: str
    actual: str


class DriftReport(BaseModel):
    model_config = ConfigDict(extra="forbid")

    drifts: list[DriftItem] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)

    @property
    def status(self) -> str:
        return "drift" if self.drifts else "clean"
