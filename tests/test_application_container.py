"""Requirement 20.3: one shared start-up point builds the Session_Store and Ticket_Store."""

import ast
from pathlib import Path

import pytest

import luna
from luna.application import container as container_module
from luna.application.container import build_container
from luna.core.errors import ConfigurationError
from luna.core.persistence import SessionStorage
from luna.core.tickets import TicketStorage
from luna.settings import LunaSettings
from tests.llm_fakes import NoCallLLM

LUNA_PACKAGE = Path(luna.__file__).parent
STORE_NAMES = {"SessionStorage", "TicketStorage"}
CONTAINER_FILE = "application/container.py"


def _constructor_calls(tree: ast.AST) -> list[tuple[int, str]]:
    found: list[tuple[int, str]] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
        if name in STORE_NAMES:
            found.append((node.lineno, name))
    return found


def test_stores_are_constructed_only_in_container() -> None:
    offenders: list[str] = []
    seen_in_container: set[str] = set()
    for path in sorted(LUNA_PACKAGE.rglob("*.py")):
        rel = path.relative_to(LUNA_PACKAGE).as_posix()
        for line, name in _constructor_calls(ast.parse(path.read_text(encoding="utf-8-sig"))):
            if rel == CONTAINER_FILE:
                seen_in_container.add(name)
            else:
                offenders.append(f"{rel}:{line} {name}(")
    assert offenders == []
    assert seen_in_container == STORE_NAMES, "the container no longer builds both stores"


def test_scripts_and_examples_do_not_build_a_store_without_a_directory() -> None:
    """A bare `SessionStorage()` now means `.luna/sessions`, whatever LUNA_STORAGE_DIR says (19.2).

    scripts/verify_type1_gate_helper.py did that after task 24.2 and read the wrong folder; the gate
    still refused, but the script's checks reported an empty status. Code outside `luna/` that builds a
    store must pass a directory (or use `luna.settings_context`).
    """
    repo = LUNA_PACKAGE.parent
    offenders: list[str] = []
    for root in ("scripts", "examples"):
        for path in sorted((repo / root).rglob("*.py")):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8-sig"))):
                if not isinstance(node, ast.Call) or node.args or node.keywords:
                    continue
                func = node.func
                name = func.id if isinstance(func, ast.Name) else func.attr if isinstance(func, ast.Attribute) else ""
                if name in STORE_NAMES:
                    offenders.append(f"{path.relative_to(repo).as_posix()}:{node.lineno} {name}()")
    assert offenders == []


def test_constructor_scan_detects_both_call_forms() -> None:
    tree = ast.parse("a = SessionStorage()\nb = persistence.TicketStorage(x)\nc = SessionStorageFactory()\n")
    assert [name for _, name in _constructor_calls(tree)] == ["SessionStorage", "TicketStorage"]


def test_cli_and_mcp_build_stores_through_same_container(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from typer.testing import CliRunner

    from luna.adapters.mcp.server import LunaMCPService
    from luna.cli import app

    built: list[tuple[str, str]] = []

    class SpySession(SessionStorage):
        def __init__(self, *args, **kwargs) -> None:
            built.append(("session", kwargs.get("entry_point", "cli")))
            super().__init__(*args, **kwargs)

    class SpyTicket(TicketStorage):
        def __init__(self, *args, **kwargs) -> None:
            built.append(("ticket", "-"))
            super().__init__(*args, **kwargs)

    monkeypatch.setattr(container_module, "SessionStorage", SpySession)
    monkeypatch.setattr(container_module, "TicketStorage", SpyTicket)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "cli-sessions"))
    monkeypatch.setenv("LUNA_TICKETS_DIR", str(tmp_path / "cli-tickets"))

    assert CliRunner().invoke(app, ["doctor"]).exit_code == 0
    assert CliRunner().invoke(app, ["cr", "list", "--json"]).exit_code == 0
    cli_built = list(built)
    assert ("session", "cli") in cli_built and ("ticket", "-") in cli_built

    built.clear()
    service = LunaMCPService(workspace_root=tmp_path)
    assert ("session", "mcp") in built and ("ticket", "-") in built
    assert isinstance(service.session_storage, SpySession)
    assert isinstance(service.ticket_storage, SpyTicket)
    assert service.container.session_storage is service.session_storage


def test_container_picks_directories_in_order_of_precedence(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("LUNA_STORAGE_DIR", "LUNA_TICKETS_DIR"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.chdir(tmp_path)
    workspace = tmp_path / "ws"
    # nothing set, no workspace: the settings default
    c = build_container(LunaSettings())
    assert c.session_storage.storage_dir.as_posix() == ".luna/sessions"
    # workspace given, nothing set: the folder under the workspace (the MCP rule)
    c = build_container(LunaSettings(), workspace_root=workspace)
    assert c.session_storage.storage_dir == workspace / ".luna" / "sessions"
    assert c.ticket_storage.tickets_dir == workspace / ".luna" / "tickets"
    # settings set: they beat the workspace folder
    s = LunaSettings(luna_storage_dir=tmp_path / "s", luna_tickets_dir=tmp_path / "t")
    c = build_container(s, workspace_root=workspace)
    assert (c.session_storage.storage_dir, c.ticket_storage.tickets_dir) == (tmp_path / "s", tmp_path / "t")
    # an explicit argument beats everything
    c = build_container(s, workspace_root=workspace, sessions_dir=tmp_path / "x", tickets_dir=tmp_path / "y")
    assert (c.session_storage.storage_dir, c.ticket_storage.tickets_dir) == (tmp_path / "x", tmp_path / "y")


def test_container_wires_guard_provider_and_entry_point(tmp_path: Path) -> None:
    settings = LunaSettings(
        luna_storage_dir=tmp_path / "s", luna_tickets_dir=tmp_path / "t", luna_approver_key_fingerprint="SHA256:a, SHA256:b"
    )
    llm = NoCallLLM()
    c = build_container(settings, entry_point="mcp", llm=llm)
    assert c.session_storage.entry_point == "mcp"
    assert c.llm is llm
    assert c.approval_guard.pinned_fingerprints == frozenset({"SHA256:a", "SHA256:b"})
    assert c.settings is settings


def test_core_classes_do_not_invent_a_store() -> None:
    """Without the container's stores a core class fails clearly instead of writing to a default folder."""
    from luna.agents.delivery_manager import DeliveryManager
    from luna.core.tasks import TaskTracker
    from luna.core.tickets import TicketManager

    cases = [
        (DeliveryManager(llm=NoCallLLM()), "storage", "DeliveryManager"),
        (TaskTracker(), "session_storage", "TaskTracker"),
        (TicketManager(), "storage", "TicketManager"),
    ]
    for instance, attr, component in cases:
        with pytest.raises(ConfigurationError) as info:
            getattr(instance, attr)
        assert info.value.details == {"component": component, "missing": attr}


def test_harvester_does_not_invent_a_store(tmp_path: Path) -> None:
    from luna.flywheel.harvester import GoldenDataHarvester

    harvester = GoldenDataHarvester(output_dir=tmp_path / "golden")
    with pytest.raises(ConfigurationError):
        _ = harvester.storage
    store = SessionStorage(tmp_path / "s")
    harvester.storage = store
    assert harvester.storage is store
