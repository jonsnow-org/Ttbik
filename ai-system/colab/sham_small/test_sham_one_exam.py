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
            for a, b, word in E.CASES:
                for _n, canned, req, _want in E.outside(a, b, word):
                    if req == request:
                        tool = next(iter(canned))
                        return {"type": "final", "text": steps[-1]["result"]} if steps else {"type": "call", "name": tool, "arguments": {}}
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
        self.assertEqual(r, {"passed": 20, "total": 20, "outside": 8, "outside_total": 8})
        self.assertTrue(E.passed(r))

    def test_a_model_that_does_nothing_fails_early_and_history_is_measured(self):
        asked = []
        r = E.agent(lambda q, s: asked.append(1) or {"type": "stuck", "text": ""}, lambda *a: "", lambda s, p: "")
        self.assertFalse(E.passed(r))
        self.assertLess(len(asked), 20)
        self.assertFalse(E.passed(E.history(lambda q, t: "مرحبا")))


if __name__ == "__main__":
    unittest.main()


def test_files_alone_do_not_open_the_agent():
    import sham_one_exam as E
    assert not E.passed({"passed": 14, "total": 20, "outside": 2, "outside_total": 8})
    assert E.passed({"passed": 15, "total": 20, "outside": 5, "outside_total": 8})


def test_the_outside_tasks_are_answered_from_text_written_here():
    import sham_one_exam as E
    names = [n for n, *_ in E.outside(1, 2, "w")]
    assert names == ["web", "page", "repo", "delegate"]

    def move(request, steps):
        canned = {n: (c, w) for a, b, word in E.CASES for n, c, r, w in E.outside(a, b, word) if r == request for n in c}
        if canned and not steps:
            return {"type": "call", "name": next(iter(canned)), "arguments": {}}
        return {"type": "final", "text": str(steps[-1]["result"]) if steps else "أهلًا"}

    result = E.agent(move, lambda *a: "ok", lambda *a: "")
    assert result["outside"] >= 4 and result["outside_total"] == 8
