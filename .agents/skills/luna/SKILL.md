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

## 3. Multi-Agent Pipeline & B0 Planning Orchestration
- Use `python -m luna.cli run "<requirement>"` to let the `DeliveryManager` coordinate:
  - `IntakeAgent`: 6-dimension discovery and gap analysis.
  - `ReviewerAgent`: Independent QA audit on intake (running in an isolated thread/context).
  - `PlanningAgent`: Technical blueprint, Clean Architecture, API contracts, database models, WBS tasks.
  - `PlanningReviewerAgent`: Independent adversarial architecture audit (gate check before build).
- View stored sessions and audit traces: `python -m luna.cli sessions` or `python -m luna.cli show <session_id>`.
