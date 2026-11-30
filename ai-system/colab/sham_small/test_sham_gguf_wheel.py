"""The llama-cpp-python wheel is taken from the model's own ModelScope repo first (the cn Studio times out on GitHub release assets)."""
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sham_gguf  # noqa: E402

TAG = "cp%d%d" % sys.version_info[:2]


class HubWheel(unittest.TestCase):
    def setUp(self):
        self.old = os.environ.get("SHAM_GGUF_WHEEL")
        os.environ["SHAM_GGUF_WHEEL"] = f"runtime_wheels/llama_cpp_python-0.3.19-{TAG}-{TAG}-linux_x86_64.whl"

    def tearDown(self):
        if self.old is None:
            os.environ.pop("SHAM_GGUF_WHEEL", None)
        else:
            os.environ["SHAM_GGUF_WHEEL"] = self.old

    def test_mirrored_wheel_is_used(self):
        d = tempfile.mkdtemp()
        asked = []

        def dl(repo, name):
            asked.append((repo, name))
            p = os.path.join(d, os.path.basename(name))
            open(p, "wb").write(b"w")
            return p
        got = sham_gguf.hub_wheel("novaai2026/sham-v2", download=dl)
        self.assertTrue(got and got.endswith(".whl") and os.path.isfile(got))
        self.assertEqual(asked, [("novaai2026/sham-v2", os.environ["SHAM_GGUF_WHEEL"])])

    def test_a_studio_whose_own_repo_lacks_the_wheel_reads_it_from_the_wheel_home(self):
        """Sham v1 (live 2026-11-29): its repo never held the wheel; the account's wheel home does."""
        d = tempfile.mkdtemp()
        asked = []

        def dl(repo, name):
            asked.append(repo)
            if repo != "novaai2026/sham-v2":
                raise FileNotFoundError(name)
            p = os.path.join(d, os.path.basename(name))
            open(p, "wb").write(b"w")
            return p
        old = os.environ.get("SHAM_MS_MODEL")
        os.environ["SHAM_MS_MODEL"] = "novaai2026/sham-merged"
        try:
            got = sham_gguf.hub_wheel(download=dl)
        finally:
            os.environ.pop("SHAM_MS_MODEL", None) if old is None else os.environ.__setitem__("SHAM_MS_MODEL", old)
        self.assertTrue(got and got.endswith(".whl"))
        self.assertEqual(asked, ["novaai2026/sham-merged", "novaai2026/sham-v2"])

    def test_missing_wheel_or_repo_falls_back(self):
        def dl(repo, name):
            raise FileNotFoundError(name)
        self.assertIsNone(sham_gguf.hub_wheel("novaai2026/sham-v2", download=dl))
        self.assertIsNone(sham_gguf.hub_wheel("", download=dl))

    def test_other_python_is_not_offered_the_wheel(self):
        os.environ["SHAM_GGUF_WHEEL"] = "runtime_wheels/llama_cpp_python-0.3.19-cp27-cp27-linux_x86_64.whl"
        self.assertIsNone(sham_gguf.hub_wheel("novaai2026/sham-v2", download=lambda r, n: (_ for _ in ()).throw(AssertionError("must not download"))))

    def test_pinned_default_is_the_glibc_build(self):
        self.assertIn("llama_cpp_python-0.3.38-py3-none-linux_x86_64.whl", sham_gguf.WHEEL)
        os.environ["SHAM_GGUF_WHEEL"] = sham_gguf.WHEEL
        self.assertTrue(sham_gguf.hub_wheel("novaai2026/sham-v2", download=lambda r, n: self._fake(n)))

    def _fake(self, name):
        p = os.path.join(tempfile.mkdtemp(), os.path.basename(name))
        open(p, "wb").write(b"w")
        return p


if __name__ == "__main__":
    unittest.main()
