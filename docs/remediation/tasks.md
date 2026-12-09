# Implementation Plan

## Overview

Kế hoạch này hiện thực 29 yêu cầu của `requirements.md` theo đúng các quyết định D1 đến D29 của `design.md`, trên repo `luna-harness` (nhánh xuất phát `fix/p0-mcp-pin-dlp-aws-cli-utf8`, commit `9ed70d2`, `pytest` = 222 passed). Bốn đợt chạy đúng thứ tự A (Yêu cầu 1 đến 11), B (12 đến 17), C (18 đến 23), D (24 đến 29). Không yêu cầu nào đổi đợt. Mỗi đợt kết thúc bằng một checkpoint bắt buộc: dừng, báo Owner, không tự sang đợt sau.

Quy tắc áp cho mọi task:

- Không commit, push hay mở PR khi chưa có sự đồng ý của Owner. Mỗi đợt một nhánh riêng tách từ `fix/p0-mcp-pin-dlp-aws-cli-utf8`, commit nhỏ theo từng yêu cầu. Đợt B, C, D dùng mã của đợt trước; nếu đợt trước chưa được merge vào nhánh gốc thì nhánh của đợt sau lấy mã đợt trước bằng cách nào là điều hỏi Owner ở checkpoint của đợt trước.
- Mỗi tiêu chí nghiệm thu được chứng minh bằng test có tên hoặc bằng một lệnh chạy thật có ghi kết quả. Không đánh dấu xong bằng suy luận từ code. Không có task tùy chọn.
- Sau mỗi task lá: chạy `ruff check luna tests` và toàn bộ `pytest`, ghi số pass và fail; test fail thì kèm output.
- Test đang có mà kỳ vọng đổi thì viết lại theo hành vi mới, không xoá. Mỗi chỗ ghi một dòng "cũ → mới".
- Năm nguyên tắc của `luna-harness/AGENTS.md` giữ nguyên: quyết định cổng do Python thuần tính; cưỡng chế bằng hạ tầng có timeout; `luna/core` không phụ thuộc adapter; gọi model qua port; mỗi tính năng gắn một mã nỗi đau.
- Không làm lại ba bản vá P0 (pin `mcp<2`, DLP che toàn bộ AWS key id, CLI không crash trên cp1252). Không có task cho mục B1 đến B16 của Out of Scope, cho N1 đến N4 của design, và cho tích hợp HELIX.
- Gặp chỗ design và code không khớp ngoài những chỗ đã ghi trong task: dừng, báo Owner, không tự chọn.

Ba khoảng trống thứ tự đã biết:

- (a) `pydantic-settings` được giữ làm dependency ở Đợt B (tiêu chí 17.2) nhưng chỉ được import từ Đợt C (Yêu cầu 19). Trong khoảng giữa nó là ngoại lệ có ghi chú (task 21.2), ngoại lệ được gỡ ở task 24.1.
- (b) `luna/core/errors.py` được gieo ở đầu Đợt A (task 2) với lớp gốc và năm mã Đợt A cần, và hoàn tất ở Đợt C (Yêu cầu 22, task 27.1).
- (c) Tiêu chí 14.3 đòi baseline độ phức tạp "tại commit bắt đầu công việc" (`9ed70d2`), trong khi công cụ ratchet chỉ có từ Đợt B. Baseline vì vậy được sinh từ bản `git archive 9ed70d2`, không từ mã sau Đợt A (task 18.2); Đợt A chỉ đo để báo trước (task 15).

Bốn biến môi trường mới của Đợt A (`LUNA_APPROVER_KEY_FILE`, `LUNA_APPROVERS_FILE`, `LUNA_APPROVER_KEY_FINGERPRINT`, `LUNA_APPROVAL_TOKEN`) được đọc bằng `os.getenv` ở đúng một module adapter (`luna/adapters/approval/env.py`, task 3.6) và chuyển vào Luna_Settings ở Yêu cầu 19 (task 24.2).

Ghi chú môi trường cho người thực thi:

- Windows PowerShell. Trước khi đọc đầu ra tiếng Việt: `$env:PYTHONUTF8='1'` và `[Console]::OutputEncoding = [Text.Encoding]::UTF8`.
- `pytest` trong tài liệu này là `.\.venv\Scripts\python.exe -m pytest` (Python 3.14); `luna` là `.\.venv\Scripts\python.exe -m luna.cli`.
- `git push` in dòng `remote:` ra stderr nên PowerShell báo exit 1 dù thành công; kiểm bằng `git status` và `git log origin/<branch>`.
- Không có heredoc; commit message dài ghi vào tệp rồi `git commit -F <tệp>`.
- Tìm đệ quy: `Get-ChildItem luna -Recurse -Filter *.py | Select-String <mẫu>` (`Select-String -Path luna\**\*.py` chỉ quét một cấp).
- Chỉ làm việc trong `luna-harness`.
- "Bước Doc-Sync": mỗi khi thêm lệnh CLI, tool MCP hoặc giá trị `EventType`, chạy `luna docs sync --write`, xem `git diff`, rồi `pytest tests/test_docs_in_sync.py tests/test_docsync_wave1.py tests/test_docsync_wave2.py`.
- Chạy thử CLI luôn đặt `LUNA_STORAGE_DIR`, `LUNA_TICKETS_DIR`, `LUNA_APPROVERS_FILE`, `LUNA_APPROVER_KEY_FILE` trỏ vào một thư mục tạm trong repo và xoá thư mục đó sau khi xong.

## Tasks

- [x] 1. Đợt A — README nêu giới hạn hiện tại của cổng duyệt Type_1 (thay đổi đầu tiên của đợt)
  - Xin Owner đồng ý trước khi tạo nhánh/commit; khi được đồng ý: một nhánh riêng cho đợt, tách từ fix/p0-mcp-pin-dlp-aws-cli-utf8, commit nhỏ theo từng yêu cầu
  - Trước khi sửa: `git branch --show-current`, `git status`, `pytest` (kỳ vọng 222 passed); ghi kết quả làm mốc
  - Thêm vào `README.md`, ngay chỗ mô tả duyệt Type-1, một câu nêu rõ: cổng duyệt Type_1 hiện dựa trên phát hiện TTY và một agent chạy cùng shell vượt qua được. Viết ngoài các vùng marker Doc-Sync
  - Tạo `tests/test_docs_claims.py::test_readme_states_tty_gate_limitation` kiểm câu đó có mặt; chạy thêm `pytest tests/test_docs_in_sync.py`
  - Bằng chứng của 24.4 là kết quả test tại commit này (task 14 sẽ thay câu này và viết lại test)
  - _Requirements: 24.4_

- [x] 2. Đợt A — Gieo `luna/core/errors.py` với lớp gốc và năm mã lỗi Đợt A cần
  - Tạo `luna/core/errors.py`: `LunaError` (mang `code`, `message`, `details`), `HumanApprovalRequiredError` (`HUMAN_APPROVAL_REQUIRED`), `ApproverKeyNotRegisteredError` (`APPROVER_KEY_NOT_REGISTERED`), `TamperedBaselineError` (`TAMPERED_BASELINE`), `ConcurrentModificationError` (`CONCURRENT_MODIFICATION`), `EventLogWriteError` (`EVENT_LOG_WRITE_FAILED`)
  - Đây là khoảng trống thứ tự (b): chỉ gieo các lớp trên. Catalog đầy đủ, tài liệu mã lỗi và điểm bắt lỗi chung thuộc Yêu cầu 22 (task 27), không làm ở đây
  - Module chỉ import thư viện chuẩn; không import package `luna.*` nào ngoài `luna.core`
  - Test: `tests/test_errors.py::test_wave_a_error_codes_are_stable` (tham số hoá lớp → mã), `::test_luna_error_carries_code_message_details`. Test này chứng minh phần "mã lỗi" của các tiêu chí dưới; phần hành vi được chứng minh ở task 4, 7, 8, 9
  - _Requirements: 1.3, 6.2, 7.3, 11.6_

- [x] 3. Đợt A — Yêu cầu 2: Approver_Port, Approval_Guard, Signing_Key_Approver và nhóm lệnh `luna approver`
  - [x] 3.1 Khai báo `cryptography>=42,<52` làm dependency chạy thật
    - Sửa `pyproject.toml` mục `dependencies` (D1); dependency này đã có trần nên Yêu cầu 17 không phải sửa lại
    - Chạy `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"` rồi `.\.venv\Scripts\python.exe -c "import cryptography; print(cryptography.__version__)"`; ghi phiên bản
    - Test: `tests/test_dependency_declarations.py::test_cryptography_declared_with_major_cap` (đọc `pyproject.toml` bằng `tomllib`)
    - _Requirements: 2.12_

  - [x] 3.2 Approver_Port và định dạng Approval_Credential, Presigned_Approval_Token
    - Tạo `luna/core/ports/__init__.py`, `luna/core/ports/approver.py`: `ApprovalRequest`, `CredentialPayload`, `ApprovalCredential`, `VerifiedCredential`, lớp trừu tượng `Approver` (`issue`, `verify`) đúng giao diện ở mục "Components and Interfaces"; các exception nội bộ `ApproverUnavailableError`, `CredentialInvalidError` kế thừa `LunaError`
    - Trong cùng module: `canonical_json` (D1), mã hoá và giải mã token `luna-appr-v1.` + base64url (D4), `credential_ref` = 16 hex đầu của SHA-256 trên chữ ký. Module không import `cryptography`
    - Test `tests/test_approval_credential.py`: `test_payload_binds_object_id_content_hash_and_expiry`, `test_token_roundtrip_and_prefix`, `test_canonical_json_is_deterministic_with_unicode`, `test_malformed_token_is_rejected`, `test_credential_ref_is_16_hex`
    - _Requirements: 2.11, 2.17_

  - [x] 3.3 Hash nội dung đối tượng và phân loại Type_1 theo D3
    - Tạo `luna/core/security/content_hash.py`: hash cho CR, HITL_Checkpoint của phiên và Baseline đúng danh sách trường của D3; hàm phân loại checkpoint Type_1 (`type1_door`, hoặc `planning_gate`/`dependency_audit` khi `artifacts.bezos_door_classification.door_type == type_1_one_way`)
    - Hash không gồm trạng thái, lịch sử, thời điểm, trường quyết định
    - Test `tests/test_approval_content_hash.py`: `test_hash_ignores_status_history_and_decision_fields`, `test_hash_changes_when_any_covered_field_changes` (tham số hoá từng trường của ba loại đối tượng), `test_affected_task_ids_order_does_not_matter`, `test_type1_checkpoint_classification_matrix` (5 loại checkpoint × 2 loại door)
    - _Requirements: 2.7, 2.14_

  - [x] 3.4 Approval_Guard với `now` truyền vào và fingerprint ghim
    - Tạo `luna/core/security/approval_audit.py` (model `ApprovalAuditRecord` đủ trường của D8, cần cho kiểu trả về của guard) và `luna/core/security/approval_guard.py` (`ApprovalDecision`, `ApprovalGuard.authorize`)
    - Thứ tự kiểm đúng design: điểm vào `mcp`; có credential; có adapter; chữ ký và khoá đã đăng ký; `purpose`; `object_type` và `object_id`; `content_sha256`; hạn; fingerprint ghim. Dừng ở lỗi đầu tiên. Từ chối không ném lỗi mà trả `ApprovalDecision` có bản ghi audit
    - Tạo `tests/approval_fakes.py` (adapter giả thứ nhất) và `tests/conftest.py` (fixture dựng request, credential, guard)
    - Test `tests/test_approval_guard.py`: `test_valid_credential_is_accepted_with_verified_audit`, `test_denial_matrix` (tham số hoá đủ 10 mã `denial_reason` của D8), `test_first_failing_check_wins`, `test_guard_verifies_only_through_port` (spy trên `Approver.verify`), `test_missing_registered_key_is_denied`, `test_pinned_fingerprint_mismatch_is_denied`, `test_accept_records_key_fingerprint`
    - **Property 2: Credential gắn chặt với thứ được duyệt** — `test_property2_any_single_change_invalidates_credential` (tham số hoá: đổi id, đổi một byte nội dung thuộc hash, đổi mục đích, dịch `now` qua `expires_at`)
    - _Requirements: 2.1, 2.2, 2.6, 2.7, 2.8, 2.10, 2.11, 2.18, 2.19, 2.20_

  - [x] 3.5 TTY và chuỗi tự khai không có trọng lượng trong quyết định của guard
    - Chỉ thêm test, không đổi code của task 3.4 trừ khi test lộ lỗi
    - **Property 3: TTY và chuỗi tự do không có trọng lượng** — `tests/test_approval_guard.py::test_property3_tty_and_free_strings_never_grant_approval` (tham số hoá mọi tổ hợp `isatty` thật/giả, `claimed_name`, `claimed_signoff` có/không; không credential hợp lệ thì luôn từ chối)
    - `test_claimed_strings_only_land_in_claimed_fields` (giá trị tự khai chỉ xuất hiện ở `claimed_name`, `claimed_signoff` của bản ghi audit)
    - _Requirements: 2.3, 2.4, 2.10_

  - [x] 3.6 Module đọc biến môi trường của adapter duyệt và bộ đọc bí mật từ console
    - Tạo `luna/adapters/approval/__init__.py` và `luna/adapters/approval/env.py`: nơi duy nhất trong Đợt A đọc `LUNA_APPROVER_KEY_FILE`, `LUNA_APPROVERS_FILE`, `LUNA_APPROVER_KEY_FINGERPRINT` (nhiều giá trị cách nhau bằng dấu phẩy), `LUNA_APPROVAL_TOKEN`, và kiểm sự có mặt của `LUNA_APPROVER_PASSPHRASE`. Ghi chú trong module: chuyển vào Luna_Settings ở Yêu cầu 19
    - Tạo `luna/adapters/approval/console_secret.py`: chỉ đọc từ `CONIN$` (Windows) hoặc `/dev/tty` (POSIX), không bao giờ đọc `sys.stdin`; timeout mặc định 120 giây truyền qua constructor (nguyên tắc 2 của `AGENTS.md`); không có console hoặc hết giờ thì ném `ApproverUnavailableError`; một lần thử mỗi lần gọi. Tham khảo bản mẫu V1 ở `tmp/luna_passphrase_probe.py` (công cụ đo tạm, không nằm trong repo)
    - Test `tests/test_approval_env.py::test_approval_env_vars_read_in_exactly_one_module` (quét `luna/` tìm bốn tên biến ngoài `env.py` → 0), `::test_pinned_fingerprints_parse_comma_separated`
    - Test `tests/test_console_secret.py`: `test_never_reads_sys_stdin` (thay `sys.stdin` bằng đối tượng ném lỗi khi đọc), `test_no_console_device_is_refused`, `test_prompt_times_out_and_is_refused` (thiết bị giả không trả ký tự, timeout ngắn qua constructor)
    - Đường console thật không tự động hoá được ở đây; được chạy ở task 6
    - _Requirements: 2.14, 2.15_

  - [x] 3.7 Signing_Key_Approver (adapter mặc định)
    - Tạo `luna/adapters/approval/signing_key.py`: Ed25519 trên `b"luna-approval-v1\n" + canonical_json(payload)`; bọc khoá bằng scrypt `n=2^17, r=8, p=1` + AES-256-GCM với dữ liệu gắn kèm là Key_Fingerprint; Key_Fingerprint `SHA256:<64 hex>`; tệp khoá đúng mục "Data Models"; đọc và ghi `luna-approvers.json` (nhiều người duyệt, chọn khoá theo fingerprint trong credential, `label` là danh tính đã xác minh)
    - Passphrase tối thiểu 12 ký tự lúc tạo khoá. Nếu `LUNA_APPROVER_PASSPHRASE` có giá trị thì từ chối tạo credential và nêu rõ lý do. Bộ đọc bí mật được truyền qua constructor để test thay bằng bộ đọc giả
    - `issue` với `purpose="approve"` đặt `expires_at = issued_at + ttl`; với `purpose="baseline"` đặt `expires_at = null`
    - Test `tests/test_signing_key_approver.py`: `test_keygen_writes_encrypted_key_without_plaintext`, `test_short_passphrase_is_rejected`, `test_wrong_passphrase_is_rejected`, `test_sign_then_verify_returns_label_and_fingerprint`, `test_tampered_payload_fails_verification`, `test_unregistered_key_raises_not_registered`, `test_selects_key_by_fingerprint_among_many`, `test_passphrase_env_var_is_refused`, `test_issue_binds_id_hash_and_expiry`, `test_baseline_purpose_has_no_expiry`, `test_tampered_fingerprint_in_key_file_fails_decrypt`
    - Thêm `SigningKeyApprover` (dùng bộ đọc giả) vào fixture `tests/conftest.py` để các task sau tạo credential thật
    - _Requirements: 2.12, 2.14, 2.15, 2.17, 2.18_

  - [x] 3.8 Adapter giả thứ hai chứng minh quy tắc không phụ thuộc adapter
    - Thêm adapter giả thứ hai vào `tests/approval_fakes.py` (cơ chế khác adapter thứ nhất)
    - **Property 4: Quy tắc không phụ thuộc adapter** — `tests/test_approval_guard.py::test_property4_rules_identical_across_adapters`: chạy lại bảng của Property 2 và Property 3 với ba adapter (giả 1, giả 2, `SigningKeyApprover`) và khẳng định bảng kết quả giống nhau
    - _Requirements: 2.13_

  - [x] 3.9 Nhóm lệnh `luna approver keygen|register|show|presign`
    - Tạo `luna/adapters/cli/approver_commands.py` theo mẫu `governance_commands.py`; đăng ký trong `luna/cli.py` bằng `app.add_typer(approver_app, name="approver")`
    - `keygen [--label] [--force]`: hỏi passphrase hai lần, từ chối ghi đè khi thiếu `--force`, in Key_Fingerprint. `register [--label]`: ghi khoá công khai vào `luna-approvers.json`. `show [--json]`: in nhãn, fingerprint và dòng cấu hình mẫu để ghim ở CI. `presign <cr|session> <id> [--ttl 24h]`: in id, tóm tắt, hash nội dung **trước** lời nhắc passphrase, rồi in token; mặc định 24 giờ, trần 168 giờ
    - Không lệnh nào có tùy chọn nhận passphrase
    - Test `tests/test_approver_cli.py` (CliRunner, bộ đọc giả): `test_keygen_refuses_overwrite_without_force`, `test_register_writes_public_key_registry`, `test_show_json_lists_label_and_fingerprint`, `test_presign_shows_id_summary_hash_before_prompt` (bộ đọc giả ghi lại đầu ra đã in tại thời điểm được gọi), `test_presign_token_binds_id_hash_and_ttl`, `test_presign_ttl_above_168h_is_rejected`, `test_no_command_accepts_passphrase_option` (duyệt tham số của mọi lệnh `approver`, `approve`, `cr approve`, `verify-tests`)
    - Chạy bước Doc-Sync (bốn lệnh CLI mới)
    - _Requirements: 2.15, 2.16, 2.17_

