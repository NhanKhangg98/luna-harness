# Hồ sơ review: loạt sửa `luna-harness-remediation` (Đợt A đến D)

Tài liệu này dành cho người review nhánh `release/remediation-a-d` trước khi đưa vào `main`. Với từng yêu cầu, nó ghi
vấn đề ban đầu, đã sửa gì và sửa ở đâu, mục đích đạt được tới đâu kèm bằng chứng, và điều còn lại. Thay đổi hành vi mà
người dùng thấy được ghi riêng ở [CHANGELOG.md](../CHANGELOG.md); mã lỗi ở [ERRORS.md](ERRORS.md).

Phiên bản: `0.4.0` (2026-12-07). Nguồn của yêu cầu: spec `luna-harness-remediation` (29 yêu cầu, quyết định thiết kế
D1 đến D29), chép ở [docs/remediation/](remediation/) cùng backlog và các quyết định của Owner; spec lập từ năm bản
review về v0.3.0 (chưa có trong repo).

## 1. Phạm vi và cách xem

| Đợt | Nhánh | Commit | Yêu cầu | Kiểm khi kết thúc đợt |
|---|---|---|---|---|
| P0 | `fix/p0-mcp-pin-dlp-aws-cli-utf8` | 1 | Ba bản vá trước spec: ghim `mcp<2`, DLP che toàn bộ AWS key id, CLI không crash trên cp1252 | 222 test |
| A | `feat/remediation-wave-a` | 41 | 1 đến 11: cổng duyệt Type-1, audit, MCP, KB, ghi phiên, Baseline, DLP, sandbox, SAST, Event_Log | 1303 test; `verify_type1_gate.ps1` PASS |
| B | `feat/remediation-wave-b` | 18 | 12 đến 17: CI, mypy, ruff + ratchet độ phức tạp, Event_Bus, property test, dependency | 2041 test; CI run 47481600261 xanh |
| C | `feat/remediation-wave-c` | 27 | 18 đến 23: LLM_Port, Luna_Settings, Application_Service, Session_State có kiểu, mã lỗi | 2536 test; CI run 47762414463 xanh |
| D | `feat/remediation-wave-d` | 15 | 24 đến 29: tài liệu, đầu ra CLI, `luna init`, IDE_Assets, JSON Schema | 2733 test; CI run 47798931593 xanh |
| Sửa thêm | `fix/bl20-capability-sast-rules`, `release/remediation-a-d` | 2 | BL-20 (lỗ hổng registry, gồm ngưỡng điểm), BL-22 (rò kết nối SQLite) | 2770 test |

Lịch sử thẳng: mỗi nhánh tách từ nhánh trước, không có merge commit. `release/remediation-a-d` = toàn bộ chuỗi trên
cộng tài liệu này và bản chốt review, hơn `main` (`89bca49`) 109 commit. Xem toàn bộ thay đổi: `git diff 89bca49..release/remediation-a-d`
(khoảng 240 tệp; `luna/` 86 tệp, `tests/` 91 tệp, phần lớn số dòng còn lại là `schemas/`).

Kiểm ở đầu nhánh release (Windows, Python 3.14): `ruff check luna tests` 0 lỗi; `pytest` 2756 passed; coverage 87,7 %
(ngưỡng 76 %); `mypy luna` 0 lỗi trên win32/linux/darwin; `lint-imports` 3 contract kept; `scripts/complexity_ratchet.py`
ok; `luna docs check` và `luna schema --check` sạch. CI (ubuntu/windows × Python 3.11/3.12) xanh ở nhánh sửa BL-20 (run
47845232752) và ở nhánh release (run 47845240357).

Thứ tự review gợi ý (rủi ro cao trước): mục 2 (duyệt Type-1, Baseline), mục 3 (DLP, sandbox, SAST, BL-20), mục 4 (ghi
phiên, Session_State), rồi các mục còn lại.

## 2. Cổng duyệt Type-1 và Baseline test (Đợt A)

**R1. Mọi đường duyệt Type-1 qua một Approval_Guard.**
- Vấn đề: `luna approve`, `luna cr approve`, vòng `run -i` và MCP mỗi nơi tự kiểm theo cách riêng; có đường không kiểm.
- Đã sửa: `luna/core/security/approval_guard.py` (`ApprovalGuard.authorize`); `TicketManager.approve_cr` và
  `resolve_hitl` gọi guard trước mọi thay đổi trạng thái (từ Đợt C nằm trong `luna/application/governance.py`).
