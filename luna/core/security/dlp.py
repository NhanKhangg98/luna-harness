"""Zero-Trust Boundary Data Loss Prevention (DLP) Interceptor.

Addresses Pain Point:
- S-04: Rò rỉ dữ liệu nhạy cảm / PII / API Keys ra mô hình LLM ngoại vi.
Architectural Layer:
- Layer 2: Security, Gateway & DLP Interceptor.
"""

import re
from re import Pattern
from typing import Any, ClassVar, TypeVar

from pydantic import BaseModel, Field


class RedactedItem(BaseModel):
    """Details of an item detected and sanitized by DLP."""
    entity_type: str
    masked_value: str
    preview: str = Field(description="First and last 2 characters for audit trail")


class DLPResult(BaseModel):
    """Sanitization output with audit details."""
    clean_text: str
    redacted_count: int = 0
    items: list[RedactedItem] = Field(default_factory=list)

    @property
    def has_violations(self) -> bool:
        return self.redacted_count > 0


class ZeroTrustDLP:
    """Sanitizes outgoing prompts before they leave the enterprise security boundary."""

    PATTERNS: ClassVar[dict[str, Pattern[str]]] = {
        # API Keys & Secrets
        # No trailing `\b` on the key patterns: keys may end in '-', which is not a word character,
        # so `\b` would stop a key ending in '-' from matching at all (BL-09).
        "GEMINI_API_KEY": re.compile(r"\b(?:AIza[0-9A-Za-z_-]{35}|AQ\.[0-9A-Za-z_-]{40,})"),
        "OPENAI_API_KEY": re.compile(r"\bsk-[A-Za-z0-9_-]{20,}"),
        "GITHUB_TOKEN": re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{36,}\b"),
        # Non-capturing group: `sanitize()` redacts group(1) when present, so a capturing
        # prefix group here would leave the remaining 16 characters of the key in clear text.
        "AWS_KEY_ID": re.compile(r"\b(?:AKIA|ABIA|ACCA|ASIA)[0-9A-Z]{16}\b"),
        "BEARER_TOKEN": re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]+=*"),
        "URL_SECRET_PARAM": re.compile(r"(?i)([?&](?:key|api_key|apikey|token|access_token)=)([^&\s'\"]+)"),
        # BL-13: unbounded `[\s\S]*?` made the time quadratic on text that repeats the BEGIN header without an
        # END (80k chars: 1.1 s, 160k: 4.0 s). The lazy body now stops at the END marker or, without consuming
        # it, right before the next `-----BEGIN `, so a header costs only the distance to the next header. A key
        # cut off before its END is still redacted when another block follows it. The body is also bounded at
        # 16384 characters (a 16384-bit PEM RSA key is about 12.9k); trade-off: a longer body is not matched.
        "PRIVATE_KEY": re.compile(
            r"-----BEGIN (?:RSA |EC |OPENSSH |)PRIVATE KEY-----"
            r"[\s\S]{0,16384}?"
            r"(?:-----END (?:RSA |EC |OPENSSH |)PRIVATE KEY-----|(?=-----BEGIN ))"
        ),

        # PII (Personally Identifiable Information)
        # Each part is bounded by its RFC 5321 / DNS limit (local 64, domain 253, label 63). Unbounded
        # `+` made the time quadratic on text like 'a.a.a.' (80k chars: 5.4 s, BL-12). Trade-off: a
        # local part longer than 64 characters (invalid per RFC) is no longer matched from its start.
        "EMAIL": re.compile(r"\b[A-Za-z0-9._%+-]{1,64}@[A-Za-z0-9.-]{1,253}\.[A-Za-z]{2,63}\b"),
        # BL-26 LOW: left boundary prevents matching inside longer numbers (e.g. 990912345678, ID0912345678)
        # while catching both `phone_0912345678` (underscore before 0) and `tel:+84...`.
        "VN_PHONE": re.compile(r"(?:(?<![0-9+])\+84|(?<![A-Za-z0-9])0)(?:3[2-9]|5[689]|7[06-9]|8[1-9]|9[0-9])\d{7}\b"),
        "VN_CCCD": re.compile(r"(?i)(?:CCCD|CMND|căn cước|cmnd)[\s:]*([0-9]{9,12})\b"),
        "CREDIT_CARD": re.compile(r"\b(?:\d{4}[ -]?){3}\d{4}\b"),
    }

    @staticmethod
    def _passes_luhn(digits: str) -> bool:
        """Validates a 16-digit sequence against Luhn checksum to avoid order-ID false positives."""
        nums = [int(ch) for ch in digits if ch.isdigit()]
        if len(nums) != 16:
            return False
        checksum = 0
        parity = len(nums) % 2
        for i, n in enumerate(nums):
            if i % 2 == parity:
                n *= 2
                if n > 9:
                    n -= 9
            checksum += n
        return checksum % 10 == 0

    def __init__(self, custom_patterns: dict[str, Pattern[str]] | None = None) -> None:
        self.patterns = dict(self.PATTERNS)
        if custom_patterns:
            self.patterns.update(custom_patterns)

    def _mask_preview(self, val: str) -> str:
        """Create a safe preview like 'AI...12'."""
        if len(val) <= 4:
            return "***"
        return f"{val[:2]}...{val[-2:]}"

    def _redaction_span(
        self, entity_type: str, match: re.Match[str]
    ) -> tuple[int, int, str, str] | None:
        """Returns `(start, end, target_val, placeholder)` for a match, or `None` to skip it."""
        matched_val = match.group(0)
        if entity_type == "CREDIT_CARD" and not self._passes_luhn(matched_val):
            return None

        if entity_type == "URL_SECRET_PARAM" and match.lastindex and match.lastindex >= 2 and match.start(2) >= 0:
            return match.start(2), match.end(2), match.group(2), "[REDACTED_URL_SECRET]"
        if match.lastindex and match.lastindex >= 1 and match.start(1) >= 0:
            return match.start(1), match.end(1), match.group(1), f"[REDACTED_{entity_type}]"
        return match.start(0), match.end(0), matched_val, f"[REDACTED_{entity_type}]"

    def _apply_pattern(
        self, text: str, entity_type: str, pattern: Pattern[str]
    ) -> tuple[str, list[RedactedItem]]:
        """Replaces all matching spans for one pattern in a single linear pass (BL-23)."""
        pieces: list[str] = []
        items: list[RedactedItem] = []
        cursor = 0

        for match in pattern.finditer(text):
            span = self._redaction_span(entity_type, match)
            if span is None:
                continue
            start, end, target_val, placeholder = span
            pieces.append(text[cursor:start])
            pieces.append(placeholder)
            cursor = end
            items.append(
                RedactedItem(
                    entity_type=entity_type,
                    masked_value=placeholder,
                    preview=self._mask_preview(target_val),
                )
            )

        if not items:
            return text, items
        pieces.append(text[cursor:])
        return "".join(pieces), items

    def sanitize(self, text: str) -> DLPResult:
        """Scans and replaces sensitive secrets and PII with redaction placeholders."""
        if not text:
            return DLPResult(clean_text="")

        sanitized_text = text
        redacted_items: list[RedactedItem] = []

        for entity_type, pattern in self.patterns.items():
            sanitized_text, items = self._apply_pattern(sanitized_text, entity_type, pattern)
            if items:
                redacted_items.extend(items)

        return DLPResult(
            clean_text=sanitized_text,
            redacted_count=len(redacted_items),
            items=redacted_items,
        )


