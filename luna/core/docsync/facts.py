"""FactExtractor: static (AST / file parsing) ground truth from the Luna source tree.

NEVER imports or executes `luna.cli` / `luna.adapters.mcp` (no side effects, works without the
`[mcp]` extra). Anything it cannot resolve statically raises DocSyncError('unresolvable')
instead of being silently skipped (Q-09 / O-05: no false-green).
"""

from __future__ import annotations

import ast
import tomllib
from pathlib import Path

from luna.core.docsync.models import DocSyncError, Facts

CLI_FILE = "luna/cli.py"
CLI_ADAPTER_DIR = "luna/adapters/cli"
MCP_SERVER_FILE = "luna/adapters/mcp/server.py"
EVENTS_FILE = "luna/core/events.py"
INIT_FILE = "luna/__init__.py"
PYPROJECT_FILE = "pyproject.toml"


def safe_path(root: Path, rel: str) -> Path:
    """Resolve `rel` under `root`; reject traversal, absolute paths and symlinks escaping root."""
    root_resolved = root.resolve()
    candidate = Path(rel)
    if candidate.is_absolute():
        raise DocSyncError("path_outside_workspace", f"absolute path not allowed: {rel}")
    resolved = (root_resolved / candidate).resolve()
    if not resolved.is_relative_to(root_resolved):
        raise DocSyncError("path_outside_workspace", f"path escapes workspace_root: {rel}")
    return resolved


def _read_text(root: Path, rel: str) -> str:
    path = safe_path(root, rel)
    if not path.is_file():
        raise DocSyncError("missing_source", f"required source not found: {rel}")
    return path.read_text(encoding="utf-8")


def _parse(root: Path, rel: str) -> ast.Module:
    try:
        return ast.parse(_read_text(root, rel), filename=rel)
    except SyntaxError as exc:
        raise DocSyncError("unresolvable", f"cannot parse {rel}: {exc}") from exc


def _const_str(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def extract_version(root: Path) -> str:
    try:
        data = tomllib.loads(_read_text(root, PYPROJECT_FILE))
    except tomllib.TOMLDecodeError as exc:
        raise DocSyncError("unresolvable", f"invalid pyproject.toml: {exc}") from exc
    py_version = data.get("project", {}).get("version")
    if not isinstance(py_version, str):
        raise DocSyncError("unresolvable", "pyproject.toml has no literal [project].version")

    init_version: str | None = None
    for node in _parse(root, INIT_FILE).body:
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "__version__" for t in node.targets
        ):
            init_version = _const_str(node.value)
    if init_version is None:
        raise DocSyncError("unresolvable", "luna/__init__.py has no literal __version__")
    if init_version != py_version:
        raise DocSyncError(
            "version_mismatch", f"pyproject.toml={py_version} != luna.__version__={init_version}"
        )
    return py_version


def _typer_command_name(func: ast.FunctionDef | ast.AsyncFunctionDef, call: ast.Call, where: str) -> str:
    explicit = call.args[0] if call.args else None
    for kw in call.keywords:
        if kw.arg == "name":
            explicit = kw.value
    if explicit is None or (isinstance(explicit, ast.Constant) and explicit.value is None):
        return func.name.lower().replace("_", "-")
    name = _const_str(explicit)
    if name is None:
        raise DocSyncError("unresolvable", f"{where}: non-literal command name on '{func.name}'")
    return name