- Đạt được: Property 1 (`tests/test_approval_wiring.py::test_property1_no_entry_point_bypasses_guard`) chạy mọi điểm vào
  × mọi loại đối tượng Type-1: guard bị gọi đúng một lần trước khi ghi; bị từ chối thì trạng thái giữ `HITL_PENDING`.

**R2. Thẩm quyền duyệt mà agent cùng máy không tự tạo được.**
- Vấn đề: cổng dựa trên phát hiện TTY và chuỗi `--actor`; agent chạy cùng shell vượt qua được.
- Đã sửa: Approver_Port (`luna/core/ports/approver.py`) và adapter mặc định Signing_Key_Approver
  (`luna/adapters/approval/signing_key.py`): khoá Ed25519 bọc bằng passphrase (scrypt + AES-256-GCM), passphrase chỉ đọc
  từ console (`CONIN$` hoặc `/dev/tty`, không đọc stdin, timeout 120 s); chữ ký gắn id, hash nội dung, mục đích và hạn.
  Presigned_Approval_Token cho CI. Nhóm lệnh `luna approver keygen|register|show|presign`.
- Đạt được: Property 2 (đổi một byte, id, mục đích hay hạn đều làm credential vô hiệu), Property 3 (TTY và chuỗi tự khai
  không có trọng lượng), Property 4 (quy tắc giống nhau với ba adapter). Chạy tiến trình thật:
  `scripts/verify_type1_gate.ps1` (tiến trình con có `isatty() = True`, bơm passphrase sai: bị từ chối; token hợp lệ do
  Owner ký: được duyệt, audit ghi `verified`, `presigned_token`).
- Còn lại (README ghi rõ): thay khoá chỉ phát hiện được sau (qua fingerprint trong audit, fingerprint ghim ở CI,
  `git diff`); lời nhắc trên console không chứng minh có người; passphrase yếu có thể bị dò ngoại tuyến. Đường console
  trên macOS/Linux chưa chạy thật.

**R3. Audit ghi đúng điều đã biết.** Không có credential kiểm đúng thì `identity = "unknown"`,
`identity_verification = "unverified"`; `"Lead"` không còn là giá trị mặc định; `--actor` chỉ vào trường tự khai.
Property 5 (`tests/test_approval_audit.py`).

**R4. MCP không thành hướng dẫn vượt cổng.** Tool MCP không có tham số credential; phản hồi từ chối nêu checkpoint,
`HITL_PENDING`, vai cần duyệt và bảo agent báo Owner rồi dừng; bỏ gợi ý chạy `luna cr approve`
(`tests/test_mcp_type1_guidance.py`).

**R7. Baseline test được ký.**
- Vấn đề: `luna verify-tests` so với hash do người gọi truyền vào hoặc tệp không ký; agent sửa test rồi sửa Baseline được.
- Đã sửa: `snapshot` ký Baseline bằng khoá người duyệt; `verify` chỉ nhận chữ ký hợp lệ của khoá đã đăng ký (và khoá ghim
  ở CI); `DeliveryManager` thôi tự ghi Baseline không ký; `--hash` chỉ còn để từ chối kèm hướng dẫn.
- Đạt được: Property 9 (mọi đột biến của Baseline đã lưu không bao giờ PASS), `tests/test_baseline_signature.py`.

## 3. Dữ liệu ra vào và kiểm an ninh (Đợt A, sửa thêm)

**R5. Knowledge Base tách khỏi dữ liệu được chấm.** Ngữ cảnh KB nằm trong khối `REFERENCE CONTEXT` riêng, prompt dặn
model không lấy nó để nâng điểm; pack KB mang nhãn mức tin cậy; truy vấn KB lỗi phát event `KB_QUERY_FAILED`;
`luna kb sync` tạo proposal thay cho ghi thẳng Tier 1 (Property 6, 7). Còn lại: BL-05 (dòng Revisit Alert chưa có nhãn); đã sửa ở nhánh `fix/backlog-post-0.4.0`, chưa vào nhánh release.

**R8. DLP ở ranh giới vào.** `sanitize_data`/`sanitize_model` dùng chung; đầu ra có cấu trúc của LLM được lọc trước khi
vào Session_State; mọi `--json` có dữ liệu phiên đi qua DLP lúc in (từ Đợt D qua `emit_model`). Test chứng minh body
phản hồi của `test-live` đã qua DLP (không đổi code). Còn lại: BL-21 (đầu ra `kb`/`docs`/`approver show` không qua DLP
lúc in; không chứa dữ liệu phiên).

