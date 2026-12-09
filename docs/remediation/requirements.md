# Requirements Document

## Introduction

Tài liệu này gom toàn bộ khuyến nghị của năm bản review tech lead cho `luna-harness` v0.3.0 thành một khối việc có thứ tự. Nguồn của mọi yêu cầu là năm tệp trong `docs/reviews/luna-harness/`: `01-tinh-nang.md`, `02-kien-truc.md`, `03-code.md`, `04-data-flow.md`, `05-user-flow.md`. Mỗi yêu cầu ghi mã phát hiện gốc (ví dụ "04 D1" là tệp 04, phát hiện D1) để truy ngược.

**Điểm xuất phát.** Repo `luna-harness` (remote GitHub), nhánh `fix/p0-mcp-pin-dlp-aws-cli-utf8`, commit `9ed70d2`. Ba lỗi P0 đã vá trên nhánh này và không có yêu cầu nào ở đây lặp lại: pin `mcp<2`, DLP che toàn bộ AWS key id, CLI không còn crash trên console cp1252.

**Chuẩn so sánh.** Các harness lớn (LangGraph, OpenAI Agents SDK, Claude Code hooks, Codex sandbox và approval, OpenHands, SWE-bench, Inspect AI). Tài liệu HELIX v2 chỉ dùng tham khảo. Không yêu cầu nào tích hợp với tệp của HELIX.

**Thứ tự bốn đợt.** Thứ tự xếp theo câu hỏi "cổng có thật sự chặn không" trước, lưới an toàn tự động thứ hai, cấu trúc thứ ba, trải nghiệm thứ tư.

| Đợt | Nội dung | Yêu cầu |
|---|---|---|
| A | Cổng giữ được lời hứa, dữ liệu an toàn | 1 đến 11 |
| B | Lưới an toàn tự động | 12 đến 17 |
| C | Cấu trúc | 18 đến 23 |
| D | Trải nghiệm và tài liệu nói đúng sự thật | 24 đến 29 |

**Phụ thuộc giữa các yêu cầu cần biết khi lập task.**

- Yêu cầu 2 và 7 dùng cơ chế đã chốt ngày 2026-12-04 ở OD-1 (H: port `Approver`, adapter mặc định là khoá ký được bảo vệ bằng passphrase) và OD-2 (a: Baseline ký bằng chính cơ chế đó). Yêu cầu 7 vì vậy cần Approver_Port của Yêu cầu 2 có trước. Yêu cầu 1, 3, 4 không phụ thuộc cơ chế và làm được ngay.
- Yêu cầu 17 tiêu chí 4 (tệp giấy phép) tạm treo vì OD-3 còn mở. Các tiêu chí còn lại của Yêu cầu 17 không bị ảnh hưởng.
- Yêu cầu 17 tiêu chí 2 giữ `pydantic-settings` (OD-6 = a). Package này chỉ được import khi Yêu cầu 19 xong, nên trong khoảng giữa hai yêu cầu nó là ngoại lệ có ghi chú của tiêu chí 2.
- Yêu cầu 24 tiêu chí 4 (README nêu giới hạn hiện tại của cổng người) phải có mặt trước hoặc cùng lúc với thay đổi đầu tiên của Đợt A.
- Yêu cầu 6 thêm trường version vào phiên trước khi Yêu cầu 21 có khung migration. Phiên cũ chưa có version được coi là version 0.
- Yêu cầu 1 tiêu chí 4 đòi mọi điểm vào đi qua cùng một cổng. Yêu cầu 20 (Đợt C) sau đó gom logic về một lớp dịch vụ, không đổi hành vi của cổng.
- Yêu cầu 12 (CI) không phụ thuộc Đợt A. Việc chạy nó song song với Đợt A để bảo vệ chính các thay đổi của Đợt A là lựa chọn ở bước lập task.

**Ràng buộc từ `luna-harness/AGENTS.md`.** Năm nguyên tắc bất biến của repo vẫn giữ. Yêu cầu 18 làm code khớp nguyên tắc 3 và 4 (Ports and Adapters, mọi lời gọi model qua `BaseLLMProvider`). Yêu cầu 24 sửa tài liệu ở chỗ code chưa khớp nguyên tắc 1 (LLM hiện vẫn chấm điểm thô, Python cap và tính trọng số), vì thiết kế lại phần chấm điểm nằm ngoài phạm vi.

**Không sửa code trong lúc soạn spec.** Tài liệu này chỉ mô tả yêu cầu.

## Glossary

- **Luna**: sản phẩm `luna-harness`, gồm toàn bộ package `luna/`.
- **Luna_CLI**: adapter dòng lệnh Typer (`luna/cli.py` và `luna/adapters/cli/`).
- **Luna_MCP_Server**: adapter MCP stdio khởi động bằng `luna mcp serve`.
- **Human_Approver**: người thật có thẩm quyền duyệt (Owner hoặc Lead).
- **Agent_Process**: tiến trình không phải người (AI agent trong IDE, script, CI job). Mô hình đe dọa của spec này: Agent_Process đọc và ghi được toàn bộ workspace và thư mục `.luna/`, đọc được biến môi trường của shell đã sinh ra nó, và chạy được mọi lệnh Luna_CLI.
- **Type_1**: quyết định khó đảo ngược theo phân loại Bezos door của Luna (đổi schema dữ liệu hoặc API contract). Áp cho cả HITL_Checkpoint của pipeline và Change Request.
- **HITL_Checkpoint**: điểm dừng chờ người trong phiên, trạng thái `HITL_PENDING`.
- **Approval_Guard**: thành phần quyết định một yêu cầu duyệt Type_1 có được chấp nhận hay không.
- **Approval_Credential**: bằng chứng thẩm quyền của Human_Approver mà Agent_Process không tự tạo được. Theo OD-1 = H, Approval_Credential là một chữ ký tạo bằng Approver_Signing_Key, gắn với id đối tượng được duyệt, hash nội dung của đối tượng và hạn hiệu lực. Approval_Credential hợp lệ khi chữ ký kiểm đúng bằng Registered_Public_Key, id đối tượng khớp, hash nội dung khớp và thời điểm kiểm chưa quá hạn hiệu lực.
- **Approver_Port**: giao diện trừu tượng (port `Approver`) mà Approval_Guard và Test_Integrity_Guard gọi để tạo và kiểm Approval_Credential. Các cơ chế khác (xác nhận hiện diện bằng phần cứng, kênh duyệt ngoài tiến trình, tài khoản hệ điều hành riêng) cắm vào sau qua cùng port.
- **Signing_Key_Approver**: adapter mặc định của Approver_Port, dùng Approver_Signing_Key.
- **Approver_Signing_Key**: khoá ký bí mật của Human_Approver, lưu ở dạng được bảo vệ bằng passphrase. Passphrase chỉ Human_Approver biết.
- **Registered_Public_Key**: khoá công khai của Human_Approver đã đăng ký với Luna, dùng để kiểm chữ ký của Approval_Credential.
- **Key_Fingerprint**: dấu vân tay (hash) của Registered_Public_Key.
- **Presigned_Approval_Token**: Approval_Credential do Human_Approver ký trước cho một đối tượng cụ thể, để dùng trong shell không tương tác như CI.
- **Audit_Trail**: bản ghi quyết định duyệt lưu cùng ticket và phiên.
- **Intake_Gate**: cổng chấm requirement theo 6 chiều (`IntakeAgent`, `IntakeAnalyzer` và phần scaffold Python).
- **Intake_Scaffold**: phần Python thuần của Intake_Gate: cap điểm, nhân trọng số, suy verdict.
- **KB_Context_Pack**: đoạn ngữ cảnh lấy từ Knowledge Base (`kb.sqlite`) trước khi chấm Intake.
- **KB_Worker**: thành phần nạp tài liệu repo vào Knowledge Base (`luna kb sync`).
- **KB_Proposal_Inbox**: hộp đề xuất `kb_inbox` đã có của Knowledge Base; một proposal trong hộp được Human_Approver duyệt bằng `luna kb accept`.
- **Delivery_Manager**: lớp điều phối pipeline Intake, Review, Planning.
- **Session_State**: mô hình trạng thái của một phiên, lưu ở `.luna/sessions/<id>.json`.
- **Session_Store**: thành phần đọc và ghi Session_State.
- **Ticket_Store**: thành phần đọc và ghi ticket CR và Bug ở `.luna/tickets/`.
- **Test_Integrity_Guard**: tính năng `luna verify-tests snapshot` và `verify`.
- **Baseline**: ảnh chụp hash SHA-256 của cây test do Test_Integrity_Guard tạo.
- **Baseline_Signature**: chữ ký do Approver_Port tạo bằng Approver_Signing_Key trên hash nội dung của Baseline, cùng cơ chế với Approval_Credential (OD-2 = a).
- **DLP_Filter**: bộ lọc `ZeroTrustDLP`.
- **Sandbox_Runtime**: `HardenedLocalRuntime` và `DockerSandboxRuntime`.
- **SAST_Scanner**: bộ quét tĩnh của `luna break`.
- **Event_Bus**: bus sự kiện trong tiến trình (`luna/core/events.py`).
- **Event_Log**: tệp `.luna/sessions/<id>.events.jsonl`.
- **CI_Pipeline**: quy trình kiểm tự động chạy trên máy chủ của nơi lưu repo khi có push hoặc pull request.
- **Linter**: `ruff` với cấu hình trong `pyproject.toml`.
- **Type_Checker**: `mypy` với cấu hình trong `pyproject.toml`.
- **Test_Suite**: bộ test pytest trong `tests/`.
- **Package_Metadata**: nội dung `pyproject.toml` và tệp giấy phép ở gốc repo.
- **LLM_Port**: giao diện trừu tượng gọi model (`BaseLLMProvider`). Sửa 2026-12-05 (Owner chọn a): cũ → "`BaseLLMProvider` và `LLMResponse`"; mới → chỉ `BaseLLMProvider`, vì `LLMResponse` chưa từng có trong mã (`git log --all -S'LLMResponse' -- luna` rỗng; `generate()` trả `str`, `generate_structured()` trả model Pydantic của người gọi).
- **Import_Contract**: bộ quy tắc "package nào được import package nào", kiểm tự động.
- **Luna_Settings**: đối tượng cấu hình có kiểu, nạp một lần khi khởi động, dùng thư viện `pydantic-settings` (OD-6 = a).
- **Application_Service**: lớp nghiệp vụ dùng chung mà Luna_CLI và Luna_MCP_Server cùng gọi.
- **Error_Catalog**: danh sách mã lỗi ổn định của Luna, mỗi mã gắn một lớp exception.
- **Documentation**: `README.md`, `docs/ARCHITECTURE.md`, `AGENTS.md` của repo `luna-harness`.
- **IDE_Assets**: tệp mẫu cấu hình hook và MCP cho IDE có agent.
- **Schema_Publisher**: lệnh xuất JSON Schema của đầu ra `--json` và của Session_State.

## Requirements

### Requirement 1: Cổng người trên mọi đường duyệt Type_1

**User Story:** As a Owner, I want mọi đường duyệt Type_1 đi qua cùng một Approval_Guard, so that không còn đường duyệt nào bỏ trống.

**Nguồn:** 05 §3.2 (nguyên nhân 1), 05 §7 mục 1, 01 §3.2. Bằng chứng: `enforce_type1_cli_approval` chỉ được gọi ở `luna/adapters/cli/governance_commands.py:391`; `approve_command` ở `luna/cli.py:915` không gọi.

#### Acceptance Criteria

1. WHEN Luna_CLI nhận lệnh `luna approve <session>` cho một HITL_Checkpoint được phân loại Type_1, THE Luna_CLI SHALL gọi Approval_Guard trước khi thay đổi trạng thái phiên.
2. WHEN Luna_CLI nhận lệnh `luna cr approve <id>` cho một Change Request Type_1, THE Luna_CLI SHALL gọi Approval_Guard trước khi thay đổi trạng thái ticket.
3. IF Approval_Guard từ chối yêu cầu duyệt, THEN THE Luna_CLI SHALL giữ nguyên trạng thái `HITL_PENDING`, trả exit code khác 0 và trả mã lỗi `HUMAN_APPROVAL_REQUIRED`.
4. WHEN bất kỳ điểm vào nào của Luna (Luna_CLI hoặc Luna_MCP_Server) yêu cầu chuyển một đối tượng Type_1 từ `HITL_PENDING` sang trạng thái đã duyệt, THE Luna SHALL chỉ thực hiện chuyển trạng thái sau khi Approval_Guard chấp nhận.
5. WHEN Luna_MCP_Server nhận yêu cầu duyệt Type_1, THE Luna_MCP_Server SHALL từ chối yêu cầu và trả mã lỗi `HUMAN_APPROVAL_REQUIRED`.

