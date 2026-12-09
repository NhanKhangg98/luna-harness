# Changelog

Ghi các thay đổi hành vi mà người dùng CLI, MCP, script/CI và người dùng Luna như thư viện cần biết khi cập nhật. Trạng thái hiện tại của sản phẩm nằm ở [README.md](README.md); mã lỗi ở [docs/ERRORS.md](docs/ERRORS.md).

## 0.5.0 — 2026-12-09 (ai quyết một thay đổi là Type-1, và các sửa nhỏ của backlog sau 0.4.0)

Ngày là ngày cắt nhánh `fix/door-classification`; sửa lại nếu ngày merge khác. Từng mục và mã commit: [docs/remediation/backlog.md](docs/remediation/backlog.md) (BL-02, BL-03, BL-04, BL-05, BL-08, BL-13, BL-21, BL-23, BL-24, BL-25, N2, N3).

### Cho người dùng thư viện (import Luna trong mã của bạn)

- **Phân loại CR Type-2 cần chữ ký**: `TicketManager.create_cr(door_type=DoorType.TYPE_2)` ném `HumanApprovalRequiredError` (mã `HUMAN_APPROVAL_REQUIRED`, `details.purpose = "classify"`). `assess_cr` nhận thêm `credential`, `entry_point`, `claimed_signoff`, `credential_source`, `approver_unavailable`, `now`; `create_cr` nhận `entry_point`. `Purpose` của `luna.core.ports.approver` có thêm `"classify"`. Mã gọi `create_cr(door_type=TYPE_2)` cần tạo CR Type-1 rồi `assess_cr(door_type=TYPE_2, credential=...)`.
- `HITLRequestedEvent.required_role` và `HITLResolvedEvent.actor` mặc định `"unknown"` thay cho `"Lead"` (BL-04). Hai nơi phát `HITLRequestedEvent` (checkpoint của phiên, CR Type-1) truyền `HITL_REQUIRED_ROLE` (`"Lead"`) tường minh nên không đổi; mã của bạn tạo hai event này mà không truyền trường sẽ thấy `"unknown"`.
- `TicketManager.create_cr` và `create_bug` kiểm kiểu của ticket vừa lưu bằng `InternalStateError` thay cho `assert` (BL-08), nên kiểm tra vẫn chạy khi bật `python -O`.

### Cho người dùng CLI

- **Hạ CR từ Type-1 xuống Type-2 cần chữ ký của người duyệt**: trước đây bên tạo CR tự khai `door_type` và CR Type-2 duyệt, áp dụng không cần chữ ký. Nay CR luôn được tạo ở Type-1 (`luna cr create --door type_2` báo `HUMAN_APPROVAL_REQUIRED`); `luna cr assess <mã> --door type_2` đòi passphrase của người duyệt hoặc `--approval-token` từ `luna approver presign classify <mã>` (`--approval-token` mới ở `assess`; `presign` nhận thêm loại `classify`). CR gắn với phiên có kế hoạch Type-1 không hạ được, kể cả có chữ ký (`VALIDATION_ERROR`, `details.reason = CR_DOOR_BELOW_SESSION`). CR Type-2 do bản cũ ghi (không có `CR_DOOR_CLASSIFIED` trong lịch sử) chỉ duyệt được trên CLI. CR Type-2 cũng không gắn được (`bind_session`) vào phiên có kế hoạch Type-1, và không duyệt được khi phiên của nó đã thành Type-1 (cùng `CR_DOOR_BELOW_SESSION`). Màn hình xin chữ ký phân loại hiện thêm mô tả CR (300 ký tự đầu) và phiên liên kết; token `presign classify` mặc định hết hạn sau 1h (các loại khác vẫn 24h, trần 168h). Lịch sử CR ghi `entry_point` ở `CR_CREATED` và `CR_IMPACT_ASSESSED`, và `CR_DOOR_CLASSIFIED` kèm danh tính đã xác minh.
- **Kế hoạch của phiên là Type-1 theo cả tín hiệu tất định**: ngoài `data_model_changes` và `api_contracts`, kế hoạch có task lớp `db`/`api`, nhắc tới xác thực/phân quyền, migration/schema hay hợp đồng API công khai, task có lớp ngoài `core`/`ui` (ví dụ `database`, `backend`, để trống), hoặc quá mỏng để phân loại (không có task, tổng quan dưới 30 ký tự) cũng là Type-1. Từ khoá được dò trên cả yêu cầu gốc của người dùng, sau khi chuẩn hoá Unicode NFC (tiếng Việt gõ dấu tách rời vẫn khớp); kế hoạch như vậy và dừng ở checkpoint cần chữ ký. Kế hoạch trước đây chạy thẳng như Type-2 có thể nay dừng lại.
- `luna reject` và `luna run -i` (từ chối) ghi lý do mặc định không gắn vai: "Từ chối, không ghi lý do" và "Hủy phiên, không ghi lý do" (trước: "…bởi Lead") (BL-03).
- `luna test-live`: bảng lỗi và `--save-report` in báo cáo đã lọc DLP; trước đây chỉ phần ghi vào phiên được lọc, nên phản hồi và lý do thất bại in nguyên khoá hay email của mục tiêu (N2). DLP cũng lọc ở biên `LiveHTTPDispatcher`, trước khi cắt snippet.
- KB: Tier 2 từ một CR đã duyệt chỉ mang `human_approved` khi kênh duyệt là `signed_key` hoặc `presigned_token`; duyệt không ký (CLI không credential, MCP) ghi `verified_evidence`. Sự kiện `TICKET_TRANSITIONED` của `apply` có thêm `approval_channel` (N3).
- Dòng Revisit Alert trong ngữ cảnh KB có nhãn `[trust=...]` như các dòng khác (BL-05). `MCP_INSTRUCTIONS` nói Type-1 không bao giờ được nhận qua MCP và bảo agent báo Owner rồi dừng (BL-02).
- DLP: pattern `PRIVATE_KEY` chạy tuyến tính trên văn bản lặp header không có END (BL-13); thân khoá dài hơn 16384 ký tự không còn được che (khoá RSA 16384 bit dạng PEM khoảng 12,9k nên vẫn trong giới hạn). `ZeroTrustDLP.sanitize` chạy một lượt tuyến tính theo số match (BL-23).

