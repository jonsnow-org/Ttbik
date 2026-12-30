"""Regression: every local module the runtime imports must be shipped inside the Docker image.

The image is built from okx-bot/ with the Dockerfile's COPY lines. exit_ml_forward.py imports backtest.exit_ml, but the
Dockerfile never copied backtest/, so the live container logged "forward exit-ML dataset observer failed:
ModuleNotFoundError: No module named 'backtest'" on every forward_paper cycle.
"""
from __future__ import annotations

import ast
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCKERFILE = ROOT / "Dockerfile"


def _copied_sources() -> list[str]:
    sources: list[str] = []
    for raw in DOCKERFILE.read_text().splitlines():
        line = raw.strip()
        if not line.upper().startswith("COPY "):
            continue
        parts = [p for p in line.split()[1:] if not p.startswith("--")]
        sources.extend(parts[:-1])  # last token is the destination
    return sources


def _stage_image_app(dest: Path) -> None:
    for pattern in _copied_sources():
        matches = sorted(ROOT.glob(pattern)) if any(c in pattern for c in "*?") else [ROOT / pattern]
        for src in matches:
            if not src.exists():
                continue
            target = dest / src.name
            if src.is_dir():
                shutil.copytree(src, target, ignore=shutil.ignore_patterns("__pycache__"), dirs_exist_ok=True)
            else:
                shutil.copy2(src, target)


def _local_imports(py: Path) -> set[str]:
    names: set[str] = set()
    tree = ast.parse(py.read_text(), filename=str(py))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            names.add(node.module)
    return names


class DockerPackagingTests(unittest.TestCase):
    def test_backtest_package_is_copied_into_the_image(self):
        self.assertIn("backtest", _copied_sources())

    def test_every_runtime_module_imports_inside_the_staged_image(self):
        with tempfile.TemporaryDirectory() as tmp:
            app = Path(tmp) / "app"
            app.mkdir()
            _stage_image_app(app)
            shipped = {p.stem for p in app.glob("*.py")} | {p.name for p in app.iterdir() if p.is_dir()}
            local = {p.stem for p in ROOT.glob("*.py")} | {
                p.name for p in ROOT.iterdir() if p.is_dir() and (p / "__init__.py").exists()
            }
            modules = sorted(p.stem for p in app.glob("*.py"))
            self.assertIn("exit_ml_forward", modules)
            missing: list[str] = []
            for py in list(app.glob("*.py")) + list(app.glob("*/*.py")):
                for name in _local_imports(py):
                    top = name.split(".")[0]
                    if top in local and top not in shipped:
                        missing.append(f"{py.relative_to(app)} imports {name}")
            self.assertEqual(missing, [], "runtime imports modules that the Dockerfile does not copy")
            env = dict(os.environ, PYTHONPATH=str(app), PYTHONDONTWRITEBYTECODE="1")
            proc = subprocess.run(
                [sys.executable, "-c", "import exit_ml_forward, forward_paper"],
                cwd=app, env=env, capture_output=True, text=True, timeout=120,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)


if __name__ == "__main__":
    unittest.main()
