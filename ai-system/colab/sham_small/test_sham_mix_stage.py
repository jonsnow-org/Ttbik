import os, sys, unittest
sys.path.insert(0, os.path.dirname(__file__))


class MixStageTests(unittest.TestCase):
    def test_chat_mix_is_chat_heavy_and_sums_to_one_and_every_direction_stays(self):
        import sham_one_line as m
        chat, pre = m.MIX_SHARES_CHAT, m.PRETRAIN_SHARES
        self.assertAlmostEqual(sum(chat.values()), 1.0, places=6)
        self.assertAlmostEqual(sum(pre.values()), 1.0, places=6)
        self.assertGreater(chat["dialogue"], 2.5 * pre["dialogue"])
        self.assertLess(chat["text"], pre["text"] / 3)
        for k in pre:
            if pre[k] > 0:
                self.assertGreater(chat[k], 0, f"{k} must stay in the mixture")

    def test_the_env_switch_picks_the_mix(self):
        import sham_one_line as m
        old = os.environ.get("SHAM_MIX")
        try:
            os.environ["SHAM_MIX"] = "chat"; self.assertEqual(m.active_shares()["dialogue"], m.MIX_SHARES_CHAT["dialogue"])
            os.environ["SHAM_MIX"] = "pretrain"; self.assertEqual(m.active_shares()["dialogue"], m.PRETRAIN_SHARES["dialogue"])
        finally:
            os.environ.pop("SHAM_MIX", None) if old is None else os.environ.__setitem__("SHAM_MIX", old)


if __name__ == "__main__":
    unittest.main()
