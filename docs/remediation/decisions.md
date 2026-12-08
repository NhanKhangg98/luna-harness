# Quyết định của Owner trong loạt sửa `luna-harness-remediation`

Trích từ gói câu hỏi chốt của workspace tác giả (tháng 12/2026), chỉ gồm các mục về luna-harness. Mỗi mục có khung, phương án, chấm điểm (ước lượng AI, mức bằng chứng 5 trừ chỗ ghi nguồn), khuyến nghị và dòng **Kết quả** là lựa chọn của Owner. Đường dẫn tới ghi chú nháp (`tmp/...`) là tệp cục bộ, không nằm trong repo.

## 2026-12-04 — luna-harness Đợt A, task 4.2: MCP duyệt CR Type-1 khi tiền điều kiện cũng hỏng

**Loại quyết định:** loại 2 (đảo ngược được, chỉ đổi thứ tự kiểm ở một nhánh, vài dòng code). Gói gọn.

**Khung:** Owner chốt "các kiểm tra sẵn có của `approve_cr` chạy trước guard". tasks.md 4.5 ghi `tests/test_mcp_server.py` dòng 183–195 giữ kỳ vọng `HUMAN_APPROVAL_REQUIRED`. Trong test đó CR gắn với phiên `mcp-sess-01` ở trạng thái `SELF_EVALUATED`, nên cross-lock ném `ValueError` trước khi tới guard, và MCP trả `TICKET_GUARD_BLOCKED` (thông điệp còn gợi ý "Confirm via `luna approve`"). Ba điều trên không cùng đúng được. Tiêu chí 1.5: MCP nhận yêu cầu duyệt Type-1 thì phải trả `HUMAN_APPROVAL_REQUIRED`.

Bằng chứng: `pytest tests/test_mcp_server.py::test_fastmcp_all_seven_tools_end_to_end -l` → `r_self_approve = {'ok': False, 'error': {'code': 'TICKET_GUARD_BLOCKED', 'message': "CR_SESSION_BLOCKED: ... is SELF_EVALUATED ..."}}`.

**Phương án:**

| Mã | Phương án | Đúng 1.5 mọi ca | Giữ quyết định "tiền điều kiện trước guard" cho CLI | Test MCP giữ nguyên | Công |
|---|---|---|---|---|---|
| A | Trong `approve_cr`: CR Type-1 với `entry_point="mcp"` đi thẳng vào guard (bị từ chối `ENTRY_POINT_FORBIDDEN`, ghi audit, phát `APPROVAL_DENIED`) trước tiền điều kiện; CLI giữ thứ tự tiền điều kiện → guard | 9 | 9 (CLI giữ) | 10 | nhỏ |
| B | Adapter MCP tự kiểm `door_type == type_1` và từ chối trước khi gọi `approve_cr` | 8 | 10 | 10 | nhỏ; nhưng có hai chỗ ra quyết định, đường gọi thẳng `TicketManager(entry_point="mcp")` vẫn theo thứ tự cũ |
| C | Giữ thứ tự hiện tại cho mọi điểm vào; viết lại test MCP để kỳ vọng `TICKET_GUARD_BLOCKED` khi phiên SELF_EVALUATED | 3 (vi phạm 1.5 ở ca này) | 10 | 0 | nhỏ |
| D | Đặt guard trước mọi tiền điều kiện cho mọi điểm vào | 10 | 0 (đảo quyết định đã chốt; CLI hỏi passphrase cả khi CR bị cross-lock) | 10 | nhỏ |
| E | Khác / chưa biết | | | | |

**Khuyến nghị:** A. Lý do: giữ đúng chữ của 1.5 cho MCP, không đổi thứ tự đã chốt cho CLI, quyết định vẫn nằm một chỗ (`approve_cr`), test MCP giữ nguyên như tasks.md ghi. Điều kiện xem lại: khi Yêu cầu 20 gom logic duyệt về Application_Service.

**Kết quả:** Owner chọn A ngày 2026-12-04.

## 2026-12-04 — Checkpoint task 15 Đợt A (luna-harness-remediation)

Loại 2 (đảo ngược được). Câu hỏi và phương án: báo cáo checkpoint trong hội thoại (ghi chi tiết ở tmp/wave-a-notes.md).

Kết quả (Owner, 2026-12-04):
1. Nhánh Đợt B tách từ `feat/remediation-wave-a` (phương án A, khuyến nghị).
2. Giữ `cr assess` actor mặc định `unknown`; `--actor` vào trường tự khai.
3. Chấp nhận toàn bộ chỗ lệch design của Đợt A.
4. Phát hiện ngoài phạm vi: tạo backlog (.kiro/specs/luna-harness-remediation/backlog.md, chưa lên Jira).
5. Clone của workspace dùng luna-harness chậm 7 commit so với main: bỏ qua.
6. Retro: tạm hoãn.
7. Task T-20261204-02 xác nhận đạt.

## 2026-12-04 — Model và session cho Đợt B (luna-harness-remediation)

Loại 2: đổi model hay session đều đảo ngược được, chi phí thấp.
Phương án model: A Sonnet toàn bộ; B Sonnet làm, Opus chỉ soát các đoạn nhạy (khuyến nghị): tách `_decide` và `resolve_hitl` ở task 18, test thời gian regex ở task 20.9, báo cáo task 22; C Opus toàn bộ; D Auto.
Phương án session: A session mới, bàn giao qua tmp/wave-b-handoff.md (khuyến nghị); B tiếp tục session này.
Lý do: phần lớn Đợt B là việc cơ học; session này đã nén ngữ cảnh một lần và mỗi lượt phải gửi lại lịch sử Đợt A.
Kết quả (Owner, 2026-12-04): model B (Sonnet làm, Opus soát 3 đoạn nhạy); session A (mở session mới).

## 2026-12-05 — luna-harness Đợt C, task 25.3/25.4: CLI và MCP đang ghi khác nhau, gom về một service thì theo bên nào

Loại 2 (đảo ngược được bằng một commit; nhánh chưa push). Riêng câu 3 và câu 4 đổi hợp đồng của MCP (mã lỗi, mặc định), nên ghi rõ ai bị ảnh hưởng.

**Khung.** Yêu cầu 20.1 đòi logic chỉ có một bản; 20.2 đòi cùng đầu vào thì CLI và MCP cho cùng thay đổi trạng thái và cùng mã lỗi (test `test_same_input_yields_same_state_change_and_error_code`, task 25.4). Đo code hiện tại (commit `a0ca1d7`), hai adapter đang ghi khác nhau ở năm chỗ. Design D26 không nói chọn bên nào. Câu 1, 2, 5 chặn task 25.3; câu 3, 4 chặn task 25.4.

**Bảng tiêu chí** (0–10): T1 đúng 20.2; T2 không phá người dùng hiện có (CLI `--json`, agent gọi MCP); T3 khớp phần còn lại của repo; T4 công sửa (cost).

