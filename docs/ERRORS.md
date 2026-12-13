# Danh mục mã lỗi (Error_Catalog)

Mỗi lỗi miền của Luna có một mã ổn định, kiểu `UPPER_SNAKE_CASE` bằng tiếng Anh. Script, CI và agent xử lý lỗi theo mã,
không theo chuỗi thông điệp. Nguồn duy nhất là các lớp con của `LunaError` trong `luna/core/errors.py` (hai mã
`APPROVER_UNAVAILABLE` và `CREDENTIAL_INVALID` khai ở `luna/core/ports/approver.py`). Test
`tests/test_error_catalog_doc.py` so tệp này với code: thêm hoặc đổi mã mà không sửa tệp này thì test đỏ.

Cách một lỗi tới người dùng:

- CLI in `❌ <MÃ>: <thông điệp tiếng Việt>` và thoát với mã 1 (`luna/adapters/cli/messages.py`: một câu riêng cho lỗi có câu riêng, còn lại là câu dẫn tiếng Việt theo mã kèm `Chi tiết:` và thông điệp tiếng Anh của exception). Với `--json`, in `{"ok": false, "error": {"code", "message", "details"}}`.
- MCP trả `{"ok": false, "error": {"code", "message", ...details}}`.
- Một lớp lỗi có thể kế thừa `ValueError`, `RuntimeError` hoặc `TimeoutError` để mã cũ bắt `except ValueError` / `RuntimeError` / `TimeoutError` vẫn chạy. Thông điệp giữ tiền tố `MÃ: ` như cũ.
- `details` chỉ chứa định danh (id phiên, id ticket, tên trường). Nội dung tệp phiên và nội dung ticket không bao giờ được chép vào lỗi.

## Mã miền (domain error)

| Mã | Ý nghĩa |
|---|---|
| `APPROVER_KEY_NOT_REGISTERED` | Chưa đăng ký khoá công khai của người duyệt khớp với credential, hoặc không có approver nào để kiểm chữ ký. |
| `APPROVER_UNAVAILABLE` | Adapter duyệt không tạo được credential (không có console, quá hạn nhập, sai passphrase, không có khoá). |
| `CONCURRENT_MODIFICATION` | Phiên hoặc ticket đã bị writer khác sửa (số `revision` lệch). Nạp lại rồi thử lại. |
| `CONFIGURATION_ERROR` | Luna cấu hình sai hoặc thiếu thành phần bắt buộc mà nơi khởi tạo phải truyền vào (ví dụ kho phiên). |
| `CREDENTIAL_INVALID` | Credential sai định dạng hoặc chữ ký không khớp. |
| `CR_BLOCKED_BY_CRITICAL_BUG` | Còn bug CRITICAL đang mở nên bước duyệt hoặc áp dụng CR bị từ chối. |
| `CR_SESSION_BLOCKED` | Phiên gắn với CR không tồn tại, đã ở trạng thái cuối hoặc chưa được xác minh, nên bước CR bị từ chối. |
| `EVENT_LOG_WRITE_FAILED` | Không ghi được dòng vào Event_Log của phiên. |
| `HUMAN_APPROVAL_REQUIRED` | Approval_Guard từ chối một thao tác Type-1: cần người duyệt có credential hợp lệ. Agent không tự duyệt được. |
| `INTERNAL_ERROR` | Một exception ngoài hệ miền (không phải `ValueError`) lọt tới điểm vào của CLI hoặc MCP; thông điệp là `<TênExceptionType>: <nội dung>` sau bộ lọc DLP. Báo lỗi này kèm cách tái hiện. |
| `INTERNAL_STATE_ERROR` | Một giá trị phải tồn tại ở bước này nhưng là `None` (bất biến nội bộ bị phá). |
| `INVALID_SESSION_ID` | `session_id` không đúng quy tắc: chỉ chữ, số, `_`, `-`, dài 1 đến 64 ký tự. |
| `INVALID_TARGET_TIER` | Đề xuất Knowledge Base được chấp nhận phải nhắm Tier 1 hoặc Tier 2. |
| `KB_DB_CORRUPT` | Tệp SQLite của Knowledge Base không qua kiểm tra toàn vẹn hoặc không mở được. |
| `LLM_CALL_FAILED` | Gọi nhà cung cấp model (LLM) thất bại: lỗi HTTP/mạng sau retry, không có ứng viên trả về, phản hồi không khớp schema, hoặc bridge/fixture Antigravity không sẵn sàng. |
| `LLM_PROVIDER_REQUIRED` | Một pha hoặc agent gọi model mà không được truyền LLM_Port nào. |
| `NOT_FOUND` | Ticket, task, phiên liên kết hoặc đối tượng mà thao tác nêu tên không tồn tại. `details` có `ticket_id`, `task_id` hoặc `session_id`; với phiên không tồn tại ở CLI/MCP có thêm `kind = "session"` (BL-19). |
| `PATH_ESCAPE_BLOCKED` | Đường dẫn mà KB worker đọc nằm ngoài workspace sau khi giải symlink. |
| `PROPOSAL_ALREADY_RESOLVED` | Đề xuất `kb_inbox` đã được chấp nhận hoặc từ chối trước đó. |
| `PROPOSAL_NOT_FOUND` | Mã đề xuất `kb_inbox` không tồn tại. |
| `SANDBOX_UNAVAILABLE` | Môi trường sandbox không sẵn sàng hoặc không khởi động được dịch vụ mục tiêu (Docker daemon không chạy, tiến trình/container thoát sớm hoặc không mở cổng trong hạn). |
| `SESSION_LINEAGE_VIOLATION` | CR đã gắn một phiên khác mà lời gọi không khai `--supersede` hợp lệ (hoặc thiếu lý do). |
| `SESSION_NOT_FOUND` | Không có tệp phiên cho id này (`SessionStorage.load`). Tầng adapter hiện báo `NOT_FOUND` cho trường hợp này. |
| `SESSION_SCHEMA_INVALID` | Tệp phiên có nhưng không đọc được: JSON hỏng, phiên bản schema lạ hoặc mới hơn code, hoặc sai kiểu. `details` có `session_id`, `field`, `errors`. |
| `TAMPERED_BASELINE` | Baseline test thiếu chữ ký, chữ ký sai hoặc hỏng, hoặc khoá nằm ngoài khoá ghim của CI. |
| `TIER1_CAP_EXCEEDED` | Knowledge Base đã đủ số Owner Principle Tier 1 đang hoạt động; thay thế một mục cũ trước. |
| `TRUST_PROMOTION_BLOCKED` | Đơn vị Knowledge Base bị gán mức tin cậy mà tier hoặc tác giả không được có (chống đầu độc bộ nhớ). |
| `VALIDATION_ERROR` | Đầu vào sai (rỗng, sai định dạng, chuyển trạng thái không hợp lệ). Mọi `ValueError` chưa có mã riêng, kể cả `ValidationError` của Pydantic, cũng báo mã này ở cả CLI và MCP. |
| `WATCHDOG_TIMEOUT` | Tác vụ bất đồng bộ hoặc tiến trình con vượt quá thời hạn cứng của WatchdogTimer và đã bị ngắt. |
| `WORKSPACE_ACCESS_DENIED` | Đường dẫn rỗng, ngoài `workspace_root`, là URI, không tồn tại hoặc sai loại (T-03). |