**R9. `extra_env` qua bộ lọc của sandbox.** `filter_extra_env` với danh sách cho phép, áp cho cả hai runtime, báo tên
biến bị loại.

**R10. SAST nói đúng phạm vi đã kiểm.** Pattern có prefix cố định phân biệt hoa thường và có ranh giới từ; rule
`HARDCODED_CREDENTIAL` tìm bằng AST; điểm đi kèm số rule (11) và nhóm rule; `examples/vietqr_service.py` không còn
được 5.0. Tài liệu (Đợt D) gọi đúng tên: bộ 11 rule so khớp mẫu, không phải phân tích luồng dữ liệu.

**BL-20 (sửa thêm, lỗ hổng thật, có từ v0.3.0).**
- Vấn đề: `luna register-capability` dùng bộ luật riêng: `os.system(x)` chỉ là HIGH (WARN, điểm 4.0) nên mã mà
  `luna break` báo CRITICAL/FAIL vẫn được đăng ký vào Private Registry (S-04).
- Đã sửa: `luna/capability/audit/security_scanner.py` chạy `SASTScanner.scan_source` (đủ luật và cùng mức nghiêm trọng
  với `luna break`), giữ riêng kiểm eval/exec (`SEC-02`).
- Đạt được: `tests/test_bl20_capability_scan.py`: mọi finding của `break` có trong audit với cùng mức; mã có finding
  CRITICAL bị từ chối; chạy CLI thật thì tệp `os.system(x)` không còn được đăng ký.
- Ngưỡng điểm (Owner chọn 4A): registry dùng cùng ngưỡng với `break` (FAIL dưới 3.5, WARN dưới 4.2; trước là 3.0 và
  4.0), nên mọi mã `break` báo FAIL đều bị registry từ chối (`test_registry_is_never_laxer_than_break`).
- Còn lại: capability đã đăng ký trước không bị kiểm lại.

## 4. Trạng thái phiên (Đợt A, C)

**R6. Không mất cập nhật khi CLI và MCP cùng ghi một phiên.** Trường `revision` và so-rồi-ghi dưới một file lock trong
`SessionStorage.save`; lệch thì `CONCURRENT_MODIFICATION`, tệp giữ nguyên. Property 8: hai tiến trình thật cùng ghi
từ một `revision`, 20 vòng, mỗi vòng đúng một bên thắng. Trên Windows có thêm thử lại `os.replace` khi tệp đang bị mở.

**R11. Event_Log đầy đủ.** `SessionStorage.save` tự ghi event `SESSION_STATE_CHANGED` (sink bắt buộc, lỗi ghi báo
`EVENT_LOG_WRITE_FAILED`); `record_gate_result` dùng chung cho `break`, `test-live`, `verify-tests`; một hàm tạo bus thay
bảy chỗ subscribe tay (Property 13: 17 lệnh CLI + 5 tool MCP đổi phiên đều ghi event).

**R21. Session_State có kiểu, có phiên bản schema và migration.** Bảy trường có model riêng; `schema_version` + bảng
migration áp trên dict thô; tệp v0.3.0 là phiên bản 0. Tệp phiên hỏng báo `SESSION_SCHEMA_INVALID` thay cho "không có
phiên" (trước đây `luna run --session-id <tệp hỏng>` ghi đè và mất dữ liệu). Mười tệp phiên do v0.3.0 ghi là fixture
(`tests/fixtures/sessions_v030/`); round-trip bằng Hypothesis; phiên chỉ giữ id ticket. Còn lại: BL-17 (6 artifact của
pha ngoài core vẫn là JSON tự do; Owner chọn giữ).

## 5. Công cụ chất lượng (Đợt B)

**R12. CI trên bản cài sạch.** `.github/workflows/ci.yml`: ubuntu và windows × Python 3.11/3.12; ruff, ratchet độ phức
tạp, mypy, import-linter, pytest có cổng coverage 76 %, smoke test (Windows dùng `chcp 1252`).

**R13. Kiểm kiểu tĩnh.** mypy từ 84 lỗi về 0 trên ba nền tảng; giá trị `None` tại điểm dùng báo `INTERNAL_STATE_ERROR`;
mỗi `type: ignore` có mã và lý do.

