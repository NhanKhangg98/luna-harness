"""Headless Human-vs-AI CLI Privilege Guard for Type-1 Governance Actions (CR-002).

Addresses Pain Points:
- A-01: Closing the CLI vs MCP privilege gap where an AI agent could self-approve
  Type-1 Change Requests via shell CLI using the default `actor="Lead"`.
- O-05: Recording transparent `approval_channel` (`cli_tty` vs `cli_non_interactive`)
  and DLP-sanitized `human_signoff_ref` in the audit trail.
"""

from __future__ import annotations

import os
import sys

from luna.core.security.dlp import ZeroTrustDLP

CLI_CHANNEL_TTY = "cli_tty"
CLI_CHANNEL_NON_INTERACTIVE = "cli_non_interactive"


def detect_cli_channel(*, stdin_is_tty: bool | None = None) -> str:
    """Detects whether the CLI is invoked from an interactive human TTY or non-interactive shell."""
    if stdin_is_tty is None:
        try:
            is_tty = bool(sys.stdin and sys.stdin.isatty())
        except (OSError, ValueError):
            is_tty = False
    else:
        is_tty = bool(stdin_is_tty)
    return CLI_CHANNEL_TTY if is_tty else CLI_CHANNEL_NON_INTERACTIVE


def resolve_default_cli_actor(actor: str | None, *, stdin_is_tty: bool | None = None) -> str:
    """Prevents silent `actor='Lead'` spoofing when CLI is invoked non-interactively by an AI agent."""
    if actor is not None and actor.strip():
        return ZeroTrustDLP().sanitize(actor).clean_text.strip() or "AI-Agent"
    channel = detect_cli_channel(stdin_is_tty=stdin_is_tty)
    return "Lead" if channel == CLI_CHANNEL_TTY else "AI-Agent"


def enforce_type1_cli_approval(
    ticket_id: str,
    *,
    door_type: str,
    actor: str | None = None,
    human_signoff: str = "",
    stdin_is_tty: bool | None = None,
    strict_tty: bool | None = None,
) -> tuple[str, str, str]:
    """Enforces human confirmation rules for CLI CR approvals.

    Returns:
        (resolved_actor, approval_channel, sanitized_human_signoff_ref)

    Raises:
        PermissionError: With `HUMAN_APPROVAL_REQUIRED` when a Type-1 CR approval
            is attempted from a non-interactive/AI shell without human sign-off
            (or unconditionally when `LUNA_STRICT_TTY_APPROVAL=1`).
    """
    channel = detect_cli_channel(stdin_is_tty=stdin_is_tty)
    is_strict = (
        bool(strict_tty)
        if strict_tty is not None
        else os.getenv("LUNA_STRICT_TTY_APPROVAL", "").strip().lower() in ("1", "true", "yes")
    )
    clean_signoff = ZeroTrustDLP().sanitize(human_signoff).clean_text.strip() if human_signoff else ""

    if str(door_type).strip().lower() == "type_1" and channel != CLI_CHANNEL_TTY:
        if is_strict:
            raise PermissionError(
                f"HUMAN_APPROVAL_REQUIRED: LUNA_STRICT_TTY_APPROVAL is enabled — Type-1 CR '{ticket_id}' "
                "can only be approved from an interactive human TTY terminal."
            )
        if not clean_signoff:
            raise PermissionError(
                f"HUMAN_APPROVAL_REQUIRED: Type-1 CR '{ticket_id}' cannot be approved from a "
                "non-interactive/AI shell without explicit human confirmation. "
                f'Run in an interactive terminal or pass --human-signoff "<owner confirmation ref>" '
                "after the Owner explicitly approves."
            )

    resolved_actor = resolve_default_cli_actor(actor, stdin_is_tty=stdin_is_tty)
    return resolved_actor, channel, clean_signoff
