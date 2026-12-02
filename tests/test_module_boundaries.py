"""The import-linter contract in pyproject.toml must pass on the real code
and must fail when one domain module imports another."""

import shutil
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def run_lint_imports(cwd: Path) -> subprocess.CompletedProcess:
    lint_imports = shutil.which("lint-imports")
    assert lint_imports, "lint-imports not found; run `uv sync`"
    return subprocess.run([lint_imports, "--no-cache"], cwd=cwd, capture_output=True, text=True)


def test_current_code_respects_module_boundaries():
    result = run_lint_imports(ROOT)
    assert result.returncode == 0, result.stdout + result.stderr


def test_cross_module_import_is_rejected(tmp_path):
    shutil.copytree(ROOT / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", tmp_path / "pyproject.toml")
    (tmp_path / "app" / "body" / "leak.py").write_text("import app.skin\n")

    result = run_lint_imports(tmp_path)

    assert result.returncode != 0
    assert "app.body.leak -> app.skin" in result.stdout
