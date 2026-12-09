"""CR-001 Wave 1: Doc-Sync core (facts, markers, drift check) incl. negative/adversarial tests."""

import os
from pathlib import Path

import pytest

from luna.core.docsync import (
    DocSyncError,
    check_files,
    check_text,
    extract_facts,
    parse_regions,
    render_regions,
    replace_regions,
    safe_path,
)
from luna.core.docsync.facts import extract_cli_commands, extract_mcp_tools

REPO = Path(__file__).resolve().parent.parent


def _mini_project(tmp_path: Path, *, tool_name: str = '"t_one"', init_version: str = "1.2.3") -> Path:
    (tmp_path / "pyproject.toml").write_text('[project]\nname="x"\nversion = "1.2.3"\n', encoding="utf-8")
    (tmp_path / "luna" / "adapters" / "mcp").mkdir(parents=True)
    (tmp_path / "luna" / "adapters" / "cli").mkdir(parents=True)
    (tmp_path / "luna" / "core").mkdir(parents=True)
    (tmp_path / "luna" / "__init__.py").write_text(f'__version__ = "{init_version}"\n', encoding="utf-8")
    (tmp_path / "luna" / "cli.py").write_text(
        "import typer\napp = typer.Typer()\ngrp = typer.Typer()\n"
        'app.add_typer(grp, name="g")\n'
        "@app.command()\ndef do_thing(): ...\n"
        '@grp.command("sub")\ndef s(): ...\n',
        encoding="utf-8",
    )
    (tmp_path / "luna" / "adapters" / "mcp" / "server.py").write_text(
        f"@mcp.tool(name={tool_name})\nasync def f(): ...\n", encoding="utf-8"
    )
    (tmp_path / "luna" / "core" / "events.py").write_text(
        'from enum import Enum\nclass EventType(str, Enum):\n    A = "a"\n    B = "b"\n', encoding="utf-8"
    )
    return tmp_path


# ---------- Real repo facts (ground truth verified separately) ----------

def test_real_repo_facts():
    facts = extract_facts(REPO)
    # cũ -> mới (release 0.5.0, 2026-12-09): cũ "0.4.0" (loạt sửa Đợt A-D); mới "0.5.0" (phân loại Type-1/Type-2 và các sửa nhỏ)
    assert facts.luna_version == "0.5.0"
    assert len(facts.mcp_tools) == 8
    assert "luna_verify_tests" in facts.mcp_tools
    assert "luna_kb_search" in facts.mcp_tools
    assert {"intake", "evaluate", "task add", "cr approve", "bug close", "mcp serve"} <= set(facts.cli_commands)


def test_ast_cli_matches_real_typer_tree():
    """Adversarial R1: AST result must equal Typer's real runtime command tree (no false-green)."""
    import typer.main

    from luna.cli import app

    def walk(cmd, prefix=""):
        out = set()
        for name, sub in getattr(cmd, "commands", {}).items():
            if hasattr(sub, "commands"):
                out |= walk(sub, f"{prefix}{name} ")
            else:
                out.add(f"{prefix}{name}")
        return out

    assert set(extract_cli_commands(REPO)) == walk(typer.main.get_command(app))


def test_ast_mcp_matches_runtime_tools():
    pytest.importorskip("mcp")
    import asyncio

    from luna.adapters.mcp.server import create_mcp_server

    server = create_mcp_server(workspace_root=REPO)
    runtime = {t.name for t in asyncio.run(server.list_tools())}
    assert set(extract_mcp_tools(REPO)) == runtime


def test_extractor_does_not_import_cli_or_mcp(tmp_path):
    proj = _mini_project(tmp_path)
    facts = extract_facts(proj)
    assert facts.cli_commands == ["do-thing", "g sub"]
    assert facts.mcp_tools == ["t_one"]
    assert facts.event_types == ["a", "b"]


# ---------- Fail-closed (negative) ----------

def test_dynamic_tool_name_is_unresolvable(tmp_path):
    proj = _mini_project(tmp_path, tool_name="NAME_VAR")
    with pytest.raises(DocSyncError) as exc:
        extract_facts(proj)
    assert exc.value.kind == "unresolvable"


def test_version_mismatch_fails_closed(tmp_path):
    proj = _mini_project(tmp_path, init_version="9.9.9")
    with pytest.raises(DocSyncError) as exc:
        extract_facts(proj)
    assert exc.value.kind == "version_mismatch"


def test_missing_source_fails_closed(tmp_path):
    proj = _mini_project(tmp_path)
    (proj / "luna" / "core" / "events.py").unlink()
    with pytest.raises(DocSyncError) as exc:
        extract_facts(proj)
    assert exc.value.kind == "missing_source"


def test_dynamic_command_owner_is_unresolvable(tmp_path):
    proj = _mini_project(tmp_path)
    (proj / "luna" / "cli.py").write_text(
        "import typer\napp = typer.Typer()\n@get_app().command()\ndef x(): ...\n", encoding="utf-8"
    )
    with pytest.raises(DocSyncError) as exc:
        extract_cli_commands(proj)
    assert exc.value.kind == "unresolvable"


# ---------- Markers ----------

S = "<!-- LUNA:SYNC:START id={0} -->"
E = "<!-- LUNA:SYNC:END id={0} -->"


