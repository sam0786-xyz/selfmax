"""The import-linter contract in pyproject.toml must pass on the real code
and must fail when one domain module imports another."""

import re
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


DOMAIN_COLLECTION = re.compile(r"[\"'](finance|body|skin|growth)_[a-z_]+[\"']")


def test_modules_name_only_their_own_collections():
    """Firestore collections are named `<module>_<thing>`; a module's code must
    not name another module's collections."""
    offenders = [
        f"{path.relative_to(ROOT)}: {match[0]}"
        for path in (ROOT / "app").rglob("*.py")
        for match in DOMAIN_COLLECTION.finditer(path.read_text())
        if path.relative_to(ROOT / "app").parts[0] != match[1]
    ]
    assert offenders == []
