"""Task Profile Router for Context Preservation and Precision Selection.

Addresses:
- C-04: Skill Shadowing - Excessive skills degrade agent accuracy by up to 21% (K6 Study)
- G-08: Bloated tool suites that impair agent reasoning
"""

from luna.capability.models import CapabilityManifest, TaskProfileQuery
from luna.capability.registry.store import CapabilityRegistry


class TaskProfileRouter:
    """Selects and injects only task-relevant capabilities to protect LLM context windows."""

    def __init__(self, registry: CapabilityRegistry | None = None) -> None:
        self.registry = registry or CapabilityRegistry()

    def resolve_capabilities(self, query: TaskProfileQuery) -> list[CapabilityManifest]:
        """Filters vetted capabilities matching the requested task domain and tags."""
        all_caps = self.registry.list_all()
        matched: list[CapabilityManifest] = []

        domain_lower = query.domain.lower().strip()
        tags_lower = {t.lower().strip() for t in query.required_tags}

        for cap in all_caps:
            # Only consider non-tampered, verified capabilities
            if cap.audit_verdict == "TAMPERED":
                continue

            cap_profiles = {p.lower() for p in cap.task_profiles}

            # Direct domain match or tag match
            domain_matched = domain_lower in cap_profiles or domain_lower in cap.capability_id.lower()
            tag_matched = bool(tags_lower & cap_profiles)

            if domain_matched or tag_matched:
                matched.append(cap)

            if len(matched) >= query.max_tools:
                break

        return matched

    def format_system_prompt_tools(self, capabilities: list[CapabilityManifest]) -> str:
        """Formats vetted capabilities into concise, shadow-free system prompt definitions."""
        if not capabilities:
            return ""

        lines = [
            "### AVAILABLE SPECIALIZED TOOLS (VETTED BY LUNA PRIVATE REGISTRY):",
            "You have access to the following trusted tools. Only call them when directly relevant to your task:",
            "",
        ]

        for cap in capabilities:
            lines.append(f"- **Tool Name:** `{cap.capability_id}` (v{cap.version})")
            lines.append(f"  *Description:* {cap.description}")
            if cap.parameters_schema:
                lines.append(f"  *Parameters Schema:* `{cap.parameters_schema}`")
            lines.append("")

        return "\n".join(lines)