- [x] 4. Đợt A — Yêu cầu 1, 3, 4: nối Approval_Guard vào mọi đường duyệt, Audit_Trail, phản hồi của MCP
  - [x] 4.1 Hàm dựng bản ghi audit dùng chung
    - Trong `luna/core/security/approval_audit.py`: một hàm dựng `ApprovalAuditRecord` cho ba kết quả `approved`, `rejected`, `denied`, và hai hàm ghi bản ghi vào CR (`history`, `decision_actor`, `decision_claimed_name`, `approval_channel`) và vào phiên (`audit_log`, `human_feedback_history`)
    - Không có credential kiểm đúng thì `identity = "unknown"`, `identity_verification = "unverified"`, `channel = "cli_unverified"` hoặc `"mcp"`. Chuỗi `"Lead"` không còn là giá trị mặc định
    - **Property 5: Audit không khẳng định điều chưa biết** — `tests/test_approval_audit.py::test_property5_identity_known_implies_verified_with_refs` (tham số hoá mọi tổ hợp đầu vào của hàm dựng)
    - Thêm `test_unverified_decision_records_unknown_identity`, `test_tty_only_caller_records_cli_unverified`, `test_actor_value_goes_to_claimed_name_only`, `test_denied_attempt_records_time_entry_point_and_reason`
    - _Requirements: 2.19, 3.1, 3.2, 3.3, 3.4, 3.6_

  - [x] 4.2 `TicketManager.approve_cr` và `reject_cr` đi qua guard
    - Sửa `luna/core/tickets.py`: `TicketManager` nhận `approval_guard` qua constructor; `approve_cr` bỏ `allow_type1_approval`, `approval_channel`, `human_signoff_ref`, nhận `credential`, `entry_point`, `claimed_name`, `claimed_signoff`
    - CR Type_1: giữ các kiểm tiền điều kiện đang có (tồn tại, lý do, trạng thái `HITL_PENDING`, cross-lock) rồi gọi guard trước khi đổi trạng thái; bị từ chối thì ghi `CR_APPROVAL_DENIED` vào `history`, lưu, phát event `APPROVAL_DENIED`, ném `HumanApprovalRequiredError`. Thiếu guard thì từ chối. CR Type_2: ghi audit `unverified` rồi duyệt như cũ. `reject_cr` ghi bản ghi audit `rejected`
    - Thêm `APPROVAL_DENIED` vào `EventType` (`luna/core/events.py`); chạy bước Doc-Sync
    - Viết lại `tests/test_tickets.py::test_cr_type1_full_lifecycle_and_spec_version_bump` (dòng 58–60): cũ → duyệt Type-1 chỉ với `actor="Lukas"`, `decision_actor == "Lukas"`; mới → cần credential, `decision_actor` là nhãn khoá đã kiểm, `"Lukas"` nằm ở `decision_claimed_name`
    - Viết lại `tests/test_tickets.py::test_cr_type2_direct_approve_after_assess` (dòng 84): cũ → truyền `allow_type1_approval=False`; mới → không còn tham số này, Type_2 duyệt không cần credential và audit ghi `unverified`
    - Viết lại `tests/test_tickets.py::test_cr_adversarial_transitions_and_mcp_type1_approval_block` (dòng 141, 147): cũ → `PermissionError` khi `allow_type1_approval=False`, rồi duyệt Type-1 không cần gì; mới → `HumanApprovalRequiredError` với `entry_point="mcp"`, không credential cũng bị từ chối, có credential mới được duyệt
    - Viết lại `tests/test_cr002_wave2_lineage_crosslock.py::test_cr_cross_lock_blocks_critical_bug_but_allows_low_bug` (dòng 219): cũ → duyệt Type-1 không cần gì sau khi đóng bug; mới → cần credential. Dòng 168, 182, 211 (`ValueError` do cross-lock) giữ nguyên kỳ vọng vì tiền điều kiện được kiểm trước guard
    - Test mới `tests/test_approval_wiring.py`: `test_cr_type1_without_credential_stays_hitl_pending_and_records_denial`, `test_cr_type1_with_valid_credential_is_approved`, `test_cr_type1_without_guard_is_denied`, `test_cr_reject_records_rejected_audit`
    - _Requirements: 1.2, 1.4, 3.1, 3.2, 3.6_

  - [x] 4.3 `DeliveryManager.resolve_hitl` đi qua guard
    - Sửa `luna/agents/delivery_manager.py`: `DeliveryManager` nhận `approval_guard` qua constructor; `resolve_hitl` nhận `credential`, `entry_point`, `claimed_name`, bỏ mặc định `actor="Lead"`
    - Khi `action == APPROVE` và checkpoint là Type_1 theo D3: gọi guard trước mọi thay đổi (trước cả việc ghi `human_feedback_history`, `log_action` và phát `HITLResolvedEvent`); bị từ chối thì phiên giữ `HITL_PENDING`, ghi bản ghi `denied` vào `audit_log`, phát `APPROVAL_DENIED`, ném `HumanApprovalRequiredError`
    - Checkpoint `intake_gate`, `intake_self_evaluated`, và `planning_gate`/`dependency_audit` của kế hoạch không phải Type-1: không đòi credential, audit ghi `unverified`. Nhánh `REJECT` ghi bản ghi `rejected`. Hành vi đặt `trust_level` giữ nguyên (N1 ngoài phạm vi)
    - Viết lại `tests/test_wave3_rework_hitl_cli.py::test_w3_hitl_feedback_approve_and_reject_with_exact_checkpoint_resume` (dòng 227–236): cũ → `resolve_hitl(APPROVE)` trên `type1_door` không cần gì thì `COMPLETED`; mới → cần credential từ adapter giả, không có thì `HumanApprovalRequiredError` và phiên vẫn `HITL_PENDING`
    - Test mới `tests/test_approval_wiring.py`: `test_session_type1_door_requires_credential`, `test_planning_gate_with_type1_plan_requires_credential`, `test_dependency_audit_with_type1_plan_requires_credential`, `test_planning_gate_with_type2_plan_needs_no_credential`, `test_intake_checkpoints_need_no_credential_and_record_unverified`, `test_denied_session_approval_changes_nothing_but_audit`
    - _Requirements: 1.1, 1.4, 3.1, 3.2, 3.6_

  - [x] 4.4 Luna_CLI: `luna approve`, vòng `run --interactive`, `luna cr approve`
    - Sửa `luna/cli.py` (`approve_command`, vòng `run -i`) và `luna/adapters/cli/governance_commands.py` (`cr_approve`): dựng `ApprovalRequest`; lấy credential từ `--approval-token` hoặc `LUNA_APPROVAL_TOKEN` (qua `env.py`), nếu không có thì gọi `issue` (in id, tóm tắt, hash trước lời nhắc passphrase); truyền xuống `resolve_hitl`/`approve_cr`. Dựng `SigningKeyApprover` và `ApprovalGuard` (kèm fingerprint ghim) tại điểm khởi tạo của CLI
    - Bị từ chối: giữ `HITL_PENDING`, in thông điệp kèm mã `HUMAN_APPROVAL_REQUIRED`, exit 1; `cr approve --json` in `{"ok": false, "error": {"code", "message", "reason"}}`. Mã thoát 2 vẫn dành cho "đang chờ người"
    - `--actor` không còn mặc định `"Lead"`; `--actor` và `--human-signoff` chỉ đi vào trường tự khai. `LUNA_STRICT_TTY_APPROVAL` vẫn được nhận, không còn tác dụng, in một dòng cảnh báo. Đối tượng không phải Type_1 chạy như cũ, không hỏi gì
    - Gỡ `enforce_type1_cli_approval`, `resolve_default_cli_actor`, `detect_cli_channel` khỏi `luna/core/security/human_auth.py`
    - Điểm design chưa phủ, phải hỏi Owner trước khi sửa: `cr assess` (`governance_commands.py:342`) cũng gọi `resolve_default_cli_actor` và test hiện có khẳng định actor mặc định là `AI-Agent`. Design gỡ hàm nhưng không nêu giá trị thay ở lệnh `assess`. Không tự chọn
    - Viết lại `tests/test_cr002_wave3_cli_privilege.py::test_human_auth_channel_and_default_actor_separation`: cũ → TTY cho actor `Lead`, non-TTY cho `AI-Agent`; mới → không có credential thì danh tính là `unknown`, kênh `cli_unverified`, bất kể TTY
    - Viết lại `::test_enforce_type1_cli_approval_matrix`: cũ → TTY được duyệt với `Lead`, non-TTY kèm `--human-signoff` được duyệt; mới → cả hai bị từ chối khi không có credential; chỉ credential hợp lệ được chấp nhận; Type_2 không cần credential
    - Viết lại `::test_cli_cr_assess_and_approve_privilege_enforcement`: cũ → bước 4 `--human-signoff` (không strict) exit 0, `approval_channel == cli_non_interactive`; mới → bước 4 exit 1 với `HUMAN_APPROVAL_REQUIRED`, thêm bước `--approval-token` hợp lệ exit 0 với kênh `presigned_token`; `cr show` vẫn hiển thị kênh duyệt đã ghi
    - Viết lại `tests/test_wave3_rework_hitl_cli.py::test_w3_cli_exit_codes_and_real_doctor` (dòng 300): cũ → `approve cli-demo-01 --offline-demo` exit 0; mới → không credential exit 1 và phiên vẫn `HITL_PENDING`; kèm `--approval-token` hợp lệ exit 0
    - Test mới `tests/test_approval_cli.py`: `test_approve_type1_session_without_credential_exits_1_with_code`, `test_approve_type1_session_with_presigned_token_exits_0`, `test_token_from_env_var_is_accepted`, `test_cr_approve_type1_without_credential_exits_1_with_code`, `test_actor_and_signoff_alone_are_denied`, `test_isatty_true_alone_is_denied` (vá `sys.stdin.isatty` trả `True`), `test_run_interactive_approve_choice_requests_credential`, `test_interactive_approval_shows_id_summary_hash_before_prompt`, `test_non_type1_objects_never_prompt`, `test_cli_default_approver_is_signing_key_approver`, `test_strict_tty_env_only_warns`
    - `test_approve_and_cr_approve_write_same_audit_field_set` (so tập khoá của bản ghi audit do hai lệnh ghi ra)
    - _Requirements: 1.1, 1.2, 1.3, 2.3, 2.4, 2.5, 2.9, 2.12, 2.16, 3.3, 3.4, 3.5_

  - [x] 4.5 Luna_MCP_Server: từ chối vô điều kiện và hướng dẫn báo Owner
    - Sửa `luna/adapters/mcp/server.py`: nhánh `approve` của `ticket_manage` truyền `entry_point="mcp"`, không có credential; tool không có tham số credential
    - Thêm hằng `TYPE1_MCP_GUIDANCE` (nguyên văn tiếng Anh ở D9), dùng ở mô tả tool `luna_ticket_manage` và ở trường `hint` của phản hồi từ chối. Phản hồi thêm `checkpoint_id` (`cr-<id>` viết thường), `status: "HITL_PENDING"`, `required_role: "Owner or Lead"`. Bỏ dòng gợi ý chạy `luna cr approve`
    - Test hiện có `tests/test_mcp_server.py` (dòng 183–195, mã `HUMAN_APPROVAL_REQUIRED`) giữ nguyên kỳ vọng
    - Test mới `tests/test_mcp_type1_guidance.py`: `test_denial_names_checkpoint_status_and_required_role`, `test_denial_hint_tells_agent_to_report_and_stop`, `test_denial_does_not_suggest_running_cli_approve`, `test_tool_description_contains_same_guidance`, `test_mcp_tool_has_no_credential_parameter`, `test_mcp_type2_approve_records_unverified_mcp_channel`
    - _Requirements: 1.5, 4.1, 4.2, 4.3_

  - [x] 4.6 Không đường duyệt nào vòng qua guard
    - **Property 1: Không có đường duyệt nào vòng qua guard** — `tests/test_approval_wiring.py::test_property1_no_entry_point_bypasses_guard`: tham số hoá điểm vào (`luna approve`, `luna cr approve`, vòng `run -i`, tool MCP, gọi thẳng `TicketManager` và `DeliveryManager`) × loại đối tượng Type_1 của D3; với guard do thám trả `denied` thì trạng thái giữ `HITL_PENDING`, với `accepted` thì trạng thái đổi và guard được gọi đúng một lần trước khi ghi
    - Chỉ thêm test; nếu test lộ đường vòng thì sửa ở đúng chỗ nối của task 4.2 đến 4.5
    - _Requirements: 1.1, 1.2, 1.3, 1.4, 1.5_

- [x] 5. Đợt A — Rà soát test hiện có sau khi nối guard (viết lại, không xoá)
  - Chạy tìm đệ quy trên `tests/`: `Get-ChildItem tests -Recurse -Filter *.py | Select-String` với từng mẫu `resolve_hitl`, `HITLAction.APPROVE`, `"approve"`, `approve_cr`, `allow_type1_approval`, `approval_channel`, `human_signoff`, `decision_actor`, `enforce_type1_cli_approval`, `resolve_default_cli_actor`, `detect_cli_channel`, `LUNA_STRICT_TTY_APPROVAL`
  - Mỗi kết quả phải thuộc một trong hai nhóm và được ghi vào báo cáo: đã viết lại ở task 4 (`test_cr002_wave3_cli_privilege.py`, `test_wave3_rework_hitl_cli.py`, `test_tickets.py`, `test_cr002_wave2_lineage_crosslock.py`), hoặc không đổi kỳ vọng kèm lý do (`test_cr002_wave1_stage_gate.py` dòng 122–135: duyệt checkpoint `intake_self_evaluated`, không phải Type_1; `test_mcp_server.py` dòng 183–195: MCP vẫn trả `HUMAN_APPROVAL_REQUIRED`)
  - Kiểm không test nào bị xoá: `git diff 9ed70d2 -- tests | Select-String '^-(async )?def test_'`; mỗi dòng tìm thấy phải có test thay thế cùng phạm vi
  - Chạy `pytest tests/test_cr002_wave1_stage_gate.py tests/test_cr002_wave2_lineage_crosslock.py tests/test_cr002_wave3_cli_privilege.py tests/test_tickets.py tests/test_wave3_rework_hitl_cli.py tests/test_mcp_server.py` rồi toàn bộ `pytest`
  - Các test của Knowledge Base và Baseline được viết lại cạnh task đổi hành vi của chúng (task 9 và 10)
  - _Requirements: 1.4, 2.3, 2.4_

