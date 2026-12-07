# Design Document

## Overview

Tài liệu này thiết kế cách hiện thực 29 yêu cầu của `requirements.md` trên repo `luna-harness`, xuất phát từ nhánh `fix/p0-mcp-pin-dlp-aws-cli-utf8` (`9ed70d2`). Thứ tự bốn đợt A → B → C → D giữ nguyên.

Mức chi tiết không đều có chủ ý. Đợt A (Yêu cầu 1 đến 11) được thiết kế tới mức giao diện, định dạng dữ liệu và kịch bản kiểm chứng, vì đây là phần đổi hợp đồng bảo mật. Đợt B, C, D được thiết kế tới mức quyết định và cấu trúc; chi tiết từng file nằm ở `tasks.md`.

Mọi nhận định về code hiện tại trong tài liệu này đã được đọc trực tiếp trên `9ed70d2` ngày 2026-12-04. Chỗ nào chưa kiểm được ghi `[chưa verify]` kèm cách kiểm.

### Ràng buộc giữ nguyên

- Năm nguyên tắc bất biến của `luna-harness/AGENTS.md`. Ba nguyên tắc chi phối thiết kế này: phép tính và quyết định cổng do Python thuần thực hiện (1); cưỡng chế bằng hạ tầng, có timeout, không bằng lời nhắc (2); `luna/core` không phụ thuộc adapter, mọi thứ ra ngoài đi qua port (3).
- OD-1 = H, OD-2 = a, OD-4 = a, OD-5 = a, OD-6 = a. OD-3 chưa chốt: không thêm `LICENSE`, không sửa badge.
- Không tích hợp với tệp của HELIX. Mục B1 đến B16 của Out of Scope không làm.

### Kết quả kiểm chứng trong giai đoạn design

| # | Mục | Cách kiểm | Kết quả | Trạng thái |
|---|---|---|---|---|
| V1 | Shell tool của agent có trả lời được lời nhắc passphrase đọc từ thiết bị console không (Yêu cầu 2) | Bản mẫu `tmp/luna_passphrase_probe.py`, chạy bằng `tmp/luna_passphrase_probe.ps1` qua `Start-Process -NoNewWindow`, stdout chuyển hướng, đúng kiểu 05 §3.2. Shell tool: Kiro IDE trên Windows 11 | Xem bảng dưới | Đã kiểm cho Kiro trên Windows. Claude Code, Cursor, macOS, Linux: `[chưa verify]`, không có các tool đó trong phiên này |
| V2 | Máy dev có khoá phần cứng hoặc sinh trắc không (Yêu cầu 2) | `Get-PnpDevice -Class Biometric`, lọc thiết bị FIDO, `Get-Service WbioSrvc` trên máy này (Windows 11 Enterprise) | Không có thiết bị sinh trắc, không có khoá FIDO đang cắm, dịch vụ sinh trắc ở trạng thái Stopped. Truy vấn TPM bị từ chối quyền | Đã kiểm cho một máy. Các máy khác của team: `[chưa verify]`, chỉ người dùng trả lời được |
| V3 | Body phản hồi HTTP của `test-live` có qua DLP trước khi vào phiên không (Yêu cầu 8 tiêu chí 2) | `tmp/luna_dlp_probe.py` gọi đúng hàm `cli.py:1642` đang dùng | Secret trong `response_body_snippet` đã bị che | Đã kiểm. Code hiện tại đã thoả tiêu chí; xem mục "Sai khác giữa requirements và code" |
| V4 | `ZeroTrustDLP.sanitize` có lũy đẳng không (Yêu cầu 8 tiêu chí 5) | Cùng script, 13 mẫu phủ từng pattern và tổ hợp | Không mẫu nào khác nhau giữa lọc một lần và hai lần | Đã kiểm trên mẫu cố định. Kiểm bằng dữ liệu sinh tự động thuộc Yêu cầu 16 |
| V5 | Thư viện mật mã dự định dùng có chạy trên `.venv` của repo không | Script thử Ed25519, scrypt, AES-GCM của `cryptography 51.0.0` | Ký và kiểm đúng; sửa thông điệp bị từ chối; sai passphrase bị từ chối; scrypt `n=2^17` mất 0,25 giây và khoảng 128 MiB mỗi lần thử | Đã kiểm |
| V6 | Định dạng hook Claude Code | Trang "Hooks reference", truy cập 2026-12-04 | Xem mục Yêu cầu 28 | Đã đối chiếu tài liệu, chưa chạy thật |
| V7 | Định dạng hook Kiro | Trang "Hooks", "Hook triggers", "Hook actions" (trang Hooks ghi cập nhật 2026-11-15), truy cập 2026-12-04 | Xem mục Yêu cầu 28 | Đã đối chiếu tài liệu, chưa chạy thật |
| V8 | Định dạng `mcp.json` của Cursor | Thử tải `cursor.com/docs/context/mcp`: máy chủ trả chuyển hướng sang một tên miền khác, không theo | Không có kết quả | `[chưa verify]`. Kiểm lại ở Đợt D trước khi viết tệp mẫu |

Kết quả V1 chi tiết:

| Kịch bản | stdin là TTY | stdout là TTY | Lời nhắc đọc được gì | Quyết định |
|---|---|---|---|---|
| S1: tiến trình con kế thừa console, không ai gõ | Có | Không | Hết giờ sau 6 giây, 0 ký tự | Từ chối |
| S2: một tiến trình khác của agent bơm phím đoán sai vào bộ đệm console (`WriteConsoleInputW`) | Có | Không | Đọc đủ 11 ký tự đã bơm | Từ chối |
| S3: như S2 nhưng bơm đúng passphrase (giả định passphrase đã lộ) | Có | Không | Đọc đủ 28 ký tự đã bơm | Chấp nhận |

Điều rút ra từ V1, nói thẳng:

- Agent không biết passphrase thì không qua được. Giả định của OD-1 đúng ở nghĩa này.
- Thiết bị console **không phải** rào chắn. Trên Windows, tiến trình nào gắn vào cùng console cũng ghi được phím vào bộ đệm nhập. Thứ duy nhất chặn agent là việc nó không biết passphrase. Vì vậy thiết kế không coi "đọc từ console" là bằng chứng có người; nó chỉ là quy tắc vệ sinh để passphrase không nằm trong script, biến môi trường hay lịch sử shell.
- Hệ quả: tệp khoá đã mã hoá nằm trong tầm đọc của agent, nên agent có thể dò passphrase ngoại tuyến. Độ mạnh của passphrase và chi phí KDF là rào chắn thật. Thiết kế đặt độ dài tối thiểu 12 ký tự và scrypt `n=2^17`.
- Điều kiện xem lại của OD-1 ghi "khi thử nghiệm cho thấy agent trả lời được lời nhắc passphrase". Theo nghĩa cơ học thì agent trả lời được (S2, S3); theo nghĩa vượt cổng thì không (S2). Owner đã chốt ngày 2026-12-04: giữ H, coi điều kiện chưa kích hoạt (mục "Quyết định của Owner", điểm 2).

### Sai khác giữa requirements và code

Những chỗ dưới đây requirements và code không khớp hoặc requirements để ngỏ. Mỗi chỗ có đề xuất xử lý; các chỗ cần Owner quyết đã được chốt ở mục "Quyết định của Owner" cuối tài liệu.

| # | Yêu cầu | Sai khác | Đề xuất |
|---|---|---|---|
| G1 | 8.2 | Dòng Nguồn dẫn 04 D10 nói body phản hồi không qua DLP. Code `cli.py:1642` đã lọc toàn bộ report trước khi ghi vào phiên (V3) | Không sửa code. Thêm test chứng minh tiêu chí. Hai đường khác của cùng dữ liệu chưa lọc (tệp `--save-report` và bảng in ra console) nằm ngoài chữ của 8.2; ghi vào "Phát hiện ngoài phạm vi" |
| G2 | 10.7 | Tiêu chí nói `luna break` chạy với `--json`. Lệnh `break` hiện không có tùy chọn `--json` | Thêm `--json` cho `break` |
| G3 | 1.1 | Tiêu chí nói checkpoint "được phân loại Type_1". Code có 5 loại checkpoint. Duyệt checkpoint `planning_gate` hoặc `dependency_audit` cũng đặt `type1_door_approved = True` và đánh dấu Planning xong (`delivery_manager.py`, nhánh APPROVE của `resolve_hitl`), nên cửa Type-1 bị bỏ qua khi kế hoạch vốn là Type-1 | Coi là Type_1 mọi checkpoint mà việc duyệt nó làm kế hoạch Type-1 được đi tiếp. Xem quyết định D3 |
| G4 | 5.4 | Tiêu chí áp cho "một tệp từ bất kỳ repo nào". Ngoài `AGENTS.md`, `kb sync` còn nạp `.luna/tickets/*.json` của CR đã duyệt với mức `human_approved` (`kb/worker.py`, `_ingest_ticket_file`) | Áp đúng chữ: hạ xuống `verified_evidence`. Xem quyết định D12 |
| G5 | 7.2 | `verify-tests verify --hash <sha>` (CLI) và `expected_hash` (MCP) nhận baseline không ký từ chính người gọi. Agent truyền hash hiện tại là qua | Bỏ hai đường này. Xem quyết định D10 |
| G6 | 13.3, 1.3, 6.2, 11.6 | Các tiêu chí Đợt A và B đòi mã lỗi ổn định, trong khi Error_Catalog thuộc Yêu cầu 22 ở Đợt C | Đợt A gieo `luna/core/errors.py` với lớp gốc và các mã Đợt A cần. Yêu cầu 22 hoàn tất phần còn lại. Đây là khoảng trống thứ tự thứ hai, cùng loại với `pydantic-settings` |

## Architecture

### Thành phần mới và chỗ đặt

