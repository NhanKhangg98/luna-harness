# 🌙 LUNA-HARNESS (`v0.2.0`)
> **Lukas Native AI Harness** — Lớp Điều Phối & Kiểm Soát Chất Lượng Tất Định (*Headless Deterministic Governance, Verification & Bounded Rework Control Plane*) cho quy trình phát triển phần mềm AI-Native.

[![Python 3.11+](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![Architecture: Hexagonal + Event-Driven](https://img.shields.io/badge/Architecture-Hexagonal%20%7C%20Event--Driven-purple.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)]()

---

## 🌟 5 Nguyên Tắc Bất Biến (Architectural Invariants)

1. **Tính Toán Tất Định (Computational Scaffold):** LLM chỉ trích xuất thông tin; toàn bộ phép tính trọng số Quality Gate, ngưỡng `PASS / WARN / FAIL`, chống sửa test và phát hiện slopsquatting đều do code Python thuần thực thi.
2. **Hạ Tầng Cưỡng Chế > Prompt:** `WatchdogTimer` fail-closed (từ chối `timeout <= 0`, ngắt coroutine và `process.kill()` hàm đồng bộ bị treo), `ReworkCircuitBreaker` (`max_rework_rounds=2` + phát hiện đình trệ), `ZeroTrustDLP`, và `BaseSandboxRuntime` lọc sạch secret môi trường.
3. **Ports & Adapters (Hexagonal):** `luna/core` và `luna/phases` hoàn toàn Headless, giao tiếp qua `EventBus` (gồm `GateEvaluatedEvent`, `HITLRequestedEvent`, `HITLResolvedEvent`, `TelemetryRecordedEvent`).
4. **Model Sovereignty:** Mọi lời gọi model đi qua `BaseLLMProvider` (`GeminiProvider` Gemini 4 với header `x-goog-api-key` + `OpenAICompatibleProvider` cho vLLM/Ollama/DeepSeek + `AntigravityNativeProvider` fail-closed).
5. **Pain-Driven Development:** Mọi tính năng đều bám sát danh mục thực nghiệm [90 Nỗi Đau AI](docs/danh-muc-noi-dau-ai.html).

---

## 🧭 Trạng Thái Thực Tế (`v0.2.0`) — Minh Bạch Mã Nguồn vs Lộ Trình

| Nhóm Năng Lực | Trạng Thái Thực Tế | Ghi Chú |
|---|---|---|
| **B0 Intake (6 chiều) → Blind Review → B0 Planning → Architecture Review → Bezos Door HITL** | ✅ **Đã nối trong `DeliveryManager`** | Có Bounded Rework (`max_rework_rounds=2`), Reflexion, Circuit Breaker, HITL checkpoint pause/resume (`approve`/`feedback`/`reject`/`resume`), exit code CI (`0/1/2`). |
| **SAST Security Gate (`luna break`), Test Integrity (`luna verify-tests`), Live QA & Red Team (`luna test-live`)** | ✅ **CLI độc lập + gắn `--session-id`** | Chạy thực tế qua `HardenedLocalRuntime` (env allowlist + kill tree) hoặc `DockerSandboxRuntime` (fail-closed khi chưa bật Docker daemon). |
| **Capability Harvester & Security Audit (`luna harvest`, `audit-code`, `registry-list`)** | ✅ **CLI độc lập** | Chặn license `UNKNOWN`, lọc `max_age_days`, dùng chung nguồn tính điểm `SASTScanner`. |
| **Golden Data Flywheel & LoRA Fine-Tuning (`harvest-golden`, `export-dataset`, `benchmark`)** | ❄️ **Tạm đóng băng (Experimental)** | Tránh Model Collapse cho tới khi đủ phiên chạy thật có bằng chứng thực thi (`breaker_report`/`live_execution_report`). |
| **Builder/Verify/Release Agents, CR/Bug Tickets, `PlanTask` Tracker, MCP Server** | 🚧 **Backlog `v0.3`** | Chưa nằm trong pipeline hiện tại (xem [docs/ROADMAP.md](docs/ROADMAP.md)). |

---

## 🚀 Cài Đặt & Sử Dụng Nhanh

```bash
# 1. Cài đặt môi trường (Python >= 3.11)
pip install -e ".[dev]"
cp .env.example .env
# Điền GEMINI_API_KEY vào file .env (tuyệt đối không commit .env)

# 2. Kiểm toán môi trường thực tế
python -m luna.cli doctor

# 3. Chạy điều phối Intake -> Blind Review -> Planning -> HITL
python -m luna.cli run "Xây dựng cổng thanh toán VietQR có webhook HMAC-SHA256" --interactive
# Hoặc chạy mô phỏng offline không cần API key (gắn nhãn synthetic):
python -m luna.cli run "Demo VietQR" --offline-demo --session-id demo-01
python -m luna.cli show demo-01 --debate
python -m luna.cli approve demo-01 --reason "Lead phê duyệt Type-1 Door" --offline-demo

# 4. Kiểm toán an ninh & xác minh thực thi
python -m luna.cli break path/to/service.py --session-id demo-01
python -m luna.cli test-live examples/vietqr_service.py --sandbox local --session-id demo-01
python -m luna.cli verify-tests snapshot tests --session-id demo-01
python -m luna.cli verify-tests verify tests --session-id demo-01
```

---

## 🧪 Kiểm Thử & Chất Lượng Kỹ Thuật

```bash
python -m ruff check luna tests
python -m pytest --cov=luna
```
