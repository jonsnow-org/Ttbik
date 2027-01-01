"""A round runs Qalam's unit tests before it trains, so it installs what those tests need (2027-01-01: every round after the file tools failed on a missing python-docx)."""
from pathlib import Path


def test_the_round_installs_the_libraries_its_tests_use():
    root = Path(__file__).resolve().parents[2]
    assert 'pip install -e "qalam[files]"' in (root / ".github/workflows/qalam-selfimprove.yml").read_text(encoding="utf-8")
