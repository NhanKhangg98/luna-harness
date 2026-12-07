# IDE_Assets: tệp mẫu để agent đi qua cổng của Luna

Các tệp trong thư mục này là **mẫu**. Chép vào dự án của bạn rồi chỉnh đường dẫn. Hook có hiệu lực hay không **phụ thuộc IDE thực thi hook**, Luna không ép được.

| IDE | Hook | Cấu hình MCP |
|---|---|---|
| Claude Code | `claude-code/settings.json` (chép vào `.claude/settings.json`) | `claude-code/.mcp.json` (chép thành `.mcp.json` ở gốc dự án) |
| Kiro | `kiro/hooks/*.json` (chép vào `.kiro/hooks/`) | `kiro/settings/mcp.json` (chép vào `.kiro/settings/mcp.json`) |
| Cursor | không có hook mẫu | `cursor/mcp.json` (chép vào `.cursor/mcp.json`) |

## Hook làm gì

Cả hai IDE có ba hook, mỗi hook gọi `hooks/luna_gate.py`:

- Trước khi agent sửa tệp trong thư mục `tests`: `luna verify-tests verify tests`. Cây test đã lệch Baseline thì lần sửa kế tiếp bị chặn.
- Sau khi agent sửa hoặc lưu tệp trong thư mục `tests`: chạy lại lệnh trên để agent biết ngay.
- Khi agent kết thúc lượt: `luna break <tệp>` cho từng tệp `.py` có trong `git diff --name-only HEAD`.

Luna trả mã thoát 1 khi gate FAIL, trong khi Claude Code chỉ chặn ở mã 2. Vì vậy hook không gọi Luna trực tiếp mà đi qua `luna_gate.py`. Script đọc JSON của hook từ stdin, chạy lệnh Luna, rồi đổi mã khác 0 thành mã chặn của từng IDE và sự kiện (Claude Code: 2 ở mọi sự kiện; Kiro: 2 ở `PreToolUse` và `PostFileSave`, 1 ở `Stop`). Script chỉ dùng thư viện chuẩn, chạy được trên Windows, macOS và Linux; trên macOS và Linux đổi `python` thành `python3` nếu máy không có lệnh `python`.

Hai hành vi an toàn của script: nếu payload có `stop_hook_active` là `true` thì script thoát 0 (agent đã tiếp tục vì hook này, không lặp vô hạn); nếu không khởi động được Luna thì script chặn (fail-closed).

## Mức độ đã kiểm

| Thành phần | Đã kiểm | Chưa kiểm |
|---|---|---|
| `luna_gate.py` | Test tự động (`tests/test_ide_assets.py`): ánh xạ mã thoát theo IDE và sự kiện, đường dẫn kiểu Windows, `stop_hook_active`, chạy với Luna thật | Chạy trong IDE thật |
| Hook Claude Code | Cú pháp JSON, cấu trúc `hooks` theo tài liệu "Hooks reference" (truy cập 2026-12-04), lệnh Luna được gọi có tồn tại | **Chưa chạy thật**: không có Claude Code trong môi trường này |
| Hook Kiro | Cú pháp JSON, cấu trúc `{version: "v1", hooks: [...]}` theo tài liệu Kiro (truy cập 2026-12-04) | Chưa chạy trong Kiro IDE; xem mục "Hook Kiro" bên dưới |
| `mcp.json` của Cursor | Định dạng đối chiếu tài liệu chính thức, xem mục "Nguồn" | Chưa khởi động Luna từ Cursor thật |

## Hook Kiro

Hai nguồn tài liệu của Kiro lệch nhau ở mã thoát 1: trang "Hook actions" nói mã khác 0 ở `PreToolUse` chặn lời gọi tool; mô tả công cụ tạo hook của Kiro IDE nói mã 2 chặn `PreToolUse` và mã 1 giữ agent làm tiếp ở `Stop`. Mẫu dùng mã 2 cho `PreToolUse` và `PostFileSave` (thoả cả hai nguồn) và mã 1 cho `Stop`.

**Chưa kiểm trong Kiro IDE.** Mục này được cập nhật sau khi chạy ba hook mẫu trong Kiro IDE (task 34.6); đến lúc đó, đừng coi bảng mã thoát của Kiro là đã xác nhận.

## Nguồn của `cursor/mcp.json`

- Tài liệu: trang "Model Context Protocol (MCP)" của Cursor, `https://cursor.com/docs/mcp`. Khi truy cập ngày 2026-12-07 trang này trả chuyển hướng 308 sang `https://docs.grok.com/build/agents-window/mcp`; nội dung đọc ở địa chỉ đó (sản phẩm được gọi là "Grok Build" trong trang, cấu hình vẫn là `mcp.json`).
- Định dạng: khoá gốc `mcpServers`; mỗi server stdio có `command`, `args`, `env` (tùy chọn); bảng trường STDIO của trang ghi `type` là `"stdio"`. Tệp dự án là `.cursor/mcp.json`, tệp toàn cục là `~/.cursor/mcp.json`.
- Mẫu ghi `"type": "stdio"` vì bảng trường liệt kê `type` là bắt buộc, dù các ví dụ trên cùng trang bỏ trường này.
