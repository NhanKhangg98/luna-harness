# 🌙 AGENTS.md — Hướng Dẫn Dành Cho AI Khi Phát Triển LUNA-HARNESS

> **Dự Án:** `luna-harness` (Lukas Native AI Harness)  
> **Tác Giả & Owner:** Lukas  
> **Sứ Mệnh:** Nền tảng điều phối và kiểm soát AI-Native phân phối phần mềm an toàn, tin cậy cho Doanh nghiệp (SaaS cho SMB + On-Premise cho Enterprise + Dịch vụ Tư Vấn).

---

## 1. Nguồn Chân Lý & Triết Lý Bất Biến (Architectural Invariants)

Bất kỳ AI nào làm việc trong repo này BẮT BUỘC phải tuân thủ 5 nguyên tắc sau:

1. **Kiểm Soát Bằng Tính Toán Tất Định (Computational Scaffold):**
   - Không bao giờ để LLM tự tính nhẩm điểm số Quality Gate (tránh ảo giác và gian lận).
   - LLM chỉ sinh trích xuất thông tin; **toàn bộ phép tính trọng số, ngưỡng PASS/WARN/FAIL đều do code Python thuần thực thi**.
   - Hiện trạng: ở B0 Intake, LLM tạo điểm thô cho từng chiều; Python cap điểm, nhân trọng số và suy ra verdict (`luna/phases/b0_intake/analyzer.py`).
2. **Hạ Tầng Cưỡng Chế, Không Phải Prompt (Infrastructure > Prompt):**
   - Mọi tiến trình chạy ngầm, gọi tool, gọi subagent đều PHẢI bọc trong `WatchdogTimer` (mặc định 300s) để triệt tiêu deadlock treo máy.
   - Không dùng prompt để "khuyên" agent dừng lại; dùng hạ tầng ngắt process (Kill Switch).
3. **Kiến Trúc Ports & Adapters (Hexagonal Architecture):**
   - Tầng `luna/core` và `luna/phases` phải luôn **Headless** (không phụ thuộc vào bất kỳ thư viện UI nào).
   - Giao tiếp ra ngoài hoàn toàn thông qua `EventBus` (`Typed Event Stream`).
   - Tương tác terminal nằm riêng ở `luna/adapters/cli/console.py`; tương tác Web/Slack sau này chỉ là adapter mới cắm vào.
4. **Universal Model Abstraction & Model Sovereignty:**
   - Không bao giờ `import openai` hay `import google` trực tiếp vào code nghiệp vụ.
   - Toàn bộ gọi model phải qua `BaseLLMProvider`. Hiện tại dùng `GeminiProvider`; tương lai trỏ về server nội bộ (vLLM on-premise) chỉ bằng cách đổi endpoint URL.
5. **Pain-Driven Development (Bản 90 Nỗi Đau):**
   - Đọc tệp `docs/danh-muc-noi-dau-ai.html` trước khi thiết kế bất kỳ tính năng nào. Mọi tính năng mới sinh ra phải giải quyết một mã nỗi đau cụ thể (ví dụ: `Q-04`, `A-06`, `S-04`, `C-04`).

### Quy Ước Ngôn Ngữ

- **Tiếng Việt:** mọi thông điệp hiển thị cho người dùng (đầu ra của `luna ...` trên terminal, kể cả lỗi).
- **Tiếng Anh:** log, thông điệp exception, mã lỗi và khoá JSON. Không viết tiếng Việt vào `raise` hay lời gọi logger; câu tiếng Việt trên terminal được dựng từ mã lỗi và `details` ở `luna/adapters/cli/messages.py`.
- `tests/test_cli_output_conventions.py` kiểm quy ước này; thêm chuỗi hiển thị hoặc lỗi mới thì chạy test đó.

### Cổng Chốt Phát Hành (Gate 5 — Verify & Doc-Sync)

