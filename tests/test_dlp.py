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


def test_dlp_aws_key_id_fully_redacted():
    """Regression: a capturing prefix group used to leave the 16 trailing key chars in clear text."""
    dlp = ZeroTrustDLP()
    result = dlp.sanitize("aws key: AKIAIOSFODNN7EXAMPLE end")
    assert result.redacted_count == 1
    assert result.clean_text == "aws key: [REDACTED_AWS_KEY_ID] end"
    assert "IOSFODNN7EXAMPLE" not in result.clean_text


def test_dlp_every_secret_pattern_removes_entire_match():
    """Guard for all secret patterns: no fragment of the matched secret may survive sanitization."""
    samples = {
        "GEMINI_API_KEY": "AIzaSyA12345678901234567890123456789012",
        "OPENAI_API_KEY": "sk-abc123456789012345678901234567890",
        "GITHUB_TOKEN": "ghp_123456789012345678901234567890123456",
        "AWS_KEY_ID": "ASIAIOSFODNN7EXAMPLE",
        "BEARER_TOKEN": "Bearer eyJhbGciOiJIUzI1NiJ9.payload.signature",
        "PRIVATE_KEY": "-----BEGIN RSA PRIVATE KEY-----\nMIIBOgIBAAJBAK\n-----END RSA PRIVATE KEY-----",
    }
    dlp = ZeroTrustDLP()
    for entity_type, secret in samples.items():
        result = dlp.sanitize(f"prefix {secret} suffix")
        assert result.redacted_count == 1, entity_type
        assert result.clean_text == f"prefix [REDACTED_{entity_type}] suffix", entity_type


def test_dlp_clean_text_passes_unchanged():
    dlp = ZeroTrustDLP()
    raw = "Xây dựng tính năng thanh toán QR cho ứng dụng bán lẻ thuốc."
    result = dlp.sanitize(raw)
    assert result.has_violations is False
    assert result.redacted_count == 0
    assert result.clean_text == raw
