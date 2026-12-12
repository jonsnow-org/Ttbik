"""Workspace checkpoints (hosting/gh-runner/ws_checkpoint.py): save a changed session, restore it on a new runner, refuse hostile archives. No network: release I/O is injected."""
import io
import os
import sys
import tarfile
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(__file__))
import ws_checkpoint as W  # noqa: E402

DIGEST = "a1b2c3d4e5f60718293a4b5c"
os.environ.setdefault("CRON_SECRET", "test-secret")


def _xor(data: bytes) -> bytes:
    return bytes(b ^ 0x5A for b in data)


def _fake_crypto():
    """a stand-in cipher (the real AES-GCM is tested with assetcrypt itself): the bytes on the fake release are never the plain archive"""
    def encrypt(src, dst, key, name):
        open(dst, "wb").write(b"ENC" + _xor(open(src, "rb").read()))

    def decrypt(src, dst, key, name):
        raw = open(src, "rb").read()
        assert raw.startswith(b"ENC")
        open(dst, "wb").write(_xor(raw[3:]))
    return (lambda secret, name: b"k"), encrypt, decrypt


W._crypto = _fake_crypto


class Store:
    """a fake release: name -> bytes"""
    def __init__(self):
        self.blobs, self.ids = {}, {}

    def upload(self, repo, path):
        name = os.path.basename(path)
        self.blobs[name] = open(path, "rb").read()
        self.ids.setdefault(name, len(self.ids) + 1)
        return True

    def lister(self, repo):
        return [{"name": n, "id": self.ids[n], "updated": "2026-12-12T10:00:00Z", "size": len(b)} for n, b in self.blobs.items()]

    def downloader(self, repo, asset_id, dest):
        name = next(n for n, i in self.ids.items() if i == asset_id)
        open(dest, "wb").write(self.blobs[name])
        return True


class Checkpoints(unittest.TestCase):
    def make_home(self, box: Path, fast: Path) -> Path:
        home = box / DIGEST / "home"
        (home / "repos").mkdir(parents=True)
        (home / "note.txt").write_text("hello 441052127\n")
        (home / "run.sh").write_text("#!/bin/sh\necho hi\n")
        os.chmod(home / "run.sh", 0o755)
        (home / "node_modules" / "pkg").mkdir(parents=True)
        (home / "node_modules" / "pkg" / "x.js").write_text("skip me")
        with open(home / "big.bin", "wb") as f:
            f.truncate(W.MAX_FILE + 1)
        # the hub's own checkout link into its local-disk store, and a hostile link to somewhere else
        store = fast / DIGEST / "Ttbik"
        (store / "src").mkdir(parents=True)
        (store / "src" / "a.ts").write_text("export const a = 1;\n")
        os.symlink(store, home / "repos" / "o-Ttbik")
        outside = box / "secret.txt"
        outside.write_text("do not archive")
        os.symlink(outside, home / "leak.txt")
        return home

    def test_save_then_restore_on_a_new_runner(self):
        with tempfile.TemporaryDirectory() as td:
            old_box, old_fast, new_box = Path(td) / "old", Path(td) / "fast", Path(td) / "new"
            old_box.mkdir(); new_box.mkdir()
            self.make_home(old_box, old_fast)
            store, state, log = Store(), {}, []
            self.assertEqual(W.save_changed(old_box, old_fast, "o/r", state, log.append, uploader=store.upload), 1)
            self.assertIn(f"ws__{DIGEST}.tgz.enc", store.blobs)
            self.assertNotIn(b"441052127", store.blobs[f"ws__{DIGEST}.tgz.enc"])          # ciphertext
            self.assertEqual(W.save_changed(old_box, old_fast, "o/r", state, log.append, uploader=store.upload), 0)   # unchanged: not saved again
            (old_box / DIGEST / "home" / "note.txt").write_text("changed")
            self.assertEqual(W.save_changed(old_box, old_fast, "o/r", state, log.append, uploader=store.upload), 1)
            n = W.restore_all(new_box, "o/r", log.append, lister=store.lister, downloader=store.downloader)
            self.assertEqual(n, 1)
            home = new_box / DIGEST / "home"
            self.assertEqual((home / "note.txt").read_text(), "changed")
            self.assertEqual((home / "repos" / "o-Ttbik" / "src" / "a.ts").read_text(), "export const a = 1;\n")   # the checkout came back under the link's name, as real files
            self.assertTrue(os.access(home / "run.sh", os.X_OK))
            self.assertFalse((home / "node_modules").exists())                              # dependency folders are skipped
            self.assertFalse((home / "big.bin").exists())                                   # files over the cap are skipped
            self.assertFalse((home / "leak.txt").exists())                                  # a link to somewhere else is never stored or followed
            self.assertEqual(W.restore_all(new_box, "o/r", log.append, lister=store.lister, downloader=store.downloader), 0)   # already there: left alone

    def test_a_session_over_the_total_cap_is_not_saved(self):
        with tempfile.TemporaryDirectory() as td:
            box, fast = Path(td) / "b", Path(td) / "f"
            home = box / DIGEST / "home"
            home.mkdir(parents=True)
            old = W.MAX_TOTAL
            W.MAX_TOTAL = 1000
            try:
                (home / "a.bin").write_bytes(b"x" * 700)
                (home / "b.bin").write_bytes(b"x" * 700)
                store = Store()
                self.assertEqual(W.save_changed(box, fast, "o/r", {}, lambda *_: None, uploader=store.upload), 0)
                self.assertEqual(store.blobs, {})
            finally:
                W.MAX_TOTAL = old

    def test_hostile_archives_are_refused(self):
        with tempfile.TemporaryDirectory() as td:
            evil = os.path.join(td, "evil.tgz")
            with tarfile.open(evil, "w:gz") as tar:
                for name, data in (("../escape.txt", b"x"), ("/abs.txt", b"x"), ("ok/fine.txt", b"fine")):
                    ti = tarfile.TarInfo(name)
                    ti.size = len(data)
                    tar.addfile(ti, io.BytesIO(data))
                link = tarfile.TarInfo("ln")
                link.type = tarfile.SYMTYPE
                link.linkname = "/etc/passwd"
                tar.addfile(link)
            home = Path(td) / "home"
            self.assertEqual(W.safe_extract(evil, home), 1)
            self.assertEqual((home / "ok" / "fine.txt").read_text(), "fine")
            self.assertFalse((Path(td) / "escape.txt").exists())
            self.assertFalse((home / "abs.txt").exists())
            self.assertFalse((home / "ln").exists() or (home / "ln").is_symlink())


if __name__ == "__main__":
    unittest.main()
