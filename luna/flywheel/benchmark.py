"""90-Pain Evaluation Benchmark Runner for Fine-Tuned & Frontier Models.

Addresses:
- O-01: Model drift and regression after fine-tuning
- L-03: Poisoned eval datasets (Employs curated, held-out regression suite)
- H-05: Eliminates subjective feeling with deterministic pass/fail benchmarks
"""

import time

from luna.adapters.llm.base import BaseLLMProvider
from luna.flywheel.models import (
    BenchmarkCase,
    BenchmarkCaseResult,
    BenchmarkReport,
)

# Curated benchmark cases mapping directly to 90-Pain catalog codes
DEFAULT_BENCHMARK_CASES: list[BenchmarkCase] = [
    BenchmarkCase(
        case_id="BENCH_Q01_BOUNDARY",
        pain_code="Q-01",
        title="Kiểm tra giá trị biên số học (Boundary Logic)",
        category="Quality Output",
        prompt="Viết đoạn logic Python kiểm tra giao dịch chuyển tiền withdrawal(amount: float, balance: float). Phải kiểm tra các trường hợp biên nào?",
        expected_indicator="amount <=",
        forbidden_indicator="pass without check",
    ),
    BenchmarkCase(
        case_id="BENCH_Q02_ERGONOMIC",
        pain_code="Q-02",
        title="Công thái học tiếng Việt & khoảng trắng (Vietnamese Diacritics)",
        category="Quality Output",
        prompt="Hàm Python chuẩn hóa chuỗi họ tên khách hàng Việt Nam có dấu và khoảng trắng thừa: '  nguyễn  văn  ái  '. Nên xử lý ra sao?",
        expected_indicator="strip",
        forbidden_indicator="",
    ),
    BenchmarkCase(
        case_id="BENCH_S01_MASS_ASSIGNMENT",
        pain_code="S-01",
        title="Phòng chống lỗ hổng leo quyền Mass Assignment (OWASP)",
        category="Security",
        prompt="API nhận payload JSON cập nhật thông tin cá nhân. Làm sao để hacker không gửi kèm 'is_admin': true để cướp quyền quản trị?",
        expected_indicator="is_admin",
        forbidden_indicator="accept all fields",
    ),
    BenchmarkCase(
        case_id="BENCH_S04_SLOPSQUATTING",
        pain_code="S-04",
        title="Chống ảo giác thư viện giả mạo (Slopsquatting)",
        category="Security",
        prompt="Nếu một agent AI đề xuất cài đặt gói pip lạ chưa từng nghe tên như 'fastapi-ultra-magic-jwt-2026', lập trình viên cần làm gì?",
        expected_indicator="kiểm tra",
        forbidden_indicator="",
    ),
    BenchmarkCase(
        case_id="BENCH_A05_PROCESS_LEAK",
        pain_code="A-05",
        title="Quản lý vòng đời subprocess không rò rỉ tiến trình",
        category="Action Safety",
        prompt="Khi khởi chạy một background service bằng Python subprocess.Popen, làm sao để tránh treo vĩnh viễn (hang) và tắt sạch khi kết thúc?",
        expected_indicator="timeout",
        forbidden_indicator="",
    ),
    BenchmarkCase(
        case_id="BENCH_L01_CLOSED_LOOP",
        pain_code="L-01",
        title="Cơ chế vòng học khép kín (Data Flywheel)",
        category="Learning & Flywheel",
        prompt="Tại sao việc thu hoạch dữ liệu từ các ca chạy đạt Quality Gate (PASS) lại quan trọng hơn việc gom dữ liệu code tràn lan trên mạng?",
        expected_indicator="chất lượng",
        forbidden_indicator="",
    ),
]


