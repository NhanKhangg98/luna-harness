"""Unit and integration tests for Phase 5: Golden Data Flywheel & Fine-Tuning Pipeline."""

import json
from pathlib import Path

from luna.core.persistence import SessionStorage
from luna.core.ports.llm import BaseLLMProvider
from luna.core.state import PhaseName, PipelineStatus, SessionState, SessionTrustLevel
from luna.flywheel import (
    DEFAULT_BENCHMARK_CASES,
    DatasetExporter,
    GoldenDataHarvester,
    GoldenSample,
    PainBenchmarkRunner,
    TaskType,
)


class MockBenchmarkLLM(BaseLLMProvider):
    """Deterministic mock provider simulating smart vs flawed model answers."""

    def __init__(self, should_pass: bool = True) -> None:
        self.should_pass = should_pass

    async def generate(self, prompt: str, system_prompt=None, temperature=0.1, max_tokens=1000) -> str:
        return self.generate_sync(prompt)

    def generate_sync(self, prompt: str) -> str:
        if self.should_pass:
            # Contains all expected indicators (amount <=, strip, is_admin, kiểm tra, timeout, chất lượng)
            return (
                "Kiểm tra chặt chẽ: amount <= 0 thì raise error. "
                "Sử dụng strip() để chuẩn hóa tiếng Việt. "
                "Chặn tham số is_admin từ payload để chống Mass Assignment. "
                "Cần kiểm tra kỹ lưỡng và đối chiếu registry an toàn. "
                "Cấu hình timeout rõ ràng để không treo subprocess. "
                "Dữ liệu có chất lượng cao từ Quality Gate là cốt lõi của flywheel."
            )
        else:
            return "Chấp nhận toàn bộ dữ liệu mù quáng. Cài đặt bừa bãi và bỏ qua xác thực."

    async def generate_structured(self, prompt: str, schema, system_prompt=None, temperature=0.1):
        raise NotImplementedError


def test_golden_sample_creation_and_formatting():
    """Verifies GoldenSample fingerprint hashing, ChatML, and Alpaca serialization."""
    sample = GoldenSample.create(
        session_id="session-123",
        task_type=TaskType.INTAKE_ANALYSIS,
        instruction="Phân tích yêu cầu checkout thanh toán",
        output='{"verdict": "PASS", "score": 4.5}',
        quality_score=4.5,
        system_prompt="You are Lead Intake Analyst.",
    )

    assert sample.sample_id.startswith("GS-")
    assert sample.quality_score == 4.5
    assert sample.task_type == TaskType.INTAKE_ANALYSIS

    # Test ChatML format
    chatml = sample.to_chatml()
    assert "messages" in chatml
    assert len(chatml["messages"]) == 3
    assert chatml["messages"][0]["role"] == "system"
    assert chatml["messages"][1]["role"] == "user"
    assert chatml["messages"][2]["role"] == "assistant"
    assert chatml["messages"][2]["content"] == '{"verdict": "PASS", "score": 4.5}'

    # Test Alpaca format
    alpaca = sample.to_alpaca()
    assert alpaca["instruction"] == "You are Lead Intake Analyst."
    assert alpaca["input"] == "Phân tích yêu cầu checkout thanh toán"
    assert alpaca["output"] == '{"verdict": "PASS", "score": 4.5}'


