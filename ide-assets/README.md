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

Luna trả mã thoát 1 khi gate FAIL, trong khi Claude Code chỉ chặn ở mã 2. Vì vậy hook không gọi Luna trực tiếp mà đi qua `luna_gate.py`. Script đọc JSON của hook từ stdin, chạy lệnh Luna, rồi đổi mã khác 0 thành mã của từng IDE và sự kiện (Claude Code: 2 ở mọi sự kiện; Kiro: xem bảng bên dưới). Script chỉ dùng thư viện chuẩn, chạy được trên Windows, macOS và Linux; trên macOS và Linux đổi `python` thành `python3` nếu máy không có lệnh `python`. Lệnh trong hook mẫu dùng đường dẫn tương đối `ide-assets/hooks/luna_gate.py`, nên IDE phải chạy hook với thư mục làm việc là gốc workspace (Kiro làm đúng như vậy), và `python` trong hook phải là Python có cài Luna, hoặc `luna` phải có trên PATH.

Hai hành vi an toàn của script: nếu payload có `stop_hook_active` là `true` thì script thoát 0 (agent đã tiếp tục vì hook này, không lặp vô hạn); nếu không khởi động được Luna thì script chặn (fail-closed).

## Mức độ đã kiểm

| Thành phần | Đã kiểm | Chưa kiểm |
|---|---|---|
| `luna_gate.py` | Test tự động (`tests/test_ide_assets.py`): ánh xạ mã thoát theo IDE và sự kiện, đường dẫn kiểu Windows, `stop_hook_active`, giải mã UTF-8, chạy với Luna thật | Chạy trong Claude Code |
| Hook Claude Code | Cú pháp JSON, cấu trúc `hooks` theo tài liệu "Hooks reference" (truy cập 2026-12-04), lệnh Luna được gọi có tồn tại | **Chưa chạy thật**: không có Claude Code trong môi trường này |
| Hook Kiro | Cú pháp JSON, và **đã chạy thật trong Kiro IDE ngày 2026-12-07** (mục "Hook Kiro" bên dưới) | Chỉ một bản Kiro IDE; tác dụng của lý do ghi ra stderr ở `PostFileSave` lên agent chưa xác nhận |
| `mcp.json` của Cursor | Định dạng đối chiếu tài liệu chính thức, xem mục "Nguồn" | Chưa khởi động Luna từ Cursor thật |

## Hook Kiro: kết quả chạy thật (2026-12-07)

Chạy trong workspace thử có ba hook mẫu, `tests/` chưa có Baseline đã ký (nên `luna verify-tests verify tests` thoát 1) và `src/app.py` có `os.system(x)` (nên `luna break src/app.py` thoát 1). Chỉ đổi `python` thành Python của môi trường có Luna. Script ghi lại mỗi lần được gọi (đối số, thư mục chạy, mã thoát, đầu payload).

| Sự kiện | Mã thoát của mẫu | Quan sát trong Kiro IDE |
|---|---|---|
| `PreToolUse` | `2` | Chặn lời gọi `fs_write` vào `tests/test_new.py`: tệp không được tạo, agent nhận lý do. Công cụ `str_replace` cũng thuộc nhóm `write`. Sửa `src/app.py` (ngoài `tests/`) thì mẫu thoát 0 và không bị chặn |
| `PostFileSave` | `2` | Chỉ bắn khi **agent** tạo hoặc sửa tệp (payload có `file_path`); lưu tay trong editor không bắn. Tệp vẫn được tạo: hook này không chặn được |
| `Stop` | `1` | Agent viết thêm phản hồi về kết quả `luna break` sau khi hook thoát 1 (thấy ở cả ba lượt thử) |

Điểm cần biết khi dùng:

- Tài liệu Kiro (`https://kiro.dev/docs/ide/whats-new-v1/hooks/`, đọc ngày 2026-12-07) ghi: mã thoát **2** chặn `PreToolUse`; mọi mã khác 0 là lỗi, không phải chặn. Mẫu dùng mã 2 cho `PreToolUse`. Mã 1 ở `PreToolUse` chưa được thử.
- Cùng tài liệu ghi `Stop` và `PostFileSave` là không chặn được. Quan sát ở `Stop` khác chữ tài liệu: mã 1 làm agent phản hồi tiếp. Hành vi này là của bản Kiro đã thử; nếu bản của bạn khác, đổi mã `Stop` của Kiro trong `luna_gate.py` (bảng `BLOCKING_EXIT`) và test.
- Lần chạy đầu bắt được một lỗi của chính script: đầu ra tiếng Việt của Luna bị giải mã bằng cp1252 trên Windows và gây `UnicodeDecodeError`. Đã sửa (script giải mã UTF-8) và có test.

## Nguồn của `cursor/mcp.json`

- Tài liệu: trang "Model Context Protocol (MCP)" của Cursor, `https://cursor.com/docs/mcp`. Khi truy cập ngày 2026-12-07 trang này trả chuyển hướng 308 sang `https://docs.grok.com/build/agents-window/mcp`; nội dung đọc ở địa chỉ đó (sản phẩm được gọi là "Grok Build" trong trang, cấu hình vẫn là `mcp.json`).
- Định dạng: khoá gốc `mcpServers`; mỗi server stdio có `command`, `args`, `env` (tùy chọn); bảng trường STDIO của trang ghi `type` là `"stdio"`. Tệp dự án là `.cursor/mcp.json`, tệp toàn cục là `~/.cursor/mcp.json`.
- Mẫu ghi `"type": "stdio"` vì bảng trường liệt kê `type` là bắt buộc, dù các ví dụ trên cùng trang bỏ trường này.
