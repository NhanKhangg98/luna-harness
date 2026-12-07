

"""Requirement 27.1 to 27.4: `luna init` scaffolds a first run without overwriting anything."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import pytest
from typer.testing import CliRunner

from luna.cli import app
from luna.settings import REQUIRED_FOR_LIVE, ROLES, LunaSettings, render_env_template

REPO = Path(__file__).resolve().parent.parent


@pytest.fixture
def workdir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / ".luna" / "sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / ".luna" / "tickets"))
    return tmp_path


def _init() -> tuple[int, str]:
    result = CliRunner().invoke(app, ["init"])
    return result.exit_code, " ".join(result.stdout.split())


def _tree(root: Path) -> dict[str, str]:
    return {
        p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_init_creates_luna_dir_and_env_from_template(workdir: Path) -> None:
    """27.1: `.luna/` and `.env` are created, the `.env` is the generated template."""
    code, out = _init()
    assert code == 0
    assert (workdir / ".luna").is_dir()
    assert (workdir / ".env").read_text(encoding="utf-8") == render_env_template()
    assert "Đã tạo thư mục .luna/" in out and "Đã tạo .env từ mẫu" in out


def test_init_keeps_existing_env_and_reports_it(workdir: Path) -> None:
    """27.2: an existing `.env` is never overwritten, and init says so."""
    (workdir / ".env").write_text("MY_OWN=1\n", encoding="utf-8")
    code, out = _init()
    assert code == 0
    assert (workdir / ".env").read_text(encoding="utf-8") == "MY_OWN=1\n"
    assert ".env đã tồn tại, giữ nguyên" in out


def test_init_prints_missing_required_config_and_offline_demo_command(
    workdir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """27.3: the missing required settings (from Luna_Settings) and the offline demo command are printed."""
    _code, out = _init()
    assert "Cấu hình bắt buộc còn thiếu" in out
    assert all(name in out for name in REQUIRED_FOR_LIVE) and "Google AI Studio" in out
    assert 'luna run "Yêu cầu mẫu" --offline-demo' in out
    monkeypatch.setenv("GEMINI_API_KEY", "x" * 12)
    _code, out = _init()
    assert "Không thiếu cấu hình bắt buộc" in out and "Cấu hình bắt buộc còn thiếu" not in out


def test_init_twice_leaves_same_file_state(workdir: Path) -> None:
    """27.4: a second run changes nothing (same file tree, same content hashes)."""
    _init()
    first = _tree(workdir)
    code, out = _init()
    assert code == 0 and _tree(workdir) == first
    assert "Thư mục .luna/ đã có" in out and ".env đã tồn tại" in out


def test_template_lists_every_setting_and_holds_no_secret(monkeypatch: pytest.MonkeyPatch) -> None:
    """The template is built from the declared settings: each variable appears, none of the current values leak."""
    monkeypatch.setenv("GEMINI_API_KEY", "AIza" + "S" * 35)
    monkeypatch.setenv("LUNA_APPROVAL_TOKEN", "luna-appr-v1.secret-looking-token")
    text = render_env_template()
    assert "AIza" not in text and "luna-appr-v1" not in text
    names = {n.upper() for n in LunaSettings.model_fields}
    role_prefixes = tuple(f"LUNA_{role.upper()}_" for role in ROLES)
    for name in names:
        if name.startswith(role_prefixes) or name in {"LUNA_APPROVER_PASSPHRASE", "LUNA_STRICT_TTY_APPROVAL"}:
            continue
        assert re.search(rf"^#? ?{name}=", text, re.MULTILINE), name
    assert "LUNA_APPROVER_PASSPHRASE" not in text, "the passphrase is never taken from the environment"
    assert re.search(r"^GEMINI_API_KEY=$", text, re.MULTILINE), "a required variable is an active, empty line"
    assert "LUNA_<ROLE>_PROVIDER" in text


def test_repo_env_example_only_names_real_settings() -> None:
    """The template and the repository's `.env.example` do not drift apart: every variable in the example exists."""
    names = {n.upper() for n in LunaSettings.model_fields}
    role_prefixes = tuple(f"LUNA_{role.upper()}_" for role in ROLES)
    for raw in (REPO / ".env.example").read_text(encoding="utf-8").splitlines():
        match = re.match(r"^#?\s*([A-Z][A-Z0-9_]+)=", raw)
        if match:
            name = match.group(1)
            assert name in names or name.startswith(role_prefixes), name
