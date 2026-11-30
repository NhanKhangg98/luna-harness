# 🌙 LUNA-HARNESS
> **Lukas Native AI Harness** — Nền Tảng Điều Phối & Kiểm Soát Phân Phối AI-Native (AI Delivery & Control Platform).

[![Python 3.12+](https://img.shields.io/badge/python-3.12+-blue.svg)](https://www.python.org/downloads/)
[![Architecture: Event-Driven](https://img.shields.io/badge/Architecture-Event--Driven-purple.svg)]()
[![License: MIT](https://img.shields.io/badge/License-MIT-green.svg)]()

---

## 🌟 Triết Lý Thiết Kế

1. **Human-led, AI-first:** AI thực thi, con người dẫn dắt tại các điểm chốt rủi ro cao (Smart HITL).
2. **Kiểm soát bằng Tính toán Tất Định (Computational Scaffold):** Không tin vào prompt của LLM; mọi Quality Gate được cưỡng chế bằng code logic Python thuần túy.
3. **Chống 90 Nỗi Đau AI:** Khắc phục triệt để các bẫy: *Vừa đá bóng vừa thổi còi*, *Ảo tưởng thanh xanh*, *Deadlock điều phối*, *Skill Shadowing*.
4. **Ports & Adapters (Hexagonal Architecture):** Core sạch, tách rời giao diện. Chạy CLI terminal hôm nay, cắm Web Dashboard hay Slack Bot ngày mai mà không sửa logic.
5. **Data Flywheel & Model Sovereignty:** Tự động thu hoạch các phiên chạy đạt chuẩn (Golden Dataset) để sẵn sàng fine-tune Model chuyên biệt on-premise khi quy mô mở rộng.

---

## 🚀 Cài Đặt & Sử Dụng Nhanh

```bash
# 1. Kích hoạt môi trường & Cài đặt
cd luna-harness
cp .env.example .env
# Điền GEMINI_API_KEY vào file .env

# 2. Chạy kiểm tra Intake một yêu cầu tính năng
python -m luna.cli intake "Xây dựng tính năng thanh toán viện phí online qua cổng VietQR cho bệnh nhân nội trú"
```
