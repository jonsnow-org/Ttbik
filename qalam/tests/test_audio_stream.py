"""The audio codec reads its archives as a stream (no seeking); the decoder seeks. Every audio session died on that until the file was read into memory first."""
import contextlib
import io
import sys
import tarfile
from pathlib import Path

import pytest

sf = pytest.importorskip("soundfile")
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
import audio_codec as A  # noqa: E402


class _Stream(io.RawIOBase):
    def __init__(self, data: bytes) -> None:
        self.data = io.BytesIO(data)

    def read(self, n: int = -1) -> bytes:
        return self.data.read(n)

    def seekable(self) -> bool:
        return False


def test_a_recording_inside_a_streamed_archive_is_read(tmp_path, monkeypatch):
    import numpy as np
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as tar:
        flac = io.BytesIO()
        sf.write(flac, (np.random.rand(48000) - 0.5).astype("float32"), 16000, format="FLAC")
        info = tarfile.TarInfo("x/0.flac")
        info.size = len(flac.getvalue())
        flac.seek(0)
        tar.addfile(info, flac)
    monkeypatch.setattr(A, "_open", lambda url: contextlib.closing(_Stream(out.getvalue())))
    assert len(A.read_tar("http://h/a.tar.gz", tmp_path, 1, lambda *_: None)) == 1
