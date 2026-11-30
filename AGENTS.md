# 🌙 AGENTS.md — Hướng Dẫn Dành Cho AI Khi Phát Triển LUNA-HARNESS

> **Dự Án:** `luna-harness` (Lukas Native AI Harness)  
> **Tác Giả & Owner:** Lukas  
> **Sứ Mệnh:** Nền tảng điều phối và kiểm soát AI-Native phân phối phần mềm an toàn, tin cậy cho Doanh nghiệp (SaaS cho SMB + On-Premise cho Enterprise + Dịch vụ Tư Vấn).

---

## 1. Nguồn Chân Lý & Triết Lý Bất Biến (Architectural Invariants)

Bất kỳ AI nào làm việc trong repo này BẮT BUỘC phải tuân thủ 5 nguyên tắc sau:

1. **Kiểm Soát Bằng Tính Toán Tất Định (Computational Scaffold):**
   - Không bao giờ để LLM tự tính nhẩm điểm số Quality Gate (tránh ảo giác và gian lận).
   - LLM chỉ sinh trích xuất thông tin; **toàn bộ phép tính trọng số, ngưỡng PASS/WARN/FAIL đều do code Python thuần thực thi**.
2. **Hạ Tầng Cưỡng Chế, Không Phải Prompt (Infrastructure > Prompt):**
   - Mọi tiến trình chạy ngầm, gọi tool, gọi subagent đều PHẢI bọc trong `WatchdogTimer` (mặc định 300s) để triệt tiêu deadlock treo máy.
   - Không dùng prompt để "khuyên" agent dừng lại; dùng hạ tầng ngắt process (Kill Switch).
3. **Kiến Trúc Ports & Adapters (Hexagonal Architecture):**
   - Tầng `luna/core` và `luna/phases` phải luôn **Headless** (không phụ thuộc vào bất kỳ thư viện UI nào).
   - Giao tiếp ra ngoài hoàn toàn thông qua `EventBus` (`Typed Event Stream`).
   - Tương tác terminal nằm riêng ở `luna/adapters/cli/console.py`; tương tác Web/Slack sau này chỉ là adapter mới cắm vào.
4. **Universal Model Abstraction & Model Sovereignty:**
   - Không bao giờ `import openai` hay `import google` trực tiếp vào code nghiệp vụ.
   - Toàn bộ gọi model phải qua `BaseLLMProvider`. Hiện tại dùng `GeminiProvider`; tương lai trỏ về server nội bộ (vLLM on-premise) chỉ bằng cách đổi endpoint URL.
5. **Pain-Driven Development (Bản 90 Nỗi Đau):**
   - Đọc tệp `docs/danh-muc-noi-dau-ai.html` trước khi thiết kế bất kỳ tính năng nào. Mọi tính năng mới sinh ra phải giải quyết một mã nỗi đau cụ thể (ví dụ: `Q-04`, `A-06`, `S-04`, `C-04`).

---

## 2. Cấu Trúc Mã Nguồn

```
luna-harness/
├── docs/                      # Tri thức kiến trúc, roadmap và 90 nỗi đau
│   ├── ARCHITECTURE.md        # Thiết kế 4 tầng chi tiết
│   ├── ROADMAP.md             # Lộ trình 5 phase
│   └── danh-muc-noi-dau-ai.html # Khảo sát thực nghiệm 90 nỗi đau
├── luna/
│   ├── core/                  # Trái tim hệ thống: Events, State, Watchdog
│   ├── adapters/              # Cổng giao tiếp ngoại vi: LLM, CLI Console
│   ├── phases/                # 7 Pha SDLC (B0 Intake, B5 Build, B5 Breaker...)
│   ├── gates/                 # Bộ gác cổng kiểm soát tất định (Readiness Gate...)
│   └── cli.py                 # Typer CLI entrypoint (`luna doctor`, `luna intake`)
└── tests/                     # Bộ kiểm thử tự động (Pytest)
```

---

## 3. Lộ Trình Phát Triển Tiếp Theo (Next Phases)

- [x] **Phase 1: B0 Intake & Core Engine** (Hoàn thành - Intake 6 chiều + Watchdog + Gemini Adapter).
- [x] **Phase 2: Capability Harvester & Private Registry** (Hoàn thành - Thu hoạch GitHub stars ≥ 500, AST Security Scanner, License Audit, TaskProfileRouter chống C-04).
- [x] **Phase 3: B5 Breaker / QA Lead Adversarial Gate** (Hoàn thành - BreakerAgent phá hoại độc lập, Ergonomic Fuzzing, SAST AST Scanner, TestIntegrityGuard chống Q-07).
- [x] **Phase 4: Execution Sandbox & Dual Adversarial Red Team** (Hoàn thành - ServiceRunner background lifecycle, OpenAPIScanner, BusinessQAAgent & RedTeamHackerAgent, LiveHTTPDispatcher bắn đạn thật).
- [x] **Phase 5: Golden Data Flywheel** (Hoàn thành - GoldenDataHarvester lọc Quality Gate, SFT Exporter ChatML/Alpaca, 1-Click Train LoRA, 90-Pain BenchmarkRunner).
