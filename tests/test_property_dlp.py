"""Req 16.2, 16.3 (D22): property tests for the DLP interceptor, one strategy per pattern."""

from __future__ import annotations

import string
import time

import pytest
from hypothesis import assume, given, settings
from hypothesis import strategies as st

from luna.core.security.dlp import ZeroTrustDLP, sanitize_data

MAX_EXAMPLES = 100
WORD = string.ascii_letters + string.digits + "_"
KEY_CHARS = string.ascii_letters + string.digits + "_-"
UPPER_DIGITS = string.ascii_uppercase + string.digits
BEARER_CHARS = string.ascii_letters + string.digits + "-._~+/"


def _chars(alphabet: str, min_size: int, max_size: int | None = None) -> st.SearchStrategy[str]:
    return st.text(alphabet=alphabet, min_size=min_size, max_size=max_size if max_size is not None else min_size)


def _luhn_card(digits15: str, separator: str) -> str:
    """A 16-digit number whose check digit makes it pass Luhn, grouped as 4-4-4-4."""
    total = 0
    for i, ch in enumerate(reversed(digits15)):
        n = int(ch)
        if i % 2 == 0:  # these digits sit at the doubled positions once the check digit is appended
            n *= 2
            if n > 9:
                n -= 9
        total += n
    full = digits15 + str((10 - total % 10) % 10)
    return separator.join(full[i : i + 4] for i in range(0, 16, 4))


@st.composite
def _private_key(draw) -> str:
    kind = draw(st.sampled_from(["RSA ", "EC ", "OPENSSH ", ""]))
    body = draw(_chars(string.ascii_letters + string.digits + "+/=\n", 8, 80))
    return f"-----BEGIN {kind}PRIVATE KEY-----{body}-----END {kind}PRIVATE KEY-----"


VN_PHONE_PREFIX = [f"3{d}" for d in range(2, 10)] + ["56", "58", "59", "70"] + [f"7{d}" for d in range(6, 10)]
VN_PHONE_PREFIX += [f"8{d}" for d in range(1, 10)] + [f"9{d}" for d in range(10)]

# One strategy per pattern of ZeroTrustDLP.PATTERNS. Each yields (entity_type, secret_that_must_not_survive).
SECRET_STRATEGIES: dict[str, st.SearchStrategy[str]] = {
    "GEMINI_API_KEY": st.one_of(
        _chars(KEY_CHARS, 35).map("AIza{}".format),
        _chars(KEY_CHARS, 40, 60).map("AQ.{}".format),
    ),
    "OPENAI_API_KEY": _chars(KEY_CHARS, 20, 60).map("sk-{}".format),
    "GITHUB_TOKEN": st.builds(
        lambda kind, rest: f"gh{kind}_{rest}", st.sampled_from("pousr"), _chars(WORD, 36, 60)
    ),
    "AWS_KEY_ID": st.builds(
        lambda prefix, rest: prefix + rest, st.sampled_from(["AKIA", "ABIA", "ACCA", "ASIA"]), _chars(UPPER_DIGITS, 16)
    ),
    "BEARER_TOKEN": st.builds(
        lambda word, token, pad: f"{word} {token}{pad}",
        st.sampled_from(["Bearer", "bearer", "BEARER"]),
        _chars(BEARER_CHARS, 8, 40),
        st.sampled_from(["", "=", "=="]),
    ),
    "URL_SECRET_PARAM": st.builds(
        lambda sep, name, value: f"{sep}{name}={value}",
        st.sampled_from("?&"),
        st.sampled_from(["key", "api_key", "apikey", "token", "access_token"]),
        _chars(string.ascii_letters + string.digits + "-._~%+/", 8, 40),
    ),
    "PRIVATE_KEY": _private_key(),
    "EMAIL": st.builds(
        lambda local, domain, tld: f"{local}@{domain}.{tld}",
        _chars(string.ascii_lowercase + string.digits + "._", 3, 20),
        _chars(string.ascii_lowercase + string.digits, 3, 15),
        _chars(string.ascii_lowercase, 2, 6),
    ),
    "VN_PHONE": st.builds(
        lambda country, prefix, rest: f"{country}{prefix}{rest}",
        st.sampled_from(["0", "+84"]),
        st.sampled_from(VN_PHONE_PREFIX),
        _chars(string.digits, 7),
    ),
    "VN_CCCD": st.builds(
        lambda label, sep, digits: f"{label}{sep}{digits}",
        st.sampled_from(["CCCD", "CMND", "cccd", "cmnd", "căn cước"]),
        st.sampled_from([": ", " ", ":"]),
        _chars(string.digits, 9, 12),
    ),
    "CREDIT_CARD": st.builds(_luhn_card, _chars(string.digits, 15), st.sampled_from(["", " ", "-"])),
}


