# 🏛️ LUNA-HARNESS — Tài Liệu Kiến Trúc Tổng Thể

> **Mã Kiến Trúc:** `LUNA-ARCH-V3` (Đồng bộ thực tế mã nguồn `v0.3.0`)  
> **Nguyên Tắc Cốt Lõi:** Hexagonal Architecture (Ports & Adapters) · Event-Driven · Computational Determinism · Fail-Closed Infrastructure

---

## 1. Bức Tranh Tổng Thể 4 Tầng (Thực Tế Mã Nguồn `v0.3.0`)

```
┌────────────────────────────────────────────────────────────────────────┐
│              TẦNG 1: CONTROL PLANE (Đã nối Pipeline & MCP)             │
│  • DeliveryManager: B0 Intake <-> Blind Review <-> B0 Planning <->     │
│    Architecture Review + Dependency Audit + Bezos Door (Type-1/Type-2) │
│  • CR/Bug Ticket Lifecycle (`luna/core/tickets.py`, `.luna/tickets/`)  │
│  • PlanTask Execution Tracker (`luna/core/tasks.py`, DAG + --evidence) │
│  • Bounded Rework & Circuit Breaker (`luna/core/rework.py`, max=2)     │
│  • Typed Event Bus (`luna/core/events.py`, bounded history, fault-iso) │
│  • Atomic Persistence (`filelock` + `os.replace`, chống traversal)     │
│  • Adapters: Typer CLI (`--json` + Rich) & MCP Server (`stdio`, 8 tool)│
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│           TẦNG 2: LLM GATEWAY, DLP & TELEMETRY (Đang hoạt động)        │
│  • BaseLLMProvider + ModelTierRegistry (`paid` / `free` Gemini 4)      │
│  • GeminiProvider: header `x-goog-api-key`, retry 5xx + 429 có trần,   │
│    loop-safe AsyncClient pool, `usageMetadata` -> TELEMETRY_RECORDED   │
│  • OpenAICompatibleProvider (vLLM / Ollama / DeepSeek on-premise)      │
│  • AntigravityNativeProvider (fail-closed mặc định; `--offline-demo`)  │
│  • ZeroTrustDLP (sanitize prompt, system prompt, HTTP error, logs,     │
│    Luhn check thẻ tín dụng)                                            │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│     TẦNG 3: EXECUTION & VERIFICATION SANDBOX (CLI độc lập + Session)   │
│  • WatchdogTimer (`luna/core/watchdog.py`): fail-closed timeout <= 0,  │
│    ngắt async coroutine & `process.kill()` hàm sync trong subprocess   │
│  • BaseSandboxRuntime (`luna/execution/lifecycle/runtime.py`):         │
│      - HardenedLocalRuntime (env allowlist lọc secret + kill tree)     │
│      - DockerSandboxRuntime (`--read-only`, `--cap-drop=ALL`,          │
│        `network_mode="bridge"` mặc định / tùy chọn `none`,             │
│        fail-closed khi chưa bật Docker daemon)                         │
│  • SAST Single Source of Truth (`SASTScanner.calculate_robustness_score`)│
│  • Deterministic Probes: BusinessQAAgent + RedTeamHackerAgent +        │
│    LiveHTTPDispatcher (tách lỗi 500 vs lỗi mạng, bỏ phạt kép)          │
│  • Cryptographic Test Guard (`luna verify-tests snapshot | verify`)    │
│  • Gắn bằng chứng `--session-id` vào `.luna/sessions/<id>.json`        │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│   TẦNG 4: CAPABILITY REGISTRY & FLYWHEEL (CLI độc lập / Đóng băng)     │
│  • Capability Harvester & Audit: lọc license permissive (chặn UNKNOWN),│
│    `max_age_days`, `SecurityScanner` dùng chung luật `SASTScanner`     │
│  • Private Vetted Registry (SHA-256 tamper check, chống path traversal │
│    `validate_capability_id`, ghi nguyên tử, `luna register-capability`)│
│  • Golden Data Flywheel & LoRA: ❄️ TẠM ĐÓNG BĂNG (Experimental) để     │
│    tránh Model Collapse cho tới khi đủ dữ liệu có bằng chứng thực thi  │
└────────────────────────────────────────────────────────────────────────┘
```

> **Ghi chú minh bạch về các pha chưa xây trong `v0.3.0`:**
> Các pha `b3_design`, `b5_build` (Builder Agent sinh code tự động), `b6_verify`, `b7_release` hiện mới là trạng thái enum định hướng trong `PhaseName`. Định vị `v0.3.0` tập trung làm **lớp Governance + Verification + Bounded Rework + Ticket/Task Control Plane** cắm vào Antigravity / Claude Code / Cursor / AWS AI-DLC qua CLI (`--json`) và MCP (`stdio`).

---