- [x] 6. Đợt A — Kiểm chứng cổng Type_1 bằng tiến trình thật
  - [x] 6.1 Script `scripts/verify_type1_gate.ps1` và các kịch bản bị từ chối
    - Script đặt `LUNA_STORAGE_DIR`, `LUNA_TICKETS_DIR`, `LUNA_APPROVERS_FILE`, `LUNA_APPROVER_KEY_FILE` vào một thư mục tạm trong repo và xoá thư mục đó khi kết thúc. Khoá thử được tạo bằng API Python của adapter với một passphrase thử (không qua console) rồi đăng ký vào `luna-approvers.json` tạm
    - Bước 1: tạo phiên bằng `python -m luna.cli run "..." --offline-demo --session-id <id>` cho tới `HITL_PENDING` loại Type-1; tạo CR Type-1 và `cr assess`
    - Bước 2: qua `Start-Process -NoNewWindow` với stdout chuyển hướng (tiến trình con kế thừa console, `isatty()` là `True`), không token, chạy `python -m luna.cli approve <session> --reason ...` và `python -m luna.cli cr approve <id> --reason ...`
    - Bước 3: khẳng định cho cả hai: mã thoát khác 0; trạng thái vẫn `HITL_PENDING`; audit có bản ghi `denied`; không bản ghi nào có `identity` hay `decision_actor` bằng `Lead`; `channel` không phải `cli_tty`
    - Bước 4: lặp lại bước 2 với một tiến trình thứ hai bơm một passphrase sai vào bộ đệm console (helper bơm phím lấy từ bản mẫu V1, đặt cạnh script trong `scripts/`): vẫn bị từ chối, cùng các khẳng định của bước 3
    - Design không nêu cách đặt timeout ngắn cho lời nhắc; nếu hiện thực không có cách nào ngoài biến môi trường thì chạy với mặc định 120 giây (mỗi lệnh ở bước 2 chờ hết giờ) và ghi điều này vào báo cáo
    - Chạy script, lưu toàn bộ output vào báo cáo. Điều chưa kiểm được: macOS và Linux
    - _Requirements: 1.3, 2.3, 2.5, 2.10, 3.2, 3.3, 3.6_

  - [x] 6.2 Đường hợp lệ bằng Presigned_Approval_Token (cần Owner gõ passphrase một lần)
    - Thêm bước 5 vào `scripts/verify_type1_gate.ps1`: dừng và yêu cầu người chạy `python -m luna.cli approver presign session <id>` trong console thật — cần Owner gõ passphrase một lần; sau đó tiến trình không tương tác chạy `approve <session> --approval-token <token> --reason ...`
    - Khẳng định: mã thoát 0; phiên rời `HITL_PENDING`; audit ghi `identity_verification = verified`, `channel = presigned_token`, `key_fingerprint` khác rỗng và trùng fingerprint của khoá đã đăng ký
    - Ghi vào báo cáo: lời nhắc có hiện id, tóm tắt, hash trước khi hỏi passphrase hay không (quan sát bằng mắt trên console thật)
    - Nếu Owner chưa chạy được bước này: ghi "chưa kiểm" ở báo cáo checkpoint, không đánh dấu task xong
    - _Requirements: 2.9, 2.14, 2.16, 2.19_

- [x] 7. Đợt A — Yêu cầu 6: chống mất cập nhật khi CLI và MCP cùng ghi một phiên
  - [x] 7.1 Trường `revision` và so-rồi-ghi trong `SessionStorage.save`
    - `luna/core/state.py`: thêm `revision: int = 0` vào `SessionState`. `luna/core/persistence.py`: dưới cùng một `FileLock`, `save` đọc `revision` trên đĩa (tệp chưa có hoặc thiếu trường thì là 0), so với `session.revision`; khác thì ném `ConcurrentModificationError` kèm id phiên và không ghi; bằng thì tăng 1, ghi nguyên tử, rồi mới cập nhật đối tượng trong bộ nhớ
    - Làm trước task 8 vì cả hai sửa `SessionStorage.save`
    - Test `tests/test_session_revision.py`: `test_successful_save_increments_revision_by_one`, `test_stale_revision_is_rejected_and_disk_is_unchanged` (so byte tệp trước và sau), `test_legacy_file_without_revision_reads_as_zero`, `test_in_memory_revision_updates_only_after_write`
    - _Requirements: 6.1, 6.2, 6.4_

  - [x] 7.2 Hai tiến trình cùng ghi từ một `revision`
    - **Property 8: Ghi tuần tự hoá** — `tests/test_session_revision.py::test_property8_two_processes_same_revision_exactly_one_wins`: hai tiến trình con thật (`multiprocessing` hoặc `subprocess`) nạp cùng phiên, cùng chờ một tín hiệu rồi ghi; lặp 20 vòng; mỗi vòng đúng một lần ghi thành công, lần kia nhận `CONCURRENT_MODIFICATION`, và `revision` trên đĩa tăng đúng 1
    - Thêm `test_sequential_writers_each_increment_once`
    - _Requirements: 6.1, 6.3_

  - [x] 7.3 Luna_CLI và Luna_MCP_Server báo `CONCURRENT_MODIFICATION`
    - `luna/cli.py`, `luna/adapters/cli/governance_commands.py`: bắt `ConcurrentModificationError` tại các lệnh có ghi phiên, in mã và id phiên, exit 1. `luna/adapters/mcp/server.py`: trả envelope lỗi có mã và id phiên
    - Test `tests/test_session_revision.py`: `test_cli_reports_concurrent_modification_with_session_id`, `test_mcp_reports_concurrent_modification_with_session_id`
    - `test_cli_load_then_mcp_task_update_then_cli_save_keeps_mcp_update`: một lệnh CLI nạp phiên; ở giữa lệnh (vá một bước giữa nạp và lưu, ví dụ bước quét của `luna break --session-id`) tool `luna_task_update` của MCP cập nhật task và lưu; lệnh CLI lưu bản đã nạp → bị từ chối, và cập nhật task của MCP còn trên đĩa
    - _Requirements: 6.5, 6.6, 6.7_

  - [x] 7.4 Sửa từng chỗ ghi lộ ra dưới dạng `CONCURRENT_MODIFICATION` trong bộ test hiện có
    - Chạy toàn bộ `pytest`; với mỗi test fail vì `CONCURRENT_MODIFICATION`, xác định chỗ ghi trong 26 lời gọi lưu phiên: `luna/cli.py` (7), `luna/adapters/mcp/server.py` (4), `luna/agents/delivery_manager.py` (8), `luna/core/tasks.py` (1, dòng 136), `luna/core/tickets.py` (6, dòng 374, 408, 423, 448, 459, 689)
    - Mỗi chỗ là một lỗi mất cập nhật thật: sửa bằng cách nạp lại phiên trước khi ghi, không bằng cách bỏ kiểm `revision`. Chỗ ghi đè có chủ ý (`luna_evaluate_intake` và `luna evaluate` gọi lại với `session_id` đã có) phải nạp phiên đang có để mang `revision` hiện tại
    - Test đang dựng dữ liệu bằng cách lưu hai đối tượng mới cho cùng một id: sửa phần dựng dữ liệu của test (nạp lại rồi ghi), ghi một dòng "cũ → mới" cho từng test
    - Ghi vào báo cáo danh sách chỗ đã sửa (tệp, dòng, test đã lộ ra nó). Bằng chứng: toàn bộ `pytest` xanh và `pytest tests/test_session_revision.py`
    - _Requirements: 6.1, 6.2, 6.7_

- [x] 8. Đợt A — Yêu cầu 11: Event_Log đầy đủ, không phụ thuộc từng lệnh CLI
  - [x] 8.1 `entry_point`, DLP và lỗi ghi của Event_Log
    - `luna/core/events.py`: `BaseEvent` thêm `entry_point`. `luna/core/persistence.py`: `SessionStorage` nhận `entry_point` (`cli` hoặc `mcp`) lúc khởi tạo; `append_event` đóng dấu `entry_point`, lọc DLP nội dung event, rồi ghi; lỗi ghi ném `EventLogWriteError`
    - CLI và MCP khởi tạo `SessionStorage` với `entry_point` tương ứng và trả mã `EVENT_LOG_WRITE_FAILED` cho người gọi
    - Test `tests/test_event_log.py`: `test_each_event_has_type_utc_time_session_and_entry_point` (cho cả `cli` và `mcp`), `test_event_payload_is_dlp_filtered_before_write` (tham số hoá theo pattern secret), `test_event_log_write_failure_surfaces_error_code_cli`, `test_event_log_write_failure_surfaces_error_code_mcp`, `test_legacy_event_lines_without_entry_point_are_readable`
    - _Requirements: 11.4, 11.5, 11.6_

  - [x] 8.2 `SessionStorage.save` tự ghi event `SESSION_STATE_CHANGED`
    - `save` so khoá của `artifacts` và `gate_results` với bản trên đĩa (đã đọc ở task 7.1) và ghi một event gồm `revision`, `changed_artifacts`, `changed_gates` (tên gate và verdict), `status`. Thứ tự: ghi tệp phiên trước, ghi event sau, cùng dưới một khoá. Đây là sink bắt buộc, không phải subscriber thường của bus
    - Thêm `SESSION_STATE_CHANGED` vào `EventType`; chạy bước Doc-Sync
    - **Property 13: Mọi lần lưu phiên để lại event** — `tests/test_event_log.py::test_property13_every_state_changing_command_appends_event`: bảng tường minh các lệnh CLI và tool MCP có đổi Session_State; với từng mục, số dòng Event_Log sau lệnh lớn hơn trước lệnh
    - `test_command_table_covers_all_cli_commands_and_mcp_tools`: so bảng trên với danh sách do `luna.core.docsync` trích (`extract_cli_commands`, `extract_mcp_tools`); mỗi lệnh phải được xếp vào "đổi phiên" hoặc "không đổi phiên", lệnh mới chưa xếp thì test fail
    - Kiểm lại `tests/test_persistence.py` (dòng 50–51) và `tests/test_wave4b_telemetry_packaging.py` (dòng 156–176): nếu test đếm số dòng event thì cập nhật kỳ vọng và ghi "cũ → mới"
    - _Requirements: 11.1, 11.3_

  - [x] 8.3 `record_gate_result` dùng chung cho `break`, `test-live`, `verify-tests`
    - Thêm một hàm lõi trong `luna/core/` (design không đặt tên module): đặt `gate_results[...]` và phát `GateEvaluatedEvent` chứa tên gate và verdict
    - Dùng hàm này ở `break_command`, `test_live_command`, `verify_tests_command` của `luna/cli.py` và ở `sast_scan`, `verify_tests` của `luna/adapters/mcp/server.py`
    - Test `tests/test_event_log.py::test_gate_commands_with_session_id_log_gate_event` (tham số hoá `break`, `test-live`, `verify-tests` phía CLI và hai tool phía MCP; khẳng định có event `gate_evaluated` với tên gate và verdict). `test-live` dùng service mẫu trong `examples/` hoặc runner giả
    - _Requirements: 11.1, 11.2_

  - [x] 8.4 Một hàm tạo bus dùng chung thay bảy chỗ subscribe thủ công
    - `luna/cli.py`: thay bảy chỗ `event_bus.subscribe(... append_event ...)` (dòng 344, 482, 867, 933, 972, 1001, 1039) bằng một hàm tạo bus gắn sẵn bộ ghi Event_Log
    - Test `tests/test_event_log.py::test_cli_has_no_manual_event_log_subscription` (quét `luna/cli.py`, không còn lời gọi `subscribe` nào chứa `append_event`) và `::test_shared_bus_factory_persists_published_events`
    - Chạy lại `test_property13_every_state_changing_command_appends_event` và toàn bộ `pytest`
    - _Requirements: 11.1, 11.3_

- [x] 9. Đợt A — Yêu cầu 7: Baseline của Test_Integrity_Guard được ký (sau task 3)
  - [x] 9.1 Ký và kiểm Baseline trong lõi Test_Integrity_Guard
    - `luna/core/security/test_integrity.py`: Baseline lưu thêm `signature` là một Approval_Credential với `purpose = "baseline"`, `expires_at = null`, hash nội dung tính theo D3 (`test_dir`, `suite_hash`, `files_map`); trong phiên là `artifacts.baseline_test_signature`, trong tệp `--baseline-file` là khoá `signature`
    - Kiểm qua `ApprovalGuard`/Approver_Port: thiếu chữ ký, chữ ký sai hoặc hash nội dung lệch → `TAMPERED_BASELINE`; không có `luna-approvers.json` hoặc không có khoá khớp → `APPROVER_KEY_NOT_REGISTERED`; fingerprint khác giá trị ghim → `TAMPERED_BASELINE`. Lưu Baseline thì ghi Key_Fingerprint vào audit
    - Test `tests/test_baseline_signature.py`: `test_snapshot_stores_signature_with_baseline`, `test_missing_or_invalid_signature_is_tampered`, `test_missing_public_key_registry_returns_dedicated_error_not_pass`, `test_pinned_fingerprint_mismatch_is_tampered`, `test_signature_valid_regardless_of_elapsed_time` (truyền `now` cách 10 năm), `test_snapshot_audit_records_key_fingerprint`, `test_approve_credential_cannot_sign_baseline_and_vice_versa`
    - **Property 9: Baseline không ký hoặc bị sửa không bao giờ cho PASS** — `test_property9_any_mutation_of_stored_baseline_never_passes` (tham số hoá: bỏ chữ ký, đổi một hash tệp, đổi `suite_hash`, ký lại bằng khoá chưa đăng ký)
    - _Requirements: 7.1, 7.2, 7.3, 7.5, 7.9, 7.10, 7.11_

  - [x] 9.2 Lệnh `luna verify-tests` phía CLI
    - `luna/cli.py` `verify_tests_command`: `snapshot` hỏi passphrase để ký; không ký được (không console, hết giờ, sai passphrase, thiếu khoá) thì không ghi gì, Baseline đang có giữ nguyên, exit khác 0. `verify` trả đúng bảng kết quả của D10 và liệt kê tệp `MODIFIED`, `DELETED`, `ADDED`
    - Bỏ tùy chọn `--hash`; lệnh trả lỗi hướng dẫn dùng Baseline đã ký. Để dùng ở CI: `snapshot --baseline-file luna-test-baseline.json` (tệp được commit), CI chỉ chạy `verify`
    - Viết lại `tests/test_wave4a_watchdog_accuracy_wiring.py::test_m03_cli_session_attachment_and_verify_tests_tamper_detection` (dòng 242–267): cũ → `verify-tests snapshot` không cần khoá, exit 0; mới → snapshot dùng khoá từ fixture mới exit 0, không có khoá thì exit khác 0 và không ghi Baseline; các khẳng định về `verify` và phát hiện sửa tệp giữ nguyên
    - Kiểm lại `tests/test_quality_guards.py::test_test_integrity_guard_tamper_detection` (gọi thẳng API lõi): chỉ sửa nếu chữ ký của hàm đổi, ghi "cũ → mới" nếu có
    - Test mới `tests/test_baseline_signature.py`: `test_cli_snapshot_without_signer_writes_nothing_and_keeps_existing_baseline`, `test_cli_verify_lists_modified_and_deleted_files_with_nonzero_exit`, `test_cli_hash_option_is_removed`, `test_agent_resnapshot_without_key_cannot_reach_pass` (sửa tệp test, chạy lại `snapshot` không mở được khoá, `verify` kế tiếp khác PASS)
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.7, 7.8, 7.9_

  - [x] 9.3 Tool `luna_verify_tests` phía MCP
    - `luna/adapters/mcp/server.py`: `action = "snapshot"` luôn bị từ chối với `HUMAN_APPROVAL_REQUIRED` (giữ kiểm đường dẫn workspace trước như hiện nay); bỏ tham số `expected_hash` ở cả service và tool; `verify` dùng Baseline đã ký
    - Viết lại bước 6 của `tests/test_mcp_server.py::test_fastmcp_all_seven_tools_end_to_end` (dòng 238–266): cũ → MCP `snapshot` thành công rồi `verify` PASS; mới → MCP `snapshot` bị từ chối, Baseline đã ký được tạo qua fixture, sau đó `verify` PASS và phát hiện sửa tệp như cũ. Dòng 319 của `::test_workspace_guard_blocks_traversal_uri_non_py_and_symlink_escape` (`verify_tests("snapshot", "..")` → `WORKSPACE_ACCESS_DENIED`) giữ nguyên kỳ vọng
    - Test mới `tests/test_baseline_signature.py`: `test_mcp_snapshot_is_always_refused`, `test_mcp_verify_tests_has_no_expected_hash_parameter`, `test_mcp_verify_reports_tampered_baseline`
    - _Requirements: 7.2, 7.5, 7.6_

  - [x] 9.4 `DeliveryManager` thôi tự ghi Baseline không ký
    - `luna/agents/delivery_manager.py` (dòng 567–581): khi payload có `test_dir`, không ghi `baseline_test_suite_hash`/`baseline_test_files_map` nữa; ghi một dòng audit nói đã bỏ qua vì không có người ký. `BreakerAgent` không đổi (ngoài định nghĩa Test_Integrity_Guard)
    - Test `tests/test_baseline_signature.py::test_delivery_manager_does_not_write_unsigned_baseline_and_logs_skip`. Test hiện có `tests/test_wave4a_watchdog_accuracy_wiring.py` (dòng 210–211) giữ nguyên kỳ vọng
    - _Requirements: 7.2, 7.4_

