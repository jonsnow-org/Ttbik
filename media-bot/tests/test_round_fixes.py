import tempfile
import unittest
from pathlib import Path

from services import archive
from services.downloader import MAX_FILE_BYTES, _expected_size, _too_large_error, cleanup_download_directory, friendly_reason
from services.store import store


class RoundFixTests(unittest.TestCase):
    def test_cobalt_temp_directory_is_cleaned(self):
        temp_root = Path(tempfile.mkdtemp(prefix="cobalt_"))
        f = temp_root / "video.mp4"
        f.write_bytes(b"x")
        self.assertTrue(cleanup_download_directory(f))
        self.assertFalse(temp_root.exists())

    def test_expected_size_from_merged_formats(self):
        self.assertEqual(_expected_size({"filesize": 10}), 10)
        self.assertEqual(_expected_size({"requested_formats": [{"filesize": 5}, {"filesize_approx": 7}]}), 12)
        self.assertEqual(_expected_size({}), 0)

    def test_too_large_error_gets_the_lower_quality_message(self):
        msg = friendly_reason(_too_large_error(MAX_FILE_BYTES * 2))
        self.assertIn("جودة أقل", msg)

    def test_cached_file_id_is_kept_in_saved_store(self):
        archive.set_cached_file_id("https://youtu.be/zz", "video", "720", "FILEID")
        key = archive.store_cache_key("https://youtu.be/zz", "video", "720")
        self.assertEqual(store.file_cache.get(key), "FILEID")
        self.assertEqual(archive.get_cached_file_id("https://youtu.be/zz", "video", "720"), "FILEID")


if __name__ == "__main__":
    unittest.main()
