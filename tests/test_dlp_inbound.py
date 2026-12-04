"""Requirement 8 (D14): DLP at the inbound boundary, before anything is stored."""
from __future__ import annotations

import itertools

import pytest
from pydantic import BaseModel

from luna.core.security.dlp import ZeroTrustDLP, sanitize_data, sanitize_model
from tests.dlp_samples import DLP_SAMPLES, SAMPLE_IDS

# ---- 11.1 -------------------------------------------------------------------------------

COMBOS = [" | ".join(s[1] for s in pair) for pair in itertools.combinations(DLP_SAMPLES, 2)]
COMBOS.append("\n".join(s[1] for s in DLP_SAMPLES))


@pytest.mark.parametrize("text", [s[1] for s in DLP_SAMPLES], ids=SAMPLE_IDS)
def test_property10_sanitize_is_idempotent_per_pattern(text: str) -> None:
    dlp = ZeroTrustDLP()
    once = dlp.sanitize(text).clean_text
    assert dlp.sanitize(once).clean_text == once
    assert sanitize_data(sanitize_data(text)) == sanitize_data(text)


@pytest.mark.parametrize("text", COMBOS, ids=[f"combo{i}" for i in range(len(COMBOS))])
def test_property10_sanitize_is_idempotent_on_combinations(text: str) -> None:
    dlp = ZeroTrustDLP()
    once = dlp.sanitize(text).clean_text
    assert dlp.sanitize(once).clean_text == once


def test_property10_samples_cover_every_pattern() -> None:
    dlp = ZeroTrustDLP()
    hit = {item.entity_type for _, text, _ in DLP_SAMPLES for item in dlp.sanitize(text).items}
    assert hit == set(ZeroTrustDLP.PATTERNS)


def test_sanitize_data_handles_nested_structures() -> None:
    secret = DLP_SAMPLES[6][1]
    data = {"a": [secret, {"b": (secret, 3)}], "n": 1.5, "none": None, "flag": True, "keep": "plain"}
    out = sanitize_data(data)
    flat = repr(out)
    assert secret not in flat
    assert out["n"] == 1.5 and out["none"] is None and out["flag"] is True and out["keep"] == "plain"
    assert isinstance(out["a"][1]["b"], tuple) and out["a"][1]["b"][1] == 3

    class M(BaseModel):
        title: str
        items: list[str]
        meta: dict[str, str]

    model = sanitize_model(M(title=secret, items=["x", secret], meta={"k": secret}))
    assert isinstance(model, M)
    assert secret not in model.model_dump_json()


def test_legacy_helpers_delegate_to_core(monkeypatch) -> None:
    import luna.adapters.mcp.security as mcp_security
    from luna import cli

    calls: list[str] = []

    def spy(value, dlp=None):
        calls.append("core")
        return "CLEANED"

    monkeypatch.setattr(cli, "sanitize_data", spy)
    monkeypatch.setattr(mcp_security, "sanitize_data", spy)
    assert cli._dlp_sanitize_data({"x": "y"}, ZeroTrustDLP()) == "CLEANED"
    assert mcp_security.sanitize_for_mcp(["y"], ZeroTrustDLP()) == "CLEANED"
    assert calls == ["core", "core"]