### Cho script, CI và agent

- MCP `luna_ticket_manage`: `door_type="type_2"` ở `create` và `assess` bị từ chối (`HUMAN_APPROVAL_REQUIRED`, `hint` nói CR qua MCP luôn là Type-1). `door_type` để trống vẫn giữ nghĩa cũ. `approve` một CR Type-2 chưa có chữ ký phân loại (CR do bản cũ ghi) bị từ chối (`HUMAN_APPROVAL_REQUIRED`, `denial_reason = ENTRY_POINT_FORBIDDEN`); Owner phân loại lại bằng khoá ký hoặc duyệt trên CLI.

## 0.4.0 — 2026-12-07 (loạt sửa theo spec `luna-harness-remediation`, Đợt A đến D)

Ngày là ngày cắt nhánh `release/remediation-a-d`; sửa lại nếu ngày merge vào `main` khác. Hồ sơ review: [docs/REMEDIATION-REVIEW.md](docs/REMEDIATION-REVIEW.md); spec và quyết định: [docs/remediation/](docs/remediation/).

### Cho người dùng thư viện (import Luna trong mã của bạn)

- **`DeliveryManager` không còn tự chia tier model theo vai** (Đợt C, task 23.3, BL-15). Gọi `DeliveryManager(llm=GeminiProvider(...))` thì cả bốn vai (intake, reviewer, planning, planning_reviewer) dùng chung một model, không lỗi và không cảnh báo khi gọi; phiên vẫn ghi `model_diversity` mức `same_model_self_review` kèm cảnh báo `Q-05`. Muốn chia tier, truyền tường minh: `DeliveryManager(llm=gp, **ModelTierRegistry.pipeline_providers(gp))`. CLI không đổi (`luna run` vẫn chia tier); MCP không dựng `DeliveryManager`.
- **Các lớp lõi không còn tự dựng kho phiên/ticket** (Đợt C, task 25.1, BL-16). `DeliveryManager`, `TaskTracker`, `TicketManager`, `GoldenDataHarvester` không truyền `storage` thì thuộc tính `.storage` ném `CONFIGURATION_ERROR` (`details.missing = "storage"`) ở lần dùng đầu, thay vì ghi vào `.luna/sessions` (trước đây còn đọc `LUNA_STORAGE_DIR`). CLI và MCP không bị ảnh hưởng. Mã thư viện phải truyền kho tường minh.
- `luna.core.errors`: 30 lớp lỗi có mã ổn định (27 mã miền). Nhiều lớp kế thừa `ValueError`/`RuntimeError` nên `except ValueError` cũ vẫn bắt được. Thông điệp exception giờ bằng tiếng Anh.
- Console script `luna = "luna.cli:main"` (trước: `luna.cli:app`); thêm phụ thuộc `click>=8.0.0,<9`. Mã gọi `luna.cli.app` trực tiếp không bị bọc điểm bắt lỗi chung.

### Cho người dùng CLI