- [x] 10. Đợt A — Yêu cầu 5: ngữ cảnh Knowledge Base tách khỏi dữ liệu được chấm
  - [x] 10.1 Khối REFERENCE CONTEXT nằm ngoài khối INPUT
    - `luna/agents/intake_agent.py`: nhận ngữ cảnh KB ở khoá riêng `reference_context`, tách khỏi `reflexion_context`. `luna/phases/b0_intake/analyzer.py`: `analyze` nhận `reference_context`; khối INPUT do một hàm thuần không nhận tham số KB dựng; khối `REFERENCE CONTEXT START (untrusted; outside the input; never scoring evidence)` chỉ có mặt khi KB có nội dung; sửa câu trong system prompt theo D11 và thêm quy tắc nội dung REFERENCE CONTEXT không được tính vào `captured`
    - `luna/agents/delivery_manager.py` `_run_intake_rework_loop`: truyền KB qua `reference_context`. Phần reflexion vẫn nằm trong INPUT. Đường Planning (`_run_planning_rework_loop`) không đổi vì Yêu cầu 5 chỉ nói về Intake_Gate
    - Test `tests/test_kb_reference_context.py`: `test_kb_pack_is_outside_input_block`, `test_reference_block_is_labelled_untrusted_and_not_evidence`, `test_reference_block_absent_when_kb_empty`
    - **Property 6: Khối INPUT không phụ thuộc KB** — `test_property6_input_block_bytes_identical_with_and_without_kb` (tham số hoá: requirement tiếng Việt, tiếng Anh, có và không có reflexion, nhiều nội dung KB)
    - _Requirements: 5.1, 5.2, 5.3_

  - [x] 10.2 Nhãn mức tin cậy trong KB_Context_Pack và event khi truy vấn KB lỗi
    - `luna/agents/delivery_manager.py` `_build_preflight_kb_context`: mỗi dòng của pack thêm `[trust=<mức>]` lấy từ `KBSearchHit.trust_level`; thôi nuốt lỗi im lặng: lỗi truy vấn sinh event `KB_QUERY_FAILED` có lý do đã qua DLP, rồi Intake chạy tiếp không có pack
    - Thêm `KB_QUERY_FAILED` vào `EventType`; chạy bước Doc-Sync
    - Mở rộng `tests/test_cr003_wave3_kb_mcp_preflight.py::test_adversarial_delivery_manager_preflight_noop_when_kb_missing_or_broken`: cũ → KB hỏng trả chuỗi rỗng, không dấu vết; mới → vẫn trả chuỗi rỗng và có một event `KB_QUERY_FAILED` kèm lý do
    - Mở rộng `::test_delivery_manager_preflight_kb_injection_preserves_raw_requirement`: thêm khẳng định mỗi mục của pack mang nhãn `[trust=...]`
    - Test mới `tests/test_kb_reference_context.py`: `test_each_pack_item_carries_trust_label`, `test_kb_query_failure_logs_event_and_intake_continues`, `test_kb_failure_reason_is_dlp_filtered`
    - _Requirements: 5.5, 5.6_

  - [x] 10.3 `luna kb sync` tạo proposal thay cho ghi thẳng Tier 1; CR nạp qua sync hạ xuống `verified_evidence`
    - `luna/core/kb/worker.py`: `_bootstrap_agents_md` giữ phần tách nguyên tắc, đổi phần ghi sang `create_proposal` với `proposed_tier = 1`, `source_event = "kb_sync"`, `source_ref = "AGENTS.md#<số thứ tự>"`; `_ingest_ticket_file` gán `verified_evidence` cho CR đã duyệt. `luna/adapters/cli/kb_commands.py`: `kb sync` in số proposal đang chờ và lệnh `luna kb inbox`
    - Đường `handle_event` (N3) không đổi
    - Viết lại `tests/test_cr003_wave2_kb_worker_cli.py::test_worker_bootstrap_sync_idempotent_and_skips_unverified` (dòng 114–132): cũ → sync tạo 2 đơn vị Tier 1 từ `AGENTS.md`; mới → 0 đơn vị Tier 1, 2 proposal đang chờ, sync lần hai không tạo proposal trùng; đếm lại ngưỡng `added` và `noop`
    - Viết lại `::test_cli_kb_end_to_end_json` (dòng 201–262): cũ → sau `sync --bootstrap` có `active_principles == 2`; mới → 0 cho tới khi `kb accept` hai proposal, sau đó là 2; đếm lại `total_active`
    - Test mới `tests/test_kb_sync_proposals.py`: `test_accepting_proposal_promotes_content_to_tier1`, `test_dismissed_proposal_is_not_proposed_again`, `test_cr_ticket_ingested_as_verified_evidence`, `test_sync_prints_pending_proposal_count`
    - **Property 7: `sync` không tạo Tier 1 và không tạo `human_approved`** — `test_property7_sync_on_fresh_kb_creates_no_tier1_and_no_human_approved` (tham số hoá vài workspace mẫu: có và không có `AGENTS.md`, có ticket CR đã duyệt, có docs)
    - _Requirements: 5.4, 5.7_

  - [x] 10.4 Đơn vị Tier 1 cũ do bootstrap tạo
    - `luna/core/kb/worker.py`: ở mỗi lần `sync` (lũy đẳng), đơn vị Tier 1 có `source_uri = "AGENTS.md"` và tag `bootstrap` được đánh dấu `stale` bằng `mark_stale` sẵn có và có proposal tương ứng. Đơn vị `stale` không vào danh sách Tier 1 luôn được nạp. Đơn vị Tier 1 do người tạo bằng đường khác không bị chạm
    - Design ghi "lần sync đầu sau thay đổi"; code hiện chỉ gọi `_bootstrap_agents_md` khi có `--bootstrap` hoặc KB rỗng (`worker.py:405`). Task này chạy bước đánh dấu ở mọi lần sync để tiêu chí 5.7 đúng với KB đã tồn tại; ghi điều này vào báo cáo
    - Test `tests/test_kb_sync_proposals.py`: `test_legacy_bootstrap_tier1_units_become_stale_with_proposals` (dựng KB kiểu cũ bằng `upsert_unit` như code `9ed70d2`), `test_stale_units_are_not_in_always_loaded_tier1`, `test_human_created_tier1_units_are_untouched`, `test_legacy_migration_is_idempotent`
    - _Requirements: 5.4, 5.7_

- [x] 11. Đợt A — Yêu cầu 8: DLP ở ranh giới vào trước khi lưu
  - [x] 11.1 `sanitize_data` và `sanitize_model` dùng chung trong lõi DLP
    - `luna/core/security/dlp.py`: thêm `sanitize_data` (dict, list, chuỗi lồng nhau) và `sanitize_model` (đối tượng Pydantic). `luna/cli.py` `_dlp_sanitize_data` và `luna/adapters/mcp/security.py` `sanitize_for_mcp` gọi sang hàm lõi, giữ tên cũ
    - **Property 10: DLP lũy đẳng** — `tests/test_dlp_inbound.py::test_property10_sanitize_is_idempotent_per_pattern` (tham số hoá theo từng pattern của `ZeroTrustDLP` và các tổ hợp; dùng lại 13 mẫu của V4 ở `tmp/luna_dlp_probe.py` (công cụ đo tạm, không nằm trong repo)). Bản dùng dữ liệu sinh tự động thuộc Yêu cầu 16 (task 20.2)
    - `test_sanitize_data_handles_nested_structures`, `test_legacy_helpers_delegate_to_core`
    - _Requirements: 8.5_

  - [x] 11.2 Lọc đầu ra có cấu trúc của LLM trước khi vào Session_State
    - `luna/agents/base.py` `run_isolated`: lọc kết quả có cấu trúc trước khi trả về người gọi (trừ kết quả là `SessionState`). Lọc tại chỗ ghi ở hai đường gọi thẳng `IntakeAnalyzer` không qua agent: `luna/cli.py` lệnh `intake` (dòng 350–374) và `evaluate` (dòng 484), cùng `luna/adapters/mcp/server.py` `evaluate_intake` (dòng 171)
    - **Property 11: Secret từ LLM không nằm lại trên đĩa** — `tests/test_dlp_inbound.py::test_property11_llm_secret_never_reaches_session_file`: LLM giả trả chuỗi khớp từng pattern secret trong từng trường chuỗi, cho từng agent gọi LLM (`IntakeAgent`, `PlanningAgent`, `ReviewerAgent`, `PlanningReviewerAgent`) và cho ba đường gọi thẳng analyzer; đọc tệp phiên thô và khẳng định không chứa chuỗi đó
    - _Requirements: 8.1, 8.3_

  - [x] 11.3 Đầu ra `--json` có dữ liệu phiên đi qua DLP
    - Thêm một hàm phát JSON dùng chung có DLP; dùng ở mọi lệnh in dữ liệu Session_State với `--json`: `luna show --json`, `luna sessions --json` (`luna/cli.py`) và các lệnh `task`, `cr`, `bug` có in dữ liệu phiên (`luna/adapters/cli/governance_commands.py`)
    - Test `tests/test_dlp_inbound.py::test_json_session_output_is_dlp_filtered`: ghi thẳng một tệp phiên có secret xuống đĩa, chạy từng lệnh trong bảng tham số với `--json`, khẳng định đầu ra không chứa secret. `test_json_emitters_all_use_shared_function` (quét mã: không còn `json.dumps(session.model_dump...)` in thẳng)
    - _Requirements: 8.4_

  - [x] 11.4 Test chứng minh body phản hồi của `test-live` đã qua DLP (không đổi code)
    - Code tại `luna/cli.py:1642` đã lọc `live_execution_report` trước khi ghi vào phiên (design G1, V3). Không sửa code. Hai đường `--save-report` và bảng in console (N2) nằm ngoài phạm vi
    - Test `tests/test_dlp_inbound.py::test_test_live_response_body_is_sanitized_before_session_write` (dựng từ `tmp/luna_dlp_probe.py` (công cụ đo tạm, không nằm trong repo): report có secret trong `response_body_snippet`, đi qua đúng hàm mà `test_live_command` dùng, tệp phiên không chứa secret)
    - _Requirements: 8.2_

- [x] 12. Đợt A — Yêu cầu 9: `extra_env` đi qua bộ lọc môi trường của sandbox
  - [x] 12.1 Hàm `filter_extra_env` và danh sách cho phép
    - `luna/execution/lifecycle/runtime.py`: thêm `filter_extra_env(extra_env, allowlist) -> (kept, dropped_names)` dùng chung `SENSITIVE_ENV_MARKERS`. `luna/execution/models.py`: `ServiceConfig` thêm `env_allowlist: list[str]`
    - Test `tests/test_sandbox_extra_env.py`: `test_sensitive_names_in_extra_env_are_dropped` (tham số hoá theo từng dấu hiệu của `SENSITIVE_ENV_MARKERS`), `test_allowlisted_name_is_kept_even_if_sensitive`, `test_dropped_report_contains_names_not_values`
    - _Requirements: 9.1, 9.2, 9.3_

  - [x] 12.2 Áp cùng bộ lọc cho hai runtime và báo tên biến bị loại
    - `build_sanitized_env` (Local, bỏ `sanitized.update(extra_env)` không lọc) và `build_docker_command` (Docker, vòng `config.env_vars` ở dòng 313) cùng gọi `filter_extra_env`. Tên bị loại ghi log mức warning và lộ qua thuộc tính `dropped_env_names`; `luna test-live` in các tên đó, không in giá trị. Không thêm cờ dòng lệnh mới
    - **Property 12: `extra_env` không vượt bộ lọc** — `tests/test_sandbox_extra_env.py::test_property12_sensitive_extra_env_never_reaches_child_in_both_runtimes` (tham số hoá tên biến × `HardenedLocalRuntime` và `DockerSandboxRuntime`; với Docker kiểm danh sách tham số `-e` của lệnh dựng ra, không chạy Docker)
    - `test_both_runtimes_report_same_dropped_names`, `test_test_live_prints_dropped_names_without_values`
    - _Requirements: 9.1, 9.2, 9.3, 9.4_

- [x] 13. Đợt A — Yêu cầu 10: kết quả SAST nói đúng phạm vi đã kiểm
  - [x] 13.1 Pattern có prefix cố định: phân biệt hoa thường và có ranh giới từ
    - `luna/phases/b5_breaker/sast.py`: bốn pattern `sk-`, `AIza`, `ghp_`, `AKIA` bỏ `re.IGNORECASE` và thêm `\b`
    - Test `tests/test_sast_credentials.py`: `test_fixed_prefix_rules_are_case_sensitive` (tham số hoá bốn prefix: đúng hoa thường thì có finding, sai hoa thường thì không), `test_fixed_prefix_rules_respect_word_boundary`, `test_sk_2024_0001_yields_no_sk_finding`
    - Chạy lại `pytest tests/test_breaker.py tests/test_mcp_server.py tests/test_wave3_rework_hitl_cli.py`; test nào dựa vào so khớp không phân biệt hoa thường thì ghi "cũ → mới"
    - _Requirements: 10.3, 10.4_

  - [x] 13.2 Rule `HARDCODED_CREDENTIAL` tìm bằng AST
    - Thêm rule mức `HIGH` theo D16: (a) hằng chuỗi khớp `^Bearer\s+\S{8,}`; (b) phép gán, tham số có tên hoặc khoá dict mà tên khớp `password|passwd|secret|token|api_?key` (không phân biệt hoa thường) với giá trị là hằng chuỗi từ 4 ký tự, hoặc tập hợp chứa hằng chuỗi như vậy. Mỗi dòng nguồn tối đa một finding của rule này. Không dính comment và docstring
    - Test `tests/test_sast_credentials.py`: `test_hardcoded_credential_positive_cases` (tham số hoá: `Bearer`, phép gán, tham số có tên, khoá dict, tập hợp chuỗi), `test_comments_and_docstrings_are_not_flagged`, `test_short_values_and_non_literals_are_not_flagged`, `test_at_most_one_finding_per_source_line`, `test_rule_severity_is_high`
    - _Requirements: 10.1_

  - [x] 13.3 Số rule và nhóm rule cạnh điểm; `luna break --json`
    - `SASTScanner.RULE_CATALOG` liệt kê mọi rule kèm nhóm (`secrets`, `injection`, `deserialization`, `crypto`). `luna/cli.py` `break_command`: in số rule và số rule theo nhóm cạnh điểm Robustness; khi không có finding in "không phát hiện theo N rule đã kiểm"; thêm tùy chọn `--json` với `rules_checked` và `rule_groups` (design G2)
    - Test `tests/test_sast_credentials.py`: `test_break_output_shows_rule_count_and_groups_next_to_score`, `test_clean_file_message_names_number_of_rules_checked`, `test_break_json_contains_rules_checked_and_rule_groups`, `test_rule_catalog_matches_rules_actually_run`
    - _Requirements: 10.5, 10.6, 10.7_

  - [x] 13.4 `examples/vietqr_service.py` không còn được 5.0
    - Test `tests/test_sast_credentials.py::test_vietqr_example_reports_hardcoded_credential_and_score_below_5` (ít nhất một finding `HARDCODED_CREDENTIAL` ở dòng 42, điểm Robustness nhỏ hơn 5.0; design dự kiến 4,0 và `WARN`)
    - Chạy thật `python -m luna.cli break examples\vietqr_service.py --json` và ghi đầu ra, mã thoát vào báo cáo
    - _Requirements: 10.2_

- [x] 14. Đợt A — README mô tả cơ chế duyệt đã phát hành và giới hạn của nó
  - Thay câu của task 1 trong `README.md` bằng nội dung tiêu chí 24.5: duyệt Type_1 qua Approver_Port với Signing_Key_Approver (passphrase gõ trên console, Presigned_Approval_Token cho CI), kèm ba giới hạn ở mục "Giới hạn đã biết" của design: (1) dưới một tài khoản hệ điều hành agent thay được `luna-approvers.json` rồi tự ký; không ngăn trước, phát hiện sau qua Key_Fingerprint trong Audit_Trail, fingerprint ghim ở CI và `git diff`; (2) lời nhắc đọc từ console không chứng minh có người, rào chắn là việc agent không biết passphrase; (3) tệp khoá đã mã hoá nằm trong tầm đọc của agent, passphrase yếu có thể bị dò ngoại tuyến
  - Viết lại `tests/test_docs_claims.py::test_readme_states_tty_gate_limitation` thành `::test_readme_describes_approver_mechanism_and_known_limits`: cũ → README nêu cổng dựa trên TTY và agent vượt được; mới → README nêu cơ chế mới và đủ ba giới hạn, không còn câu cũ
  - Chạy `pytest tests/test_docs_claims.py tests/test_docs_in_sync.py`
  - _Requirements: 24.5_

- [x] 15. Đợt A — Checkpoint bắt buộc: dừng và báo Owner
  - Chạy `ruff check luna tests` và toàn bộ `pytest`; ghi đúng số pass và fail; test fail thì kèm output. Chạy lại `scripts/verify_type1_gate.ps1` và đưa output vào báo cáo
  - Chạy lại phần rà soát của task 5 cho toàn bộ Đợt A (gồm cả test của Knowledge Base và Baseline): `git diff 9ed70d2 -- tests | Select-String '^-(async )?def test_'`
  - Đo trước cho khoảng trống thứ tự (c), không hiện thực gì: xuất `git archive 9ed70d2 luna` ra một thư mục tạm, chạy `ruff check luna --select C901 --config "lint.mccabe.max-complexity=15" --output-format concise` trên bản đó và trên nhánh; liệt kê hàm có độ phức tạp tăng so với `9ed70d2`
  - Báo cáo bốn phần: việc đã làm; bằng chứng (lệnh và kết quả); điều chưa kiểm được (đường console trên macOS và Linux, shell tool của Claude Code và Cursor, bước 6.2 nếu Owner chưa chạy); điều Owner phải quyết (điểm `cr assess` ở task 4.4; mọi chỗ design với code không khớp đã gặp; nhánh Đợt B lấy mã Đợt A bằng cách nào)
  - DỪNG. Không bắt đầu Đợt B khi chưa có trả lời của Owner
  - _Requirements: 1.3, 2.5_

