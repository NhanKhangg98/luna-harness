"""Producer vs Reviewer model independence (pure function, no adapter imports).

Moved out of `luna.adapters.llm.tiering.ModelTierRegistry` so agents can classify model
diversity without importing an adapter (Requirement 18.3). The registry keeps a
delegating `classify_model_diversity` for existing callers.

Addresses Pain Points: Q-05 (sycophancy / self-preference bias).
"""

from luna.core.ports.llm import BaseLLMProvider


def classify_model_diversity(
    producer_llm: BaseLLMProvider,
    reviewer_llm: BaseLLMProvider,
) -> dict[str, object]:
    """Transparently classifies Producer vs Reviewer model independence (addresses Q-05)."""
    p_cls = producer_llm.__class__.__name__
    r_cls = reviewer_llm.__class__.__name__
    p_model = str(getattr(producer_llm, "model", p_cls))
    r_model = str(getattr(reviewer_llm, "model", r_cls))

    if p_cls != r_cls:
        level = "cross_vendor"
        warning = ""
    elif p_model != r_model:
        level = "same_family_cross_tier"
        warning = ""
    else:
        level = "same_model_self_review"
        warning = (
            f"Cảnh báo Q-05: Producer và Reviewer đang dùng chung model ({p_model}). "
            "Nguy cơ tự thiên vị (self-preference bias). Hãy bật paid tier hoặc cấu hình LUNA_REVIEWER_PROVIDER khác."
        )

    return {
        "producer": f"{p_cls}:{p_model}",
        "reviewer": f"{r_cls}:{r_model}",
        "diversity_level": level,
        "is_same_model": level == "same_model_self_review",
        "warning": warning,
    }
