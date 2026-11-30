"""Unit tests for AI-Native Quality Guards:
- TestIntegrityGuard (Cryptographic Test Suite SHA-256 Tampering Detection, Q-07)
- DependencyRegistryAudit (Slopsquatting and Package Hallucination Prevention, Q-04)
- DeliveryManager.classify_decision_door (Bezos One-Way vs Two-Way Door Classification, A-06)
"""

from pathlib import Path

from luna.agents.delivery_manager import BezosDoorType, DeliveryManager
from luna.core.security.registry_audit import DependencyRegistryAudit
from luna.core.security.test_integrity import TestIntegrityGuard
from luna.phases.b0_planning.models import APIContract, DataModelChange, PlanningSpec, PlanTask

# ==========================================
# 1. TestIntegrityGuard Tests (Q-07)
# ==========================================

def test_test_integrity_guard_tamper_detection(tmp_path: Path):
    """Verifies that changes, deletions, or additions to tests are cryptographically detected."""
    test_dir = tmp_path / "tests"
    test_dir.mkdir()

    # Create initial baseline test files
    file_a = test_dir / "test_a.py"
    file_b = test_dir / "test_b.py"
    file_a.write_text("def test_one(): assert True\n", encoding="utf-8")
    file_b.write_text("def test_two(): assert 1 + 1 == 2\n", encoding="utf-8")

    # Step 1: Capture baseline
    baseline_hash = TestIntegrityGuard.compute_suite_hash(test_dir)
    baseline_map = TestIntegrityGuard.get_test_files_map(test_dir)

    assert baseline_hash is not None
    assert len(baseline_map) == 2
    assert "test_a.py" in baseline_map
    assert "test_b.py" in baseline_map

    # Step 2: Unmodified suite verification MUST pass
    result_clean = TestIntegrityGuard.verify(test_dir, baseline_hash, baseline_map)
    assert result_clean.is_valid is True
    assert len(result_clean.tampered_files) == 0

    # Step 3: Simulate Agent tampering by modifying an existing test file (Q-07)
    file_a.write_text("def test_one(): pass  # Tampered to always pass\n", encoding="utf-8")
    result_modified = TestIntegrityGuard.verify(test_dir, baseline_hash, baseline_map)
    assert result_modified.is_valid is False
    assert any("MODIFIED: test_a.py" in t for t in result_modified.tampered_files)

    # Revert modification
    file_a.write_text("def test_one(): assert True\n", encoding="utf-8")

    # Step 4: Simulate Agent deleting a failing test file (Q-07)
    file_b.unlink()
    result_deleted = TestIntegrityGuard.verify(test_dir, baseline_hash, baseline_map)
    assert result_deleted.is_valid is False
    assert any("DELETED: test_b.py" in t for t in result_deleted.tampered_files)

    # Step 5: Simulate Agent adding an unauthorized dummy test file
    file_c = test_dir / "test_dummy.py"
    file_c.write_text("def test_dummy(): assert True\n", encoding="utf-8")
    result_added = TestIntegrityGuard.verify(test_dir, baseline_hash, baseline_map)
    assert result_added.is_valid is False
    assert any("ADDED: test_dummy.py" in t for t in result_added.tampered_files)


# ==========================================
# 2. DependencyRegistryAudit Tests (Q-04)
# ==========================================

def test_registry_audit_import_extraction():
    """Verifies that AST import extraction accurately identifies packages from code snippets."""
    code = """
import os
import sys
from pydantic import BaseModel, Field
import fastapi.responses
from fake_hallucinated_pkg.submodule import magic
"""
    packages = DependencyRegistryAudit.extract_imports_from_code(code)
    assert "os" in packages
    assert "sys" in packages
    assert "pydantic" in packages
    assert "fastapi" in packages
    assert "fake_hallucinated_pkg" in packages


def test_registry_audit_vetting():
    """Verifies that stdlib and allowlisted packages pass, while unvetted packages fail."""
    audit = DependencyRegistryAudit()

    # Case A: Pure vetted imports (stdlib + enterprise allowlist)
    vetted_imports = {"os", "json", "asyncio", "pydantic", "fastapi", "httpx", "pytest"}
    result_a = audit.audit_packages(vetted_imports)
    assert result_a.passed is True
    assert len(result_a.unvetted_packages) == 0
    assert len(result_a.findings) == 0

    # Case B: Hallucinated / Slopsquatted packages (Q-04)
    risky_imports = {"os", "pydantic", "fastapi_vietqr_ultra_free", "crypto_stealer_lib"}
    result_b = audit.audit_packages(risky_imports)
    assert result_b.passed is False
    assert "fastapi_vietqr_ultra_free" in result_b.unvetted_packages
    assert "crypto_stealer_lib" in result_b.unvetted_packages
    assert len(result_b.findings) == 2
    assert result_b.findings[0].risk_level == "HIGH"


# ==========================================
# 3. Bezos One-Way vs Two-Way Door Tests (A-06)
# ==========================================

def test_bezos_door_classification():
    """Verifies that irreversible decisions (DB/API) trigger Type-1 One-Way Door."""
    # Case A: Plan with Database schema change -> TYPE_1_ONE_WAY
    plan_with_db = PlanningSpec(
        feature_name="Add Payment Table",
        architecture_overview="Create new table for transactions",
        data_model_changes=[
            DataModelChange(
                entity_name="transactions",
                change_type="create",
                fields=["id: UUID", "amount: Decimal"],
            )
        ],
        tasks_breakdown=[
            PlanTask(
                task_id="TASK-01",
                title="Create DB Migration",
                layer="db",
                acceptance_criteria=["Migration runs cleanly"],
            )
        ],
    )
    door_type, reasons = DeliveryManager.classify_decision_door(plan_with_db)
    assert door_type == BezosDoorType.TYPE_1_ONE_WAY
    assert any("schema" in r.lower() for r in reasons)

    # Case B: Plan with Public API contracts -> TYPE_1_ONE_WAY
    plan_with_api = PlanningSpec(
        feature_name="VietQR API",
        architecture_overview="Public webhook endpoint",
        api_contracts=[
            APIContract(
                method="POST",
                endpoint="/api/v1/payments/vietqr/callback",
                description="Webhook callback from bank",
            )
        ],
    )
    door_type_api, reasons_api = DeliveryManager.classify_decision_door(plan_with_api)
    assert door_type_api == BezosDoorType.TYPE_1_ONE_WAY
    assert any("api" in r.lower() for r in reasons_api)

    # Case C: Pure internal refactor (No DB, No API) -> TYPE_2_TWO_WAY
    plan_internal = PlanningSpec(
        feature_name="Internal Refactor",
        architecture_overview="Refactor math calculations into separate helper class",
        tasks_breakdown=[
            PlanTask(
                task_id="TASK-01",
                title="Extract calculate_interest helper",
                layer="core",
                acceptance_criteria=["All existing unit tests pass"],
            )
        ],
    )
    door_type_int, _ = DeliveryManager.classify_decision_door(plan_internal)
    assert door_type_int == BezosDoorType.TYPE_2_TWO_WAY