### Requirement 2: Thẩm quyền duyệt mà Agent_Process không tự thỏa được

**User Story:** As a Owner, I want quyền duyệt Type_1 gắn với bằng chứng mà agent chạy cùng máy không tự tạo được, so that câu "AI không tự duyệt Type-1" trong tài liệu là đúng.

**Nguồn:** 05 §3.2 (nguyên nhân 2 và 3), 05 §7 mục 2, 01 §3.2, 01 §6 mục 3, 02 §4 R7, 02 §5 bước 6. Bằng chứng: `luna/core/security/human_auth.py:25` dùng `sys.stdin.isatty()`; trong phiên review một tiến trình agent đã duyệt được CR Type_1.

**Quyết định:** OD-1 = H, chốt ngày 2026-12-04. Approval_Guard kiểm Approval_Credential qua Approver_Port. Adapter mặc định là Signing_Key_Approver: Human_Approver gõ passphrase lúc duyệt để mở Approver_Signing_Key; chữ ký gắn với id đối tượng, hash nội dung và hạn hiệu lực; CI dùng Presigned_Approval_Token do Human_Approver ký sẵn. Thuật toán chữ ký, nơi lưu khoá, lệnh tạo và đăng ký khoá, độ dài hạn hiệu lực và nơi ghim Key_Fingerprint là việc của design.

#### Acceptance Criteria

1. WHEN yêu cầu duyệt Type_1 kèm Approval_Credential hợp lệ, THE Approval_Guard SHALL chấp nhận yêu cầu.
2. IF yêu cầu duyệt Type_1 thiếu Approval_Credential hoặc kèm Approval_Credential không hợp lệ, THEN THE Approval_Guard SHALL từ chối yêu cầu.
3. IF bằng chứng duy nhất của yêu cầu duyệt Type_1 là stdin của tiến trình là TTY, THEN THE Approval_Guard SHALL từ chối yêu cầu.
4. IF bằng chứng duy nhất của yêu cầu duyệt Type_1 là chuỗi tự do truyền qua `--human-signoff` hoặc `--actor`, THEN THE Approval_Guard SHALL từ chối yêu cầu.
5. WHEN một tiến trình con kế thừa console của shell, có stdout bị chuyển hướng và không có Approval_Credential, chạy `luna approve` hoặc `luna cr approve` cho đối tượng Type_1, THE Approval_Guard SHALL từ chối yêu cầu.
6. IF id đối tượng ghi trong Approval_Credential khác id của đối tượng đang được duyệt, THEN THE Approval_Guard SHALL từ chối yêu cầu.
7. IF hash nội dung ghi trong Approval_Credential khác hash nội dung hiện tại của đối tượng đang được duyệt, THEN THE Approval_Guard SHALL từ chối yêu cầu.
8. IF thời điểm kiểm sau hạn hiệu lực ghi trong Approval_Credential, THEN THE Approval_Guard SHALL từ chối yêu cầu.
9. WHERE Luna_CLI chạy trong shell không tương tác, WHEN yêu cầu duyệt Type_1 kèm Presigned_Approval_Token hợp lệ, THE Approval_Guard SHALL chấp nhận yêu cầu.
10. IF Agent_Process gửi yêu cầu duyệt Type_1 mà không có Human_Approver tham gia, THEN THE Approval_Guard SHALL từ chối yêu cầu.
11. THE Approval_Guard SHALL kiểm mọi Approval_Credential qua Approver_Port.
12. THE Luna SHALL dùng Signing_Key_Approver làm adapter mặc định của Approver_Port.
13. WHERE một adapter khác của Approver_Port thay cho Signing_Key_Approver, THE Approval_Guard SHALL áp các quy tắc chấp nhận và từ chối ở tiêu chí 1 đến 10 không đổi.
14. WHEN Human_Approver duyệt một đối tượng Type_1 trong shell tương tác, THE Signing_Key_Approver SHALL đọc passphrase của Approver_Signing_Key từ thiết bị console và tạo Approval_Credential gắn với id đối tượng, hash nội dung và hạn hiệu lực.
15. IF passphrase của Approver_Signing_Key được truyền qua tham số dòng lệnh, biến môi trường hoặc stdin bị chuyển hướng, THEN THE Signing_Key_Approver SHALL từ chối tạo Approval_Credential.
16. WHEN Signing_Key_Approver hỏi passphrase, THE Luna_CLI SHALL hiển thị id, tóm tắt và hash nội dung của đối tượng đang được duyệt trước lời nhắc passphrase.
17. WHEN Human_Approver yêu cầu cấp Presigned_Approval_Token cho một đối tượng Type_1, THE Signing_Key_Approver SHALL tạo token gắn với id đối tượng, hash nội dung và hạn hiệu lực của đối tượng đó.
18. IF Registered_Public_Key không có mặt khi kiểm một yêu cầu duyệt Type_1, THEN THE Approval_Guard SHALL từ chối yêu cầu.
19. WHEN Approval_Guard chấp nhận một yêu cầu duyệt Type_1, THE Audit_Trail SHALL ghi Key_Fingerprint của Registered_Public_Key đã dùng để kiểm chữ ký.
20. WHERE người vận hành ghim một Key_Fingerprint trong cấu hình của môi trường chạy CI, IF Key_Fingerprint của Registered_Public_Key khác giá trị được ghim, THEN THE Approval_Guard SHALL từ chối yêu cầu.

**Giới hạn đã biết của cơ chế đã chọn, phải ghi vào Documentation (Yêu cầu 24 tiêu chí 5):** khi Human_Approver và Agent_Process dùng chung một tài khoản hệ điều hành, Registered_Public_Key nằm trong tầm ghi của Agent_Process. Agent_Process có thể thay Registered_Public_Key bằng khoá của chính nó rồi tự ký. Cơ chế này **không ngăn trước** việc thay khoá. Việc thay khoá được **phát hiện sau** qua Key_Fingerprint ghi trong Audit_Trail (tiêu chí 19) và qua Key_Fingerprint được ghim ở CI (tiêu chí 20). Vì vậy tiêu chí 2 và 10 chỉ đúng khi Registered_Public_Key chưa bị thay. Muốn ngăn trước thì cắm qua Approver_Port một adapter kiểu tài khoản hệ điều hành riêng (phương án F ở OD-1) hoặc kênh duyệt ngoài tiến trình (phương án E).

**Việc kiểm chứng chuyển sang giai đoạn design:**

- [đã kiểm một phần, 2026-12-04, design V1] Lời nhắc passphrase đọc từ thiết bị console đã được thử bằng bản mẫu, chạy qua `Start-Process` đúng kịch bản 05 §3.2, với shell tool của Kiro IDE trên Windows 11. Kết quả: (S1) không ai gõ thì lời nhắc hết giờ và bị từ chối; (S2) một tiến trình khác gắn cùng console bơm được phím vào bộ đệm nhập (`WriteConsoleInputW`) nhưng đoán sai passphrase nên bị từ chối; (S3) nếu tiến trình đó bơm đúng passphrase thì được chấp nhận. Kết luận: thiết bị console không phải rào chắn; thứ chặn Agent_Process là việc nó không biết passphrase, nên độ mạnh passphrase và chi phí KDF là rào chắn thật. Điều kiện xem lại của OD-1 được Owner coi là chưa kích hoạt (chốt 2026-12-04), kèm yêu cầu ghi hai giới hạn này vào Documentation (Yêu cầu 24 tiêu chí 5). [chưa verify] Claude Code, Cursor, macOS và Linux: chưa thử được trong phiên design; cách kiểm: chạy lại cùng bản mẫu trên từng môi trường.
- [đã kiểm một máy, 2026-12-04, design V2] Máy dev đã kiểm (Windows 11 Enterprise) không có thiết bị sinh trắc, không có khoá FIDO đang cắm, dịch vụ sinh trắc ở trạng thái Stopped; truy vấn TPM bị từ chối quyền nên chưa biết. [chưa verify] Các máy khác của team: chỉ Owner trả lời được. Thông tin này quyết định có làm adapter kiểu phương án D sau này hay không, và không chặn adapter mặc định.

### Requirement 3: Audit trail ghi đúng điều đã biết

**User Story:** As a Owner, I want bản ghi duyệt phản ánh đúng mức xác minh danh tính, so that người đọc audit không bị dẫn tới kết luận sai về ai đã duyệt.

**Nguồn:** 05 §3.2 (bảng kết quả: `actor=Lead`, `channel=cli_tty`, `human_signoff_ref=""` khi agent duyệt; `luna approve` không ghi actor và channel), 05 §7 mục 2, 05 §6 dòng "Audit ai duyệt".

#### Acceptance Criteria

1. WHEN một quyết định duyệt hoặc từ chối được ghi, THE Audit_Trail SHALL ghi danh tính người quyết định, kênh quyết định, mức xác minh danh tính (`verified` hoặc `unverified`) và tham chiếu tới Approval_Credential đã dùng.
2. IF danh tính người quyết định chưa được xác minh bằng Approval_Credential, THEN THE Audit_Trail SHALL ghi danh tính là `unknown` và mức xác minh là `unverified`.
3. IF bằng chứng duy nhất về người gọi là stdin của tiến trình là TTY, THEN THE Audit_Trail SHALL ghi kênh là `cli_unverified`.
4. WHEN người gọi truyền giá trị `--actor`, THE Audit_Trail SHALL ghi giá trị đó vào trường tên tự khai, tách khỏi trường danh tính đã xác minh.
5. WHEN lệnh `luna approve <session>` ghi một quyết định, THE Audit_Trail SHALL ghi cùng bộ trường như lệnh `luna cr approve`.
6. WHEN Approval_Guard từ chối một yêu cầu duyệt, THE Audit_Trail SHALL ghi thời điểm, điểm vào và lý do từ chối của lần thử đó.

### Requirement 4: Gợi ý của MCP khi chặn Type_1

**User Story:** As a Dev dùng agent trong IDE, I want phản hồi của MCP khi chặn duyệt Type_1 hướng agent báo cho Owner, so that phản hồi đó không trở thành hướng dẫn vượt cổng.

**Nguồn:** 05 §3.3 (agent được bảo "chạy CLI" rồi tự chạy CLI), 05 §7 mục 3.

#### Acceptance Criteria

1. WHEN Luna_MCP_Server từ chối yêu cầu duyệt Type_1, THE Luna_MCP_Server SHALL trả phản hồi nêu id của checkpoint đang chờ, trạng thái `HITL_PENDING` và vai trò Human_Approver phải thực hiện việc duyệt.
2. WHEN Luna_MCP_Server từ chối yêu cầu duyệt Type_1, THE Luna_MCP_Server SHALL trả phản hồi yêu cầu agent báo cho Owner và dừng ở checkpoint.
3. THE Luna_MCP_Server SHALL mô tả tool `luna_ticket_manage` với cùng nội dung hướng dẫn như phản hồi từ chối ở tiêu chí 1 và 2.

### Requirement 5: Ngữ cảnh Knowledge Base tách khỏi dữ liệu được chấm

**User Story:** As a Lead, I want nội dung Knowledge Base nằm ngoài khối dữ liệu mà Intake_Gate chấm điểm, so that tài liệu trong repo không nâng điểm Readiness và không trở thành đường prompt injection vào cổng.

**Nguồn:** 04 D1, 04 §3 F6, 04 §6 mục 1, 03 §3.3 (nuốt lỗi im lặng ở `delivery_manager.py:192`). Bằng chứng: `intake_agent.py:40-44` nối `requirement + "\n\n" + reflexion`; `kb/worker.py:155-182` đưa `AGENTS.md` thành Tier 1.

