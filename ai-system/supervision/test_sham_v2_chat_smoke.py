"""Offline checks for Sham v2's native-role chat route (no identity answer interception)."""
from pathlib import Path
import unittest

ROOT = Path(__file__).resolve().parents[2]
SMOKE = Path(__file__).with_name("sham_v2_chat_smoke.py")


class ShamV2ChatRouteTests(unittest.TestCase):
    def test_live_smoke_does_not_reject_or_rewrite_identity_answers(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertNotIn("check_identity_answer", source)
        self.assertNotIn("identified itself as Nova", source)
        self.assertNotIn("did not identify itself as Sham", source)
        self.assertNotIn("echoed the identity question", source)

    def test_studio_uses_native_role_messages_without_identity_system_prompt(self):
        runtime = (ROOT / "ai-system" / "colab" / "sham_small" / "sham_studio_chat.py").read_text(encoding="utf-8")
        app = (ROOT / "ai-system" / "modelscope-sham" / "app.py").read_text(encoding="utf-8")
        self.assertIn("def qwen3_chat_messages(", runtime)
        self.assertNotIn("QWEN3_SYSTEM", runtime)
        self.assertIn("def generate_chat(", app)
        self.assertIn('api_name="generate_chat"', app)

    def test_live_smoke_waits_for_the_new_context_before_calling_it_ready(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn('context >= 4096', source)
        self.assertIn("before the 300s deadline", source)

    def test_generate_tldm_is_posted_positionally_to_the_plain_endpoint(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn('if api == "generate_tldm":', source)
        self.assertIn('f"{BASE}/gradio_api/call/generate_tldm"', source)
        self.assertIn('{"data": tldm_data(payload)}', source)
        self.assertNotRegex(
            source,
            r'call/v2/\{api\}".*generate_tldm|generate_tldm.*"call/v2',
        )
        # 13 Interface inputs, same order as app.py
        import importlib.util
        spec = importlib.util.spec_from_file_location("sham_v2_chat_smoke", SMOKE)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        data = m.tldm_data({
            "messages_json": "[]", "session": "s", "max_new_tokens": 256, "tldm_flag": 1,
            "confirm_cmd": "", "confirm_ok": 0, "deny_list": "", "owner": 0,
            "resume_tool_name": "web_search", "resume_tool_arguments_json": "{}",
            "resume_tool_result": "ok", "resume_tool_error": 0, "resume_tool_request_id": "req-1",
        })
        self.assertEqual(len(data), 13)
        self.assertEqual(data[0], "[]")
        self.assertEqual(data[1], "s")
        self.assertEqual(data[2], 256)
        self.assertEqual(data[8], "web_search")
        self.assertEqual(data[12], "req-1")
        app = (ROOT / "ai-system" / "modelscope-sham" / "app.py").read_text(encoding="utf-8")
        self.assertIn('api_name="generate_tldm"', app)

    def test_international_deploy_is_held_while_the_ai_account_is_blacklisted(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy-modelscope-sham-v2-ai.yml").read_text(encoding="utf-8")
        self.assertIn("workflow_dispatch", workflow)
        # Automatic push/workflow_run must not call the blacklisted accounts.
        on_block = self._on_block(".github/workflows/deploy-modelscope-sham-v2-ai.yml")
        self.assertIn("workflow_dispatch", on_block)
        self.assertNotIn("push:", on_block)
        self.assertNotIn("workflow_run:", on_block)
        self.assertNotIn("schedule:", on_block)

    def test_official_smoke_falls_back_to_cn_when_the_flag_is_on(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn("def apply_cn_fallback_if_international_is_blocked", source)
        self.assertIn("SHAM_V2_CN_FALLBACK", source)
        self.assertIn("DEFAULT_V2_CN_URL = \"https://studio-novaai2026-sham-v2-server.api-inference.modelscope.net\"", source)
        self.assertIn("novaai2026/sham-v2", source)
        workflow = (ROOT / ".github" / "workflows" / "sham-v2-chat-smoke.yml").read_text(encoding="utf-8")
        self.assertIn("SHAM_V2_CN_FALLBACK", workflow)
        self.assertIn("MODELSCOPE_AI_TOKEN", workflow)
        self.assertIn("studio-novaai2026-sham-v2-server", source)

    def test_long_tldm_case_has_a_cn_budget(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sham_v2_chat_smoke", SMOKE)
        m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(m)
        long = next(c for c in m.TLDM_CASES if c["id"] == "long")
        self.assertEqual(long.get("max_new_tokens"), 64)
        self.assertGreaterEqual(int(long.get("timeout") or 0), 420)

    def test_agent_step_follow_up_waits_for_the_single_slot_and_allows_300s(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn("The Studio has one slot", source)
        self.assertIn('call("agent_step", follow_up, timeout=300)', source)
        self.assertIn("line_buffering=True", source)

    def test_official_deploy_smoke_uses_the_international_studio(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn("https://studio-jonjithup-sham-v2-server.api-inference.modelscope.ai", source)
        self.assertIn('DEFAULT_V2_MODEL = "Jonjithup/sham-v2"', source)
        workflow = (ROOT / ".github" / "workflows" / "sham-v2-chat-smoke.yml").read_text(encoding="utf-8")
        self.assertIn("studio-jonjithup-sham-v2-server.api-inference.modelscope.ai", workflow)
        self.assertIn("MODELSCOPE_AI_TOKEN", workflow)
        self.assertIn("Jonjithup/sham-v2", workflow)
        cn = (ROOT / ".github" / "workflows" / "deploy-modelscope-sham-v2.yml").read_text(encoding="utf-8")
        self.assertIn("SHAM_V2_URL: https://studio-novaai2026-sham-v2-server.api-inference.modelscope.net", cn)
        self.assertIn("SHAM_V2_EXPECTED_MODEL: novaai2026/sham-v2", cn)

    def _on_block(self, relative):
        source = (ROOT / relative).read_text(encoding="utf-8")
        lines, seen = [], False
        for line in source.splitlines():
            if line.startswith("on:"):
                seen = True
                lines.append(line)
                continue
            if seen:
                if line and not line.startswith((" ", "	", "#")):
                    break
                lines.append(line)
        return "\n".join(lines)

    def test_modelscope_probe_mirror_and_warm_workflows_are_manual_only(self):
        # Both ModelScope accounts are blacklisted: these must not run on schedule, push, or workflow_run.
        paths = [
            ".github/workflows/keep-warm-chat-studios.yml",
            ".github/workflows/sham-v2-mirror-ai.yml",
            ".github/workflows/media-studio-probe.yml",
            ".github/workflows/computer-hub-status-probe.yml",
            ".github/workflows/computer-hub-tap-probe.yml",
            ".github/workflows/computer-latency-probe.yml",
            ".github/workflows/computer-hub-live-verify.yml",
            ".github/workflows/modelscope-computer-live-smoke.yml",
            ".github/workflows/computer-hub-bench.yml",
            ".github/workflows/computer-hub-terminal-browser-smoke.yml",
            ".github/workflows/sham-v2-chat-smoke.yml",
            ".github/workflows/modelscope-inventory.yml",
            ".github/workflows/modelscope-model-repos.yml",
            ".github/workflows/sham-pro-live-repeat.yml",
        ]
        for rel in paths:
            on_block = self._on_block(rel)
            with self.subTest(rel):
                self.assertIn("workflow_dispatch", on_block)
                self.assertNotIn("schedule:", on_block)
                self.assertNotIn("workflow_run:", on_block)
                self.assertNotIn("push:", on_block)
                self.assertNotIn("pull_request:", on_block)

    def test_modelscope_deploy_workflows_are_manual_only(self):
        # Both ModelScope accounts are blacklisted: deploys must not run on push, schedule, or workflow_run.
        paths = [
            ".github/workflows/deploy-modelscope-sham-v2.yml",
            ".github/workflows/deploy-modelscope-sham-v2-ai.yml",
            ".github/workflows/deploy-modelscope-sham-v2-overflow.yml",
            ".github/workflows/deploy-modelscope-media.yml",
            ".github/workflows/deploy-modelscope-coder.yml",
            ".github/workflows/deploy-minicpmo-big.yml",
            ".github/workflows/deploy-epicrealism-image-test.yml",
            ".github/workflows/deploy-juggernaut-ragnarok-image-test.yml",
            ".github/workflows/sham-modelscope.yml",
            ".github/workflows/sync-sham-v2-runtime-code.yml",
            ".github/workflows/tldm-nova-gguf-head.yml",
        ]
        for rel in paths:
            on_block = self._on_block(rel)
            with self.subTest(rel):
                self.assertIn("workflow_dispatch", on_block)
                self.assertNotIn("schedule:", on_block)
                self.assertNotIn("workflow_run:", on_block)
                self.assertNotIn("push:", on_block)

    def test_deploy_enables_native_tool_calls_in_the_private_sham_v2_studio(self):
        workflow = (ROOT / ".github" / "workflows" / "deploy-modelscope-sham-v2.yml").read_text(encoding="utf-8")
        self.assertIn('set_secret SHAM_NATIVE_TOOL_CALLS "1"', workflow)

    def test_deploy_waits_for_the_new_app_context_not_the_previous_container(self):
        # A redeploy keeps the PREVIOUS container answering until the new one is up. The
        # pre-2026-10-30 app reports "ready" WITHOUT context_tokens; accepting that made the
        # deploy pass its own gate and then fail the chat smoke on a context window of 0.
        for name in ("deploy-modelscope-sham-v2.yml", "deploy-modelscope-sham-v2-overflow.yml"):
            workflow = (ROOT / ".github" / "workflows" / name).read_text(encoding="utf-8")
            self.assertIn("context_tokens", workflow, name)
            self.assertIn('"$ctx" -ge 4096', workflow, name)
            # The steps run under `bash -e`, so a failing grep in the assignment must be
            # tolerated (`|| true`) or the deploy aborts with no message.
            self.assertIn("head -1 || true)", workflow, name)

    def test_the_computer_runs_inside_the_models_own_loop_not_behind_a_command_api(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertNotIn("box_do", source)
        self.assertNotIn("COMPUTER_STUDIO_URL", source)
        self.assertNotIn("sham-v2-video-server", source)
        self.assertIn('embedded_step', source)

    def test_live_smoke_requires_the_model_to_choose_and_execute_its_own_terminal_tool(self):
        source = SMOKE.read_text(encoding="utf-8")
        self.assertIn('call("agent_step"', source)
        self.assertIn('"- computer_run(command, cwd?, timeout?)', source)
        self.assertIn("Sham v2 itself selected computer_run", source)
        self.assertIn("generated_command", source)




class TldmVerdictTests(unittest.TestCase):
    """The T-LDM smoke reports real success: the head's fixed line is a failure, not a PASS (2026-11-25)."""

    def setUp(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location("sham_v2_chat_smoke", SMOKE)
        self.m = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(self.m)

    def test_fixed_line_is_not_a_pass(self):
        ok, why = self.m.tldm_verdict({"type": "text", "text": "تعذّر عليّ تحديد أمر مناسب لهذا الطلب.", "tldm": True})
        self.assertFalse(ok)
        self.assertIn("fixed line", why)
        ok, why = self.m.tldm_verdict(
            {"type": "text", "text": "I could not finish within the allowed number of steps.", "tldm": True},
            {"id": "short", "messages": [{"role": "user", "content": "مرحبا"}]},
        )
        self.assertFalse(ok)
        self.assertIn("fixed line", why)

    def test_a_real_body_answer_passes_without_a_command(self):
        """Conversation and head-failure fallthrough are body answers; a command is not required."""
        ok, why = self.m.tldm_verdict(
            {"type": "text", "text": "أهلاً، كيف أساعدك؟", "tldm": True, "body": True},
            {"id": "short", "messages": [{"role": "user", "content": "مرحبا"}]},
        )
        self.assertTrue(ok, why)
        ok, why = self.m.tldm_verdict(
            {"type": "text", "text": "في المجلد عدة ملفات.", "tldm": True, "body": True},
            {"id": "computer", "messages": [{"role": "user", "content": "how many files are in this folder?"}], "computer": True},
        )
        self.assertTrue(ok, why)

    def test_garbled_reply_is_not_a_pass(self):
        ok, _ = self.m.tldm_verdict({"type": "text", "text": "حفظت �", "computer_steps": [{"command": "ls", "ok": True}]})
        self.assertFalse(ok)

    def test_working_command_with_readable_reply_passes(self):
        ok, _ = self.m.tldm_verdict({"type": "text", "text": "في المجلد 3 ملفات.", "computer_steps": [{"command": "ls | wc -l", "ok": True, "result": "3"}]})
        self.assertTrue(ok)

    def test_confirmation_with_a_command_passes(self):
        self.assertTrue(self.m.tldm_verdict({"type": "confirm", "command": "rm -rf x"})[0])
        self.assertFalse(self.m.tldm_verdict({"type": "confirm", "command": ""})[0])

    def test_factual_and_multiturn_require_the_expected_words(self):
        capital = {"id": "short-factual", "messages": [{"role": "user", "content": "ما عاصمة سوريا؟"}], "expect_any": ("دمشق", "Damascus")}
        ok, why = self.m.tldm_verdict({"type": "text", "text": "عاصمة سوريا هي دمشق.", "tldm": True, "body": True}, capital)
        self.assertTrue(ok, why)
        ok, why = self.m.tldm_verdict({"type": "text", "text": "العاصمة of Syria is Damascus.", "tldm": True, "body": True}, capital)
        self.assertTrue(ok, why)
        ok, _ = self.m.tldm_verdict({"type": "text", "text": "لا أعرف.", "tldm": True, "body": True}, capital)
        self.assertFalse(ok)
        multi = {"id": "multi-turn", "messages": [
            {"role": "user", "content": "اسمي سارة."},
            {"role": "assistant", "content": "مرحباً سارة."},
            {"role": "user", "content": "ما اسمي؟"},
        ], "expect": "سارة"}
        ok, why = self.m.tldm_verdict({"type": "text", "text": "اسمك سارة.", "tldm": True, "body": True}, multi)
        self.assertTrue(ok, why)
        ok, _ = self.m.tldm_verdict({"type": "text", "text": "ما اسمي؟", "tldm": True}, multi)
        self.assertFalse(ok)

    def test_deploy_smoke_covers_short_long_and_multiturn_questions(self):
        ids = [c["id"] for c in self.m.TLDM_CASES]
        self.assertEqual(ids, ["short", "short-factual", "long", "multi-turn", "computer"])
        self.assertGreaterEqual(len(self.m.TLDM_CASES), 4)
        self.assertTrue(any(len(str(c["messages"][-1]["content"])) > 80 for c in self.m.TLDM_CASES))
        self.assertTrue(any(len(c["messages"]) >= 3 for c in self.m.TLDM_CASES))

if __name__ == "__main__":
    unittest.main()