Trước khi chốt release, merge, hoặc tag phiên bản, bắt buộc vượt đủ 4 điều kiện chặn cứng tại mục Gate 5 của [.agents/skills/luna/SKILL.md](./.agents/skills/luna/SKILL.md) (thiếu bất kỳ điều kiện nào là **NO-GO**):
1. **Full Test Suite & Static Checks (`Zero-Silent-Skip`):** chạy toàn bộ test suite cùng kiểm tra tĩnh (`ruff`, `mypy`, `luna break`, `luna schema --check` khi phù hợp), báo cáo nguyên văn số pass/fail/skip (`Q-09`, `O-05`).
2. **Live E2E bằng tiến trình thật:** bắt buộc chạy luồng đầu-cuối qua tiến trình hệ điều hành thật cho từng giao diện bị ảnh hưởng (CLI thật, MCP `stdio` thật, Hook thật, hoặc service/sandbox thật) — **không chấp nhận** chỉ dừng ở unit test gọi hàm Python trong process (`Q-06`, `V-05`, `O-05`).
3. **Blind Adversarial Code Review độc lập đạt `GO` (`0 BLOCKER`):** reviewer có context sạch (không mang lịch sử hay lập luận của builder) kiểm toán `git diff` thật, schema hook/API và cache invalidation đối chiếu spec gốc; mọi `BLOCKER` chặn release (`Q-05`, `Q-07`, `Q-09`, `Q-10`).
4. **Doc-Sync sạch & dừng `🛑 HITL`:** `luna docs check --json` trả `clean` (`C-06`, `C-08`) và dừng chờ Owner phê duyệt phát hành.

---

## 2. Cấu Trúc Mã Nguồn

```
luna-harness/
├── docs/                      # Tri thức kiến trúc, roadmap và 90 nỗi đau
│   ├── ARCHITECTURE.md        # Thiết kế 4 tầng chi tiết (v0.5.0)
│   ├── ROADMAP.md             # Lộ trình chiến lược (6 giai đoạn)
│   └── danh-muc-noi-dau-ai.html # Khảo sát thực nghiệm 90 nỗi đau
├── luna/
│   ├── core/                  # Lõi Headless: Events, State, Persistence, Watchdog, Rework, Tickets, Tasks, Security
│   ├── adapters/              # Cổng ngoại vi: LLM (`llm/`), CLI Console (`cli/`), MCP Server (`mcp/`)
│   ├── agents/                # Điều phối & phản biện: DeliveryManager, Intake/Planning/Reviewer/QA/RedTeam/Breaker
│   ├── phases/                # Các pha SDLC đã triển khai: `b0_intake/`, `b0_planning/`, `b5_breaker/`
│   ├── capability/            # Harvester, LicenseAuditor, SecurityScanner, Private Registry & Router
│   ├── execution/             # Sandbox Runtime (HardenedLocal / Docker), OpenAPI Scanner & Live HTTP Dispatcher
│   ├── flywheel/              # Golden Data Harvester, Exporter & Benchmark (tạm đóng băng LoRA)
│   └── cli.py                 # Typer CLI entrypoint (`luna run`, `evaluate`, `task`, `cr`, `bug`, `mcp`, `break`...)
└── tests/                     # Bộ kiểm thử tự động (Pytest)
```

---

## 3. Trạng Thái Hiện Tại & Định Hướng (Cập Nhật v0.5.0)

