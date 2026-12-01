"""API Endpoint Discovery Engine via OpenAPI and AST Introspection.

Addresses:
- Q-06: Accurate discovery of live API contracts without hardcoded assumptions
"""

import ast
from pathlib import Path
from typing import Any

import httpx

from luna.execution.models import APIEndpointSpec


class OpenAPIScanner:
    """Discovers API surface via live OpenAPI schema or static code AST inspection."""

    @classmethod
    def from_openapi_schema(cls, schema: dict[str, Any]) -> list[APIEndpointSpec]:
        """Parses standard OpenAPI 3.x schema dictionary into normalized endpoint specs."""
        endpoints: list[APIEndpointSpec] = []
        paths = schema.get("paths", {})
        root_security = schema.get("security") or []

        for path, path_item in paths.items():
            for method, operation in path_item.items():
                if method.lower() not in ("get", "post", "put", "delete", "patch"):
                    continue

                summary = operation.get("summary") or operation.get("description") or ""
                params = operation.get("parameters", [])
                request_body = operation.get("requestBody", {})
                responses = [int(code) for code in operation.get("responses", {}) if code.isdigit()]
                op_security = operation.get("security") if "security" in operation else root_security
                requires_auth = bool(op_security)

                endpoints.append(
                    APIEndpointSpec(
                        method=method.upper(),
                        path=path,
                        summary=summary,
                        parameters=params,
                        request_body_schema=request_body,
                        response_codes=responses or [200],
                        requires_auth=requires_auth,
                    )
                )

        return endpoints

    @classmethod
    def fetch_live_openapi(cls, base_url: str, timeout: float = 3.0) -> list[APIEndpointSpec]:
        """Probes live running server at /openapi.json."""
        url = f"{base_url.rstrip('/')}/openapi.json"
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                resp = client.get(url)
                if resp.status_code == 200:
                    return cls.from_openapi_schema(resp.json())
        except (httpx.RequestError, httpx.HTTPStatusError):
            pass
        return []

    @classmethod
    def inspect_python_routes(cls, file_path: Path) -> list[APIEndpointSpec]:
        """Statically inspects Python code for FastAPI/Flask route decorators."""
        if not file_path.is_file():
            return []

        endpoints: list[APIEndpointSpec] = []
        try:
            code = file_path.read_text(encoding="utf-8")
            tree = ast.parse(code)

            for node in ast.walk(tree):
                if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                    for decorator in node.decorator_list:
                        # Match @app.get("/path") or @router.post("/path")
                        if isinstance(decorator, ast.Call) and isinstance(decorator.func, ast.Attribute):
                            method_name = decorator.func.attr.upper()
                            if method_name in ("GET", "POST", "PUT", "DELETE", "PATCH"):
                                path_val = "/"
                                if decorator.args and isinstance(decorator.args[0], ast.Constant):
                                    path_val = str(decorator.args[0].value)

                                docstring = ast.get_docstring(node) or node.name
                                endpoints.append(
                                    APIEndpointSpec(
                                        method=method_name,
                                        path=path_val,
                                        summary=docstring.splitlines()[0] if docstring else node.name,
                                        response_codes=[200],
                                    )
                                )
        except (SyntaxError, OSError):
            pass

        return endpoints