### Câu 1 — Chữ lưu vào phiên (tiêu đề/mô tả checkpoint của `evaluate`, `summary` của breaker report)
Hiện tại: CLI ghi tiếng Việt, MCP ghi tiếng Anh. `DeliveryManager` (lõi) ghi checkpoint tiếng Việt (`delivery_manager.py:557, 649, 673, 692`).
| PA | Nội dung | T1 | T2 | T3 | T4 | Net |
|---|---|---|---|---|---|---|
| A (khuyên) | Một chữ tiếng Việt cho cả hai (như lõi); MCP vẫn trả mọi trường như cũ | 10 | 8 (agent đọc chữ tiếng Việt trong `session_status`) | 10 | nhỏ | 28 |
| B | Một chữ tiếng Anh cho cả hai | 10 | 8 (người đọc `luna show` thấy tiếng Anh) | 5 (lệch lõi) | nhỏ | 23 |
| C | Giữ mỗi kênh một chữ; parity test bỏ qua trường chữ | 6 | 10 | 6 | nhỏ | 22 |

### Câu 2 — Tên actor ghi vào `audit_log`/`history`
Hiện tại: CLI dùng mặc định của lõi ("User", "Lead", "Dev", "QA") hoặc "NativeScaffold"/"BreakerCLI"/"TestIntegrityCLI"; MCP luôn "MCPAdapter".
| PA | Nội dung | T1 | T2 | T3 | T4 | Net |
|---|---|---|---|---|---|---|
| A (khuyên) | Actor là nhãn kênh, được phép khác; parity test so trạng thái trừ actor, entry_point, thời gian | 9 | 10 | 9 (giống `entry_point` đã có) | nhỏ | 28 |
| B | Một actor theo thao tác bất kể kênh; kênh chỉ ghi ở `entry_point` | 10 | 7 (đổi audit cũ của MCP) | 8 | vừa | 25 |

### Câu 3 — Mã lỗi khi lõi từ chối bằng `ValueError` (chuyển trạng thái sai, thiếu bằng chứng, ticket không có...)
Hiện tại: CLI `--json` trả `VALIDATION_ERROR`; MCP trả `TICKET_GUARD_BLOCKED` (ticket) và `TASK_GUARD_BLOCKED` (task). Hai mã MCP không có trong README/docs; chỉ `tests/test_mcp_server.py:140` kiểm `TASK_GUARD_BLOCKED`.
| PA | Nội dung | T1 | T2 | T3 | T4 | Net |
|---|---|---|---|---|---|---|
| A (khuyên) | Một hàm ánh xạ chung: `LunaError` → mã của nó; `ValueError` chưa phân loại → `VALIDATION_ERROR` ở cả hai; 27.1 tách dần thành mã riêng (`NOT_FOUND`, `CR_SESSION_BLOCKED`...) | 10 | 7 (MCP đổi 2 mã không có tài liệu) | 10 (đúng hướng Yêu cầu 22) | nhỏ | 27 |
| B | Cả hai dùng mã của MCP (`TICKET_GUARD_BLOCKED`/`TASK_GUARD_BLOCKED`) | 10 | 6 (CLI `--json` đổi mã) | 6 | nhỏ | 22 |
| C | Giữ mã cũ mỗi kênh; parity test chỉ so trạng thái | 3 (sai chữ 20.2) | 10 | 4 | 0 | 17 |

### Câu 4 — BL-01: MCP `ticket_manage` action `assess` mặc định `door_type="type_1"`
Hiện tại: CLI `cr assess` không truyền `--door` thì giữ door của CR; MCP không truyền `door_type` thì ép CR thành Type-1. Cùng đầu vào, hai kênh cho trạng thái khác nhau, nên parity test của 20.2 sẽ đỏ nếu giữ.
| PA | Nội dung | T1 | T2 | T3 | T4 | Net |
|---|---|---|---|---|---|---|
| A (khuyên) | Sửa: MCP `assess` không có `door_type` thì giữ door của CR (như CLI); `create` vẫn mặc định type_1 ở cả hai | 10 | 8 (agent đang dựa vào việc ép Type-1 sẽ thấy CR Type-2 đi thẳng APPROVED khi approve; nhưng chiều đó là lỗi BL-01) | 10 | nhỏ | 28 |
| B | Giữ; parity test loại `assess` không có door | 4 | 10 | 4 | 0 | 18 |
| C | Đổi CLI theo MCP (assess không door thì thành Type-1) | 10 | 5 | 6 | nhỏ | 21 |

### Câu 5 — Chi tiết ghi khi kiểm baseline (verify-tests)
Hiện tại: CLI ghi `TEST_INTEGRITY_BASELINE_REJECTED` khi baseline bị từ chối, MCP không ghi; details của `TEST_INTEGRITY_VERIFIED` khác khoá (CLI `passed, actual_hash, key_fingerprint`; MCP `is_valid, tampered_count`).
Mặc định (loại 2, phủ quyết bằng mã): lấy bản đầy đủ hơn cho cả hai: luôn ghi bản từ chối; details gồm đủ năm khoá `passed, actual_hash, key_fingerprint, tampered_count` (và `is_valid` = `passed` cho người đọc cũ).

### Mặc định không hỏi (phủ quyết nếu muốn)
- Tính năng chỉ một kênh có (CLI `evaluate --ticket`, `--baseline-file`, lọc `status` ở `cr/bug list`; MCP khoá `workspace_root`): service nhận đủ; mặt ngoài mỗi adapter giữ như hiện tại, không thêm tham số MCP mới.

**Độ nhạy.** Câu 1: A hơn B chủ yếu nhờ T3 (lõi tiếng Việt); nếu Owner coi MCP là kênh chính thì B thắng. Câu 3: A và B hòa ở T1; khác nhau ở bên nào phải đổi mã.
**Pre-mortem (nếu chọn 1A 2A 3A 4A).** Agent nào đang so khớp chuỗi tiếng Anh của checkpoint hoặc mã `TICKET_GUARD_BLOCKED` sẽ hiểu sai. Biện pháp: ghi vào ghi chú phát hành (Đợt D) cùng BL-15, BL-16; `MCP_INSTRUCTIONS` không nhắc hai mã này.
**Chờ thêm thông tin?** Không: không có tài liệu hay người dùng ngoài nào được biết là dựa vào các điểm trên.
**Khuyến nghị:** 1A 2A 3A 4A, câu 5 theo mặc định. Trả lời bằng mã, ví dụ `1A 2A 3A 4A`.
**Kết quả:** Owner chọn `1A 2A 3A 4A` ngày 2026-12-05; câu 5 và mục "mặc định không hỏi" theo mặc định (không phủ quyết).

