

"""Requirement 27.7: the commands of the first 10 minutes run in a clean directory without an API key and exit
with the codes the README table states."""
from __future__ import annotations

import os
import shlex
import subprocess
import sys
from pathlib import Path

from tests.test_docs_claims import quickstart_rows


def test_quickstart_commands_return_documented_exit_codes(tmp_path: Path) -> None:
    env = {k: v for k, v in os.environ.items() if k not in {"GEMINI_API_KEY", "OPENAI_API_KEY", "DEEPSEEK_API_KEY"}}
    env.update({"PYTHONUTF8": "1", "NO_COLOR": "1"})
    for name in ("LUNA_STORAGE_DIR", "LUNA_TICKETS_DIR", "LUNA_APPROVAL_TOKEN"):
        env.pop(name, None)
    rows = quickstart_rows()
    assert rows
    for command, expected in rows:
        argv = shlex.split(command)
        assert argv[0] == "luna"
        done = subprocess.run(
            [sys.executable, "-m", "luna.cli", *argv[1:]],
            cwd=tmp_path, env=env, capture_output=True, text=True, encoding="utf-8", timeout=120, check=False,
        )
        assert done.returncode == expected, f"{command}: exit {done.returncode}, wanted {expected}\n{done.stdout}\n{done.stderr}"