- [x] 16. Đợt B — Yêu cầu 12: CI chạy trên bản cài sạch
  - Xin Owner đồng ý trước khi tạo nhánh/commit; khi được đồng ý: một nhánh riêng cho đợt, tách từ fix/p0-mcp-pin-dlp-aws-cli-utf8, commit nhỏ theo từng yêu cầu
  - [x] 16.1 Tệp workflow `.github/workflows/ci.yml`
    - Theo D18: chạy khi push và pull request; ma trận `ubuntu-latest`, `windows-latest` × Python 3.11, 3.12; mỗi job tạo venv mới, `pip install -e ".[dev]"`, rồi lần lượt `ruff check luna tests`, `mypy luna`, `pytest --cov=luna --cov-fail-under=76`, smoke `luna --help` và `luna version`. Trên Windows smoke chạy với `PYTHONIOENCODING=cp1252` và code page 1252
    - Bước kiểm ratchet độ phức tạp được thêm ở task 18.3; bước kiểm Import_Contract được thêm ở Đợt C (task 23.5). Bước `mypy` và nhóm rule mở rộng chỉ xanh sau task 17 và 18
    - Kiểm cú pháp YAML bằng một lệnh chạy thật: `.\.venv\Scripts\python.exe -c "import yaml,sys; yaml.safe_load(open('.github/workflows/ci.yml', encoding='utf-8')); print('ok')"` (chạy trước task 21.2, khi `pyyaml` còn trong `.venv`)
    - Test `tests/test_ci_workflow.py` (kiểm bằng văn bản, không cần thư viện YAML): `test_matrix_has_ubuntu_windows_py311_py312`, `test_triggers_on_push_and_pull_request`, `test_installs_dev_extra_into_fresh_venv`, `test_steps_run_in_order_lint_typecheck_tests_smoke`, `test_coverage_gate_is_76`, `test_windows_smoke_forces_cp1252`
    - _Requirements: 12.1, 12.2, 12.3, 12.6_

  - [x] 16.2 Chạy các bước tương đương tại máy này
    - Trên máy này (Windows, Python 3.14) chỉ kiểm được cú pháp YAML và chạy các bước tương đương: tạo venv mới trong một thư mục tạm, `pip install -e ".[dev]"`, chạy từng lệnh của workflow theo đúng thứ tự; ghi mã thoát từng bước và phần trăm coverage tổng
    - Smoke cp1252: `$env:PYTHONIOENCODING='cp1252'; chcp 1252; python -m luna.cli --help; python -m luna.cli version` → cả hai exit 0
    - Test `tests/test_ci_workflow.py::test_help_and_version_exit_zero_under_cp1252` (tiến trình con với `PYTHONIOENCODING=cp1252`). Nếu `tests/test_wave4c_hotfixes.py` đã có test tương đương của bản vá P0 thì dẫn tên test đó, không viết trùng
    - Điều chưa kiểm được ở bước này: runner Ubuntu, Python 3.11 và 3.12
    - _Requirements: 12.2, 12.3, 12.5, 12.6_

  - [x] 16.3 [CHỈ SAU KHI OWNER ĐỒNG Ý PUSH] Bằng chứng CI chạy thật
    - Tiêu chí 12.1 và 12.4 chỉ chứng minh được sau khi nhánh được push với sự đồng ý của Owner. Đây là mục duy nhất trong kế hoạch có liên quan tới push; không tự push
    - Khi Owner đã push: ghi đường dẫn lần chạy trên GitHub Actions, trạng thái của đủ bốn job trong ma trận (12.1) và trạng thái của commit
    - Với 12.4 cần một lần chạy có bước thất bại và commit được báo thất bại; cách tạo lần chạy đó (ví dụ một commit thử trên nhánh riêng rồi hoàn lại) do Owner quyết
    - Chưa có push thì ghi "chưa kiểm" ở báo cáo checkpoint, không đánh dấu task xong
    - _Requirements: 12.1, 12.4_

- [x] 17. Đợt B — Yêu cầu 13: kiểm kiểu tĩnh
  - [x] 17.1 Khai báo và cấu hình Type_Checker
    - `pyproject.toml`: thêm `mypy>=1.10,<3` vào extra `dev`; thêm mục `[tool.mypy]` với `ignore_missing_imports` (D19)
    - Chạy `.\.venv\Scripts\python.exe -m pip install -e ".[dev]"` và `.\.venv\Scripts\python.exe -m mypy --version`; chạy `mypy luna` và ghi số lỗi theo loại làm mốc (review đo 70 lỗi, 42 `union-attr` tại `9ed70d2`; số sau Đợt A sẽ khác, phải đo lại)
    - Test `tests/test_dependency_declarations.py::test_mypy_declared_in_dev_extra`
    - _Requirements: 13.1_

  - [x] 17.2 Giá trị Optional là `None` tại điểm dùng báo lỗi có mã
    - Thêm `InternalStateError` vào `luna/core/errors.py` (kế thừa `LunaError`; design không nêu chuỗi mã, dùng `INTERNAL_STATE_ERROR` và xác nhận lại khi hoàn tất catalog ở task 27.1)
    - Sửa các lỗi `union-attr` trong `luna/agents/delivery_manager.py` và `luna/cli.py` bằng kiểm `None` tường minh ném `InternalStateError`, không dùng `assert`
    - Test `tests/test_internal_state_errors.py`: tham số hoá các điểm dùng đã sửa (dựng trạng thái mà giá trị là `None`, khẳng định lỗi là `LunaError` có mã); `test_no_assert_used_for_optional_narrowing_in_delivery_manager_and_cli` (quét AST hai tệp)
    - _Requirements: 13.3_

  - [x] 17.3 `mypy luna` báo 0 lỗi; mỗi `# type: ignore` có mã và lý do
    - Sửa các lỗi còn lại trên toàn package `luna`. Chỗ buộc phải bỏ qua thì ghi `# type: ignore[<mã>]  # <lý do>`
    - Lệnh chứng minh: `.\.venv\Scripts\python.exe -m mypy luna` → exit 0, ghi dòng tổng kết
    - Test `tests/test_type_ignore_comments.py::test_every_type_ignore_has_error_code_and_reason` (quét `luna/`)
    - _Requirements: 13.2, 13.4_

- [x] 18. Đợt B — Yêu cầu 14: bộ rule Linter mở rộng và baseline độ phức tạp không tăng
  - [x] 18.1 Bật các nhóm rule và sửa vi phạm
    - `pyproject.toml` `[tool.ruff.lint]`: bật `I`, `B`, `UP`, `ASYNC`, `RUF006`, `RUF012`, `RUF100`, `C901`, `PLR0912`, `PLR0915`, `TID` (giữ `E`, `F`, `W`); `max-complexity = 15`
    - Sửa vi phạm của `I`, `B`, `UP`, `ASYNC`, `RUF012`, `RUF100`, `TID`. Vi phạm `RUF006` ở `luna/core/events.py:114` được sửa ở task 19.1; không thêm `# noqa` cho nó
    - Test `tests/test_lint_config.py::test_required_rule_groups_are_enabled`, `::test_complexity_threshold_is_15` (đọc `pyproject.toml` bằng `tomllib`)
    - _Requirements: 14.1_

  - [x] 18.2 `complexity-baseline.json` sinh từ `9ed70d2`
    - Khoảng trống thứ tự (c): baseline là danh sách hàm vượt ngưỡng tại commit bắt đầu công việc. Xuất `git archive 9ed70d2 luna` ra thư mục tạm, chạy `ruff check --select C901` với ngưỡng 15 trên bản đó, ghi tên hàm, tệp và giá trị độ phức tạp vào `complexity-baseline.json` ở gốc repo
    - Hàm trong baseline mang `# noqa` có mã (`C901`, kèm `PLR0912`, `PLR0915` nếu cần). Hàm không có trong baseline không được thêm `# noqa`
    - Test `tests/test_lint_config.py::test_baseline_lists_function_file_and_complexity`, `::test_every_c901_noqa_is_in_baseline`
    - _Requirements: 14.3_

  - [x] 18.3 `scripts/complexity_ratchet.py` và bước CI
    - Script chạy ruff với `--ignore-noqa --select C901 --output-format json`, so với `complexity-baseline.json`; exit khác 0 khi có hàm vượt ngưỡng ngoài baseline hoặc hàm trong baseline tăng độ phức tạp. Thêm bước chạy script vào `.github/workflows/ci.yml`
    - Test `tests/test_complexity_ratchet.py` (nạp kết quả ruff giả): `test_new_function_over_threshold_fails`, `test_baseline_function_increase_fails`, `test_equal_or_lower_complexity_passes`, `test_noqa_on_new_function_does_not_hide_it`; cập nhật `tests/test_ci_workflow.py::test_ci_runs_complexity_ratchet`
    - Chạy thật `.\.venv\Scripts\python.exe scripts\complexity_ratchet.py` trên nhánh. Nếu một hàm trong baseline đã tăng độ phức tạp do thay đổi của Đợt A thì giảm lại về không lớn hơn giá trị baseline ngay trong task này (đây là tiêu chí 23.1, không phải refactor mở rộng); ghi tên hàm và giá trị trước, sau vào báo cáo
    - _Requirements: 14.4, 23.1_

  - [x] 18.4 `ruff check` trả exit 0 với cấu hình mới
    - Chạy sau task 19.1. Lệnh chứng minh: `ruff check luna tests` → exit 0; `ruff check luna tests --statistics` ghi vào báo cáo
    - Test `tests/test_lint_config.py::test_ruff_check_exits_zero` (gọi ruff bằng tiến trình con trên repo)
    - _Requirements: 14.2_

- [x] 19. Đợt B — Yêu cầu 15: Event_Bus giữ tham chiếu task của subscriber async
  - [x] 19.1 Giữ tham chiếu task cho tới khi hoàn tất
    - `luna/core/events.py`: `EventBus` giữ một `set` các task đang chạy, gỡ trong `done_callback` (D21); bỏ `loop.create_task(res)` không giữ tham chiếu ở `publish_sync`
    - Test `tests/test_event_bus_tasks.py`: `test_scheduled_task_is_referenced_until_done`, `test_all_async_subscribers_run_despite_gc` (gọi `gc.collect()` giữa lúc lên lịch và lúc thực thi, với nhiều subscriber)
    - Lệnh chứng minh: `ruff check luna --select RUF006` → exit 0
    - _Requirements: 15.1, 15.3_

  - [x] 19.2 Ghi log lỗi của subscriber async
    - `done_callback` ghi log lỗi kèm loại event và tên subscriber; `publish` (async) ghi log từng exception mà `gather` trả về; các subscriber còn lại vẫn nhận event
    - Test `tests/test_event_bus_tasks.py`: `test_failing_async_subscriber_is_logged_with_event_type_and_name` (cho cả `publish_sync` và `publish`), `test_other_subscribers_still_receive_event`
    - _Requirements: 15.2_

- [x] 20. Đợt B — Yêu cầu 16: property-based test cho DLP, SAST và Intake_Scaffold
  - [x] 20.1 Khai báo Hypothesis
    - `pyproject.toml`: thêm `hypothesis>=6,<7` vào extra `dev`; cài lại extra `dev`
    - Test `tests/test_dependency_declarations.py::test_hypothesis_declared_in_dev_extra`; lệnh `.\.venv\Scripts\python.exe -c "import hypothesis; print(hypothesis.__version__)"`
    - Quy tắc chung cho task 20.2 đến 20.9: nếu một property lộ lỗi thật trong code thì ghi phản ví dụ vào báo cáo; sửa nếu lỗi nằm gọn trong tiêu chí đang chứng minh; nếu sửa làm đổi hành vi chấm điểm hoặc đổi pattern thì dừng và báo Owner
    - _Requirements: 16.1_

  - [x] 20.2 DLP che mọi secret sinh theo từng pattern
    - `tests/test_property_dlp.py::test_generated_secret_is_never_left_whole` — một strategy cho mỗi pattern của `ZeroTrustDLP`, secret nhúng vào văn bản bất kỳ, tối thiểu 100 ví dụ mỗi pattern (`@settings(max_examples=100)` trở lên)
    - Cùng tệp: `test_sanitize_idempotent_on_generated_text` — bản sinh tự động của **Property 10: DLP lũy đẳng** (design V4)
    - _Requirements: 16.2_

  - [x] 20.3 DLP trả nguyên văn với văn bản không pattern nào khớp
    - `tests/test_property_dlp.py::test_text_from_non_matching_alphabet_is_returned_verbatim` — sinh văn bản từ tập ký tự mà không pattern nào khớp được; ghi tập ký tự và lý do chọn trong test
    - _Requirements: 16.3_

  - [x] 20.4 SAST báo finding cho secret có prefix cố định trong mã Python
    - `tests/test_property_sast.py::test_fixed_prefix_secret_in_python_source_is_flagged` — sinh secret đúng hoa thường cho `sk-`, `AIza`, `ghp_`, `AKIA`, nhúng vào mã Python hợp lệ, khẳng định có finding của rule tương ứng
    - _Requirements: 16.4_

  - [x] 20.5 Intake_Scaffold: điểm trọng số trong khoảng và verdict khớp ngưỡng
    - `tests/test_property_intake_scaffold.py::test_weighted_score_in_range_and_verdict_matches_thresholds` — bộ điểm 6 chiều trong [1.0, 5.0] kèm `captured` và `gaps` bất kỳ; điểm trọng số trong [1.0, 5.0], verdict khớp ngưỡng 3.5 và 2.5
    - _Requirements: 16.5_

  - [x] 20.6 Intake_Scaffold: hai quy tắc cap
    - `tests/test_property_intake_scaffold.py::test_high_score_with_empty_captured_is_capped_at_2` (chiều từ 3.5 trở lên, `captured` rỗng → không quá 2.0) và `::test_high_score_with_three_gaps_is_capped_at_3` (chiều từ 4.0 trở lên, ít nhất 3 `gaps` → không quá 3.0)
    - _Requirements: 16.6, 16.7_

  - [x] 20.7 Intake_Scaffold: chiều thiếu tính bằng 1.0
    - `tests/test_property_intake_scaffold.py::test_missing_dimension_counts_as_1` — bỏ ngẫu nhiên một chiều, so điểm trọng số với cùng bộ điểm có chiều đó bằng 1.0
    - _Requirements: 16.8_

  - [x] 20.8 Intake_Scaffold: đơn điệu theo từng chiều
    - `tests/test_property_intake_scaffold.py::test_lower_dimension_score_never_raises_weighted_score` — cặp bộ điểm chỉ khác nhau ở điểm của một chiều không bị cap (có `captured`, không có `gaps`). Ngoài miền đó các cap là bước giảm có chủ ý (BL-11, Owner chốt phương án A, 2026-12-04); `::test_cap_cliff_counterexample_is_real` ghim phản ví dụ
    - _Requirements: 16.9_

  - [x] 20.9 Thời gian chạy của từng pattern trên chuỗi 10.000 ký tự lặp lại
    - `tests/test_property_dlp.py::test_each_dlp_pattern_finishes_within_1s_on_10k_repeated_chars` và `tests/test_property_sast.py::test_each_sast_pattern_finishes_within_1s_on_10k_repeated_chars` — tham số hoá theo từng pattern và theo vài ký tự lặp (gồm ký tự đầu của từng prefix); đo từng pattern riêng
    - _Requirements: 16.10, 16.11_

- [x] 21. Đợt B — Yêu cầu 17: dependency có trần và khớp với thứ code import
  - [x] 21.1 Đo trước và đặt trần phiên bản major
    - Đo trước khi sửa: `python tmp/luna_deps.py .` (công cụ đo tạm, không nằm trong repo) và tìm đệ quy `Get-ChildItem luna,examples,tests,scripts -Recurse -Filter *.py | Select-String '^\s*(import|from)\s+(fastapi|uvicorn|yaml|pydantic_settings)'`; ghi kết quả vào báo cáo
    - `pyproject.toml`: mỗi dependency chạy thật có trần major (`cryptography` đã có từ task 3.1)
    - OD-3 còn mở: không có task cho tiêu chí 17.4, không thêm tệp `LICENSE`, không sửa badge giấy phép trong README
    - Test `tests/test_dependency_declarations.py::test_every_runtime_dependency_has_major_cap`
    - _Requirements: 17.1_

  - [x] 21.2 Dependency chạy thật chỉ gồm thứ `luna` import; package chỉ cho `examples/` vào extra riêng
    - Theo kết quả đo ở task 21.1: `fastapi`, `uvicorn` chuyển sang extra `examples` nếu chỉ `examples/` dùng; `pyyaml` gỡ nếu không tệp nào import. Nếu kết quả đo khác giả định của D23 thì dừng và báo Owner
    - Khoảng trống thứ tự (a): `pydantic-settings` được giữ dù chưa được import; ghi chú ngay trong `pyproject.toml` rằng nó được dùng từ Yêu cầu 19
    - Test `tests/test_dependency_declarations.py::test_runtime_dependencies_are_imported_by_luna` (quét AST `luna/`; có đúng một ngoại lệ được ghi tên là `pydantic-settings`, ngoại lệ này bị gỡ ở task 24.1) và `::test_examples_only_packages_live_in_examples_extra`
    - _Requirements: 17.2, 17.3_

  - [x] 21.3 Cài sạch rồi chạy toàn bộ Test_Suite
    - Tạo venv mới trong một thư mục tạm, `pip install -e ".[dev]"` (không cài gì thêm bằng tay), chạy toàn bộ `pytest`; ghi phiên bản Python, danh sách `pip freeze` và số pass, fail. Xoá venv tạm sau khi xong
    - Nếu máy có Python 3.11 hoặc 3.12 (`py -0`) thì lặp lại với từng bản; nếu không có thì ghi "chưa kiểm" cho các bản đó
    - _Requirements: 17.5_

