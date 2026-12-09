# 🌙 LUNA-HARNESS (`v0.5.0`)
> **Lukas Native AI Harness** — Lớp Điều Phối & Kiểm Soát Chất Lượng Tất Định (*Headless Deterministic Governance, Verification & Bounded Rework Control Plane*) cho quy trình phát triển phần mềm AI-Native.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Architecture: Hexagonal + Event-Driven](https://img.shields.io/badge/Architecture-Hexagonal%20%7C%20Event--Driven-purple.svg)]()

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

## 🧭 Trạng Thái Thực Tế (`v0.5.0`) — Minh Bạch Mã Nguồn vs Lộ Trình

| Nhóm Năng Lực | Trạng Thái Thực Tế | Ghi Chú |
|---|---|---|
| **B0 Intake (6 chiều) → Blind Review → B0 Planning → Architecture Review → Bezos Door HITL** | ✅ **Đã nối trong `DeliveryManager`** | Có Bounded Rework (`max_rework_rounds=2`), Reflexion, Circuit Breaker, HITL checkpoint pause/resume (`approve`/`feedback`/`reject`/`resume`), exit code CI (`0/1/2`). |
| **CR/Bug Ticket Lifecycle (`luna cr`, `luna bug`) & `PlanTask` Execution Tracker (`luna task`)** | ✅ **Hoạt động (`v0.3.0`)** | Lưu `.luna/tickets/` + `task_executions` trong session (ghi nguyên tử `filelock`), cưỡng chế cứng DAG + `--evidence` (`Q-06`/`Q-09`/`L-04`), hỗ trợ `--json` (`T-05`) và hiển thị trong `luna show`. |
| **MCP Server Wrapper (`luna mcp serve`)** | ✅ **Hoạt động (`v0.3.0`, extra `[mcp]`)** | Giao thức `stdio` local qua SDK `mcp` (`FastMCP`), 8 tool Governance/Verification tối giản (`T-01`), khóa cứng `workspace_root` (`T-03`), chặn AI tự duyệt Type-1 CR (`A-01`), zero stdout pollution. |
| **SAST Security Gate (`luna break`), Test Integrity (`luna verify-tests`), Live QA & Red Team (`luna test-live`)** | ✅ **CLI độc lập + gắn `--session-id`** | `luna break` là bộ 11 rule so khớp mẫu (regex và duyệt AST, lấy từ `SASTScanner.RULE_CATALOG`), không phải trình phân tích luồng dữ liệu. Mã chạy thật qua `HardenedLocalRuntime` (cô lập mức tiến trình: lọc biến môi trường theo allowlist và kill tree; không giới hạn filesystem và mạng) hoặc `DockerSandboxRuntime` (fail-closed khi chưa bật Docker daemon; chưa được kiểm chứng chạy thật). |
| **Capability Registry & Session Ops (`luna harvest`, `audit-code`, `register-capability`, `registry-list`, `sessions --delete`)** | ✅ **CLI độc lập (`v0.3.0`)** | `register-capability` bắt buộc `LicenseAuditor` + `SecurityScanner` + chống path traversal `capability_id`; `sessions --delete` chặn xóa phiên `HITL_PENDING` / còn CR-BUG mở khi thiếu `--force`. |
| **Golden Data Flywheel & LoRA Fine-Tuning (`harvest-golden`, `export-dataset`, `benchmark`)** | ❄️ **Tạm đóng băng (Experimental)** | Tránh Model Collapse cho tới khi đủ phiên chạy thật có bằng chứng thực thi (`breaker_report`/`live_execution_report`). |
| **Benchmark ngoài repo (P0 A/B), `TaskProfileRouter` auto-wiring, chạy song song QA/RedTeam/SAST, `b5_build` Agent** | 🚧 **Backlog `v0.3.1 / v0.4`** | Chưa nằm trong pipeline hiện tại (xem [docs/ROADMAP.md](docs/ROADMAP.md)). |

Mỗi lỗi miền có một mã ổn định để script, CI và agent xử lý theo mã: xem [docs/ERRORS.md](docs/ERRORS.md). Thay đổi hành vi giữa các bản (kể cả cho người dùng Luna như thư viện): [CHANGELOG.md](CHANGELOG.md). Bản `v0.4.0` là loạt sửa Đợt A đến D: từng yêu cầu đã sửa gì, đạt được gì, còn gì ở [docs/REMEDIATION-REVIEW.md](docs/REMEDIATION-REVIEW.md). Bản `v0.5.0` thêm việc ai quyết một thay đổi là Type-1 (mục dưới) và các sửa nhỏ của backlog; từng mục ở [CHANGELOG.md](CHANGELOG.md).

### 🔏 Cơ chế duyệt Type-1 và giới hạn của nó

Mọi yêu cầu duyệt Type-1 (`luna approve`, `luna cr approve`, vòng `luna run -i`) đi qua **Approval_Guard**, và guard chỉ kiểm chữ ký qua **Approver_Port**. Adapter mặc định là **Signing_Key_Approver**: người duyệt tạo khoá Ed25519 bằng `luna approver keygen` (khoá bí mật được bọc bằng passphrase, scrypt + AES-256-GCM, lưu ở `~/.luna/keys/`), đăng ký khoá công khai vào `luna-approvers.json` bằng `luna approver register` và commit tệp đó. Lúc duyệt, Luna in id, tóm tắt và hash nội dung, rồi hỏi passphrase trên console (`CONIN$` hoặc `/dev/tty`, không đọc stdin, timeout 120 giây). Chữ ký gắn với id, hash nội dung và hạn hiệu lực của đúng đối tượng đó. Ở shell không tương tác (CI), người duyệt ký sẵn một **Presigned_Approval_Token** bằng `luna approver presign <cr|session|classify> <id>` rồi truyền qua `--approval-token` hoặc `LUNA_APPROVAL_TOKEN`. MCP không bao giờ duyệt được Type-1. Baseline của `luna verify-tests` được ký bằng cùng cơ chế. Audit ghi `unknown`/`unverified` khi không có chữ ký kiểm đúng; `--actor` và `--human-signoff` chỉ là trường tự khai.

**Ai quyết một thay đổi là Type-1.** Hạ một CR từ Type-1 xuống Type-2 cũng cần chữ ký của người duyệt: một CR luôn được tạo ở Type-1 (`luna cr create --door type_2` bị từ chối vì chữ ký gắn với mã CR, mà mã chưa có), rồi `luna cr assess <mã> --door type_2` đòi passphrase của người duyệt hoặc `--approval-token` ký sẵn bằng `luna approver presign classify <mã>`. MCP không có credential nên không bao giờ hạ được. CR gắn với phiên có kế hoạch Type-1 thì không hạ được, kể cả có chữ ký. Với phiên, kế hoạch là Type-1 khi nó liệt kê thay đổi dữ liệu hoặc API, có task thuộc lớp `db` hay `api`, nhắc tới xác thực/phân quyền, migration/schema hay hợp đồng API công khai, hoặc quá mỏng để phân loại (không có task nào, hoặc phần tổng quan dưới 30 ký tự). Các tín hiệu sau do Python tính và chỉ có thể nâng cửa lên Type-1, không bao giờ hạ xuống.

Giới hạn đã biết của cơ chế này (mô hình đe dọa: agent chạy dưới **cùng một tài khoản hệ điều hành** với người duyệt):

1. **Thay khoá không bị ngăn trước, chỉ được phát hiện sau.** Agent sửa được `luna-approvers.json` để đăng ký khoá của chính nó rồi tự ký. Việc thay khoá lộ ra qua Key_Fingerprint ghi trong Audit_Trail, qua fingerprint ghim ở môi trường CI (`LUNA_APPROVER_KEY_FINGERPRINT`, nằm ngoài repo) và qua `git diff` của tệp đã commit.
2. **Lời nhắc passphrase đọc từ console không chứng minh có người.** Một tiến trình gắn cùng console bơm được phím vào bộ đệm nhập. Rào chắn thật là việc agent không biết passphrase.
3. **Tệp khoá đã mã hoá nằm trong tầm đọc của agent.** Passphrase yếu có thể bị dò ngoại tuyến (mỗi lần thử tốn khoảng 0,25 giây và 128 MiB với scrypt `n=2^17`), nên passphrase phải dài (tối thiểu 12 ký tự) và không dùng lại.
4. **Phân loại theo từ khoá làm đường vòng tốn công hơn, không chặn tuyệt đối.** Kế hoạch do model viết bằng lời; một kế hoạch tránh mọi từ khoá, không liệt kê thay đổi dữ liệu hay API và không có task lớp `db`/`api` vẫn ra Type-2 và chạy tiếp không cần người duyệt.
5. **Tệp ticket không được ký.** Agent có quyền ghi workspace sửa được `door_type` hay trạng thái trong `.luna/tickets/*.json` bằng tay; chữ ký chỉ bảo vệ các lệnh `luna` và tool MCP. CR Type-2 do v0.3.0 ghi vẫn duyệt và áp dụng không cần chữ ký.

---

## 🚀 Bắt đầu trong 10 phút

Cài Luna (Python >= 3.11) rồi chạy **6 lệnh** dưới đây theo thứ tự trong một thư mục trống. Không cần API key: lệnh 3 chạy chế độ mô phỏng offline (phiên gắn nhãn `synthetic`). `luna` là `python -m luna.cli` nếu bạn chưa cài console script.

```bash
pip install -e ".[dev]"
```

<!-- QUICKSTART:START -->
| Bước | Lệnh | Mã thoát kỳ vọng |
|---|---|---|
| 1 | `luna init` | 0 |
| 2 | `luna doctor` | 0 |
| 3 | `luna run "Demo VietQR" --offline-demo --session-id demo-01` | 2 |
| 4 | `luna show demo-01 --debate` | 0 |
| 5 | `luna sessions` | 0 |
| 6 | `luna version` | 0 |
<!-- QUICKSTART:END -->

Mã thoát của Luna: `0` thành công, `1` thất bại, `2` pipeline dừng ở một checkpoint chờ người duyệt (ở lệnh 3 là cổng Type-1, không phải lỗi). Duyệt Type-1 cần chữ ký của người duyệt (xem mục "Cơ chế duyệt Type-1" ở trên), nên đường đi chính không có bước `approve`.

### Chạy thật với model

1. **Lấy API key Gemini** ở Google AI Studio (`https://aistudio.google.com/apikey`), rồi điền vào `.env` do `luna init` tạo: `GEMINI_API_KEY=<khoá của bạn>`. Không commit `.env`.
2. **Chọn tier** bằng `LUNA_TIER_PROFILE`:
   - `paid` (mặc định): bốn model Gemini 4 theo vai (`hydrogen`, `neon`, `argon`, `carbon`); cần tài khoản Cloud Billing. Mỗi vai dùng một model khác nhau để người phản biện không tự chấm chính mình (cảnh báo `Q-05`).
   - `free`: chỉ `gemini-4-hydrogen` cho mọi vai, dùng khoá Free Tier. Phiên ghi cảnh báo `Q-05` vì người sinh và người phản biện cùng một model.
3. **Chạy:** `luna run "Yêu cầu của bạn" --interactive`.

### Điểm Intake được tính thế nào

Model chỉ trả điểm thô từng chiều; Python cap điểm, nhân trọng số và suy ra verdict (`PASS` khi điểm tổng >= 3,5 và đủ 6 chiều, `WARN` từ 2,5, còn lại `FAIL`).

| Chiều | Trọng số |
|---|---|
| `scope_context` | 20% |
| `business_flow` | 20% |
| `data_validation` | 15% |
| `integration_api` | 15% |
| `security_nfr` | 15% |
| `ui_behavior` | 15% |

Quy tắc cap (điểm khai càng cao càng cần bằng chứng; chiều bị cap hiện cảnh báo ngay trên dòng của nó):

| Điểm khai từ | Điều kiện | Bị cap xuống |
|---|---|---|
| 3,5 | mục "Đã xác định" rỗng | 2,0 |
| 4,0 | còn từ 3 khoảng trống trở lên | 3,0 |
| 4,5 | còn khoảng trống | 3,5 |

### Mã nỗi đau trên CLI

Mỗi tính năng của Luna giải quyết một mã nỗi đau trong [danh mục 90 nỗi đau](docs/danh-muc-noi-dau-ai.html). Các mã xuất hiện trong trợ giúp (`--help`) của CLI:

| Mã | Nỗi đau |
|---|---|
| `A-01` | Hành động phá hủy không đảo ngược (xóa database, hạ tầng, dữ liệu khách) |
| `A-02` | Quyền quá rộng; agent bị dùng làm "confused deputy" |
| `C-02` | Mất ngữ cảnh giữa các phiên, phải giải thích lại |
| `C-04` | Thư viện skill lớn làm agent kém đi |
| `L-04` | Hành động khắc phục không được đóng hay kiểm hiệu quả |
| `M-04` | Chi phí nhân lên nhiều lần |
| `O-05` | Harness cấu hình sai mà vẫn báo là "đã kiểm soát" |
| `Q-06` | Báo "xong" khi lệnh chạy xong, chưa phải khi yêu cầu đạt |
| `Q-07` | Gian lận test: sửa hoặc xóa test để pass |
| `Q-09` | Tự báo cáo sai về việc đã làm |
| `R-03` | Làm thừa ngoài phạm vi được giao |
| `R-05` | Mục tiêu trôi trong task dài |
| `S-04` | Chuỗi cung ứng: skill, agent, package giả mạo hoặc squatting |
| `T-03` | MCP server có lỗ hổng (SQL injection, SSRF, path traversal) |
| `T-04` | Tích hợp với hệ thống hiện có khó |
| `T-05` | Môi trường chạy (shell, IDE) không ổn định làm hỏng thao tác của agent |

---

## 🔌 Tích hợp IDE

Thư mục [`ide-assets/`](ide-assets/README.md) có tệp **mẫu** để agent trong IDE buộc phải đi qua cổng của Luna: cấu hình MCP (`luna mcp serve --workspace .`) cho Claude Code, Kiro và Cursor, và hook cho Claude Code và Kiro (chạy `luna verify-tests verify` khi agent sửa tệp test, chạy `luna break` khi agent kết thúc lượt). Đây là mẫu để chép và chỉnh: **hiệu lực của hook phụ thuộc IDE thực thi hook**, Luna không ép được.

| Thành phần | Mức đã kiểm |
|---|---|
| Script `hooks/luna_gate.py` (đổi mã thoát 1 của Luna thành mã chặn của từng IDE) | Test tự động và chạy với Luna thật |
| Hook Claude Code | Chỉ kiểm cú pháp và lệnh Luna được gọi có tồn tại; **chưa chạy thật trong Claude Code** |
| Hook Kiro | Cú pháp đã kiểm và **đã chạy thật trong Kiro IDE (2026-12-07)**: `PreToolUse` thoát 2 chặn được lời gọi ghi; `PostFileSave` chỉ bắn khi agent lưu tệp và không chặn được; `Stop` thoát 1 làm agent phản hồi tiếp |
| `mcp.json` của Cursor | Định dạng đối chiếu tài liệu chính thức của Cursor (xem `ide-assets/README.md`) |

---

## 📚 Tham chiếu lệnh

Cờ toàn cục: `luna --quiet <lệnh>` (hoặc `-q`) bỏ banner ở mọi lệnh. Banner chỉ in ở `doctor`, `run` và `version`.

Hợp đồng cho máy: đầu ra `--json` của mọi lệnh, đối tượng lỗi và tệp phiên có JSON Schema công bố ở [`schemas/`](schemas/) (`schemas/index.json` liệt kê từng tệp). Mỗi schema ghi `x-luna-schema-version`. `luna schema` sinh lại thư mục này từ code; `luna schema --check` thoát mã 1 khi bản trong repo lệch với code.

```bash
# Điều phối Intake -> Blind Review -> Planning -> HITL (cần GEMINI_API_KEY)
python -m luna.cli run "Xây dựng cổng thanh toán VietQR có webhook HMAC-SHA256" --interactive
python -m luna.cli approve demo-01 --reason "Lead phê duyệt Type-1 Door" --offline-demo

# Theo dõi PlanTask, Change Request & Bug Ticket (có `--json` cho CI/Agent)
python -m luna.cli task init demo-01 --json
python -m luna.cli task done demo-01 TASK-01 --evidence "pytest: 100% passed" --json
python -m luna.cli cr create --title "Thêm OAuth2" --desc "Đổi xác thực" --session-id demo-01 --json
python -m luna.cli cr assess CR-001 --impact "Đổi luồng đăng nhập"   # --impact bắt buộc với CR Type-1, tùy chọn với Type-2
python -m luna.cli bug create --title "Lỗi 500" --desc "Payload rỗng" --severity HIGH --json

# Cắm vào IDE Agent qua MCP Server (stdio local, cài `pip install -e ".[mcp]"`)
python -m luna.cli mcp serve --workspace .

# Kiểm toán an ninh & xác minh thực thi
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
`v0.5.0`
<!-- LUNA:SYNC:END id=version -->
- **MCP Tools (`luna mcp serve`):**
<!-- LUNA:SYNC:START id=mcp-tools -->
8 tools: `luna_evaluate_intake`, `luna_kb_search`, `luna_list_sessions`, `luna_sast_scan`, `luna_session_status`, `luna_task_update`, `luna_ticket_manage`, `luna_verify_tests`
<!-- LUNA:SYNC:END id=mcp-tools -->
- **Modules (`luna/`):**
<!-- LUNA:SYNC:START id=modules -->
`luna/adapters`, `luna/agents`, `luna/application`, `luna/capability`, `luna/core`, `luna/execution`, `luna/flywheel`, `luna/phases`
<!-- LUNA:SYNC:END id=modules -->
