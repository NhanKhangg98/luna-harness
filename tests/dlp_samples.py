"""Fixed DLP samples (design V4, from ai-native-client/tmp/luna_dlp_probe.py).

Each entry: (name, text, sensitive part that must not survive filtering).
Values are synthetic test strings, not real credentials.
"""
from __future__ import annotations

SECRET = "sk-" + "A1b2C3d4E5f6G7h8I9j0K1l2"

DLP_SAMPLES: list[tuple[str, str, str]] = [
    ("bearer", "Bearer abc.def-ghi", "abc.def-ghi"),
    ("url_token", "https://x/y?token=abc123&key=zz", "abc123"),
    ("cccd", "CCCD: 012345678901", "012345678901"),
    ("email", "a.b@example.com", "a.b@example.com"),
    ("vn_phone", "0912345678", "0912345678"),
    ("aws_key_id", "AKIA" + "ABCDEFGHIJKLMNOP", "AKIA" + "ABCDEFGHIJKLMNOP"),
    ("openai_key", SECRET, SECRET),
    ("auth_header", "Authorization: Bearer " + SECRET, SECRET),
    ("url_api_key", "http://h/?api_key=" + SECRET, SECRET),
    ("credit_card", "4111 1111 1111 1111", "4111 1111 1111 1111"),
    ("private_key", "-----BEGIN PRIVATE KEY-----\nabc\n-----END PRIVATE KEY-----", "BEGIN PRIVATE KEY"),
    ("github_token", "ghp_" + "a" * 36, "ghp_" + "a" * 36),
    ("gemini_key", "AIza" + "B" * 35, "AIza" + "B" * 35),
]

SAMPLE_IDS = [s[0] for s in DLP_SAMPLES]
