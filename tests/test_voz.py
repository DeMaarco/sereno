import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import jarvis  # noqa: E402
import aislado  # noqa: E402,F401  (before server: keeps the tests out of the real data/)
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


class BargeServerTest(unittest.TestCase):
    """Talking over Jarvis only cuts him when he can't hear himself: PC voice on a headset, or forced in the config."""

    def setUp(self):
        self.voice = server.Voice()
        self.voice._log = lambda line: None
        self.old = dict(server.CONFIG)
        self.old_devices = server.output_devices
        server.CONFIG.update(pc_voice=True)
        server.CONFIG.pop("cortar_hablando", None)

    def tearDown(self):
        server.CONFIG.clear()
        server.CONFIG.update(self.old)
        server.output_devices = self.old_devices

    def output(self, label):
        server.output_devices = lambda: [{"label": "Altavoces", "default": False}, {"label": label, "default": True}]

    def test_headset_or_speakers(self):
        for label, can in (("HyperX Cloud Stinger Core", True), ("Auriculares (Realtek)", True),
                           ("LG FHD", False), ("Altavoces (Realtek)", False)):
            with self.subTest(label):
                self.output(label)
                self.voice.headset = self.voice._headset()
                self.voice.speak_until = time.time() + 5
                self.assertEqual(self.voice._can_be_cut(), can)

    def test_config_forces_it_and_silence_means_no(self):
        self.output("LG FHD")
        self.voice.headset = self.voice._headset()
        self.voice.speak_until = time.time() + 5
        server.CONFIG["cortar_hablando"] = True
        self.assertTrue(self.voice._can_be_cut())
        server.CONFIG["cortar_hablando"] = False
        self.voice.headset = True
        self.assertFalse(self.voice._can_be_cut())
        server.CONFIG.pop("cortar_hablando")
        self.voice.speak_until = 0
        self.assertFalse(self.voice._can_be_cut())
        self.voice.speak_until = time.time() + 5
        server.CONFIG["pc_voice"] = False  # the phone speaks, and the room's microphone may hear it
        self.assertFalse(self.voice._can_be_cut())

    def test_barge_hushes(self):
        self.voice.speak_until, hush = time.time() + 5, self.voice.hush
        server.CONFIG["pc_voice"] = False  # no winsound in the test
        self.voice._barge()
        self.assertEqual(self.voice.hush, hush + 1)
        self.assertEqual(self.voice.speak_until, 0.0)


class VoiceModelTest(unittest.TestCase):
    def test_the_int8_voice_is_used_when_it_is_there(self):
        # int8 keeps ~124 MB after speaking against ~537 MB for the full model with onnxruntime's arena.
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            open(os.path.join(root, "kokoro-v1.0.onnx"), "w").close()
            self.assertEqual(os.path.basename(jarvis.voice_model(root)), "kokoro-v1.0.onnx")
            open(os.path.join(root, "kokoro-v1.0.int8.onnx"), "w").close()
            self.assertEqual(os.path.basename(jarvis.voice_model(root)), "kokoro-v1.0.int8.onnx")


class AppOrWebTest(unittest.TestCase):
    """Asked to open something, the panel uses whichever side the PC has: the installed app, else the website."""

    def run_intent(self, intent, programs):
        from unittest import mock
        opened = []
        with mock.patch.object(server.archivos, "start_menu_programs", return_value=programs), \
                mock.patch.object(server.os, "startfile", side_effect=opened.append):
            reply = server.execute(intent)["reply"]
        return reply, opened

    def test_a_site_opens_its_app_when_installed(self):
        reply, opened = self.run_intent({"do": "web", "site": "WhatsApp"}, {"WhatsApp": "5319275A.WhatsApp!App"})
        self.assertEqual(opened, ["shell:AppsFolder\\5319275A.WhatsApp!App"])
        self.assertEqual(reply, "Abriendo WhatsApp.")

    def test_a_site_opens_in_the_browser_without_its_app(self):
        _, opened = self.run_intent({"do": "web", "site": "WhatsApp"}, {})
        self.assertEqual(opened, ["https://web.whatsapp.com"])

    def test_a_program_that_is_not_installed_opens_its_website(self):
        reply, opened = self.run_intent({"do": "files", "op": "abrir_programa", "nombre": "WhatsApp"}, {})
        self.assertEqual(opened, ["https://web.whatsapp.com"])
        self.assertEqual(reply, "No tienes WhatsApp instalado; te abro la web.")

    def test_an_unknown_program_still_says_it_is_not_there(self):
        with self.assertRaises(ValueError):
            self.run_intent({"do": "files", "op": "abrir_programa", "nombre": "Fotochop raro"}, {})


class HushTest(unittest.TestCase):
    def test_hush_drops_the_pending_confirmation_and_says_nothing(self):
        server.PENDING.update(token="t", intent={"do": "shutdown_in", "seconds": 1800}, until=time.time() + 60)
        self.assertEqual(server.execute({"do": "hush"})["reply"], "")
        self.assertIsNone(server.PENDING["intent"])
        self.assertEqual(server.confirm_pending(), "No hay nada pendiente de confirmar.")
