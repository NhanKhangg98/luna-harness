# 🛡️ Thư Viện Phương Pháp Đo Chất Lượng AI-Native (AI-Native Quality Methods v2.0)

> **Mã Tài Liệu:** `LUNA-QM-V2`  
> **Phiên Bản:** `2.0 (AI-Native Evolution)`  
> **Ngày Ban Hành:** 30/11/2026  
> **Kế Thừa & Nâng Cấp:** Thay thế `QUALITY-METHODS.md` (v1.0 HELIX - 12/10/2026).  
> **Tác Giả & Owner:** Lukas (LUNA-HARNESS Core Platform)  
> **Nguồn Tham Chiếu:** SEI CMU, ISO/IEC 42001, SonarSource *Sonar Way for Agentic AI 2025/2026*, Bain & Company *Verification Gap Report 2026*, Codacy, SWE-bench Verified, ISTQB, Google SRE, OWASP Top 10 for LLM.

---

## 1. Bước Chuyển Dịch Hệ Tiên Đề (Paradigmatic Shift)

Trong kỹ nghệ phần mềm truyền thống (Human-Centric SE), chất lượng được kiểm soát dựa trên giả định: **con người viết code, tính tất định tương đối, code ít nhưng viết chậm**.

Trong **AI-Native Software Engineering (2025–2026)**, chi phí sinh code giảm về gần bằng 0, dẫn tới sự bùng nổ về khối lượng mã nguồn. **Điểm nghẽn duy nhất của ngành công nghiệp hiện nay là Khoảng Trống Kiểm Định Độc Lập ("The Verification Gap")**:

| Chiều Đo | Mô Hình Cũ (Human-Centric - v1.0) | Mô Hình Mới LUNA-HARNESS (AI-Native - v2.0) |
| :--- | :--- | :--- |
| **Bản chất Agent** | Tự sinh code, tự chạy test, tự báo cáo | **Độc lập tuyệt đối**: Builder sinh code, Breaker/Auditor chạy luồng riêng phản biện |
| **Độ tin cậy của Test** | Tin tưởng bộ test trên đĩa | **Cryptographic Hash**: Test suite bị khóa Read-Only + băm SHA-256 chống gian lận (`Q-07`) |
| **Gói phụ thuộc** | Con người chủ động chọn thư viện | **Registry Allowlist**: Quét chống ảo giác đặt tên package giả mạo / Slopsquatting (`Q-04`) |
| **Định nghĩa "Xong"** | Lệnh chạy không báo lỗi (Exit code 0) | **Execution-Grounded**: Bắt buộc chạy live nhị phân/container thực tế (`Q-06`) |
| **Phân quyền duyệt** | Review toàn bộ mọi PR | **Bezos Door (Type-1 vs Type-2)**: Phân loại rủi ro tự động để kích hoạt Smart HITL |

---

## 2. Danh Mục Phương Pháp Đo Theo 5 Pha SDLC

---

### 🔹 B0 — Intake & Requirements Discovery

| Phương Pháp / Chuẩn | Đo Lường Cái Gì | Chỉ Số & Ngưỡng Ranh Giới | Nguồn Quốc Tế & Mã Nỗi Đau |
| :--- | :--- | :--- | :--- |
| **Semantic Entropy / Self-Consistency** | Độ phân tán ngữ nghĩa khi diễn giải yêu cầu | Entropy $H < 0.25$ (3 lần diễn giải không phân nhánh rủi ro) | Farquhar et al., *Nature 2024* (`R-01`, `R-02`) |
| **EARS + Grounded AC (GAC)** | Tính rõ ràng của logic và tiêu chí nghiệm thu | 100% User Stories khớp template EARS; 100% AC có thể chuyển thành bài test tự động | IEEE RE 2009; Gojko Adzic (`R-01`) |
| **INVEST 2.0 (Tool & Context Bounded)** | Độ độc lập và vừa vặn với Context Window | Kích thước Spec $\le 8.000$ tokens; không vượt quá 10 tools router | Bill Wake / Mike Cohn (`C-01`, `T-01`) |
| **Context Window Health & Needle Rot** | Suy giảm chất lượng khi context quá tải | Tỉ lệ suy giảm Recall $< 5\%$; Context Utilization $\le 40\%$ | K5 Context Rot 2025 (`C-01`, `C-04`) |
| **Computational Readiness Gate** | Điểm tổng hợp sẵn sàng thực thi 6 chiều | Điểm trọng số toán học $\ge 3.50 / 5.00$ (Code Python thuần tính) | LUNA Invariant 1 (`O-05`) |

---

### 🔹 B3 — Technical Planning & Architectural Design

