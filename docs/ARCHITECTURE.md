# 🏛️ LUNA-HARNESS — Tài Liệu Kiến Trúc Tổng Thể

> **Mã Kiến Trúc:** `LUNA-ARCH-V1`  
> **Nguyên Tắc Cốt Lõi:** Hexagonal Architecture (Ports & Adapters) · Event-Driven · Computational Determinism

---

## 1. Bức Tranh Tổng Thể 4 Tầng

```
┌────────────────────────────────────────────────────────────────────────┐
│                        TẦNG 1: CONTROL PLANE                           │
│  • State Machine Luồng 7 Bước (b0_intake -> b7_release)                 │
│  • Typed Event Bus (`luna/core/events.py`)                             │
│  • Smart Human-in-the-Loop (HITL) Checkpoints                         │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│                  TẦNG 2: SECURITY, GATEWAY & DLP                       │
│  • Universal LLM Gateway (`luna/adapters/llm/base.py`)                 │
│  • Gemini Native REST Adapter (`luna/adapters/llm/gemini.py`)          │
│  • Zero-Trust Boundary DLP Interceptor (Làm sạch PII trước khi gửi)    │
│  • Sẵn sàng cắm vLLM on-premise endpoint cho Enterprise               │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│                TẦNG 3: EXECUTION & ADVERSARIAL SANDBOX                 │
│  • Infrastructure Watchdog Timer (`luna/core/watchdog.py`: ngắt treo)  │
│  • Docker Execution Sandbox (Cắt mạng, cô lập chạy lệnh build/test)    │
│  • Dual-Agent Verification: Builder Agent  VS  QA Breaker Agent        │
│  • Live Host Smoke Test Harness (Chống ảo tưởng thanh xanh pytest)     │
└───────────────────────────────────┬────────────────────────────────────┘
                                    │
┌───────────────────────────────────▼────────────────────────────────────┐
│                   TẦNG 4: KNOWLEDGE & ASSET REGISTRY                   │
│  • Capability Harvester (Cào repo GitHub xịn, kiểm toán an toàn)       │
│  • Private Vetted Registry (Tools, Skills, MCP nội bộ)                 │
│  • Golden Data Flywheel (Thu hoạch dataset từ run PASS để fine-tune)   │
└────────────────────────────────────────────────────────────────────────┘
```

---

## 2. Các Thành Phần Trọng Yếu

### 2.1. Typed Event Bus (`luna/core/events.py`)
Mọi hành động trong Harness đều phát ra các Event kiểu mạnh (Pydantic models):
* `TaskStartedEvent`
* `GateEvaluatedEvent` (Tên gate, điểm, ngưỡng, bằng chứng, passed/failed)
* `HITLRequestedEvent` (Yêu cầu con người duyệt tại các điểm rủi ro cao)
* `TaskCompletedEvent`

Nhờ đó, Core hoàn toàn tách biệt khỏi giao diện:
* CLI Adapter chỉ là 1 subscriber lắng nghe event và in màu `Rich`.
* Web UI hoặc Slack Bot trong tương lai cũng chỉ là subscriber mới kết nối qua WebSocket / SSE.

### 2.2. Infrastructure Watchdog Timer (`luna/core/watchdog.py`)
* Giải quyết triệt để bài học xương máu từ HELIX: Agent chờ nhau vô tận khiến hệ thống bị treo 6 tiếng.
* Mọi tác vụ đều có rào cản thời gian cứng (mặc định 300 giây). Nếu quá giờ, tiến trình bị ngắt ngay lập tức ở tầng hạ tầng.

### 2.3. Universal LLM Gateway (`luna/adapters/llm/`)
* Không bao giờ phụ thuộc vào một nhà cung cấp cụ thể.
* Hiện tại: Dùng `GeminiProvider` (tốc độ cao, context lớn 1M-2M tokens, chi phí thấp).
* Tương lai: Chỉ cần đổi biến môi trường sang server vLLM on-premise của khách hàng mà không sửa code lõi.