## 2. Các Thành Phần Trọng Yếu

### 2.1. Typed Event Bus (`luna/core/events.py`)
Mọi hành động trong Harness đều phát sự kiện kiểu mạnh (Pydantic models) với bộ nhớ đệm có trần (`max_history=1000`) và cô lập lỗi subscriber:
- `BaseEvent` với các `EventType`: `TASK_STARTED`, `PHASE_STARTED`, `PHASE_COMPLETED`, `TASK_COMPLETED`, `TASK_FAILED`, `TASK_TRACKER_UPDATED`, `TICKET_CREATED`, `TICKET_TRANSITIONED`, `MCP_TOOL_INVOKED` (đã lọc DLP)
- `GateEvaluatedEvent` (`GATE_EVALUATED`: tên gate, điểm tất định, ngưỡng, bằng chứng, cảnh báo `Q-05` nếu trùng model)
- `HITLRequestedEvent` & `HITLResolvedEvent` (`HITL_REQUESTED` / `HITL_RESOLVED`: `approve` / `edit` / `feedback` / `reject`)
- `TelemetryRecordedEvent` (`TELEMETRY_RECORDED`: `provider`, `model`, `prompt_tokens`, `output_tokens`, `thought_tokens`, `total_tokens`, `estimated_cost_usd`, `latency_ms`)

### 2.2. Hard Fail-Closed Watchdog (`luna/core/watchdog.py`)
- Từ chối cấu hình `timeout <= 0` ở production (`ValueError`), chỉ cho phép tắt khi có cờ tường minh `allow_disable=True` trong unit test.
- `run_with_timeout()` ngắt coroutine treo qua `asyncio.wait_for`.
- `run_sync_in_subprocess()` chạy hàm đồng bộ/CPU-bound (như `ErgonomicFuzzer`) trong subprocess cô lập (`spawn` tương thích Windows) và thực thi `process.kill()` khi quá giờ.

### 2.3. Universal LLM Gateway & Gemini 4 Tiering (`luna/adapters/llm/`)
- Hỗ trợ 2 profile: `LUNA_TIER_PROFILE=paid` (`hydrogen` → `neon` → `argon` → `carbon`) và `LUNA_TIER_PROFILE=free` (`gemini-4-hydrogen`).
- Tự động phát hiện và ghi cảnh báo `Q-05` (self-preference bias) vào Gate khi Producer và Reviewer dùng chung model.
- Tương lai chuyển sang server nội bộ (vLLM / Ollama on-premise) chỉ bằng đổi biến môi trường sang `OpenAICompatibleProvider` mà không sửa code nghiệp vụ.


### 2.4. Sự Thật Mã Nguồn Đồng Bộ Tự Động (Doc-Sync)
- **Phiên bản:**
<!-- LUNA:SYNC:START id=version -->
`v0.3.0`
<!-- LUNA:SYNC:END id=version -->
- **Danh sách `EventType` (`luna/core/events.py`):**
<!-- LUNA:SYNC:START id=event-types -->
`approval_denied`, `gate_evaluated`, `hitl_requested`, `hitl_resolved`, `kb_drift_detected`, `kb_proposal_created`, `kb_query_failed`, `kb_unit_upserted`, `mcp_tool_invoked`, `phase_completed`, `phase_started`, `session_state_changed`, `task_completed`, `task_failed`, `task_started`, `task_tracker_updated`, `telemetry_recorded`, `ticket_created`, `ticket_transitioned`
<!-- LUNA:SYNC:END id=event-types -->
- **Modules (`luna/`):**
<!-- LUNA:SYNC:START id=modules -->
`luna/adapters`, `luna/agents`, `luna/application`, `luna/capability`, `luna/core`, `luna/execution`, `luna/flywheel`, `luna/phases`
<!-- LUNA:SYNC:END id=modules -->

### 2.5. Ranh Giới Của Phần Tất Định (Nói Đúng Hiện Trạng)
- **B0 Intake:** LLM tạo điểm thô cho từng chiều cùng `captured` và `gaps`. Python (`_compute_deterministic_gate` trong `luna/phases/b0_intake/analyzer.py`) cap điểm khai khống, nhân trọng số của 6 chiều và suy ra verdict `PASS / WARN / FAIL`. LLM không tính điểm tổng và không quyết verdict.
- **Sandbox:** `HardenedLocalRuntime` cô lập mức tiến trình: lọc biến môi trường theo allowlist và kill tree; không giới hạn filesystem và mạng. `DockerSandboxRuntime` chưa được kiểm chứng chạy thật (xem `DOCKER-LIVE-01` ở Backlog).
- **`luna break`:** bộ 11 rule so khớp mẫu (regex và duyệt AST) lấy từ `SASTScanner.RULE_CATALOG`; không phải trình phân tích luồng dữ liệu.
