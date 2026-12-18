"""Phase 05.8-H.2 — deterministic configuration isolation across working directories.

The application resolves its ``.env`` files to absolute paths (``resolve_env_files``) so a process
launched from the repository root and one launched from ``backend/`` load exactly the same
configuration, and the lookup is disabled under ``APP_ENV=testing`` so automated tests never ingest
a developer's real ``.env`` (which carries CORS origins and cloud secrets). These tests pin that
behaviour from both working directories.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

from cloud_recommender.core.config import (
    Settings,
    default_env_files,
    resolve_env_files,
)

_REPO_ROOT = Path(__file__).resolve().parents[2]
_BACKEND_DIR = _REPO_ROOT / "backend"


def test_resolve_env_files_is_disabled_under_testing() -> None:
    assert resolve_env_files(environ={"APP_ENV": "testing"}) == ()
    # Case/space-insensitive.
    assert resolve_env_files(environ={"APP_ENV": " Testing "}) == ()


def test_resolve_env_files_is_absolute_and_cwd_independent(tmp_path: Path) -> None:
    (tmp_path / ".env").write_text("CORS_ORIGINS=https://example.test\n", encoding="utf-8")
    (tmp_path / "backend").mkdir()
    (tmp_path / "backend" / ".env").write_text("APP_NAME=from-backend\n", encoding="utf-8")
    files = resolve_env_files(repo_root=tmp_path, environ={"APP_ENV": "production"})
    assert files == (str(tmp_path / ".env"), str(tmp_path / "backend" / ".env"))
    assert all(os.path.isabs(f) for f in files)
    # The real repo-root resolution is absolute regardless of the caller's cwd.
    assert all(os.path.isabs(f) for f in resolve_env_files(environ={"APP_ENV": "production"}))


def test_default_env_files_is_the_same_resolver() -> None:
    assert default_env_files is resolve_env_files


def test_testing_settings_never_ingest_a_developer_dotenv() -> None:
    """Under testing, constructing Settings() reads no dotenv, so CORS stays unset by default."""
    os.environ.pop("CORS_ORIGINS", None)
    settings = Settings()
    assert "cors_origins" not in settings.model_fields_set


@pytest.mark.parametrize("cwd", [str(_REPO_ROOT), str(_BACKEND_DIR)])
def test_both_working_directories_resolve_equivalent_testing_config(cwd: str) -> None:
    """A fresh interpreter started from either directory resolves identical (empty) testing env
    files and does not pick up a developer ``.env`` (no ``cors_origins`` in the field set)."""
    code = (
        "import os;"
        "os.environ['APP_ENV']='testing';"
        "import cloud_recommender.core.config as c;"
        "s=c.Settings();"
        "print(repr(c.resolve_env_files()), 'cors_origins' in s.model_fields_set)"
    )
    env = {**os.environ, "APP_ENV": "testing", "PYTHONPATH": str(_BACKEND_DIR / "src")}
    env.pop("CORS_ORIGINS", None)
    result = subprocess.run(
        [sys.executable, "-I", "-c", code],
        cwd=cwd,
        env=env,
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    assert result.stdout.strip() == "() False", result.stdout