- [x] 22. Đợt B — Checkpoint bắt buộc: dừng và báo Owner
  - Chạy `ruff check luna tests` và toàn bộ `pytest`; ghi đúng số pass và fail; test fail thì kèm output. Chạy thêm `mypy luna`, `scripts\complexity_ratchet.py` và `pytest --cov=luna --cov-fail-under=76`; ghi kết quả từng lệnh
  - Báo cáo bốn phần: việc đã làm; bằng chứng (lệnh và kết quả); điều chưa kiểm được (CI chạy thật nếu chưa push — tiêu chí 12.1, 12.4; runner Ubuntu; Python 3.11 và 3.12 nếu máy không có); điều Owner phải quyết (push nhánh để chứng minh CI; OD-3 còn mở nên tiêu chí 17.4 chưa có task; nhánh Đợt C lấy mã Đợt B bằng cách nào)
  - DỪNG. Không bắt đầu Đợt C khi chưa có trả lời của Owner
  - _Requirements: 13.2, 14.2_

- [x] 23. Đợt C — Yêu cầu 18: LLM_Port nằm trong core và phân tầng được kiểm tự động
  - Xin Owner đồng ý trước khi tạo nhánh/commit; khi được đồng ý: một nhánh riêng cho đợt, tách từ fix/p0-mcp-pin-dlp-aws-cli-utf8, commit nhỏ theo từng yêu cầu
  - [x] 23.1 Dời `BaseLLMProvider` vào `luna/core/ports/llm.py` (sửa 2026-12-05, Owner chọn a: bỏ `LLMResponse` vì không tồn tại trong mã)
    - Đo trước: `python tmp/luna_deps.py .` (công cụ đo tạm, không nằm trong repo), ghi các cạnh `agents → adapters`, `phases → adapters`, `adapters → agents`
    - Tạo `luna/core/ports/llm.py`; đổi import ở `luna/agents/`, `luna/phases/`, `luna/adapters/llm/` và các test đang import `luna.adapters.llm.base` (`tests/test_agents.py`, `test_flywheel.py`, `test_intake.py`, `test_planning.py`, `test_wave3_rework_hitl_cli.py`) sang đường dẫn mới
    - Test `tests/test_llm_port.py::test_llm_port_is_defined_in_core`; toàn bộ `pytest` xanh sau khi dời
    - _Requirements: 18.1, 18.8_

  - [x] 23.2 Đường dẫn cũ trả cùng lớp và phát cảnh báo deprecation
    - `luna/adapters/llm/base.py` giữ tên cũ qua `__getattr__` của module, phát `DeprecationWarning` (D24)
    - Test `tests/test_llm_port.py::test_old_import_path_returns_same_class_and_warns` (cho `BaseLLMProvider`; cũ → "cho cả `BaseLLMProvider` và `LLMResponse`")
    - _Requirements: 18.7_

  - [x] 23.3 Bỏ mặc định `GeminiProvider()`; thiếu provider thì báo lỗi cấu hình
    - Bỏ mặc định ở `luna/agents/base.py:32`, `luna/phases/b0_intake/analyzer.py:47`, `luna/phases/b0_planning/planner.py:37`; thiếu provider ném `ConfigurationError` mã `LLM_PROVIDER_REQUIRED` (thêm vào `luna/core/errors.py`). Provider được dựng và truyền vào tại điểm khởi tạo của CLI và MCP
    - Điểm design chưa phủ, phải hỏi Owner trước khi sửa: `luna evaluate` (`cli.py:484`) và `evaluate_intake` của MCP (`server.py:171`) dựng `IntakeAnalyzer` không có LLM để chỉ dùng phần scaffold, và hiện chạy được khi không có API key. Design bỏ mặc định `GeminiProvider()` nhưng không nêu hai chỗ này lấy provider từ đâu. Không tự chọn
    - Test hiện có dựng `DeliveryManager`, agent hoặc analyzer mà không truyền `llm` (ví dụ `tests/test_cr003_wave3_kb_mcp_preflight.py` dòng 136, 182, 185) được sửa để truyền provider giả; ghi "cũ → mới" cho từng test tìm thấy khi chạy `pytest`
    - Test `tests/test_llm_port.py::test_agent_or_phase_without_llm_raises_configuration_error` (tham số hoá từng agent và phase cần LLM), `::test_agents_without_llm_requirement_still_construct` (`BusinessQAAgent`, `RedTeamHackerAgent`)
    - _Requirements: 18.6_

  - [x] 23.4 `AntigravityNativeProvider` thôi import từ `luna.agents`
    - `luna/adapters/llm/antigravity.py` (dòng 118–119): chọn payload mẫu theo tên lớp schema, không import `PlanningReviewVerdict`, `ReviewVerdict` từ `agents`
    - Test `tests/test_llm_port.py::test_antigravity_provider_selects_sample_payload_by_schema_name`; chạy lại các test dùng `--offline-demo`
    - _Requirements: 18.4_

  - [x] 23.5 Import_Contract bằng `import-linter`, chạy trong CI
    - `pyproject.toml`: thêm `import-linter` (có trần major) vào extra `dev` và các contract: `luna.core` chỉ import `luna.core` trong số `luna.*`; `luna.phases` và `luna.agents` không import `luna.adapters`; `luna.adapters` không import `luna.agents`. Thêm bước `lint-imports` vào `.github/workflows/ci.yml`
    - Lệnh chứng minh: `lint-imports` → exit 0; chạy lại `python tmp/luna_deps.py .` (công cụ đo tạm, không nằm trong repo) và ghi rằng ba loại cạnh ở task 23.1 không còn
    - Test `tests/test_import_contract.py`: `test_contracts_are_declared` (đọc `pyproject.toml`), `test_lint_imports_passes_on_repo`, `test_violating_import_makes_lint_imports_fail` (sao chép package sang thư mục tạm, thêm một import vi phạm cho từng contract, khẳng định exit khác 0); cập nhật `tests/test_ci_workflow.py::test_ci_runs_import_contract`
    - Việc CI báo thất bại trên máy chủ chỉ thấy được sau khi push (cùng điều kiện với task 16.3)
    - _Requirements: 18.2, 18.3, 18.4, 18.5_

- [x] 24. Đợt C — Yêu cầu 19: một đối tượng cấu hình có kiểu
  - [x] 24.1 `LunaSettings` khai báo mọi biến môi trường
    - Tạo `luna/settings.py`: `LunaSettings(BaseSettings)` của `pydantic-settings`; mỗi biến có tên, kiểu, mặc định, mô tả. Gồm mọi tên biến mà Luna v0.3.0 đọc (lấy danh sách bằng tìm đệ quy `os.getenv|os.environ` trên bản `git archive 9ed70d2`), biến theo vai `LUNA_<ROLE>_PROVIDER`... khai báo tường minh cho bốn vai, bốn biến của Đợt A, và `LUNA_STRICT_TTY_APPROVAL`
    - Khoảng trống thứ tự (a) đóng lại ở đây: gỡ ngoại lệ `pydantic-settings` khỏi `tests/test_dependency_declarations.py::test_runtime_dependencies_are_imported_by_luna` (cũ → có một ngoại lệ; mới → không ngoại lệ)
    - Test `tests/test_settings.py`: `test_accepts_every_env_name_read_by_v030` (bảng tên cố định trong test), `test_every_field_has_type_default_and_description`, `test_settings_class_uses_pydantic_settings`
    - _Requirements: 19.1, 19.6, 19.7_

  - [x] 24.2 Biến môi trường chỉ được đọc trong Luna_Settings và phần dựng môi trường tiến trình con
    - Thay `os.getenv`/`os.environ` ở `luna/cli.py`, `luna/adapters/cli/kb_commands.py`, `luna/adapters/llm/` (`antigravity.py`, `gemini.py`, `openai_compatible.py`, `tiering.py`), `luna/adapters/mcp/server.py`, `luna/capability/` (`github_harvester.py`, `registry/store.py`), `luna/core/persistence.py`, `luna/core/tickets.py` bằng giá trị truyền qua constructor từ một lần nạp `LunaSettings` ở điểm khởi tạo. `luna/core` nhận giá trị thường, không import `luna.settings` (giữ Import_Contract)
    - Chuyển nội dung `luna/adapters/approval/env.py` vào Luna_Settings. Viết lại `tests/test_approval_env.py::test_approval_env_vars_read_in_exactly_one_module`: cũ → bốn biến chỉ được đọc ở `env.py`; mới → chỉ được khai báo ở `luna/settings.py`
    - Test `tests/test_settings.py::test_env_is_read_only_in_settings_and_sandbox_child_env` (quét AST `luna/`: `os.getenv`/`os.environ` chỉ còn ở `luna/settings.py` và `luna/execution/lifecycle/runtime.py`)
    - _Requirements: 19.2_

  - [x] 24.3 Cấu hình không hợp lệ dừng CLI trước khi thực thi lệnh
    - Luna_CLI nạp `LunaSettings` trong callback khởi động; giá trị không hợp lệ thì in tên biến và lý do, exit khác 0, lệnh không chạy
    - Test `tests/test_settings.py::test_invalid_config_prints_variable_and_reason_and_exits_before_command` (tham số hoá vài biến và vài lệnh; khẳng định lệnh không tạo tác dụng phụ nào). Test hiện có `tests/test_wave3_rework_hitl_cli.py` (dòng 285–287, `doctor` với `LUNA_WATCHDOG_TIMEOUT=0` → exit 1) giữ nguyên kỳ vọng
    - _Requirements: 19.3_

  - [x] 24.4 `luna doctor` liệt kê cấu hình từ Luna_Settings, che secret
    - Test `tests/test_settings.py::test_doctor_lists_settings_with_secrets_masked` (đặt API key giả, khẳng định tên biến có mặt và giá trị không có mặt), `::test_doctor_lists_every_settings_field`
    - _Requirements: 19.4_

  - [x] 24.5 Thành phần dùng đối tượng `LunaSettings` được truyền vào thay cho biến môi trường của tiến trình
    - Test `tests/test_settings.py::test_injected_settings_override_process_environment` (tham số hoá các thành phần nhận cấu hình: `SessionStorage`, `TicketStorage`, provider LLM, `WatchdogTimer`, adapter duyệt; đặt biến môi trường một giá trị, truyền `LunaSettings` giá trị khác, khẳng định thành phần dùng giá trị được truyền)
    - Chuyển tối thiểu các test của Đợt A đang dùng `monkeypatch.setenv` cho bốn biến duyệt sang truyền `LunaSettings`; các test khác giữ nguyên
    - _Requirements: 19.5_

- [x] 25. Đợt C — Yêu cầu 20: dịch vụ ứng dụng dùng chung cho CLI và MCP
  - [x] 25.1 Package `luna/application/` và một điểm khởi tạo dùng chung
    - Tạo `luna/application/__init__.py` và hàm dựng container: tạo Session_Store, Ticket_Store, Approval_Guard, provider một lần; Luna_CLI và Luna_MCP_Server cùng gọi hàm này
    - Test `tests/test_application_container.py`: `test_cli_and_mcp_build_stores_through_same_container`, `test_stores_are_constructed_only_in_container` (quét `luna/`: `SessionStorage(` và `TicketStorage(` chỉ được dựng trong container)
    - _Requirements: 20.3_

  - [x] 25.2 `GovernanceService`: ticket, task và duyệt
    - Tạo `luna/application/governance.py`: hiện thực một lần các thao tác ticket (CR: create, assess, approve, reject, apply, list, show; Bug: create, triage, start, verify, close, list, show), task (init, add, list, start, done, block) và duyệt phiên; `resolve_hitl` cùng lời gọi guard chuyển vào đây, hành vi không đổi
    - Test `tests/test_application_governance_service.py`: một unit test riêng cho mỗi action của ticket ở tầng Application_Service (tham số hoá theo bảng action, mỗi action có ít nhất một ca thành công và một ca lỗi)
    - _Requirements: 20.1, 23.2_

  - [x] 25.3 `IntakeService` và `VerificationService`
    - Tạo `luna/application/intake.py` (chấm intake, gồm đường `evaluate`) và `luna/application/verification.py` (SAST, `verify-tests`, `test-live`), chuyển logic đang trùng ở `luna/cli.py` và `luna/adapters/mcp/server.py` vào đây
    - Test `tests/test_application_services.py`: `test_intake_service_evaluates_and_persists`, `test_verification_service_sast_scan`, `test_verification_service_verify_tests`
    - _Requirements: 20.1_

  - [x] 25.4 Luna_CLI và Luna_MCP_Server gọi Application_Service; một bản `_parse_enum`
    - `luna/cli.py`, `luna/adapters/cli/governance_commands.py`, `luna/adapters/mcp/server.py` chỉ còn phân tích tham số, gọi service và trình bày kết quả. Gộp hai bản `_parse_enum` thành một hàm trong Application_Service
    - Test `tests/test_cli_mcp_parity.py`: `test_same_input_yields_same_state_change_and_error_code` (tham số hoá mọi thao tác có ở cả hai adapter), `test_enum_parsing_is_identical_in_both_adapters` (viết hoa, viết thường, có khoảng trắng đầu cuối)
    - Chạy `scripts\complexity_ratchet.py`: `ticket_manage`, `create_mcp_server` và các hàm khác trong baseline không tăng độ phức tạp
    - _Requirements: 20.1, 20.2, 20.4_

  - [x] 25.5 Yêu cầu duyệt Type_1 đi qua Application_Service vẫn gọi guard
    - Không thêm code mới ngoài chỗ nối. Chạy lại `tests/test_approval_wiring.py` (gồm **Property 1: Không có đường duyệt nào vòng qua guard**), `tests/test_approval_cli.py`, `tests/test_mcp_type1_guidance.py` và `scripts/verify_type1_gate.ps1` (bước 1 đến 4); ghi kết quả
    - Thêm `tests/test_application_governance_service.py::test_type1_approval_through_service_calls_guard_before_state_change`
    - _Requirements: 20.5_

- [x] 26. Đợt C — Yêu cầu 21: Session_State có kiểu, có phiên bản schema và migration
  - [x] 26.1 Model có kiểu cho bảy trường
    - `luna/core/state.py`: kiểu cụ thể cho `artifacts`, `gate_results`, `rework_history`, `pending_checkpoint`, `human_feedback_history`, `task_executions`, `audit_log` (D27); cập nhật các chỗ đọc và ghi các trường này
    - Test `tests/test_session_schema.py::test_seven_fields_have_concrete_types` (không trường nào còn là `dict[str, Any]` hoặc `list[dict[str, Any]]`)
    - _Requirements: 21.1_

  - [x] 26.2 `schema_version` và bảng migration
    - `SessionState` thêm `schema_version: int`; `SessionStorage.save` ghi nó; `SessionStorage.get` áp bảng migration trên dict thô trước khi validate; tệp v0.3.0 là phiên bản 0. Trường `revision` của task 7.1 giữ nguyên ý nghĩa
    - Tạo fixture `tests/fixtures/sessions_v030/`: tệp phiên do chính mã `9ed70d2` ghi ra (chạy bản `git archive 9ed70d2` trong thư mục tạm với `run --offline-demo`, `evaluate`, `task`, `cr`), không viết tay
    - Test `tests/test_session_schema.py`: `test_save_writes_schema_version`, `test_older_schema_is_migrated_to_current`, `test_v030_session_files_load_as_valid_state` (tham số hoá theo từng tệp fixture)
    - _Requirements: 21.2, 21.3, 21.4_

  - [x] 26.3 `SESSION_SCHEMA_INVALID` tách khỏi `SESSION_NOT_FOUND`
    - `luna/core/errors.py`: thêm `SessionSchemaInvalidError` (kèm id phiên và tên trường lỗi) và `SessionNotFoundError`. `SessionStorage.get` thôi nuốt `ValidationError` (`persistence.py:103–107`); các chỗ gọi phân biệt hai trường hợp
    - Test `tests/test_session_schema.py::test_invalid_file_reports_schema_invalid_with_session_id_and_field`, `::test_missing_file_reports_not_found`; test hiện có kỳ vọng `get()` trả `None` cho tệp hỏng thì ghi "cũ → mới"
    - _Requirements: 21.5_

  - [x] 26.4 Đọc lại sau khi ghi cho kết quả tương đương
    - Test `tests/test_session_schema.py::test_roundtrip_preserves_valid_session_state` — dùng Hypothesis (đã có từ Đợt B) sinh Session_State hợp lệ, cộng các ví dụ cố định từ fixture
    - _Requirements: 21.6_

  - [x] 26.5 Phiên chỉ giữ id ticket; nội dung ticket đọc từ Ticket_Store
    - Đo trước và ghi vào báo cáo: tại `9ed70d2` `SessionState` chỉ có `ticket_id` (`state.py:46`) và `luna show` đã đọc ticket mở từ `TicketStorage` (`cli.py:700`). Tìm mọi chỗ còn ghi nội dung ticket vào phiên (`artifacts`, `audit_log`, các lời gọi lưu phiên trong `luna/core/tickets.py`). Nếu không có chỗ nào thì tiêu chí 7 và 8 được chứng minh bằng test, không đổi code
    - Migration: phiên cũ có bản sao ticket khác với Ticket_Store thì giữ nội dung của Ticket_Store và ghi một event về sự sai khác vào Event_Log
    - cũ → mới (Owner chọn A, 2026-12-05): không phiên bản nào lưu bản sao ticket (đo bằng bốn cách), nên không viết migration. `test_migration_keeps_ticket_store_content_and_logs_divergence` thay bằng `test_no_artifact_key_ever_written_holds_a_ticket_copy` và `test_session_file_with_a_ticket_copy_is_refused_not_kept` (khoá bản sao ticket → `SESSION_SCHEMA_INVALID`)
    - Test `tests/test_session_schema.py`: `test_session_file_contains_ticket_ids_not_ticket_content`, `test_show_and_mcp_session_status_read_tickets_from_ticket_store` (sửa ticket trong Ticket_Store sau khi lưu phiên, hai đầu ra phản ánh nội dung mới), `test_migration_keeps_ticket_store_content_and_logs_divergence` (fixture phiên cũ có bản sao lệch, tự dựng)
    - _Requirements: 21.7, 21.8, 21.9_

