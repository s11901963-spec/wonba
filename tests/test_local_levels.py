import tempfile
import unittest

from wonba.llm import embedded as E


class LocalLevelTests(unittest.TestCase):
    def _emb(self, tiers):
        e = E.EmbeddedModels(tempfile.mkdtemp())
        e.installed = lambda: {t: {"file": E.CATALOG[t]["file"]} for t in tiers}
        return e

    def test_max_gets_the_strongest_and_strong_the_second(self):
        e = self._emb(["strong", "medium"])
        self.assertEqual(e.tier_for_level("max"), "strong")
        self.assertEqual(e.tier_for_level("strong"), "medium")
        self.assertEqual(e.tier_for_level("fast"), "medium")

    def test_three_models_spread_over_the_levels(self):
        e = self._emb(["medium", "light", "fast"])
        self.assertEqual([e.tier_for_level(x) for x in ("max", "strong", "medium", "light", "fast")],
                         ["medium", "light", "light", "fast", "fast"])

    def test_one_model_serves_every_level_and_none_gives_empty(self):
        e = self._emb(["light"])
        self.assertEqual({e.tier_for_level(x) for x in ("max", "strong", "fast")}, {"light"})
        self.assertEqual(self._emb([]).tier_for_level("max"), "")

    def test_best_two_follow_the_memory(self):
        self.assertEqual(E.best_two(64), ["strong", "medium"])
        self.assertEqual(E.best_two(16), ["medium", "light"])
        self.assertEqual(E.best_two(8), ["light", "fast"])
        self.assertEqual(E.best_two(2), ["fast"])


if __name__ == "__main__":
    unittest.main()