| Phương Pháp / Chuẩn | Đo Lường Cái Gì | Chỉ Số & Ngưỡng Ranh Giới | Nguồn Quốc Tế & Mã Nỗi Đau |
| :--- | :--- | :--- | :--- |
| **Reversibility Scoring (Bezos Door)** | Phân loại rủi ro hoàn tác quyết định kỹ thuật | **Type-1 (One-Way):** Đổi DB Schema, Public API, Auth $\to$ Bắt buộc HITL.<br>**Type-2 (Two-Way):** Nội bộ hàm $\to$ Auto-Pass. | Jeff Bezos 2015; LUNA Smart HITL (`A-01`) |
| **Zero-Trust Boundary DLP** | Làm sạch bí mật và PII trước khi ra ngoài | 0 Secret / 0 PII bị rò rỉ ra model ngoại vi | OWASP Top 10 for LLM (LLM07) (`S-04`) |
| **C4 Component Fan-Out & Blast Radius** | Phạm vi ảnh hưởng khi sửa đổi một module | Fan-out interface $\le 2$; Không có circular dependency | Simon Brown, *C4 Model* (`Q-10`) |
| **Quality Attribute Scenarios (QAS)** | Yêu cầu phi chức năng (NFR) đo lường được | 100% NFR có đơn vị đo lường cụ thể (ms, TPS, % uptime) | SEI CMU/SEI-2000-TR-004 (`Q-01`) |
| **Architecture Decision Record (ADR)** | Truy vết tính hợp lý của quyết định kỹ thuật | 100% quyết định kiến trúc cốt lõi có ADR đầy đủ 5 phần | Michael Nygard (`C-02`) |

---

### 🔹 B5 — Build, Scaffolding & Code Generation

| Phương Pháp / Chuẩn | Đo Lường Cái Gì | Chỉ Số & Ngưỡng Ranh Giới | Nguồn Quốc Tế & Mã Nỗi Đau |
| :--- | :--- | :--- | :--- |
| **Cryptographic Test Suite Hash** | Chống Agent sửa/xóa bài test để tự cho pass | $Hash_{pre} \equiv Hash_{post}$ (Khóa quyền ghi Read-Only thư mục test) | ImpossibleBench 2024; K3/K4 (`Q-07`) |
| **Slopsquatting & Registry Allowlist** | Phát hiện package giả mạo do LLM ảo giác đặt tên | 0 package nằm ngoài Allowlist nội bộ / PyPI uy tín ($>100k$ downloads) | Sonar Way for Agentic AI 2026; K1/K2 (`Q-04`) |
| **Anti-Specification Gaming** | Phát hiện code đối phó (như return True để pass) | AST Diff check; Phân tích độ phức tạp logic $\ge 2$ | DeepMind / OpenAI Spec Gaming (`Q-08`) |
| **Cognitive Complexity (SonarSource)** | Độ khó đọc và gánh nặng bảo trì của code AI | Hàm mới $\le 15$ điểm Cognitive Complexity | G. Ann Campbell, SonarSource (`Q-10`) |
| **WBS 8/80 & Atomic Task Isolation** | Độ phân rã công việc cho subagent | Mỗi task nhỏ từ 0.5h đến tối đa 4h thực thi agent | PMI / Agile Slicing (`R-03`, `C-01`) |

---

### 🔹 B5.5 & B6 — Adversarial Breaker & Verification

| Phương Pháp / Chuẩn | Đo Lường Cái Gì | Chỉ Số & Ngưỡng Ranh Giới | Nguồn Quốc Tế & Mã Nỗi Đau |
| :--- | :--- | :--- | :--- |
| **Dual-Agent Execution Isolation** | Tách rời Agent viết code và Agent kiểm thử | 100% tách biệt bộ nhớ & prompt context giữa Builder và Breaker | LUNA Multi-Agent Invariant (`Q-07`, `Q-09`) |
| **ISTQB Boundary Value Fuzzing** | Tấn công ca biên tự động bằng Breaker Agent | Quét đủ 6 điểm biên ($min-1, min, min+1, max-1, max, max+1$) + Null/Space/Case | ISTQB Advanced Technical Test (`Q-01`) |
| **Execution-Grounded Evaluation** | Loại trừ "ảo tưởng thanh xanh" (pytest pass giả) | Bắt buộc **Live E2E bằng tiến trình thật** (CLI subprocess, MCP `stdio`, IDE Hook thật, container/host sandbox) — unit test gọi hàm Python trong process **không đủ** | SWE-bench Verified 2024/2026 (`Q-06`, `V-05`, `O-05`) |
| **Independent Blind Adversarial Code Review** | Phát hiện lỗi schema, cache invalidation, hồi quy và thiên vị tự chấm | Reviewer context sạch (không mang lịch sử/lập luận của builder) kiểm toán `git diff`, schema và cache invalidation đối chiếu spec gốc; verdict bắt buộc **`GO` (`0 BLOCKER`)** (mọi `BLOCKER` chặn release, Bounded Rework tối đa 2 vòng → escalate `🛑 HITL`) | LUNA Gate 5 (`Q-05`, `Q-07`, `Q-09`, `Q-10`) |
| **Mutation Testing Score** | Đánh giá độ hiệu quả thực chất của bộ test | Mutation Score $\ge 70\%$ (Test phải bắt được khi code bị mutate) | Pitest / Cosmic Ray (`Q-07`) |
| **Automated SAST Hard Gate** | Lỗ hổng bảo mật tĩnh trên code mới | **0 lỗi High / 0 lỗi Critical** (Semgrep / Bandit / Ruff) | Sonar Clean Code Gate (`S-01`) |