_DEFAULT_DLP: ZeroTrustDLP | None = None


def _default_dlp() -> ZeroTrustDLP:
    global _DEFAULT_DLP
    if _DEFAULT_DLP is None:
        _DEFAULT_DLP = ZeroTrustDLP()
    return _DEFAULT_DLP


def _unique_sanitized_key(clean_key: Any, existing: dict[Any, Any]) -> Any:
    """Disambiguates colliding redacted keys without losing entries while staying idempotent (BL-26)."""
    if clean_key not in existing:
        return clean_key
    suffix = 2
    if isinstance(clean_key, str):
        while f"{clean_key}#{suffix}" in existing:
            suffix += 1
        return f"{clean_key}#{suffix}"
    if isinstance(clean_key, tuple):
        while (*clean_key, f"#{suffix}") in existing:
            suffix += 1
        return (*clean_key, f"#{suffix}")
    return clean_key


def _sanitize_dict(mapping: dict[Any, Any], active: ZeroTrustDLP) -> dict[Any, Any]:
    cleaned: dict[Any, Any] = {}
    for k, v in mapping.items():
        clean_k = sanitize_data(k, active) if isinstance(k, (str, tuple)) else k
        unique_k = _unique_sanitized_key(clean_k, cleaned)
        cleaned[unique_k] = sanitize_data(v, active)
    return cleaned


def sanitize_data(value: Any, dlp: ZeroTrustDLP | None = None) -> Any:
    """Recursively DLP-filters every string inside dicts (str/tuple keys and values), lists and tuples (D14, BL-26).

    Non-string scalar keys and leaves are returned unchanged; colliding redacted dict keys get a
    deterministic `#2`, `#3` suffix so no entry is silently overwritten.
    """
    active = dlp or _default_dlp()
    if isinstance(value, str):
        return active.sanitize(value).clean_text
    if isinstance(value, dict):
        return _sanitize_dict(value, active)
    if isinstance(value, list):
        return [sanitize_data(v, active) for v in value]
    if isinstance(value, tuple):
        return tuple(sanitize_data(v, active) for v in value)
    return value


_ModelT = TypeVar("_ModelT", bound=BaseModel)


def sanitize_model(model: _ModelT, dlp: ZeroTrustDLP | None = None) -> _ModelT:
    """Returns a copy of a Pydantic model with every string field DLP-filtered (D14)."""
    cleaned = sanitize_data(model.model_dump(mode="python"), dlp)
    return type(model).model_validate(cleaned)