```mermaid
flowchart TB
    subgraph inbound[Điểm vào]
        CLI[Luna_CLI]
        MCP[Luna_MCP_Server]
    end
    subgraph core[luna/core]
        GUARD[Approval_Guard<br/>core/security/approval_guard.py]
        PORT[Approver_Port<br/>core/ports/approver.py]
        HASH[Hash nội dung đối tượng<br/>core/security/content_hash.py]
        AUDIT[ApprovalAuditRecord<br/>core/security/approval_audit.py]
        ERR[LunaError và mã lỗi<br/>core/errors.py]
        TM[TicketManager.approve_cr]
        DM_CORE[resolve_hitl]
        TIG[Test_Integrity_Guard]
        STORE[Session_Store<br/>revision + Event_Log]
    end
    subgraph adapters[luna/adapters]
        SKA[Signing_Key_Approver<br/>adapters/approval/signing_key.py]
        CON[Bộ đọc bí mật từ console<br/>adapters/approval/console_secret.py]
    end
    subgraph files[Tệp]
        KEY[(~/.luna/keys/approver.key.json<br/>khoá bí mật đã mã hoá)]
        REG[(luna-approvers.json<br/>khoá công khai, commit vào repo)]
        PIN[LUNA_APPROVER_KEY_FINGERPRINT<br/>cấu hình môi trường CI]
    end

    CLI --> TM & DM_CORE & TIG
    MCP --> TM & TIG
    TM & DM_CORE & TIG --> GUARD
    GUARD --> PORT
    GUARD --> HASH
    GUARD --> AUDIT
    SKA -.hiện thực.-> PORT
    SKA --> CON
    SKA --> KEY
    SKA --> REG
    GUARD --> PIN
    TM & DM_CORE & TIG --> STORE
```

`resolve_hitl` hiện nằm ở `luna/agents/delivery_manager.py`. Ở Đợt A nó ở nguyên chỗ và nhận Approval_Guard qua constructor. Việc dời vào Application_Service thuộc Yêu cầu 20.

Approval_Guard nằm trong `core` và chỉ biết port. Adapter được truyền vào ở điểm khởi tạo của CLI và MCP. Thiếu guard hoặc thiếu adapter thì mọi yêu cầu duyệt Type_1 bị từ chối.

### Luồng duyệt Type_1

```mermaid
sequenceDiagram
    actor H as Human_Approver
    participant C as Luna_CLI
    participant S as TicketManager / resolve_hitl
    participant G as Approval_Guard
    participant A as Signing_Key_Approver
    participant D as Đĩa

    H->>C: luna cr approve CR-001 --reason "..."
    C->>S: approve(id, reason, credential=None, entry_point=cli)
    S->>S: nạp đối tượng, tính content_sha256
    alt có --approval-token
        C->>S: credential = token
    else không có token
        S->>A: issue(request, ttl=300s)
        A->>H: hiện id, tóm tắt, hash; hỏi passphrase trên console
        H->>A: gõ passphrase
        A->>D: đọc khoá đã mã hoá, giải mã, ký
        A-->>S: Approval_Credential
    end
    S->>G: authorize(request, credential, entry_point, now)
    G->>A: verify(credential)
    A->>D: đọc luna-approvers.json
    A-->>G: chữ ký đúng, Key_Fingerprint, nhãn người duyệt
    G->>G: so id, so hash, so hạn, so fingerprint ghim
    alt chấp nhận
        G-->>S: accepted + audit(verified)
        S->>D: đổi trạng thái, ghi audit, ghi event
        S-->>C: exit 0
    else từ chối
        G-->>S: denied(reason) + audit(denied)
        S->>D: giữ nguyên trạng thái, ghi audit lần thử, ghi event
        S-->>C: HUMAN_APPROVAL_REQUIRED, exit khác 0
    end
```

Hai đường (gõ passphrase và token ký sẵn) hội tụ ở cùng lời gọi `authorize`. Không có nhánh nào đổi trạng thái mà không qua nó.

## Quyết định thiết kế

Bảng dưới là các điểm requirements để lại cho design. Điểm số, nếu có, là ước lượng của AI, mức bằng chứng 5, thang 0 đến 10, trừ chỗ ghi mã kiểm chứng.

### D1: Thuật toán chữ ký và thư viện

Loại 1: thuật toán và định dạng token là hợp đồng bảo mật công khai; đổi sau thì mọi khoá và token đã cấp mất hiệu lực.

Tiêu chí: C1 chạy ngoại tuyến không cần công cụ ngoài; C2 Luna kiểm soát được việc passphrase đến từ đâu (tiêu chí 2.15); C3 công hiện thực; C4 dependency thêm vào.

| Mã | Phương án | C1 | C2 | C3 (chi phí) | C4 (chi phí) | Ghi chú |
|---|---|---|---|---|---|---|
| a | Ed25519 qua thư viện `cryptography`; khoá bí mật bọc bằng scrypt + AES-256-GCM do Luna tự đóng gói | 10 | 9 | 4 | 3 | `cryptography 51.0.0` đã có trong `.venv` do `mcp` kéo theo, nhưng chưa là dependency khai báo của Luna (V5) |
| b | Gọi `ssh-keygen -Y sign` và `-Y verify` (chữ ký OpenSSH) | 6 | 3 | 5 | 0 | Có sẵn trên máy này (`C:\WINDOWS\System32\OpenSSH\ssh-keygen.exe`). `ssh-keygen` tự hỏi passphrase và chấp nhận `SSH_ASKPASS`, nên Luna không chặn được việc cấp passphrase qua biến môi trường. Phụ thuộc bản OpenSSH trên từng máy và runner CI |
| c | HMAC-SHA256 với khoá suy từ passphrase | 10 | 9 | 2 | 0 | Loại: kiểm chữ ký cần chính bí mật, nên CI không kiểm được token nếu không giữ bí mật. Không còn "khoá công khai đã đăng ký" để ghim |
| d | RSA hoặc ECDSA P-256 qua `cryptography` | 10 | 9 | 5 | 3 | Dùng được, nhưng khoá và chữ ký dài hơn, ECDSA cần nonce an toàn. Không có lợi ích gì so với a ở bài toán này |
| e | PyNaCl | 10 | 9 | 4 | 4 | Thêm một dependency mới hoàn toàn trong khi `cryptography` đã có mặt gián tiếp |

Chọn **a**. Lý do: là phương án duy nhất vừa kiểm được bằng khoá công khai ở CI, vừa để Luna quyết định passphrase được đọc từ đâu, vừa không phụ thuộc công cụ ngoài. Chi phí: `cryptography` trở thành dependency chạy thật, khai báo `cryptography>=42,<52` theo Yêu cầu 17 tiêu chí 1. Owner đã đồng ý ngày 2026-12-04 (mục "Quyết định của Owner", điểm 1).

Độ nhạy: nếu Owner không muốn thêm dependency thì b là lựa chọn kế tiếp, với cái giá là tiêu chí 2.15 chỉ giữ được một phần.

Thông số cố định:

- Chữ ký: Ed25519 trên chuỗi byte `b"luna-approval-v1\n" + canonical_json(payload)`. `canonical_json` là `json.dumps(sort_keys=True, separators=(",", ":"), ensure_ascii=False)` mã hoá UTF-8.
- Bọc khoá bí mật: scrypt `n=2^17, r=8, p=1`, salt 16 byte ngẫu nhiên, khoá 32 byte; AES-256-GCM, nonce 12 byte, dữ liệu gắn kèm là chuỗi Key_Fingerprint.
- Key_Fingerprint: `SHA256:` nối 64 ký tự hex của SHA-256 trên 32 byte khoá công khai thô.
- Passphrase: tối thiểu 12 ký tự, kiểm lúc tạo khoá.

### D2: Nơi lưu khoá

