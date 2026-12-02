---
name: luna
description: >-
  LUNA-HARNESS: Lukas Native AI Delivery & Control Engine.
  Activates when the user wants to intake, evaluate, plan, or enforce quality gates
  on software requirements and deliverables without hallucinated scores.
---

# LUNA Harness Skill

This skill allows the Antigravity agent to act as the native intelligence layer for LUNA-HARNESS, enabling complete SDLC quality gating and 6-dimension intake analysis **without requiring external API keys**.

## 1. When to Use
- Whenever the user asks to "intake" a requirement, "evaluate with Luna", "kiểm tra yêu cầu theo chuẩn Luna", or mentions `@luna`.
- When verifying whether a software specification is complete enough to proceed to implementation.

## 2. Procedure for B0 Intake (6 Dimensions)

### Step 1: Extract 6 Dimensions
Analyze the user's raw requirement against Luna's 6 rigorous enterprise dimensions (score each from 1.0 to 5.0):

1. **scope_context** (Weight 20%): Objectives, target users, boundaries.
2. **business_flow** (Weight 20%): Step-by-step state transitions, exceptions, timeouts.
3. **data_validation** (Weight 15%): Schemas, field constraints, nullability, formats.
4. **integration_api** (Weight 15%): Protocols, endpoints, payloads, external gateways.
5. **security_nfr** (Weight 15%): Auth, rate-limits, DLP, encryption, roles.
6. **ui_behavior** (Weight 15%): Loading, empty, error states, user interactions.

### Step 2: Format as JSON
Build the JSON conforming to Luna's `IntakeAnalysisResult` schema:
```json
{
  "topic": "Feature Title",
  "dimensions": [
    {
      "dimension_key": "scope_context",
      "dimension_name": "Scope & Context",
      "score": 4.0,
      "captured": ["Item 1"],
      "gaps": ["Gap 1"]
    },
    ...
  ],
  "weighted_score": 1.0,
  "verdict": "FAIL",
  "follow_up_questions": [
    {
      "topic": "Clarification Topic",
      "question": "Clear question?",
      "reason": "Why this matters"
    }
  ],
  "next_steps": ["Next action 1"]
}
```

### Step 3: Pass to Luna Deterministic Computational Scaffold
DO NOT calculate the weighted score or gate verdict yourself. Let Luna's pure Python code execute the exact math:

```powershell
python -m luna.cli evaluate '<escaped_json>'
# or save json to .luna/bridge.json and run:
python -m luna.cli evaluate .luna/bridge.json
```

Luna will:
1. Re-calculate the weighted score using Python floating-point arithmetic.
2. Evaluate PASS (>= 3.5), WARN (>= 2.5), or FAIL (< 2.5).
3. Emit typed events to the EventBus.
4. Display the Rich console dashboard.
5. Persist the session snapshot to `.luna/sessions/`.

## 3. Hard Stage-Gate Protocol (NON-NEGOTIABLE — Infrastructure > Prompt)

Any AI / IDE Agent operating under LUNA-HARNESS **MUST STRICTLY OBEY** this ordered gate sequence. **Jumping directly from B0 Intake to Build (editing source code) is a CRITICAL protocol violation.**

1. **Gate 1 — B0 Intake (6 Dimensions):**
   - Extract all 6 dimensions honestly and execute `python -m luna.cli evaluate .luna/bridge.json`.
   - If verdict is `WARN` or `FAIL` (< 3.50): **STOP** and ask clarifying questions until `PASS` (>= 3.50).
   - *Important:* An Intake `PASS` **ONLY** authorizes transitioning to **B0 Planning** — NEVER to Build/Code!
2. **Gate 2 — B0 Planning (`PlanningSpec`):**
   - Produce a complete `PlanningSpec` covering: Architecture Overview, API/CLI Contracts, Data Model Changes, Granular WBS (`PlanTask` with `task_id`, `title`, `layer`, `dependencies`, `acceptance_criteria`), Edge Cases, and Definition of Done.
   - Split large changes into small, independent **Waves / Commits** (never bundle unrelated phases into a single massive commit).
