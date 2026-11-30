"""Unit tests for Zero-Trust Boundary DLP Interceptor."""

from luna.core.security.dlp import ZeroTrustDLP


def test_dlp_masks_api_keys():
    dlp = ZeroTrustDLP()
    raw = (
        "Here is my Gemini key: AIzaSyA12345678901234567890123456789012 "
        "and OpenAI key: sk-abc123456789012345678901234567890 "
        "and GitHub token: ghp_123456789012345678901234567890123456"
    )
    result = dlp.sanitize(raw)
    assert result.has_violations is True
    assert result.redacted_count == 3
    assert "AIzaSy" not in result.clean_text
    assert "sk-" not in result.clean_text
    assert "ghp_" not in result.clean_text
    assert "[REDACTED_GEMINI_API_KEY]" in result.clean_text
    assert "[REDACTED_OPENAI_API_KEY]" in result.clean_text
    assert "[REDACTED_GITHUB_TOKEN]" in result.clean_text


def test_dlp_masks_pii():
    dlp = ZeroTrustDLP()
    raw = (
        "Liên hệ Lukas qua email lukas.dev@example.com "
        "hoặc sđt 0987654321, số CCCD: 012345678901."
    )
    result = dlp.sanitize(raw)
    assert result.has_violations is True
    assert "lukas.dev@example.com" not in result.clean_text
    assert "0987654321" not in result.clean_text
    assert "012345678901" not in result.clean_text
    assert "[REDACTED_EMAIL]" in result.clean_text
    assert "[REDACTED_VN_PHONE]" in result.clean_text
    assert "[REDACTED_VN_CCCD]" in result.clean_text


def test_dlp_clean_text_passes_unchanged():
    dlp = ZeroTrustDLP()
    raw = "Xây dựng tính năng thanh toán QR cho ứng dụng bán lẻ thuốc."
    result = dlp.sanitize(raw)
    assert result.has_violations is False
    assert result.redacted_count == 0
    assert result.clean_text == raw