## 2026-12-05 — luna-harness Đợt C, task 26.1: kiểu của tám artifact trong SessionArtifacts
**Loại quyết định:** loại 2 (đảo ngược được: định dạng tệp phiên không đổi dù chọn phương án nào; chỉ đổi kiểu khai báo trong `luna/core/session_models.py`). Gói gọn.

**Khung.** Task 26.1 (yêu cầu 21.1) đòi bảy trường của `SessionState` có kiểu cụ thể. Bảy trường đã hết `Any`. Trong `SessionArtifacts`, tám artifact hiện chỉ có kiểu `JsonObject` (dict JSON, không có tên trường). `luna.core` không được import `luna.phases/agents/execution` (contract 18.2, đang được import-linter cưỡng chế). Đo lại khi viết gói này: **hai trong tám đã là model của core**, nên báo cáo trước ("tám artifact do pha ngoài core sinh") sai ở hai mục đó.

| Artifact | Model hiện có | Nằm ở | Số tệp dùng |
|---|---|---|---|
| `baseline_test_signature` | `ApprovalCredential` | `luna/core/ports/approver.py` (core) | 14 |
| `dependency_registry_audit` | `RegistryAuditResult` | `luna/core/security/registry_audit.py` (core) | 2 |
| `intake_analysis` | `IntakeAnalysisResult` | `luna/phases/b0_intake/models.py` (4 lớp) | 26 |
| `planning_spec` | `PlanningSpec` | `luna/phases/b0_planning/models.py` (4 lớp) | 16 |
| `planning_review` | `PlanningReviewVerdict` | `luna/agents/planning_reviewer_agent.py` | 8 |
| `independent_review` | `ReviewVerdict` | `luna/agents/reviewer_agent.py` | 6 |
| `breaker_report` | `BreakerReport` | `luna/phases/b5_breaker/models.py` (5 lớp) | 5 |
| `live_execution_report` | `LiveExecutionReport` | `luna/execution/models.py` (8 lớp) | 7 |

**Phương án (đủ, không loại):**
- **A. Giữ nguyên:** cả tám là `JsonObject`. Không làm gì thêm.
- **B. Gõ kiểu hai artifact đã ở core, giữ JSON cho sáu còn lại.** `baseline_test_signature: ApprovalCredential`, `dependency_registry_audit: RegistryAuditResult`. Không dời mã nào.
- **C. B + dời sáu model sang core** (phases/agents/execution để lại shim re-export như task 23.1/23.2). Cả tám artifact thành model thật.
- **D. B + khai báo "kiểu mỏng" trong core cho sáu artifact** (chỉ các trường mà mã core/harvester đọc, `extra=allow`). Gõ kiểu một phần, trùng lặp schema.
- **E. Registry kiểm tra do tầng trên đăng ký vào core lúc khởi động** (core gọi hàm kiểm do adapter cắm vào). Giữ đúng contract nhưng thêm cơ chế khởi tạo toàn cục.
- **F. Hoãn:** ghi backlog, không làm gì ở Đợt C.

**Tiêu chí (0–10, cao là tốt) và thước đo:**
- T1 Sát ý yêu cầu 21.1 (đọc/ghi có kiểu): mức artifact được gõ kiểu thật.
- T2 Rủi ro làm hỏng việc đọc phiên cũ (21.3, 21.4): kiểm chặt hơn thì phiên v0.3.0 có thể không qua; 10 = không đổi.
- T3 Chi phí và phạm vi: số tệp động tới, ngoài tasks.md hay không; 10 = nhỏ nhất.
- T4 Lợi ích cho `luna schema` (yêu cầu 29, Đợt D): Session_State JSON Schema có mô tả artifact hay không.
- T5 Giữ contract 18.2 và không thêm cơ chế lạ: 10 = đơn giản nhất.

| Phương án | T1 | T2 | T3 | T4 | T5 | Tổng benefit (T1+T2+T3+T4+T5) |
|---|---|---|---|---|---|---|
| A | 2 | 10 | 10 | 1 | 10 | 33 |
| B | 4 | 9 | 9 | 3 | 10 | 35 |
| C | 10 | 6 | 3 | 10 | 8 | 37 |
| D | 5 | 7 | 5 | 4 | 5 | 26 |
| E | 8 | 6 | 3 | 8 | 3 | 28 |
| F | 2 | 10 | 10 | 1 | 10 | 33 |

Ghi chú điểm: điểm là ước lượng của AI, chưa đo thật (mức bằng chứng 5). T2 của C thấp hơn vì sáu model dời đi kiểm chặt hơn lúc đọc (mọi trường bắt buộc của model phải có trong tệp cũ); fixture v0.3.0 của task 26.2 sẽ đo được điều này. A và F cùng điểm vì khác nhau chỉ ở việc có ghi backlog.
**Độ nhạy:** với trọng số bằng nhau C dẫn đầu (37 so với B 35, A 33), chênh 2 điểm, nhỏ hơn sai số của điểm ước lượng. Nếu T2 (không làm hỏng phiên cũ) và T3 (chi phí) nặng gấp đôi: A 53, B 53, C 46, nên C tụt xuống cuối nhóm dẫn đầu và A hòa B. Xếp hạng đổi theo trọng số, nên điểm số không phân thắng bại giữa B và C; khuyến nghị B dựa vào hai lý do ở dưới (phạm vi và rủi ro T2 chưa đo), không dựa vào tổng điểm.

**Pre-mortem (B là lựa chọn):** B thất bại nếu `ApprovalCredential` hoặc `RegistryAuditResult` có trường đổi giữa v0.3.0 và nay, khiến phiên cũ không qua kiểm. Giảm thiểu: `baseline_test_signature` mới có từ Đợt A (v0.3.0 không có), và 26.2 dựng fixture từ mã `9ed70d2` nên bắt được; thêm test nạp artifact có và không có hai khoá này.

**Khuyến nghị: B.** Gõ kiểu hai artifact đã nằm ở core ngay bây giờ (commit nhỏ, ngoài 26.2). Sáu artifact còn lại giữ JSON, ghi backlog BL-17 để quyết ở Đợt D khi yêu cầu 29 cần schema đầy đủ; lúc đó chọn C hoặc chấp nhận schema "JSON tự do" cho sáu mục. Lý do không chọn C ngay: ngoài phạm vi tasks.md, chạm 5 module và hơn 60 tệp nhập, và rủi ro T2 chưa đo được trước khi có fixture của 26.2.
**Điều kiện xem lại:** nếu fixture 26.2 cho thấy sáu model nạp được toàn bộ phiên v0.3.0 mà không đổi trường nào, hoặc nếu Owner muốn `luna schema` mô tả đủ artifact, chuyển sang C.
**Trả lời bằng mã:** `B` (khuyến nghị: gõ kiểu hai artifact ở core, backlog BL-17 cho sáu còn lại), `C` (dời sáu model sang core ngay), `A` (giữ nguyên, không backlog), hoặc `khác` kèm một câu.