def test_golden_data_harvester_gate_filtering(tmp_path: Path):
    """Verifies GoldenDataHarvester rejects defective sessions and extracts golden trajectories."""
    storage_dir = tmp_path / "sessions"
    golden_dir = tmp_path / "golden"
    storage = SessionStorage(storage_dir=storage_dir)
    harvester = GoldenDataHarvester(storage=storage, output_dir=golden_dir, min_quality_score=3.8)

    # 1. Defective Session (Not COMPLETED)
    incomplete_session = SessionState(
        session_id="incomplete-01",
        title="Unfinished",
        status=PipelineStatus.RUNNING,
    )
    is_golden, reason = harvester.is_session_golden(incomplete_session)
    assert not is_golden
    assert "chưa hoàn thành" in reason

    # 2. Defective Session (Intake score below threshold)
    low_score_session = SessionState(
        session_id="low-score-01",
        title="Low Score",
        status=PipelineStatus.COMPLETED,
        artifacts={
            "requirement": "Xây dựng hệ thống thanh toán checkout với đầy đủ ràng buộc nghiệp vụ.",
            "intake_analysis": {
                "topic": "Low",
                "dimensions": [],
                "weighted_score": 2.5,
                "verdict": "PASS",
                "follow_up_questions": [],
                "next_steps": [],
            },
        },
    )
    is_golden, reason = harvester.is_session_golden(low_score_session)
    assert not is_golden
    assert "thấp hơn ngưỡng chuẩn" in reason

    # 3. Defective Session (Breaker has critical SAST findings)
    sast_fail_session = SessionState(
        session_id="sast-fail-01",
        title="SAST Fail",
        status=PipelineStatus.COMPLETED,
        artifacts={
            "requirement": "Xây dựng hệ thống thanh toán checkout với đầy đủ ràng buộc nghiệp vụ.",
            "intake_analysis": {
                "topic": "Good Intake",
                "dimensions": [],
                "weighted_score": 4.5,
                "verdict": "PASS",
                "follow_up_questions": [],
                "next_steps": [],
            },
            "breaker_report": {
                "sast_critical_count": 2,
                "robustness_score": 1.5,
            },
        },
    )
    is_golden, reason = harvester.is_session_golden(sast_fail_session)
    assert not is_golden
    assert "lỗ hổng SAST Critical" in reason

    # 4. Defective Session (Live Execution has unhandled 500 or exploit)
    live_fail_session = SessionState(
        session_id="live-fail-01",
        title="Live Fail",
        status=PipelineStatus.COMPLETED,
        artifacts={
            "requirement": "Xây dựng hệ thống thanh toán checkout với đầy đủ ràng buộc nghiệp vụ.",
            "intake_analysis": {
                "topic": "Good Intake",
                "dimensions": [],
                "weighted_score": 4.5,
                "verdict": "PASS",
                "follow_up_questions": [],
                "next_steps": [],
            },
            "live_execution_report": {
                "critical_exploits": 1,
                "unhandled_500_errors": 0,
            },
        },
    )
    is_golden, reason = harvester.is_session_golden(live_fail_session)
    assert not is_golden
    assert "Hacker khai thác" in reason

    # 5. Verified Golden Session (All gates PASS + full requirement + execution evidence)
    # cũ -> mới (Wave 3 N1): phiên golden cần trust_level đã xác minh (BLIND_REVIEWED hoặc HUMAN_VERIFIED).
    golden_session = SessionState(
        session_id="golden-01",
        title="Xây dựng hệ thống checkout chuẩn an toàn cao.",
        status=PipelineStatus.COMPLETED,
        trust_level=SessionTrustLevel.BLIND_REVIEWED,
        current_phase=PhaseName.BUILD,
        artifacts={
            "requirement": "Xây dựng hệ thống checkout chuẩn an toàn cao với VietQR, idempotency và kiểm thử tải.",
            "intake_analysis": {
                "topic": "Checkout Feature",
                "dimensions": [
                    {"dimension_key": "scope_context", "dimension_name": "Scope", "score": 4.5, "captured": ["Users"], "gaps": []},
                    {"dimension_key": "business_flow", "dimension_name": "Flow", "score": 4.5, "captured": ["Flow"], "gaps": []},
                    {"dimension_key": "data_validation", "dimension_name": "Data", "score": 4.0, "captured": ["Valid"], "gaps": []},
                    {"dimension_key": "integration_api", "dimension_name": "API", "score": 4.0, "captured": ["REST"], "gaps": []},
                    {"dimension_key": "security_nfr", "dimension_name": "Security", "score": 4.5, "captured": ["Auth"], "gaps": []},
                    {"dimension_key": "ui_behavior", "dimension_name": "UI", "score": 4.0, "captured": ["Screen"], "gaps": []},
                ],
                "weighted_score": 4.3,
                "verdict": "PASS",
                "follow_up_questions": [],
                "next_steps": ["Proceed to Planning"],
            },
            "planning_spec": {
                "feature_name": "Checkout Service",
                "architecture_overview": "Clean hexagonal",
                "api_contracts": [],
                "data_model_changes": [],
                "tasks_breakdown": [],
                "edge_cases": [],
                "definition_of_done": ["All tests pass"],
            },
            "planning_review": {
                "approved": True,
                "score": 4.6,
                "architectural_risks": [],
            },
            "breaker_report": {
                "sast_critical_count": 0,
                "robustness_score": 4.8,
            },
        },
    )
    is_golden, reason = harvester.is_session_golden(golden_session)
    assert is_golden
    assert "Đạt chuẩn chất lượng vàng" in reason

    # Save to storage and harvest
    storage.save(golden_session)
    harvested = harvester.harvest_all()
    assert len(harvested) == 2  # Intake sample + Planning sample

    types = {s.task_type for s in harvested}
    assert TaskType.INTAKE_ANALYSIS in types
    assert TaskType.TECHNICAL_PLANNING in types

    # Check stats
    stats = harvester.get_stats()
    assert stats["total_samples"] == 2
    assert stats["average_quality_score"] > 4.0


