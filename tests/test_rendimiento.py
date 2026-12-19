import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.asistente import cerebro  # noqa: E402


class TokenLogTest(unittest.TestCase):
    """The log said "2 tokens entrada": the cached ~6000 were left out, so nobody could see what Jarvis spends."""

    def test_counts_cached_tokens_and_keeps_a_daily_total(self):
        brain = cerebro.Brain("m", None, None, None, lambda line: None, ".")
        usage = {"input_tokens": 2, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 6006,
                 "output_tokens": 340}
        self.assertEqual(brain.spend(usage, "2026-12-18"), "entrada 6008 (6006 de caché), salida 340; hoy 6348")
        self.assertTrue(brain.spend(usage, "2026-12-18").endswith("hoy 12696"))
        self.assertTrue(brain.spend(usage, "2026-12-19").endswith("hoy 6348"))

    def test_local_model_is_free_and_stays_out_of_the_total(self):
        brain = cerebro.Brain("m", None, None, None, lambda line: None, ".")
        self.assertEqual(brain.spend({"input_tokens": 900, "output_tokens": 50}, "2026-12-18", paid=False),
                         "entrada 900, salida 50")
        self.assertTrue(brain.spend({"input_tokens": 10, "output_tokens": 5}, "2026-12-18").endswith("hoy 15"))


if __name__ == "__main__":
    unittest.main()