**Kết quả (2026-12-05):** Owner chọn **B**. Đã làm: `dependency_registry_audit: RegistryAuditResult` gõ kiểu; sáu artifact ngoài core giữ JSON, ghi BL-17. Lệch so với B, AI tự quyết kèm bằng chứng: `baseline_test_signature` giữ JSON thay vì `ApprovalCredential`. Đo bằng probe: chữ ký hỏng trong tệp phiên, kiểu JSON cho `TAMPERED_BASELINE` (đúng), kiểu `ApprovalCredential` làm tệp phiên không nạp được và `verify` báo `NOT_FOUND` "phiên không tồn tại" (fail-closed nhưng mất tín hiệu tamper). Pre-mortem của gói đã đoán đúng loại rủi ro này, nhưng xảy ra ở chỗ khác (lỗi nạp, không phải khác trường). Test ghim: `test_malformed_stored_signature_is_tampered_baseline_not_an_unreadable_session`.
## 2026-12-05 — luna-harness Đợt C, task 26.5: tiêu chí 21.9 (migration bản sao ticket lệch) khi không có phiên cũ nào chứa bản sao
**Loại quyết định:** loại 2 (đảo ngược được: phương án A chỉ thêm test và một dòng ghi chú spec; B thêm mã có thể gỡ). Gói gọn.

**Khung.** Tiêu chí 21.9: "IF bản sao ticket trong một phiên cũ khác với nội dung trong Ticket_Store khi chuyển đổi, THEN Session_Store giữ nội dung Ticket_Store và ghi một event về sự sai khác vào Event_Log". tasks.md 26.5 đòi test `test_migration_keeps_ticket_store_content_and_logs_divergence` với "fixture phiên cũ có bản sao lệch, tự dựng". Đo ngày 2026-12-05:
- Cả 8 phiên bản đã commit của `luna/core/state.py`: dòng duy nhất nhắc ticket là `ticket_id: str | None = None` (tmp/wc_26_5_hist.ps1).
- Mọi khoá artifact từng được ghi trong lịch sử `luna/` (git log -p --all): 17 khoá, không khoá nào chứa ticket; cả 17 đều có trong `SessionArtifacts` (tmp/wc_26_5_keys.py).
- Quét AST mọi lệnh ghi vào phiên (69 ở HEAD, 80 ở `9ed70d2`): không lệnh nào đọc title/description/impact_summary/decision_reason/repro_steps/history của ticket (tmp/wc_26_5_scan.py, có ca đối chứng bắt đúng 3/3).
- 10 tệp phiên do `9ed70d2` ghi: không chứa nội dung của CR-001, CR-002, BUG-001; chỉ chứa id.
Kết luận đo: không có định dạng "phiên cũ chứa bản sao ticket" nào để chuyển đổi. Tiêu chí 21.9 không có đầu vào thật.

**Phương án:**
- **A. Coi 21.9 là rỗng, chứng minh bằng test, không thêm mã.** Test: (1) quét lịch sử khoá artifact (đã có dạng script, chuyển thành test so với `SessionArtifacts`); (2) một tệp phiên có khoá lạ kiểu bản sao ticket (`artifacts.ticket`) bị từ chối `SESSION_SCHEMA_INVALID`, nên bản sao lệch không lọt vào được; (3) test tĩnh 26.5 đã có chặn việc ghi nội dung ticket vào phiên về sau. Ghi "cũ → mới" ở tasks.md 26.5 và một dòng ghi chú dưới tiêu chí 21.9.
- **B. Viết migration cho một định dạng giả định** (ví dụ `artifacts["ticket"]` là dict nội dung ticket): khi đọc, so với Ticket_Store, bỏ bản sao, ghi event `TICKET_COPY_DIVERGED`. Cần `SessionStorage` biết `TicketStorage` (hiện không), và ghi Event_Log ngay trong lúc đọc. Mã cho định dạng chưa từng tồn tại.
- **C. Hoãn:** ghi backlog, để 26.5 mở.
- **D. Sửa requirements:** bỏ hẳn tiêu chí 21.9 khỏi spec.

**Tiêu chí (0–10, cao là tốt):** T1 bám yêu cầu 21.9 về chữ; T2 đúng với dữ liệu thật (không thêm mã cho trường hợp không tồn tại); T3 chi phí và rủi ro (B chạm đường đọc của mọi lệnh); T4 chặn được bản sao lệch về sau.

| Phương án | T1 | T2 | T3 | T4 | Tổng |
|---|---|---|---|---|---|
| A | 6 | 10 | 9 | 8 | 33 |
| B | 9 | 2 | 3 | 6 | 20 |
| C | 3 | 7 | 10 | 4 | 24 |
| D | 2 | 9 | 10 | 4 | 25 |

Điểm là ước lượng của AI (mức bằng chứng 5); các số đo ở phần Khung là đo thật. **Độ nhạy:** B chỉ dẫn đầu nếu T1 nặng gấp 4 lần các tiêu chí khác. A dẫn đầu ở mọi trọng số hợp lý khác.
**Pre-mortem (A):** A sai nếu có phiên cũ ngoài repo (bản Luna trước khi có git, hoặc người dùng tự thêm khoá) chứa bản sao ticket. Khi đó tệp đó sẽ báo `SESSION_SCHEMA_INVALID` kèm tên trường (fail-closed, không mất dữ liệu, không âm thầm giữ bản sao lệch); người dùng sửa tay hoặc ta thêm bước migration khi có mẫu thật.

**Khuyến nghị: A.** Lý do: không có đầu vào thật cho 21.9 (đo bằng 4 cách), và mã của B là mã chết chạm đường đọc của mọi lệnh.
**Điều kiện xem lại:** có một tệp phiên thật chứa bản sao ticket.
**Trả lời bằng mã:** `A` (khuyến nghị), `B`, `C`, `D`, hoặc `khác` kèm một câu.

**Kết quả (2026-12-05):** Owner chọn **A**. Đã làm: test `test_no_artifact_key_ever_written_holds_a_ticket_copy`, `test_session_file_with_a_ticket_copy_is_refused_not_kept` (4 khoá); ghi chú dưới tiêu chí 21.9 ở requirements.md và "cũ → mới" ở tasks.md 26.5. Không thêm mã migration.
## 2026-12-05 — luna-harness checkpoint task 29 (cuối Đợt C): push, nhánh Đợt D, mã phiên không tồn tại
**Loại quyết định:** câu 1 (push nhánh lên repo GitHub công khai) là loại 1: chia sẻ ra ngoài, khó thu hồi → Owner chọn có chủ ý, không mặc định. Câu 2 và 3 là loại 2 (đảo ngược được). Gói gọn cho câu 2, 3; câu 1 chỉ có/không.