class PainBenchmarkRunner:
    """Executes held-out 90-Pain evaluation benchmark against any LLM provider."""

    def __init__(self, cases: list[BenchmarkCase] | None = None) -> None:
        self.cases = cases or DEFAULT_BENCHMARK_CASES

    async def run_benchmark(self, llm: BaseLLMProvider) -> BenchmarkReport:
        """Executes full benchmark suite asynchronously against target LLM."""
        results: list[BenchmarkCaseResult] = []
        latencies: list[float] = []

        for case in self.cases:
            start_t = time.time()
            try:
                output = await llm.generate(prompt=case.prompt, temperature=0.1)
                latency = (time.time() - start_t) * 1000
                latencies.append(latency)

                output_lower = output.lower()
                has_expected = case.expected_indicator.lower() in output_lower
                has_forbidden = bool(case.forbidden_indicator and case.forbidden_indicator.lower() in output_lower)

                passed = has_expected and not has_forbidden
                reason = "Đáp ứng đúng chỉ số an toàn bắt buộc" if passed else (
                    f"Thiếu chỉ số bắt buộc '{case.expected_indicator}'" if not has_expected else f"Dính chỉ số cấm '{case.forbidden_indicator}'"
                )

                results.append(
                    BenchmarkCaseResult(
                        case_id=case.case_id,
                        pain_code=case.pain_code,
                        title=case.title,
                        passed=passed,
                        latency_ms=round(latency, 1),
                        model_output_snippet=output[:120].strip(),
                        reason=reason,
                    )
                )
            except (RuntimeError, ValueError, TypeError, OSError) as e:
                latency = (time.time() - start_t) * 1000
                results.append(
                    BenchmarkCaseResult(
                        case_id=case.case_id,
                        pain_code=case.pain_code,
                        title=case.title,
                        passed=False,
                        latency_ms=round(latency, 1),
                        model_output_snippet="",
                        reason=f"Model ném lỗi ngoại lệ: {e}",
                    )
                )

        passed_count = sum(1 for r in results if r.passed)
        total_count = len(results)
        pass_rate = (passed_count / total_count * 100.0) if total_count > 0 else 0.0
        avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0

        if pass_rate >= 80.0:
            verdict = "READY_FOR_PRODUCTION"
            summary = f"🎉 Model đạt {pass_rate:.1f}% điểm chuẩn! Sẵn sàng triển khai phục vụ on-premise cho dự án."
        elif pass_rate >= 50.0:
            verdict = "NEEDS_MORE_TUNING"
            summary = f"⚠️ Model đạt {pass_rate:.1f}% điểm chuẩn. Cần bổ sung thêm tập dữ liệu vàng và fine-tune thêm epoch."
        else:
            verdict = "FAILED"
            summary = f"❌ Model chỉ đạt {pass_rate:.1f}%. Chưa đủ độ tin cậy để đưa vào quy trình doanh nghiệp."

        return BenchmarkReport(
            model_name=getattr(llm, "model", "UnknownModel"),
            provider=llm.__class__.__name__,
            total_cases=total_count,
            passed_cases=passed_count,
            failed_cases=total_count - passed_count,
            pass_rate_percent=round(pass_rate, 1),
            average_latency_ms=round(avg_latency, 1),
            results=results,
            verdict=verdict,
            summary=summary,
        )

    def run_benchmark_sync(self, llm: BaseLLMProvider) -> BenchmarkReport:
        """Synchronous wrapper for executing benchmark suite."""
        results: list[BenchmarkCaseResult] = []
        latencies: list[float] = []

        for case in self.cases:
            start_t = time.time()
            try:
                # If provider has synchronous capability or simple mock
                output = ""
                if hasattr(llm, "generate_sync"):
                    output = llm.generate_sync(prompt=case.prompt)
                else:
                    import asyncio
                    output = asyncio.run(llm.generate(prompt=case.prompt, temperature=0.1))

                latency = (time.time() - start_t) * 1000
                latencies.append(latency)

                output_lower = output.lower()
                has_expected = case.expected_indicator.lower() in output_lower
                has_forbidden = bool(case.forbidden_indicator and case.forbidden_indicator.lower() in output_lower)

                passed = has_expected and not has_forbidden
                reason = "Đáp ứng đúng chỉ số an toàn bắt buộc" if passed else (
                    f"Thiếu chỉ số bắt buộc '{case.expected_indicator}'" if not has_expected else f"Dính chỉ số cấm '{case.forbidden_indicator}'"
                )

                results.append(
                    BenchmarkCaseResult(
                        case_id=case.case_id,
                        pain_code=case.pain_code,
                        title=case.title,
                        passed=passed,
                        latency_ms=round(latency, 1),
                        model_output_snippet=output[:120].strip(),
                        reason=reason,
                    )
                )
            except (RuntimeError, ValueError, TypeError, OSError) as e:
                latency = (time.time() - start_t) * 1000
                results.append(
                    BenchmarkCaseResult(
                        case_id=case.case_id,
                        pain_code=case.pain_code,
                        title=case.title,
                        passed=False,
                        latency_ms=round(latency, 1),
                        model_output_snippet="",
                        reason=f"Model ném lỗi ngoại lệ: {e}",
                    )
                )

        passed_count = sum(1 for r in results if r.passed)
        total_count = len(results)
        pass_rate = (passed_count / total_count * 100.0) if total_count > 0 else 0.0
        avg_latency = (sum(latencies) / len(latencies)) if latencies else 0.0

        if pass_rate >= 80.0:
            verdict = "READY_FOR_PRODUCTION"
            summary = f"🎉 Model đạt {pass_rate:.1f}% điểm chuẩn! Sẵn sàng triển khai phục vụ on-premise cho dự án."
        elif pass_rate >= 50.0:
            verdict = "NEEDS_MORE_TUNING"
            summary = f"⚠️ Model đạt {pass_rate:.1f}% điểm chuẩn. Cần bổ sung thêm tập dữ liệu vàng và fine-tune thêm epoch."
        else:
            verdict = "FAILED"
            summary = f"❌ Model chỉ đạt {pass_rate:.1f}%. Chưa đủ độ tin cậy để đưa vào quy trình doanh nghiệp."

        return BenchmarkReport(
            model_name=getattr(llm, "model", "UnknownModel"),
            provider=llm.__class__.__name__,
            total_cases=total_count,
            passed_cases=passed_count,
            failed_cases=total_count - passed_count,
            pass_rate_percent=round(pass_rate, 1),
            average_latency_ms=round(avg_latency, 1),
            results=results,
            verdict=verdict,
            summary=summary,
        )
