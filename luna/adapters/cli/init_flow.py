"""`luna init`: first-run scaffolding (Requirement 27.1 to 27.4).

Creates `.luna/` and a `.env` from the template of `luna.settings.render_env_template`, never overwrites an existing
`.env`, and reports the configuration a live run still needs. Running it twice leaves the same files.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from luna.settings import LunaSettings, missing_required, render_env_template

LUNA_DIR_NAME = ".luna"
ENV_FILE_NAME = ".env"


@dataclass(frozen=True)
class InitReport:
    luna_dir_created: bool
    env_created: bool
    missing_required: list[str]


def run_init(root: Path, settings: LunaSettings) -> InitReport:
    luna_dir = root / LUNA_DIR_NAME
    luna_dir_created = not luna_dir.is_dir()
    luna_dir.mkdir(parents=True, exist_ok=True)
    env_path = root / ENV_FILE_NAME
    env_created = not env_path.exists()
    if env_created:
        env_path.write_text(render_env_template(), encoding="utf-8", newline="\n")
    return InitReport(luna_dir_created, env_created, missing_required(settings))