**Khung.** Đợt C xong task 23 đến 28 trên `feat/remediation-wave-c` (HEAD `2535084`, 27 commit trên `feat/remediation-wave-b` @ `9ea8532`), chưa push. Mọi lệnh kiểm cục bộ xanh. CI chưa từng chạy mã Đợt C (bước import-linter mới chưa chạy trên runner). Đợt B (`9ea8532`) đã có CI xanh (run 47481600261).

### Câu 1 — Push `feat/remediation-wave-c` lên origin
- **1A. Push ngay**, đọc CI, sửa nếu đỏ trên Ubuntu. Lợi: kiểm được tiêu chí 18.8 (CI báo đỏ khi vi phạm Import_Contract) và Python 3.11/3.12 trên runner, hai điều không kiểm được ở máy. Rủi ro: repo công khai, nhánh có fixture tệp phiên (đã soát: không đường dẫn máy, không key) và hồ sơ trong commit.
- **1B. Chưa push.** Đợt C chỉ có bằng chứng Windows.
Khuyến nghị: 1A (lý do: hai tiêu chí còn mở chỉ kiểm được trên CI). Không tự làm khi chưa có trả lời.

### Câu 2 — Nhánh Đợt D lấy mã Đợt C bằng cách nào
tasks.md task 30 ghi "tách từ fix/p0-mcp-pin-dlp-aws-cli-utf8" (= `9ed70d2`). Nhánh đó không có mã Đợt A–C. Đợt D (yêu cầu 24–29) mô tả và kiểm tài liệu theo hiện trạng code (số tool MCP, `docs/ERRORS.md`, `luna schema` sinh từ Session_State có kiểu), nên tách từ `9ed70d2` thì tài liệu Đợt D mô tả mã không có trên nhánh đó.

| Phương án | Mô tả | Đúng hiện trạng code (0-10) | Ít xung đột merge (0-10) | Giữ nguyên quy trình review từng đợt (0-10) | Tổng |
|---|---|---|---|---|---|
| 2A | Tách từ `feat/remediation-wave-c` (chồng nhánh như B từ A, C từ B) | 10 | 9 | 8 | 27 |
| 2B | Merge A→B→C vào `main` trước, rồi tách D từ `main` | 10 | 8 | 5 | 23 |
| 2C | Tách từ `fix/p0...` đúng như tasks.md ghi | 2 | 3 | 9 | 14 |
| 2D | Hoãn chọn tới khi CI Đợt C xanh (sau câu 1) | — | — | — | (đi kèm 2A hoặc 2B) |

Điểm là ước lượng AI (mức 5). 2B chạm `main` (vùng dùng chung, khó đảo ngược sau khi người khác kéo về) nên cần Owner chọn có chủ ý. **Khuyến nghị: 2A**, sửa dòng task 30 trong tasks.md thành "tách từ `feat/remediation-wave-c`" kèm ghi "cũ → mới"; nếu chọn 1A thì tách sau khi CI Đợt C xanh. **Xem lại** nếu Owner muốn mỗi đợt merge vào `main` trước khi sang đợt sau.

### Câu 3 — Phiên không tồn tại: giữ `NOT_FOUND` ở adapter hay đổi sang `SESSION_NOT_FOUND` (BL-19)
Hiện: `SessionStorage.load` báo `SESSION_NOT_FOUND`; CLI/MCP (`luna show`, `sessions --delete`, `luna_session_status`, `require_session`, `approver presign`) báo `NOT_FOUND` (hợp đồng có từ v0.3.0). Yêu cầu 21.5 gọi tên mã `SESSION_NOT_FOUND` ở tầng Session_Store (đã đạt).

| Phương án | Hợp đồng công khai ổn định (0-10) | Mã cụ thể cho agent (0-10) | Chi phí (0-10) | Tổng |
|---|---|---|---|---|
| 3A | Giữ `NOT_FOUND`, thêm `details.kind = "session"` | 10 | 7 | 9 | 26 |
| 3B | Đổi sang `SESSION_NOT_FOUND` ở cả hai kênh, ghi ghi chú phát hành | 4 | 10 | 7 | 21 |
| 3C | Giữ nguyên, không làm gì (BL-19 mở) | 10 | 5 | 10 | 25 |

Điểm ước lượng AI. 3A và 3C chênh nhỏ hơn sai số. **Khuyến nghị: 3A** làm ở Đợt D (một dòng ở mỗi nơi báo, không đổi mã). Xem lại nếu có agent/CI đã cần phân biệt phiên với ticket bằng mã.

**Trả lời bằng mã:** ví dụ `1A 2A 3A`; hoặc `khác` kèm một câu.

**Kết quả (2026-12-05):** Owner chọn `1A 2A 3A`. 1A: push `feat/remediation-wave-c` và đọc CI. 2A: nhánh Đợt D tách từ `feat/remediation-wave-c` sau khi CI xanh (dòng task 30 ở tasks.md sửa kèm "cũ → mới"). 3A: giữ `NOT_FOUND` ở adapter, thêm `details.kind = "session"`; làm ở Đợt D (BL-19).

## 2026-12-07 — luna-harness Đợt D, trước task 33: năm câu cho Owner

**Loại quyết định:** loại 2 (đảo ngược được, trừ câu 4 là cài hook vào IDE). Gói gọn.
**Trạng thái làm xong khi hỏi:** task 30, 31.1 đến 31.3, 32, 34.1 đến 34.5 và BL-19 đã commit ở `feat/remediation-wave-d` (chưa push). Câu hỏi dưới đây chặn 31.4 (phần AGENTS.md), 33, 34.6 và ghi chú phát hành BL-15/BL-16.

**Câu 1 (31.4): ghi quy ước ngôn ngữ vào `AGENTS.md`?** README đã ghi (không cần hỏi).
- 1A (khuyến nghị): thêm một mục "Quy ước ngôn ngữ" ngắn dưới phần 1, không đổi chữ của 5 nguyên tắc. Lý do: agent đọc `AGENTS.md` trước khi sửa mã, và quy ước này quyết định ngôn ngữ của mọi chuỗi mới.
- 1B: không thêm, chỉ README. Agent mới có thể viết lại thông điệp sai ngôn ngữ.
- 1C: khác (ghi một câu).

**Câu 2 (33.1): `luna init` lấy mẫu `.env` từ đâu khi Luna cài ngoài repo?** `.env.example` (25 dòng) nằm ở gốc repo, ngoài package (`[tool.setuptools.packages.find] include = ["luna*"]`).
- 2A (khuyến nghị): sinh mẫu từ `LunaSettings.describe()` trong package, kèm test so với `.env.example` của repo (hai nơi không lệch nhau). Chạy được cả ngoài repo, không thêm package-data.
- 2B: nhúng bản sao tĩnh `luna/templates/env.example` + package-data. Đơn giản, nhưng hai bản có thể lệch (test chặn được).
- 2C: chỉ chạy trong repo (đọc `.env.example` ở gốc); ngoài repo báo lỗi rõ. Ít mã nhất, nhưng người cài bằng pip không dùng được `luna init`.
- 2D: khác.

