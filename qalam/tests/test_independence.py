"""The owner's red line (2026-12-30): each model stands alone. Qalam imports nothing of another model and is routed to none."""
import ast
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OTHERS = ("sham", "onecore", "adam", "nova", "tldm")


def test_qalam_imports_no_other_model():
    found = []
    for f in [*ROOT.glob("src/**/*.py"), *ROOT.glob("train/*.py"), *ROOT.glob("serve/*.py"), *ROOT.glob("notebooks/**/*.py")]:
        for node in ast.walk(ast.parse(f.read_text(encoding="utf-8"))):
            names = [a.name for a in node.names] if isinstance(node, ast.Import) else [node.module or ""] if isinstance(node, ast.ImportFrom) else []
            found += [f"{f.name}: {n}" for n in names if n.split(".")[0].lower().startswith(OTHERS)]
    assert found == []


def test_the_site_sends_qalam_messages_to_qalam_only():
    for name in ("qalamHost.ts", "qalamRun.ts"):
        text = (ROOT.parent / "src" / "lib" / name).read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.startswith("import ") and "shamThreads" not in line and "shamMemory" not in line:      # the shared chat tables (per-variant rows), no model
                assert not any(x in line for x in ("shamStudio", "shamAgent", "sham1Agent", "shamRun", "nova")), line