def test_one_strategy_exists_for_every_dlp_pattern() -> None:
    assert set(SECRET_STRATEGIES) == set(ZeroTrustDLP.PATTERNS)


def _secret_core(entity: str, secret: str) -> str:
    """The part the pattern captures as the value: the label of an ID card or a URL param is not secret."""
    if entity == "VN_CCCD":
        return "".join(ch for ch in secret if ch.isdigit())
    if entity == "URL_SECRET_PARAM":
        return secret.split("=", 1)[1]
    return secret


@pytest.mark.parametrize("entity", sorted(SECRET_STRATEGIES))
def test_generated_secret_is_never_left_whole(entity: str) -> None:
    @settings(max_examples=MAX_EXAMPLES, deadline=None)
    @given(secret=SECRET_STRATEGIES[entity], prefix=st.text(max_size=40), suffix=st.text(max_size=40))
    def run(secret: str, prefix: str, suffix: str) -> None:
        core = _secret_core(entity, secret)
        assume(core not in prefix and core not in suffix)
        text = f"{prefix} {secret} {suffix}"
        result = ZeroTrustDLP().sanitize(text)
        assert core not in result.clean_text, f"{entity}: {secret!r} survived in {result.clean_text!r}"
        assert result.has_violations

    run()


@pytest.mark.parametrize("entity", sorted(SECRET_STRATEGIES))
def test_sanitize_idempotent_on_generated_text(entity: str) -> None:
    """Property 10 (DLP is idempotent), generated instead of fixed samples (design V4)."""

    @settings(max_examples=MAX_EXAMPLES, deadline=None)
    @given(secret=SECRET_STRATEGIES[entity], prefix=st.text(max_size=40), suffix=st.text(max_size=40))
    def run(secret: str, prefix: str, suffix: str) -> None:
        dlp = ZeroTrustDLP()
        once = dlp.sanitize(f"{prefix} {secret} {suffix}").clean_text
        assert dlp.sanitize(once).clean_text == once
        assert sanitize_data(once) == once

    run()


# ---- BL-09: keys ending in '-' (the property above hits this only by chance: 1 key in 64) -------
# The key patterns used to end with `\b`; after a final '-' there is no word boundary, so the whole key
# stayed in the text. These fixed examples make the case deterministic.
@pytest.mark.parametrize(
    ("key", "entity"),
    [
        ("AIza" + "a" * 34 + "-", "GEMINI_API_KEY"),
        ("AQ." + "a" * 39 + "-", "GEMINI_API_KEY"),
        ("AQ." + "a" * 50 + "-", "GEMINI_API_KEY"),
        ("sk-" + "a" * 20 + "-", "OPENAI_API_KEY"),
        ("sk-" + "a" * 20 + "--", "OPENAI_API_KEY"),
    ],
    ids=["AIza_hyphen", "AQ_hyphen", "AQ_long_hyphen", "sk_hyphen", "sk_double_hyphen"],
)
def test_key_ending_in_hyphen_is_fully_redacted(key: str, entity: str) -> None:
    for tail in (" end", "", "\n", ")"):
        clean = ZeroTrustDLP().sanitize(f"key {key}{tail}").clean_text
        assert key not in clean
        assert f"[REDACTED_{entity}]" in clean
        assert f"[REDACTED_{entity}]-" not in clean, "no character of the key may remain"


# ---- 16.3: text no pattern can match comes back byte for byte -----------------------------
# Why this alphabet: every pattern needs at least one character the alphabet does not have.
#  digits ........ VN_PHONE, VN_CCCD, CREDIT_CARD (and the digit part of every key)
#  '@' ........... EMAIL;   '?' and '&' ... URL_SECRET_PARAM;   '-' and '_' ... sk-, ghp_, PRIVATE KEY
#  upper case .... AIza, AQ., AKIA/ABIA/ACCA/ASIA, 'Bearer' needs the letter 'e' (case-insensitive rule)
# Lower-case letters without 'e', space, newline and a few punctuation marks remain.
SAFE_ALPHABET = "abcdfghijklmnopqrstuvwxyz ,.;!\nàáảãạăâđôơư"


@settings(max_examples=MAX_EXAMPLES, deadline=None)
@given(text=st.text(alphabet=SAFE_ALPHABET, max_size=200))
def test_text_from_non_matching_alphabet_is_returned_verbatim(text: str) -> None:
    result = ZeroTrustDLP().sanitize(text)
    assert result.clean_text == text
    assert result.redacted_count == 0
    assert sanitize_data(text) == text


