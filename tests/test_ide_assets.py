

"""Requirement 28 (IDE_Assets): sample hook and MCP files, and the gate script that maps Luna's exit code."""
from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest

from luna.core.docsync.facts import extract_cli_commands

REPO = Path(__file__).resolve().parent.parent
ASSETS = REPO / "ide-assets"
GATE_PATH = ASSETS / "hooks" / "luna_gate.py"


def _load_gate() -> ModuleType:
    spec = importlib.util.spec_from_file_location("luna_gate", GATE_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules["luna_gate"] = module
    spec.loader.exec_module(module)
    return module


gate = _load_gate()


def _json_files() -> list[Path]:
    return sorted(p for p in ASSETS.rglob("*.json"))


def _read(rel: str) -> dict:
    return json.loads((ASSETS / rel).read_text(encoding="utf-8"))


# ---- the sample files -------------------------------------------------------------------------------


def test_sample_files_are_valid_json() -> None:
    """28.5: every sample file parses, and has the top-level key its IDE expects."""
    files = _json_files()
    assert len(files) == 7
    for path in files:
        data = json.loads(path.read_text(encoding="utf-8"))
        rel = path.relative_to(ASSETS).as_posix()
        if rel == "claude-code/settings.json":
            assert set(data["hooks"]) == {"PreToolUse", "PostToolUse", "Stop"}
        elif rel.startswith("kiro/hooks/"):
            assert data["version"] == "v1" and len(data["hooks"]) == 1
        else:
            assert "mcpServers" in data, rel


def _claude_args(event: str) -> list[str]:
    return _read("claude-code/settings.json")["hooks"][event][0]["hooks"][0]["args"]


def test_claude_hooks_cover_test_edit_and_stop() -> None:
    """28.1: PreToolUse and PostToolUse (Edit|Write) run `verify-tests` through the gate; Stop runs `break`."""
    hooks = _read("claude-code/settings.json")["hooks"]
    for event in ("PreToolUse", "PostToolUse"):
        assert hooks[event][0]["matcher"] == "Edit|Write"
        args = _claude_args(event)
        assert args[args.index("--check") + 1] == "tests" and "claude" in args
    assert "matcher" not in hooks["Stop"][0]
    assert _claude_args("Stop")[_claude_args("Stop").index("--check") + 1] == "break"
    for event in hooks:
        assert hooks[event][0]["hooks"][0]["type"] == "command"


def _kiro_hook(name: str) -> dict:
    return _read(f"kiro/hooks/{name}.json")["hooks"][0]


def test_kiro_hooks_cover_test_edit_and_stop() -> None:
    """28.2: three Kiro hooks: PreToolUse (write group), PostFileSave (regex on the test path) and Stop."""
    pre = _kiro_hook("luna-verify-tests-before-edit")
    assert pre["trigger"] == "PreToolUse" and pre["matcher"] == "write"
    post = _kiro_hook("luna-verify-tests-after-save")
    assert post["trigger"] == "PostFileSave"
    pattern = re.compile(post["matcher"])
    assert pattern.search("tests/test_a.py") and pattern.search("C:\\proj\\tests\\test_a.py")
    assert not pattern.search("src/app.py") and not pattern.search("docs/attests.md")
    stop = _kiro_hook("luna-break-on-stop")
    assert stop["trigger"] == "Stop" and "matcher" not in stop
    assert "--check break" in stop["action"]["command"]
    for hook in (pre, post):
        assert "--check tests" in hook["action"]["command"]
    for hook in (pre, post, stop):
        assert hook["action"]["type"] == "command" and "--ide kiro" in hook["action"]["command"]


def test_all_three_ides_have_mcp_config_starting_luna_mcp_serve() -> None:
    """28.3: Claude Code, Kiro and Cursor each start `luna mcp serve --workspace`."""
    for rel in ("claude-code/.mcp.json", "kiro/settings/mcp.json", "cursor/mcp.json"):
        server = _read(rel)["mcpServers"]["luna"]
        assert server["command"] == "luna"
        assert server["args"][:3] == ["mcp", "serve", "--workspace"], rel
    assert _read("cursor/mcp.json")["mcpServers"]["luna"]["type"] == "stdio"


def _luna_commands_in_gate_script() -> set[str]:
    """Commands the gate script builds: lists that start with `*base` followed by string words."""
    found: set[str] = set()
    for node in ast.walk(ast.parse(GATE_PATH.read_text(encoding="utf-8"))):
        if isinstance(node, ast.List) and node.elts and isinstance(node.elts[0], ast.Starred):
            words: list[str] = []
            for element in node.elts[1:]:
                if isinstance(element, ast.Constant) and isinstance(element.value, str):
                    words.append(element.value)
                else:
                    break
            if words:
                found.add(" ".join(words))
    return found


def test_every_referenced_luna_command_exists_in_cli() -> None:
    """28.5: each Luna command named by the gate script and by the MCP samples is a command of Luna_CLI."""
    known = set(extract_cli_commands(REPO))

    def exists(words: str) -> bool:
        parts = words.split()
        return any(" ".join(parts[:n]) in known for n in (2, 1) if n <= len(parts))

    referenced = _luna_commands_in_gate_script()
    assert referenced == {"verify-tests verify", "break"}
    for rel in ("claude-code/.mcp.json", "kiro/settings/mcp.json", "cursor/mcp.json"):
        referenced.add(" ".join(_read(rel)["mcpServers"]["luna"]["args"][:2]))
    assert referenced
    for command in referenced:
        assert exists(command), command


def test_hook_commands_point_to_existing_gate_script() -> None:
    """28.5: every hook sample calls `ide-assets/hooks/luna_gate.py`, and that file exists."""
    assert GATE_PATH.is_file()
    scripts: list[str] = []
    for groups in _read("claude-code/settings.json")["hooks"].values():
        scripts.append(groups[0]["hooks"][0]["args"][0])
    for path in (ASSETS / "kiro" / "hooks").glob("*.json"):
        scripts.append(json.loads(path.read_text(encoding="utf-8"))["hooks"][0]["action"]["command"].split()[1])
    assert len(scripts) == 6
    for script in scripts:
        assert script == "ide-assets/hooks/luna_gate.py"
        assert (REPO / script).is_file()


# ---- the gate script --------------------------------------------------------------------------------

#: Expected blocking exit code per (ide, event), written out here and not read from the script.
EXPECTED_BLOCK = {
    ("claude", "PreToolUse", "tests"): 2,
    ("claude", "PostToolUse", "tests"): 2,
    ("claude", "Stop", "break"): 2,
    ("kiro", "PreToolUse", "tests"): 2,
    ("kiro", "PostFileSave", "tests"): 2,
    ("kiro", "Stop", "break"): 1,
}


@pytest.fixture
def fake_luna(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A stand-in for `luna` that exits with $FAKE_LUNA_EXIT; the gate runs it as a real subprocess."""
    script = tmp_path / "fake_luna.py"
    script.write_text("import os, sys\nsys.stderr.write('fake luna ran\\n')\nsys.exit(int(os.environ.get('FAKE_LUNA_EXIT', '0')))\n")
    monkeypatch.setenv(gate.LUNA_CMD_ENV, json.dumps([sys.executable, str(script)]))
    monkeypatch.chdir(tmp_path)
    (tmp_path / "changed.py").write_text("x = 1\n")
    return tmp_path


def _runner_with_git(stub_changed: str = "changed.py\n"):
    real = subprocess.run

    def run(command, **kwargs):
        if command[0] == "git":
            return subprocess.CompletedProcess(command, 0, stdout=stub_changed, stderr="")
        return real(command, **kwargs)

    return run


class _Err:
    def __init__(self) -> None:
        self.text = ""

    def write(self, value: str) -> None:
        self.text += value


def _payload(path: str = "tests/test_a.py") -> str:
    return json.dumps({"tool_name": "Write", "tool_input": {"file_path": path}})


@pytest.mark.parametrize(("ide", "event", "check"), list(EXPECTED_BLOCK))
@pytest.mark.parametrize("luna_exit", [0, 1, 3])
def test_gate_maps_luna_failure_to_blocking_exit_per_ide_and_event(
    fake_luna: Path, monkeypatch: pytest.MonkeyPatch, ide: str, event: str, check: str, luna_exit: int
) -> None:
    """28.4: Luna exit 0 lets the action through; any other exit becomes the blocking code of that IDE and event."""
    monkeypatch.setenv("FAKE_LUNA_EXIT", str(luna_exit))
    err = _Err()
    code = gate.run_gate(
        ["--ide", ide, "--event", event, "--check", check, "--test-dir", "tests"],
        _payload(),
        run=_runner_with_git(),
        stderr=err,
    )
    if luna_exit == 0:
        assert code == 0 and err.text == ""
    else:
        assert code == EXPECTED_BLOCK[(ide, event, check)]
        assert f"exited with {luna_exit}" in err.text


def test_gate_ignores_paths_outside_test_dir(fake_luna: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """28.4: an edit outside the test directory is let through, and Luna is not even started."""
    monkeypatch.setenv("FAKE_LUNA_EXIT", "1")
    for path in ("src/app.py", "docs/tests.md", "luna/tests_helper.py", "/repo/src/contest/main.py"):
        err = _Err()
        code = gate.run_gate(["--ide", "claude", "--event", "PreToolUse"], _payload(path), run=_runner_with_git(), stderr=err)
        assert code == 0 and err.text == "", path


def test_gate_handles_windows_backslash_paths(fake_luna: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """28.4: Claude Code on Windows sends `C:\\proj\\tests\\test_a.py`; the directory check accepts both slashes."""
    monkeypatch.setenv("FAKE_LUNA_EXIT", "1")
    blocked = gate.run_gate(
        ["--ide", "claude", "--event", "PreToolUse"], _payload("C:\\proj\\tests\\test_a.py"), run=_runner_with_git(), stderr=_Err()
    )
    assert blocked == 2
    let_through = gate.run_gate(
        ["--ide", "claude", "--event", "PreToolUse"], _payload("C:\\proj\\src\\app.py"), run=_runner_with_git(), stderr=_Err()
    )
    assert let_through == 0


def test_gate_respects_stop_hook_active(fake_luna: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """28.4: when the agent already continues because of this hook, the gate does not run again (no endless loop)."""
    monkeypatch.setenv("FAKE_LUNA_EXIT", "1")
    argv = ["--ide", "claude", "--event", "Stop", "--check", "break"]
    assert gate.run_gate(argv, json.dumps({"stop_hook_active": True}), run=_runner_with_git(), stderr=_Err()) == 0
    assert gate.run_gate(argv, json.dumps({"stop_hook_active": False}), run=_runner_with_git(), stderr=_Err()) == 2


def test_gate_with_no_changed_python_files_lets_stop_through(fake_luna: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FAKE_LUNA_EXIT", "1")
    code = gate.run_gate(
        ["--ide", "claude", "--event", "Stop", "--check", "break"], "{}", run=_runner_with_git(""), stderr=_Err()
    )
    assert code == 0


def test_gate_blocks_when_luna_cannot_start(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Fail closed: a Luna that cannot be started blocks the action instead of letting it through."""
    monkeypatch.setenv(gate.LUNA_CMD_ENV, json.dumps([str(tmp_path / "no-such-luna")]))
    err = _Err()
    code = gate.run_gate(["--ide", "kiro", "--event", "PreToolUse"], _payload(), stderr=err)
    assert code == 2 and "cannot start" in err.text


def test_gate_with_the_real_luna_blocks_a_test_tree_without_baseline(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """End to end: the real `luna verify-tests verify` exits 1 (no signed baseline) and the gate turns it into 2."""
    monkeypatch.delenv(gate.LUNA_CMD_ENV, raising=False)
    monkeypatch.setattr(gate.shutil, "which", lambda _name: None)  # use `python -m luna.cli` of this environment
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("LUNA_STORAGE_DIR", str(tmp_path / "sessions"))
    (tmp_path / "tests").mkdir()
    (tmp_path / "tests" / "test_a.py").write_text("def test_a():\n    assert True\n", encoding="utf-8")
    err = _Err()
    code = gate.run_gate(["--ide", "claude", "--event", "PreToolUse"], _payload("tests/test_a.py"), stderr=err)
    assert code == 2
    assert "verify-tests verify tests" in err.text

def test_gate_decodes_luna_output_as_utf8_even_when_it_is_not_valid_text(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
) -> None:
    """Found in the Kiro IDE trial (34.6): Luna's output was decoded with the console code page (cp1252) and raised
    UnicodeDecodeError in a reader thread. The gate decodes UTF-8 with replacement, so odd bytes cannot break it."""
    script = tmp_path / "noisy_luna.py"
    script.write_text(
        "import sys\n"
        "sys.stdout.buffer.write(b'\\x81\\x8d\\x8f\\x90\\x9d \\xe1\\xbb\\x91 Fail-closed\\n')\n"
        "sys.stderr.buffer.write('Chưa có baseline đã ký\\n'.encode('utf-8'))\n"
        "sys.exit(1)\n",
        encoding="utf-8",
    )
    monkeypatch.setenv(gate.LUNA_CMD_ENV, json.dumps([sys.executable, str(script)]))
    err = _Err()
    code = gate.run_gate(["--ide", "kiro", "--event", "PreToolUse"], _payload(), stderr=err)
    assert code == 2
    assert "exited with 1" in err.text and "Chưa có baseline đã ký" in err.text
    assert "UnicodeDecodeError" not in capfd.readouterr().err