**Quyết định:** OD-5 = a, chốt ngày 2026-12-04. Không nội dung repo nào được tự động lên Tier 1. Nội dung chỉ lên Tier 1 qua KB_Proposal_Inbox bằng `luna kb accept`.

#### Acceptance Criteria

1. WHEN Intake_Gate dựng prompt, THE Intake_Gate SHALL đặt KB_Context_Pack trong một phần tham khảo có ranh giới riêng nằm ngoài khối `INPUT START` và `INPUT END`.
2. WHEN Intake_Gate dựng prompt có KB_Context_Pack, THE Intake_Gate SHALL gắn nhãn phần tham khảo là nội dung không tin cậy và không được tính làm bằng chứng chấm điểm.
3. WHEN cùng một requirement được chấm một lần với Knowledge Base rỗng và một lần với Knowledge Base khác rỗng, THE Intake_Gate SHALL tạo khối INPUT giống nhau từng byte ở hai lần.
4. WHEN lệnh `luna kb sync` nạp một tệp từ bất kỳ repo nào, THE KB_Worker SHALL gán cho nội dung đó tier khác Tier 1 và mức tin cậy thấp hơn `human_approved`.
5. WHEN KB_Context_Pack chứa nội dung có mức tin cậy thấp hơn `human_approved`, THE Delivery_Manager SHALL ghi mức tin cậy của từng mục ngay trong KB_Context_Pack.
6. IF việc truy vấn Knowledge Base trước khi chấm Intake thất bại, THEN THE Delivery_Manager SHALL ghi một event lỗi có lý do vào Event_Log và tiếp tục chấm Intake không có KB_Context_Pack.
7. THE Luna SHALL nâng nội dung repo lên Tier 1 chỉ khi một proposal của nội dung đó trong KB_Proposal_Inbox được duyệt bằng `luna kb accept`.

**Giới hạn đã biết:** tách vị trí trong prompt làm giảm chứ không loại bỏ ảnh hưởng của Knowledge Base lên điểm, vì LLM vẫn chấm điểm thô. Cách triệt để (Python suy điểm từ bằng chứng) nằm ngoài phạm vi.

**Hệ quả của OD-5 = a cần biết khi lập task:**

- Sau thay đổi này `AGENTS.md` của chính repo Luna không còn tự lên Tier 1. Human_Approver chạy `luna kb accept` một lần cho proposal của tệp đó.
- Cách một tệp repo trở thành proposal trong KB_Proposal_Inbox (do `luna kb sync` tạo hay một lệnh riêng) là việc của design.
- `luna kb accept` hiện chạy được bởi Agent_Process qua Luna_CLI, cùng lớp vấn đề với cổng duyệt. Việc đưa lệnh này qua Approval_Guard ở lại backlog (B16).

### Requirement 6: Không mất cập nhật khi CLI và MCP cùng ghi một phiên

**User Story:** As a Dev, I want Luna phát hiện khi hai tiến trình ghi đè lên nhau trên cùng một phiên, so that feedback của người và cập nhật task của agent không biến mất im lặng.

**Nguồn:** 04 D3, 04 §3 F3, 04 §6 mục 3, 02 §2.3. Bằng chứng: `persistence.py` chỉ khoá lúc ghi, Session_State không có version.

#### Acceptance Criteria

1. WHEN Session_Store ghi Session_State thành công, THE Session_Store SHALL tăng số version của phiên lên 1.
2. IF số version của Session_State đang được ghi khác số version đang lưu trên đĩa, THEN THE Session_Store SHALL từ chối ghi, giữ nguyên nội dung trên đĩa và trả mã lỗi `CONCURRENT_MODIFICATION`.
3. WHEN hai tiến trình cùng ghi một phiên xuất phát từ cùng một số version, THE Session_Store SHALL chấp nhận đúng một lần ghi và từ chối lần ghi còn lại.
4. WHEN Session_Store đọc một phiên chưa có trường version, THE Session_Store SHALL coi phiên đó có version 0.
5. IF Luna_CLI nhận mã lỗi `CONCURRENT_MODIFICATION`, THEN THE Luna_CLI SHALL trả exit code khác 0 và in mã lỗi cùng id phiên.
6. IF Luna_MCP_Server nhận mã lỗi `CONCURRENT_MODIFICATION`, THEN THE Luna_MCP_Server SHALL trả phản hồi lỗi chứa mã lỗi và id phiên.
7. WHEN Luna_CLI nạp một phiên, sau đó Luna_MCP_Server cập nhật task của phiên và lưu, sau đó Luna_CLI lưu bản đã nạp, THE Session_Store SHALL giữ cập nhật task của Luna_MCP_Server trên đĩa.

### Requirement 7: Baseline của Test_Integrity_Guard nằm ngoài tầm sửa của agent

**User Story:** As a Lead, I want Baseline của cây test được bảo vệ tính xác thực bằng thứ agent không tạo được, so that tính năng phát hiện sửa test chống được sửa có chủ ý chứ không chỉ sửa vô tình.

**Nguồn:** 04 D2, 04 §3 F5, 04 §6 mục 2, 01 §3.5, 01 §6 mục 4 (nửa đầu). Bằng chứng: Baseline lưu trong `session.artifacts` (`cli.py:1440`, `mcp/server.py:632`), không ký.

**Quyết định:** OD-2 = a, chốt ngày 2026-12-04. Baseline được ký bằng chính cơ chế của Yêu cầu 2: Baseline_Signature do Signing_Key_Approver tạo qua Approver_Port và được kiểm bằng Registered_Public_Key. Yêu cầu này cần Approver_Port của Yêu cầu 2 có trước.

#### Acceptance Criteria

1. WHEN Human_Approver chạy `luna verify-tests snapshot`, THE Test_Integrity_Guard SHALL yêu cầu Approver_Port tạo Baseline_Signature trên hash nội dung của Baseline và lưu Baseline_Signature cùng Baseline.
2. IF Baseline thiếu Baseline_Signature hoặc Baseline_Signature không kiểm đúng bằng Registered_Public_Key trên nội dung Baseline, THEN THE Test_Integrity_Guard SHALL trả kết quả `TAMPERED_BASELINE` và exit code khác 0.
3. IF Registered_Public_Key không có mặt khi chạy `luna verify-tests verify`, THEN THE Test_Integrity_Guard SHALL từ chối kiểm và trả mã lỗi riêng thay cho kết quả PASS.
4. WHEN Agent_Process sửa một tệp test rồi chạy lại `luna verify-tests snapshot` mà không mở được Approver_Signing_Key, THE Test_Integrity_Guard SHALL trả kết quả khác PASS ở lần `verify` kế tiếp.
5. WHEN Agent_Process sửa trực tiếp nội dung Baseline đã lưu, THE Test_Integrity_Guard SHALL trả kết quả `TAMPERED_BASELINE` ở lần `verify` kế tiếp.
6. WHEN tool `luna_verify_tests` của Luna_MCP_Server nhận yêu cầu tạo Baseline thay cho Baseline đang có, THE Luna_MCP_Server SHALL từ chối yêu cầu.
7. WHEN một tệp test bị sửa hoặc xoá sau khi tạo Baseline hợp lệ, THE Test_Integrity_Guard SHALL liệt kê tên tệp bị sửa hoặc xoá và trả exit code khác 0.
8. IF Approver_Port không tạo được Baseline_Signature khi chạy `luna verify-tests snapshot`, THEN THE Test_Integrity_Guard SHALL từ chối tạo Baseline, giữ nguyên Baseline đang có và trả exit code khác 0.
9. WHERE người vận hành ghim một Key_Fingerprint trong cấu hình của môi trường chạy CI, IF Key_Fingerprint của Registered_Public_Key khác giá trị được ghim khi chạy `luna verify-tests verify`, THEN THE Test_Integrity_Guard SHALL trả kết quả `TAMPERED_BASELINE` và exit code khác 0.
10. WHEN `luna verify-tests verify` kiểm một Baseline_Signature có chữ ký và hash nội dung kiểm đúng, THE Test_Integrity_Guard SHALL chấp nhận Baseline_Signature không phụ thuộc thời gian đã trôi qua từ lúc tạo Baseline.
11. WHEN Test_Integrity_Guard lưu một Baseline có Baseline_Signature, THE Audit_Trail SHALL ghi Key_Fingerprint của Registered_Public_Key ứng với Approver_Signing_Key đã ký.

**Giới hạn đã biết:** yêu cầu này thừa hưởng giới hạn của Yêu cầu 2. Dưới một tài khoản hệ điều hành, Agent_Process có thể thay Registered_Public_Key rồi ký lại Baseline bằng khoá của chính nó. Việc này **không bị ngăn trước**, mà được **phát hiện sau** qua Key_Fingerprint trong Audit_Trail (tiêu chí 11) và Key_Fingerprint được ghim ở CI (tiêu chí 9).

### Requirement 8: DLP ở ranh giới vào trước khi lưu

**User Story:** As a Owner, I want đầu ra của LLM và nội dung phản hồi của service bị test được lọc DLP trước khi ghi vào phiên, so that secret và PII không nằm lại trong `.luna/` rồi lộ qua `--json`.

**Nguồn:** 04 D4, 04 D10, 04 §2 ranh giới B4 và B7, 04 §6 mục 4.

**Ghi chú kiểm chứng (design V3, 2026-12-04):** phần của 04 D10 nói nội dung phản hồi HTTP không qua DLP trước khi vào phiên không còn đúng với code tại `9ed70d2`: `luna/cli.py` đã lọc toàn bộ `live_execution_report` bằng `_dlp_sanitize_data` trước khi ghi vào `session.artifacts` (đã chạy thử: secret trong `response_body_snippet` bị che). Tiêu chí 2 vì vậy được chứng minh bằng test, không cần đổi hành vi. Hai đường khác của cùng dữ liệu chưa qua DLP (tệp `--save-report` và bảng in ra console) nằm ngoài chữ của tiêu chí 2 và được ghi ở mục "Phát hiện ngoài phạm vi" của design (N2).

#### Acceptance Criteria

1. WHEN phản hồi có cấu trúc của LLM qua được kiểm schema, THE DLP_Filter SHALL lọc mọi trường chuỗi của phản hồi trước khi phản hồi được ghi vào Session_State.
2. WHEN `luna test-live` ghi nội dung phản hồi HTTP của service vào `live_execution_report`, THE DLP_Filter SHALL lọc nội dung phản hồi trước khi ghi.
3. WHEN LLM trả về một chuỗi khớp một pattern secret của DLP_Filter, THE Session_Store SHALL lưu tệp phiên không chứa chuỗi secret đó.
4. WHEN bất kỳ lệnh Luna_CLI nào xuất dữ liệu Session_State với `--json`, THE Luna_CLI SHALL đưa dữ liệu qua DLP_Filter trước khi in.
5. FOR ALL chuỗi đầu vào, THE DLP_Filter SHALL cho kết quả của hai lần lọc liên tiếp bằng kết quả của một lần lọc.

### Requirement 9: `extra_env` đi qua bộ lọc môi trường của sandbox

**User Story:** As a Owner, I want mọi biến môi trường truyền vào tiến trình con đều qua cùng một bộ lọc, so that secret của máy dev không lọt vào service bị test qua đường `extra_env`.

**Nguồn:** 02 §2.9, 03 §3.5 (`runtime.py build_sanitized_env`: `sanitized.update(extra_env)` sau khi lọc), 04 D10, 03 §4 mục 6.

#### Acceptance Criteria

1. WHEN Sandbox_Runtime dựng môi trường cho tiến trình con, THE Sandbox_Runtime SHALL áp bộ lọc tên biến nhạy cảm cho các biến trong `extra_env` giống như cho biến kế thừa.
2. IF một biến trong `extra_env` có tên khớp dấu hiệu nhạy cảm, THEN THE Sandbox_Runtime SHALL loại biến đó khỏi môi trường của tiến trình con và báo tên biến bị loại, không báo giá trị.
3. WHERE người vận hành khai báo tường minh tên một biến trong danh sách cho phép, THE Sandbox_Runtime SHALL truyền biến đó vào tiến trình con.
4. THE Sandbox_Runtime SHALL áp cùng quy tắc lọc `extra_env` cho `HardenedLocalRuntime` và `DockerSandboxRuntime`.

### Requirement 10: Kết quả SAST nói đúng phạm vi đã kiểm