3. **Gate 3 — Adversarial Planning Review & Bezos Door HITL (HARD STOP):**
   - Run an independent adversarial critique identifying architectural risks, breaking changes, and unverified assumptions.
   - Classify the decision door:
     - **Type-1 One-Way Door** (schema changes, public API/CLI contracts, security boundaries, breaking defaults): **HARD STOP at `HITL_PENDING`**. Do NOT call `edit_file` / `write_file` on source code until the Owner/Lead explicitly replies `approve` (or edits the plan).
     - **Type-2 Two-Way Door** (isolated internal refactor with zero contract change): may proceed only after stating the plan clearly.
4. **Gate 4 — Wave-Based Build & Adversarial Verification:**
   - Execute **one Wave at a time**.
   - **Anti-Green-Bar-Illusion Rule (Q-06):** Never write happy-path mock-only tests. Every Wave MUST include **Negative & Adversarial Tests** (path traversal, missing keys / fail-closed, secret redaction, invalid inputs, boundary/stagnation cases) AND run `luna break` (SAST) on modified Python files.
   - **Deterministic Doc-Sync Gate (C-06 / C-08 / O-05):** At the end of every Wave, run `python -m luna.cli docs check --json` (read-only) and record the exact result in **"Đã chạy thật"**. If drift is reported on managed docs (`README.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/luna-manifest.json`), run `python -m luna.cli docs sync --write` and include the diff for Owner review. Governance/rule files (`AGENTS.md`, `GEMINI.md`, `SKILL.md`) are **read-only** for Doc-Sync and MUST NEVER be modified via `--write`.
   - **Zero-Silent-Skip & Escalation Rule (Q-09 / O-05):**
     - NEVER filter out or silently skip any test file when reporting verification results — always run the FULL test suite and report every pass, fail, or skip verbatim.
     - Every Gate report MUST include two explicit sections: **"Đã chạy thật"** and **"Bị chặn / Chưa chạy được"**.
     - If ANY live check, server startup, API call, or environment credential fails, is missing, or requires elevated execution/bypass: **STOP, report the exact error/cause transparently, and ask the Owner's permission before bypassing or deferring it.**
   - **Stop at the end of every Wave** to let the Owner review `git diff` before committing or starting the next Wave.
5. **Mid-Flight Scope Changes vs Rework vs Bug Tickets (Decision Matrix):**
   - **In-flight defect against approved spec (within `max_rework_rounds=2`):** use **Bounded Rework** inside the current Wave. If still failing after 2 rounds, stop at **HITL** (`A-06`).
   - **Mid-flight scope/architecture change after sign-off:** raise a **Change Request (`luna cr create`)** — never silently fold scope creep into Build (`R-03`/`R-05`). If non-blocking, finish the current Wave cleanly first and apply the CR to the next Wave; if it invalidates the current Wave, `luna task block --ticket CR-xxx` and stop at `HITL_PENDING` (Type-1 CR).
   - **Post-merge / escaped defect or pre-existing bug in an unrelated module:** finish the current Wave cleanly (keeping `git diff` focused) and log a **Bug Ticket (`luna bug create`)** for Triage; closing requires `--evidence` (`L-04`).

## 4. Multi-Agent Pipeline, Governance CLI & MCP Server
- Use `python -m luna.cli run "<requirement>"` to let `DeliveryManager` orchestrate Intake → Blind Review → Planning → Architecture Review with Bounded Rework & HITL checkpoints.
- Track tasks and tickets with machine-readable output: `luna task`, `luna cr`, `luna bug` (all support `--json`) and `luna show <session_id> [--debate] [--json]`.
- Connect IDE Agents directly over MCP `stdio` (requires `pip install "luna-harness[mcp]"`): `python -m luna.cli mcp serve --workspace .` (7 governance/verification tools, `workspace_root` confined, Type-1 CR approval blocked for AI).