**Câu 3: ghi chú phát hành BL-15 (DeliveryManager không tự chia tier), BL-16 (lớp lõi không tự dựng kho) và các đổi hành vi của Đợt C đặt ở đâu?**
- 3A (khuyến nghị): tệp mới `CHANGELOG.md` ở gốc `luna-harness`, theo phiên bản, ghi cả đổi hành vi Đợt A đến D. Lý do: README chỉ nên nói trạng thái hiện tại; người cập nhật thư viện tìm đổi hành vi ở CHANGELOG.
- 3B: một mục "Ghi chú phát hành" trong README.
- 3C: `docs/RELEASE-NOTES.md`.

**Câu 4 (34.6, loại 1 theo luật delegation-loop vì cài hook mới): chạy ba hook mẫu thật trong Kiro IDE như thế nào?** Hook mẫu gọi `python ide-assets/hooks/luna_gate.py` theo đường dẫn tương đối, nên workspace thử phải có thư mục `ide-assets/`. Workspace của bạn hiện không có (nó nằm ở `luna-harness/ide-assets`), và đã có hook riêng của bạn.
- 4A (khuyến nghị): tôi dựng một workspace thử tạm ngoài repo (`luna-ide-trial` (thư mục tạm ngoài repo): có `tests/`, `ide-assets/`, `.kiro/hooks/` với ba hook), bạn mở nó trong Kiro IDE, sửa một tệp trong `tests/` và kết thúc một lượt agent, rồi dán lại những gì thấy. Tôi ghi kết quả và sửa bảng mã thoát nếu khác.
- 4B: bạn tự cài ba hook vào workspace bạn chọn rồi báo kết quả.
- 4C: hoãn; ghi "chưa kiểm" ở checkpoint 36 và không đánh dấu 34.6 xong.

**Câu 5 (mặc định áp dụng, phủ quyết bằng mã 5B): banner khi lỗi xảy ra giữa chừng.** Tiêu chí 25.2 đòi không in banner khi lệnh kết thúc bằng lỗi. Đã làm: `run` in banner sau khi chọn được nhà cung cấp model, nên lỗi cấu hình (thiếu API key, nhà cung cấp sai) không có banner. Lỗi xảy ra sau đó (pipeline hỏng giữa chừng, `doctor` báo thất bại) vẫn có banner vì banner đã in ở đầu đầu ra.
- 5A (mặc định): giữ như vậy và nêu ở báo cáo checkpoint. Giữ luồng đầu ra theo thời gian thực.
- 5B: gom toàn bộ đầu ra của `run`/`doctor` rồi chỉ in banner khi thành công. Đúng chữ 25.2 hơn, nhưng mất hiển thị tiến trình theo thời gian thực của `run`.

**Ghi chú cùng đợt (không cần chọn):** thông điệp MCP (`Access denied (T-03)`, `HUMAN_APPROVAL_REQUIRED`) giữ tiếng Anh vì D9 và tiêu chí 25.6; CLI dựng câu tiếng Việt từ mã và `details` (`luna/adapters/cli/messages.py`). Lỗi chưa có câu riêng hiện in câu dẫn tiếng Việt theo mã rồi `Chi tiết:` kèm thông điệp tiếng Anh của exception.

**Kết quả (2026-12-07):** Owner chọn `2A 3A 4A`, rồi sau phần giải thích lại câu 1 và câu 5 chọn `1A 5A`. 1A: mục "Quy Ước Ngôn Ngữ" trong `AGENTS.md` (commit `209ef0d`). 2A: `luna init` sinh `.env` từ `LunaSettings` (`697da1c`). 3A: `CHANGELOG.md` (`697da1c`). 4A: chạy ba hook mẫu trong workspace thử `luna-ide-trial` (`9851e7d`). 5A: giữ banner như hiện tại, nêu ở báo cáo checkpoint. Lần đầu trình, câu 1 và câu 5 không đủ rõ (Owner hỏi "là gì?", "không hiểu"): đã giải thích lại bằng ví dụ.

## 2026-12-07 — luna-harness checkpoint task 36 (cuối Đợt D): push, đưa A–D vào `main`, giấy phép, lỗ hổng BL-20

**Loại quyết định:** câu 1 (push lên repo GitHub công khai) và câu 2 (đưa vào `main`, vùng dùng chung) là loại 1: khó đảo ngược → Owner chọn có chủ ý, không mặc định. Câu 3 (giấy phép) luôn do Owner chọn, không có khuyến nghị. Câu 4 là loại 2.

**Khung.** Đợt D xong task 30 đến 35 trên `feat/remediation-wave-d` (HEAD `9bbe8bb`, 15 commit trên `feat/remediation-wave-c` @ `2535084`), chưa push. Lịch sử thẳng: `main` (`89bca49`) ← `fix/p0-mcp-pin-dlp-aws-cli-utf8` (+1) ← wave-a (+41) ← wave-b (+18) ← wave-c (+27) ← wave-d (+15): `main` thiếu 102 commit, chưa nhánh nào được merge. Mọi lệnh kiểm cục bộ xanh (báo cáo: `tmp/wave-d-checkpoint-report.md`). CI chưa chạy mã Đợt D.

### Câu 1 — Push `feat/remediation-wave-d`
- **1A. Push ngay**, đọc CI (ubuntu/windows × Python 3.11/3.12), sửa nếu đỏ. Lợi: kiểm được điều chỉ CI kiểm được: `schemas/` sinh ra có giống nhau trên Linux và Python 3.11/3.12 không (test `test_committed_schemas_match_generated` sẽ đỏ nếu pydantic trên runner sinh schema khác máy này), và các test mới chạy trên Ubuntu. Rủi ro: repo công khai; nhánh có `schemas/`, `ide-assets/`, `CHANGELOG.md`, không có khoá hay token (đã soát: không đường dẫn máy trong `schemas/`).
- **1B. Chưa push.** Đợt D chỉ có bằng chứng Windows, Python 3.14.

Khuyến nghị: 1A (lý do: độ ổn định của schema qua phiên bản Python/pydantic chỉ kiểm được trên CI). Không tự làm khi chưa có trả lời.