# ---- 16.10: every pattern finishes within 1 s on 10,000 repeated characters -------------------
# One measurement per (pattern, input). Inputs: single characters repeated, including the first
# character of every prefix the patterns look for, plus a few repeated units that make a pattern
# start a match at many positions (the worst inputs found when probing, e.g. "a." for EMAIL).
REPEAT_LENGTH = 10_000
TIME_BUDGET_S = 1.0
REPEATED_CHARS = [
    "A", "s", "g", "B", "b", "?", "&", "-", "+", "0", "C", "c",  # first character of each prefix
    "a", "Z", "9", " ", "\n", ".", "@", "_", "=", "/",  # word, space, separators
]
REPEATED_UNITS = ["a.", "a-", "0-", "a@", "sk-", "AQ.", "ghp_", "AKIA", "Bearer ", "?key=", "+84", "CCCD ",
                  "-----BEGIN PRIVATE KEY-----"]  # fmt: skip


def _repeated_inputs() -> list[tuple[str, str]]:
    cases = [(f"char_{ord(ch):04x}", ch * REPEAT_LENGTH) for ch in REPEATED_CHARS]
    for unit in REPEATED_UNITS:
        text = (unit * (REPEAT_LENGTH // len(unit) + 1))[:REPEAT_LENGTH]
        cases.append((f"unit_{unit.strip()[:12]}", text))
    return cases


REPEATED_INPUTS = _repeated_inputs()


@pytest.mark.parametrize("entity", sorted(ZeroTrustDLP.PATTERNS))
@pytest.mark.parametrize(("label", "text"), REPEATED_INPUTS, ids=[c[0] for c in REPEATED_INPUTS])
def test_each_dlp_pattern_finishes_within_1s_on_10k_repeated_chars(entity: str, label: str, text: str) -> None:
    assert len(text) == REPEAT_LENGTH
    dlp = ZeroTrustDLP()
    dlp.patterns = {entity: ZeroTrustDLP.PATTERNS[entity]}  # measure this pattern alone, with its replacement
    start = time.perf_counter()
    dlp.sanitize(text)
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"{entity} on {label}: {elapsed:.3f} s"


# ---- BL-12: EMAIL used to be quadratic (80k chars of "a." took 5.4 s) ---------------------------
LONG_LENGTH = 80_000
EMAIL_ADVERSARIAL = {
    "unit_a.": lambda n: ("a." * n)[:n],
    "unit_a-": lambda n: ("a-" * n)[:n],
    "unit_0-": lambda n: ("0-" * n)[:n],
    "unit_a+": lambda n: ("a+" * n)[:n],
    "dots_then_at": lambda n: ("a." * n)[: n - 1] + "@",
    "at_then_dots": lambda n: "a@" + ("b." * n)[: n - 2],
    "at_then_tld_digit": lambda n: "a@b." + "c" * (n - 5) + "1",
    "unit_a@b.cc1.": lambda n: ("a@b.cc1." * n)[:n],
}


@pytest.mark.parametrize("label", sorted(EMAIL_ADVERSARIAL))
def test_email_pattern_is_linear_on_80k_adversarial_input(label: str) -> None:
    text = EMAIL_ADVERSARIAL[label](LONG_LENGTH)
    assert len(text) == LONG_LENGTH
    dlp = ZeroTrustDLP()
    dlp.patterns = {"EMAIL": ZeroTrustDLP.PATTERNS["EMAIL"]}
    start = time.perf_counter()
    dlp.sanitize(text)
    elapsed = time.perf_counter() - start
    assert elapsed < TIME_BUDGET_S, f"EMAIL on {label} ({LONG_LENGTH} chars): {elapsed:.3f} s"


@pytest.mark.parametrize(
    "email",
    [
        "x" * 64 + "@example.com",  # local part at its RFC limit
        "first.last+tag@sub.example.co.uk",
        "a@" + "d" * 63 + ".com",  # label at its DNS limit
        "user@" + ".".join(["abcdefghi"] * 24) + ".org",  # long domain, many labels
        "n.t.nhan_98%x@fpt.com.vn",
    ],
    ids=["local_64", "plus_tag_multi_label", "label_63", "domain_long", "symbols"],
)
def test_valid_email_is_still_fully_redacted(email: str) -> None:
    clean = ZeroTrustDLP().sanitize(f"contact {email} today").clean_text
    assert clean == "contact [REDACTED_EMAIL] today"