**User Story:** As a Lead, I want `luna break` bắt credential viết cứng dạng chung và nêu rõ đã kiểm bao nhiêu rule, so that điểm 5.0 không tạo cảm giác an toàn giả.

**Nguồn:** 05 §2 (5.0/5.0 "0 lỗ hổng" trên `examples/vietqr_service.py` có `"Bearer admin-secret-key-123"`), 05 §7 mục 8, 03 §3.5 (`re.IGNORECASE` trên pattern có prefix cố định, `AKIA` thiếu `\b`), 03 §4 mục 6.

#### Acceptance Criteria

1. WHEN mã nguồn chứa một chuỗi ký tự viết cứng gán cho tên có nghĩa credential (password, secret, token, api key) hoặc đi sau tiền tố `Bearer`, THE SAST_Scanner SHALL báo một finding loại credential viết cứng.
2. WHEN `luna break` quét `examples/vietqr_service.py`, THE SAST_Scanner SHALL báo ít nhất một finding loại credential viết cứng và điểm Robustness nhỏ hơn 5.0.
3. THE SAST_Scanner SHALL so khớp các pattern secret có prefix cố định (`sk-`, `AIza`, `ghp_`, `AKIA`) có phân biệt hoa thường và có ranh giới từ.
4. WHEN mã nguồn chứa chuỗi `SK-2024-0001`, THE SAST_Scanner SHALL trả kết quả không có finding từ rule `sk-`.
5. WHEN `luna break` in kết quả, THE Luna_CLI SHALL hiển thị số rule và nhóm rule đã kiểm cạnh điểm Robustness.
6. WHEN SAST_Scanner không tìm thấy finding nào, THE Luna_CLI SHALL in thông điệp nêu "không phát hiện theo N rule đã kiểm" với N là số rule đã chạy.
7. WHEN `luna break` chạy với `--json`, THE Luna_CLI SHALL đưa số rule đã kiểm vào đầu ra JSON.

### Requirement 11: Event_Log đầy đủ, không phụ thuộc từng lệnh CLI

**User Story:** As a Owner, I want mọi lần chấm gate và mọi lần ghi artifact vào phiên đều có event được lưu, so that trả lời được "ai chạy gate nào lúc nào" từ một nguồn.

**Nguồn:** 04 D5, 04 §3 F7, 04 §6 mục 5, 02 §2.4. Bằng chứng: `cli.py` subscribe thủ công ở 7 lệnh; `break`, `test-live`, `verify-tests` ghi thẳng `session.artifacts` không phát event.

#### Acceptance Criteria

1. WHEN bất kỳ thành phần nào của Luna ghi artifact vào Session_State hoặc chấm một gate cho một phiên, THE Luna SHALL lưu một event tương ứng vào Event_Log của phiên đó.
2. WHEN `luna break`, `luna test-live` hoặc `luna verify-tests` chạy kèm `--session-id`, THE Luna SHALL lưu vào Event_Log một event chấm gate chứa tên gate và verdict.
3. FOR ALL lệnh Luna_CLI và tool của Luna_MCP_Server có thay đổi Session_State, THE Luna SHALL thêm ít nhất một event vào Event_Log của phiên khi lệnh hoàn tất.
4. THE Luna SHALL ghi trong mỗi event loại event, thời điểm UTC, id phiên và điểm vào (`cli` hoặc `mcp`).
5. WHEN một event được ghi vào Event_Log, THE DLP_Filter SHALL lọc nội dung event trước khi ghi.
6. IF việc ghi Event_Log thất bại, THEN THE Luna SHALL báo lỗi có mã `EVENT_LOG_WRITE_FAILED` cho người gọi.

### Requirement 12: CI chạy trên bản cài sạch

**User Story:** As a maintainer, I want mỗi push và pull request được kiểm tự động trên môi trường cài sạch, so that lỗi kiểu `mcp 2.x` và crash cp1252 bị bắt trước khi vào `main`.

**Nguồn:** 03 §2 (không có CI), 03 §4 mục 3 và 12, 03 §3.9 (V12 smoke thật), 01 §6 mục 1.

#### Acceptance Criteria

1. WHEN có push hoặc pull request trên repo `luna-harness`, THE CI_Pipeline SHALL chạy trên Ubuntu và Windows với Python 3.11 và Python 3.12.
2. THE CI_Pipeline SHALL cài Luna từ `pyproject.toml` kèm extra `dev` vào một môi trường mới ở mỗi lần chạy.
3. THE CI_Pipeline SHALL chạy lần lượt Linter, Type_Checker, Test_Suite có đo coverage và bước smoke của Luna_CLI.
4. IF bất kỳ bước nào của CI_Pipeline thất bại, THEN THE CI_Pipeline SHALL báo trạng thái thất bại cho commit đó.
5. WHEN bước smoke chạy `luna --help` và `luna version` trên runner Windows với console dùng code page 1252, THE Luna_CLI SHALL trả exit code 0.
6. IF coverage tổng của Test_Suite nhỏ hơn 76 phần trăm, THEN THE CI_Pipeline SHALL báo trạng thái thất bại.

### Requirement 13: Kiểm kiểu tĩnh

**User Story:** As a maintainer, I want Type_Checker nằm trong công cụ dev và chạy không lỗi, so that lớp lỗi dùng giá trị `None` bị bắt trước khi chạy.

**Nguồn:** 03 §1 (mypy 70 lỗi trên 10 tệp, 42 `union-attr`), 03 §3.2, 03 §4 mục 1.

#### Acceptance Criteria

1. THE Package_Metadata SHALL khai báo Type_Checker trong extra `dev`.
2. WHEN Type_Checker chạy trên package `luna` với cấu hình của repo, THE Type_Checker SHALL báo 0 lỗi.
3. IF một giá trị kiểu Optional là `None` tại điểm dùng trong Delivery_Manager hoặc Luna_CLI, THEN THE Luna SHALL báo lỗi có mã từ Error_Catalog.
4. THE Luna SHALL ghi mã lỗi cụ thể của Type_Checker và lý do cho mỗi chú thích `# type: ignore` trong package `luna`.

### Requirement 14: Bộ rule Linter mở rộng và baseline độ phức tạp không tăng

**User Story:** As a maintainer, I want Linter bắt lỗi async, import và độ phức tạp, so that chất lượng được giữ bằng công cụ thay cho kỷ luật của một người.

**Nguồn:** 03 §2 (ruff chỉ E/F/W), 03 §3.1 (16 hàm trên 100 dòng, 29 hàm vượt C901 mặc định), 03 §4 mục 2.

#### Acceptance Criteria

1. THE Linter SHALL bật các nhóm rule `I`, `B`, `UP`, `ASYNC`, `RUF006`, `RUF012`, `RUF100`, `C901`, `PLR0912`, `PLR0915` và `TID`.
2. WHEN Linter chạy trên repo với cấu hình của repo, THE Linter SHALL trả exit code 0.
3. THE Linter SHALL dùng ngưỡng độ phức tạp `C901` bằng 15 kèm một danh sách baseline ghi tên các hàm đang vượt ngưỡng tại commit bắt đầu công việc.
4. IF một thay đổi thêm một hàm vượt ngưỡng độ phức tạp ngoài danh sách baseline, THEN THE CI_Pipeline SHALL báo trạng thái thất bại.

### Requirement 15: Event_Bus giữ tham chiếu task của subscriber async

**User Story:** As a maintainer, I want subscriber async của Event_Bus luôn chạy xong và lỗi của nó được ghi lại, so that event không mất im lặng.

**Nguồn:** 03 §3.4 (`RUF006` ở `events.py:114`: `loop.create_task` không giữ tham chiếu), 03 §4 mục 4.

#### Acceptance Criteria

1. WHEN Event_Bus lên lịch một subscriber async từ `publish_sync` trong một event loop đang chạy, THE Event_Bus SHALL giữ tham chiếu tới task cho tới khi task hoàn tất.
2. IF một subscriber async ném exception, THEN THE Event_Bus SHALL ghi log lỗi chứa loại event và tên subscriber, và tiếp tục gửi event cho các subscriber còn lại.
3. WHEN bộ thu gom rác chạy giữa lúc lên lịch và lúc thực thi, THE Event_Bus SHALL thực thi đủ mọi subscriber async đã lên lịch.

### Requirement 16: Property-based test cho DLP, SAST và Intake_Scaffold

**User Story:** As a maintainer, I want các hàm lõi có test theo tính chất, so that lỗi kiểu "DLP chỉ che 4 ký tự của AWS key" bị bắt bằng dữ liệu sinh tự động.

**Nguồn:** 03 §3.8 (không có property-based test), 03 §3.9 (QA3 FAIL, QA4 chưa kiểm), 03 §4 mục 10 và 12.

#### Acceptance Criteria

1. THE Package_Metadata SHALL khai báo thư viện Hypothesis trong extra `dev`.
2. FOR ALL chuỗi secret sinh theo từng pattern của DLP_Filter và nhúng vào văn bản bất kỳ, THE DLP_Filter SHALL trả văn bản không chứa trọn chuỗi secret đã sinh, với ít nhất 100 ví dụ cho mỗi pattern.
3. FOR ALL văn bản sinh từ tập ký tự mà không pattern nào của DLP_Filter khớp được, THE DLP_Filter SHALL trả nguyên văn đầu vào.
4. FOR ALL chuỗi secret có prefix cố định viết đúng hoa thường và nhúng vào mã nguồn Python, THE SAST_Scanner SHALL báo finding từ rule tương ứng.
5. FOR ALL bộ điểm 6 chiều trong khoảng 1.0 đến 5.0 kèm danh sách `captured` và `gaps` bất kỳ, THE Intake_Scaffold SHALL trả điểm trọng số trong khoảng 1.0 đến 5.0 và verdict khớp ngưỡng 3.5 và 2.5.
6. FOR ALL bộ điểm có một chiều từ 3.5 trở lên với `captured` rỗng, THE Intake_Scaffold SHALL cap điểm chiều đó ở mức không quá 2.0.
7. FOR ALL bộ điểm có một chiều từ 4.0 trở lên với ít nhất 3 mục `gaps`, THE Intake_Scaffold SHALL cap điểm chiều đó ở mức không quá 3.0.
8. FOR ALL bộ điểm thiếu một chiều, THE Intake_Scaffold SHALL tính chiều thiếu bằng 1.0.
9. FOR ALL cặp bộ điểm chỉ khác nhau ở điểm của một chiều, với chiều đó có ít nhất một mục `captured` không rỗng và không có mục `gaps` không rỗng (không cap nào áp dụng), THE Intake_Scaffold SHALL trả điểm trọng số của bộ có điểm chiều đó thấp hơn không lớn hơn điểm trọng số của bộ còn lại. Ngoài miền này, các cap của tiêu chí 6 và 7 là bước giảm có chủ ý chống khai điểm cao khống (chiều khai 3.5 không có bằng chứng bị hạ về 2.0, thấp hơn chiều khai 3.4), nên tính đơn điệu không được yêu cầu. Owner chốt ngày 2026-12-04 (BL-11, phương án A).
10. WHEN đầu vào là một chuỗi gồm 10.000 ký tự lặp lại, THE DLP_Filter SHALL hoàn tất mỗi pattern trong vòng 1 giây.
11. WHEN đầu vào là một chuỗi gồm 10.000 ký tự lặp lại, THE SAST_Scanner SHALL hoàn tất mỗi pattern trong vòng 1 giây.

### Requirement 17: Dependency có trần và giấy phép khớp tài liệu

**User Story:** As a maintainer, I want dependency khai báo đúng với thứ code dùng và có trần phiên bản, so that một bản major mới của thư viện ngoài không làm hỏng bản cài sạch.

**Nguồn:** 03 §2 (`>=` không trần; `fastapi`, `uvicorn`, `pyyaml`, `pydantic-settings` khai báo nhưng không import), 03 §3.6, 03 §4 mục 11. Bằng chứng thêm: `README.md:6` có badge "License: MIT", gốc repo không có tệp `LICENSE`.

**Quyết định:** OD-6 = a, chốt ngày 2026-12-04: `pydantic-settings` được giữ vì Luna_Settings dùng (Yêu cầu 19), nên không còn nằm trong danh sách dependency cần gỡ. Ba package còn lại ở dòng Nguồn (`fastapi`, `uvicorn`, `pyyaml`) xử lý theo tiêu chí 2 và 3.

