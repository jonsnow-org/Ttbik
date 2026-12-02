"""The slot state is written lazily: not after every job (that stalled the next step of the same conversation 380-430 s on the 9B Studio, 2026-12-02), but when another
conversation takes the slot or the Studio is quiet, and only when writing is cheaper than reading again.
Run: python -m unittest ai-system/modelscope-coder/tests/test_slot_lazy.py"""
import importlib.util
import os
import tempfile
import unittest
from pathlib import Path

os.environ["CODER_MODEL_PATH"] = "/nonexistent"
spec = importlib.util.spec_from_file_location("coder_app_lazy", os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "app.py"))
app = importlib.util.module_from_spec(spec)
spec.loader.exec_module(app)


class Lazy(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        app.SLOT_DIR = Path(self.tmp.name)
        app.SLOT_LAZY = True
        app._LAST.update(conv="", start="")
        app._DIRTY.clear()
        app._IO.update(save_mbps=0.0, read_tps=0.0, saves=0, skipped=0, last_save_s=0.0, last_mb=0.0, last_reason="")
        self.calls = []
        self.size = 10

        def fake(action, filename):
            self.calls.append((action, filename))
            if action == "save":
                (app.SLOT_DIR / filename).write_bytes(b"x" * self.size)
            return action == "save" or (app.SLOT_DIR / filename).is_file()
        app._slot_call = fake

    def tearDown(self):
        self.tmp.cleanup()

    def job(self, conv, start="S", total=3000):
        return {"conv": conv, "start": start, "prefill": {"total": total, "processed": total, "cache": 0, "time_ms": 1000 * total / 4}, "status": "done"}

    def saves(self):
        return [c for c in self.calls if c[0] == "save"]

    def test_a_finished_job_writes_nothing(self):
        app._slot_after(self.job("a"))
        self.assertEqual(self.saves(), [])
        self.assertTrue(app._DIRTY)

    def test_the_next_step_of_the_same_conversation_writes_nothing(self):
        app._slot_after(self.job("a"))
        app._slot_before({"conv": "a", "start": "S"})
        self.assertEqual(self.saves(), [])

    def test_another_conversation_makes_the_slot_state_be_written_first(self):
        app._slot_after(self.job("a"))
        app._slot_before({"conv": "b", "start": "S"})
        self.assertEqual(len(self.saves()), 1)
        self.assertTrue(any(f.name.startswith("a-") for f in app.SLOT_DIR.glob("*.bin")))
        self.assertFalse(app._DIRTY)

    def test_quiet_studio_writes_it_through_the_idle_flush(self):
        app._slot_after(self.job("a"))
        app._slot_flush("idle")
        self.assertEqual(len(self.saves()), 1)
        self.assertEqual(app._IO["saves"], 1)

    def test_a_write_slower_than_reading_again_is_skipped(self):
        app._IO.update(save_mbps=0.1, last_mb=400.0, read_tps=4.0)      # 4000 s to write, 750 s to read 3000 tokens
        app._slot_after(self.job("a"))
        app._slot_flush("idle")
        self.assertEqual(self.saves(), [])
        self.assertEqual(app._IO["skipped"], 1)

    def test_a_cheap_write_is_kept(self):
        app._IO.update(save_mbps=50.0, last_mb=400.0, read_tps=4.0)     # 8 s to write, 750 s to read
        app._slot_after(self.job("a"))
        app._slot_flush("idle")
        self.assertEqual(len(self.saves()), 1)

    def test_reading_speed_is_measured_from_the_jobs(self):
        app._slot_after(self.job("a", total=3000))
        self.assertAlmostEqual(app._IO["read_tps"], 4.0, places=1)

    def test_lazy_off_is_the_earlier_way(self):
        app.SLOT_LAZY = False
        app._slot_after(self.job("a"))
        self.assertEqual(len(self.saves()), 1)

    def test_after_a_server_restart_the_next_request_restores_instead_of_trusting_the_old_slot(self):
        app._slot_after(self.job("a"))
        (app.SLOT_DIR / "_start_S.bin").write_bytes(b"x")
        app._slot_forget("test restart")                      # llama-server exited and came back: its slot is empty
        self.assertEqual(app._LAST, {"conv": "", "start": ""})
        self.assertFalse(app._DIRTY)
        self.calls.clear()
        app._slot_before({"conv": "a", "start": "S"})          # the same conversation that the Studio thought it still held
        self.assertIn(("restore", "_start_S.bin"), self.calls)


class Busy(unittest.TestCase):
    def test_wait_idle_polls_until_the_slot_is_free(self):
        import http.server, threading, json as _j
        seq = [True, True, False]

        class H(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a): pass
            def do_GET(self):
                busy = seq.pop(0) if seq else False
                self.send_response(200); self.send_header("Content-Type", "application/json"); self.end_headers()
                self.wfile.write(_j.dumps([{"id": 0, "is_processing": busy}]).encode())
        srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), H)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = app.LLAMA_PORT
        app.LLAMA_PORT = srv.server_address[1]
        try:
            self.assertTrue(app._slot_wait_idle(10))
            self.assertEqual(seq, [])
        finally:
            app.LLAMA_PORT = port
            srv.shutdown()

    def test_ubatch_is_small_enough_to_honour_a_cancel_quickly(self):
        self.assertLessEqual(app.UBATCH, 128)
        self.assertLessEqual(app.BATCH, 128)           # llama-server looks at a cancel once per -b batch (default 2048 tokens = ~455 s here), not per -ub


if __name__ == "__main__":
    unittest.main()