- **Sửa lỗ hổng kiểm soát (BL-20):** `luna register-capability` chạy đủ luật của `luna break` (SASTScanner) với cùng mức nghiêm trọng. Trước đây nó có bộ luật riêng, chấm `os.system(x)` là HIGH (WARN) nên đăng ký mã mà `luna break` báo CRITICAL/FAIL; nay mã đó bị từ chối (`SECURITY_AUDIT_FAILED`). Mã quy tắc trong `findings` đổi theo SASTScanner (`LUNA-SAST-*`, thay cho `SEC-03` và `PARSE-ERR`); `SEC-02` (eval/exec) giữ nguyên. Điểm có thể thấp hơn vì SASTScanner thêm luật (ví dụ băm yếu MEDIUM). Capability đã đăng ký trước không bị kiểm lại. Ngưỡng của registry nay bằng `luna break` (FAIL dưới 3.5, WARN dưới 4.2; trước: 3.0 và 4.0), nên mọi mã `luna break` báo FAIL đều bị registry từ chối (ví dụ hai finding HIGH, điểm 3.0).
- **Duyệt Type-1 cần chữ ký của người duyệt** (Đợt A): `luna approve`, `luna cr approve`, vòng `luna run -i` đòi credential (passphrase trên console hoặc `--approval-token`), thay cho kiểm TTY. Thêm nhóm lệnh `luna approver keygen|register|show|presign`. `--actor` và `--human-signoff` chỉ là trường tự khai. MCP không bao giờ duyệt được Type-1.
- **Banner chỉ ở `doctor`, `run` và `version`**; cờ toàn cục `luna --quiet` (`-q`) bỏ banner (Đợt D, 25.1 đến 25.3). Lệnh `run` in banner sau khi chọn được nhà cung cấp model.
- **Thông điệp lỗi trên terminal bằng tiếng Việt** (Đợt D, 25.4 đến 25.6): câu riêng cho các lỗi quen thuộc, còn lại là câu dẫn tiếng Việt theo mã rồi `Chi tiết:` kèm thông điệp tiếng Anh. Mã lỗi, log, thông điệp exception và khoá JSON giữ tiếng Anh.
- **Lỗi "không tìm thấy" báo `NOT_FOUND` thay `VALIDATION_ERROR`** cho CR, BUG, task và phiên liên kết, ở cả CLI và MCP, kèm `details`. Phiên không tồn tại giữ `NOT_FOUND` và có thêm `details.kind = "session"` (BL-19).
- `CR_SESSION_BLOCKED`, `CR_BLOCKED_BY_CRITICAL_BUG`, `SESSION_LINEAGE_VIOLATION` báo đúng mã (trước: `VALIDATION_ERROR` qua adapter).
- `luna kb ...` lỗi: đối tượng lỗi có mã thay cho `{"error": "<chuỗi>"}`. MCP bỏ ba mã tự đặt `TOOL_EXECUTION_ERROR`, `KB_SEARCH_ERROR`, `WORKSPACE_CONFINEMENT_ERROR`; lỗi đi qua điểm bắt chung và dùng mã trong catalog.
- `luna cr assess`: `--impact` tùy chọn với CR Type-2, bắt buộc với CR Type-1 (thiếu thì báo `IMPACT_REQUIRED` kèm lệnh đầy đủ). `luna cr create` in lệnh kế tiếp. `luna cr approve` trên CR chưa assess báo `details.reason = CR_NOT_ASSESSED` kèm lệnh `luna cr assess`.
- Bảng intake: chiều bị cap điểm hiện cảnh báo trên dòng của nó; `--json` có `integrity_warnings` và `capped_from` trong đối tượng của chiều đó.
- Lệnh mới: `luna init` (tạo `.luna/` và `.env` mẫu, không ghi đè) và `luna schema [--out schemas] [--check]`.
- `luna break --session-id <phiên không có> --json` và `luna approver show --json` (adapter không quản lý khoá) nay in đối tượng lỗi JSON thay cho một dòng chữ trên console.
- Cấu hình: `LunaSettings` là nơi duy nhất đọc biến môi trường; một giá trị không hợp lệ dừng lệnh trước khi nó chạy.

### Cho script, CI và agent

- **JSON Schema công bố** ở `schemas/` cho đầu ra `--json` của 37 lệnh, cho đối tượng lỗi và cho Session_State; mỗi tệp ghi `x-luna-schema-version` (đầu ra CLI: 1; Session_State: bằng `schema_version` của tệp phiên). Hình dạng đầu ra không đổi: model chỉ mô tả các khoá đã có. Lệnh `docs` giữ hình dạng riêng (`status`, `error_kind`, `detail`).
- Phiên có `schema_version` và bảng migration; tệp phiên hỏng báo `SESSION_SCHEMA_INVALID`, không còn coi như phiên không tồn tại (trước đây `luna run --session-id <tệp hỏng>` ghi đè tệp cũ).
- `luna verify-tests snapshot` ký Baseline bằng khoá người duyệt; `verify` chỉ nhận Baseline có chữ ký hợp lệ (`TAMPERED_BASELINE`).
- Ghi phiên có số `revision`; hai tiến trình cùng ghi một phiên: một bên nhận `CONCURRENT_MODIFICATION`.
- `.env.example` bỏ biến `LUNA_READINESS_THRESHOLD` vì Luna không đọc biến này.
