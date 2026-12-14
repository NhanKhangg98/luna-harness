# 🗺️ LUNA-HARNESS — Lộ Trình Phát Triển Chiến Lược (Strategic Roadmap)

---

## 🎯 Tầm Nhìn Sản Phẩm & Mô Hình Kinh Doanh

1. **Dogfooding Nội Bộ:** Hoàn thiện pipeline chuẩn, tự mình dùng hàng ngày, tích lũy bằng chứng thực tế (Traces, Metrics, Case studies).
2. **SaaS Tinh Gọn cho SMB:** Nền tảng hosted trên cloud, dùng chung lõi, chi phí hợp lý cho các startup/team vừa và nhỏ.
3. **On-Premise cho Enterprise:** Đóng gói trọn gói Harness + Private Model (vLLM) cho các tập đoàn lớn cần bảo mật dữ liệu tuyệt đối (Y tế, Ngân hàng, Viễn thông).
4. **Dịch Vụ Tư Vấn AI-Native:** Tư vấn chuyển đổi quy trình, đào tạo nhân sự và chuẩn hóa dữ liệu cho khách hàng.

---

## 🚀 Trạng Thái Thực Tế & Lộ Trình Kỹ Thuật (Cập Nhật v0.5.0)

> **Định vị chiến lược (Option C → B):** Tập trung đưa `luna-harness` trở thành **Headless Deterministic Governance, Verification & Bounded Rework Control Plane** có thể cắm trực tiếp vào Antigravity, Claude Code, Cursor hoặc AWS AI-DLC.

### Giai Đoạn 1: B0 Intake, Governance Core, Bounded Rework & HITL Resume `[ĐÃ NỐI PIPELINE ✅]`
* [x] `Typed Event Bus` (`luna/core/events.py`) hỗ trợ `HITLRequestedEvent`, `HITLResolvedEvent`, giới hạn bộ nhớ lịch sử và cô lập lỗi subscriber.
* [x] `Watchdog Timer` & `SessionStorage` chống path traversal (`session_id` regex + resolved path containment).
* [x] `Universal LLM Gateway` dùng **Gemini 4 Elemental Tiers** (`paid`: `hydrogen`/`neon`/`argon`/`carbon`; `free`: `hydrogen` + cảnh báo minh bạch Q-05), `thinkingConfig`, retry/backoff `5xx`, header `x-goog-api-key` và `ZeroTrustDLP` (prompt + system prompt + URL error + Luhn card).
* [x] `B0 Intake Gate` 6 chiều tất định nghiêm ngặt + Blind Adversarial Review đối chiếu `raw_requirement` gốc.
* [x] **Bounded Rework & Critique–Rebuttal–Revision (`luna/core/rework.py`):** Vòng lặp giới hạn (`max_rework_rounds = 2`), Reflexion memory & Circuit Breaker chống lặp vô tận (`A-06`).
* [x] **HITL Checkpoint & Async/Interactive Resume:** 4 hành động chuẩn (`approve`, `edit`, `feedback`, `reject`) qua `luna approve/feedback/reject/resume`, `show --debate`, `run -i`, tiếp tục từ đúng pha bị dừng.
* [x] `luna doctor` kiểm toán thực tế + chuẩn hóa exit code CI (`0` PASS, `1` FAIL, `2` HITL_PENDING) + fail-closed (`--offline-demo` tường minh).

---

### Giai Đoạn 2: Capability Audit & Private Registry `[CLI / THƯ VIỆN ĐỘC LẬP ⚙️]`
* [x] `GitHubHarvester` (fail-closed: không trả repo giả 404, từ chối license `UNKNOWN`, lọc `max_age_days`).
* [x] `LicenseAuditor`, `SecurityScanner`, `DependencyRegistryAudit` (đã nối chặn gate tại `DeliveryManager` khi phát hiện package ngoài allowlist).
* [x] `CapabilityRegistry` (SHA-256 tamper detection, chống path traversal `validate_capability_id`, ghi nguyên tử + `luna register-capability`) & `TaskProfileRouter` (chưa tự nạp vào prompt pipeline).

---

### Giai Đoạn 3: Static SAST & Adversarial Breaker `[CLI / THƯ VIỆN ĐỘC LẬP ⚙️]`
* [x] `SASTScanner` & `luna break` (trả exit code `1` khi `FAIL` cho CI, hỗ trợ `--session-id` & MCP `luna_sast_scan`).
* [x] `ErgonomicFuzzer`, `BreakerAgent` & `TestIntegrityGuard` (tách thành lệnh CLI độc lập `luna verify-tests snapshot|verify` và MCP tool `luna_verify_tests` chống gian lận sửa test `Q-07`).

---

