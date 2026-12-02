"""Offline tests for direct Kaggle ZIP-member restoration using HTTP byte ranges."""
from __future__ import annotations

import importlib.util
import io
import tempfile
import unittest
import zipfile
from pathlib import Path

SCRIPT = Path(__file__).with_name("restore_kaggle_checkpoint.py")
SPEC = importlib.util.spec_from_file_location("restore_kaggle_checkpoint", SCRIPT)
RESTORE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
SPEC.loader.exec_module(RESTORE)


class _RangeResponse:
    def __init__(self, data: bytes, start: int, end: int):
        self.status_code = 206
        self.headers = {"Content-Range": f"bytes {start}-{end}/{len(data)}"}
        self.content = data[start:end + 1]

    def close(self):
        pass


class _RangeSession:
    def __init__(self, data: bytes):
        self.data = data
        self.requests = []

    def get(self, url, headers, stream, timeout):
        start, end = headers["Range"].removeprefix("bytes=").split("-", 1)
        start, end = int(start), int(end)
        self.requests.append((start, end))
        return _RangeResponse(self.data, start, end)

    def close(self):
        pass


class KaggleRangeRestoreTests(unittest.TestCase):
    def test_zip_member_is_extracted_via_ranges_without_materializing_archive(self):
        payload = (b"sham-checkpoint-data-" * 5000)
        archive_buffer = io.BytesIO()
        with zipfile.ZipFile(archive_buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr("final_merged.pt", payload)
        archive_bytes = archive_buffer.getvalue()

        session = _RangeSession(archive_bytes)
        reader = RESTORE.HttpRangeReader("https://storage.example/checkpoint.zip", len(archive_bytes), session)
        try:
            with zipfile.ZipFile(reader, "r") as archive:
                entries = [x for x in archive.infolist() if x.filename == "final_merged.pt"]
                self.assertEqual(len(entries), 1)
                self.assertEqual(entries[0].file_size, len(payload))
                with archive.open(entries[0], "r") as member:
                    with tempfile.TemporaryDirectory() as folder:
                        target = Path(folder) / "final_merged.pt"
                        digest = RESTORE._write_stream(member, target, len(payload))
                        self.assertEqual(target.read_bytes(), payload)
                        self.assertEqual(digest, RESTORE.hashlib.sha256(payload).hexdigest())
        finally:
            reader.close()

        self.assertTrue(session.requests)
        self.assertLessEqual(len(session.requests), 2)

    def test_range_reader_rejects_servers_that_ignore_range_requests(self):
        class BadSession:
            def get(self, *args, **kwargs):
                class Response:
                    status_code = 200
                    headers = {}
                    content = b"full object"
                    def close(self):
                        pass
                return Response()
            def close(self):
                pass

        reader = RESTORE.HttpRangeReader("https://storage.example/model.zip", 11, BadSession())
        try:
            with self.assertRaisesRegex(RuntimeError, "did not honor byte ranges"):
                reader.read(4)
        finally:
            reader.close()


if __name__ == "__main__":
    unittest.main()