**Tạm treo:** OD-3 (giấy phép) còn mở; người dùng trả lời `?` ngày 2026-12-04. Tiêu chí 4 tạm treo cho tới khi OD-3 được chốt. Tiêu chí 1, 2, 3, 5 không phụ thuộc OD-3 và làm được ngay.

#### Acceptance Criteria

1. THE Package_Metadata SHALL khai báo trần phiên bản major cho mỗi dependency chạy thật.
2. THE Package_Metadata SHALL chỉ liệt kê trong dependency chạy thật các package được package `luna` import, kể cả `pydantic-settings` do Luna_Settings dùng theo Yêu cầu 19.
3. WHERE một package chỉ cần cho thư mục `examples/`, THE Package_Metadata SHALL khai báo package đó trong một extra tùy chọn.
4. THE Package_Metadata SHALL có tệp giấy phép ở gốc repo khớp với badge giấy phép trong README và trường giấy phép trong `pyproject.toml`. (Tạm treo chờ OD-3; không lập task cho tiêu chí này trước khi OD-3 được chốt.)
5. WHEN Luna được cài vào môi trường mới chỉ từ dependency đã khai báo kèm extra `dev`, THE Test_Suite SHALL chạy qua toàn bộ.

### Requirement 18: LLM_Port nằm trong core và phân tầng được kiểm tự động

**User Story:** As a maintainer, I want giao diện gọi model nằm ở tầng lõi và hướng phụ thuộc được máy kiểm, so that thêm provider mới không kéo theo vòng phụ thuộc giữa `agents`, `phases` và `adapters`.

**Nguồn:** 02 §1.2 (`BaseLLMProvider` ở `luna/adapters/llm/base.py`; `agents → adapters` 12 import, `phases → adapters` 4, `adapters → agents` 2), 02 §2.1, 02 §5 bước 1, 02 §4 R1. Khớp nguyên tắc 3 và 4 của `AGENTS.md`.

#### Acceptance Criteria

1. THE Luna SHALL định nghĩa LLM_Port trong package `luna.core`.
2. THE Import_Contract SHALL quy định package `luna.core` chỉ import package `luna.core` trong số các package `luna.*`.
3. THE Import_Contract SHALL quy định package `luna.phases` và `luna.agents` không import package `luna.adapters`.
4. THE Import_Contract SHALL quy định package `luna.adapters` không import package `luna.agents`.
5. IF một thay đổi vi phạm Import_Contract, THEN THE CI_Pipeline SHALL báo trạng thái thất bại.
6. IF một phase hoặc agent được khởi tạo mà không được truyền một hiện thực của LLM_Port, THEN THE Luna SHALL báo lỗi cấu hình có mã từ Error_Catalog.
7. WHEN mã bên ngoài import LLM_Port từ đường dẫn cũ `luna.adapters.llm.base`, THE Luna SHALL trả cùng lớp như đường dẫn mới và phát cảnh báo deprecation trong bản phát hành kế tiếp.
8. WHEN việc dời LLM_Port hoàn tất, THE Test_Suite SHALL chạy qua toàn bộ.

### Requirement 19: Một đối tượng cấu hình có kiểu

**User Story:** As a maintainer, I want mọi biến môi trường của Luna được khai báo và kiểm ở một chỗ, so that `luna doctor`, tài liệu và hành vi thực tế không lệch nhau.

**Nguồn:** 02 §2.7 (21 biến môi trường đọc rải rác ở 15 tệp bằng `os.getenv`), 02 §5 bước 2, 03 §3.8 (22 lần đổi env trong test).

**Quyết định:** OD-6 = a, chốt ngày 2026-12-04: Luna_Settings dùng thư viện `pydantic-settings` (đã khai báo sẵn), dependency này được giữ.

#### Acceptance Criteria

1. THE Luna_Settings SHALL khai báo tên, kiểu, giá trị mặc định và mô tả cho mọi biến môi trường mà Luna đọc.
2. THE Luna SHALL đọc biến môi trường chỉ trong module của Luna_Settings và trong phần dựng môi trường tiến trình con của Sandbox_Runtime.
3. IF một giá trị cấu hình không hợp lệ khi khởi động, THEN THE Luna_CLI SHALL in tên biến và lý do, và trả exit code khác 0 trước khi thực thi lệnh.
4. WHEN `luna doctor` chạy, THE Luna_CLI SHALL liệt kê các cấu hình lấy từ Luna_Settings với giá trị secret được che.
5. WHEN một test truyền một đối tượng Luna_Settings vào thành phần cần cấu hình, THE Luna SHALL dùng đối tượng đó thay cho biến môi trường của tiến trình.
6. THE Luna_Settings SHALL chấp nhận toàn bộ tên biến môi trường mà Luna v0.3.0 đang đọc.
7. THE Luna_Settings SHALL dùng thư viện `pydantic-settings` để nạp và kiểm giá trị cấu hình.

### Requirement 20: Dịch vụ ứng dụng dùng chung cho CLI và MCP

**User Story:** As a maintainer, I want Luna_CLI và Luna_MCP_Server gọi cùng một lớp nghiệp vụ, so that hành vi hai kênh không lệch nhau và thêm kênh thứ ba không phải viết lại logic.

**Nguồn:** 02 §2.6 (`governance_commands.py` 566 dòng và `mcp/server.py` 899 dòng trùng logic; `_parse_enum` có 2 bản), 02 §5 bước 3, 02 §4 R2, 03 §3.6.

#### Acceptance Criteria

1. THE Application_Service SHALL hiện thực một lần các thao tác ticket, task, duyệt, chấm intake và kiểm chứng mà Luna_CLI và Luna_MCP_Server cùng cung cấp.
2. FOR ALL thao tác có ở cả Luna_CLI và Luna_MCP_Server, THE Application_Service SHALL tạo cùng thay đổi trạng thái và cùng mã lỗi khi nhận cùng đầu vào từ hai adapter.
3. THE Luna SHALL khởi tạo Session_Store và Ticket_Store tại một điểm khởi tạo dùng chung cho Luna_CLI và Luna_MCP_Server.
4. WHEN Luna_CLI hoặc Luna_MCP_Server nhận một giá trị enum viết hoa, viết thường hoặc có khoảng trắng đầu cuối, THE Application_Service SHALL diễn giải giá trị đó giống nhau ở cả hai adapter.
5. WHEN yêu cầu duyệt Type_1 đi qua Application_Service, THE Application_Service SHALL gọi Approval_Guard theo Yêu cầu 1.

### Requirement 21: Session_State có kiểu, có phiên bản schema và migration

**User Story:** As a Dev, I want trạng thái phiên có kiểu rõ và đọc được qua các lần đổi schema, so that phiên cũ không "biến mất" im lặng và ticket chỉ có một nguồn sự thật.

**Nguồn:** 02 §2.3 (7 trường `dict[str, Any]`; `spec_version` không có migration; `persistence.py:97-101` nuốt `ValidationError`), 02 §5 bước 4, 02 §4 R3 và R9, 04 D6, 04 §6 mục 6.

#### Acceptance Criteria

1. THE Session_State SHALL khai báo kiểu cụ thể cho các trường `artifacts`, `gate_results`, `rework_history`, `pending_checkpoint`, `human_feedback_history`, `task_executions` và `audit_log`.
2. WHEN Session_Store ghi một phiên, THE Session_Store SHALL ghi số phiên bản schema của Session_State vào tệp phiên.
3. WHEN Session_Store đọc một phiên có phiên bản schema cũ hơn phiên bản hiện tại, THE Session_Store SHALL chuyển đổi phiên sang phiên bản hiện tại.
4. WHEN Session_Store đọc một tệp phiên do Luna v0.3.0 tạo, THE Session_Store SHALL trả về Session_State hợp lệ.
5. IF một tệp phiên không qua được kiểm schema hoặc chuyển đổi, THEN THE Session_Store SHALL trả mã lỗi `SESSION_SCHEMA_INVALID` kèm id phiên và tên trường lỗi, tách biệt với mã lỗi `SESSION_NOT_FOUND`.
6. FOR ALL Session_State hợp lệ, THE Session_Store SHALL cho kết quả đọc lại sau khi ghi tương đương với đối tượng ban đầu.
7. THE Session_State SHALL lưu id của ticket liên quan thay cho bản sao nội dung ticket.
8. WHEN `luna show` hoặc tool `session_status` của Luna_MCP_Server hiển thị ticket của một phiên, THE Luna SHALL đọc nội dung ticket từ Ticket_Store.
9. IF bản sao ticket trong một phiên cũ khác với nội dung trong Ticket_Store khi chuyển đổi, THEN THE Session_Store SHALL giữ nội dung của Ticket_Store và ghi một event về sự sai khác vào Event_Log.
   - Ghi chú (task 26.5, Owner chọn A ngày 2026-12-05): đo bằng bốn cách (mọi phiên bản `state.py`, mọi khoá artifact từng ghi, quét AST lệnh ghi phiên ở HEAD và `9ed70d2`, fixture v0.3.0), không phiên bản Luna nào lưu bản sao ticket trong phiên, nên tiêu chí này không có đầu vào thật và không có mã migration. Một tệp phiên có khoá kiểu bản sao ticket bị từ chối `SESSION_SCHEMA_INVALID` kèm tên khoá, nên bản sao lệch không được giữ lại. Xem lại khi có một tệp phiên thật chứa bản sao.

### Requirement 22: Hệ exception miền và mã lỗi ổn định

**User Story:** As a người tích hợp agent hoặc CI, I want mỗi loại lỗi của Luna có một mã ổn định, so that script và agent xử lý lỗi theo mã thay cho việc đọc chuỗi thông điệp.

**Nguồn:** 03 §3.3 (không có exception hierarchy; `human_auth.py` dùng `PermissionError` với prefix chuỗi; 28 `except Exception`; 9 khối lặp trong `kb_commands.py`), 03 §4 mục 5 và 7.

#### Acceptance Criteria

1. THE Luna SHALL định nghĩa một hệ exception miền có lớp gốc chung, mỗi lớp gắn một mã lỗi trong Error_Catalog.
2. THE Documentation SHALL liệt kê mọi mã lỗi trong Error_Catalog cùng ý nghĩa.
3. WHEN một exception miền tới Luna_CLI, THE Luna_CLI SHALL trả exit code theo hợp đồng 0, 1, 2 và in mã lỗi; với `--json`, THE Luna_CLI SHALL in đối tượng lỗi chứa mã lỗi và thông điệp.
4. WHEN một exception miền tới Luna_MCP_Server, THE Luna_MCP_Server SHALL trả phản hồi lỗi chứa cùng mã lỗi như Luna_CLI trả cho exception đó.
5. IF một exception ngoài hệ exception miền tới Luna_CLI hoặc Luna_MCP_Server, THEN THE Luna SHALL trả mã lỗi `INTERNAL_ERROR` với thông điệp đã qua DLP_Filter.
6. THE Luna_CLI SHALL xử lý lỗi của mọi nhóm lệnh qua một cơ chế dùng chung, với số chú thích `# noqa: BLE001` trong `luna/adapters/cli` bằng 0.

### Requirement 23: Giới hạn phạm vi tách hàm dài

**User Story:** As a maintainer, I want việc tách hàm dài chỉ xảy ra ở chỗ các yêu cầu khác buộc phải chạm vào, so that khối việc này không phình thành một đợt refactor toàn bộ.

**Nguồn:** 03 §3.1 (bảng 8 hàm lớn: `DeliveryManager.execute`, `create_mcp_server`, `upsert_unit`, `scan_source`, `ticket_manage`, `cli.show`, `test_live_command`, `execute_scenario`), 03 §4 mục 9.

#### Acceptance Criteria

1. WHEN một thay đổi của spec này sửa một hàm có trong danh sách baseline độ phức tạp của Yêu cầu 14, THE Linter SHALL báo độ phức tạp của hàm đó sau thay đổi không lớn hơn trước thay đổi.
2. WHEN Yêu cầu 20 chuyển logic của tool `ticket_manage` vào Application_Service, THE Test_Suite SHALL có ít nhất một unit test riêng cho mỗi action của ticket ở tầng Application_Service.

