"""Vietnamese text for the people who read the CLI (Requirements 25.4, 25.5, 25.6).

Exception messages, log lines, error codes and JSON keys are English: scripts, CI and agents match on them. What a
person reads in the terminal is Vietnamese and is built here from the error code and `details`, so one English
message never has to be translated by pattern matching.

- `specific_message(err)`: a full Vietnamese sentence for the errors that have one (the four messages of 25.5, the
  ticket-not-found and invalid-choice cases). `None` when there is none.
- `display_message(err)`: `specific_message` or, for every other error, a Vietnamese lead for its code followed by
  the English message as the technical detail.

The error code is never translated: it is printed next to the text (`❌ <CODE>: ...`).
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from luna.core.errors import (
    REASON_CR_DOOR_BELOW_SESSION,
    REASON_CR_NOT_ASSESSED,
    REASON_CR_NOT_HITL_PENDING,
    REASON_IMPACT_REQUIRED,
    REASON_OUTSIDE_WORKSPACE,
    REASON_TASK_DEPENDENCIES_NOT_DONE,
    LunaError,
)

#: Reasons of the `presign --ttl` check (an adapter-level input check; the constants live with their text).
REASON_TTL_INVALID = "TTL_INVALID"
REASON_TTL_NOT_POSITIVE = "TTL_NOT_POSITIVE"
REASON_TTL_ABOVE_MAX = "TTL_ABOVE_MAX"

#: Reasons recorded when the person who rejects a checkpoint gives none (BL-03). They name no role: the audit
#: log must not read as if a "Lead" had decided; who decided is the (self-declared or verified) identity field.
DEFAULT_REJECT_REASON = "Từ chối, không ghi lý do"
DEFAULT_CANCEL_REASON = "Hủy phiên, không ghi lý do"

#: What a person needs to know about a required variable that is missing (`luna init`, 27.2).
REQUIRED_SETTING_HINTS: dict[str, str] = {
    "GEMINI_API_KEY": "khoá API Gemini, lấy ở Google AI Studio; cần để chạy thật (không cần khi dùng --offline-demo)",
}

_GENERIC_LEAD = "Thao tác không thực hiện được."

#: One Vietnamese lead per catalog code (docs/ERRORS.md). The English message follows as "Chi tiết".
_LEADS: dict[str, str] = {
    "APPROVER_KEY_NOT_REGISTERED": "Khoá công khai của người duyệt chưa được đăng ký.",
    "APPROVER_UNAVAILABLE": "Không tạo được chữ ký duyệt.",
    "CONCURRENT_MODIFICATION": "Phiên hoặc ticket vừa bị tiến trình khác sửa; nạp lại rồi thử lại.",
    "CONFIGURATION_ERROR": "Cấu hình Luna sai hoặc thiếu.",
    "CREDENTIAL_INVALID": "Credential duyệt sai định dạng hoặc chữ ký không khớp.",
    "CR_BLOCKED_BY_CRITICAL_BUG": "Còn bug CRITICAL đang mở nên bước CR bị chặn.",
    "CR_SESSION_BLOCKED": "Phiên gắn với CR không cho phép bước này.",
    "EVENT_LOG_WRITE_FAILED": "Không ghi được nhật ký sự kiện của phiên.",
    "HUMAN_APPROVAL_REQUIRED": "Cần người thật duyệt.",
    "INTERNAL_ERROR": "Lỗi nội bộ của Luna; hãy báo kèm cách tái hiện.",
    "INTERNAL_STATE_ERROR": "Trạng thái nội bộ không hợp lệ.",
    "INVALID_SESSION_ID": "Mã phiên không hợp lệ (chỉ chữ, số, `_`, `-`, dài 1 đến 64 ký tự).",
    "INVALID_TARGET_TIER": "Đề xuất được chấp nhận phải nhắm Tier 1 hoặc Tier 2.",
    "KB_DB_CORRUPT": "Cơ sở dữ liệu Knowledge Base bị hỏng.",
    "LLM_CALL_FAILED": "Gọi nhà cung cấp model (LLM) thất bại hoặc phản hồi không hợp lệ.",
    "LLM_PROVIDER_REQUIRED": "Thiếu nhà cung cấp model cho bước này.",
    "NOT_FOUND": "Không tìm thấy đối tượng được nêu.",
    "PATH_ESCAPE_BLOCKED": "Đường dẫn nằm ngoài workspace nên bị chặn.",
    "PROPOSAL_ALREADY_RESOLVED": "Đề xuất này đã được xử lý trước đó.",
    "PROPOSAL_NOT_FOUND": "Không tìm thấy đề xuất.",
    "SANDBOX_UNAVAILABLE": "Môi trường sandbox không sẵn sàng hoặc dịch vụ mục tiêu không khởi động được.",
    "SESSION_LINEAGE_VIOLATION": "Phiên vi phạm quy tắc dòng dõi của CR.",
    "SESSION_NOT_FOUND": "Không tìm thấy phiên.",
    "SESSION_SCHEMA_INVALID": "Tệp phiên có nhưng không đọc được.",
    "TAMPERED_BASELINE": "Baseline test bị sửa hoặc thiếu chữ ký hợp lệ.",
    "TIER1_CAP_EXCEEDED": "Đã đủ số nguyên tắc Tier 1 đang hoạt động; thay thế một mục cũ trước.",
    "TRUST_PROMOTION_BLOCKED": "Mức tin cậy được gán không hợp lệ cho đơn vị này.",
    "VALIDATION_ERROR": "Dữ liệu đầu vào không hợp lệ.",
    "WATCHDOG_TIMEOUT": "Tác vụ vượt quá thời hạn Watchdog và đã bị ngắt.",
    "WORKSPACE_ACCESS_DENIED": "Truy cập bị từ chối.",
}


def _without_code_prefix(err: LunaError) -> str:
    prefix = f"{err.code}:"
    return err.message[len(prefix):].lstrip() if err.message.startswith(prefix) else err.message


def assess_command(ticket_id: str, door_type: str) -> str:
    """The `luna cr assess` line a person should run next. `--impact` is required for Type-1 and optional for Type-2."""
    if door_type == "type_1":
        return f'luna cr assess {ticket_id} --impact "<đánh giá tác động>"'
    return f'luna cr assess {ticket_id}  (có thể thêm --impact "<đánh giá tác động>")'


def _task_dependencies_not_done(d: dict[str, Any]) -> str:
    unsatisfied = ", ".join(str(item) for item in d.get("unsatisfied", []))
    return (
        f"Chặn fail-closed: không thể hoàn thành task '{d.get('task_id', '')}' "
        f"khi các task phụ thuộc [{unsatisfied}] chưa DONE."
    )


def _cr_not_assessed(d: dict[str, Any]) -> str:
    ticket = str(d.get("ticket_id", ""))
    status = d.get("status", "")
    command = assess_command(ticket, str(d.get("door_type", "type_1")))
    if d.get("door_type") == "type_1":
        return (
            f"CR Type-1 '{ticket}' phải ở trạng thái HITL_PENDING (hiện tại: '{status}', "
            f"chưa được đánh giá tác động). Chạy: {command}"
        )
    return f"CR '{ticket}' chưa được đánh giá tác động (trạng thái '{status}') nên chưa duyệt được. Chạy: {command}"


def _impact_required(d: dict[str, Any]) -> str:
    ticket = str(d.get("ticket_id", ""))
    return f"CR Type-1 '{ticket}' bắt buộc có đánh giá tác động. Chạy: {assess_command(ticket, 'type_1')}"


def _cr_not_hitl_pending(d: dict[str, Any]) -> str:
    return (
        f"CR Type-1 '{d.get('ticket_id', '')}' phải ở trạng thái HITL_PENDING "
        f"(chạy `luna cr assess` trước), hiện tại: '{d.get('status', '')}'."
    )


def _outside_workspace(d: dict[str, Any]) -> str:
    return (
        f"Truy cập bị từ chối (T-03): đường dẫn '{d.get('path', '')}' nằm ngoài "
        f"workspace_root '{d.get('workspace_root', '')}'."
    )


def _ttl_invalid(d: dict[str, Any]) -> str:
    return f"TTL không hợp lệ: '{d.get('value', '')}'. Ví dụ hợp lệ: 24h, 90m, 3600s, 2d."


def _cr_door_below_session(d: dict[str, Any]) -> str:
    return (
        f"CR '{d.get('ticket_id', '')}' gắn với phiên '{d.get('session_id', '')}' có kế hoạch Type-1, "
        "nên không hạ xuống Type-2 được, kể cả có chữ ký. Đổi phân loại của kế hoạch hoặc gỡ liên kết phiên."
    )


def _classification_required(d: dict[str, Any]) -> str:
    why = f" (lý do: {d['denial_reason']})" if d.get("denial_reason") else ""
    return (
        f"Phân loại CR sang Type-2 cần chữ ký của người duyệt{why}. CR vẫn là Type-1. "
        "Tạo CR ở Type-1 rồi chạy `luna cr assess <mã> --door type_2`: người duyệt gõ passphrase trên console, "
        "hoặc truyền --approval-token từ `luna approver presign classify <mã>`."
    )


def _approval_required(d: dict[str, Any]) -> str:
    if d.get("purpose") == "classify":
        return _classification_required(d)
    why = f" (lý do: {d['denial_reason']})" if d.get("denial_reason") else ""
    return (
        f"Cần người thật duyệt{why}. Đối tượng vẫn ở HITL_PENDING. "
        "Người duyệt gõ passphrase trên console, hoặc truyền --approval-token ký sẵn (`luna approver presign`)."
    )


def _invalid_choice(d: dict[str, Any]) -> str:
    allowed = ", ".join(str(item) for item in d["allowed"])
    return f"Giá trị {d.get('field', '')} không hợp lệ: '{d.get('value', '')}'. Hợp lệ: {allowed}."


#: One builder per `details["reason"]`.
_BY_REASON: dict[str, Callable[[dict[str, Any]], str]] = {
    REASON_TASK_DEPENDENCIES_NOT_DONE: _task_dependencies_not_done,
    REASON_CR_NOT_ASSESSED: _cr_not_assessed,
    REASON_IMPACT_REQUIRED: _impact_required,
    REASON_CR_NOT_HITL_PENDING: _cr_not_hitl_pending,
    REASON_CR_DOOR_BELOW_SESSION: _cr_door_below_session,
    REASON_OUTSIDE_WORKSPACE: _outside_workspace,
    REASON_TTL_INVALID: _ttl_invalid,
    REASON_TTL_NOT_POSITIVE: lambda _d: "TTL phải lớn hơn 0.",
    REASON_TTL_ABOVE_MAX: lambda _d: "TTL vượt trần 168 giờ (7 ngày).",
}


def specific_message(err: BaseException) -> str | None:
    """A full Vietnamese sentence for `err`, or `None` when it has no dedicated text."""
    if not isinstance(err, LunaError):
        return None
    details = err.details
    builder = _BY_REASON.get(str(details.get("reason", "")))
    if builder is not None:
        return builder(details)
    if err.code == "HUMAN_APPROVAL_REQUIRED":
        return _approval_required(details)
    if "allowed" in details:
        return _invalid_choice(details)
    if err.code == "NOT_FOUND" and "ticket_id" in details:
        return f"Không tìm thấy ticket '{details['ticket_id']}'."
    if err.code == "CONCURRENT_MODIFICATION" and "ticket_id" in details:
        return (
            f"Ticket '{details['ticket_id']}' vừa bị tiến trình khác sửa trước khi kịp lưu. "
            "Tải lại rồi thử lại."
        )
    return None


def display_message(err: LunaError) -> str:
    """What the terminal shows: the specific sentence, else a Vietnamese lead plus the English detail."""
    specific = specific_message(err)
    if specific is not None:
        return specific
    lead = _LEADS.get(err.code, _GENERIC_LEAD)
    detail = _without_code_prefix(err)
    return f"{lead} Chi tiết: {detail}" if detail else lead


__all__ = [
    "REQUIRED_SETTING_HINTS",
    "REASON_TTL_ABOVE_MAX",
    "REASON_TTL_INVALID",
    "REASON_TTL_NOT_POSITIVE",
    "assess_command",
    "display_message",
    "specific_message",
]