@pytest.mark.parametrize(
    "text",
    [
        S.format("a") + "\nbody\n",  # missing END
        E.format("a") + "\n",  # END without START
        S.format("a") + "\n" + S.format("b") + "\n" + E.format("b") + "\n" + E.format("a") + "\n",  # nested
        S.format("a") + "\nx\n" + E.format("a") + "\n" + S.format("a") + "\ny\n" + E.format("a") + "\n",  # dup
        S.format("a") + "\nx\n" + E.format("b") + "\n",  # mismatch
        "<!-- LUNA:SYNC:START a -->\nx\n",  # malformed (no id=)
    ],
)
def test_marker_errors_fail_closed(text):
    with pytest.raises(DocSyncError) as exc:
        parse_regions(text)
    assert exc.value.kind == "marker_error"


def test_replace_only_touches_marker_body_byte_exact():
    text = "# Title\nhand written\n" + S.format("version") + "\nOLD\n" + E.format("version") + "\ntail line\n"
    new = replace_regions(text, {"version": "`v1.0`"})
    assert new.startswith("# Title\nhand written\n")
    assert new.endswith("\ntail line\n")
    assert "OLD" not in new and "`v1.0`" in new
    # ids not in `rendered` are left untouched
    assert replace_regions(text, {"other": "z"}) == text


def test_crlf_preserved_and_no_false_drift():
    text = "intro\r\n" + S.format("version") + "\r\n`v1`\r\n" + E.format("version") + "\r\nend\r\n"
    assert check_text("f.md", text, {"version": "`v1`"}).status == "clean"
    new = replace_regions(text, {"version": "`v2`"})
    assert "\r\n" in new and "\n" not in new.replace("\r\n", "")


# ---------- Drift ----------

def test_drift_detected_with_file_line_and_values():
    text = "a\n" + S.format("version") + "\n`v0.2.0`\n" + E.format("version") + "\n"
    report = check_text("README.md", text, {"version": "`v0.3.0`"})
    assert report.status == "drift"
    d = report.drifts[0]
    assert (d.file, d.line, d.marker_id, d.kind) == ("README.md", 3, "version", "content_mismatch")
    assert d.expected == "`v0.3.0`" and d.actual == "`v0.2.0`"


def test_unknown_marker_id_is_drift():
    text = S.format("zzz") + "\nx\n" + E.format("zzz") + "\n"
    assert check_text("f.md", text, {"version": "v"}).drifts[0].kind == "unknown_marker"


def test_no_markers_warns_without_inserting():
    report = check_text("f.md", "plain text\n", {"version": "v"})
    assert report.status == "clean" and report.warnings


def test_render_is_deterministic():
    facts = extract_facts(REPO)
    assert render_regions(facts) == render_regions(facts)
    assert list(render_regions(facts)) == ["version", "cli-commands", "mcp-tools", "event-types", "modules"]


def test_sync_then_check_is_clean_roundtrip(tmp_path):
    proj = _mini_project(tmp_path)
    facts = extract_facts(proj)
    doc = proj / "README.md"
    doc.write_text(
        "x\n" + "".join(S.format(i) + "\nstale\n" + E.format(i) + "\n" for i in render_regions(facts)),
        encoding="utf-8",
    )
    assert check_files(proj, ["README.md"], facts).status == "drift"
    doc.write_text(replace_regions(doc.read_text(encoding="utf-8"), render_regions(facts)), encoding="utf-8")
    assert check_files(proj, ["README.md"], facts).status == "clean"


# ---------- Path confinement ----------

@pytest.mark.parametrize("bad", ["../outside.md", "..\\outside.md", "a/../../outside.md"])
def test_path_traversal_rejected(tmp_path, bad):
    if "\\" in bad and os.name != "nt":
        # On POSIX a backslash is an ordinary file-name character: "..\\outside.md" names a file
        # inside the workspace, so it must resolve there, never outside (CI ubuntu run 47480547262).
        (tmp_path / bad).write_text("x", encoding="utf-8")
        assert safe_path(tmp_path, bad).parent == tmp_path.resolve()
        return
    with pytest.raises(DocSyncError) as exc:
        safe_path(tmp_path, bad)
    assert exc.value.kind == "path_outside_workspace"


def test_absolute_path_rejected(tmp_path):
    with pytest.raises(DocSyncError) as exc:
        safe_path(tmp_path, str(Path(os.path.abspath(os.sep)) / "etc" / "passwd"))
    assert exc.value.kind == "path_outside_workspace"


def test_symlink_escape_rejected(tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "secret.md").write_text("s", encoding="utf-8")
    ws = tmp_path / "ws"
    ws.mkdir()
    try:
        os.symlink(outside, ws / "link", target_is_directory=True)
    except (OSError, NotImplementedError) as exc:
        # Windows without symlink privilege: a directory junction (no privilege needed) exercises
        # the same escape path via Path.resolve().
        if os.name != "nt":
            pytest.skip(f"symlink creation not permitted on this host: {exc}")
        import subprocess

        made = subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(ws / "link"), str(outside)],
            stdin=subprocess.DEVNULL,
            check=False,
            capture_output=True,
            text=True,
        )
        if made.returncode != 0:
            pytest.skip(f"neither symlink nor junction could be created: {exc}; {made.stdout}{made.stderr}")
    with pytest.raises(DocSyncError) as e:
        safe_path(ws, "link/secret.md")
    assert e.value.kind == "path_outside_workspace"


def test_missing_doc_file_fails_closed(tmp_path):
    proj = _mini_project(tmp_path)
    with pytest.raises(DocSyncError) as exc:
        check_files(proj, ["NOPE.md"], extract_facts(proj))
    assert exc.value.kind == "missing_source"
