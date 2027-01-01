import unittest

import sham_one_exam as E


class ExamTest(unittest.TestCase):
    def test_a_model_that_does_the_work_passes(self):
        files = {}

        def execute(session, name, args):
            if name == "computer_write":
                files[(session, args["path"])] = args["content"]
            return "ok"

        def move(request, steps):
            name = next(n for n in ("write", "read", "edit", "compute", "recover", "greet") if mark[n] in request)
            for case in E.CASES:
                for n, _setup, req, _check in E.tasks(*case):
                    if req == request:
                        a, b, word = case
                        f = f"notes/{word}.txt"
                        if n == "write" and not steps:
                            return {"type": "call", "name": "computer_write", "arguments": {"path": f, "content": f"{word} {a}"}}
                        if n == "edit" and not steps:
                            return {"type": "call", "name": "computer_write", "arguments": {"path": f, "content": f"{word} {b}"}}
                        return {"type": "final", "text": str(a * b) if n == "compute" else str(a)}
            raise AssertionError(name)

        mark = {"write": "أنشئ", "read": "بداخل", "edit": "غيّر", "compute": "times", "recover": "وإن لم", "greet": "مرحبا"}
        r = E.agent(move, execute, lambda s, p: files.get((s, p), ""))
        self.assertEqual(r, {"passed": 12, "total": 12})
        self.assertTrue(E.passed(r))

    def test_a_model_that_does_nothing_fails_early_and_history_is_measured(self):
        asked = []
        r = E.agent(lambda q, s: asked.append(1) or {"type": "stuck", "text": ""}, lambda *a: "", lambda s, p: "")
        self.assertFalse(E.passed(r))
        self.assertLess(len(asked), 12)
        self.assertFalse(E.passed(E.history(lambda q, t: "مرحبا")))


if __name__ == "__main__":
    unittest.main()