## Mã do adapter tự đặt (chưa là lớp miền)

Các mã dưới đây do CLI hoặc MCP tự ghi vào phản hồi, chưa có lớp trong `luna/core/errors.py`. Mỗi mã là một kiểm tra đầu vào
riêng của một adapter, không có tương đương ở kênh kia (ví dụ `INVALID_ACTION` chỉ có ở tool MCP, `KEY_FILE_EXISTS` chỉ có ở CLI).
Mọi lỗi còn lại, kể cả mọi exception bất ngờ trong tool MCP, đi qua `to_domain_error` và dùng mã ở bảng trên.
Ba mã tự đặt cũ của MCP (`TOOL_EXECUTION_ERROR`, `KB_SEARCH_ERROR`, `WORKSPACE_CONFINEMENT_ERROR`) đã bỏ ở task 27.4.
Chúng nằm ngoài phép so sánh với code ở trên.

| Mã | Ý nghĩa |
|---|---|
| `DELETE_BLOCKED` | `luna sessions --delete` bị chặn vì phiên đang `HITL_PENDING` hoặc còn ticket mở. |
| `INVALID_ACTION` | Tool MCP nhận `action` không thuộc tập hỗ trợ của tool đó (ví dụ `luna_task_update`, `luna_ticket_manage`, `luna_verify_tests`). |
| `INVALID_INTAKE_PAYLOAD` | `luna_evaluate_intake` nhận payload không phải JSON hoặc không khớp schema 6 chiều. |
| `INVALID_TICKET_KIND` | `luna_ticket_manage` nhận `ticket_kind` khác `cr` hoặc `bug`. |
| `KEY_FILE_EXISTS` | `luna approver init` không ghi đè khoá đã có khi thiếu `--force`. |
| `MISSING_BASELINE` | Chưa có baseline test đã ký để kiểm (`verify-tests verify`, `luna_verify_tests`). |
