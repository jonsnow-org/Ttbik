"""A quote that differs only in indentation or look-alike characters still edits the one place it means; anything ambiguous edits nothing."""
import pytest

from qalam.fileops import FileError, Workspace


def test_indentation_is_forgiven_and_kept(tmp_path):
    ws = Workspace(tmp_path)
    ws.write_text("a.py", "def f():\n        x = 1   \n        return x\n")
    ws.edit_text("a.py", "x = 1\nreturn x", "x = 2\nreturn x")
    assert (tmp_path / "a.py").read_text() == "def f():\n        x = 2\n        return x\n"


def test_two_places_or_none_change_nothing(tmp_path):
    ws = Workspace(tmp_path)
    ws.write_text("a.txt", "  one\nmid\n    one\n")
    for old in ("one\t", "two"):
        with pytest.raises(FileError):
            ws.edit_text("a.txt", old, "three")