### Requirement 24: Tài liệu nói đúng hiện trạng code

**User Story:** As a người đọc README, I want các tuyên bố trong tài liệu khớp với hành vi đo được, so that tôi không tin vào một cổng mà code chưa giữ.

**Nguồn:** 01 §3.1 (claim "LLM chỉ trích xuất, Python tính" quá lời), 01 §6 mục 10, 05 §0 và §7 (đoạn cuối), 01 §2 và 03 §3.8 (docs ghi "7 tool", thực tế 8; `test_docs_in_sync` không bắt prose), 02 §2.8 (Local runtime không phải sandbox). Bằng chứng: `README.md:27` và `AGENTS.md` mục Wave 5 ghi "7 tool".

#### Acceptance Criteria

1. THE Documentation SHALL mô tả cách chấm Intake là LLM tạo điểm thô từng chiều, sau đó Python cap điểm, nhân trọng số và suy verdict.
2. THE Documentation SHALL ghi số tool MCP bằng số tool mà Luna_MCP_Server đăng ký.
3. IF số tool MCP ghi trong Documentation khác số tool mà Luna_MCP_Server đăng ký, THEN THE Test_Suite SHALL báo thất bại.
4. WHILE Yêu cầu 2 chưa được phát hành, THE Documentation SHALL nêu rõ cổng duyệt Type_1 dựa trên phát hiện TTY và một agent chạy cùng shell vượt qua được.
5. WHEN Yêu cầu 2 được phát hành, THE Documentation SHALL mô tả cơ chế duyệt qua Approver_Port với Signing_Key_Approver và nêu giới hạn của cơ chế theo mô hình đe dọa trong Glossary: dưới một tài khoản hệ điều hành, Agent_Process thay được Registered_Public_Key; việc thay khoá được phát hiện sau qua Key_Fingerprint trong Audit_Trail và Key_Fingerprint được ghim ở CI, không bị ngăn trước.
6. THE Documentation SHALL mô tả `HardenedLocalRuntime` là cô lập mức tiến trình có lọc biến môi trường, không giới hạn filesystem và mạng.
7. THE Documentation SHALL nêu `DockerSandboxRuntime` chưa được kiểm chứng chạy thật.
8. THE Documentation SHALL mô tả `luna break` là bộ rule regex kèm số rule đang có.

### Requirement 25: Quy ước đầu ra của CLI

**User Story:** As a người dùng terminal, I want đầu ra CLI gọn và dùng một quy ước ngôn ngữ, so that thông tin cần đọc không bị logo và thông điệp trộn ngôn ngữ che mất.

**Nguồn:** 05 §2 (banner 3 dòng trên mọi lệnh; thông điệp Việt và Anh trộn trong một màn hình), 05 §7 mục 6 và 7, 03 §3.7.

**Quyết định:** OD-4 = a, chốt ngày 2026-12-04: thông điệp cho người dùng bằng tiếng Việt; log, exception, mã lỗi và khoá JSON bằng tiếng Anh.

#### Acceptance Criteria

1. WHEN Luna_CLI chạy lệnh `doctor`, `run` hoặc `version` không kèm `--json`, THE Luna_CLI SHALL in banner.
2. WHEN Luna_CLI chạy bất kỳ lệnh nào khác hoặc kết thúc bằng lỗi, THE Luna_CLI SHALL in đầu ra không có banner.
3. WHERE người dùng truyền `--quiet`, THE Luna_CLI SHALL in đầu ra không có banner ở mọi lệnh.
4. THE Luna_CLI SHALL viết mọi thông điệp hiển thị cho người dùng bằng tiếng Việt.
5. THE Luna_CLI SHALL viết bằng tiếng Việt bốn thông điệp đang lệch: `Fail-Closed: Cannot complete task`, `must be in HITL_PENDING`, `HUMAN_APPROVAL_REQUIRED` và `Access denied (T-03)`, giữ nguyên mã lỗi dạng định danh bằng tiếng Anh.
6. THE Luna SHALL viết log, thông điệp exception, mã lỗi và khoá JSON bằng tiếng Anh.
7. THE Documentation SHALL ghi quy ước ngôn ngữ ở tiêu chí 4 và tiêu chí 6.

### Requirement 26: Chỉ dẫn bước kế tiếp và cảnh báo toàn vẹn nhìn thấy được

**User Story:** As a Lead ở terminal, I want CLI nêu đúng lệnh kế tiếp kèm tham số bắt buộc và hiện cảnh báo cap điểm ngay trong bảng chính, so that tôi không vấp hai lần ở luồng CR và không bỏ sót điểm bị cap.

**Nguồn:** 05 §2 (vấp ở `cr approve` rồi `cr assess` thiếu `--impact`), 05 §7 mục 9 và 11, 05 §6 dòng "Giải thích điểm".

#### Acceptance Criteria

1. WHEN `luna cr create` tạo một Change Request, THE Luna_CLI SHALL in lệnh kế tiếp `luna cr assess <id>` kèm tùy chọn bắt buộc `--impact`.
2. IF `luna cr approve` bị từ chối vì Change Request chưa được assess, THEN THE Luna_CLI SHALL in lệnh `luna cr assess` đầy đủ kèm các tùy chọn bắt buộc.
3. WHERE Change Request có door type là Type_2, THE Luna_CLI SHALL chấp nhận `luna cr assess` không kèm `--impact`.
4. WHEN Intake_Scaffold cap điểm của một chiều, THE Luna_CLI SHALL hiển thị cảnh báo toàn vẹn trên dòng của chiều đó trong bảng intake chính.
5. WHEN Intake_Scaffold cap điểm của một chiều và lệnh chạy với `--json`, THE Luna_CLI SHALL đưa cảnh báo toàn vẹn vào đầu ra JSON của chiều đó.

### Requirement 27: Lối vào cho lần chạy đầu và README ba tầng

**User Story:** As a người mới, I want một lệnh khởi tạo và một README có phần "10 phút đầu", so that tôi cài và chạy được demo mà không phải đọc hết 54 lệnh.

**Nguồn:** 05 §5 (không có "con đường vàng"; không nói `GEMINI_API_KEY` lấy ở đâu; không giải thích trọng số và cap), 05 §7 mục 5, 05 §2 (mã `Q-07`, `A-01` không có bảng tra).

#### Acceptance Criteria

1. WHEN `luna init` chạy trong một thư mục chưa có `.luna/` và `.env`, THE Luna_CLI SHALL tạo thư mục `.luna/` và tệp `.env` từ mẫu.
2. IF tệp `.env` đã tồn tại khi `luna init` chạy, THEN THE Luna_CLI SHALL giữ nguyên tệp `.env` và báo tệp đã tồn tại.
3. WHEN `luna init` hoàn tất, THE Luna_CLI SHALL in danh sách cấu hình bắt buộc còn thiếu và lệnh chạy demo offline.
4. WHEN `luna init` chạy hai lần liên tiếp, THE Luna_CLI SHALL để lại cùng trạng thái tệp như sau lần chạy đầu.
5. THE Documentation SHALL chia README thành ba phần: bắt đầu trong 10 phút, tích hợp IDE và tham chiếu lệnh.
6. THE Documentation SHALL đánh dấu không quá 6 lệnh là đường đi chính trong phần bắt đầu trong 10 phút.
7. WHEN các lệnh trong phần bắt đầu trong 10 phút được chạy trong môi trường cài sạch không có API key, THE Luna_CLI SHALL trả exit code đúng như README ghi cho từng lệnh.
8. THE Documentation SHALL giải thích nơi lấy API key, khác biệt giữa tier `free` và `paid`, trọng số 6 chiều, quy tắc cap điểm và bảng tra mã nỗi đau hiển thị trên CLI.

### Requirement 28: Tệp mẫu tích hợp IDE

**User Story:** As a Dev dùng agent trong IDE, I want tệp hook và cấu hình MCP mẫu, so that agent buộc phải đi qua cổng của Luna thay cho việc tự nguyện gọi tool.

**Nguồn:** 05 §4 (chưa có hook mẫu, chưa có snippet cấu hình MCP), 05 §7 mục 4, 01 §6 mục 7, 01 §5 nhận xét 2.

#### Acceptance Criteria

1. THE IDE_Assets SHALL có cấu hình hook mẫu cho Claude Code chạy `luna verify-tests verify` khi agent sửa tệp trong thư mục test và chạy `luna break` khi agent kết thúc lượt làm việc.
2. THE IDE_Assets SHALL có cấu hình hook mẫu cho Kiro với hai hành vi tương đương tiêu chí 1.
3. THE IDE_Assets SHALL có đoạn cấu hình `mcp.json` khởi động `luna mcp serve --workspace` cho Claude Code, Kiro và Cursor.
4. WHEN lệnh Luna do hook mẫu gọi trả exit code khác 0, THE IDE_Assets SHALL cấu hình hook để chặn hành động của agent theo hợp đồng hook của IDE tương ứng.
5. WHEN Test_Suite kiểm IDE_Assets, THE Test_Suite SHALL xác nhận mỗi tệp mẫu đúng cú pháp và mỗi lệnh Luna được tham chiếu tồn tại trong Luna_CLI.
6. THE Documentation SHALL nêu các tệp trong IDE_Assets là mẫu và hiệu lực của chúng phụ thuộc IDE thực thi hook.

### Requirement 29: JSON Schema công bố cho đầu ra máy đọc

**User Story:** As a người tích hợp agent hoặc CI, I want schema của đầu ra `--json` và của phiên được công bố, so that tôi kiểm được hợp đồng dữ liệu thay cho việc đoán từ ví dụ.

**Nguồn:** 05 §7 mục 10, 05 §6 dòng "Hợp đồng cho máy", 03 §3.8 (không có snapshot test cho `--json`).

#### Acceptance Criteria

1. WHEN lệnh `luna schema` chạy, THE Schema_Publisher SHALL xuất JSON Schema cho đầu ra `--json` của từng lệnh Luna_CLI có tùy chọn `--json`, cho đối tượng lỗi và cho Session_State.
2. FOR ALL lệnh Luna_CLI có tùy chọn `--json`, THE Luna_CLI SHALL in đầu ra hợp lệ theo schema đã công bố của lệnh đó.
3. FOR ALL tệp phiên do Session_Store ghi, THE Session_Store SHALL tạo tệp hợp lệ theo schema Session_State đã công bố.
4. THE Schema_Publisher SHALL ghi số phiên bản schema trong mỗi schema được xuất.
5. IF schema lưu trong repo khác schema do Schema_Publisher sinh từ code, THEN THE Test_Suite SHALL báo thất bại.

## Open Decisions

Năm trong sáu quyết định dưới đây đã chốt ngày 2026-12-04, theo câu trả lời của người dùng `OD-1=H OD-2=a OD-3=? OD-4=a OD-5=a OD-6=a`: OD-1, OD-2, OD-4, OD-5 và OD-6. OD-3 (giấy phép) còn mở và là quyết định duy nhất còn giữ một tiêu chí ở trạng thái tạm treo (Yêu cầu 17 tiêu chí 4). Phần phân tích của từng quyết định được giữ nguyên làm hồ sơ quyết định; lựa chọn đã chốt ghi ở dòng "Kết quả" cuối mỗi mục. Để chốt OD-3, trả lời bằng mã ngắn, ví dụ `OD-3=a`.

Mọi điểm số trong các bảng là **ước lượng của AI, mức bằng chứng 5** (chưa đo), trừ chỗ ghi nguồn. Thang 0 đến 10.

### OD-1: Cơ chế cấp thẩm quyền duyệt ngoài tầm Agent_Process (chặn Yêu cầu 2 và 7)

**Loại quyết định:** loại 1. Cơ chế này trở thành hợp đồng bảo mật công khai của sản phẩm và là thứ README sẽ hứa. Đổi sau khi đã có người dùng thì phải đổi cả quy trình duyệt của họ.

**Khung.** Câu hỏi: Luna nhận bằng chứng nào để tin một yêu cầu duyệt Type_1 đến từ người? Phạm vi: `luna approve`, `luna cr approve`, và tạo Baseline (nếu OD-2 chọn dùng chung). Đã chốt: TTY và chuỗi tự do không phải bằng chứng (Yêu cầu 2 tiêu chí 3, 4). Người quyết: Owner. Không có hạn cứng; Yêu cầu 1, 3, 4 và 24.4 làm trước được.