- [x] 27. Đợt C — Yêu cầu 22: hệ exception miền và mã lỗi ổn định
  - [x] 27.1 Hoàn tất `luna/core/errors.py`
    - Khoảng trống thứ tự (b) đóng lại ở đây: mọi lớp con của `LunaError` mang `code`; thêm các lớp còn thiếu cho lỗi miền đang dùng `ValueError`/`PermissionError` kèm tiền tố chuỗi (ví dụ `CR_SESSION_BLOCKED`, `CR_BLOCKED_BY_CRITICAL_BUG`, `SESSION_LINEAGE_VIOLATION`, `WORKSPACE_ACCESS_DENIED`, `NOT_FOUND`) và `INTERNAL_ERROR`; xác nhận mã của `InternalStateError` (task 17.2)
    - Test hiện có đang `pytest.raises(ValueError, match="<MÃ>")`: nếu lớp mới kế thừa cả `ValueError` thì giữ nguyên, nếu không thì viết lại theo mã và ghi "cũ → mới"
    - Test `tests/test_errors.py::test_every_luna_error_subclass_has_unique_code`, `::test_codes_are_upper_snake_case_english`
    - _Requirements: 22.1_

  - [x] 27.2 `docs/ERRORS.md` liệt kê Error_Catalog
    - Tạo `docs/ERRORS.md`: mỗi mã lỗi một dòng kèm ý nghĩa; dẫn tới từ `README.md`
    - Test `tests/test_error_catalog_doc.py::test_documented_codes_match_code_exactly` (tập mã trong tài liệu bằng tập mã trong `luna/core/errors.py`), `::test_every_code_has_a_meaning`
    - _Requirements: 22.2_

  - [x] 27.3 Một điểm bắt lỗi chung cho Luna_CLI
    - `luna/cli.py`: `main()` bọc `app()`; `[project.scripts]` trỏ `luna = "luna.cli:main"`. Exception miền → exit code theo hợp đồng 0, 1, 2 và in mã lỗi; với `--json` in đối tượng lỗi có mã và thông điệp. Exception ngoài hệ miền → `INTERNAL_ERROR` với thông điệp đã qua DLP
    - Gỡ các khối `except Exception` lặp ở `luna/adapters/cli/` (9 chú thích `# noqa: BLE001` hiện có) để dùng cơ chế chung
    - Test `tests/test_cli_error_handling.py`: `test_domain_error_prints_code_and_follows_exit_contract` (tham số hoá theo lớp lỗi), `test_json_mode_prints_error_object_with_code_and_message`, `test_unexpected_exception_becomes_internal_error_with_dlp`, `test_no_ble001_noqa_left_in_cli_adapters` (đếm bằng 0)
    - _Requirements: 22.3, 22.5, 22.6_

  - [x] 27.4 Luna_MCP_Server trả cùng mã lỗi như Luna_CLI
    - `luna/adapters/mcp/server.py`: một hàm ánh xạ exception miền sang envelope lỗi dùng chung cho mọi tool; exception ngoài hệ miền → `INTERNAL_ERROR` đã qua DLP
    - Test `tests/test_cli_mcp_parity.py::test_cli_and_mcp_return_same_code_for_same_domain_error` (tham số hoá theo lớp lỗi), `tests/test_cli_error_handling.py::test_mcp_unexpected_exception_becomes_internal_error_with_dlp`
    - _Requirements: 22.4, 22.5_

- [x] 28. Đợt C — Yêu cầu 23: giữ đúng giới hạn phạm vi tách hàm dài
  - [x] 28.1 Độ phức tạp của hàm trong baseline không tăng qua các thay đổi của spec
    - Không có task refactor riêng. Chạy `.\.venv\Scripts\python.exe scripts\complexity_ratchet.py` trên nhánh Đợt C; lập bảng cho mọi hàm trong `complexity-baseline.json` mà spec này đã sửa (ví dụ `DeliveryManager.execute`, `create_mcp_server`, `ticket_manage`, `scan_source`, `cli.show`, `test_live_command`): giá trị tại `9ed70d2` và giá trị hiện tại
    - Hàm nào tăng thì giảm về không lớn hơn giá trị baseline, chỉ ở phần đã bị spec này chạm
    - Test `tests/test_complexity_ratchet.py::test_repo_passes_ratchet_against_committed_baseline` (chạy script bằng tiến trình con)
    - _Requirements: 23.1_

  - [x] 28.2 Mỗi action của ticket có unit test ở tầng Application_Service
    - Test `tests/test_application_governance_service.py::test_every_ticket_action_has_a_service_level_test`: lấy danh sách action mà `GovernanceService` cung cấp và so với bảng tham số của các test ở task 25.2; action mới chưa có test thì fail
    - _Requirements: 23.2_

- [x] 29. Đợt C — Checkpoint bắt buộc: dừng và báo Owner
  - Chạy `ruff check luna tests` và toàn bộ `pytest`; ghi đúng số pass và fail; test fail thì kèm output. Chạy thêm `mypy luna`, `lint-imports`, `scripts\complexity_ratchet.py`, `python tmp/luna_deps.py .` (công cụ đo tạm, không nằm trong repo) và `scripts/verify_type1_gate.ps1`; ghi kết quả từng lệnh
  - Báo cáo bốn phần: việc đã làm; bằng chứng (lệnh và kết quả); điều chưa kiểm được (CI báo thất bại khi vi phạm Import_Contract nếu chưa push); điều Owner phải quyết (điểm `luna evaluate` ở task 23.3 nếu còn mở; nhánh Đợt D lấy mã Đợt C bằng cách nào)
  - DỪNG. Không bắt đầu Đợt D khi chưa có trả lời của Owner
  - _Requirements: 18.8, 23.1_

- [x] 30. Đợt D — Yêu cầu 24: tài liệu nói đúng hiện trạng code (các tiêu chí còn lại)
  - Xin Owner đồng ý trước khi tạo nhánh/commit; khi được đồng ý: một nhánh riêng cho đợt, tách từ `feat/remediation-wave-c` sau khi CI của nhánh đó xanh, commit nhỏ theo từng yêu cầu
  - cũ → mới (Owner chọn 2A ở checkpoint 29, 2026-12-05): cũ "tách từ fix/p0-mcp-pin-dlp-aws-cli-utf8"; nhánh đó (`9ed70d2`) không có mã Đợt A–C mà tài liệu Đợt D mô tả. Các task Đợt D sau dùng cùng nhánh này
  - Cùng đợt (Owner chọn 3A, BL-19): phiên không tồn tại ở CLI/MCP giữ mã `NOT_FOUND`, thêm `details.kind = "session"`
  - Tiêu chí 24.4 và 24.5 đã làm ở Đợt A (task 1 và 14)
  - [x] 30.1 Mô tả đúng cách chấm Intake
    - `README.md` và `docs/ARCHITECTURE.md`: LLM tạo điểm thô từng chiều, sau đó Python cap điểm, nhân trọng số và suy verdict
    - `AGENTS.md`: thêm một dòng "hiện trạng" dưới nguyên tắc 1 với cùng nội dung; không đổi chữ của nguyên tắc. Muốn đổi chữ nguyên tắc thì hỏi Owner trước
    - Test `tests/test_docs_claims.py::test_docs_describe_intake_as_llm_raw_scores_then_python_scaffold` (kiểm ba tệp; không còn câu "LLM chỉ trích xuất" đứng một mình trong README và ARCHITECTURE)
    - _Requirements: 24.1_

  - [x] 30.2 Số tool MCP trong prose khớp số tool đăng ký
    - Sửa "7 tool" ở `README.md:26`, `docs/ARCHITECTURE.md:20` và mục Wave 5 của `AGENTS.md` thành số tool mà `create_mcp_server` đăng ký (hiện là 8)
    - Test `tests/test_docs_claims.py::test_mcp_tool_count_in_prose_matches_registered_tools`: đếm tool do `create_mcp_server` đăng ký, tìm mọi cụm "<số> tool" trong prose của ba tệp và so; chứng minh test bắt được sai lệch bằng một ca đổi số trong bản sao tạm
    - _Requirements: 24.2, 24.3_

  - [x] 30.3 Mô tả đúng hai runtime sandbox
    - Documentation mô tả `HardenedLocalRuntime` là cô lập mức tiến trình có lọc biến môi trường, không giới hạn filesystem và mạng; nêu `DockerSandboxRuntime` chưa được kiểm chứng chạy thật
    - Test `tests/test_docs_claims.py::test_docs_state_local_runtime_scope_and_docker_unverified`
    - _Requirements: 24.6, 24.7_

  - [x] 30.4 Mô tả đúng `luna break`
    - Documentation mô tả `luna break` là bộ rule regex kèm số rule đang có, lấy từ `SASTScanner.RULE_CATALOG`
    - Test `tests/test_docs_claims.py::test_docs_state_break_rule_count_matching_catalog`
    - _Requirements: 24.8_

- [x] 31. Đợt D — Yêu cầu 25: quy ước đầu ra của CLI
  - [x] 31.1 Banner chỉ ở `doctor`, `run`, `version`; cờ toàn cục `--quiet`
    - Gỡ `print_banner()` khỏi các lệnh khác (21 lời gọi ở `luna/cli.py`, 21 ở `luna/adapters/cli/`); không in banner khi kết thúc bằng lỗi; thêm `--quiet` ở callback của Typer. Chạy bước Doc-Sync nếu danh sách lệnh đổi
    - Test `tests/test_cli_output_conventions.py`: `test_banner_only_on_doctor_run_version_without_json`, `test_no_banner_on_other_commands_or_errors` (tham số hoá theo danh sách lệnh do `luna.core.docsync` trích), `test_quiet_suppresses_banner_everywhere`
    - _Requirements: 25.1, 25.2, 25.3_

  - [x] 31.2 Thông điệp cho người dùng bằng tiếng Việt
    - Viết lại bằng tiếng Việt bốn thông điệp đang lệch: `Fail-Closed: Cannot complete task`, `must be in HITL_PENDING`, `HUMAN_APPROVAL_REQUIRED`, `Access denied (T-03)`; giữ nguyên mã lỗi dạng định danh tiếng Anh. Rà các thông điệp CLI còn lại bằng tiếng Anh và chuyển sang tiếng Việt
    - Test `tests/test_cli_output_conventions.py`: `test_four_known_messages_are_vietnamese_and_keep_codes`, `test_user_facing_cli_literals_are_vietnamese` (quét AST các chuỗi truyền cho `console.print`/`typer.echo` trong `luna/cli.py` và `luna/adapters/cli/`; chuỗi câu không có ký tự tiếng Việt thì fail, trừ một danh sách cho phép tường minh gồm mã lỗi, tên lệnh, định danh)
    - _Requirements: 25.4, 25.5_

  - [x] 31.3 Log, thông điệp exception, mã lỗi và khoá JSON bằng tiếng Anh
    - Chuyển thông điệp exception và log đang viết tiếng Việt trong `luna/` sang tiếng Anh (ví dụ `delivery_manager.py:687`, `:690`); thông điệp tiếng Việt cho người dùng do Luna_CLI dựng từ mã lỗi. Test đang so khớp chuỗi tiếng Việt của exception thì viết lại theo mã, ghi "cũ → mới"
    - Test `tests/test_cli_output_conventions.py::test_exception_and_log_messages_are_english` (quét AST các lời gọi `raise ...(...)` và `logger.*` trong `luna/`), `::test_json_keys_are_english` (chạy các lệnh `--json`, duyệt đệ quy mọi khoá)
    - _Requirements: 25.6_

  - [x] 31.4 Documentation ghi quy ước ngôn ngữ
    - `README.md` (và `AGENTS.md` nếu Owner đồng ý) ghi: thông điệp cho người dùng bằng tiếng Việt; log, exception, mã lỗi, khoá JSON bằng tiếng Anh
    - Test `tests/test_docs_claims.py::test_docs_state_language_convention`
    - _Requirements: 25.7_

- [x] 32. Đợt D — Yêu cầu 26: chỉ dẫn bước kế tiếp và cảnh báo toàn vẹn nhìn thấy được
  - [x] 32.1 Lệnh kế tiếp đầy đủ ở luồng CR
    - `luna/adapters/cli/governance_commands.py`: `cr create` in `luna cr assess <id> --impact "..."`; `cr approve` bị từ chối vì CR chưa được assess thì in lệnh `luna cr assess` đầy đủ kèm tùy chọn bắt buộc
    - Test `tests/test_cli_next_steps.py::test_cr_create_prints_assess_command_with_impact`, `::test_cr_approve_on_unassessed_cr_prints_full_assess_command`
    - _Requirements: 26.1, 26.2_

  - [x] 32.2 `cr assess` không cần `--impact` với CR Type_2
    - `--impact` thành tùy chọn; CR Type_1 thiếu `--impact` thì báo lỗi nêu tùy chọn bắt buộc; CR Type_2 được chấp nhận. Giữ nguyên ý nghĩa ở tool MCP qua Application_Service
    - Test `tests/test_cli_next_steps.py::test_type2_assess_without_impact_is_accepted`, `::test_type1_assess_without_impact_is_rejected_with_hint`
    - _Requirements: 26.3_

  - [x] 32.3 Cảnh báo toàn vẹn trên dòng của chiều bị cap
    - Bảng intake chính của Luna_CLI hiện cảnh báo toàn vẹn ngay trên dòng của chiều bị Intake_Scaffold cap; đầu ra `--json` đưa cảnh báo vào đối tượng của chiều đó
    - Test `tests/test_cli_next_steps.py::test_capped_dimension_row_shows_integrity_warning`, `::test_capped_dimension_json_contains_integrity_warning`, `::test_uncapped_dimensions_show_no_warning`
    - _Requirements: 26.4, 26.5_

- [x] 33. Đợt D — Yêu cầu 27: lối vào cho lần chạy đầu và README ba tầng
  - [x] 33.1 Lệnh `luna init`
    - Thêm lệnh `init` vào `luna/cli.py`: tạo `.luna/` và `.env` từ mẫu; `.env` đã có thì giữ nguyên và báo đã tồn tại; in danh sách cấu hình bắt buộc còn thiếu (lấy từ Luna_Settings) và lệnh chạy demo offline; chạy hai lần cho cùng trạng thái tệp
    - Design nói mẫu là `.env.example`, nhưng tệp này ở gốc repo và không nằm trong package (`[tool.setuptools.packages.find] include = ["luna*"]`). Nguồn mẫu khi Luna được cài ngoài repo là điểm phải hỏi Owner trước khi hiện thực
    - Chạy bước Doc-Sync (lệnh CLI mới)
    - Test `tests/test_cli_init.py`: `test_init_creates_luna_dir_and_env_from_template`, `test_init_keeps_existing_env_and_reports_it`, `test_init_prints_missing_required_config_and_offline_demo_command`, `test_init_twice_leaves_same_file_state` (so cây tệp và hash nội dung)
    - _Requirements: 27.1, 27.2, 27.3, 27.4_

  - [x] 33.2 README chia ba phần, không quá 6 lệnh trên đường đi chính
    - `README.md`: ba phần "Bắt đầu trong 10 phút", "Tích hợp IDE", "Tham chiếu lệnh"; phần đầu đánh dấu không quá 6 lệnh là đường đi chính, mỗi lệnh ghi mã thoát kỳ vọng ở dạng máy đọc được (bảng). Giữ nguyên các vùng marker Doc-Sync
    - Test `tests/test_docs_claims.py::test_readme_has_three_sections`, `::test_quickstart_marks_at_most_six_commands`; chạy `pytest tests/test_docs_in_sync.py`
    - _Requirements: 27.5, 27.6_

  - [x] 33.3 Các lệnh "10 phút đầu" chạy đúng trong môi trường cài sạch không có API key
    - Test `tests/test_readme_quickstart.py::test_quickstart_commands_return_documented_exit_codes`: đọc bảng lệnh và mã thoát từ README, chạy từng lệnh bằng tiến trình con trong thư mục tạm, không có `GEMINI_API_KEY`, so mã thoát
    - Chạy thật một lần trong venv mới (cài từ `pyproject.toml`) và ghi mã thoát từng lệnh vào báo cáo
    - _Requirements: 27.7_

  - [x] 33.4 README giải thích những điều người mới cần
    - Nơi lấy API key; khác biệt tier `free` và `paid`; trọng số 6 chiều; quy tắc cap điểm; bảng tra mã nỗi đau hiển thị trên CLI (ví dụ `Q-07`, `A-01`)
    - Test `tests/test_docs_claims.py::test_readme_explains_api_key_tiers_weights_caps_and_pain_codes` (trọng số và ngưỡng cap trong README bằng hằng số trong code; mọi mã nỗi đau mà CLI in ra có trong bảng tra)
    - _Requirements: 27.8_

