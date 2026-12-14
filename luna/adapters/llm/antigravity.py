"""Antigravity Native LLM Provider Adapter.

Enables Luna Harness to leverage the host Antigravity IDE agent environment
directly without requiring external API keys.
"""

import json
from pathlib import Path
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from luna.core.errors import LLMCallError
from luna.core.ports.llm import BaseLLMProvider
from luna.core.security.dlp import ZeroTrustDLP
from luna.settings import LunaSettings
from luna.settings_context import current as current_settings

T = TypeVar("T", bound=BaseModel)
_dlp = ZeroTrustDLP()


class AntigravityNativeProvider(BaseLLMProvider):
    """Native Provider bridging Luna with Antigravity's active AI session.

    Security & Integrity Invariant (Fail-Closed — C1 & C2):
    - By default (`allow_demo_fallback=False`), raises `LLMCallError` (a `RuntimeError`) if neither
      `.luna/bridge.json` nor `LUNA_NATIVE_*` env payload is supplied.
    - Never silently fabricates fake VietQR specs or benchmark keyword-cheating answers.
    - Synthetic demo fixtures are ONLY returned when `allow_demo_fallback=True` (CLI `--offline-demo`),
      and callers must tag resulting sessions with `synthetic=True`.
    """

    def __init__(
        self,
        bridge_file: Path | None = None,
        allow_demo_fallback: bool = False,
        settings: LunaSettings | None = None,
    ) -> None:
        self._settings = settings
        self.bridge_file = bridge_file or self._env().luna_bridge_file
        self.allow_demo_fallback = allow_demo_fallback
        self.model = "antigravity-native-demo" if allow_demo_fallback else "antigravity-native-bridge"

    def _env(self) -> LunaSettings:
        """Injected settings, else the process environment read now (the payload may be set after construction)."""
        return self._settings or current_settings()

    @property
    def is_synthetic(self) -> bool:
        return self.allow_demo_fallback

    def generate_sync(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        """Synchronously reads generation from native environment or bridge."""
        if not self.allow_demo_fallback:
            safe_bridge = _dlp.sanitize(str(self.bridge_file)).clean_text
            if self.bridge_file.is_file():
                try:
                    content = self.bridge_file.read_text(encoding="utf-8")
                    data = json.loads(content)
                    if isinstance(data, str):
                        return data
                    if isinstance(data, dict) and "response" in data:
                        return str(data["response"])
                except (json.JSONDecodeError, UnicodeDecodeError, OSError) as err:
                    safe_err = _dlp.sanitize(str(err)).clean_text
                    raise LLMCallError(
                        f"Failed to read Antigravity bridge file {safe_bridge}: {safe_err}",
                        details={"provider": "antigravity", "reason": "BRIDGE_READ_FAILED"},
                    ) from err

            env_payload = self._env().luna_native_response
            if env_payload:
                return env_payload

            raise LLMCallError(
                "AntigravityNativeProvider (fail-closed): no data found from the bridge "
                f"({safe_bridge}) or the LUNA_NATIVE_RESPONSE variable.\n"
                "Set GEMINI_API_KEY, provide a real bridge file, or pass --offline-demo for a trial run.",
                details={"provider": "antigravity", "reason": "BRIDGE_UNAVAILABLE"},
            )

        return (
            "[SYNTHETIC_DEMO_OUTPUT] Chế độ --offline-demo đang bật. "
            "Đây là phản hồi mô phỏng, không phản ánh năng lực model thật và không được dùng cho benchmark hay dataset."
        )

    async def generate(
        self,
        prompt: str,
        system_prompt: str | None = None,
        temperature: float = 0.2,
        max_tokens: int = 4096,
    ) -> str:
        return self.generate_sync(prompt, system_prompt, temperature, max_tokens)

    async def generate_structured(
        self,
        prompt: str,
        schema: type[T],
        system_prompt: str | None = None,
        temperature: float = 0.1,
    ) -> T:
        """Resolves structured output from the Antigravity session or bridge (fail-closed by default)."""
        if not self.allow_demo_fallback:
            safe_bridge = _dlp.sanitize(str(self.bridge_file)).clean_text
            if self.bridge_file.is_file():
                try:
                    content = self.bridge_file.read_text(encoding="utf-8")
                    data = json.loads(content)
                    return schema.model_validate(data)
                except (OSError, UnicodeDecodeError) as err:
                    safe_err = _dlp.sanitize(str(err)).clean_text
                    raise LLMCallError(
                        f"Failed to read Antigravity bridge file {safe_bridge}: {safe_err}",
                        details={"provider": "antigravity", "schema": schema.__name__, "reason": "BRIDGE_READ_FAILED"},
                    ) from err
                except (ValidationError, json.JSONDecodeError) as err:
                    safe_err = _dlp.sanitize(str(err)).clean_text
                    raise LLMCallError(
                        f"Failed to validate Antigravity bridge payload against {schema.__name__}: {safe_err}",
                        details={"provider": "antigravity", "schema": schema.__name__, "reason": "SCHEMA_MISMATCH"},
                    ) from err

            env_payload = self._env().luna_native_payload
            if env_payload:
                try:
                    data = json.loads(env_payload)
                    return schema.model_validate(data)
                except (ValidationError, json.JSONDecodeError) as err:
                    safe_err = _dlp.sanitize(str(err)).clean_text
                    raise LLMCallError(
                        f"Failed to parse LUNA_NATIVE_PAYLOAD against {schema.__name__}: {safe_err}",
                        details={"provider": "antigravity", "schema": schema.__name__, "reason": "SCHEMA_MISMATCH"},
                    ) from err

            raise LLMCallError(
                f"AntigravityNativeProvider (fail-closed): no payload for schema {schema.__name__}.\n"
                f"Fake data is never returned automatically. Provide GEMINI_API_KEY, {safe_bridge}, "
                "LUNA_NATIVE_PAYLOAD, or run explicitly with --offline-demo.",
                details={"provider": "antigravity", "schema": schema.__name__, "reason": "BRIDGE_UNAVAILABLE"},
            )

        # The sample payload is chosen by schema class NAME so this adapter imports nothing from
        # `luna.agents` (Requirement 18.4, D24). The reviewer payloads are plain dicts validated
        # by the schema the caller passed in.
        from luna.phases.b0_intake.models import DimensionScore, IntakeVerdict
        from luna.phases.b0_planning.models import APIContract, PlanTask

        schema_name = schema.__name__

        if schema_name == "IntakeAnalysisResult":
            return schema(
                topic="[SYNTHETIC DEMO] VietQR Dynamic Payment Gateway",
                dimensions=[
                    DimensionScore(dimension_key="scope_context", dimension_name="Scope & Context", score=4.5, captured=["[DEMO] E-Commerce", "[DEMO] VietQR"], gaps=[]),
                    DimensionScore(dimension_key="business_flow", dimension_name="Business Flow", score=4.2, captured=["[DEMO] Payment generation", "[DEMO] Webhook verification"], gaps=[]),
                    DimensionScore(dimension_key="data_validation", dimension_name="Data & Validation", score=4.5, captured=["[DEMO] Amount boundaries", "[DEMO] HMAC-SHA256"], gaps=[]),
                    DimensionScore(dimension_key="integration_api", dimension_name="Integration & API", score=4.0, captured=["[DEMO] Banking Webhook API"], gaps=[]),
                    DimensionScore(dimension_key="security_nfr", dimension_name="Security & NFR", score=4.5, captured=["[DEMO] Zero PII leak", "[DEMO] Idempotency"], gaps=[]),
                    DimensionScore(dimension_key="ui_behavior", dimension_name="UI Behavior", score=4.0, captured=["[DEMO] QR code display"], gaps=[]),
                ],
                weighted_score=4.3,
                verdict=IntakeVerdict.PASS,
                follow_up_questions=[],
                next_steps=["[SYNTHETIC DEMO] Tiến hành thiết kế kiến trúc kỹ thuật B0 Planning"],
            )

        if schema_name == "PlanningSpec":
            return schema(
                feature_name="[SYNTHETIC DEMO] VietQR Payment Gateway",
                architecture_overview="[SYNTHETIC DEMO] Hexagonal Architecture with isolated Payment Adapter, Webhook Controller, and Core Ledger.",
                api_contracts=[
                    APIContract(method="POST", endpoint="/api/v1/payments/vietqr", description="[DEMO] Tạo QR động thanh toán đơn hàng", request_fields=["order_id", "amount", "customer_name"], response_fields=["qr_code_data", "qr_url", "expire_at"], error_codes=["400", "422", "500"]),
                    APIContract(method="POST", endpoint="/api/v1/payments/webhook", description="[DEMO] Nhận callback thanh toán từ ngân hàng", request_fields=["transaction_id", "amount", "signature"], response_fields=["status"], error_codes=["400", "401", "500"]),
                ],
                data_model_changes=[],
                tasks_breakdown=[
                    PlanTask(task_id="TASK-01", title="[DEMO] Implement HMAC-SHA256 Signature Validator", layer="core", dependencies=[], acceptance_criteria=["Must reject invalid signatures with 401"]),
                    PlanTask(task_id="TASK-02", title="[DEMO] Implement Webhook Idempotency Lock", layer="api", dependencies=["TASK-01"], acceptance_criteria=["Prevent double-spend on duplicate webhooks"]),
                ],
                edge_cases=["[DEMO] Webhook đến trễ sau khi đơn hàng hết hạn"],
                definition_of_done=["[DEMO] 100% unit tests pass"],
            )

        if schema_name == "ReviewVerdict":
            return schema.model_validate(
                {
                    "reviewer": "SyntheticDemoReviewer",
                    "target_artifact": "Intake Specification",
                    "approved": True,
                    "score": 4.5,
                    "critical_findings": [],
                    "recommendations": ["[SYNTHETIC DEMO] Dữ liệu mô phỏng offline."],
                }
            )

        if schema_name == "PlanningReviewVerdict":
            return schema.model_validate(
                {
                    "approved": True,
                    "score": 4.6,
                    "architectural_risks": [],
                    "missing_edge_cases": [],
                    "recommendations": ["[SYNTHETIC DEMO] Dữ liệu mô phỏng offline."],
                }
            )

        raise LLMCallError(
            f"AntigravityNativeProvider: no demo fixture found for schema {schema.__name__}.",
            details={"provider": "antigravity", "schema": schema.__name__, "reason": "NO_DEMO_FIXTURE"},
        )