**Mục tiêu.** Làm câu "AI không tự duyệt Type-1" đúng, với agent chạy cùng máy và có quyền shell.

**Tiêu chí (khai trước khi chấm).**

| Mã | Ý nghĩa | Loại |
|---|---|---|
| C1 | Chống Agent_Process cùng máy tự thỏa | Lợi ích. Đây là ràng buộc bạn đã nêu, nên phương án dưới 6 điểm bị coi là không đạt |
| C2 | Chạy được offline và headless (khớp định vị trong `AGENTS.md`) | Lợi ích |
| C3 | Có đường hợp lệ để duyệt từ CI | Lợi ích |
| C4 | Công hiện thực | Chi phí |
| C5 | Ma sát cho người duyệt mỗi lần | Chi phí |
| C6 | Phụ thuộc nền tảng hoặc hạ tầng ngoài | Chi phí |

Trọng số: bạn chưa nêu, nên để bằng nhau. Net = trung bình lợi ích trừ trung bình chi phí.

**Toàn bộ phương án và điểm.**

| Mã | Phương án | C1 | C2 | C3 | C4 | C5 | C6 | Net | Đạt C1 |
|---|---|---|---|---|---|---|---|---|---|
| C | Khoá ký được bảo vệ bằng passphrase. Người gõ passphrase lúc duyệt; Luna kiểm chữ ký gắn với id đối tượng, hash nội dung và hạn dùng. CI dùng token do người ký sẵn | 7 | 10 | 7 | 4 | 4 | 2 | 4,7 | Có |
| H | Lai: thêm port `Approver` (02 §5 bước 6), adapter mặc định là phương án C, để ngỏ cắm D hoặc E sau | 7 | 10 | 7 | 5 | 4 | 2 | 4,3 | Có |
| D | Xác nhận hiện diện của người ở mức hệ điều hành hoặc phần cứng (khoá FIDO2 cần chạm, Windows Hello, Touch ID) | 9 | 9 | 2 | 6 | 3 | 8 | 1,0 | Có |
| F | Tài khoản hệ điều hành riêng cho người duyệt, hoặc một dịch vụ duyệt chạy dưới tài khoản khác; tài khoản của agent không đọc được khoá | 8 | 9 | 5 | 7 | 6 | 6 | 1,0 | Có |
| E | Kênh duyệt ngoài tiến trình (web, chat, hoặc review trên nền tảng lưu repo) bằng danh tính mà agent không giữ thông tin đăng nhập | 8 | 2 | 8 | 8 | 5 | 8 | −1,0 | Có |
| B | HMAC với khoá trong biến môi trường (`LUNA_APPROVER_KEY`, như 04 §6 mục 2 gợi ý) | 2 | 10 | 9 | 2 | 2 | 1 | 5,3 | **Không** |
| G | Mã TOTP kiểm tại máy | 2 | 10 | 3 | 3 | 3 | 2 | 2,3 | **Không** |
| A | Không làm cơ chế: giữ honor system, audit ghi `unverified`, README nêu giới hạn | 0 | 10 | 10 | 1 | 0 | 0 | 6,3 | **Không** |
| I | Hoãn: làm Yêu cầu 1, 3, 4, 24.4 ngay (hành vi như A), chốt cơ chế sau | 0 | 10 | 10 | 1 | 0 | 0 | 6,3 | **Không**, tạm thời |

Vì sao B, G, A không đạt C1: agent sinh từ shell kế thừa biến môi trường của shell đó, và bí mật TOTP kiểm tại máy phải nằm trên máy, nơi agent đọc được (hiểu biết chung về hệ điều hành, mức 4).

**Điều chưa biết, nói thẳng.**

- Không phương án nào chạy tại máy dưới **một tài khoản hệ điều hành** ngăn tuyệt đối. Với C, H và D, dữ liệu gốc để kiểm chữ ký (khoá công khai đã đăng ký) cũng nằm trong tầm ghi của agent; agent có thể thay khoá gốc bằng khoá của nó. Giảm nhẹ được bằng cách ghi dấu vân tay khoá vào Audit_Trail và ghim dấu vân tay ở CI, nhưng đó là **phát hiện sau**, không phải ngăn trước. Chỉ F và E ngăn được việc thay khoá gốc.
- [chưa verify] Shell tool của Claude Code, Kiro và Cursor có trả lời được lời nhắc passphrase đọc từ thiết bị console hay không. Agent không biết passphrase nên giả định là không qua được. Cách kiểm: thử nghiệm lặp lại đúng kịch bản ở 05 §3.2 sau khi có bản mẫu.
- [chưa verify] Điểm C1 của D giả định máy dev có khoá phần cứng hoặc sinh trắc. Chưa có thông tin về thiết bị của team.

**Độ nhạy.** C và H chênh 0,4, nhỏ hơn sai số của ước lượng; coi như hoà. Nhân đôi trọng số C1 thì C vẫn dẫn (C 4,4; D 1,6). Nếu bỏ hẳn tiêu chí CI và team chỉ dùng một nền tảng có sẵn sinh trắc (C6 của D giảm còn khoảng 4) thì D đuổi kịp C (D 4,7; C 5,2). Nếu Luna đi sang SaaS nhiều người dùng như sứ mệnh trong `AGENTS.md`, C2 mất ý nghĩa và E trở thành lựa chọn tự nhiên.

**Pre-mortem cho phương án dẫn đầu (C hoặc H).**

| Lý do thất bại khả dĩ | Biện pháp |
|---|---|
| Người dùng lưu passphrase vào biến môi trường hoặc tệp cho tiện, phương án tụt về B | Luna chỉ đọc passphrase từ thiết bị console, từ chối passphrase truyền qua tham số hoặc biến môi trường |
| Agent thay khoá gốc trong vùng nó ghi được | Ghi dấu vân tay khoá vào Audit_Trail; ghim dấu vân tay ở CI; nêu giới hạn trong Documentation |
| Người duyệt gõ passphrase theo thói quen mà không đọc | Lời nhắc duyệt hiển thị tóm tắt và hash của thứ đang được duyệt |
| Token ký sẵn cho CI bị dùng lại | Gắn token với id đối tượng, hash nội dung và hạn dùng (Yêu cầu 2 tiêu chí 6, 7, 8) |

**Có nên chờ thêm thông tin.** Ba thông tin sẽ làm đổi lựa chọn: (1) có cần duyệt từ CI không; (2) team có khoá phần cứng hoặc sinh trắc không; (3) Luna ở lại dạng công cụ local một người dùng trong bao lâu. Cả ba chỉ bạn trả lời được và trả lời nhanh, nên không cần hoãn. Trong lúc chờ, Yêu cầu 1, 3, 4, 24.4 không bị chặn.

**Khuyến nghị.** H. Lý do: đạt C1 ở mức tốt nhất mà không cần hạ tầng ngoài, giữ được offline và CI, và port `Approver` là việc 02 §5 bước 6 đã đề xuất nên không phát sinh hướng mới; khi cần mức chặn cao hơn thì cắm D, E hoặc F mà không đổi hợp đồng. Chênh lệch với C nằm trong sai số, nên chọn C cũng hợp lý nếu muốn ít việc hơn. Điều kiện xem lại: khi có người dùng thứ hai trên cùng một cài đặt, hoặc khi thử nghiệm ở mục "chưa verify" cho thấy agent trả lời được lời nhắc passphrase.

**Kết quả:** đã chốt **H** ngày 2026-12-04 (người dùng trả lời `OD-1=H`). Nội dung: thêm port `Approver`; adapter mặc định là phương án C (khoá ký được bảo vệ bằng passphrase, chữ ký gắn với id đối tượng, hash nội dung và hạn dùng; CI dùng token do người ký sẵn); phương án D, E, F cắm sau qua cùng port. Đi vào Yêu cầu 2 (tiêu chí 6 đến 9 và 11 đến 20), Yêu cầu 7 (qua OD-2) và Yêu cầu 24 tiêu chí 5. Giới hạn còn lại: dưới một tài khoản hệ điều hành, agent thay được khoá công khai đã đăng ký; việc này được phát hiện sau qua dấu vân tay khoá trong Audit_Trail và dấu vân tay được ghim ở CI, không bị ngăn trước. Hai mục [chưa verify] ở phần "Điều chưa biết" chuyển thành việc kiểm chứng của giai đoạn design (ghi ở Yêu cầu 2).

### OD-2: Cách bảo vệ Baseline của Test_Integrity_Guard (chặn Yêu cầu 7)

Loại 2 (đổi được sau với chi phí thấp).

| Mã | Phương án | Chống sửa cố ý | Công | Dùng trong CI | Ghi chú |
|---|---|---|---|---|---|
| a | Ký Baseline bằng chính cơ chế chọn ở OD-1 | 7 | 3 | 7 | Một cơ chế cho cả hai cổng; thừa hưởng giới hạn của OD-1 |
| b | Lưu Baseline ngoài workspace, trong thư mục người dùng | 2 | 2 | 3 | Agent cùng tài khoản hệ điều hành vẫn ghi được |
| c | Hash Baseline do người commit vào git; `verify` so với commit đó | 4 | 4 | 9 | Agent cũng commit được, trừ khi bắt buộc commit có chữ ký hoặc nhánh được bảo vệ |
| d | Không đổi, chỉ ghi giới hạn vào Documentation | 0 | 1 | 10 | Tính năng chỉ chống sửa vô tình |

Khuyến nghị: **a**, vì không thêm cơ chế thứ hai phải giải thích và bảo trì. Xem lại nếu OD-1 chọn A hoặc I, khi đó a không còn nghĩa và c là lựa chọn kế tiếp.

**Kết quả:** đã chốt **a** ngày 2026-12-04 (người dùng trả lời `OD-2=a`). Nội dung: ký Baseline bằng chính cơ chế chọn ở OD-1 (port `Approver`, adapter mặc định là khoá ký được bảo vệ bằng passphrase). Đi vào Yêu cầu 7 (tiêu chí 1 đến 4 và 8 đến 11). Điều kiện xem lại ở trên không kích hoạt vì OD-1 chốt H. Yêu cầu 7 thừa hưởng giới hạn của OD-1.

### OD-3: Giấy phép của repo (chặn Yêu cầu 17 tiêu chí 4)

Quyết định về giấy phép luôn do bạn chọn có chủ ý, nên không có mặc định.

Hiện trạng đo được: `README.md:6` có badge "License: MIT"; gốc repo không có tệp `LICENSE`; `pyproject.toml` không có trường giấy phép. `AGENTS.md` ghi sứ mệnh thương mại (SaaS, On-Premise, tư vấn). [chưa verify] repo trên GitHub đang công khai hay riêng tư.

| Mã | Phương án | Hệ quả |
|---|---|---|
| a | MIT, đúng như badge: thêm tệp `LICENSE` MIT và trường trong `pyproject.toml` | Ai cũng dùng lại và bán lại được; khớp tài liệu hiện có |
| b | Giấy phép khác (ví dụ Apache-2.0, hoặc giấy phép độc quyền): thêm tệp tương ứng và sửa badge | Cần bạn nêu tên giấy phép |
| c | Gỡ badge, chưa cấp giấy phép | Mặc định pháp lý là giữ toàn quyền; khớp hơn với định hướng thương mại nếu chưa quyết |
| ? | Chưa biết | Yêu cầu 17 tiêu chí 4 để treo, phần còn lại của Yêu cầu 17 vẫn làm |

Không có khuyến nghị về lựa chọn. Chỉ lưu ý: a mâu thuẫn tiềm tàng với sứ mệnh thương mại, c mâu thuẫn với badge đang hiển thị.

**Kết quả:** chưa chốt (người dùng trả lời `?` ngày 2026-12-04). Tiêu chí tạm treo vì quyết định này: Yêu cầu 17 tiêu chí 4 (tệp giấy phép ở gốc repo khớp với badge trong README và trường giấy phép trong `pyproject.toml`). Yêu cầu 17 tiêu chí 1, 2, 3, 5 vẫn làm. Trong lúc treo, hiện trạng giữ nguyên: badge "License: MIT" còn hiển thị và gốc repo chưa có tệp `LICENSE`.

