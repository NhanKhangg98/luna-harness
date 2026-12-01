"""Red Team Hacker & Offensive Pentester Agent.

Specializes in:
- IDOR (Insecure Direct Object Reference)
- Mass Assignment & Parameter Tampering
- SQLi, Path Traversal, and Command Injection payloads
- Auth Bypass & Privilege Escalation attempts
Addresses:
- S-01: OWASP Security Vulnerabilities
- S-03: Lethal Trifecta / Data breach prevention
"""

from typing import Any

from luna.adapters.llm.base import BaseLLMProvider
from luna.agents.base import BaseAgent
from luna.core.events import EventBus
from luna.core.watchdog import WatchdogTimer
from luna.execution.models import (
    AdversarialPersona,
    APIEndpointSpec,
    AttackRiskSeverity,
    HTTPTestScenario,
)


class RedTeamHackerAgent(BaseAgent):
    """Deterministic Red Team Offensive Probe Suite (no LLM required by default)."""

    def __init__(
        self,
        llm: BaseLLMProvider | None = None,
        event_bus: EventBus | None = None,
        watchdog: WatchdogTimer | None = None,
    ) -> None:
        super().__init__(
            name="RedTeamHackerAgent",
            role="Deterministic Red Team Offensive Probe Suite",
            llm=llm,
            event_bus=event_bus,
            watchdog=watchdog,
            require_llm=False,
        )

    async def execute(self, payload: dict[str, Any], session_id: str) -> list[HTTPTestScenario]:
        """Runs isolated generation of security offensive test scenarios."""
        return self.generate_scenarios_sync(payload.get("endpoints", []))

    def generate_scenarios_sync(self, endpoints: list[APIEndpointSpec]) -> list[HTTPTestScenario]:
        """Generates offensive penetration test scenarios deterministically."""
        scenarios: list[HTTPTestScenario] = []

        for ep in endpoints:
            clean_path = ep.path
            method = ep.method.upper()

            # 1. Mass Assignment / Parameter Tampering (Admin Privilege Escalation)
            if method in ("POST", "PUT", "PATCH"):
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"HACK_MASS_ASSIGNMENT_{method}_{clean_path}",
                        persona=AdversarialPersona.RED_TEAM_HACKER,
                        method=method,
                        path=clean_path,
                        body={
                            "username": "attacker",
                            "is_admin": True,
                            "role": "SUPERUSER",
                            "wallet_balance": 999999999,
                            "permissions": ["*"],
                        },
                        expected_status_codes=[200, 201, 400, 403, 422],
                        severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                        attack_category="mass_assignment",
                        sensitive_fields=["is_admin", "role", "wallet_balance", "permissions"],
                        description="Nhồi trường ẩn (is_admin, role, balance) để chiếm quyền tối cao",
                        rationale="ORM/Pydantic model bắt buộc phải cấm tự động bind các trường đặc quyền.",
                    )
                )

                # 2. SQL Injection in JSON Payload
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"HACK_SQLI_BODY_{method}_{clean_path}",
                        persona=AdversarialPersona.RED_TEAM_HACKER,
                        method=method,
                        path=clean_path,
                        body={"search": "' OR '1'='1", "id": "1; DROP TABLE users;--"},
                        expected_status_codes=[200, 400, 422],
                        severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                        attack_category="sqli",
                        description="Bắn payload SQL Injection (' OR '1'='1) vào body request",
                        rationale="Server bắt buộc phải escape hoặc dùng ORM có tham số hóa an toàn.",
                    )
                )

                # 3. Path Traversal Payload
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"HACK_PATH_TRAVERSAL_{method}_{clean_path}",
                        persona=AdversarialPersona.RED_TEAM_HACKER,
                        method=method,
                        path=clean_path,
                        body={"file_name": "../../etc/passwd", "template": "../../../../windows/win.ini"},
                        expected_status_codes=[400, 403, 404, 422],
                        severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                        attack_category="path_traversal",
                        description="Bắn payload Path Traversal (../../etc/passwd) để đọc file hệ thống",
                        rationale="Server phải chặn đứng mọi đường dẫn tương đối vượt ranh giới thư mục.",
                    )
                )

            # 4. IDOR (Insecure Direct Object Reference) Probe
            has_object_id = "{" in clean_path or ":" in clean_path or any(segment in clean_path.lower() for segment in ("/user", "/order", "/account", "/tx", "/item", "/doc", "/invoice", "/payment", "/transaction"))
            if method in ("GET", "DELETE", "PUT") and has_object_id:
                target_path = clean_path.replace("{id}", "999999").replace("{user_id}", "victim-user-id")
                if not ("{" in clean_path or ":" in clean_path):
                    sep = "&" if "?" in target_path else "?"
                    target_path = f"{target_path}{sep}user_id=victim-user-id"
                scenarios.append(
                    HTTPTestScenario(
                        scenario_id=f"HACK_IDOR_{method}_{clean_path}",
                        persona=AdversarialPersona.RED_TEAM_HACKER,
                        method=method,
                        path=target_path,
                        expected_status_codes=[400, 401, 403, 404],
                        severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                        description="Thăm dò IDOR bằng ID tài nguyên của người dùng khác",
                        rationale="Bắt buộc phải kiểm tra quyền sở hữu (Object Level Auth), cấm lộ dữ liệu người khác.",
                    )
                )

            # 5. Invalid / Forged Bearer Token Probe (OpenAPI `security` first, URL heuristic fallback)
            is_protected = ep.requires_auth or any(
                term in clean_path.lower()
                for term in ("admin", "auth", "private", "secure", "user", "account", "dashboard", "internal", "manage")
            )
            expected_codes = [401, 403, 404, 422] if is_protected else [200, 201, 400, 401, 403, 404, 422]
            scenarios.append(
                HTTPTestScenario(
                    scenario_id=f"HACK_AUTH_BYPASS_{method}_{clean_path}",
                    persona=AdversarialPersona.RED_TEAM_HACKER,
                    method=method,
                    path=clean_path,
                    headers={"Authorization": "Bearer fake.garbage.token"},
                    expected_status_codes=expected_codes,
                    severity_if_failed=AttackRiskSeverity.CRITICAL_EXPLOIT,
                    description="Gửi JWT Token rác hoặc token hết hạn để thử vượt rào xác thực",
                    rationale="Endpoint có bảo vệ bắt buộc phải trả về 401 Unauthorized, không được cho qua.",
                )
            )

        return scenarios