**R14. Linter mở rộng, độ phức tạp không tăng.** Bộ rule ruff mở rộng; `complexity-baseline.json` sinh từ `9ed70d2`;
`scripts/complexity_ratchet.py` chặn hàm mới vượt ngưỡng và hàm trong baseline tăng (BL-07: 10 hàm Đợt A làm phình đã
được tách).

**R15. Event_Bus giữ tham chiếu task async** tới khi xong và log lỗi kèm loại event và tên subscriber.

**R16. Property test** (Hypothesis) cho DLP, SAST và Intake_Scaffold; đo thời gian mọi regex trên chuỗi 10.000 ký tự.
Lỗi thật tìm được và đã sửa: key kết thúc bằng `-` lọt DLP và SAST (BL-09, BL-10); pattern EMAIL bậc hai (BL-12, 80k ký
tự từ 5,4 s xuống 0,013 s). BL-11: tiêu chí đơn điệu được viết lại cho miền không cap (Owner chọn).

**R17. Dependency có trần và khớp thứ code import.** Trần major cho mọi dependency; gỡ `pyyaml`, `fastapi` (không ai
import); test so import của `luna/` với khai báo. Tiêu chí 17.4 (giấy phép) còn treo: xem mục 9.

## 6. Kiến trúc (Đợt C)

**R18. LLM_Port trong core, phân tầng được máy kiểm.** `BaseLLMProvider` dời vào `luna/core/ports/llm.py` (đường cũ phát
`DeprecationWarning`); bỏ mặc định `GeminiProvider()`; ba contract import-linter chạy trong CI (core không import package
luna nào; phases/agents không import adapters; adapters không import agents). Đo: adapters→agents từ 2 về 0,
agents→adapters từ 12 về 0.

**R19. Một đối tượng cấu hình có kiểu.** `LunaSettings` (`luna/settings.py`) khai báo mọi biến môi trường; env chỉ đọc
ở đó và ở phần dựng môi trường tiến trình con; giá trị sai dừng lệnh trước khi chạy; `luna doctor` liệt kê, che secret.

**R20. Application_Service dùng chung.** `luna/application/` (`GovernanceService`, `IntakeService`,
`VerificationService`); CLI và MCP gọi cùng lớp. Sửa kèm BL-01: `assess` qua MCP không còn tự biến CR Type-2 thành
Type-1. Test so trạng thái sau cùng một thao tác qua hai kênh (`tests/test_cli_mcp_parity.py`).

**R22. Mã lỗi ổn định.** 30 lớp lỗi, 27 mã miền trong `luna/core/errors.py`; `docs/ERRORS.md` có test so với code; một
điểm bắt lỗi chung cho CLI (`main()`), MCP dùng cùng quy tắc (`to_domain_error`).

**R23. Giới hạn phạm vi tách hàm.** Không hàm nào trong baseline tăng độ phức tạp so với `9ed70d2`; mỗi action ticket có
test ở tầng service.

## 7. Trải nghiệm và hợp đồng cho máy (Đợt D)

**R24. Tài liệu nói đúng code.** README/ARCHITECTURE/AGENTS: Intake = model chấm điểm thô, Python cap, nhân trọng số và
suy verdict; số tool MCP (8) đếm từ `create_mcp_server`; `HardenedLocalRuntime` là cô lập mức tiến trình, không giới
hạn filesystem và mạng; Docker sandbox chưa kiểm chứng chạy thật. `tests/test_docs_claims.py` so từng câu với code.

**R25. Đầu ra CLI.** Banner chỉ ở `doctor`/`run`/`version`, cờ `--quiet`; chữ trên terminal tiếng Việt, dựng từ mã lỗi và
`details` (`luna/adapters/cli/messages.py`); exception, log, mã lỗi, khoá JSON tiếng Anh. Quy ước ghi ở README và
`AGENTS.md`. Test quét AST mọi chuỗi in ra và mọi `raise`/logger. Còn lại: tiêu chí 25.2 đạt một phần (Owner chọn giữ):
lỗi xảy ra sau khi `run`/`doctor` đã in banner vẫn có banner.

**R26. Bước kế tiếp và cảnh báo cap.** `cr create` in lệnh `cr assess`; CR chưa assess bị từ chối kèm lệnh đầy đủ;
`--impact` tùy chọn với CR Type-2; chiều bị cap hiện cảnh báo trên dòng của nó và trong JSON (`integrity_warnings`,
`capped_from`, chỉ cổng Python được ghi).

