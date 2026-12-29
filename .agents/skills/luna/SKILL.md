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
python -m luna.cli evaluate .luna/bridge.json --session-id <sid> [--ticket CR-xxx]
# To replace an earlier session of the SAME ticket without wiping history:
python -m luna.cli evaluate .luna/bridge.json --session-id <new_sid> --ticket CR-xxx --supersede <old_sid> --supersede-reason "<reason>"
```

Luna will:
1. Re-calculate the weighted score using Python floating-point arithmetic.
2. Label the session explicitly as **`SELF_EVALUATED` (unverified — NOT equivalent to `DeliveryManager` Blind Review)**.
3. When verdict is `PASS` (>= 3.50): persist the session at **`HITL_PENDING`** (exit code `2`) and **HARD STOP** — NEVER mark `COMPLETED` and NEVER auto-advance to Gate 2.
4. Enforce per-ticket session lineage when `--ticket CR-xxx` is passed (parallel sessions across independent tickets are allowed; floating replacement sessions on the same ticket are blocked without `--supersede`).

## 3. Hard Stage-Gate Protocol (NON-NEGOTIABLE — HELIX Rhythm & Infrastructure > Prompt)

Any AI / IDE Agent operating under LUNA-HARNESS **MUST STRICTLY OBEY** this ordered gate sequence and **STOP at every `🛑 HITL`** with a concise evidence package (what was done, deterministic gate/test evidence, artifact path, and what decision is needed from Owner). **Never self-confirm, never skip gates, and never jump from Intake directly to Build.**

```
Gate 1: B0 Intake ──► 🛑 HITL ──► Gate 2: B0 Planning / Technical Design ──► 🛑 HITL
  ──► Gate 3: Adversarial Review & Bezos Door ──► 🛑 HITL (Type-1)
  ──► Gate 4: Decompose (PlanTask DAG) + Wave Build + B5.5 QA Breaker (SAST/Tests) ──► 🛑 HITL (per Wave)
  ──► Gate 5: Verify (Full Tests + Live E2E + Blind Review GO) & Doc-Sync ──► 🛑 HITL
