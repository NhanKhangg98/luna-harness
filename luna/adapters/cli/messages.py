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

from luna.core.errors import (
    REASON_CR_NOT_HITL_PENDING,
    REASON_OUTSIDE_WORKSPACE,
    REASON_TASK_DEPENDENCIES_NOT_DONE,
    LunaError,
)

#: Reasons of the `presign --ttl` check (an adapter-level input check; the constants live with their text).
REASON_TTL_INVALID = "TTL_INVALID"
REASON_TTL_NOT_POSITIVE = "TTL_NOT_POSITIVE"
REASON_TTL_ABOVE_MAX = "TTL_ABOVE_MAX"

_GENERIC_LEAD = "Thao tác không thực hiện được."

#: One Vietnamese lead per catalog code (docs/ERRORS.md). The English message follows as "Chi tiết".
_LEADS: dict[str, str] = {
    "APPROVER_KEY_NOT_REGISTERED": "Khoá công khai của người duyệt chưa được đăng ký.",
    "APPROVER_UNAVAILABLE": "Không tạo được chữ ký duyệt.",
    "CONCURRENT_MODIFICATION": "Phiên vừa bị tiến trình khác sửa; nạp lại phiên rồi thử lại.",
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
    "LLM_PROVIDER_REQUIRED": "Thiếu nhà cung cấp model cho bước này.",
    "NOT_FOUND": "Không tìm thấy đối tượng được nêu.",
    "PATH_ESCAPE_BLOCKED": "Đường dẫn nằm ngoài workspace nên bị chặn.",
    "PROPOSAL_ALREADY_RESOLVED": "Đề xuất này đã được xử lý trước đó.",
    "PROPOSAL_NOT_FOUND": "Không tìm thấy đề xuất.",
    "SESSION_LINEAGE_VIOLATION": "Phiên vi phạm quy tắc dòng dõi của CR.",
    "SESSION_NOT_FOUND": "Không tìm thấy phiên.",
    "SESSION_SCHEMA_INVALID": "Tệp phiên có nhưng không đọc được.",
    "TAMPERED_BASELINE": "Baseline test bị sửa hoặc thiếu chữ ký hợp lệ.",
    "TIER1_CAP_EXCEEDED": "Đã đủ số nguyên tắc Tier 1 đang hoạt động; thay thế một mục cũ trước.",
    "TRUST_PROMOTION_BLOCKED": "Mức tin cậy được gán không hợp lệ cho đơn vị này.",
    "VALIDATION_ERROR": "Dữ liệu đầu vào không hợp lệ.",
    "WORKSPACE_ACCESS_DENIED": "Truy cập bị từ chối.",
}


def _without_code_prefix(err: LunaError) -> str:
    prefix = f"{err.code}:"
    return err.message[len(prefix):].lstrip() if err.message.startswith(prefix) else err.message


def specific_message(err: BaseException) -> str | None:
    """A full Vietnamese sentence for `err`, or `None` when it has no dedicated text."""
    if not isinstance(err, LunaError):
        return None
    details = err.details
    reason = details.get("reason")
    if reason == REASON_TASK_DEPENDENCIES_NOT_DONE:
        unsatisfied = ", ".join(str(item) for item in details.get("unsatisfied", []))
        return f"Chặn fail-closed: không thể hoàn thành task '{details.get('task_id', '')}' khi các task phụ thuộc [{unsatisfied}] chưa DONE."
    if reason == REASON_CR_NOT_HITL_PENDING:
        return (
            f"CR Type-1 '{details.get('ticket_id', '')}' phải ở trạng thái HITL_PENDING "
            f"(chạy `luna cr assess` trước), hiện tại: '{details.get('status', '')}'."
        )
    if reason == REASON_OUTSIDE_WORKSPACE:
        return (
            f"Truy cập bị từ chối (T-03): đường dẫn '{details.get('path', '')}' nằm ngoài "
            f"workspace_root '{details.get('workspace_root', '')}'."
        )
    if reason == REASON_TTL_INVALID:
        return f"TTL không hợp lệ: '{details.get('value', '')}'. Ví dụ hợp lệ: 24h, 90m, 3600s, 2d."
    if reason == REASON_TTL_NOT_POSITIVE:
        return "TTL phải lớn hơn 0."
    if reason == REASON_TTL_ABOVE_MAX:
        return "TTL vượt trần 168 giờ (7 ngày)."
    if err.code == "HUMAN_APPROVAL_REQUIRED":
        why = f" (lý do: {details['denial_reason']})" if details.get("denial_reason") else ""
        return (
            f"Cần người thật duyệt{why}. Đối tượng vẫn ở HITL_PENDING. "
            "Người duyệt gõ passphrase trên console, hoặc truyền --approval-token ký sẵn (`luna approver presign`)."
        )
    if "allowed" in details:
        allowed = ", ".join(str(item) for item in details["allowed"])
        return f"Giá trị {details.get('field', '')} không hợp lệ: '{details.get('value', '')}'. Hợp lệ: {allowed}."
    if err.code == "NOT_FOUND" and "ticket_id" in details:
        return f"Không tìm thấy ticket '{details['ticket_id']}'."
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
    "REASON_TTL_ABOVE_MAX",
    "REASON_TTL_INVALID",
    "REASON_TTL_NOT_POSITIVE",
    "display_message",
    "specific_message",
]