- **Định vị (Option C → B):** Lớp **Headless Deterministic Governance + Verification + Bounded Rework Control Plane** cắm vào Antigravity / Claude Code / AWS AI-DLC.
- [x] **Wave 1 (`b1119ad` — Security & Fail-Closed):** Hard Stage-Gate + Zero-Silent-Skip trong `.agents/skills/luna/SKILL.md`, Gemini header `x-goog-api-key` + DLP (system prompt, URL error, Luhn), chặn path traversal `session_id`, fail-closed `AntigravityNativeProvider`, dọn 3 repo 404 & `datasets/golden/*`, fix loopback `trust_env=False`.
- [x] **Wave 2 (`2af4511` — Strict Gate, Gemini 4 Tiering & Sandbox Port):** Intake Gate 6 chiều nghiêm ngặt (C3), Gemini 4 Elemental Tiers (`paid`/`free` profile + `thinkingConfig` + retry `5xx`), `BaseSandboxRuntime` (`HardenedLocalRuntime` + `DockerSandboxRuntime` fail-closed).
- [x] **Wave 3 (`8dbc1e9` — Bounded Rework, HITL Resume & CLI DX):** `luna/core/rework.py` (`max_rework_rounds=2`, Reflexion, Circuit Breaker), Blind Review đối chiếu `raw_requirement` gốc, chặn Slopsquatting tại Planning, `luna approve/feedback/reject/resume`, `show --debate`, `run -i`, `doctor` kiểm tra thật, exit codes CI (`0/1/2`).
- [x] **Wave 4 (`7d4085d` + `488a24f` + `646542b`):** Gia cố Watchdog subprocess kill, thống nhất SAST, `verify-tests`, telemetry + retry 429 cho Gemini & OpenAI-compatible, PEP 517 packaging.
- [x] **Wave 5 (`v0.3.0` — CR/Bug Tickets, PlanTask Tracker, M-06 & MCP Server):** `luna/core/tickets.py` (`.luna/tickets/`), `luna/core/tasks.py` (DAG + `--evidence` hard gate), `atomic_write_text` (`filelock`), `luna cr/bug/task` (`--json` + `luna show`), `luna sessions --delete`, `luna register-capability` (bắt buộc audit + chống traversal), và `luna mcp serve` (`stdio`, 8 tools, khóa `workspace_root`, cấm AI tự duyệt Type-1 CR).
- [x] **Remediation Đợt A–D (`v0.4.0`, 2026-12-07):** cổng duyệt Type-1 bằng chữ ký người duyệt (Approval_Guard, Approver_Port, `luna approver`), Baseline test có chữ ký, DLP ở ranh giới vào, chống ghi đè phiên (`revision`), Event_Log đầy đủ; CI, mypy, ratchet độ phức tạp, property test; `luna/core/ports/llm.py`, `LunaSettings`, `luna/application/`, Session_State có kiểu và migration, mã lỗi ổn định (`docs/ERRORS.md`); `luna init`, `luna schema` + `schemas/`, `ide-assets/`. Chi tiết: `docs/REMEDIATION-REVIEW.md`, spec ở `docs/remediation/`.
- [x] **Phân loại Type-1/Type-2 (`v0.5.0`, 2026-12-09):** hạ CR từ Type-1 xuống Type-2 cần chữ ký người duyệt (mục đích chữ ký `classify`; MCP không bao giờ hạ được; CR gắn phiên Type-1 không hạ được); kế hoạch là Type-1 theo tín hiệu tất định ở `luna/phases/b0_planning/door_signals.py` (chỉ nâng, không hạ). Cộng các sửa nhỏ của backlog: nhãn tin cậy ở Revisit Alert, `PRIVATE_KEY` của DLP tuyến tính, KB chỉ ghi `human_approved` khi duyệt có chữ ký. Xem `CHANGELOG.md`, `docs/remediation/backlog.md`.
- [ ] **Tạm đóng băng (Experimental):** Golden Data Flywheel & LoRA fine-tuning (tránh Model Collapse cho đến khi đủ phiên có bằng chứng thực thi thật).
- [ ] **Backlog sau `v0.4.0`:** Benchmark thực thi ngoài repo (P0 A/B), `TaskProfileRouter` auto-wiring, chạy song song QA/RedTeam/SAST, MCP HTTP/SSE, và xác minh thực tế `DOCKER-LIVE-01` & `GEMINI4-PAID-LIVE-01`.
