# 🌙 LUNA-HARNESS (`v0.3.0`)
> **Lukas Native AI Harness** — Lớp Điều Phối & Kiểm Soát Chất Lượng Tất Định (*Headless Deterministic Governance, Verification & Bounded Rework Control Plane*) cho quy trình phát triển phần mềm AI-Native.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Architecture: Hexagonal + Event-Driven](https://img.shields.io/badge/Architecture-Hexagonal%20%7C%20Event--Driven-purple.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)]()

---

## 🌟 5 Nguyên Tắc Bất Biến (Architectural Invariants)

1. **Tính Toán Tất Định (Computational Scaffold):** Ở B0 Intake, LLM tạo điểm thô cho từng chiều (kèm `captured` và `gaps`); Python cap điểm khai khống, nhân trọng số và suy ra verdict `PASS / WARN / FAIL`. Toàn bộ phép tính trọng số Quality Gate, ngưỡng `PASS / WARN / FAIL`, chống sửa test và phát hiện slopsquatting đều do code Python thuần thực thi.
2. **Hạ Tầng Cưỡng Chế > Prompt:** `WatchdogTimer` fail-closed (từ chối `timeout <= 0`, ngắt coroutine và `process.kill()` hàm đồng bộ bị treo), `ReworkCircuitBreaker` (`max_rework_rounds=2` + phát hiện đình trệ), `ZeroTrustDLP`, và `BaseSandboxRuntime` lọc sạch secret môi trường.
3. **Ports & Adapters (Hexagonal):** `luna/core` và `luna/phases` hoàn toàn Headless, giao tiếp qua `EventBus` (`GateEvaluatedEvent`, `HITLRequestedEvent`, `HITLResolvedEvent`, `TelemetryRecordedEvent`, và `BaseEvent` cho `TASK_TRACKER_UPDATED`, `TICKET_CREATED`, `TICKET_TRANSITIONED`, `MCP_TOOL_INVOKED`).
4. **Model Sovereignty:** Mọi lời gọi model đi qua `BaseLLMProvider` (`GeminiProvider` Gemini 4 với header `x-goog-api-key` + `OpenAICompatibleProvider` cho vLLM/Ollama/DeepSeek + `AntigravityNativeProvider` fail-closed).
5. **Pain-Driven Development:** Mọi tính năng đều bám sát danh mục thực nghiệm [90 Nỗi Đau AI](docs/danh-muc-noi-dau-ai.html).

---

## 🗣️ Quy Ước Ngôn Ngữ

- **Tiếng Việt:** mọi thông điệp hiển thị cho người dùng, kể cả lỗi (đầu ra của `luna ...` trên terminal).
- **Tiếng Anh:** log, thông điệp exception, mã lỗi (ví dụ `HUMAN_APPROVAL_REQUIRED`) và khoá JSON. Script, CI và agent xử lý theo mã và khoá, không theo câu chữ.
- Câu tiếng Việt trên terminal được dựng từ mã lỗi và `details` (`luna/adapters/cli/messages.py`). Lỗi chưa có câu riêng in một câu dẫn tiếng Việt theo mã, rồi `Chi tiết:` kèm thông điệp tiếng Anh của exception.

---

## 🧭 Trạng Thái Thực Tế (`v0.3.0`) — Minh Bạch Mã Nguồn vs Lộ Trình

| Nhóm Năng Lực | Trạng Thái Thực Tế | Ghi Chú |
|---|---|---|
| **B0 Intake (6 chiều) → Blind Review → B0 Planning → Architecture Review → Bezos Door HITL** | ✅ **Đã nối trong `DeliveryManager`** | Có Bounded Rework (`max_rework_rounds=2`), Reflexion, Circuit Breaker, HITL checkpoint pause/resume (`approve`/`feedback`/`reject`/`resume`), exit code CI (`0/1/2`). |
| **CR/Bug Ticket Lifecycle (`luna cr`, `luna bug`) & `PlanTask` Execution Tracker (`luna task`)** | ✅ **Hoạt động (`v0.3.0`)** | Lưu `.luna/tickets/` + `task_executions` trong session (ghi nguyên tử `filelock`), cưỡng chế cứng DAG + `--evidence` (`Q-06`/`Q-09`/`L-04`), hỗ trợ `--json` (`T-05`) và hiển thị trong `luna show`. |
| **MCP Server Wrapper (`luna mcp serve`)** | ✅ **Hoạt động (`v0.3.0`, extra `[mcp]`)** | Giao thức `stdio` local qua SDK `mcp` (`FastMCP`), 8 tool Governance/Verification tối giản (`T-01`), khóa cứng `workspace_root` (`T-03`), chặn AI tự duyệt Type-1 CR (`A-01`), zero stdout pollution. |
| **SAST Security Gate (`luna break`), Test Integrity (`luna verify-tests`), Live QA & Red Team (`luna test-live`)** | ✅ **CLI độc lập + gắn `--session-id`** | `luna break` là bộ 11 rule so khớp mẫu (regex và duyệt AST, lấy từ `SASTScanner.RULE_CATALOG`), không phải trình phân tích luồng dữ liệu. Mã chạy thật qua `HardenedLocalRuntime` (cô lập mức tiến trình: lọc biến môi trường theo allowlist và kill tree; không giới hạn filesystem và mạng) hoặc `DockerSandboxRuntime` (fail-closed khi chưa bật Docker daemon; chưa được kiểm chứng chạy thật). |
| **Capability Registry & Session Ops (`luna harvest`, `audit-code`, `register-capability`, `registry-list`, `sessions --delete`)** | ✅ **CLI độc lập (`v0.3.0`)** | `register-capability` bắt buộc `LicenseAuditor` + `SecurityScanner` + chống path traversal `capability_id`; `sessions --delete` chặn xóa phiên `HITL_PENDING` / còn CR-BUG mở khi thiếu `--force`. |
| **Golden Data Flywheel & LoRA Fine-Tuning (`harvest-golden`, `export-dataset`, `benchmark`)** | ❄️ **Tạm đóng băng (Experimental)** | Tránh Model Collapse cho tới khi đủ phiên chạy thật có bằng chứng thực thi (`breaker_report`/`live_execution_report`). |
| **Benchmark ngoài repo (P0 A/B), `TaskProfileRouter` auto-wiring, chạy song song QA/RedTeam/SAST, `b5_build` Agent** | 🚧 **Backlog `v0.3.1 / v0.4`** | Chưa nằm trong pipeline hiện tại (xem [docs/ROADMAP.md](docs/ROADMAP.md)). |

Mỗi lỗi miền có một mã ổn định để script, CI và agent xử lý theo mã: xem [docs/ERRORS.md](docs/ERRORS.md).

### 🔏 Cơ chế duyệt Type-1 và giới hạn của nó

Mọi yêu cầu duyệt Type-1 (`luna approve`, `luna cr approve`, vòng `luna run -i`) đi qua **Approval_Guard**, và guard chỉ kiểm chữ ký qua **Approver_Port**. Adapter mặc định là **Signing_Key_Approver**: người duyệt tạo khoá Ed25519 bằng `luna approver keygen` (khoá bí mật được bọc bằng passphrase, scrypt + AES-256-GCM, lưu ở `~/.luna/keys/`), đăng ký khoá công khai vào `luna-approvers.json` bằng `luna approver register` và commit tệp đó. Lúc duyệt, Luna in id, tóm tắt và hash nội dung, rồi hỏi passphrase trên console (`CONIN$` hoặc `/dev/tty`, không đọc stdin, timeout 120 giây). Chữ ký gắn với id, hash nội dung và hạn hiệu lực của đúng đối tượng đó. Ở shell không tương tác (CI), người duyệt ký sẵn một **Presigned_Approval_Token** bằng `luna approver presign <cr|session> <id>` rồi truyền qua `--approval-token` hoặc `LUNA_APPROVAL_TOKEN`. MCP không bao giờ duyệt được Type-1. Baseline của `luna verify-tests` được ký bằng cùng cơ chế. Audit ghi `unknown`/`unverified` khi không có chữ ký kiểm đúng; `--actor` và `--human-signoff` chỉ là trường tự khai.

Giới hạn đã biết của cơ chế này (mô hình đe dọa: agent chạy dưới **cùng một tài khoản hệ điều hành** với người duyệt):

1. **Thay khoá không bị ngăn trước, chỉ được phát hiện sau.** Agent sửa được `luna-approvers.json` để đăng ký khoá của chính nó rồi tự ký. Việc thay khoá lộ ra qua Key_Fingerprint ghi trong Audit_Trail, qua fingerprint ghim ở môi trường CI (`LUNA_APPROVER_KEY_FINGERPRINT`, nằm ngoài repo) và qua `git diff` của tệp đã commit.
2. **Lời nhắc passphrase đọc từ console không chứng minh có người.** Một tiến trình gắn cùng console bơm được phím vào bộ đệm nhập. Rào chắn thật là việc agent không biết passphrase.
3. **Tệp khoá đã mã hoá nằm trong tầm đọc của agent.** Passphrase yếu có thể bị dò ngoại tuyến (mỗi lần thử tốn khoảng 0,25 giây và 128 MiB với scrypt `n=2^17`), nên passphrase phải dài (tối thiểu 12 ký tự) và không dùng lại.

---

## 🚀 Cài Đặt & Sử Dụng Nhanh

```bash
# 1. Cài đặt môi trường (Python >= 3.11)
pip install -e ".[dev]"
cp .env.example .env
# Điền GEMINI_API_KEY vào file .env (tuyệt đối không commit .env)

# 2. Kiểm toán môi trường thực tế
python -m luna.cli doctor

# 3. Chạy điều phối Intake -> Blind Review -> Planning -> HITL
python -m luna.cli run "Xây dựng cổng thanh toán VietQR có webhook HMAC-SHA256" --interactive
# Hoặc chạy mô phỏng offline không cần API key (gắn nhãn synthetic):
python -m luna.cli run "Demo VietQR" --offline-demo --session-id demo-01
python -m luna.cli show demo-01 --debate
python -m luna.cli approve demo-01 --reason "Lead phê duyệt Type-1 Door" --offline-demo

# 4. Theo dõi PlanTask, Change Request & Bug Ticket (có `--json` cho CI/Agent)
python -m luna.cli task init demo-01 --json
python -m luna.cli task done demo-01 TASK-01 --evidence "pytest: 100% passed" --json
python -m luna.cli cr create --title "Thêm OAuth2" --desc "Đổi xác thực" --session-id demo-01 --json
python -m luna.cli bug create --title "Lỗi 500" --desc "Payload rỗng" --severity HIGH --json

# 5. Cắm vào IDE Agent qua MCP Server (stdio local — cài `pip install -e ".[mcp]"`)
python -m luna.cli mcp serve --workspace .

# 6. Kiểm toán an ninh & xác minh thực thi
python -m luna.cli break path/to/service.py --session-id demo-01
python -m luna.cli test-live examples/vietqr_service.py --sandbox local --session-id demo-01
python -m luna.cli verify-tests snapshot tests --session-id demo-01
python -m luna.cli verify-tests verify tests --session-id demo-01
```

`luna test-live` chạy dịch vụ cần kiểm bằng chính Python của Luna: tệp `.py` chạy trực tiếp, đích dạng `main:app` chạy qua `python -m uvicorn`. Vì vậy dịch vụ đó và các thư viện của nó (ví dụ `fastapi`) phải được cài cùng môi trường với Luna. Luna chỉ mang sẵn `uvicorn`.

---

## 🧪 Kiểm Thử & Chất Lượng Kỹ Thuật

```bash
python -m ruff check luna tests
python -m pytest --cov=luna
```


---

## 📄 Thông Số Đồng Bộ Tự Động (Doc-Sync)

- **Phiên bản hiện tại:**
<!-- LUNA:SYNC:START id=version -->
`v0.3.0`
<!-- LUNA:SYNC:END id=version -->
- **MCP Tools (`luna mcp serve`):**
<!-- LUNA:SYNC:START id=mcp-tools -->
8 tools: `luna_evaluate_intake`, `luna_kb_search`, `luna_list_sessions`, `luna_sast_scan`, `luna_session_status`, `luna_task_update`, `luna_ticket_manage`, `luna_verify_tests`
<!-- LUNA:SYNC:END id=mcp-tools -->
- **Modules (`luna/`):**
<!-- LUNA:SYNC:START id=modules -->
`luna/adapters`, `luna/agents`, `luna/application`, `luna/capability`, `luna/core`, `luna/execution`, `luna/flywheel`, `luna/phases`
<!-- LUNA:SYNC:END id=modules -->
