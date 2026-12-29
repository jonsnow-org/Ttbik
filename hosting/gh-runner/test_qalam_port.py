"""An earlier Qalam server that ignores TERM is still gone before a new one starts (live 2026-12-29: restarts every ~12 minutes)."""
import os
import subprocess
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.environ.setdefault("HOST_WORK", "/tmp/host-test-work")
_argv = sys.argv
sys.argv = ["host.py", "qalam"]
import host  # noqa: E402
sys.argv = _argv


class EarlierQalam(unittest.TestCase):
    def test_a_stubborn_server_is_killed_and_a_bystander_is_not(self):
        code = "import signal,time; signal.signal(signal.SIGTERM, signal.SIG_IGN); print('up', flush=True); time.sleep(60)"
        old = subprocess.Popen([sys.executable, "-c", code, "/x/test-qalam/serve/server.py"], stdout=subprocess.PIPE)
        other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)", "mentions test-qalam/serve/server.py here"])
        try:
            old.stdout.readline()
            self.assertEqual(host.stop_earlier_qalam("test-qalam/serve/server.py", grace_s=1.0), 1)
            self.assertEqual(old.wait(timeout=5), -9)
            self.assertIsNone(other.poll())
        finally:
            for p in (old, other):
                if p.poll() is None:
                    p.kill()
                p.wait()


if __name__ == "__main__":
    unittest.main()