```

1. **Gate 1 — B0 Intake (6 Dimensions) → `🛑 HITL`:**
   - Extract all 6 dimensions honestly and execute `python -m luna.cli evaluate .luna/bridge.json --session-id <sid> [--ticket CR-xxx]`.
   - If verdict is `WARN` or `FAIL` (< 3.50): **STOP** and ask clarifying questions until `PASS` (>= 3.50).
   - If verdict is `PASS` via `luna evaluate`: session stops at **`HITL_PENDING` (`SELF_EVALUATED`, exit code `2`)**. **HARD STOP** and wait for Owner confirmation (`approve` in chat or `luna approve <sid> --reason "..."`) before moving to Gate 2.
   - *Important:* An Intake `PASS` **ONLY** authorizes transitioning to **Gate 2 (Planning/Design)** — NEVER to Task Decomposition or Build/Code!
2. **Gate 2 — B0 Planning & Technical Design (`PlanningSpec`) → `🛑 HITL`:**
   - Produce a complete `PlanningSpec` covering: Architecture Overview, API/CLI Contracts, Data Model Changes, Edge Cases, Wave breakdown, and Definition of Done.
   - **Decompose After Design:** Do NOT run `luna task init` or edit source code until the Technical Design (`PlanningSpec`) is reviewed and approved by the Owner.
3. **Gate 3 — Adversarial Planning Review & Bezos Door HITL (`🛑 HARD STOP`):**
   - Run an independent adversarial critique identifying architectural risks, breaking changes, and unverified assumptions.
   - Classify the decision door:
     - **Type-1 One-Way Door** (schema changes, public API/CLI contracts, security boundaries, breaking defaults): **HARD STOP at `HITL_PENDING`**. Do NOT call `edit_file` / `write_file` on source code until the Owner/Lead explicitly replies `approve` (or edits the plan).
     - **Type-2 Two-Way Door** (isolated internal refactor with zero contract change): may proceed only after stating the plan clearly.
   - **CLI Privilege Rule (CR-002 / A-01):** AI Agents MUST NEVER self-approve Type-1 CRs (`luna cr approve`) or Type-1 sessions (`luna approve`). Type-1 approval requires a cryptographic Ed25519 signature via `ApprovalGuard` (passphrase typed on console or `--approval-token` presigned by the Owner via `luna approver presign`); MCP always denies Type-1 approvals (`ENTRY_POINT_FORBIDDEN`), and `--actor`/`--human-signoff` are self-declared audit fields only. Lowering a CR from Type-1 to Type-2 (`luna cr assess <id> --door type_2`) needs the approver's credential too (passphrase, or `--approval-token` from `luna approver presign classify <id>`); a CR cannot be created as Type-2, and MCP can never lower a door.
4. **Gate 4 — Wave-Based Build, Decompose & Adversarial Verification (`🛑 per Wave`):**
   - Initialize `PlanTask` DAG (`luna task init`) only on verified/approved sessions (infrastructure blocks `SELF_EVALUATED`, `HITL_PENDING`, `FAILED`, `CANCELLED`, `SUPERSEDED`).
   - Execute **one Wave at a time**.
   - **Anti-Green-Bar-Illusion Rule (Q-06):** Never write happy-path mock-only tests. Every Wave MUST include **Negative & Adversarial Tests** (path traversal, missing keys / fail-closed, secret redaction, invalid inputs, boundary/stagnation cases) AND run `luna break` (SAST) on modified Python files.
   - **Wave-level Doc-Sync check:** At the end of every Wave, run `python -m luna.cli docs check --json` (read-only) to catch drift early; full release-blocking Doc-Sync enforcement lives in **Gate 5** below.
   - **Zero-Silent-Skip & Escalation Rule (Q-09 / O-05):**
     - NEVER filter out or silently skip any test file when reporting verification results — always run the FULL test suite and report every pass, fail, or skip verbatim.
     - Every Gate report MUST include two explicit sections: **"Đã chạy thật"** and **"Bị chặn / Chưa chạy được"**.
     - If ANY live check, server startup, API call, or environment credential fails, is missing, or requires elevated execution/bypass: **STOP, report the exact error/cause transparently, and ask the Owner's permission before bypassing or deferring it.**
   - **Stop at the end of every Wave (`🛑 HITL`)** to let the Owner review `git diff` before committing or starting the next Wave.
5. **Gate 5 — Final Verification, Live E2E, Blind Adversarial Review & Doc-Sync (`🛑 HARD STOP before Release/Merge`):**
   - ALL **4** hard-gate checks below MUST PASS before finalizing release, merge, or tag. **NEVER skip, weaken, or self-waive any of them.**
   - **5.1 Full Test Suite & Static Checks (`Q-09` / `O-05`):**
     - Run the FULL test suite (zero filtering, zero silent skip) plus applicable static gates (`ruff`, `mypy`, complexity ratchet, `luna break`, `luna schema --check`) and record verbatim pass/fail/skip counts under **"Đã chạy thật"**.
   - **5.2 Live E2E via Real Processes — MANDATORY (`Q-06` / `V-05` / `O-05`):**
     - Unit tests calling Python functions in-process (`CliRunner`, mocks, direct imports) are **NEVER sufficient** to pass Gate 5.
     - MUST execute end-to-end flows by spawning **real OS processes** for every affected interface:
       - **CLI:** invoke the real CLI binary/entrypoint (`luna ...` / `python -m luna.cli ...`) in separate subprocesses verifying real exit codes, stdout/stderr, persistence, and cache invalidation across process boundaries.
       - **MCP `stdio`:** when MCP is touched/shipped, spawn real `luna mcp serve` over actual `stdio` transport and send real MCP/JSON-RPC requests (catches protocol framing, schema drift, and stdout pollution).
       - **IDE Hook:** when hooks/IDE assets are touched/shipped, pipe real hook JSON payloads into the actual hook process/script and verify payload schema validation, exit codes, and stdout/stderr contract.
       - **Live Service / Sandbox:** when HTTP/API/runtime code is touched, start the real process/container and exercise real endpoints (`luna test-live`).
     - If any required live process genuinely cannot run in the environment (e.g., missing IDE host or Docker daemon), **HARD STOP**, record the exact blocker under **"Bị chặn / Chưa chạy được"**, and require an explicit, scoped Owner waiver (never AI self-waiver, never for runnable interfaces such as CLI or MCP `stdio`) logged with blocker, scope, and Owner approval reference and reported transparently as `WAIVED` (not `PASS`).
   - **5.3 Independent Blind Adversarial Code Review — MANDATORY `GO` (`0 BLOCKER`) (`Q-05` / `Q-07` / `Q-09` / `Q-10`):**
     - MUST run an **independent, fresh-context** adversarial code review (separate subagent or distinct model/session with NO builder conversation history or self-justification) auditing the real `git diff`, modified files, hook/API schemas, cache invalidation / persistence transitions, concurrency, and edge cases against the approved spec.
     - Findings MUST be classified (`BLOCKER` / `HIGH` / `MEDIUM` / `LOW`) with an explicit verdict: **`GO`** (strictly **`0 BLOCKER`**) or **`NO-GO`**.
     - Any `BLOCKER` or `NO-GO` blocks release — remediate via Bounded Rework (`max_rework_rounds=2`) and re-run affected Full Test Suite & Static Checks (5.1), Live E2E (5.2), Blind Review (5.3), and Doc-Sync (5.4) until **`GO (0 BLOCKER)`**, or escalate to Owner `🛑 HITL`.
   - **5.4 Deterministic Doc-Sync & Release Evidence Package (`C-06` / `C-08` / `O-05`):**
     - Run `python -m luna.cli docs check --json` (read-only) and record the exact result in **"Đã chạy thật"**. If drift is reported on managed docs (`README.md`, `docs/ARCHITECTURE.md`, `docs/ROADMAP.md`, `docs/luna-manifest.json`), run `python -m luna.cli docs sync --write` and include the diff for Owner review. Governance/rule files (`AGENTS.md`, `GEMINI.md`, `SKILL.md`) are **read-only** for Doc-Sync and MUST NEVER be modified via `--write`.
     - Present the complete Gate 5 evidence package (**"Đã chạy thật"** + **"Bị chặn / Chưa chạy được"** + Live E2E real-process evidence + Blind Review `GO (0 BLOCKER)` report + Doc-Sync clean output) and **HARD STOP at `🛑 HITL`** for Owner release approval.

### Mid-Flight Scope Changes vs Rework vs Bug Tickets (Decision Matrix)
- **In-flight defect against approved spec (within `max_rework_rounds=2`):** use **Bounded Rework** inside the current Wave. If still failing after 2 rounds, stop at **HITL** (`A-06`).
- **Mid-flight scope/architecture change after sign-off:** raise a **Change Request (`luna cr create`)** — never silently fold scope creep into Build (`R-03`/`R-05`). If non-blocking, finish the current Wave cleanly first and apply the CR to the next Wave; if it invalidates the current Wave, `luna task block --ticket CR-xxx` and stop at `HITL_PENDING` (Type-1 CR).
- **Post-merge / escaped defect or pre-existing bug in an unrelated module:** finish the current Wave cleanly (keeping `git diff` focused) and log a **Bug Ticket (`luna bug create`)** for Triage; closing requires `--evidence` (`L-04`).

## 4. Multi-Agent Pipeline, Governance CLI & MCP Server
- Use `python -m luna.cli run "<requirement>"` to let `DeliveryManager` orchestrate Intake → Blind Review → Planning → Architecture Review with Bounded Rework & HITL checkpoints.
- Track tasks and tickets with machine-readable output: `luna task`, `luna cr`, `luna bug` (all support `--json`) and `luna show <session_id> [--debate] [--json]`.
- Connect IDE Agents directly over MCP `stdio` (requires `pip install "luna-harness[mcp]"`): `python -m luna.cli mcp serve --workspace .` (8 governance/verification tools, `workspace_root` confined, Type-1 CR approval blocked for AI).