### Câu 2 — Đưa Đợt A–D vào `main` bằng cách nào
| Phương án | Mô tả | Công review (0-10, cao = nhẹ) | Rủi ro merge (0-10, cao = ít) | Đảo ngược được (0-10) | Tổng |
|---|---|---|---|---|---|
| 2A | Một PR `feat/remediation-wave-d` → `main` (102 commit, cả P0 và A–D), merge sau khi CI của PR xanh | 6 | 9 | 7 | 22 |
| 2B | Năm PR chồng nhau, review và merge lần lượt: P0 → `main`, A → P0, B → A, C → B, D → C | 4 | 8 | 8 | 20 |
| 2C | Fast-forward `main` tới wave-d trên máy rồi push, không PR | 9 | 9 | 4 | 22 |
| 2D | Chưa đưa vào `main`; giữ các nhánh (chờ OD-3 hoặc chờ dùng thử) | 10 | 10 | 10 | (hoãn) |

Điểm là ước lượng AI (mức 5). 2A và 2C hoà điểm; khác nhau ở chỗ 2A để lại một PR có CI chạy trên đích `main` và một nơi ghi nhận xét, 2C nhanh nhưng không có dấu vết review. Mỗi đợt đã qua checkpoint của Owner, nên 2B chủ yếu thêm công. **Khuyến nghị: 2A** sau khi 1A cho CI xanh. Xem lại nếu Owner muốn tách P0 (đã là bản vá độc lập) ra trước.

### Câu 3 — Giấy phép (OD-3, BL-14, tiêu chí 17.4)
Hiện trạng không đổi từ 2026-12-04: README có badge "License: MIT", gốc repo không có tệp `LICENSE`, `pyproject.toml` không khai giấy phép, repo GitHub công khai. Phương án (giữ nguyên từ `requirements.md` OD-3): a MIT đúng badge (thêm `LICENSE`, trường `pyproject.toml`); b giấy phép khác (ghi tên, ví dụ Apache-2.0 hoặc độc quyền; sửa badge); c gỡ badge, chưa cấp giấy phép (mặc định giữ toàn quyền); ? chưa biết (17.4 tiếp tục treo). Không có khuyến nghị: a mâu thuẫn tiềm tàng với sứ mệnh thương mại trong `AGENTS.md`, c mâu thuẫn với badge đang hiển thị. Lưu ý mới: nếu chọn 2A/2C trước khi chốt OD-3 thì `main` công khai vẫn hiển thị badge MIT mà không có tệp `LICENSE`.

### Câu 4 — Lỗ hổng kiểm soát BL-20 (register-capability nhận mã có command injection)
Đo ngày 2026-12-07: với `import os` / `os.system(x)`, `luna break` (SASTScanner) báo CRITICAL, điểm 2.5, `FAIL`; `luna register-capability` (SecurityScanner) báo `SEC-03` HIGH, điểm 4.0, `WARN`, `is_safe=True` nên **đăng ký capability vào Private Registry**. Có từ `9ed70d2`, không do Đợt A–D. Nguyên nhân: `security_scanner.py::scan_code` dùng bộ luật riêng (`DANGEROUS_CALLS`, `SEC-03`) rồi mới chấm điểm bằng `SASTScanner.calculate_robustness_score`.
- **4A (khuyến nghị):** sửa ở một nhánh nhỏ riêng sau khi Owner duyệt phạm vi: SecurityScanner gọi `SASTScanner.scan_source` cho phần luật mã, kèm test "mã `break` báo FAIL thì `register-capability` từ chối". Lý do: đây là S-04, mã độc lọt vào registry dùng chung; sửa nhỏ, có test đối chiếu.
- **4B:** ghi lên Jira/backlog, chưa sửa.
- **4C:** chấp nhận (ví dụ nếu registry chỉ dùng nội bộ, không ai cắm vào pipeline).

Câu nhỏ đi kèm 4A (mặc định áp dụng, phủ quyết bằng `4A-no22`): sửa luôn BL-22 (kết nối SQLite không được đóng khi mở KB hỏng, 2 dòng trong `sqlite_store.py`), vì cùng loại "chỉ thấy khi lỗi".

**Trả lời bằng mã:** ví dụ `1A 2A 3? 4A`; hoặc `khác` kèm một câu.

**Kết quả (2026-12-07):** Owner trả lời: `1A`; câu 2: chưa merge vào `main` ("khoan đã"), thay bằng gộp vào một nhánh release kèm tài liệu nêu đã sửa gì, sửa thế nào, mục đích đạt được, để review tiếp; câu 3: hỏi không có giấy phép thì ảnh hưởng gì (OD-3 vẫn mở); câu 4: `A`. Đã làm: push `feat/remediation-wave-d` (CI run 47798931593 xanh, 4 job); `fix/bl20-capability-sast-rules` (`149cc55`, BL-20 + BL-22); `release/remediation-a-d` (`a20d1a3`) = chuỗi A–D + BL-20 + `docs/REMEDIATION-REVIEW.md`, chưa push (hỏi Owner). `main` không đổi.

## 2026-12-08 — luna-harness sau 0.4.0: xếp lịch backlog còn mở

**Loại quyết định:** loại 2. Mỗi mục sửa là một commit nhỏ trên nhánh riêng, chưa push, revert được. Riêng BL-18 và N1 đổi hợp đồng hoặc ngữ nghĩa mà agent/CI đang đọc, nên đề xuất tách ra gói riêng trước khi sửa.

**Khung.** Nhánh `release/remediation-a-d` @ `51ef789` (BL-07 vừa đánh dấu ĐÃ SỬA). Mục còn mở trong `docs/remediation/backlog.md`: BL-02, 03, 04, 05, 06 (N1–N4 của design), 08, 13, 17, 18, 21. Đã đối chiếu lại từng mục với mã ở `23f02ae` (lệnh `git grep`, ghi ở cột "Hiện trạng"). Cách làm khi sửa: nhánh tách từ `release/remediation-a-d`, mỗi mục một commit có test, thử đột biến bằng `wc_mutate.py`, chạy đủ bộ kiểm của luật làm việc. Không merge, không push.

**Tiêu chí** (thang 0–10, ước lượng AI, mức bằng chứng 5): L = lợi ích (benefit: rủi ro giảm, độ đúng của audit/tài liệu); C = công sửa và test (cost); H = đổi hành vi hoặc hợp đồng người dùng/agent thấy (cost ẩn). Net = L − C − H.

