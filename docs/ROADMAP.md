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

### Giai Đoạn 2: Capability Harvester & Private Registry `[ĐÃ HOÀN THÀNH ✅]`
* [x] Module quét GitHub theo từ khóa bài toán, lọc theo Stars ($\ge 500$), commit gần nhất và giấy phép (MIT, Apache 2.0).
* [x] Bộ lọc bảo mật: Quét lỗ hổng MCP, SQL injection, token leak, package giả mạo (`slopsquatting Q-04`).
* [x] Bộ chuyển đổi (Adaptation Engine): Refactor mã nguồn bên ngoài về chuẩn Pydantic của Luna bọc Watchdog.
* [x] Private Vetted Registry: Đưa công cụ đã kiểm toán vào kho nội bộ theo Task Profile để tránh `Skill Shadowing (C-04)`.

---

### Giai Đoạn 3: B5.5 Adversarial Breaker (QA Lead Độc Lập) `[ĐÃ HOÀN THÀNH ✅]`
* [x] Khắc phục triệt để bệnh "Vừa đá bóng vừa thổi còi": Tách biệt hoàn toàn Agent viết code và Agent kiểm thử (`BreakerAgent`).
* [x] Breaker Agent chuyên tấn công:
  - Fuzzing công thái học: Test chữ hoa/thường (`DEV` vs `Dev`), khoảng trắng thừa (`" DEV "`).
  - Boundary case testing: Giá trị rỗng, chuỗi đặc biệt, payload lỗi, 6 điểm biên số học.
  - SAST Scan (Bandit / Semgrep style AST): Bắt buộc 0 lỗi bảo mật High/Critical (SQLi, Command Injection, Insecure Deserialization).
* [x] Thư mục Test Suite được khóa Read-Only đối với Agent Code (`chống gian lận test Q-07` qua `TestIntegrityGuard`).

---

### Giai Đoạn 4: Execution Sandbox, Live Service Runner & Dual Adversarial Red Team `[ĐÃ HOÀN THÀNH ✅]`
* [x] **Subprocess Service Lifecycle Runner (`ServiceRunner` & `PortManager`):** Cấp phát dynamic port tránh xung đột (`T-01`), khởi động background process, TCP socket readiness probe và dọn dẹp sạch tiến trình (`A-05`).
* [x] **API Endpoint Surface Discovery (`OpenAPIScanner`):** Quét live `/openapi.json` kết hợp phân tích AST route decorators trong mã nguồn thực tế.
* [x] **Dual Adversarial Cognitive Architecture (2 Đầu Agent Chuyên Biệt):**
  - **`BusinessQAAgent` (Góc nhìn Khách hàng & Lead Test):** Tấn công lỗi mất uy tín (Tiếng Việt có dấu, khoảng trắng kép, zero-width space `\u200b`, nhầm dấu phẩy/chấm tiền tệ, double-submit, boundary).
  - **`RedTeamHackerAgent` (Góc nhìn Hacker Black-Hat):** Khai thác lỗ hổng bảo mật nguy hiểm (Mass Assignment chiếm quyền Admin/SUPERUSER, IDOR/Path Traversal, SQL Injection, Auth Bypass).
* [x] **Live HTTP Dispatcher & Adversarial Telemetry (`LiveHTTPDispatcher`):** Bắn đạn thật vào service đang chạy, kiểm soát mã trạng thái, bắt lỗi unhandled 500 crash, tính điểm Robustness Score tất định theo Invariant #1.
* [x] **CLI Command `luna test-live`:** Khởi chạy live test, hiển thị bảng chỉ số trực quan qua Rich Console và kết xuất file báo cáo Markdown artifact.

---

### Giai Đoạn 5: Golden Data Flywheel & Fine-Tuning Pipeline `[ĐÃ HOÀN THÀNH ✅]`
* [x] **Golden Data Harvester (`luna harvest-golden`):** Tự động quét và trích xuất các phiên chạy vượt qua toàn bộ Quality Gate (0 lỗi SAST Critical, 0 lỗi 500, 0 Exploit Hacker) thành các mẫu Golden Sample deduplicated qua mã băm SHA-256 (`L-01`, `L-03`).
* [x] **SFT Dataset Exporter (`luna export-dataset`):** Tự động phân chia tập Train/Eval (90/10) và đóng gói dữ liệu sang chuẩn ChatML / ShareGPT và Stanford Alpaca JSONL (`P-01`, `P-05`).
* [x] **1-Click Fine-Tuning Script (`datasets/golden/train_lora.py`):** Kịch bản huấn luyện QLoRA 4-bit tinh gọn dùng Unsloth / HuggingFace PEFT & TRL `SFTTrainer` cho `Qwen/Qwen2.5-Coder-7B-Instruct` trên 1 GPU cá nhân.
* [x] **90-Pain Evaluation Benchmark (`luna benchmark`):** Bộ kiểm chuẩn đối chứng gồm các ca thử nghiệm khắt khe tương ứng với danh mục 90 nỗi đau (giá trị biên `Q-01`, công thái học `Q-02`, mass assignment `S-01`, slopsquatting `S-04`, rò rỉ subprocess `A-05`, flywheel `L-01`) đo lường độ sẵn sàng sản xuất của model (Ready for Production).