def extract_cli_commands(root: Path) -> list[str]:  # noqa: C901, PLR0912  # listed in complexity-baseline.json
    cli_tree = _parse(root, CLI_FILE)

    # Group mapping from `app.add_typer(VAR, name="group")` in cli.py.
    groups: dict[str, str] = {}
    for node in ast.walk(cli_tree):
        if (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Attribute)
            and node.func.attr == "add_typer"
        ):
            var = node.args[0].id if node.args and isinstance(node.args[0], ast.Name) else None
            gname = None
            for kw in node.keywords:
                if kw.arg == "name":
                    gname = _const_str(kw.value)
            if var is None or gname is None:
                raise DocSyncError("unresolvable", f"{CLI_FILE}: non-literal add_typer(...) call")
            groups[var] = gname

    files = [CLI_FILE]
    adapter_dir = safe_path(root, CLI_ADAPTER_DIR)
    if adapter_dir.is_dir():
        files += sorted(f"{CLI_ADAPTER_DIR}/{p.name}" for p in adapter_dir.glob("*.py"))

    commands: set[str] = set()
    for rel in files:
        tree = cli_tree if rel == CLI_FILE else _parse(root, rel)
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if not (isinstance(deco, ast.Call) and isinstance(deco.func, ast.Attribute)):
                    # bare `@app.command` (no call) is also a command registration
                    if isinstance(deco, ast.Attribute) and deco.attr == "command":
                        raise DocSyncError("unresolvable", f"{rel}: bare @*.command on '{node.name}'")
                    continue
                if deco.func.attr != "command":
                    continue
                owner = deco.func.value
                if not isinstance(owner, ast.Name):
                    raise DocSyncError("unresolvable", f"{rel}: dynamic command owner on '{node.name}'")
                if owner.id == "app":
                    prefix = ""
                elif owner.id in groups:
                    prefix = groups[owner.id] + " "
                else:
                    raise DocSyncError(
                        "unresolvable", f"{rel}: command owner '{owner.id}' is not a registered group"
                    )
                commands.add(prefix + _typer_command_name(node, deco, rel))
    if not commands:
        raise DocSyncError("unresolvable", "no CLI commands found (fail-closed)")
    return sorted(commands)


def extract_mcp_tools(root: Path) -> list[str]:
    tree = _parse(root, MCP_SERVER_FILE)
    tools: list[str] = []
    for node in ast.walk(tree):
        if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            continue
        for deco in node.decorator_list:
            is_tool = (
                isinstance(deco, ast.Call)
                and isinstance(deco.func, ast.Attribute)
                and deco.func.attr == "tool"
            ) or (isinstance(deco, ast.Attribute) and deco.attr == "tool")
            if not is_tool:
                continue
            name = None
            if isinstance(deco, ast.Call):
                for kw in deco.keywords:
                    if kw.arg == "name":
                        name = _const_str(kw.value)
            if name is None:
                raise DocSyncError("unresolvable", f"{MCP_SERVER_FILE}: tool '{node.name}' has no literal name=")
            tools.append(name)
    if not tools:
        raise DocSyncError("unresolvable", "no MCP tools found (fail-closed)")
    if len(set(tools)) != len(tools):
        raise DocSyncError("unresolvable", "duplicate MCP tool names")
    return sorted(tools)


def extract_event_types(root: Path) -> list[str]:
    tree = _parse(root, EVENTS_FILE)
    for node in tree.body:
        if isinstance(node, ast.ClassDef) and node.name == "EventType":
            values: list[str] = []
            for stmt in node.body:
                if isinstance(stmt, ast.Assign):
                    value = _const_str(stmt.value)
                    if value is None:
                        raise DocSyncError("unresolvable", "EventType has a non-literal member")
                    values.append(value)
            if not values:
                raise DocSyncError("unresolvable", "EventType has no members")
            return sorted(values)
    raise DocSyncError("unresolvable", "class EventType not found")


def extract_modules(root: Path) -> list[str]:
    luna_dir = safe_path(root, "luna")
    if not luna_dir.is_dir():
        raise DocSyncError("missing_source", "luna/ directory not found")
    return sorted(p.name for p in luna_dir.iterdir() if p.is_dir() and not p.name.startswith("__"))


def extract_facts(root: Path) -> Facts:
    """Extract all facts. Raises DocSyncError (fail-closed) on anything unresolvable."""
    return Facts(
        luna_version=extract_version(root),
        cli_commands=extract_cli_commands(root),
        mcp_tools=extract_mcp_tools(root),
        event_types=extract_event_types(root),
        modules=extract_modules(root),
    )