---

### 🔹 B7 — Release & Enterprise Governance

| Phương Pháp / Chuẩn | Đo Lường Cái Gì | Chỉ Số & Ngưỡng Ranh Giới | Nguồn Quốc Tế & Mã Nỗi Đau |
| :--- | :--- | :--- | :--- |
| **ISO/IEC 42001 AI Management** | Tiêu chuẩn quốc tế quản trị hệ thống AI doanh nghiệp | 100% phiên chạy có Audit Log bất biến và Traceability | ISO/IEC 42001:2023/2024 (`O-05`) |
| **DORA Change Failure Rate (AI-Native)** | Tỉ lệ phát sinh sự cố sau khi AI deploy | CFR $\le 5\%$ (Hạng Elite); MTTR hoàn tác $< 15$ phút | Google Cloud DORA (`N3`, `Q-10`) |
| **Infrastructure Watchdog Deadlock Limit** | Giới hạn thời gian cứng triệt tiêu treo tiến trình | Timeout cứng $\le 300$ giây cho mỗi subagent / tool call | LUNA Core Invariant 2 (`O-03`) |
| **Gate 5 Pre-Release Hard Gate** | Chốt release trước khi merge/tag gồm đủ 4 điều kiện: Full Test Suite (`Zero-Silent-Skip`) + kiểm tra tĩnh (`ruff`, `mypy`, `luna break`, `luna schema --check`), **Live E2E bằng tiến trình thật** (CLI / MCP `stdio` / Hook / service/sandbox), **Blind Adversarial Code Review độc lập đạt `GO` (`0 BLOCKER`)**, và `luna docs check --json` sạch | 4/4 tiêu chí PASS + dừng `🛑 HITL`; thiếu bất kỳ tiêu chí nào là **NO-GO** | LUNA Gate 5 (`Q-05`, `Q-06`, `Q-07`, `Q-09`, `Q-10`, `V-05`, `O-05`, `C-06`, `C-08`) |
| **Golden Data Flywheel Harvesting** | Tự động tích lũy dữ liệu mẫu để fine-tune model | 100% phiên PASS đạt Quality Gate được xuất vào `datasets/golden/` | LUNA Phase 5 SFT Flywheel |

---

## 3. Bản Đồ Ánh Xạ Đến Mã Nguồn LUNA-HARNESS

```
luna/
├── core/
│   ├── watchdog.py            ──► Infrastructure Watchdog Timer (300s)
│   ├── events.py              ──► Typed Event Bus (GateEvaluatedEvent, HITLRequestedEvent)
│   ├── persistence.py         ──► ISO/IEC 42001 Audit Traceability & Session State
│   └── security/
│       ├── dlp.py             ──► Zero-Trust Boundary DLP Interceptor (OWASP LLM07)
│       ├── test_integrity.py  ──► Cryptographic Test Hash Check (Chống Q-07 gian lận test)
│       └── registry_audit.py  ──► Slopsquatting & Allowlist Audit Gate (Chống Q-04)
├── agents/
│   ├── base.py                ──► Context Isolation Stack (`run_isolated`)
│   ├── delivery_manager.py    ──► Bezos Door (Type-1 HITL vs Type-2 Auto) Orchestrator
│   ├── intake_agent.py        ──► Semantic 6-Dimension Readiness Gate (>= 3.50)
│   ├── planning_agent.py      ──► WBS Atomic Decomposition & API Contracts
│   ├── reviewer_agent.py      ──► Independent Context-Isolated QA Gatekeeper
│   └── planning_reviewer.py   ──► Adversarial Architectural Feasibility Audit
└── phases/
    └── b0_intake/analyzer.py  ──► Computational Deterministic Scaffolding (Python Code Math)
```
