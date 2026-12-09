# Spec của loạt sửa `luna-harness-remediation` (bản `v0.4.0`)

Thư mục này giữ hồ sơ gốc của loạt sửa Đợt A đến D, để người review đối chiếu [REMEDIATION-REVIEW.md](../REMEDIATION-REVIEW.md)
với yêu cầu, thiết kế và quyết định ban đầu.

| Tệp | Nội dung |
|---|---|
| [requirements.md](requirements.md) | 29 yêu cầu (user story, tiêu chí nghiệm thu dạng EARS), các Open Decision OD-1 đến OD-6 |
| [design.md](design.md) | Quyết định thiết kế D1 đến D29, các điểm đã kiểm chứng V1 đến V8, Correctness Property 1 đến 13 |
| [tasks.md](tasks.md) | Kế hoạch theo task (1 đến 36), mỗi task ghi tiêu chí, test và "cũ → mới" khi test đổi kỳ vọng |
| [backlog.md](backlog.md) | Phát hiện ngoài phạm vi (BL-01 đến BL-22): đã sửa hay còn mở, ai quyết |
| [decisions.md](decisions.md) | Các gói câu hỏi chốt trình Owner và lựa chọn của Owner (dòng **Kết quả**) |

Ghi chú khi đọc:
- Đây là bản chép từ workspace của tác giả ngày 2026-12-07. Đường dẫn máy đã được bỏ; tham chiếu tới `tmp/...` là công cụ
  đo và ghi chú nháp cục bộ, không nằm trong repo.
- Spec trích dẫn năm bản review nguồn về v0.3.0 (`01-tinh-nang`, `02-kien-truc`, `03-code`, `04-data-flow`, `05-user-flow`)
  bằng ký hiệu như `05 §2`. Các bản review đó chưa có trong repo.
- Ô đánh dấu `[x]` trong `tasks.md` là trạng thái lúc chép: task 1 đến 36 đã xong.