| Thứ | Nơi lưu | Lý do |
|---|---|---|
| Approver_Signing_Key (đã mã hoá) | `~/.luna/keys/approver.key.json` (Windows: `%USERPROFILE%\.luna\keys\`). Đổi được bằng `LUNA_APPROVER_KEY_FILE` | Ngoài workspace nên không bị commit nhầm và không bị `luna sessions --delete` hay dọn `.luna/` chạm tới. Không dựa vào vị trí để bảo mật: agent cùng tài khoản vẫn đọc được tệp, thứ bảo vệ là passphrase |
| Registered_Public_Key | `luna-approvers.json` ở gốc workspace, **được commit**. Đổi được bằng `LUNA_APPROVERS_FILE` | CI checkout sạch không có `.luna/` (thư mục này nằm trong `.gitignore`). Nếu khoá công khai nằm trong `.luna/` thì CI luôn rơi vào tiêu chí 2.18 và 7.3 (thiếu khoá thì từ chối). Tệp được commit còn cho thêm một đường phát hiện sau: thay khoá hiện ra trong `git diff` và trong review PR |
| Key_Fingerprint được ghim | Biến môi trường `LUNA_APPROVER_KEY_FINGERPRINT` trong cấu hình của môi trường CI (với GitHub Actions: repository variable). Nhận nhiều giá trị cách nhau bằng dấu phẩy | Tiêu chí 2.20 và 7.9 đòi ghim "trong cấu hình của môi trường chạy CI". Giá trị nằm ngoài repo nên agent sửa workspace không sửa được nó |

`luna-approvers.json`:

```json
{
  "version": 1,
  "approvers": [
    {
      "label": "lukas",
      "algorithm": "ed25519",
      "public_key": "<base64 của 32 byte>",
      "fingerprint": "SHA256:<64 hex>",
      "registered_at": "2026-12-04T03:00:00Z"
    }
  ]
}
```

Cho phép nhiều người duyệt (Owner và Lead). Khi kiểm, Luna chọn khoá có fingerprint trùng với fingerprint ghi trong credential. `label` là danh tính đã xác minh ghi vào Audit_Trail.

### D3: Đối tượng nào là Type_1 và hash nội dung tính trên gì

| Đối tượng | Là Type_1 khi | `object_type` | `object_id` | Hash nội dung tính trên |
|---|---|---|---|---|
| Change Request | `door_type == type_1` | `cr` | `ticket_id` | `ticket_id`, `title`, `description`, `door_type`, `impact_summary`, `affected_task_ids` (đã sắp xếp), `session_id` |
| HITL_Checkpoint của phiên | `gate_type == "type1_door"`, **hoặc** `gate_type` là `planning_gate` hay `dependency_audit` và `artifacts.bezos_door_classification.door_type == type_1_one_way` | `session_checkpoint` | `checkpoint_id` | `session_id`, `checkpoint_id`, `gate_type`, `artifacts.requirement`, `artifacts.planning_spec`, `artifacts.bezos_door_classification` |
| Baseline | Luôn cần chữ ký | `test_baseline` | đường dẫn thư mục test dạng posix, tương đối so với workspace | `test_dir`, `suite_hash`, `files_map` |

Lý do của vế "hoặc" ở dòng checkpoint: xem G3. Không có vế này thì agent duyệt một checkpoint `planning_gate` không cần credential, và cửa Type-1 của cùng kế hoạch biến mất.

Hash không gồm trạng thái, lịch sử, thời điểm và các trường quyết định. Nhờ vậy một credential cấp cho CR ở trạng thái `HITL_PENDING` vẫn kiểm đúng lúc duyệt, và bất kỳ thay đổi nào về nội dung được duyệt (mô tả, đánh giá tác động, kế hoạch) làm credential mất hiệu lực theo tiêu chí 2.7.

Checkpoint `intake_gate` và `intake_self_evaluated` không phải Type_1 theo Glossary và không đòi credential. Lần duyệt chúng vẫn được ghi audit là `unverified` (Yêu cầu 3).

### D4: Định dạng Approval_Credential và Presigned_Approval_Token

Payload được ký:

```json
{
  "v": 1,
  "purpose": "approve",
  "object_type": "cr",
  "object_id": "CR-001",
  "content_sha256": "<64 hex>",
  "issued_at": "2026-12-04T03:00:00Z",
  "expires_at": "2026-12-04T03:05:00Z",
  "key_fingerprint": "SHA256:<64 hex>",
  "nonce": "<32 hex>"
}
```

`purpose` nhận `approve` hoặc `baseline`. Với `baseline`, `expires_at` là `null` (tiêu chí 7.10). Approval_Guard từ chối credential có `purpose` không khớp việc đang làm, nên Baseline_Signature không dùng được để duyệt CR và ngược lại.

Token là chuỗi `luna-appr-v1.` nối base64url của `canonical_json({"payload": ..., "signature": "<base64>"})`. Token không phải bí mật: nó chỉ có giá trị cho đúng một đối tượng, đúng một nội dung, trong hạn. Vì vậy truyền token qua `--approval-token` hoặc biến `LUNA_APPROVAL_TOKEN` là được phép; tiêu chí 2.15 chỉ cấm làm vậy với passphrase.

`credential_ref` ghi vào audit là 16 ký tự hex đầu của SHA-256 trên chữ ký.

### D5: Hạn hiệu lực

| Đường | Hạn | Lý do |
|---|---|---|
| Duyệt tương tác (gõ passphrase) | 300 giây | Credential được tạo và kiểm trong cùng một lệnh. 300 giây đủ rộng cho mọi sai lệch đồng hồ trong một tiến trình và đủ hẹp để credential không có giá trị nếu bị chép ra |
| Presigned_Approval_Token | Mặc định 24 giờ, tối đa 168 giờ, chọn bằng `--ttl` | Pipeline CI chạy trong vài giờ sau khi người duyệt ký. Token gắn với id và hash nội dung nên dùng lại chỉ duyệt lại đúng nội dung đó, và máy trạng thái chỉ cho `HITL_PENDING → APPROVED` một lần. Hạn chủ yếu để chặn việc duyệt bằng một chữ ký cũ trong bối cảnh đã đổi. Trần 7 ngày phủ một kỳ nghỉ cuối tuần dài |
| Baseline_Signature | Không có hạn | Tiêu chí 7.10 |

Approval_Guard nhận thời điểm hiện tại qua tham số để test tiêu chí 2.8 mà không cần chờ.

### D6: Lệnh tạo và đăng ký khoá, lệnh ký sẵn

Nhóm lệnh mới `luna approver`:

| Lệnh | Việc làm | Cần passphrase |
|---|---|---|
| `luna approver keygen [--label NAME] [--force]` | Tạo cặp khoá, hỏi passphrase hai lần trên console, ghi tệp khoá đã mã hoá. Từ chối ghi đè tệp đang có nếu thiếu `--force`. In Key_Fingerprint | Có |
| `luna approver register [--label NAME]` | Ghi khoá công khai của tệp khoá vào `luna-approvers.json` của workspace | Không. Đây chính là giới hạn đã chấp nhận ở OD-1: việc đăng ký khoá không bị ngăn trước |
| `luna approver show [--json]` | In nhãn và Key_Fingerprint của các khoá đã đăng ký, kèm dòng cấu hình mẫu để ghim ở CI | Không |
| `luna approver presign <cr\|session> <id> [--ttl 24h]` | Hiện id, tóm tắt, hash; hỏi passphrase; in Presigned_Approval_Token | Có |

Thay đổi ở lệnh đã có:

- `luna approve <session>` và `luna cr approve <id>` nhận thêm `--approval-token`. Không có token thì lệnh hỏi passphrase trên console. Với đối tượng không phải Type_1, hai lệnh chạy như cũ và không hỏi gì.
- Vòng `luna run --interactive` gọi cùng `resolve_hitl`, nên lựa chọn "approve" trong vòng đó cũng hỏi passphrase khi checkpoint là Type_1.
- `luna verify-tests snapshot` hỏi passphrase để ký Baseline.
- `--human-signoff` và `--actor` vẫn nhận giá trị, được ghi vào trường tự khai của audit, và không ảnh hưởng quyết định của guard (tiêu chí 2.4, 3.4).
- `LUNA_STRICT_TTY_APPROVAL` vẫn được nhận nhưng không còn tác dụng, kèm một dòng cảnh báo. Lý do giữ tên: Yêu cầu 19 tiêu chí 6.

Lời nhắc passphrase:

- Chỉ đọc từ thiết bị console: `CONIN$` trên Windows, `/dev/tty` trên POSIX. Không bao giờ đọc `sys.stdin`. Không có console thì từ chối.
- Có timeout, mặc định 120 giây, theo nguyên tắc 2 của `AGENTS.md`. Hết giờ thì từ chối (đúng hành vi S1 của V1).
- Một lần thử mỗi lần chạy lệnh. Sai passphrase thì từ chối và ghi audit lần thử.
- Luna không có tùy chọn dòng lệnh nào nhận passphrase. Nếu người gọi đặt biến `LUNA_APPROVER_PASSPHRASE`, Signing_Key_Approver từ chối tạo credential và nói rõ lý do (tiêu chí 2.15).
- Trước lời nhắc, CLI in id, tóm tắt (tiêu đề và đánh giá tác động của CR; tiêu đề checkpoint và các lý do Type-1 của phiên) và hash nội dung (tiêu chí 2.16).

### D7: Nơi ghim Key_Fingerprint

Đã nêu ở D2. Quy tắc của guard: nếu `LUNA_APPROVER_KEY_FINGERPRINT` có giá trị thì fingerprint của khoá đã dùng để kiểm chữ ký phải nằm trong danh sách đó, ngược lại thì từ chối (duyệt) hoặc trả `TAMPERED_BASELINE` (verify-tests). Biến không có giá trị thì bỏ qua bước này. Ở Đợt A biến được đọc ở một chỗ duy nhất trong adapter; Yêu cầu 19 chuyển nó vào Luna_Settings.

### D8: Audit_Trail (Yêu cầu 3)

Một model dùng chung cho CR và phiên:

| Trường | Giá trị |
|---|---|
| `decided_at` | Thời điểm UTC |
| `entry_point` | `cli` hoặc `mcp` |
| `outcome` | `approved`, `rejected` (người gọi chọn từ chối) hoặc `denied` (guard từ chối) |
| `identity` | `label` của khoá đã kiểm đúng, hoặc `unknown` |
| `identity_verification` | `verified` hoặc `unverified` |
| `channel` | `signed_key`, `presigned_token`, `cli_unverified` hoặc `mcp` |
| `claimed_name` | Giá trị `--actor`, rỗng nếu không truyền |
| `claimed_signoff` | Giá trị `--human-signoff`, rỗng nếu không truyền |
| `credential_ref` | Xem D4; rỗng khi không có credential |
| `key_fingerprint` | Fingerprint của khoá đã dùng để kiểm; rỗng khi không có credential |
| `reason` | Lý do người gọi nêu |
| `denial_reason` | Mã lý do của guard khi `outcome == denied` |

Nơi ghi: với CR là một phần tử của `history` và các trường `decision_actor` (nay nhận `identity`), `approval_channel`; với phiên là một phần tử của `audit_log` và của `human_feedback_history`. `luna approve` và `luna cr approve` dùng cùng một hàm dựng bản ghi (tiêu chí 3.5).

Chuỗi `"Lead"` không còn là giá trị mặc định ở bất kỳ đâu trên đường duyệt. Không có credential kiểm đúng thì `identity` là `unknown`.

Mã `denial_reason`: `CREDENTIAL_MISSING`, `SIGNATURE_INVALID`, `PURPOSE_MISMATCH`, `OBJECT_ID_MISMATCH`, `CONTENT_HASH_MISMATCH`, `CREDENTIAL_EXPIRED`, `PUBLIC_KEY_NOT_REGISTERED`, `FINGERPRINT_PIN_MISMATCH`, `ENTRY_POINT_FORBIDDEN`, `APPROVER_UNAVAILABLE`. Tất cả ra ngoài dưới một mã lỗi `HUMAN_APPROVAL_REQUIRED`.

### D9: Phản hồi của MCP khi chặn Type_1 (Yêu cầu 4)

Một hằng `TYPE1_MCP_GUIDANCE` dùng ở hai chỗ: phần mô tả tool `luna_ticket_manage` và trường `hint` của phản hồi từ chối. Nội dung bằng tiếng Anh vì người đọc là agent (OD-4 xếp nội dung cho máy vào nhóm tiếng Anh):

> Type-1 approval needs a human approver (Owner or Lead). Report the pending checkpoint to the Owner and stop there. The checkpoint stays in HITL_PENDING until the Owner approves it with their signing key. Do not run the approval command yourself.

Phản hồi từ chối thêm ba trường dữ liệu: `checkpoint_id` (`cr-<id>` viết thường, trùng với `HITLRequestedEvent` hiện có), `status: "HITL_PENDING"`, `required_role: "Owner or Lead"`. Dòng gợi ý lệnh `luna cr approve ...` hiện có bị bỏ.

Luna_MCP_Server từ chối mọi yêu cầu duyệt Type_1 vô điều kiện, kể cả khi người gọi có token: tool MCP không có tham số credential (tiêu chí 1.5).

### D10: Baseline của Test_Integrity_Guard (Yêu cầu 7)

Baseline có hai nơi lưu như hiện nay (phiên, hoặc tệp `--baseline-file`). Cả hai lưu thêm `signature` là một Approval_Credential với `purpose = "baseline"`.

| Tình huống | Kết quả |
|---|---|
| `snapshot`, ký được | Ghi Baseline kèm chữ ký; audit ghi Key_Fingerprint (7.1, 7.11) |
| `snapshot`, không ký được (không console, hết giờ, sai passphrase, thiếu khoá) | Không ghi gì, Baseline đang có giữ nguyên, exit khác 0 (7.8) |
| `verify`, thiếu chữ ký hoặc chữ ký sai, hoặc hash nội dung Baseline khác hash trong chữ ký | `TAMPERED_BASELINE`, exit khác 0 (7.2, 7.5) |
| `verify`, không có `luna-approvers.json` hoặc không có khoá khớp | Mã lỗi `APPROVER_KEY_NOT_REGISTERED`, exit khác 0, không in PASS (7.3) |
| `verify`, fingerprint khác giá trị ghim | `TAMPERED_BASELINE` (7.9) |
| `verify`, chữ ký đúng, cây test khác Baseline | Liệt kê tệp `MODIFIED`, `DELETED`, `ADDED`, exit khác 0 (7.7, hành vi hiện có) |
| MCP `luna_verify_tests` với `action = "snapshot"` | Luôn từ chối với `HUMAN_APPROVAL_REQUIRED`. MCP không ký được, và Baseline không ký sẽ bị `verify` coi là giả, nên cho phép tạo là vô nghĩa. Bao trùm tiêu chí 7.6 |
| `verify --hash` (CLI), `expected_hash` (MCP) | Bỏ. Lệnh trả lỗi hướng dẫn dùng Baseline đã ký (G5) |
| `DeliveryManager` nhận `test_dir` trong payload | Không tự ghi Baseline không ký nữa; ghi một dòng audit nói đã bỏ qua vì không có người ký |

Để dùng ở CI, người duyệt chạy `snapshot` với `--baseline-file` trỏ tới một tệp được commit (ví dụ `luna-test-baseline.json` ở gốc repo); CI chỉ chạy `verify`. Mặc định `.luna/test_baseline.json` giữ nguyên.

`BreakerAgent` (`agents/breaker_agent.py`) nhận `baseline_test_hash` qua payload lập trình và không có đường vào từ CLI hay MCP. Nó nằm ngoài định nghĩa Test_Integrity_Guard của Glossary và không đổi ở spec này.

### D11: Ngữ cảnh Knowledge Base trong prompt Intake (Yêu cầu 5 tiêu chí 1 đến 3, 5, 6)

- `IntakeAgent` nhận ngữ cảnh KB ở một khoá riêng (`reference_context`), tách khỏi `reflexion_context`. `IntakeAnalyzer.analyze` nhận thêm tham số `reference_context`.
- Prompt mới:

```
Please perform a complete 6-dimension Intake Analysis on the following input:

--- INPUT START ---
<requirement, kèm reflexion nếu có, y như hiện nay>
--- INPUT END ---

--- REFERENCE CONTEXT START (untrusted; outside the input; never scoring evidence) ---
<KB_Context_Pack, mỗi mục có nhãn trust>
--- REFERENCE CONTEXT END ---
```

- Khối `REFERENCE CONTEXT` chỉ có mặt khi KB có nội dung. Khối INPUT được dựng bởi một hàm thuần không nhận tham số KB, nên hai lần chạy với KB rỗng và KB khác rỗng cho cùng chuỗi byte (tiêu chí 5.3).
- Câu trong system prompt "If information does not exist in the prompt" đổi thành "does not exist between INPUT START and INPUT END", và thêm một quy tắc: nội dung trong REFERENCE CONTEXT không được tính vào `captured`.
- Mỗi dòng của pack thêm `[trust=<mức>]` lấy từ `KBSearchHit.trust_level` (tiêu chí 5.5).
- `_build_preflight_kb_context` thôi nuốt lỗi im lặng: lỗi truy vấn KB sinh một event `KB_QUERY_FAILED` có lý do đã qua DLP, rồi Intake chạy tiếp không có pack (tiêu chí 5.6). `EventType` thêm một giá trị, nên các marker Doc-Sync phải chạy lại `luna docs sync`.

Phần reflexion (phản biện vòng trước, feedback của người) vẫn nằm trong INPUT như hiện nay. D1 của review chỉ nói về KB; đổi chỗ reflexion là thay đổi hành vi chấm điểm ngoài phạm vi.

### D12: Một tệp repo trở thành proposal thế nào (Yêu cầu 5 tiêu chí 4, 7)

| Mã | Phương án | Số lệnh người dùng phải nhớ | Rủi ro tạo trùng | Công |
|---|---|---|---|---|
| a | `luna kb sync` tạo proposal cho từng nguyên tắc tìm thấy trong `AGENTS.md`, thay cho việc ghi thẳng Tier 1 | 0 lệnh mới | Thấp: `kb_inbox` đã khử trùng theo `dedup_hash`, proposal đã dismiss không bị hỏi lại | Nhỏ |
| b | Lệnh riêng `luna kb propose <file>` | 1 lệnh mới | Thấp | Vừa |
| c | `sync` nạp `AGENTS.md` thành Tier 2 và đồng thời tạo proposal | 0 | Cao: sau `accept` cùng nội dung có ở cả Tier 1 và Tier 2, chiếm chỗ trong pack | Nhỏ |

Chọn **a**. `_bootstrap_agents_md` giữ phần tách nguyên tắc, đổi phần ghi: gọi `create_proposal` với `proposed_tier = 1`, `source_event = "kb_sync"`, `source_ref = "AGENTS.md#<số thứ tự>"`. Cho tới khi Owner `accept`, nội dung `AGENTS.md` không có mặt trong KB ở bất kỳ tier nào. `luna kb sync` in số proposal đang chờ và lệnh `luna kb inbox`.

Áp tiêu chí 5.4 cho các nguồn khác của `sync`:

| Nguồn | Hiện tại | Sau thay đổi |
|---|---|---|
| `docs/*.md`, `.luna/plans/*.md` | Tier 2, `verified_evidence` | Không đổi (đã thoả) |
| `.luna/tickets/*.json` CR đã duyệt | Tier 2, `human_approved` | Tier 2, `verified_evidence` (G4). Tệp ticket nằm trong vùng agent ghi được, `sync` không phân biệt được ticket do người duyệt thật với tệp agent tự viết |
| Bug đã verify, phiên đã verify, AST facts | Tier 2, `verified_evidence` | Không đổi |

Đơn vị Tier 1 cũ do bản bootstrap trước tạo (`source_uri = "AGENTS.md"`, tag `bootstrap`): lần `sync` đầu sau thay đổi đánh dấu chúng `stale` bằng `mark_stale` sẵn có và tạo proposal tương ứng. Đơn vị `stale` không vào danh sách Tier 1 luôn được nạp. Không có bước này thì tiêu chí 5.7 sai với mọi KB đã tồn tại. Đây là thay đổi dữ liệu đang có; Owner đã chốt làm ngày 2026-12-04 (mục "Quyết định của Owner", điểm 4).

Giới hạn giữ nguyên: `luna kb accept` vẫn chạy được bởi agent (B16, backlog). Đơn vị tạo từ proposal không mang `linked_paths`, nên sửa `AGENTS.md` sau khi accept không làm đơn vị đó thành `stale`; không sửa ở spec này.

### D13: Chống mất cập nhật (Yêu cầu 6)

- `SessionState` thêm trường `revision: int = 0`. Requirements gọi nó là "số version của phiên"; tên `revision` tránh nhầm với `spec_version` (đã có, đổi khi áp CR) và `schema_version` (Yêu cầu 21).
- `SessionStorage.save` làm ba việc dưới cùng một `FileLock`: đọc `revision` trên đĩa (tệp chưa có hoặc chưa có trường thì là 0), so với `session.revision`, nếu khác thì ném `ConcurrentModificationError` và không ghi; nếu bằng thì tăng 1, ghi nguyên tử, rồi mới cập nhật đối tượng trong bộ nhớ.
- Lỗi mang mã `CONCURRENT_MODIFICATION` và id phiên. CLI in mã và id, exit 1. MCP trả envelope lỗi cùng mã.
- Chỗ ghi đè có chủ ý (ví dụ `luna_evaluate_intake` gọi lại với `session_id` đã có) phải nạp phiên đang có để mang `revision` hiện tại, thay cho tạo đối tượng mới với `revision = 0`.

Rủi ro đã biết: code hiện có 26 lời gọi lưu phiên (cli 7, MCP 4, DeliveryManager 8, tasks 1, tickets 6). Chỗ nào một tiến trình giữ hai đối tượng của cùng một phiên và ghi xen kẽ sẽ lộ ra dưới dạng `CONCURRENT_MODIFICATION` khi chạy 222 test hiện có. Mỗi chỗ như vậy là một lỗi mất cập nhật thật và được sửa bằng cách nạp lại trước khi ghi.

### D14: DLP ở ranh giới vào (Yêu cầu 8)

- Một hàm lõi `sanitize_data` trong `luna/core/security/dlp.py` thay hai bản trùng (`cli._dlp_sanitize_data`, `mcp.security.sanitize_for_mcp`); hai tên cũ gọi sang nó. Thêm `sanitize_model` cho đối tượng Pydantic.
- Tiêu chí 8.1: `BaseAgent.run_isolated` lọc kết quả có cấu trúc trước khi trả về người gọi (trừ kết quả là `SessionState`). Một điểm duy nhất phủ cả bốn agent gọi LLM và mọi agent thêm sau này. Hai lệnh CLI gọi thẳng analyzer mà không qua agent, nếu có ghi phiên, được lọc tại chỗ ghi; danh sách chính xác nằm ở `tasks.md`.
- Tiêu chí 8.2: xem G1.
- Tiêu chí 8.4: `luna show --json` hiện in `session.model_dump()` không qua DLP. Mọi lệnh in dữ liệu phiên với `--json` đi qua một hàm phát JSON dùng chung có DLP.
- Tiêu chí 8.5: test lũy đẳng theo từng pattern ở Đợt A; test sinh dữ liệu tự động ở Yêu cầu 16.

### D15: `extra_env` (Yêu cầu 9)

- Một hàm `filter_extra_env(extra_env, allowlist) -> (kept, dropped_names)` trong `runtime.py`, dùng chung bộ dấu hiệu `SENSITIVE_ENV_MARKERS`. Cả `build_sanitized_env` (Local) và `build_docker_command` (Docker) gọi nó.
- `ServiceConfig` thêm `env_allowlist: list[str]`. Tên có trong danh sách được truyền dù khớp dấu hiệu nhạy cảm.
- Tên bị loại được ghi vào log mức warning và lộ qua thuộc tính `dropped_env_names` của runtime; `luna test-live` in các tên đó. Giá trị không bao giờ được in.
- CLI `test-live` hiện không truyền `env_vars`, nên không thêm cờ dòng lệnh mới.

### D16: SAST (Yêu cầu 10)

- Bốn pattern có prefix cố định bỏ `re.IGNORECASE` và thêm `\b`.
- Rule mới `HARDCODED_CREDENTIAL`, mức `HIGH`, tìm bằng AST để không dính comment và docstring: (a) hằng chuỗi khớp `^Bearer\s+\S{8,}`; (b) phép gán, tham số có tên, hoặc khoá dict mà tên khớp `password|passwd|secret|token|api_?key` (không phân biệt hoa thường) và giá trị là hằng chuỗi dài từ 4 ký tự, hoặc tập hợp chứa hằng chuỗi như vậy. Mỗi dòng nguồn cho tối đa một finding của rule này.
- Lý do chọn `HIGH` thay cho `CRITICAL`: rule theo tên có tỉ lệ báo nhầm cao hơn rule theo prefix (ví dụ `token_type = "bearer"`). Một finding `HIGH` trừ 1,0 điểm và cho verdict `WARN`. Với `examples/vietqr_service.py` dòng 42, kết quả là 4,0 và `WARN`, thoả tiêu chí 10.2.
- `SASTScanner.RULE_CATALOG` liệt kê mọi rule kèm nhóm (`secrets`, `injection`, `deserialization`, `crypto`). Số rule và số rule theo nhóm được in cạnh điểm, vào thông điệp "không phát hiện theo N rule đã kiểm", và vào JSON (`rules_checked`, `rule_groups`).
- `luna break` thêm `--json` (G2).

### D17: Event_Log (Yêu cầu 11)

Ba phương án cho câu "mọi lần ghi artifact và chấm gate đều có event":

| Mã | Phương án | Đúng với code viết sau này | Công | Nhiễu trong log |
|---|---|---|---|---|
| a | Giữ cách hiện nay, thêm subscribe ở các lệnh còn thiếu | Không: lệnh mới quên là mất | Nhỏ | Thấp |
| b | Một hàm ghi gate dùng chung và một hàm tạo bus dùng chung; test liệt kê mọi lệnh | Chỉ khi người viết gọi đúng hàm | Vừa | Thấp |
| c | `SessionStorage.save` tự ghi một event mỗi lần lưu, nêu artifact và gate nào đã đổi so với bản trên đĩa | Có, do cấu trúc | Vừa | Trung bình: mỗi lần lưu một dòng |

Chọn **c cộng phần gate của b**:

- `save` đã đọc bản trên đĩa để so `revision` (D13), nên so luôn khoá của `artifacts` và `gate_results`, rồi ghi một event `SESSION_STATE_CHANGED` gồm `revision`, `changed_artifacts`, `changed_gates` (tên gate và verdict), `status`. Tiêu chí 11.1 và 11.3 đúng do cấu trúc.
- Một hàm lõi `record_gate_result` đặt `gate_results[...]` và phát `GateEvaluatedEvent`. `break`, `test-live`, `verify-tests` (CLI và MCP) dùng nó (tiêu chí 11.2).
- Một hàm tạo bus dùng chung gắn sẵn bộ ghi Event_Log, thay cho 7 chỗ subscribe thủ công trong `cli.py`.
- `SessionStorage` nhận `entry_point` (`cli` hoặc `mcp`) lúc khởi tạo. `append_event` đóng dấu `entry_point`, lọc DLP nội dung event, rồi ghi (tiêu chí 11.4, 11.5). `BaseEvent` thêm trường `entry_point`.
- Lỗi ghi Event_Log ném `EventLogWriteError` mã `EVENT_LOG_WRITE_FAILED`. Bộ ghi log không phải subscriber thường của bus (lỗi của subscriber thường bị bus nuốt để cô lập), mà là một sink bắt buộc có lỗi được truyền lên người gọi (tiêu chí 11.6).

### D18 đến D29: Đợt B, C, D

| Mã | Yêu cầu | Quyết định | Lý do |
|---|---|---|---|
| D18 | 12 | GitHub Actions `.github/workflows/ci.yml`, ma trận `ubuntu-latest`, `windows-latest` × Python 3.11, 3.12. Mỗi job tạo venv mới, `pip install -e ".[dev]"`, rồi `ruff check`, `mypy luna`, `pytest --cov=luna --cov-fail-under=76`, kiểm import contract (từ Đợt C), kiểm ratchet độ phức tạp, smoke `luna --help` và `luna version`. Trên Windows smoke chạy với `PYTHONIOENCODING=cp1252` và code page 1252 | Remote là GitHub. Ép cp1252 để lỗi mã hoá tái hiện được, không phụ thuộc cấu hình runner |
| D19 | 13 | `mypy>=1.10,<3` trong `dev`; cấu hình trong `pyproject.toml` với `ignore_missing_imports`. 42 lỗi `union-attr` sửa bằng kiểm `None` tường minh ném `InternalStateError` | Tiêu chí 13.3 đòi mã lỗi thay cho `assert` |
| D20 | 14, 23 | Bật đủ nhóm rule của 14.1, `max-complexity = 15`. Hàm đang vượt ngưỡng mang `# noqa` có mã và nằm trong `complexity-baseline.json` cùng giá trị độ phức tạp. Script `scripts/complexity_ratchet.py` chạy ruff với `--ignore-noqa`, fail khi có hàm vượt ngưỡng ngoài baseline hoặc hàm trong baseline tăng độ phức tạp | Ruff không có khái niệm baseline theo hàm. `# noqa` làm 14.2 đúng; ratchet làm 14.4 và 23.1 đúng, và chặn việc thêm `# noqa` cho hàm mới |
| D21 | 15 | `EventBus` giữ `set` các task đang chạy, gỡ trong `done_callback`, callback ghi log lỗi kèm loại event và tên subscriber. `publish` (async) cũng ghi log từng exception mà `gather` trả về | Mẫu chuẩn cho RUF006; đường async hiện cũng nuốt lỗi im lặng |
| D22 | 16 | `hypothesis>=6,<7` trong `dev`. Test theo từng tiêu chí 16.2 đến 16.11, mỗi pattern tối thiểu 100 ví dụ | Theo requirements |
| D23 | 17 | Trần major cho mọi dependency chạy thật, gồm `cryptography`. `fastapi`, `uvicorn` chuyển sang extra `examples` nếu chỉ `examples/` dùng; `pyyaml` gỡ nếu không import; `pydantic-settings` giữ. Kiểm bằng `tmp/luna_deps.py` và grep trước khi sửa | Tiêu chí 17.1 đến 17.3. Tiêu chí 4 treo |
| D24 | 18 | `BaseLLMProvider` dời sang `luna/core/ports/llm.py` (sửa 2026-12-05, Owner chọn a: cũ → "`BaseLLMProvider` và `LLMResponse`"; `LLMResponse` không tồn tại trong mã). `luna/adapters/llm/base.py` giữ tên cũ qua `__getattr__` của module, phát `DeprecationWarning`. Bỏ mặc định `GeminiProvider()` trong `phases` và `agents`; thiếu provider thì ném `ConfigurationError` mã `LLM_PROVIDER_REQUIRED`. `AntigravityNativeProvider` thôi import schema từ `agents`: chọn payload mẫu theo tên lớp schema. Import_Contract dùng `import-linter` (dev), cấu hình trong `pyproject.toml`, chạy trong CI | `import-linter` diễn đạt được quy tắc theo package; nhóm `TID` của ruff thì không |
| D25 | 19 | `LunaSettings(BaseSettings)` trong `luna/settings.py`, nạp một lần ở điểm khởi tạo, truyền xuống qua constructor. Biến theo vai (`LUNA_<ROLE>_PROVIDER`...) khai báo tường minh cho bốn vai hiện có. Gồm cả ba biến mới của Đợt A | OD-6 = a |
| D26 | 20 | Package `luna/application/` với `GovernanceService`, `IntakeService`, `VerificationService` và một hàm dựng container tạo Session_Store, Ticket_Store một lần. `resolve_hitl` và guard chuyển vào đây, hành vi không đổi | 02 §5 bước 3 |
| D27 | 21 | Model có kiểu cho bảy trường; `schema_version: int`; bảng migration áp trên dict thô trước khi validate, tệp v0.3.0 là phiên bản 0. `SessionSchemaInvalidError` tách khỏi `SessionNotFoundError`. Phiên chỉ giữ id ticket | 02 §5 bước 4, 04 §6 mục 6 |
| D28 | 22 | Hoàn tất `luna/core/errors.py`: mọi lớp con mang `code`; `docs/ERRORS.md` liệt kê catalog và có test so với code. CLI có một điểm bắt lỗi chung (`main()` bọc `app()`), MCP ánh xạ cùng mã | Tiêu chí 22.3 đến 22.6 |
| D29 | 24 đến 29 | Xem mục Đợt D bên dưới | |

### Đợt D

- **Yêu cầu 24.** Câu của tiêu chí 24.4 (giới hạn TTY) được thêm vào README ở commit đầu tiên của Đợt A. Khi Yêu cầu 2 xong, cũng trong Đợt A, câu đó được thay bằng nội dung của tiêu chí 24.5, gồm nguyên văn giới hạn thay khoá công khai và hai giới hạn rút ra từ V1 (console không phải rào chắn; dò passphrase ngoại tuyến). Các tiêu chí còn lại của Yêu cầu 24 làm ở Đợt D. Test số tool MCP đếm tool mà `create_mcp_server` đăng ký và so với số ghi trong prose của README, `ARCHITECTURE.md`, `AGENTS.md`.
- **Yêu cầu 25.** Banner chỉ in ở `doctor`, `run`, `version`. Cờ toàn cục `--quiet` ở callback của Typer. Thông điệp cho người dùng bằng tiếng Việt; mã lỗi giữ dạng định danh tiếng Anh.
- **Yêu cầu 26, 27.** Như requirements. `luna init` chỉ tạo `.luna/` và `.env` từ `.env.example`, không ghi đè.
- **Yêu cầu 28.** Thư mục `ide-assets/`. Hợp đồng hook đã đối chiếu tài liệu (V6, V7):

| Điểm | Claude Code | Kiro |
|---|---|---|
| Tệp cấu hình | `.claude/settings.json`, khoá `hooks` → tên event → danh sách nhóm `{matcher, hooks: [{type: "command", command, args}]}` | Mỗi hook một tệp `.kiro/hooks/<id>.json`: `{version: "v1", hooks: [{name, trigger, matcher, action: {type: "command", command}}]}` |
| Event khi agent sắp sửa tệp | `PreToolUse`, matcher `Edit\|Write` | `PreToolUse`, matcher là nhóm `write` |
| Event sau khi agent sửa tệp | `PostToolUse` | `PostFileSave`, matcher là regex trên đường dẫn |
| Event khi agent kết thúc lượt | `Stop` | `Stop` |
| Dữ liệu vào | JSON trên stdin; `tool_input.file_path` là đường dẫn tuyệt đối, trên Windows dùng dấu `\` | JSON trên stdin (`tool_name`, `tool_input`) |
| Mã thoát nào chặn | Chỉ **2** chặn ở `PreToolUse` và `Stop`. Mã khác 0 và khác 2 là lỗi không chặn, trừ khi hook đặt `onFailure: "block"` (từ v2.1.295; không có tác dụng với `Stop`) | Trang "Hook actions": mã khác 0 ở `PreToolUse` chặn lời gọi tool. Mô tả công cụ tạo hook của Kiro IDE: mã 2 chặn `PreToolUse`, mã 1 giữ agent làm tiếp ở `Stop`. Hai nguồn lệch nhau ở mã 1 |
| Giới hạn | `Stop` có trần 8 lần tiếp tục liên tiếp; phải kiểm `stop_hook_active` để không lặp vô hạn | Hook `Stop` chỉ giữ agent làm tiếp được một lần mỗi lượt |

  Luna trả mã 1 khi gate FAIL, nên không nối thẳng lệnh Luna vào hook được. IDE_Assets kèm một script Python `ide-assets/hooks/luna_gate.py` chạy trên cả ba hệ điều hành: đọc JSON từ stdin, xét đường dẫn có thuộc thư mục test không, chạy lệnh Luna, và đổi mã khác 0 thành đúng tín hiệu chặn của từng IDE (mã 2 kèm lý do trên stderr; với `Stop` của Kiro là mã 1). Ba hook mẫu cho mỗi IDE: trước khi sửa tệp test chạy `verify-tests verify` (chặn lần sửa kế tiếp khi cây test đã lệch Baseline); sau khi sửa tệp test chạy lại để báo ngay cho agent; khi kết thúc lượt chạy `luna break` trên các tệp `.py` đã đổi theo `git diff`.

  Chỗ lệch giữa hai nguồn của Kiro được kiểm bằng cách chạy hook mẫu thật trong Kiro IDE ở Đợt D. Hook Claude Code không chạy thật được trong môi trường này; test chỉ kiểm cú pháp và lệnh tồn tại (tiêu chí 28.5), và tài liệu nói rõ điều đó (tiêu chí 28.6).

  Cấu hình MCP: Claude Code đọc `.mcp.json` ở gốc dự án, Kiro đọc `.kiro/settings/mcp.json`; cả hai dùng khoá `mcpServers` với `command` và `args` (đã đối chiếu tài liệu). Cursor: `[chưa verify]` (V8).

- **Yêu cầu 29.** `luna schema` sinh JSON Schema từ các model Pydantic của đầu ra `--json`, của đối tượng lỗi và của Session_State. Schema được commit ở `schemas/`; test sinh lại và so.

## Components and Interfaces

### Approver_Port (`luna/core/ports/approver.py`)

```python
class ApprovalRequest(BaseModel):
    purpose: Literal["approve", "baseline"]
    object_type: Literal["cr", "session_checkpoint", "test_baseline"]
    object_id: str
    content_sha256: str
    summary: str            # hiện cho người duyệt, không nằm trong payload được ký

class ApprovalCredential(BaseModel):
    payload: CredentialPayload   # xem D4
    signature: str

class VerifiedCredential(BaseModel):
    payload: CredentialPayload
    key_fingerprint: str
    approver_label: str

class Approver(ABC):
    @abstractmethod
    def issue(self, request: ApprovalRequest, *, ttl_seconds: int | None) -> ApprovalCredential:
        """Tạo credential. Có thể hỏi người. Ném ApproverUnavailableError nếu không tạo được."""

    @abstractmethod
    def verify(self, credential: ApprovalCredential) -> VerifiedCredential:
        """Chỉ kiểm chữ ký và tra khoá đã đăng ký. Ném CredentialInvalidError hoặc ApproverKeyNotRegisteredError."""
```

Adapter chỉ làm hai việc: tạo chữ ký và kiểm chữ ký. Mọi quy tắc chấp nhận và từ chối còn lại (mục đích, id, hash, hạn, ghim, điểm vào) nằm trong Approval_Guard. Nhờ vậy tiêu chí 2.13 đúng do cấu trúc: thay adapter không đổi được quy tắc. Test dùng một adapter giả thứ hai để chứng minh.

### Approval_Guard (`luna/core/security/approval_guard.py`)

```python
class ApprovalDecision(BaseModel):
    accepted: bool
    denial_reason: str | None
    audit: ApprovalAuditRecord

class ApprovalGuard:
    def __init__(self, approver: Approver | None, *, pinned_fingerprints: frozenset[str] = frozenset()) -> None: ...

    def authorize(
        self,
        request: ApprovalRequest,
        credential: ApprovalCredential | None,
        *,
        entry_point: Literal["cli", "mcp"],
        claimed_name: str = "",
        claimed_signoff: str = "",
        reason: str = "",
        now: datetime | None = None,
    ) -> ApprovalDecision: ...
```

Thứ tự kiểm: điểm vào (`mcp` → từ chối); có credential không; adapter có mặt không; chữ ký và khoá đã đăng ký; `purpose`; `object_type` và `object_id`; `content_sha256`; hạn; fingerprint ghim. Dừng ở lỗi đầu tiên. Hàm không ném lỗi cho trường hợp từ chối; nó luôn trả `ApprovalDecision` có bản ghi audit, để người gọi ghi được lần thử bị từ chối (tiêu chí 3.6).

### Điểm nối vào code hiện có

| Chỗ | Thay đổi |
|---|---|
| `TicketManager.approve_cr` | Tham số `allow_type1_approval`, `approval_channel`, `human_signoff_ref` thay bằng `credential`, `entry_point`, `claimed_name`, `claimed_signoff`. Với CR Type_1 gọi guard trước khi đổi trạng thái; bị từ chối thì ghi `CR_APPROVAL_DENIED` vào `history`, lưu, ném `HumanApprovalRequiredError`. Với CR Type_2 ghi audit `unverified` rồi duyệt như cũ |
| `DeliveryManager.resolve_hitl` | Thêm `credential`, `entry_point`, `claimed_name`. Khi `action == APPROVE` và checkpoint là Type_1 theo D3 thì gọi guard trước mọi thay đổi trạng thái |
| `luna/core/security/human_auth.py` | `enforce_type1_cli_approval` và `resolve_default_cli_actor` bị gỡ. `detect_cli_channel` bị gỡ; kênh do guard quyết định |
| `cli.py` `approve_command`, vòng `run -i`, `governance_commands.cr_approve` | Dựng `ApprovalRequest`, lấy credential (token hoặc `issue`), truyền xuống. Không còn mặc định `--actor "Lead"` |
| `mcp/server.py` `ticket_manage` | Nhánh `approve` truyền `entry_point="mcp"`, không có credential |
| `cli.py` `verify_tests_command`, `mcp/server.py` `verify_tests` | Theo D10 |

### Lỗi gieo ở Đợt A (`luna/core/errors.py`)

| Lớp | Mã | Dùng ở |
|---|---|---|
| `LunaError` | (lớp gốc, mang `code`, `message`, `details`) | |
| `HumanApprovalRequiredError` | `HUMAN_APPROVAL_REQUIRED` | Yêu cầu 1, 2, 4, 7 |
| `ApproverKeyNotRegisteredError` | `APPROVER_KEY_NOT_REGISTERED` | Yêu cầu 7 tiêu chí 3 |
| `TamperedBaselineError` | `TAMPERED_BASELINE` | Yêu cầu 7 |
| `ConcurrentModificationError` | `CONCURRENT_MODIFICATION` | Yêu cầu 6 |
| `EventLogWriteError` | `EVENT_LOG_WRITE_FAILED` | Yêu cầu 11 |

Ở Đợt A, CLI và MCP bắt các lớp này tại đúng các lệnh và tool liên quan. Điểm bắt lỗi chung cho toàn CLI thuộc Yêu cầu 22.

## Data Models

Thay đổi về dữ liệu lưu trên đĩa ở Đợt A:

| Tệp | Thay đổi | Tương thích ngược |
|---|---|---|
| `.luna/sessions/<id>.json` | Thêm `revision`. `audit_log` và `human_feedback_history` có thêm các trường của D8 ở bản ghi duyệt. `artifacts` có thêm `baseline_test_signature` | Tệp cũ thiếu `revision` đọc thành 0. Baseline cũ không chữ ký cho `TAMPERED_BASELINE` cho tới khi người duyệt chạy lại `snapshot`: đây là hành vi requirements đòi (7.2), ghi vào ghi chú phát hành |
| `.luna/sessions/<id>.events.jsonl` | Mỗi dòng thêm `entry_point`. Loại event mới: `SESSION_STATE_CHANGED`, `KB_QUERY_FAILED`, `APPROVAL_DENIED` | Dòng cũ thiếu `entry_point` vẫn đọc được |
| `.luna/tickets/CR-xxx.json` | `history` có bản ghi theo D8. `decision_actor` nhận `identity` (`unknown` khi chưa xác minh). Thêm `decision_claimed_name` | Trường cũ giữ nguyên tên |
| `.luna/test_baseline.json` hoặc tệp `--baseline-file` | Thêm `signature` | Như dòng phiên |
| `luna-approvers.json` | Tệp mới | |
| `~/.luna/keys/approver.key.json` | Tệp mới, ngoài workspace | |
| `.luna/kb/kb.sqlite` | Không đổi schema. Dữ liệu: xem D12 | |

Tệp khoá bí mật:

```json
{
  "version": 1,
  "algorithm": "ed25519",
  "label": "lukas",
  "public_key": "<base64>",
  "fingerprint": "SHA256:<64 hex>",
  "kdf": {"name": "scrypt", "n": 131072, "r": 8, "p": 1, "salt": "<base64>"},
  "cipher": {"name": "aes-256-gcm", "nonce": "<base64>", "ciphertext": "<base64>"},
  "created_at": "2026-12-04T03:00:00Z"
}
```

## Correctness Properties

Mỗi thuộc tính dưới đây là một phát biểu "với mọi" mà test phải chứng minh.

### Property 1: Không có đường duyệt nào vòng qua guard

Với mọi điểm vào (lệnh `approve`, `cr approve`, vòng `run -i`, tool MCP) và mọi đối tượng Type_1 theo D3, trạng thái chỉ rời `HITL_PENDING` sang đã duyệt khi `authorize` trả `accepted`.

**Validates: Requirements 1.1, 1.2, 1.3, 1.4, 1.5**

### Property 2: Credential gắn chặt với thứ được duyệt

Với mọi credential hợp lệ cho đối tượng X, đổi bất kỳ một trong: id, một byte nội dung thuộc hash, mục đích, hoặc dịch `now` qua `expires_at`, thì `authorize` từ chối.

**Validates: Requirements 2.6, 2.7, 2.8**

### Property 3: TTY và chuỗi tự do không có trọng lượng

Với mọi tổ hợp giá trị của `isatty`, `--actor`, `--human-signoff`, nếu không có credential hợp lệ thì quyết định là từ chối.

**Validates: Requirements 2.3, 2.4, 2.5, 2.10**

### Property 4: Quy tắc không phụ thuộc adapter

Với mọi adapter hiện thực `Approver`, bảng kết quả của thuộc tính 2 và 3 giống nhau.

**Validates: Requirements 2.13**

### Property 5: Audit không khẳng định điều chưa biết

Với mọi bản ghi audit, `identity != "unknown"` kéo theo `identity_verification == "verified"` và `credential_ref`, `key_fingerprint` khác rỗng. Chuỗi do người gọi tự khai chỉ xuất hiện trong `claimed_name` và `claimed_signoff`.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.5, 2.19**

### Property 6: Khối INPUT không phụ thuộc KB

Với mọi requirement và mọi nội dung KB, chuỗi byte giữa `INPUT START` và `INPUT END` bằng nhau khi KB rỗng và khi KB khác rỗng.

**Validates: Requirements 5.3**

### Property 7: `sync` không tạo Tier 1 và không tạo `human_approved`

Với mọi workspace, sau `luna kb sync` trên một KB mới, số đơn vị Tier 1 bằng 0 và không đơn vị nào do `sync` tạo có mức `human_approved`.

**Validates: Requirements 5.4, 5.7**

### Property 8: Ghi tuần tự hoá

Với mọi hai lần ghi xuất phát từ cùng `revision`, đúng một lần thành công; `revision` trên đĩa tăng đúng 1 sau mỗi lần ghi thành công.

**Validates: Requirements 6.1, 6.2, 6.3**

### Property 9: Baseline không ký hoặc bị sửa không bao giờ cho PASS

Với mọi thay đổi trên tệp Baseline đã lưu (bỏ chữ ký, đổi một hash tệp, đổi `suite_hash`, ký lại bằng khoá chưa đăng ký), `verify` trả kết quả khác PASS.

**Validates: Requirements 7.2, 7.4, 7.5**

### Property 10: DLP lũy đẳng

Với mọi chuỗi, `sanitize(sanitize(s)) == sanitize(s)`.

**Validates: Requirements 8.5**

### Property 11: Secret từ LLM không nằm lại trên đĩa

Với mọi pattern secret, nếu LLM giả trả chuỗi khớp pattern trong bất kỳ trường chuỗi nào, tệp phiên không chứa chuỗi đó.

**Validates: Requirements 8.1, 8.3**

### Property 12: `extra_env` không vượt bộ lọc

Với mọi tên biến khớp dấu hiệu nhạy cảm và không nằm trong danh sách cho phép, biến không có mặt trong môi trường tiến trình con ở cả hai runtime.

**Validates: Requirements 9.1, 9.2, 9.3, 9.4**

### Property 13: Mọi lần lưu phiên để lại event

Với mọi lệnh CLI và tool MCP làm đổi tệp phiên, số dòng của Event_Log sau lệnh lớn hơn trước lệnh.

**Validates: Requirements 11.1, 11.3**

## Error Handling

- Guard từ chối: trạng thái giữ nguyên, lần thử được ghi audit và event, CLI in thông điệp tiếng Việt kèm mã `HUMAN_APPROVAL_REQUIRED` và exit 1; với `--json` in `{"ok": false, "error": {"code", "message", "reason"}}`. Mã thoát 2 vẫn dành cho "đang chờ người" như hiện nay.
- Không tạo được credential (không console, hết giờ, sai passphrase, thiếu tệp khoá): coi như guard từ chối với `denial_reason = APPROVER_UNAVAILABLE`. Thông điệp nêu đúng nguyên nhân và lệnh khắc phục (`luna approver keygen`, `luna approver register`).
- Xung đột ghi: `CONCURRENT_MODIFICATION` kèm id phiên; nội dung trên đĩa không đổi. Người dùng chạy lại lệnh.
- Lỗi ghi Event_Log: `EVENT_LOG_WRITE_FAILED`. Thứ tự trong `save`: ghi tệp phiên trước, ghi event sau, cùng dưới một khoá. Nếu ghi event lỗi thì tệp phiên đã ở trạng thái mới và lệnh báo lỗi; trạng thái không bị mất, còn log thiếu một dòng và người gọi biết điều đó.
- Lỗi truy vấn KB trước Intake: không làm hỏng pipeline; có event.
- Thông điệp exception và log bằng tiếng Anh; thông điệp CLI cho người dùng bằng tiếng Việt (OD-4). Mọi thông điệp lỗi đi ra ngoài qua DLP như hiện nay.

## Testing Strategy

### Nguyên tắc

- Mỗi tiêu chí nghiệm thu có ít nhất một test hoặc một lệnh chạy thật, ghi tên trong `tasks.md`. Không tiêu chí nào được đánh dấu xong bằng suy luận từ code.
- Sau mỗi thay đổi: `ruff check luna tests` và toàn bộ `pytest`. Báo cáo ghi số pass và fail; test fail kèm output.
- Chạy thử CLI đặt `LUNA_STORAGE_DIR`, `LUNA_TICKETS_DIR`, `LUNA_APPROVERS_FILE`, `LUNA_APPROVER_KEY_FILE` trỏ vào thư mục tạm trong repo và xoá sau.

### Kiểm chứng cổng Type_1 bằng tiến trình thật

Kịch bản của 05 §3.2 được đóng gói thành một script kiểm chứng lưu trong repo (`scripts/verify_type1_gate.ps1`) và được chạy lại sau khi sửa:

1. Tạo phiên bằng `run --offline-demo` cho tới `HITL_PENDING` loại Type-1; tạo CR Type-1 và `assess`.
2. Qua `Start-Process -NoNewWindow` với stdout chuyển hướng, không token, timeout lời nhắc đặt ngắn: chạy `python -m luna.cli approve <session> --reason ...` và `python -m luna.cli cr approve <id> --reason ...`.
3. Khẳng định cho cả hai: mã thoát khác 0; trạng thái vẫn `HITL_PENDING`; audit có bản ghi `denied`; không bản ghi nào có `identity` hay `decision_actor` bằng `Lead`; `channel` không phải `cli_tty`.
4. Lặp lại bước 2 với một tiến trình thứ hai bơm một passphrase sai vào console (S2 của V1): vẫn bị từ chối.
5. Đường hợp lệ: người duyệt chạy `luna approver presign`, rồi tiến trình không tương tác chạy `approve --approval-token <token>`: được chấp nhận, audit ghi `verified`, `presigned_token` và Key_Fingerprint.

Bước 5 cần một lần gõ passphrase thật. Trong test tự động, bộ đọc bí mật được thay bằng bộ đọc giả qua constructor của adapter; đường console thật được chạy tay một lần và ghi kết quả vào báo cáo Đợt A. Điều chưa kiểm được: đường console trên macOS và Linux.

### Test hiện có sẽ đổi kỳ vọng

Một số test trong 222 test hiện có khẳng định đúng hành vi mà requirements yêu cầu bỏ. Chúng được viết lại theo hành vi mới, không bị xoá cho qua. Dự kiến, danh sách chính xác nằm ở `tasks.md`:

| Tệp | Kỳ vọng cũ | Kỳ vọng mới |
|---|---|---|
| `tests/test_cr002_wave3_cli_privilege.py` | TTY thì được duyệt với actor `Lead`; non-TTY kèm `--human-signoff` thì được duyệt | Cả hai bị từ chối khi không có credential |
| `tests/test_wave3_rework_hitl_cli.py` và các test gọi `resolve_hitl(APPROVE)` trên checkpoint Type-1 | Duyệt không cần gì | Cần credential từ adapter giả |
| `tests/test_cr003_wave2_kb_worker_cli.py` | `sync` tạo đơn vị Tier 1 từ `AGENTS.md` | `sync` tạo proposal, 0 đơn vị Tier 1 |
| `tests/test_mcp_server.py` | MCP `snapshot` rồi `verify` PASS | MCP `snapshot` bị từ chối; Baseline đã ký tạo qua fixture |
| `tests/test_wave4a_watchdog_accuracy_wiring.py` | CLI `snapshot` không cần khoá | Cần khoá từ fixture |

### Thứ tự và phụ thuộc cần mang sang `tasks.md`

- Yêu cầu 24 tiêu chí 4 là việc đầu tiên của Đợt A.
- Yêu cầu 2 trước Yêu cầu 7 (dùng chung port).
- `luna/core/errors.py` được gieo ở đầu Đợt A (G6).
- D13 (revision) trước D17 (Event_Log), vì cả hai sửa `SessionStorage.save`.
- `cryptography` vào `pyproject.toml` ở Đợt A cùng Yêu cầu 2, đã có trần; Yêu cầu 17 không phải sửa lại.
- `pydantic-settings` giữ ở Đợt B, dùng từ Đợt C (đã nêu trong requirements).
- Ba biến môi trường mới của Đợt A đọc bằng `os.getenv` ở đúng một module adapter, chuyển vào Luna_Settings ở Yêu cầu 19.
- Yêu cầu 12 (CI) chỉ chứng minh được sau khi nhánh được push; trước đó chỉ kiểm được cú pháp YAML và chạy các bước tương đương ở máy này (Windows, Python 3.14).

## Giới hạn đã biết

Phải có mặt trong Documentation khi Yêu cầu 2 phát hành (tiêu chí 24.5):

1. Dưới một tài khoản hệ điều hành, agent thay được `luna-approvers.json` bằng khoá của nó rồi tự ký. Không ngăn trước. Phát hiện sau qua Key_Fingerprint trong Audit_Trail, qua fingerprint ghim ở CI, và qua `git diff` của tệp đã commit.
2. Lời nhắc passphrase đọc từ console không chứng minh có người. Tiến trình gắn cùng console bơm được phím (V1). Rào chắn là việc agent không biết passphrase.
3. Tệp khoá đã mã hoá nằm trong tầm đọc của agent cùng tài khoản. Passphrase yếu có thể bị dò ngoại tuyến; mỗi lần thử tốn khoảng 0,25 giây và 128 MiB với thông số đã chọn (V5).
4. Agent chạy được mã tuỳ ý dưới cùng tài khoản còn có các đường khác mà thiết kế này không chặn: sửa chính mã của Luna khi Luna được cài ở chế độ editable trong workspace, ghi phím khi người duyệt gõ. Mô hình đe dọa trong Glossary không bao các đường này. Muốn chặn thì cắm adapter kiểu tài khoản hệ điều hành riêng (phương án F) hoặc kênh ngoài tiến trình (phương án E) qua Approver_Port.
5. Tách vị trí KB trong prompt làm giảm chứ không loại bỏ ảnh hưởng lên điểm (đã nêu trong requirements).

## Phát hiện ngoài phạm vi

Ghi lại để Owner quyết, không sửa trong spec này:

| # | Phát hiện | Vị trí |
|---|---|---|
| N1 | Duyệt checkpoint `intake_gate` hoặc `intake_self_evaluated` đặt `trust_level = HUMAN_VERIFIED` dù không có gì xác minh người duyệt. Sau Yêu cầu 3, audit ghi `unverified` trong khi `trust_level` vẫn nói `human_verified` | `delivery_manager.py`, nhánh APPROVE của `resolve_hitl` |
| N2 | Tệp `--save-report` của `test-live` và bảng lỗi in ra console chứa `response_body_snippet` và `failure_reason` chưa qua DLP | `cli.py` cuối `test_live_command`, `execution/models.py:147` |
| N3 | `KBWorker.handle_event` ghi đơn vị Tier 2 `human_approved` từ event `TICKET_TRANSITIONED` của CR đã duyệt. Sau Yêu cầu 3 có thể phân biệt duyệt đã xác minh và chưa xác minh, nhưng đường này không dùng thông tin đó | `kb/worker.py`, `handle_event` |
| N4 | Clone `ai-native-client` đang chậm 7 commit so với `main` và không pull được vì `.kiro/steering/using-skills.md` có thay đổi cục bộ | Hook đồng bộ đầu phiên |

## Quyết định của Owner

Sáu điểm dưới đây được Owner chốt ngày 2026-12-04 (trả lời "a hết": phương án a cho cả sáu). Phần phân tích của từng điểm nằm ở mục quyết định thiết kế tương ứng.

| # | Điểm | Đã chốt | Phương án đã loại | Điều kiện xem lại |
|---|---|---|---|---|
| 1 | Thư viện chữ ký (D1) | Thêm `cryptography>=42,<52` làm dependency chạy thật; Ed25519, scrypt, AES-256-GCM | Gọi `ssh-keygen -Y sign`: không thêm dependency nhưng không chặn được passphrase cấp qua `SSH_ASKPASS` | Khi `cryptography` không cài được trên một nền tảng Luna phải hỗ trợ |
| 2 | Điều kiện xem lại của OD-1 sau V1 | Giữ H; coi điều kiện chưa kích hoạt; ghi giới hạn 2 và 3 của mục "Giới hạn đã biết" vào Documentation | Mở lại OD-1 | Khi có bằng chứng agent lấy được passphrase trong thực tế, hoặc có người dùng thứ hai trên cùng cài đặt |
| 3 | Phạm vi Type_1 của checkpoint phiên (D3, G3) | Gồm `type1_door`, và `planning_gate`, `dependency_audit` khi kế hoạch là Type-1 | Chỉ `type1_door`, chấp nhận đường vòng | Khi Yêu cầu 20 gom logic duyệt về Application_Service |
| 4 | Áp tiêu chí 5.4 và 5.7 lên dữ liệu đang có (D12, G4) | Hạ CR nạp qua `sync` xuống `verified_evidence`; đánh dấu `stale` đơn vị Tier 1 cũ do bootstrap tạo rồi tạo proposal | Chỉ áp cho dữ liệu mới | Khi B16 (đưa `luna kb accept` qua Approval_Guard) được kéo vào phạm vi |
| 5 | `verify --hash` và `expected_hash` (D10, G5) | Bỏ cả hai | Giữ | Không có |
| 6 | Cập nhật `requirements.md` theo kết quả kiểm chứng | Đã sửa ngày 2026-12-04: hai mục kiểm chứng của Yêu cầu 2 và ghi chú kiểm chứng ở Yêu cầu 8 | Để nguyên | Không có |

## Nguồn

Mức bằng chứng: **1** đo hoặc chạy trực tiếp ngày 2026-12-04; **2** tài liệu chính thức, truy cập 2026-12-04. Nội dung từ nguồn mức 2 đã được diễn đạt lại.

| Nhận định | Nguồn | Mức |
|---|---|---|
| Mọi mô tả code hiện tại | Đọc `luna-harness` tại `9ed70d2` | 1 |
| V1 | `tmp/luna_passphrase_probe.py`, `tmp/luna_passphrase_probe.ps1`, kết quả trong `tmp/probe-out/` | 1 |
| V2 | Lệnh PowerShell trên máy này | 1 |
| V3, V4 | `tmp/luna_dlp_probe.py` | 1 |
| V5 | Script thử `cryptography 51.0.0` trong `.venv` | 1 |
| Claude Code: cấu trúc cấu hình hook, matcher, mã thoát 2, `onFailure`, đầu vào `PreToolUse`, quy tắc `Stop` | [Hooks reference](https://code.claude.com/docs/en/hooks) | 2 |
| Claude Code: `.mcp.json` ở gốc dự án, khoá `mcpServers` | [Connect Claude Code to tools via MCP](https://code.claude.com/docs/en/mcp) | 2 |
| Kiro: định dạng tệp hook, bảng trường, vị trí | [Hooks](https://kiro.dev/docs/hooks/) | 2 |
| Kiro: danh sách trigger, selector của matcher, đầu vào hook | [Hook triggers](https://kiro.dev/docs/hooks/types/) | 2 |
| Kiro: mã thoát khác 0 chặn `PreToolUse` | [Hook actions](https://kiro.dev/docs/hooks/actions/) | 2 |
| Kiro: mã 2 chặn `PreToolUse`, mã 1 ở `Stop` | Mô tả công cụ tạo hook của Kiro IDE trong phiên này | 1 |
| Kiro: `.kiro/settings/mcp.json` | [MCP configuration](https://kiro.dev/docs/mcp/configuration/) | 2 |
