# 🌙 GEMINI.md — Tham Chiếu Sang AGENTS.md

Nguồn chân lý duy nhất cho hướng dẫn phát triển `luna-harness` nằm tại **[AGENTS.md](./AGENTS.md)** (tránh trùng lặp nội dung giữa hai tệp).

Mọi AI làm việc trên repo này bắt buộc tuân thủ 5 nguyên tắc bất biến trong `AGENTS.md` và **Hard Stage-Gate + Zero-Silent-Skip Protocol** trong [.agents/skills/luna/SKILL.md](./.agents/skills/luna/SKILL.md):
1. Kiểm soát bằng tính toán tất định (Computational Scaffold — không tin điểm tự khai của LLM).
2. Hạ tầng cưỡng chế > Prompt (Watchdog, Fail-Closed, Circuit Breaker, Sandbox Allowlist, Hard Stage-Gate).
3. Kiến trúc Ports & Adapters (Headless Core/Phases, EventBus, `BaseSandboxRuntime`).
4. Model Sovereignty (`BaseLLMProvider`, Gemini 4 elemental tiers + OpenAI-compatible on-prem).
5. Pain-Driven Development (`docs/danh-muc-noi-dau-ai.html`).

Trước khi chốt release (Gate 5), bắt buộc vượt đủ 4 điều kiện (thiếu bất kỳ điều kiện nào là **NO-GO**): **Full Test Suite (`Zero-Silent-Skip`) + kiểm tra tĩnh (`ruff`, `mypy`, `luna break`, `luna schema --check`)** + **Live E2E bằng tiến trình thật (CLI / MCP `stdio` / Hook / service/sandbox — không chỉ unit test gọi hàm Python)** + **Blind Adversarial Code Review độc lập (context sạch) đạt `GO` (`0 BLOCKER`)** + **Doc-Sync sạch (`luna docs check --json`)**, rồi **HARD STOP tại `🛑 HITL`** theo [.agents/skills/luna/SKILL.md](./.agents/skills/luna/SKILL.md).
