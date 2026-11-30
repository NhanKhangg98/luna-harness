"""Business QA & User Experience Adversarial Agent.

Specializes in:
- Ergonomics & Vietnamese diacritics, unicode quirks
- Missing fields, double submits, currency comma/dot confusion
- Business logic boundary states
Addresses:
- Q-01: Boundary value error
- Q-02: Ergonomic / Case sensitivity bug
- Business reputation preservation
"""

from typing import Any

from luna.adapters.llm.base import BaseLLMProvider
from luna.adapters.llm.tiering import AgentRole, ModelTierRegistry
from luna.agents.base import BaseAgent
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.execution.models import (
    AdversarialPersona,
    APIEndpointSpec,
    AttackRiskSeverity,
    HTTPTestScenario,
)


class BusinessQAAgent(BaseAgent):
    """Generates user-centric and ergonomic boundary test scenarios against API specifications."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
    ) -> None:
        resolved_llm = llm or ModelTierRegistry.get_provider_for_role(AgentRole.REVIEWER)
        super().__init__(
            name="BusinessQAAgent",
            role="Lead Business QA & End-User Experience Tester",
            llm=resolved_llm,
            event_bus=event_bus,
            watchdog=watchdog,
        )

    async def execute(self, payload: dict[str, Any], session_id: str) -> list[HTTPTestScenario]:
        """Runs isolated generation of business and ergonomic test scenarios."""
        return self.generate_scenarios_sync(payload.get("endpoints", []))

    def generate_scenarios_sync(self, endpoints: list[APIEndpointSpec]) -> list[HTTPTestScenario]:
        """Generates exhaustive business and ergonomic scenarios deterministically."""
        scenarios: list[HTTPTestScenario] = []

        for ep in endpoints:
            clean_path = ep.path
            method = ep.method.upper()
            is_protected = any(term in clean_path.lower() for term in ("admin", "auth", "private", "secure", "internal", "manage"))
            default_headers = {"Authorization": "Bearer luna-test-token"} if is_protected else {}

            # 1. Happy Path baseline
            default_body = (
                {"name": "Nguyễn Văn A", "amount": 50000, "note": "Luna Happy Path", "transaction_id": "TX_LUNA_001"}
                if method in ("POST", "PUT", "PATCH")
                else None
            )
            scenarios.append(
                HTTPTestScenario(
                    scenario_id=f"BQA_HAPPY_{method}_{clean_path}",
                    persona=AdversarialPersona.BUSINESS_QA,
                    method=method,
                    path=clean_path,
                    headers=default_headers,
                    body=default_body,
                    expected_status_codes=[200, 201, 204],
                    severity_if_failed=AttackRiskSeverity.REPUTATION_DISASTER,
                    description=f"Happy path baseline call to {method} {clean_path}",
                    rationale="Hệ thống bắt buộc phải phản hồi thành công với payload tiêu chuẩn.",
                )
            )

            # 2. Vietnamese Unicode & Diacritics Ergonomics
            if method in ("POST", "PUT", "PATCH"):
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"BQA_VN_UNICODE_{method}_{clean_path}",
                        persona=AdversarialPersona.BUSINESS_QA,
                        method=method,
                        path=clean_path,
                        body={"name": "Nguyễn Văn  A \u200b💳", "note": "Thanh toán đơn hàng số 123 — đã trừ thuế"},
                        expected_status_codes=[200, 201, 400, 422],
                        severity_if_failed=AttackRiskSeverity.REPUTATION_DISASTER,
                        description="Nhập họ tên tiếng Việt có dấu, khoảng trắng kép, zero-width space và emoji",
                        rationale="Tuyệt đối không được crash 500 hay làm hỏng font tiếng Việt của khách.",
                    )
                )

                # 3. Currency Comma / Dot Format Confusion
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"BQA_CURRENCY_FORMAT_{method}_{clean_path}",
                        persona=AdversarialPersona.BUSINESS_QA,
                        method=method,
                        path=clean_path,
                        body={"amount": "50,000.00", "currency": "VND"},
                        expected_status_codes=[200, 201, 400, 422],
                        severity_if_failed=AttackRiskSeverity.REPUTATION_DISASTER,
                        description="Gửi số tiền có dấu phẩy ngăn cách hàng nghìn (kiểu Mỹ 50,000.00)",
                        rationale="Không được parse nhầm 50.000 thành 50 đồng gây thâm hụt tiền.",
                    )
                )

                # 4. Missing Mandatory Payload (Expect clean 400/422, NEVER 500)
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"BQA_MISSING_FIELDS_{method}_{clean_path}",
                        persona=AdversarialPersona.BUSINESS_QA,
                        method=method,
                        path=clean_path,
                        body={},
                        expected_status_codes=[400, 422],
                        severity_if_failed=AttackRiskSeverity.ERGONOMIC_DEFECT,
                        description="Gửi body rỗng {} vào endpoint yêu cầu dữ liệu",
                        rationale="Phải bắt lỗi validation 400/422 sạch sẽ, cấm ném lỗi 500 ra ngoài.",
                    )
                )

                # 5. Negative Amount & Numeric Zero Boundary
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"BQA_NUMERIC_BOUNDARY_{method}_{clean_path}",
                        persona=AdversarialPersona.BUSINESS_QA,
                        method=method,
                        path=clean_path,
                        body={"amount": -50000, "quantity": 0},
                        expected_status_codes=[400, 422],
                        severity_if_failed=AttackRiskSeverity.REPUTATION_DISASTER,
                        description="Gửi số tiền âm (-50000) hoặc số lượng bằng 0",
                        rationale="Ràng buộc bất biến: Nghiêm cấm nhận số tiền âm gây rút tiền khống.",
                    )
                )

        return scenarios