- [x] 34. Đợt D — Yêu cầu 28: tệp mẫu tích hợp IDE
  - [x] 34.1 Script chuyển mã thoát `ide-assets/hooks/luna_gate.py`
    - Luna trả mã 1 khi gate FAIL, trong khi Claude Code chỉ chặn ở mã 2. Script (chạy được trên Windows, macOS, Linux; chỉ dùng thư viện chuẩn): đọc JSON từ stdin, xét đường dẫn có thuộc thư mục test không (nhận cả dấu `\`), chạy lệnh Luna, và đổi mã khác 0 thành tín hiệu chặn của từng IDE: mã 2 kèm lý do trên stderr; với `Stop` của Kiro là mã 1. Kiểm `stop_hook_active` để không lặp vô hạn
    - Test `tests/test_ide_assets.py`: `test_gate_maps_luna_failure_to_blocking_exit_per_ide_and_event` (tham số hoá IDE × event × mã thoát của lệnh Luna giả), `test_gate_ignores_paths_outside_test_dir`, `test_gate_handles_windows_backslash_paths`, `test_gate_respects_stop_hook_active`
    - _Requirements: 28.4_

  - [x] 34.2 Mẫu cho Claude Code
    - `ide-assets/claude-code/settings.json`: `PreToolUse` (matcher `Edit|Write`) chạy `luna verify-tests verify` qua `luna_gate.py` khi agent sửa tệp trong thư mục test; `PostToolUse` chạy lại để báo ngay; `Stop` chạy `luna break` trên các tệp `.py` đã đổi theo `git diff`. `ide-assets/claude-code/.mcp.json`: khoá `mcpServers` khởi động `luna mcp serve --workspace`
    - Hook Claude Code không chạy thật được trong môi trường này; chỉ kiểm được cú pháp và lệnh tồn tại. Ghi rõ điều đó trong tài liệu (task 34.6)
    - Test: phần Claude Code của `tests/test_ide_assets.py::test_sample_files_are_valid_json` và `::test_claude_hooks_cover_test_edit_and_stop`
    - _Requirements: 28.1, 28.3_

  - [x] 34.3 Mẫu cho Kiro
    - `ide-assets/kiro/hooks/`: ba tệp hook định dạng `{version: "v1", hooks: [...]}` — `PreToolUse` (nhóm `write`), `PostFileSave` (regex đường dẫn thư mục test), `Stop` — với hai hành vi tương đương mẫu Claude Code. `ide-assets/kiro/settings/mcp.json`: khoá `mcpServers` khởi động `luna mcp serve --workspace`
    - Test: phần Kiro của `tests/test_ide_assets.py::test_sample_files_are_valid_json` và `::test_kiro_hooks_cover_test_edit_and_stop`
    - _Requirements: 28.2, 28.3_

  - [x] 34.4 Mẫu `mcp.json` cho Cursor (kiểm lại định dạng trước khi viết)
    - Design V8 còn `[chưa verify]`: trước khi viết, đối chiếu định dạng `mcp.json` của Cursor với tài liệu chính thức; ghi nguồn và ngày truy cập vào `ide-assets/README.md`
    - Viết `ide-assets/cursor/mcp.json` khởi động `luna mcp serve --workspace`. Nếu không đối chiếu được tài liệu: vẫn viết mẫu theo khoá `mcpServers`, đánh dấu "chưa đối chiếu tài liệu" ngay trong `ide-assets/README.md` và nêu ở báo cáo checkpoint
    - Test: phần Cursor của `tests/test_ide_assets.py::test_sample_files_are_valid_json` và `::test_all_three_ides_have_mcp_config_starting_luna_mcp_serve`
    - _Requirements: 28.3_

  - [x] 34.5 Test_Suite kiểm IDE_Assets
    - `tests/test_ide_assets.py::test_sample_files_are_valid_json` (mọi tệp mẫu), `::test_every_referenced_luna_command_exists_in_cli` (trích lệnh Luna từ các tệp mẫu và từ `luna_gate.py`, so với danh sách lệnh do `luna.core.docsync` trích), `::test_hook_commands_point_to_existing_gate_script`
    - _Requirements: 28.5_

  - [x] 34.6 Chạy hook mẫu thật trong Kiro IDE và ghi tài liệu về hiệu lực
    - Chạy thật ba hook mẫu của Kiro trong Kiro IDE để chốt chỗ lệch giữa hai nguồn về mã thoát 1: xác định mã nào chặn ở `PreToolUse` và mã nào giữ agent làm tiếp ở `Stop`; ghi quan sát vào báo cáo; nếu khác giả định của design thì sửa bảng ánh xạ trong `luna_gate.py` và test của task 34.1
    - `ide-assets/README.md` và phần "Tích hợp IDE" của `README.md`: các tệp là mẫu, hiệu lực phụ thuộc IDE thực thi hook; hook Kiro đã chạy thật (kèm kết quả), hook Claude Code chỉ được kiểm cú pháp, cấu hình Cursor theo kết quả của task 34.4
    - Test `tests/test_docs_claims.py::test_docs_state_ide_assets_are_samples_and_verification_status`
    - Nếu chưa chạy được trong Kiro IDE: ghi "chưa kiểm" ở báo cáo checkpoint, không đánh dấu task xong
    - _Requirements: 28.4, 28.6_

- [x] 35. Đợt D — Yêu cầu 29: JSON Schema công bố cho đầu ra máy đọc
  - [x] 35.1 Model Pydantic cho đầu ra `--json` và lệnh `luna schema`
    - Mỗi lệnh có `--json` (`luna/cli.py`, `luna/adapters/cli/docs_commands.py`, `governance_commands.py`, `kb_commands.py`, `approver_commands.py`) in ra từ một model Pydantic; thêm model cho đối tượng lỗi. Thêm lệnh `luna schema` sinh JSON Schema cho từng đầu ra `--json`, cho đối tượng lỗi và cho Session_State; mỗi schema ghi số phiên bản schema
    - Chạy bước Doc-Sync (lệnh CLI mới)
    - Test `tests/test_schema_publisher.py`: `test_schema_covers_every_json_command_error_object_and_session_state` (danh sách lệnh có `--json` lấy bằng cách duyệt tham số của mọi lệnh Typer), `test_every_schema_carries_schema_version`
    - _Requirements: 29.1, 29.4_

  - [x] 35.2 Schema được commit và so với schema sinh từ code
    - Chạy `luna schema` ghi ra thư mục `schemas/` ở gốc repo
    - Test `tests/test_schema_publisher.py::test_committed_schemas_match_generated` (sinh lại và so từng tệp; chứng minh test bắt được sai lệch bằng một ca sửa schema trong bản sao tạm)
    - _Requirements: 29.5_

  - [x] 35.3 Đầu ra `--json` của mọi lệnh hợp lệ theo schema đã công bố
    - Test `tests/test_schema_publisher.py::test_json_output_of_every_command_validates_against_published_schema`: tham số hoá mọi lệnh có `--json` (ca thành công và ca lỗi), kiểm đầu ra bằng model đã sinh ra schema của lệnh đó (không thêm dependency kiểm JSON Schema)
    - _Requirements: 29.2_

  - [x] 35.4 Tệp phiên do Session_Store ghi hợp lệ theo schema Session_State
    - Test `tests/test_schema_publisher.py::test_session_files_written_by_store_validate_against_session_schema`: tham số hoá các luồng ghi phiên (`run --offline-demo`, `evaluate`, `task`, `cr`, `break --session-id`, `verify-tests --session-id`, tool MCP) và các tệp fixture đã qua migration
    - _Requirements: 29.3_

- [x] 36. Đợt D — Checkpoint bắt buộc cuối: dừng và báo Owner
  - Chạy `ruff check luna tests` và toàn bộ `pytest`; ghi đúng số pass và fail; test fail thì kèm output. Chạy thêm `mypy luna`, `lint-imports`, `scripts\complexity_ratchet.py`, `luna docs check`, `pytest --cov=luna --cov-fail-under=76` và `scripts/verify_type1_gate.ps1`; ghi kết quả từng lệnh
  - Báo cáo bốn phần: việc đã làm; bằng chứng (lệnh và kết quả); điều chưa kiểm được (hook Claude Code chưa chạy thật; định dạng `mcp.json` của Cursor nếu chưa đối chiếu được; đường console trên macOS và Linux; `DockerSandboxRuntime` chưa chạy thật; CI nếu chưa push); điều Owner phải quyết (OD-3 và tiêu chí 17.4; push, PR; các điểm đã nêu ở từng task)
  - DỪNG. Không commit, push hay mở PR khi chưa có sự đồng ý của Owner
  - _Requirements: 24.3, 29.5_

## Notes

- Không có task tùy chọn: mọi task test đều bắt buộc, vì mỗi tiêu chí nghiệm thu phải được chứng minh bằng test hoặc bằng lệnh chạy thật.
- Mười ba Correctness Property của design đều có task test được gọi tên: Property 1 (4.6, chạy lại ở 25.5), Property 2 (3.4), Property 3 (3.5), Property 4 (3.8), Property 5 (4.1), Property 6 (10.1), Property 7 (10.3), Property 8 (7.2), Property 9 (9.1), Property 10 (11.1, bản sinh tự động ở 20.2), Property 11 (11.2), Property 12 (12.2), Property 13 (8.2). Ở Đợt A các property dùng pytest tham số hoá vì Hypothesis chỉ là dependency từ Đợt B.
- Tiêu chí 17.4 không có task vì OD-3 còn mở.
- Yêu cầu 23 không có task refactor riêng: 23.1 được giữ bằng ratchet (task 18.3, 28.1), 23.2 bằng unit test theo từng action của ticket (task 25.2, 28.2).
- Thứ tự trong Đợt A theo mục "Thứ tự và phụ thuộc cần mang sang tasks.md" của design: README 24.4 trước tiên; gieo mã lỗi; Yêu cầu 2 trước Yêu cầu 7; `revision` (task 7) trước Event_Log (task 8).
- Task cần người: 6.2 (Owner gõ passphrase một lần), 16.3 (chỉ sau khi Owner đồng ý push), 34.6 (chạy hook trong Kiro IDE). Ba task này không được đánh dấu xong bằng suy luận; chưa chạy được thì ghi "chưa kiểm" ở báo cáo checkpoint.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1"] },
    { "id": 1, "tasks": ["2"] },
    { "id": 2, "tasks": ["3.1"] },
    { "id": 3, "tasks": ["3.2", "3.3"] },
    { "id": 4, "tasks": ["3.4"] },
    { "id": 5, "tasks": ["3.5", "3.6"] },
    { "id": 6, "tasks": ["3.7"] },
    { "id": 7, "tasks": ["3.8"] },
    { "id": 8, "tasks": ["3.9"] },
    { "id": 9, "tasks": ["4.1"] },
    { "id": 10, "tasks": ["4.2"] },
    { "id": 11, "tasks": ["4.3"] },
    { "id": 12, "tasks": ["4.4"] },
    { "id": 13, "tasks": ["4.5"] },
    { "id": 14, "tasks": ["4.6"] },
    { "id": 15, "tasks": ["5"] },
    { "id": 16, "tasks": ["6.1"] },
    { "id": 17, "tasks": ["6.2"] },
    { "id": 18, "tasks": ["7.1"] },
    { "id": 19, "tasks": ["7.2"] },
    { "id": 20, "tasks": ["7.3"] },
    { "id": 21, "tasks": ["7.4"] },
    { "id": 22, "tasks": ["8.1"] },
    { "id": 23, "tasks": ["8.2"] },
    { "id": 24, "tasks": ["8.3"] },
    { "id": 25, "tasks": ["8.4"] },
    { "id": 26, "tasks": ["9.1"] },
    { "id": 27, "tasks": ["9.2"] },
    { "id": 28, "tasks": ["9.3"] },
    { "id": 29, "tasks": ["9.4"] },
    { "id": 30, "tasks": ["10.1"] },
    { "id": 31, "tasks": ["10.2"] },
    { "id": 32, "tasks": ["10.3"] },
    { "id": 33, "tasks": ["10.4"] },
    { "id": 34, "tasks": ["11.1"] },
    { "id": 35, "tasks": ["11.2"] },
    { "id": 36, "tasks": ["11.3"] },
    { "id": 37, "tasks": ["11.4", "12.1"] },
    { "id": 38, "tasks": ["12.2", "13.1"] },
    { "id": 39, "tasks": ["13.2"] },
    { "id": 40, "tasks": ["13.3"] },
    { "id": 41, "tasks": ["13.4"] },
    { "id": 42, "tasks": ["14"] },
    { "id": 43, "tasks": ["15"] },
    { "id": 44, "tasks": ["16.1"] },
    { "id": 45, "tasks": ["16.2"] },
    { "id": 46, "tasks": ["16.3"] },
    { "id": 47, "tasks": ["17.1"] },
    { "id": 48, "tasks": ["17.2"] },
    { "id": 49, "tasks": ["17.3"] },
    { "id": 50, "tasks": ["18.1"] },
    { "id": 51, "tasks": ["18.2"] },
    { "id": 52, "tasks": ["18.3"] },
    { "id": 53, "tasks": ["19.1"] },
    { "id": 54, "tasks": ["19.2"] },
    { "id": 55, "tasks": ["18.4"] },
    { "id": 56, "tasks": ["20.1"] },
    { "id": 57, "tasks": ["20.2", "20.4", "20.5"] },
    { "id": 58, "tasks": ["20.3", "20.6"] },
    { "id": 59, "tasks": ["20.7"] },
    { "id": 60, "tasks": ["20.8"] },
    { "id": 61, "tasks": ["20.9"] },
    { "id": 62, "tasks": ["21.1"] },
    { "id": 63, "tasks": ["21.2"] },
    { "id": 64, "tasks": ["21.3"] },
    { "id": 65, "tasks": ["22"] },
    { "id": 66, "tasks": ["23.1"] },
    { "id": 67, "tasks": ["23.2"] },
    { "id": 68, "tasks": ["23.3"] },
    { "id": 69, "tasks": ["23.4"] },
    { "id": 70, "tasks": ["23.5"] },
    { "id": 71, "tasks": ["24.1"] },
    { "id": 72, "tasks": ["24.2"] },
    { "id": 73, "tasks": ["24.3"] },
    { "id": 74, "tasks": ["24.4"] },
    { "id": 75, "tasks": ["24.5"] },
    { "id": 76, "tasks": ["25.1"] },
    { "id": 77, "tasks": ["25.2"] },
    { "id": 78, "tasks": ["25.3"] },
    { "id": 79, "tasks": ["25.4"] },
    { "id": 80, "tasks": ["25.5"] },
    { "id": 81, "tasks": ["26.1"] },
    { "id": 82, "tasks": ["26.2"] },
    { "id": 83, "tasks": ["26.3"] },
    { "id": 84, "tasks": ["26.4"] },
    { "id": 85, "tasks": ["26.5"] },
    { "id": 86, "tasks": ["27.1"] },
    { "id": 87, "tasks": ["27.2"] },
    { "id": 88, "tasks": ["27.3"] },
    { "id": 89, "tasks": ["27.4"] },
    { "id": 90, "tasks": ["28.1"] },
    { "id": 91, "tasks": ["28.2"] },
    { "id": 92, "tasks": ["29"] },
    { "id": 93, "tasks": ["30.1"] },
    { "id": 94, "tasks": ["30.2"] },
    { "id": 95, "tasks": ["30.3"] },
    { "id": 96, "tasks": ["30.4"] },
    { "id": 97, "tasks": ["31.1"] },
    { "id": 98, "tasks": ["31.2"] },
    { "id": 99, "tasks": ["31.3"] },
    { "id": 100, "tasks": ["31.4"] },
    { "id": 101, "tasks": ["32.1"] },
    { "id": 102, "tasks": ["32.2"] },
    { "id": 103, "tasks": ["32.3"] },
    { "id": 104, "tasks": ["33.1"] },
    { "id": 105, "tasks": ["33.2"] },
    { "id": 106, "tasks": ["33.3"] },
    { "id": 107, "tasks": ["33.4"] },
    { "id": 108, "tasks": ["34.1"] },
    { "id": 109, "tasks": ["34.2"] },
    { "id": 110, "tasks": ["34.3"] },
    { "id": 111, "tasks": ["34.4"] },
    { "id": 112, "tasks": ["34.5"] },
    { "id": 113, "tasks": ["34.6"] },
    { "id": 114, "tasks": ["35.1"] },
    { "id": 115, "tasks": ["35.2"] },
    { "id": 116, "tasks": ["35.3"] },
    { "id": 117, "tasks": ["35.4"] },
    { "id": 118, "tasks": ["36"] }
  ]
}
```