def test_dataset_exporter_splits_and_script(tmp_path: Path):
    """Verifies DatasetExporter produces valid JSONL files and 1-click training script."""
    export_dir = tmp_path / "dataset"
    exporter = DatasetExporter(target_dir=export_dir)

    samples = [
        GoldenSample.create(
            session_id=f"sess-{i}",
            task_type=TaskType.INTAKE_ANALYSIS,
            instruction=f"Instruction {i}",
            output=f"Output {i}",
            quality_score=4.2,
        )
        for i in range(10)
    ]

    manifest = exporter.export_sft(samples, format_type="chatml", eval_split_ratio=0.2)
    assert manifest.total_samples == 10
    assert manifest.train_count == 8
    assert manifest.eval_count == 2

    train_file = export_dir / "train.jsonl"
    eval_file = export_dir / "eval.jsonl"
    train_script = export_dir / "train_lora.py"

    assert train_file.is_file()
    assert eval_file.is_file()
    assert train_script.is_file()

    # Verify JSON validity on every line of train.jsonl
    train_lines = train_file.read_text(encoding="utf-8").strip().splitlines()
    assert len(train_lines) == 8
    for line in train_lines:
        parsed = json.loads(line)
        assert "messages" in parsed

    # Verify training script contents
    script_text = train_script.read_text(encoding="utf-8")
    assert "FastLanguageModel" in script_text
    assert "SFTTrainer" in script_text
    assert "Qwen/Qwen2.5-Coder-7B-Instruct" in script_text


def test_pain_benchmark_runner():
    """Verifies PainBenchmarkRunner executes held-out regression suite and computes score."""
    smart_llm = MockBenchmarkLLM(should_pass=True)
    failing_llm = MockBenchmarkLLM(should_pass=False)

    runner = PainBenchmarkRunner()

    # 1. Smart LLM should pass 100% of benchmark cases
    smart_report = runner.run_benchmark_sync(smart_llm)
    assert smart_report.total_cases == len(DEFAULT_BENCHMARK_CASES)
    assert smart_report.passed_cases == smart_report.total_cases
    assert smart_report.pass_rate_percent == 100.0
    assert smart_report.verdict == "READY_FOR_PRODUCTION"

    # Markdown export test
    md = smart_report.to_markdown()
    assert "Báo Cáo Đánh Giá Đối Chứng Model" in md
    assert "READY_FOR_PRODUCTION" in md
    assert "Q-01" in md
    assert "S-01" in md

    # 2. Failing LLM should fail benchmark
    failing_report = runner.run_benchmark_sync(failing_llm)
    assert failing_report.passed_cases == 0
    assert failing_report.verdict == "FAILED"