### Giai Đoạn 4: Execution Sandbox & Live Adversarial Testing `[CLI ĐỘC LẬP · ĐA MÔI TRƯỜNG ⚙️]`
* [x] **`BaseSandboxRuntime` (Ports & Adapters):**
  - `HardenedLocalRuntime` (nội bộ: env allowlist lọc sạch `*_API_KEY`/`*_TOKEN`/`*_SECRET` + kill toàn bộ cây process Windows/POSIX; đã test live 23/23 PASS trên `examples/vietqr_service.py`).
  - `DockerSandboxRuntime` (`--sandbox docker` / `LUNA_SANDBOX_MODE=docker`: `--read-only`, `--cap-drop=ALL`, fail-closed khi không có Docker daemon).
* [x] `OpenAPIScanner`, `BusinessQAAgent`, `RedTeamHackerAgent`, `LiveHTTPDispatcher` (`trust_env=False` cho loopback, DLP trên server logs).

---

### Giai Đoạn 5: Golden Data Flywheel `[TẠM ĐÓNG BĂNG / EXPERIMENTAL 🧊]`
* [ ] **Tạm dừng Fine-Tune LoRA:** Đã gỡ `datasets/golden/*` bị nhiễm bẩn khỏi Git để tránh rủi ro Model Collapse.
* [x] `GoldenDataHarvester` siết cứng: từ chối `synthetic`, yêu cầu `artifacts["requirement"]` đầy đủ và yêu cầu bằng chứng thực thi thật (`breaker_report` hoặc `live_execution_report`).

---

### 📌 Giai Đoạn 6 (`v0.3.0`): Governance Control Plane Mở Rộng & MCP Adapter `[ĐÃ HOÀN THÀNH ✅]`
* [x] **CR / Bug Ticket Lifecycle (`luna/core/tickets.py`, `luna cr`, `luna bug`):** Tách `.luna/tickets/` ghi nguyên tử (`filelock`), máy trạng thái tất định, Type-1 CR bắt buộc `HITL_PENDING`, đóng BUG bắt buộc có `--evidence` (`R-03`, `R-05`, `L-04`).
* [x] **`PlanTask` Execution Tracker (`luna/core/tasks.py`, `luna task`):** Cưỡng chế DAG (phát hiện chu trình & dependency thiếu) + bắt buộc `--evidence` trước khi `DONE` (`Q-06`, `Q-09`), tích hợp `luna show` & `--json` (`T-05`).
* [x] **M-06 Nhẹ:** Gia cố `CapabilityRegistry` chống path traversal `capability_id`, thêm `luna register-capability` (bắt buộc `LicenseAuditor` + `SecurityScanner`) và `luna sessions --delete [--force]` (`A-01`).
* [x] **MCP Server Wrapper (`luna mcp serve`, extra `[mcp]`):** Giao thức `stdio` local qua SDK `mcp` (`FastMCP`), 8 tool tối giản (`T-01`), khóa cứng `workspace_root` (`T-03`), cấm AI tự duyệt Type-1 CR (`A-01`), zero stdout pollution.

### 📌 Giai Đoạn 7 (`v0.4.0`, 2026-12-07): Remediation Đợt A–D `[ĐÃ HOÀN THÀNH ✅]`
* [x] **Đợt A (yêu cầu 1–11):** cổng duyệt Type-1 bằng chữ ký người duyệt, audit đúng mức xác minh, MCP không vượt cổng, KB tách khỏi dữ liệu được chấm, chống ghi đè phiên, Baseline test có chữ ký, DLP ở ranh giới vào, lọc `extra_env`, SAST nói đúng phạm vi, Event_Log đầy đủ.
* [x] **Đợt B (12–17):** CI trên bản cài sạch, mypy 0 lỗi, ruff mở rộng + ratchet độ phức tạp, Event_Bus giữ task async, property test, dependency có trần.
* [x] **Đợt C (18–23):** LLM_Port trong core + import contract, `LunaSettings`, Application_Service dùng chung CLI/MCP, Session_State có kiểu + migration, mã lỗi ổn định.
* [x] **Đợt D (24–29):** tài liệu đúng code, quy ước đầu ra CLI, bước kế tiếp, `luna init`, IDE_Assets, JSON Schema.
* [x] **Sửa thêm:** registry capability chạy đủ luật và ngưỡng của `luna break` (BL-20).
* Chi tiết từng yêu cầu: [REMEDIATION-REVIEW.md](REMEDIATION-REVIEW.md); spec: [remediation/](remediation/).

### 📌 Giai Đoạn 8 (`v0.5.0`, 2026-12-09): Ai quyết một thay đổi là Type-1 `[ĐÃ HOÀN THÀNH ✅]`
* [x] **Phân loại CR bằng chữ ký (BL-24):** hạ Type-1 xuống Type-2 cần chữ ký người duyệt; MCP không hạ được; CR gắn phiên Type-1 không hạ được.
* [x] **Phân loại kế hoạch bằng tín hiệu tất định (BL-25):** task lớp `db`/`api`, từ khoá Auth/schema/hợp đồng công khai, kế hoạch quá mỏng; chỉ nâng cửa.
* [x] **Sửa nhỏ của backlog:** BL-02, BL-03, BL-04 (một phần), BL-05, BL-08, BL-13, BL-21 (canary), BL-23, N2, N3. Còn mở: BL-26 và các mục ở [remediation/backlog.md](remediation/backlog.md).