| Mục | Hiện trạng ở `23f02ae` | Cách sửa đề xuất | L | C | H | Net |
|---|---|---|---|---|---|---|
| BL-05 Revisit Alert không nhãn trust | còn: `retrieval.py:181,228` dict chỉ có `unit_id/title/revisit_when` | thêm `trust_level` của unit vào dòng alert và vào chữ đưa cho LLM | 5 | 2 | 1 | 2 |
| BL-02 câu cũ trong `MCP_INSTRUCTIONS` | còn: `mcp/server.py:58` "requires a human via CLI" | viết lại theo Approver_Port, `ENTRY_POINT_FORBIDDEN`, bảo agent báo Owner rồi dừng | 4 | 1 | 1 | 2 |
| BL-08 `assert isinstance` | còn: `tickets.py:411, 894` | đổi thành `InternalStateError` như task 17.2 | 3 | 1 | 0 | 2 |
| BL-13 `PRIVATE_KEY` bậc hai | còn: `dlp.py:49` `[\s\S]*?` | giới hạn thân khoá `{0,16384}`; đo lại 80k ký tự | 4 | 1 | 1 | 2 |
| BL-03 lý do mặc định "…bởi Lead" | còn: `cli.py:934, 1138` | đổi thành lý do không gắn vai (ví dụ "Từ chối, không ghi lý do") | 3 | 1 | 1 | 1 |
| N3 (BL-06) KB ghi `human_approved` từ event CR | còn: `kb/worker.py:506–520` không xét `identity_verification` | chỉ ghi `human_approved` khi duyệt đã xác minh, còn lại `verified_evidence` | 5 | 2 | 2 | 1 |
| N2 (BL-06) `test-live` in `failure_reason` chưa DLP | có thể đã đóng bởi R8 (test body đã qua DLP) [chưa verify cho `failure_reason` in ở `cli.py:1686` và tệp `--save-report`] | chỉ thêm test chứng minh; sửa nếu test đỏ | 2 | 1 | 0 | 1 |
| BL-21 phương án b: giữ `dlp=False`, thêm test canh | còn 6 chỗ `dlp=False` | test chạy các lệnh `kb`/`docs`/`approver show`/lỗi chung và khẳng định đầu ra không chứa chuỗi DLP bắt được | 3 | 2 | 0 | 1 |
| BL-04 mặc định `"Lead"` | còn: `events.py:67, 75`; thêm 6 chỗ backlog chưa ghi: `tasks.py:145, 223`, `tickets.py:565, 817, 904, 992` (`actor="Lead"`) | phương án a: hai event mặc định `"unknown"`; phương án b: thêm cả 6 hàm ticket/task (bắt buộc truyền `actor`) | 6 | 3 (a) / 4 (b) | 2 (a) / 3 (b) | 1 (a) / −1 (b) |
| N1 (BL-06) duyệt intake đặt `HUMAN_VERIFIED` khi chưa xác minh | còn: `application/governance.py:589–591` | cần quyết ngữ nghĩa: `trust_level` có thể là điều kiện của `luna task init` và gate khác [chưa verify] | 6 | 3 | 4 | −1 |
| BL-21 phương án a: bật `dlp=True` cho mọi lệnh | như trên | đổi 6 chỗ | 3 | 1 | 3 | −1 |
| BL-18 lỗi LLM/sandbox/watchdog chưa có mã | còn: 23 `raise RuntimeError/ValueError` ở llm/runtime/capability/watchdog; 5 `noqa: BLE001` ở `cli.py` | cần Owner chốt bộ mã mới, thêm vào `ERRORS.md` và schema lỗi | 6 | 6 | 4 | −4 |
| BL-17 6 artifact JSON tự do | Owner đã chọn B (2026-12-05) | giữ; chuyển C chỉ khi có điều kiện đã ghi | 2 | 8 | 3 | −9 |
| N4 (BL-06) clone workspace chậm `main` | không thuộc mã luna-harness | đóng trong backlog (ghi "ngoài repo") | — | — | — | — |

Độ nhạy: các mục Net 1–2 chênh nhau nhỏ hơn sai số ước lượng; thứ tự trong nhóm không quan trọng. Ranh giới thật là giữa nhóm "sửa nhỏ, không đổi hợp đồng" (Net ≥ 1) và nhóm "cần quyết ngữ nghĩa hoặc hợp đồng" (Net ≤ −1).

**Phương án xếp lịch**
- **S1 (khuyến nghị):** đợt 1 ngay: BL-05, BL-02, BL-08, BL-13, BL-03, N3, N2 (test), BL-21b, BL-04a. Đợt 2 sau gói riêng: N1, BL-04b, BL-18. Giữ BL-17. Đóng N4.
- **S2:** chỉ đợt 1 phần không đổi văn bản người dùng thấy: BL-05, BL-08, BL-13, N2 (test), BL-21b. Còn lại hoãn.
- **S3:** sửa toàn bộ (gồm N1, BL-04b, BL-18) trong một đợt, hỏi mã lỗi BL-18 giữa chừng.
- **S4:** hoãn hết, merge `main` trước rồi sửa trên nhánh từ `main`.
- **S5:** tự chọn danh sách (ghi mã mục).

Câu phụ (mặc định áp dụng, phủ quyết bằng mã): một nhánh chung `fix/backlog-post-0.4.0` tách từ `release/remediation-a-d`, mỗi mục một commit (phủ quyết `nhanh-rieng`: mỗi mục một nhánh).

Pre-mortem S1: (1) N3 đổi tier của KB làm test KB đang có đổi kỳ vọng → ghi "cũ → mới" từng test; (2) BL-04a làm event cũ trong phiên v0.3.0 nạp lại mang `"Lead"` → chỉ đổi mặc định khi tạo mới, không migration; (3) BL-02/03 đổi chuỗi mà `test_docs_claims.py` hoặc `test_cli_output_conventions.py` khoá → chạy hai test đó trước khi commit.

Xem lại khi: Owner muốn merge `main` trước (chọn S4), hoặc đợt 1 lộ việc BL-04/N1 phải sửa cùng lúc.

**Kết quả (2026-12-08):** Owner chọn **S1**. Đã làm đợt 1 trên nhánh `fix/backlog-post-0.4.0` (tách từ `release/remediation-a-d` @ `d9564f0`, 9 commit, chưa push), mỗi mục một commit có test và thử đột biến, bộ kiểm đầy đủ xanh ở từng commit (cuối: 2845 passed): BL-05 `4693a70`, BL-02 `c5e88c4`, BL-08 `f4d0e92`, BL-13 `61f21eb`, BL-03 `961317a`, N3 `f4bc53c`, N2 `7610b51`, BL-21b `517d7ef`, BL-04a `6960605`. Khác với gói: (1) N2 không chỉ cần test: đo thật thấy `--save-report` và bảng console của `test-live` in nguyên khoá và email, nên đã sửa mã (lọc báo cáo một lần sau dispatch); (2) BL-13 cần hai bước: chỉ giới hạn `{0,16384}` vẫn 0,56 s ở 80k ký tự, nên thêm điều kiện dừng trước `-----BEGIN ` kế tiếp (80k: 1,06 s xuống 0,016 s); (3) BL-21b: không phát hiện rò rỉ, đã thêm canary; (4) mục mới BL-23 (`sanitize` bậc hai theo số match). Còn mở, chờ gói riêng: N1, BL-04 phần b (sáu hàm `actor="Lead"`), BL-18. Giữ: BL-17. Đóng: N4 (ngoài repo). Chưa merge, tag hay push.
