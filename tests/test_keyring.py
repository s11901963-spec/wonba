import unittest

from wonba.llm import keyring as K


class FakeMgr:
    """Just enough of the provider manager; `answers` says which models really answer."""
    def __init__(self, answers, auth_ok=True):
        self.items, self.keys, self.answers, self.auth_ok = {}, {}, answers, auth_ok
        self.default, self.fallback, self.pings = "", [], 0

    def _cfg(self):
        return {"items": self.items}

    def add(self, pid, kind="custom", model="", tier="", key_from="", **_):
        self.items[pid] = {"kind": kind, "model": model, "tier": tier, "key_from": key_from}
        return {"ok": True}

    def remove(self, pid):
        self.keys.pop(pid, None)
        return {"ok": bool(self.items.pop(pid, None))}

    def set_key(self, pid, key):
        self.keys[pid] = key
        return {"ok": True}

    def ping(self, pid):
        self.pings += 1
        if not self.auth_ok:
            return {"ok": False, "error": "LLMError: HTTP 401 invalid api key"}
        m = self.items[pid]["model"]
        return {"ok": True} if m in self.answers else {"ok": False, "error": "HTTP 404 model not found"}

    def set_default(self, pid):
        self.default = pid

    def set_fallback(self, ids):
        self.fallback = ids


class KeyringTests(unittest.TestCase):
    def test_provider_comes_from_the_key_format_and_shared_formats_need_a_choice(self):
        self.assertEqual(K.detect("sk-or-v1-abc")[0], "openrouter")
        self.assertEqual(K.detect("gsk_abcdef")[0], "groq")
        self.assertEqual(K.detect("nvapi-xyz")[0], "nvidia")
        self.assertEqual(K.detect("sk-abcdefghijklmnop")[0], "")
        self.assertIn("pick the provider", K.detect("sk-abcdefghijklmnop")[1])
        self.assertEqual(K.detect("sk-abcdefghijklmnop", "deepseek"), ("deepseek", ""))
        self.assertEqual(K.detect("whatever", "nope")[0], "")

    def test_only_models_that_really_answer_are_linked(self):
        m = FakeMgr({"google/gemma-4-31b-it:free", "openrouter/free"})
        r = K.connect_key(m, "sk-or-v1-" + "a" * 20)
        self.assertTrue(r["ok"])
        self.assertEqual(r["provider"], "openrouter")
        self.assertEqual({x["model"] for x in r["linked"]}, {"google/gemma-4-31b-it:free", "openrouter/free"})
        self.assertEqual([t["ok"] for t in r["tested"]], [False, True, False, True])
        self.assertFalse([p for p in m.items if "-t" in p])          # no test entries left behind
        self.assertEqual(set(m.keys), {r["linked"][0]["id"]})        # the key is stored once

    def test_a_refused_key_stops_at_the_first_request_and_links_nothing(self):
        m = FakeMgr(set(), auth_ok=False)
        r = K.connect_key(m, "gsk_" + "b" * 30)
        self.assertFalse(r["ok"])
        self.assertEqual(m.pings, 1)
        self.assertIn("refused", r["error"])
        self.assertFalse(m.items)

    def test_nothing_answering_is_reported_not_linked(self):
        r = K.connect_key(FakeMgr(set()), "csk-" + "c" * 30)
        self.assertFalse(r["ok"])
        self.assertIn("none of the models answered", r["error"])


if __name__ == "__main__":
    unittest.main()
