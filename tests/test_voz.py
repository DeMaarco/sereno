import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jarvis  # noqa: E402
import server  # noqa: E402


class SentencesTest(unittest.TestCase):
    def test_splits_at_sentence_ends_only(self):
        self.assertEqual(jarvis.sentences("Buenos días. Hoy tienes dentista a las 17:30. ¿Te lo recuerdo?  Vale…  Hecho"),
                         ["Buenos días.", "Hoy tienes dentista a las 17:30.", "¿Te lo recuerdo?", "Vale…", "Hecho"])
        self.assertEqual(jarvis.sentences("Volumen al 70%."), ["Volumen al 70%."])
        self.assertEqual(jarvis.sentences("  "), [])

    def test_long_sentences_split_at_commas(self):
        # Kokoro makes ~55 characters/s and reads ~16: a long second sentence left 1.4 s of silence after a short first.
        long = ("Hoy tienes dentista a las cinco de la tarde y dos correos importantes, uno de una empresa que te ha "
                "contestado sobre la oferta, y otro del banco.")
        parts = jarvis.sentences("Buenos días. " + long)
        self.assertEqual(parts[0], "Buenos días.")
        self.assertEqual(" ".join(parts[1:]), long)
        self.assertTrue(all(len(p) <= 80 for p in parts), parts)
        self.assertEqual(jarvis.sentences("Vale, hecho."), ["Vale, hecho."])


class StreamTest(unittest.TestCase):
    """The PC voice starts on the first sentence while the rest is still being made."""

    def setUp(self):
        self.voice = server.Voice()
        self.made, self.played = [], []
        self.voice.speaker = self.fake_kokoro
        self.voice._play = lambda wav: self.played.append(wav.decode())
        self.voice._log = lambda line: None
        self.old = dict(server.CONFIG)
        server.CONFIG["pc_voice"] = True

    def tearDown(self):
        server.CONFIG.clear()
        server.CONFIG.update(self.old)

    def fake_kokoro(self, text):
        self.made.append(text)
        return text.encode(), 0.2

    def wait_played(self, n):
        until = time.time() + 2
        while len(self.played) < n and time.time() < until:
            time.sleep(0.01)

    def test_first_sentence_plays_before_the_rest_is_made(self):
        out = self.voice.say("Uno. Dos dos. Tres tres tres.")
        self.assertEqual(self.played, ["Uno."])
        self.assertEqual(self.made[0], "Uno.")
        self.assertTrue(out["pc"])
        self.assertAlmostEqual(out["dur"], round(0.2 + len("Dos dos. Tres tres tres.") / 16.0, 1))
        self.wait_played(3)
        self.assertEqual(self.played, ["Uno.", "Dos dos.", "Tres tres tres."])

    def test_wake_word_cuts_the_rest(self):
        self.voice.say("Uno. Dos. Tres.")
        with self.voice.lock:
            self.voice.hush += 1
        time.sleep(0.6)
        self.assertEqual(self.played, ["Uno."])

    def test_a_new_reply_cuts_the_old_one(self):
        self.voice.say("Uno. Dos. Tres.")
        self.voice.say("Otra.")
        time.sleep(0.6)
        self.assertEqual(self.played, ["Uno.", "Otra."])

    def test_without_pc_voice_the_phone_gets_the_whole_clip(self):
        server.CONFIG["pc_voice"] = False
        out = self.voice.say("Uno. Dos.")
        self.assertEqual(self.made, ["Uno. Dos."])
        self.assertEqual(self.played, [])
        self.assertIn("audio", out)


if __name__ == "__main__":
    unittest.main()
