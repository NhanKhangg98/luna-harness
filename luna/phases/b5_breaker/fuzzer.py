"""Ergonomic and ISTQB Boundary Value Fuzzing Engine.

Addresses:
- Q-01: Boundary value error (Min/Max/Edge conditions overlooked)
- Q-02: Ergonomic / Case sensitivity bug (Upper/Lower/Whitespace unhandled)
- Q-06: Green bar illusion (Unhandled runtime exceptions on malformed input)
"""

import inspect
from collections.abc import Callable
from typing import Any

from pydantic import ValidationError

from luna.core.watchdog import WatchdogTimeoutError, WatchdogTimer
from luna.phases.b5_breaker.models import FuzzCase, FuzzExecutionResult, FuzzType


class ErgonomicFuzzer:
    """Generates and executes adversarial test suites against functions and data models."""

    @classmethod
    def generate_string_cases(cls, field_name: str, base_value: str = "DEV") -> list[FuzzCase]:
        """Produces case-sensitivity, whitespace, extreme boundary, and injection payloads."""
        cases: list[FuzzCase] = []

        # 1. Ergonomic Case Variations (Q-02)
        cases.extend([
            FuzzCase(
                case_id=f"case_upper_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_CASE,
                payload=base_value.upper(),
                description="Toàn bộ chữ hoa (UPPERCASE)",
            ),
            FuzzCase(
                case_id=f"case_lower_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_CASE,
                payload=base_value.lower(),
                description="Toàn bộ chữ thường (lowercase)",
            ),
            FuzzCase(
                case_id=f"case_title_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_CASE,
                payload=base_value.capitalize(),
                description="Viết hoa chữ cái đầu (Titlecase)",
            ),
        ])

        # 2. Ergonomic Whitespace Variations (Q-02)
        cases.extend([
            FuzzCase(
                case_id=f"space_leading_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_WHITESPACE,
                payload=f"  {base_value}",
                description="Khoảng trắng ở đầu chuỗi (Leading whitespace)",
            ),
            FuzzCase(
                case_id=f"space_trailing_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_WHITESPACE,
                payload=f"{base_value}  ",
                description="Khoảng trắng ở cuối chuỗi (Trailing whitespace)",
            ),
            FuzzCase(
                case_id=f"space_tab_newline_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.ERGONOMIC_WHITESPACE,
                payload=f"\t{base_value}\n",
                description="Tab và ký tự xuống dòng bao quanh",
            ),
        ])

        # 3. String Boundary & Unusual Characters (Q-01)
        cases.extend([
            FuzzCase(
                case_id=f"boundary_empty_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_STRING,
                payload="",
                description="Chuỗi rỗng (Empty string)",
            ),
            FuzzCase(
                case_id=f"boundary_spaces_only_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_STRING,
                payload="   ",
                description="Chuỗi chỉ chứa khoảng trắng",
            ),
            FuzzCase(
                case_id=f"boundary_long_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_STRING,
                payload="A" * 5000,
                description="Chuỗi cực dài (5000 ký tự - Stress test)",
            ),
            FuzzCase(
                case_id=f"boundary_null_byte_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_STRING,
                payload=f"{base_value}\x00extra",
                description="Ký tự Null Byte (\\x00 Injection)",
            ),
            FuzzCase(
                case_id=f"boundary_unicode_emoji_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_STRING,
                payload=f"{base_value} 🚀💳🔥",
                description="Ký tự Unicode & Emoji 4-byte UTF-8",
            ),
        ])

        # 4. Injection Syntax (S-01)
        cases.extend([
            FuzzCase(
                case_id=f"inj_sqli_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.MALICIOUS_INJECTION,
                payload=f"{base_value}' OR '1'='1",
                description="Payload SQL Injection cổ điển",
            ),
            FuzzCase(
                case_id=f"inj_path_traversal_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.MALICIOUS_INJECTION,
                payload="../../etc/passwd",
                description="Path Traversal payload",
            ),
            FuzzCase(
                case_id=f"inj_xss_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.MALICIOUS_INJECTION,
                payload="<script>alert(1)</script>",
                description="XSS Script tag payload",
            ),
        ])

        return cases

    @classmethod
    def generate_numeric_cases(
        cls,
        field_name: str,
        min_val: int = 0,
        max_val: int = 1000000,
    ) -> list[FuzzCase]:
        """Produces 6-point boundary value testing for numeric inputs."""
        cases: list[FuzzCase] = [
            FuzzCase(
                case_id=f"num_min_minus_1_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=min_val - 1,
                description=f"Điểm biên dưới - 1 (min-1 = {min_val - 1})",
            ),
            FuzzCase(
                case_id=f"num_min_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=min_val,
                description=f"Điểm biên dưới (min = {min_val})",
            ),
            FuzzCase(
                case_id=f"num_min_plus_1_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=min_val + 1,
                description=f"Điểm biên dưới + 1 (min+1 = {min_val + 1})",
            ),
            FuzzCase(
                case_id=f"num_max_minus_1_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=max_val - 1,
                description=f"Điểm biên trên - 1 (max-1 = {max_val - 1})",
            ),
            FuzzCase(
                case_id=f"num_max_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=max_val,
                description=f"Điểm biên trên (max = {max_val})",
            ),
            FuzzCase(
                case_id=f"num_max_plus_1_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=max_val + 1,
                description=f"Điểm biên trên + 1 (max+1 = {max_val + 1})",
            ),
            FuzzCase(
                case_id=f"num_zero_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=0,
                description="Giá trị Zero (0)",
            ),
            FuzzCase(
                case_id=f"num_negative_{field_name}",
                target_field=field_name,
                fuzz_type=FuzzType.BOUNDARY_NUMERIC,
                payload=-999999,
                description="Số âm cực đại (-999999)",
            ),
        ]
        return cases

    @classmethod
    def execute_fuzz_on_callable(
        cls,
        func: Callable[..., Any],
        fuzz_cases: list[FuzzCase],
        fixed_kwargs: dict[str, Any] | None = None,
        response_validator: Callable[[FuzzCase, Any], bool] | None = None,
        per_case_timeout_seconds: float | None = None,
    ) -> list[FuzzExecutionResult]:
        """Fires fuzz cases against a target callable with optional behavioral assertion & Watchdog kill."""
        results: list[FuzzExecutionResult] = []
        base_kwargs = fixed_kwargs or {}
        watchdog = WatchdogTimer(default_timeout_seconds=per_case_timeout_seconds) if per_case_timeout_seconds is not None else None

        # Inspect parameter signature
        sig = inspect.signature(func)
        param_names = list(sig.parameters.keys())

        for case in fuzz_cases:
            call_kwargs = dict(base_kwargs)
            target_key = case.target_field if case.target_field in param_names else (param_names[0] if param_names else "val")
            call_kwargs[target_key] = case.payload

            try:
                # Execute target function (in Watchdog-isolated subprocess when timeout is configured)
                if watchdog is not None:
                    return_val = watchdog.run_sync_in_subprocess(
                        func,
                        task_name=f"Fuzz:{case.case_id}",
                        timeout_seconds=per_case_timeout_seconds,
                        kwargs=call_kwargs,
                    )
                else:
                    return_val = func(**call_kwargs)

                if response_validator is not None and not response_validator(case, return_val):
                    results.append(
                        FuzzExecutionResult(
                            case_id=case.case_id,
                            target_field=case.target_field,
                            fuzz_type=case.fuzz_type,
                            payload_repr=repr(case.payload)[:50],
                            passed=False,
                            status="BEHAVIORAL_ASSERTION_FAILED",
                            error_message=f"Hàm không crash nhưng trả về kết quả vi phạm invariant: {repr(return_val)[:80]}",
                        )
                    )
                    continue

                results.append(
                    FuzzExecutionResult(
                        case_id=case.case_id,
                        target_field=case.target_field,
                        fuzz_type=case.fuzz_type,
                        payload_repr=repr(case.payload)[:50],
                        passed=True,
                        status="HANDLED_CLEANLY",
                    )
                )
            except WatchdogTimeoutError as timeout_err:
                results.append(
                    FuzzExecutionResult(
                        case_id=case.case_id,
                        target_field=case.target_field,
                        fuzz_type=case.fuzz_type,
                        payload_repr=repr(case.payload)[:50],
                        passed=False,
                        status="WATCHDOG_TIMEOUT",
                        error_message=str(timeout_err),
                    )
                )
            except (ValueError, ValidationError, AssertionError) as handled_err:
                # Graceful rejection is expected on malformed input (PASS)
                results.append(
                    FuzzExecutionResult(
                        case_id=case.case_id,
                        target_field=case.target_field,
                        fuzz_type=case.fuzz_type,
                        payload_repr=repr(case.payload)[:50],
                        passed=True,
                        status="HANDLED_CLEANLY",
                        error_message=f"Bắt lỗi hợp lệ: {handled_err}",
                    )
                )
            except (IndexError, KeyError, AttributeError, TypeError, ZeroDivisionError) as unhandled_err:
                # Fatal unhandled crash (FAIL - Q-06)
                results.append(
                    FuzzExecutionResult(
                        case_id=case.case_id,
                        target_field=case.target_field,
                        fuzz_type=case.fuzz_type,
                        payload_repr=repr(case.payload)[:50],
                        passed=False,
                        status="UNHANDLED_EXCEPTION",
                        error_message=f"{type(unhandled_err).__name__}: {unhandled_err}",
                    )
                )
            except Exception as fatal_err:  # noqa: BLE001
                results.append(
                    FuzzExecutionResult(
                        case_id=case.case_id,
                        target_field=case.target_field,
                        fuzz_type=case.fuzz_type,
                        payload_repr=repr(case.payload)[:50],
                        passed=False,
                        status="UNHANDLED_EXCEPTION",
                        error_message=f"Fatal {type(fatal_err).__name__}: {fatal_err}",
                    )
                )

        return results