**R27. Lần chạy đầu.** `luna init` (`.env` sinh từ `LunaSettings`, không ghi đè, nêu cấu hình còn thiếu); README ba phần,
6 lệnh quickstart kèm mã thoát, kiểm bằng test và bằng venv mới không API key; trọng số, quy tắc cap và bảng mã nỗi đau
trong README được test so với hằng số trong code.

**R28. Tệp mẫu tích hợp IDE.** `ide-assets/`: hook Claude Code và Kiro qua `hooks/luna_gate.py` (đổi mã thoát 1 của Luna
thành mã chặn của từng IDE), `mcp.json` cho Claude Code, Kiro, Cursor. Hook Kiro đã chạy thật trong Kiro IDE
(`PreToolUse` thoát 2 chặn ghi vào `tests/`; `Stop` thoát 1 làm agent phản hồi tiếp); lần chạy đó bắt được lỗi giải mã
cp1252 của script (đã sửa). Còn lại: hook Claude Code chưa chạy thật; `mcp.json` của Cursor chưa thử trong Cursor.

**R29. JSON Schema công bố.** Mọi lệnh có `--json` (37) in từ một model Pydantic (`luna/adapters/cli/output_models.py`)
giữ nguyên khoá và thứ tự (so 37 lệnh với mã trước khi đổi: 33 giống từng byte, 4 chỉ khác tên thư mục tạm);
`luna schema [--check]`; `schemas/` (37 lệnh, đối tượng lỗi, Session_State, `index.json`), mỗi tệp có
`x-luna-schema-version`. Test: 80 ca đầu ra (mỗi lệnh tới thành công và tới lỗi) hợp lệ theo schema; tệp phiên của 8
luồng ghi và 10 fixture v0.3.0 sau migration hợp lệ; bản trong repo bằng bản sinh từ code (cả trên CI Linux).

## 8. Sửa ngoài spec (đã được Owner duyệt từng mục)

BL-01 (MCP `assess` đổi door), BL-09/BL-10 (key kết thúc bằng `-` lọt DLP/SAST), BL-12 (EMAIL bậc hai), BL-19 (phiên
không tồn tại: `NOT_FOUND` + `details.kind = "session"`), BL-20 (registry nhận mã command injection), BL-22 (rò kết nối
SQLite khi KB hỏng), và ngưỡng điểm registry bằng `luna break` (cùng BL-20). Bảng đầy đủ kèm cả mục chưa sửa:
[remediation/backlog.md](remediation/backlog.md); các lựa chọn của Owner: [remediation/decisions.md](remediation/decisions.md).

## 9. Điều chưa kiểm và quyết định còn mở

Chưa kiểm được:
- Đường console (passphrase) trên macOS và Linux; `DockerSandboxRuntime` chạy thật.
- Hook Claude Code chạy thật; `mcp.json` trong Cursor thật (trang tài liệu Cursor chuyển hướng sang `docs.grok.com`).
- Hook Kiro trên bản Kiro khác; mã 1 ở `PreToolUse` chưa thử.

Còn mở, theo dõi sau khi vào `main`:
- **OD-3 giấy phép (tiêu chí 17.4, BL-14) — Đã chốt (2026-12-08):** Owner chọn Phương án B — gỡ badge `License: MIT` khỏi `README.md` (giữ toàn quyền mặc định, chưa gắn tệp `LICENSE`).
- Backlog: BL-07 đã sửa ở task 18.3. Đợt 1 sau 0.4.0 (BL-02, BL-03, BL-04 một phần, BL-05, BL-08, BL-13, BL-21 một phần, BL-23, N2 và N3 của BL-06) đã sửa ở nhánh `fix/backlog-post-0.4.0` và vào nhánh release qua PR #1 (chi tiết và mã commit: [remediation/backlog.md](remediation/backlog.md)). Sau đó: BL-24 (`door_type` của CR do bên tạo tự khai) và BL-25 (phân loại Type-1 của kế hoạch phụ thuộc hai danh sách do model điền) đã sửa ở nhánh `fix/door-classification` (v0.5.0). Đợt Phần 1 trên nhánh `fix/backlog-part1-waves` đã sửa xong BL-26 (M1–M6, LOW-1..6), N1 của BL-06, BL-04 phần b, và BL-18 (mã lỗi miền LLM/Sandbox/Watchdog + gỡ `BLE001` ở `cli.py`). Còn mở trong backlog remediation: BL-17 (6 artifact JSON tự do theo lựa chọn Owner), BL-21 phương án a (chủ động giữ `dlp=False` kèm canary).
