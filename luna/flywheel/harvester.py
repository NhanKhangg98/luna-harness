"""Golden Data Harvester for Extracting SFT Training Trajectories.

Addresses:
- L-01: No closed learning loop (Automatically harvests successful runs)
- L-03: Poisoned eval or lessons (Enforces zero-tolerance gates: 0 SAST Critical, 0 Crashes, 0 Exploits)
- S-01 / D-01: Sanitizes and guarantees verified data purity
"""

import json
from pathlib import Path
from typing import Any

from pydantic import JsonValue

from luna.core.errors import require_dependency
from luna.core.persistence import SessionStorage
from luna.core.session_models import JsonObject
from luna.core.state import PipelineStatus, SessionState, SessionTrustLevel
from luna.flywheel.models import GoldenSample, TaskType
from luna.phases.b0_intake.models import IntakeAnalysisResult, IntakeVerdict
from luna.phases.b0_planning.models import PlanningSpec


def _number(report: JsonObject, key: str, default: float = 0.0) -> float:
    """A numeric field of a stored report; anything that is not a number counts as `default`."""
    value = report.get(key, default)
    return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else default


def _count(value: JsonValue) -> int:
    return len(value) if isinstance(value, (list, dict, str)) else 0


class GoldenDataHarvester:
    """Scans completed pipeline sessions and extracts high-quality verified samples."""

    def __init__(
        self,
        storage: SessionStorage | None = None,
        output_dir: Path | str = ".luna/golden_dataset",
        min_quality_score: float = 3.8,
        require_execution_evidence: bool = True,
    ) -> None:
        self._storage = storage
        self.output_dir = Path(output_dir)
        self.min_quality_score = min_quality_score
        self.require_execution_evidence = require_execution_evidence
        self.output_dir.mkdir(parents=True, exist_ok=True)

    @property
    def storage(self) -> SessionStorage:
        return require_dependency(self._storage, component="GoldenDataHarvester", name="storage")

    @storage.setter
    def storage(self, value: SessionStorage | None) -> None:
        self._storage = value

    def is_session_golden(self, session: SessionState) -> tuple[bool, str]:  # noqa: C901, PLR0912  # listed in complexity-baseline.json
        """Validates if a session meets strict quality & anti-model-collapse criteria (H8)."""
        # 0. Reject synthetic / offline demo sessions
        if session.artifacts.synthetic or session.is_synthetic:
            return False, "Phiên chạy ở chế độ synthetic/demo, cấm đưa vào Golden Dataset"

        # 1. Pipeline Status check
        if session.status != PipelineStatus.COMPLETED:
            return False, f"Trạng thái phiên chưa hoàn thành: {session.status.value}"

        # 2. Full requirement provenance check (never train on 50-char truncated title!)
        raw_req = (session.artifacts.requirement or "").strip()
        if len(raw_req) < 20:
            return False, "Thiếu artifacts['requirement'] đầy đủ (>= 20 ký tự); từ chối dùng title bị cắt ngắn"

        # 3. Intake Gate check
        if session.artifacts.intake_analysis is None:
            return False, "Thiếu artifact khảo sát intake_analysis"

        try:
            intake = IntakeAnalysisResult.model_validate(session.artifacts.intake_analysis)
            if intake.verdict != IntakeVerdict.PASS:
                return False, f"Intake verdict không đạt: {intake.verdict.value}"
            if intake.weighted_score < self.min_quality_score:
                return False, f"Điểm Intake ({intake.weighted_score}) thấp hơn ngưỡng chuẩn ({self.min_quality_score})"
        except (ValueError, KeyError, TypeError):
            return False, "Dữ liệu intake không hợp lệ"

        # 4. Independent Review Gate check (if present)
        if session.artifacts.independent_review is not None:
            review = session.artifacts.independent_review
            if not review.get("approved"):
                return False, "Đánh giá kiểm thử độc lập (Independent Review) bị từ chối (REJECTED)"
            if review.get("critical_findings"):
                return False, f"Tồn tại {_count(review['critical_findings'])} lỗi nghiêm trọng trong review"

        # 5. Planning Review Gate check (if present)
        if session.artifacts.planning_review is not None:
            p_review = session.artifacts.planning_review
            if not p_review.get("approved"):
                return False, "Đánh giá kiến trúc (Planning Review) bị từ chối"
            if p_review.get("architectural_risks"):
                return False, f"Tồn tại rủi ro kiến trúc: {p_review['architectural_risks']}"

        # 6-8. Execution evidence & Breaker / Live Execution gates
        exec_failure = self._check_execution_gates(session)
        if exec_failure is not None:
            return exec_failure

        # 9. Session trust-level gate (N1: block unverified / self_evaluated / cli_approved_unverified)
        if session.trust_level not in (SessionTrustLevel.HUMAN_VERIFIED, SessionTrustLevel.BLIND_REVIEWED):
            return (
                False,
                f"Mức tin cậy phiên chưa được xác minh ({session.trust_level.value}); cấm đưa vào Golden Dataset",
            )

        return True, "Đạt chuẩn chất lượng vàng (Golden Standard)"

    def _check_execution_gates(self, session: SessionState) -> tuple[bool, str] | None:
        """Checks execution evidence, Breaker/SAST, and Live Execution quality gates."""
        has_breaker = session.artifacts.breaker_report is not None
        has_live = session.artifacts.live_execution_report is not None
        if self.require_execution_evidence and not (has_breaker or has_live):
            return False, "Thiếu bằng chứng thực thi thật (breaker_report hoặc live_execution_report)"

        if session.artifacts.breaker_report is not None:
            breaker = session.artifacts.breaker_report
            if _number(breaker, "sast_critical_count") > 0:
                return False, f"Phát hiện {breaker['sast_critical_count']} lỗ hổng SAST Critical"
            if _number(breaker, "robustness_score") < self.min_quality_score:
                return False, "Điểm Robustness Breaker thấp hơn tiêu chuẩn vàng"

        if session.artifacts.live_execution_report is not None:
            live_rep = session.artifacts.live_execution_report
            if _number(live_rep, "critical_exploits") > 0:
                return False, f"Phát hiện {live_rep['critical_exploits']} lỗ hổng Hacker khai thác"
            if _number(live_rep, "unhandled_500_errors") > 0:
                return False, f"Phát hiện {live_rep['unhandled_500_errors']} lỗi sập server 500"
            if _number(live_rep, "reputation_disasters") > 0:
                return False, "Phát hiện thảm họa mất uy tín / thâm hụt tiền tệ"
        return None

    def extract_samples_from_session(self, session: SessionState) -> list[GoldenSample]:
        """Extracts individual task trajectories from a verified golden session."""
        is_golden, _reason = self.is_session_golden(session)
        if not is_golden:
            return []

        samples: list[GoldenSample] = []
        raw_req = session.artifacts.requirement or ""

        # 1. Intake Trajectory
        if session.artifacts.intake_analysis is not None:
            intake = IntakeAnalysisResult.model_validate(session.artifacts.intake_analysis)
            intake_sample = GoldenSample.create(
                session_id=session.session_id,
                task_type=TaskType.INTAKE_ANALYSIS,
                instruction=f"Phân tích yêu cầu nghiệp vụ và đánh giá 6 chiều Quality Gate:\n\n{raw_req}",
                system_prompt="You are Lead Intake Analyst for LUNA-HARNESS. Analyze requirements across 6 dimensions with zero hallucination.",
                output=json.dumps(intake.model_dump(), ensure_ascii=False, indent=2),
                quality_score=intake.weighted_score,
                metadata={"topic": intake.topic, "verdict": intake.verdict.value},
            )
            samples.append(intake_sample)

        # 2. Planning Trajectory
        if session.artifacts.planning_spec is not None:
            spec = PlanningSpec.model_validate(session.artifacts.planning_spec)
            plan_score = 4.5
            if session.artifacts.planning_review is not None:
                plan_score = _number(session.artifacts.planning_review, "score", default=4.5)

            plan_sample = GoldenSample.create(
                session_id=session.session_id,
                task_type=TaskType.TECHNICAL_PLANNING,
                instruction=f"Thiết kế bản kế hoạch kiến trúc chi tiết (PlanningSpec) cho tính năng:\n\n{raw_req}",
                system_prompt="You are Principal Software Architect for LUNA-HARNESS. Create clean hexagonal blueprints with concrete API contracts and DoD.",
                output=spec.to_markdown(),
                quality_score=plan_score,
                metadata={"feature_name": spec.feature_name},
            )
            samples.append(plan_sample)

        # 3. Live Adversarial Test Trajectory
        if session.artifacts.live_execution_report is not None:
            live_rep = session.artifacts.live_execution_report
            scenarios = live_rep.get("scenarios_results")
            if isinstance(scenarios, list) and scenarios:
                test_sample = GoldenSample.create(
                    session_id=session.session_id,
                    task_type=TaskType.ADVERSARIAL_TESTING,
                    instruction=f"Sinh kịch bản tấn công phá hoại công thái học và kiểm thử xâm nhập cho dịch vụ:\n\nTarget: {live_rep.get('target_name')}",
                    system_prompt="You are Lead QA & Red Team Hacker. Generate Vietnamese diacritics, currency boundary, and mass assignment vectors.",
                    output=json.dumps(scenarios[:10], ensure_ascii=False, indent=2),
                    quality_score=_number(live_rep, "overall_score", default=4.5),
                    metadata={"target_name": live_rep.get("target_name")},
                )
                samples.append(test_sample)

        return samples

    def save_sample(self, sample: GoldenSample) -> Path:
        """Persists a GoldenSample to disk, deduplicating by SHA-256 fingerprint."""
        file_path = self.output_dir / f"{sample.sample_id}.json"
        file_path.write_text(json.dumps(sample.model_dump(), ensure_ascii=False, indent=2), encoding="utf-8")
        return file_path

    def harvest_all(self) -> list[GoldenSample]:
        """Scans all stored sessions, extracts golden samples, and saves to repository."""
        sessions = self.storage.list_sessions()
        all_new_samples: list[GoldenSample] = []

        for s_item in sessions:
            sid = s_item.get("session_id") if isinstance(s_item, dict) else getattr(s_item, "session_id", None)
            if not sid:
                continue

            full_session = self.storage.get(sid)
            if not full_session:
                continue

            extracted = self.extract_samples_from_session(full_session)
            for sample in extracted:
                self.save_sample(sample)
                all_new_samples.append(sample)

        return all_new_samples

    def get_all_samples(self) -> list[GoldenSample]:
        """Loads all existing harvested golden samples from disk."""
        samples: list[GoldenSample] = []
        for file in self.output_dir.glob("GS-*.json"):
            try:
                data = json.loads(file.read_text(encoding="utf-8"))
                samples.append(GoldenSample.model_validate(data))
            except (json.JSONDecodeError, OSError, ValueError):
                continue
        return samples

    def get_stats(self) -> dict[str, Any]:
        """Computes summary statistics of the current golden dataset."""
        samples = self.get_all_samples()
        task_dist: dict[str, int] = {}
        for s in samples:
            task_dist[s.task_type.value] = task_dist.get(s.task_type.value, 0) + 1

        avg_score = (sum(s.quality_score for s in samples) / len(samples)) if samples else 0.0
        return {
            "total_samples": len(samples),
            "task_distribution": task_dist,
            "average_quality_score": round(avg_score, 2),
            "storage_path": str(self.output_dir.resolve()),
        }
