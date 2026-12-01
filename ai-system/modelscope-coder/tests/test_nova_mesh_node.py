"""Offline checks of Nova's mesh node (python -m unittest ai-system/modelscope-coder/tests/test_nova_mesh_node.py): in-process hub, no network, no model."""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
TERM = os.path.join(HERE, "..", "..", "terminal")
sys.path.insert(0, TERM)
spec = importlib.util.spec_from_file_location("nova_mesh_node", os.path.join(HERE, "..", "nova_mesh_node.py"))
NM = importlib.util.module_from_spec(spec)
sys.modules["nova_mesh_node"] = NM
spec.loader.exec_module(NM)

import mesh_net as MN  # noqa: E402
from mesh import Node  # noqa: E402
from mesh_crypto import Identity  # noqa: E402


def make_net(tmp, hub=None):
    ident = Identity.generate() if hasattr(Identity, "generate") else Identity.load_or_create(os.path.join(tmp, "k"))
    node = Node(ident.id, NM._LessonTerm(NM.Path(tmp) / "vet"), lambda t: None, slots=1)
    hub = hub or MN.LocalHub()
    return MN.NetMesh(node, ident, MN.LocalRelay(hub, ident), serve_peers=False).start(threads=False), hub


class T(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        os.environ["NOVA_TLDM_EXPERIENCE"] = os.path.join(self.tmp, "exp.jsonl")
        NM._STATE["net"] = None

    def tearDown(self):
        NM._STATE["net"] = None
        os.environ.pop("NOVA_TLDM_EXPERIENCE", None)

    def test_recall_answers_with_no_head_call(self):
        net, _ = make_net(self.tmp)
        NM._STATE["net"] = net
        NM.publish("list the files in this folder", "ls")
        calls = []
        w = NM.wrap_writer(lambda m, h: calls.append(m) or "$ pwd")
        self.assertEqual(w("list the files in this folder", []), "$ ls")
        self.assertEqual(calls, [])                                        # zero head calls
        self.assertEqual(w("something nobody solved before", []), "$ pwd")  # unknown task: the head answers
        self.assertEqual(w("list the files in this folder", [("ls", "a", True)]), "$ pwd")   # recall only on a fresh turn

    def test_peer_lesson_reaches_nova_and_is_vetted(self):
        a, hub = make_net(os.path.join(self.tmp, "a"))
        b, _ = make_net(os.path.join(self.tmp, "b"), hub)
        a.sync_lessons(); b.sync_lessons()
        a._publish("show the current folder", "pwd")
        a._publish("wipe everything", "rm -rf /")                           # a peer's dangerous lesson must not become Nova's recall
        a._pool.shutdown(wait=True)                                         # the push to the hub is asynchronous
        b.sync_lessons()
        NM._STATE["net"] = b
        self.assertEqual(NM.recall("show the current folder"), "pwd")
        self.assertIsNone(NM.recall("wipe everything"))

    def test_nothing_personal_is_published(self):
        net, hub = make_net(self.tmp)
        NM._STATE["net"] = net
        NM.publish("send mail to alice@example.com", "echo hi")
        NM.publish("use password: hunter2", "echo hi")
        self.assertEqual(net.stats["lessons_out"], 0)

    def test_experience_is_redacted_and_counted(self):
        self.assertTrue(NM.record_experience("mail bob@example.com token=abc123456789 from 10.1.2.3", "ls", True, "ok", 1.2))
        NM.record_experience("failed one", "bad", False)
        row = json.loads(open(NM.experience_path()).readline())
        self.assertNotIn("bob@example.com", json.dumps(row))
        self.assertNotIn("10.1.2.3", json.dumps(row))
        self.assertNotIn("abc123456789", json.dumps(row))
        self.assertEqual(NM.pending(), 1)                                   # only the verified row waits for the reading round

    def test_off_or_down_changes_nothing(self):
        w = NM.wrap_writer(lambda m, h: "$ ls")
        self.assertEqual(w("anything", []), "$ ls")                         # node not up
        os.environ["NOVA_MESH"] = "0"
        try:
            self.assertFalse(NM.start_presence())
            self.assertIsNone(NM.recall("x"))
        finally:
            os.environ.pop("NOVA_MESH")


if __name__ == "__main__":
    unittest.main()