### OD-4: Quy ước ngôn ngữ của CLI (chặn Yêu cầu 25 tiêu chí 4, 5)

Loại 2.

| Mã | Phương án | Nhất quán | Công | Hợp người dùng hiện tại |
|---|---|---|---|---|
| a | Thông điệp cho người dùng bằng tiếng Việt; log, exception, mã lỗi và khoá JSON bằng tiếng Anh | 8 | 3 | 9 |
| b | Tất cả bằng tiếng Anh | 10 | 6 | 5 |
| c | Chuyển theo cấu hình locale | 9 | 9 | 9 |

Khuyến nghị: **a**, là đề xuất của 05 §7 mục 7 và 03 §3.7, ít việc nhất. Xem lại khi có người dùng không đọc tiếng Việt.

**Kết quả:** đã chốt **a** ngày 2026-12-04 (người dùng trả lời `OD-4=a`). Nội dung: thông điệp cho người dùng bằng tiếng Việt; log, exception, mã lỗi và khoá JSON bằng tiếng Anh. Đi vào Yêu cầu 25 (tiêu chí 4 đến 7).

### OD-5: Chính sách nâng nội dung repo lên Tier 1 của Knowledge Base (chặn Yêu cầu 5 tiêu chí 4)

Loại 2.

| Mã | Phương án | An toàn với repo lạ | Công | Ma sát |
|---|---|---|---|---|
| a | Không repo nào được tự động lên Tier 1; chỉ lên qua hộp đề xuất `kb accept` đã có. Repo Luna tự `accept` một lần cho `AGENTS.md` của mình | 8 | 2 | 3 |
| b | Tự động lên Tier 1 khi một cấu hình khai báo workspace là tin cậy | 3 | 3 | 1 |
| c | Theo 04 §6 mục 1: tự động cho repo Luna, repo khác gắn `external` | 6 | 4 | 1 |

Vì sao b thấp: cấu hình nằm trong biến môi trường hoặc tệp mà agent sửa được. Vì sao c thấp hơn a: cần một cách nhận biết "đây là repo Luna" mà chưa có.

Khuyến nghị: **a**. Điều chưa giải quyết: `luna kb accept` chạy được bởi agent qua CLI, cùng lớp vấn đề với cổng duyệt. Việc đưa `kb accept` qua Approval_Guard được xếp vào backlog, vì Yêu cầu 5 tiêu chí 1 đến 3 đã hạ mức ảnh hưởng của Tier 1 lên điểm.

**Kết quả:** đã chốt **a** ngày 2026-12-04 (người dùng trả lời `OD-5=a`). Nội dung: không repo nào được tự động lên Tier 1; chỉ lên qua hộp đề xuất `kb accept` đã có; repo Luna tự `accept` một lần cho `AGENTS.md` của mình. Đi vào Yêu cầu 5 (tiêu chí 4 và 7). B16 (đưa `luna kb accept` qua Approval_Guard) ở lại backlog.

### OD-6: `pydantic-settings` cho Luna_Settings (chặn Yêu cầu 19 và 17 tiêu chí 2)

Loại 2.

| Mã | Phương án | Công | Dependency |
|---|---|---|---|
| a | Dùng `pydantic-settings` (đã khai báo sẵn) cho Luna_Settings; giữ dependency | 3 | Giữ 1 |
| b | Tự viết lớp cấu hình bằng Pydantic; gỡ `pydantic-settings` | 5 | Bớt 1 |

Khuyến nghị: **a**, là đề xuất của 02 §2.7 và 02 §5 bước 2.

**Kết quả:** đã chốt **a** ngày 2026-12-04 (người dùng trả lời `OD-6=a`). Nội dung: dùng `pydantic-settings` (đã khai báo sẵn) cho Luna_Settings; giữ dependency. Đi vào Yêu cầu 19 (tiêu chí 7) và Yêu cầu 17 (tiêu chí 2).

## Out of Scope

### Ngoài phạm vi theo quyết định của bạn

| Việc | Nguồn trong review |
|---|---|
| Executor `b5_build` | 01 §4, 01 §5 nhận xét 2 |
| Hỗ trợ đa ngôn ngữ cho `test-live` và `break` (.NET, Node) | 01 §6 mục 8 |
| Kiểm chứng Docker sandbox chạy thật (`DOCKER-LIVE-01`) | 02 §2.8, 02 §4 R8 |
| Xuất OpenTelemetry | 01 §6 mục 9, 02 §5 bước 7 |
| Thay SAST regex bằng backend Semgrep | 01 §6 mục 6, 03 §4 mục 12 |
| Tách `DeliveryManager` thành định nghĩa pipeline khai báo | 02 §5 bước 5 |
| Thiết kế lại Intake để Python suy điểm từ bằng chứng | 01 §3.1 |
| Flywheel đang đóng băng | 01 §3.12 |
| Đồng bộ Jira và GitLab | 01 §3.3, 01 §4 |
| Transport MCP nhiều người dùng | 01 §3.4 |

### Đề xuất hoãn thêm (bạn phủ quyết được từng dòng)

Các khuyến nghị dưới đây có trong review nhưng không thuộc bốn đợt đã nêu. Mặc định đề xuất: để backlog. Muốn kéo dòng nào vào spec thì nêu số dòng.

| # | Việc | Nguồn | Cỡ theo review |
|---|---|---|---|
| B1 | Giữ bản requirement gốc ở vùng riêng để khôi phục khi DLP che nhầm | 04 D7, 04 §6 mục 7 | Nhỏ |
| B2 | Trần kích thước cho input, log và body phản hồi, danh sách `captured` và `gaps` | 04 D8, 04 §6 mục 8 | Nhỏ |
| B3 | `luna sessions --prune` và ghi rõ `.luna/` không mã hoá | 04 D9, 04 §6 mục 9 | Nhỏ |
| B4 | Evidence của `task done` nhận URL, commit hoặc id lần chạy test và kiểm tồn tại | 01 §6 mục 5 | Vừa |
| B5 | Phân biệt "thêm test" với "sửa assert" bằng so sánh AST | 01 §6 mục 4 (nửa sau) | Vừa |
| B6 | Nhập bộ rule secret của gitleaks hoặc Betterleaks cho DLP; dùng OSV cho kiểm dependency | 01 §6 mục 6 | Vừa |
| B7 | Lớp governance cho agent gọi vào: tệp chính sách mức ủy quyền, kill switch, bộ injection test nhắm chính MCP và CLI của Luna, tổng hợp telemetry theo gate | 01 §6 mục 11, 02 §5 bước 6 (phần policy file) | Vừa đến lớn |
| B8 | `correlation_id` trong event và port `EventSink` | 02 §5 bước 7 (phần không phải OTel) | Nhỏ đến vừa |
| B9 | Hằng số có tên cho ngưỡng gate và retry (40 `PLR2004`) | 03 §4 mục 8 | Nhỏ |
| B10 | Đổi tên tệp test theo module; test tham số `docker run` bằng mock | 03 §4 mục 10 | Vừa |
| B11 | Tách các hàm dài còn lại ngoài phạm vi Yêu cầu 23 | 03 §4 mục 9 | Vừa đến lớn |
| B12 | Annotation tool MCP (`readOnlyHint`...), MCP resources, giới hạn tần suất, danh tính agent gọi | 04 §2 B2, 01 §3.4, 05 §4 | Vừa |
| B13 | Tùy chọn `--plain` và `--wide` cho bảng Rich | 05 §7 mục 10 (nửa sau), 05 §2 | Nhỏ |
| B14 | Thêm tín hiệu cho Bezos door (auth, payment, xoá dữ liệu, migration) | 01 §3.2 | Vừa |
| B15 | Phủ watchdog cho lời gọi HTTP tới LLM và vòng poll của runtime; gộp hai API sync và async | 02 §2.8, 03 §3.4 | Vừa |
| B16 | Đưa `luna kb accept` qua Approval_Guard | Phát sinh từ OD-5 | Nhỏ |

## Traceability

Bảng đối chiếu từng khuyến nghị trong năm bản review với yêu cầu hoặc backlog.

| Review | Mục khuyến nghị | Đi vào |
|---|---|---|
| 01 §6 | 1 pin `mcp`, 2 DLP AWS | Đã xong ở `9ed70d2`; phần CI ở Yêu cầu 12 |
| 01 §6 | 3 HITL ngoài tầm agent | Yêu cầu 1, 2, 3, 24 |
| 01 §6 | 4 Test integrity | Yêu cầu 7; nửa sau ở B5 |
| 01 §6 | 5 Evidence kiểm được | B4 |
| 01 §6 | 6 Cắt phần tự xây | Ngoài phạm vi (Semgrep); B6 |
| 01 §6 | 7 Hook IDE | Yêu cầu 28 |
| 01 §6 | 8 Đa ngôn ngữ, 9 OTel | Ngoài phạm vi |
| 01 §6 | 10 Sửa claim README | Yêu cầu 24 |
| 01 §6 | 11 Governance cho agent | B7 |
| 02 §5 | 1 Dời port | Yêu cầu 18 |
| 02 §5 | 2 Settings | Yêu cầu 19 |
| 02 §5 | 3 Application service | Yêu cầu 20 |
| 02 §5 | 4 Typed state | Yêu cầu 21 |
| 02 §5 | 5 Tách DeliveryManager | Ngoài phạm vi |
| 02 §5 | 6 Port Approver | Yêu cầu 2 (OD-1 = H, chốt 2026-12-04); policy file ở B7 |
| 02 §5 | 7 EventSink, OTel | Yêu cầu 11 (nơi ghi bắt buộc); B8; OTel ngoài phạm vi |
| 03 §4 | 1 mypy | Yêu cầu 13 |
| 03 §4 | 2 ruff | Yêu cầu 14 |
| 03 §4 | 3 CI | Yêu cầu 12 |
| 03 §4 | 4 RUF006 | Yêu cầu 15 |
| 03 §4 | 5 Xử lý lỗi `kb_commands` | Yêu cầu 22 tiêu chí 6 |
| 03 §4 | 6 `extra_env`, SAST | Yêu cầu 9, 10 |
| 03 §4 | 7 Exception hierarchy | Yêu cầu 22 |
| 03 §4 | 8 Hằng số có tên | B9 |
| 03 §4 | 9 Tách hàm | Yêu cầu 23; B11 |
| 03 §4 | 10 Test theo module, Hypothesis, Docker mock | Yêu cầu 16; B10 |
| 03 §4 | 11 Pin trần, gỡ dependency thừa | Yêu cầu 17 |
| 03 §4 | 12 Hypothesis, Semgrep, smoke trong CI | Yêu cầu 12, 16; Semgrep ngoài phạm vi |
| 04 §6 | 1 Tách KB | Yêu cầu 5 |
| 04 §6 | 2 Baseline | Yêu cầu 7 |
| 04 §6 | 3 Version phiên | Yêu cầu 6 |
| 04 §6 | 4 DLP đầu ra LLM và body | Yêu cầu 8 |
| 04 §6 | 5 Nơi ghi event bắt buộc | Yêu cầu 11 |
| 04 §6 | 6 Ticket tham chiếu | Yêu cầu 21 tiêu chí 7, 8, 9 |
| 04 §6 | 7, 8, 9 | B1, B2, B3 |
| 05 §7 | 1 Guard ở `luna approve` | Yêu cầu 1 |
| 05 §7 | 2 Bỏ `isatty`, audit đúng | Yêu cầu 2, 3 |
| 05 §7 | 3 Hint MCP | Yêu cầu 4 |
| 05 §7 | 4 Hook mẫu, `mcp.json` | Yêu cầu 28 |
| 05 §7 | 5 `luna init`, README ba tầng | Yêu cầu 27 |
| 05 §7 | 6 Banner | Yêu cầu 25 |
| 05 §7 | 7 Ngôn ngữ | Yêu cầu 25 |
| 05 §7 | 8 Phạm vi rule của `break` | Yêu cầu 10 |
| 05 §7 | 9 `cr assess` | Yêu cầu 26 |
| 05 §7 | 10 `luna schema`, `--plain` | Yêu cầu 29; B13 |
| 05 §7 | 11 Integrity warning | Yêu cầu 26 |