### 📌 Hạng Mục Xác Minh Thực Tế & Backlog sau `v0.4.0`
* [ ] **`DOCKER-LIVE-01`:** Chạy thực tế `luna test-live examples/vietqr_service.py --sandbox docker` khi bật Docker Desktop / CI Linux.
* [ ] **`GEMINI4-PAID-LIVE-01`:** Chạy kiểm chứng live `gemini-4-neon`, `argon`, `carbon` khi Google Cloud Project bật Paid Billing Tier 1.
* [x] **`BUG-001` (Đã đóng):** Đã bổ sung `stdin=subprocess.DEVNULL` trong `HardenedLocalRuntime.start()` và `DockerSandboxRuntime.start()` (`runtime.py`) kèm regression test (`137/137` test PASS ngay trong sandbox).
* [ ] **`v0.3.1 / v0.4` (Chu kỳ B0 Intake riêng):** Benchmark thực thi ngoài repo (so sánh A/B theo P0), tự động nối `TaskProfileRouter`, chạy song song `asyncio.gather` cho QA/RedTeam/SAST, và MCP HTTP/SSE cho team.

* [ ] **`CR-001-EXT` (Backlog, chu kỳ B0 Intake riêng):** Doc-Sync cho các dự án ngoài mà Luna join: port `FactProvider` + provider chung (version `pyproject.toml`/`package.json`, OpenAPI, route/script), cấu hình `.luna/docsync.toml` theo từng dự án, đọc tĩnh tuyệt đối (không import/chạy code khách), `sync` mặc định dry-run. Cần chốt trước: stack ưu tiên, loại docs cần đồng bộ, nơi giữ file cấu hình, quyền ghi vào repo khách. CR-001 v1 chỉ phục vụ chính repo Luna.
* [ ] **`b3_design` Phase Split (Backlog, chu kỳ B0 Intake riêng):** Tách pha `b3_design` độc lập khỏi `b0_planning` theo chuẩn HELIX (`B0 Planning` chỉ chốt Scope/Stories/Estimate → `B3 Design` chấm Design Gate ≥ 7/10 + RTM + Component-Existence → `B5 Decompose` rã `PlanTask` DAG từ Design đã duyệt).
* [ ] **`DM-REPO-MAP` — Read-Only AST Repo Map cho `DeliveryManager` (Backlog, ghi chú 2026-12-13, chu kỳ B0 Intake riêng):** Trước pha `Planning` / `PlanningReview` trong `DeliveryManager`, thêm một bước Python tất định quét tĩnh `workspace_root` (cây thư mục + chữ ký module/class/API/schema qua AST, giới hạn token, lọc qua `ZeroTrustDLP`, tuyệt đối không import/chạy code) rồi bơm vào khối `REFERENCE CONTEXT` tách biệt cùng KB. Mục tiêu: giúp `PlanningAgent` và `PlanningReviewerAgent` nhìn thấy codebase thật (brownfield) mà vẫn giữ nguyên mô hình 1-shot structured LLM + `WatchdogTimer`, không mở vòng lặp tool-use tự do.


---

### 📄 Chỉ Mục Lệnh CLI Đồng Bộ Tự Động (Doc-Sync)
- **Phiên bản:**
<!-- LUNA:SYNC:START id=version -->
`v0.5.0`
<!-- LUNA:SYNC:END id=version -->

<!-- LUNA:SYNC:START id=cli-commands -->
- `luna approve`
- `luna approver keygen`
- `luna approver presign`
- `luna approver register`
- `luna approver show`
- `luna audit-code`
- `luna benchmark`
- `luna break`
- `luna bug close`
- `luna bug create`
- `luna bug list`
- `luna bug show`
- `luna bug start`
- `luna bug triage`
- `luna bug verify`
- `luna cr apply`
- `luna cr approve`
- `luna cr assess`
- `luna cr create`
- `luna cr list`
- `luna cr reject`
- `luna cr show`
- `luna docs check`
- `luna docs manifest`
- `luna docs sync`
- `luna doctor`
- `luna evaluate`
- `luna export-dataset`
- `luna feedback`
- `luna harvest`
- `luna harvest-golden`
- `luna init`
- `luna intake`
- `luna kb accept`
- `luna kb add-decision`
- `luna kb add-ref`
- `luna kb compact`
- `luna kb dismiss`
- `luna kb inbox`
- `luna kb search`
- `luna kb status`
- `luna kb sync`
- `luna mcp serve`
- `luna register-capability`
- `luna registry-list`
- `luna reject`
- `luna resume`
- `luna run`
- `luna schema`
- `luna sessions`
- `luna show`
- `luna task add`
- `luna task block`
- `luna task done`
- `luna task init`
- `luna task list`
- `luna task start`
- `luna test-live`
- `luna verify-tests`
- `luna version`
<!-- LUNA:SYNC:END id=cli-commands -->
