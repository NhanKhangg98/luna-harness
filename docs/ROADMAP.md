# 🗺️ LUNA-HARNESS — Lộ Trình Phát Triển Chiến Lược (Strategic Roadmap)

---

## 🎯 Tầm Nhìn Sản Phẩm & Mô Hình Kinh Doanh

1. **Dogfooding Nội Bộ:** Hoàn thiện pipeline chuẩn, tự mình dùng hàng ngày, tích lũy bằng chứng thực tế (Traces, Metrics, Case studies).
2. **SaaS Tinh Gọn cho SMB:** Nền tảng hosted trên cloud, dùng chung lõi, chi phí hợp lý cho các startup/team vừa và nhỏ.
3. **On-Premise cho Enterprise:** Đóng gói trọn gói Harness + Private Model (vLLM) cho các tập đoàn lớn cần bảo mật dữ liệu tuyệt đối (Y tế, Ngân hàng, Viễn thông).
4. **Dịch Vụ Tư Vấn AI-Native:** Tư vấn chuyển đổi quy trình, đào tạo nhân sự và chuẩn hóa dữ liệu cho khách hàng.

---

## 🚀 5 Giai Đoạn Triển Khai Kỹ Thuật

### Giai Đoạn 1: B0 Intake & Core Scaffolding `[ĐÃ HOÀN THÀNH ✅]`
* [x] Khởi tạo cấu trúc dự án `luna-harness`.
* [x] Xây dựng `Typed Event Bus` (`luna/core/events.py`).
* [x] Xây dựng `Watchdog Timer` (`luna/core/watchdog.py`).
* [x] Xây dựng `Universal LLM Gateway` hỗ trợ Google Gemini API (`luna/adapters/llm/gemini.py`).
* [x] Xây dựng `B0 Intake Phase` phân tích 6 chiều + Chấm điểm Readiness bằng code toán tất định.
* [x] Xây dựng CLI Entrypoint với Typer & Rich Console (`luna doctor`, `luna intake`).
* [x] Đạt 100% Pytest suite.

---

### Giai Đoạn 2: Capability Harvester & Private Registry `[TIẾP THEO 🎯]`
* [ ] Module quét GitHub theo từ khóa bài toán, lọc theo Stars ($\ge 1.000$), commit gần nhất và giấy phép (MIT, Apache 2.0).
* [ ] Bộ lọc bảo mật: Quét lỗ hổng MCP, SQL injection, token leak, package giả mạo (`slopsquatting Q-04`).
* [ ] Bộ chuyển đổi (Adaptation Engine): Refactor mã nguồn bên ngoài về chuẩn Pydantic của Luna.
* [ ] Private Vetted Registry: Đưa công cụ đã kiểm toán vào kho nội bộ theo Task Profile để tránh `Skill Shadowing (C-04)`.

---

### Giai Đoạn 3: B5.5 Adversarial Breaker (QA Lead Độc Lập)
* [ ] Khắc phục triệt để bệnh "Vừa đá bóng vừa thổi còi": Tách biệt hoàn toàn Agent viết code và Agent kiểm thử.
* [ ] Breaker Agent chuyên tấn công:
  - Fuzzing công thái học: Test chữ hoa/thường (`DEV` vs `Dev`), khoảng trắng thừa (`" DEV "`).
  - Boundary case testing: Giá trị rỗng, chuỗi đặc biệt, payload lỗi.
  - SAST Scan (Semgrep / Bandit): Bắt buộc 0 lỗi bảo mật High/Critical trước khi nghiệm thu.
* [ ] Thư mục Test Suite được khóa Read-Only đối với Agent Code (`chống gian lận test Q-07`).

---

### Giai Đoạn 4: Execution Sandbox & Live Host Smoke Test
* [ ] Docker Execution Sandbox: Chạy lệnh build/test trong container cô lập, cắt mạng mặc định.
* [ ] Chống "Ảo tưởng thanh xanh" (`Synthetic Green Bar Illusion`): Bổ sung bài test Live Host Smoke Test chạy nhị phân thật ngoài subprocess môi trường thật.
* [ ] Zero-Trust DLP: Lọc sạch PII và Secret ở mọi ranh giới.

---

### Giai Đoạn 5: Golden Data Flywheel & Fine-Tuning Pipeline
* [ ] Tự động thu hoạch các phiên chạy đạt chuẩn Quality Gate và có HITL phê duyệt thành cặp dữ liệu SFT (`datasets/golden/`).
* [ ] Module fine-tune gọn nhẹ bằng Unsloth/LoRA để đóng gói Model cá nhân cho doanh nghiệp.
* [ ] Eval Benchmark chạy model cá nhân đối chiếu trực tiếp với bộ 90 nỗi đau.
