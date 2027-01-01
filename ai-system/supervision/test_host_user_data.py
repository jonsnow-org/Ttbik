import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "hosting" / "gh-runner"))
import host


def test_user_data_moves_out_of_tmp_once_and_is_never_overwritten(tmp_path):
    old = tmp_path / "old"
    old.mkdir()
    (old / "m.json").write_text("1")
    env = host.keep_user_data(tmp_path / "user", {"SHAM_MEMORY_DIR": str(old), "SHAM_COMPUTER_HOME": str(tmp_path / "x"), "SHAM_SELF_LEARN_DIR": str(tmp_path / "y")})
    assert (Path(env["SHAM_MEMORY_DIR"]) / "m.json").read_text() == "1" and not old.exists()
    old.mkdir()
    (old / "m.json").write_text("2")
    host.keep_user_data(tmp_path / "user", {"SHAM_MEMORY_DIR": str(old), "SHAM_COMPUTER_HOME": str(old), "SHAM_SELF_LEARN_DIR": str(old)})
    assert (Path(env["SHAM_MEMORY_DIR"]) / "m.json").read_text() == "1"
