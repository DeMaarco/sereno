import json
import os
import sys
import types
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno import rutas  # noqa: E402
from sereno.voz import escucha  # noqa: E402
from sereno.voz import transcripcion  # noqa: E402
from sereno.voz import microfono  # noqa: E402


class FakeRecognizer:
    def __init__(self, model, rate, grammar=None):
        self.grammar = grammar

    def SetWords(self, on):
        pass

    def SetMaxAlternatives(self, n):
        pass

    def AcceptWaveform(self, data):
        return self.grammar is not None and data == b"JARVIS"

    def Result(self):
        return json.dumps({"result": [{"word": "jarvis", "end": 0.0}]})

    def PartialResult(self):
        return json.dumps({"partial": ""})


class FakeMic:
    def __init__(self, chunks):
        self.chunks = list(chunks)

    def read(self):
        return self.chunks.pop(0) if self.chunks else b"\0\0"


class InterruptTest(unittest.TestCase):
    def test_wake_word_cuts_a_reply_being_spoken(self):
        woke = []
        listener = escucha.Listener(os.devnull, woke.append, lambda t: None, lambda f: None)
        listener.listen_now(delay=60, timeout=6, followup=True)  # Jarvis is still talking for a minute
        mic = FakeMic([b"\0\0", b"JARVIS"])
        reads = iter(range(4))
        listener.enabled = lambda: next(reads, None) is not None
        listener._loop(types.SimpleNamespace(KaldiRecognizer=FakeRecognizer), None, mic)
        self.assertEqual(woke, [False])
        self.assertIsNone(listener.armed)


class FakeResult:
    def __init__(self, text):
        self.text = text

    def Result(self):
        return json.dumps({"text": self.text})

    FinalResult = Result


class WakeCheckTest(unittest.TestCase):
    def finish(self, whisper_text, vosk_text="pon musica", wake_audio=b"WAKE"):
        calls = {"command": [], "reject": [], "idle": []}
        listener = escucha.Listener(os.devnull, lambda f: None, calls["command"].append, calls["idle"].append,
                                   transcribe=lambda pcm: whisper_text, on_reject=calls["reject"].append)
        listener.audio, listener.wake_audio = [b"ORDER"], wake_audio
        listener._finish(FakeResult(vosk_text), final=False)
        return calls

    def test_whisper_hearing_no_wake_word_drops_the_order(self):
        for heard in ("La.", "Y a Polonia, fíjate que yo creo que es...", "No se ve mucho."):
            calls = self.finish(heard)
            self.assertEqual(calls["command"], [], heard)
            self.assertEqual(calls["reject"], [heard])
            self.assertEqual(calls["idle"], [True])  # silent: no "didn't understand" beep for a false alarm

    def test_real_orders_pass_without_the_wake_word(self):
        for heard in ("Jarvis, pon la música.", "Yarvis sube el volumen", "Oye, Járvis, pon la música"):
            calls = self.finish(heard)
            self.assertEqual(calls["reject"], [], heard)
            self.assertNotRegex(calls["command"][0][0], r"(?i)arvis")

    def test_unverifiable_cases_trust_vosk(self):
        self.assertEqual(self.finish("")["command"], [["pon musica"]])  # Whisper not loaded or only noise
        followup = self.finish("pon la música", wake_audio=b"")  # conversation turn: no wake word expected
        self.assertEqual(followup["command"], [["pon la música", "pon musica"]])

    def test_wake_spellings(self):
        match = escucha.wake_pattern("jarvis").search
        for word in ("Jarvis", "jarvis", "Yarvis", "Harvis", "Charvis", "Jarbis", "Jervis", "Járvis", "Harvies", "Jarvies", "Carvis", "Karvis",
                     "Harvey", "Harveys", "Arvis", "Sarvis", "Farvis"):  # Parakeet's spellings
            self.assertTrue(match("oye %s pon" % word), word)
        for text in ("la", "Travis", "Davis", "harvest", "jardín", "chaval", "cervezas", "carbón", "Kevin"):
            self.assertFalse(match(text), text)
        self.assertTrue(escucha.wake_pattern("viernes").search("Viernes, pon música"))


class TrailingRecognizer(FakeRecognizer):
    """Wake grammar fires on the chunk of b"J"; the order recognizer only ever hears silence."""

    def AcceptWaveform(self, data):
        return self.grammar is not None and data[:1] == b"J"

    def Result(self):
        return json.dumps({"result": [{"word": "jarvis", "start": 1.0, "end": 1.1}]})


class TrailingWakeTest(unittest.TestCase):
    BEFORE = r"(buenos d[ií]as|qu[eé] (tengo|me toca)( hoy)?)\W*$"

    def run_loop(self, whisper_text):
        calls, heard = {"command": [], "idle": []}, []

        def transcribe(pcm):
            heard.append(pcm)
            return whisper_text

        listener = escucha.Listener(os.devnull, lambda f: None, calls["command"].append, calls["idle"].append,
                                   transcribe=transcribe, before_wake=self.BEFORE)
        chunks = [b"P" * microfono.CHUNK] * 10 + [b"J" * microfono.CHUNK] + [b"\0" * microfono.CHUNK] * 30
        mic = FakeMic(chunks)
        reads = iter(range(len(chunks)))
        listener.enabled = lambda: next(reads, None) is not None
        listener._loop(types.SimpleNamespace(KaldiRecognizer=TrailingRecognizer), None, mic)
        return calls, heard

    def test_greeting_before_the_wake_word_is_the_order(self):
        calls, heard = self.run_loop("Buenos días, Jarvis.")
        self.assertEqual(calls["command"], [["Buenos días"]])
        self.assertTrue(heard[0].startswith(b"P"))  # Whisper got what was said before "Jarvis"

    def test_question_before_the_wake_word(self):
        calls, _ = self.run_loop("¿Qué tengo hoy, Yarvis?")
        self.assertEqual(calls["command"], [["¿Qué tengo hoy"]])

    def test_other_talk_ending_in_jarvis_is_not_an_order(self):
        calls, _ = self.run_loop("y entonces se lo dije a Jarvis")
        self.assertEqual(calls["command"], [])


class WhisperFilterTest(unittest.TestCase):
    def seg(self, text, no_speech=0.1, logprob=-0.3, ratio=1.2):
        return types.SimpleNamespace(text=text, no_speech_prob=no_speech, avg_logprob=logprob, compression_ratio=ratio)

    def test_real_orders_pass(self):
        self.assertTrue(transcripcion.is_speech(self.seg(" sube el volumen")))
        # Unsure but speech-like: still kept, the brain copes with ASR slips.
        self.assertTrue(transcripcion.is_speech(self.seg("pon la musica", no_speech=0.7, logprob=-0.5)))

    def test_noise_and_subtitle_hallucinations_are_dropped(self):
        self.assertFalse(transcripcion.is_speech(self.seg("Gracias.", no_speech=0.8, logprob=-1.3)))
        self.assertFalse(transcripcion.is_speech(self.seg("Subtítulos realizados por la comunidad de Amara.org")))
        self.assertFalse(transcripcion.is_speech(self.seg("sí sí sí sí sí sí sí sí sí sí", ratio=3.1)))


if __name__ == "__main__":
    unittest.main()


class FakeVad:
    """Speech is whatever chunk says VOICE."""

    def has_speech(self, pcm, frames=6):
        return b"VOICE" in pcm


class BargeTest(unittest.TestCase):
    """Talking over Jarvis (with a headset, so he can't hear himself) cuts him off without the wake word."""

    def run_loop(self, chunks, speaking=True, followup=True):
        events = {"barge": 0, "wake": [], "heard": []}
        listener = escucha.Listener(os.devnull, events["wake"].append, lambda t: None, lambda f: None, vad=FakeVad(),
                                   speaking=lambda: speaking, on_barge=lambda: events.__setitem__("barge", events["barge"] + 1))
        if followup:
            listener.listen_now(delay=60, timeout=6, followup=True)  # the reply still has a minute to go
        mic = FakeMic(chunks)
        reads = iter(range(len(chunks) + 2))
        listener.enabled = lambda: next(reads, None) is not None

        class Rec(FakeRecognizer):
            def AcceptWaveform(self, data):
                if self.grammar is None:
                    events["heard"].append(data)
                return False

        listener._loop(types.SimpleNamespace(KaldiRecognizer=Rec), None, mic)
        return events, listener

    def test_sustained_voice_cuts_and_listens_with_what_was_said(self):
        events, listener = self.run_loop([b"\0\0", b"VOICE1", b"VOICE2", b"VOICE3", b"VOICE4", b"VOICE5"])
        self.assertEqual(events["barge"], 1)
        self.assertEqual(events["wake"], [True])  # the follow-up turn opened now, not when the reply would end
        self.assertIn(b"VOICE1VOICE2VOICE3VOICE4", events["heard"][0])  # the start of what was said is not lost

    def test_a_short_sound_does_not_cut(self):
        events, _ = self.run_loop([b"VOICE1", b"VOICE2", b"\0\0", b"VOICE3", b"\0\0"])
        self.assertEqual(events["barge"], 0)

    def test_only_while_jarvis_speaks(self):
        events, _ = self.run_loop([b"VOICE%d" % i for i in range(6)], speaking=False)
        self.assertEqual(events["barge"], 0)

    def test_without_a_conversation_it_only_cuts(self):
        events, listener = self.run_loop([b"VOICE%d" % i for i in range(6)], followup=False)
        self.assertEqual(events["barge"], 1)
        self.assertEqual(events["wake"], [])


class SileroCheckTest(unittest.TestCase):
    """Whisper hearing nothing used to mean "trust Vosk"; now Silero has to hear a voice for that."""

    def finish(self, speech):
        calls = {"command": [], "idle": []}

        class Vad:
            def has_speech(self, pcm, frames=6):
                return speech

        listener = escucha.Listener(os.devnull, lambda f: None, calls["command"].append, calls["idle"].append,
                                   transcribe=lambda pcm: "", vad=Vad())
        listener.audio, listener.wake_audio = [b"ORDER"], b"WAKE"
        listener._finish(FakeResult("los"), final=False)
        return calls

    def test_noise_is_dropped(self):
        self.assertEqual(self.finish(False), {"command": [], "idle": [True]})

    def test_a_voice_still_trusts_vosk(self):
        self.assertEqual(self.finish(True)["command"], [["los"]])


@unittest.skipUnless(os.path.exists(os.path.join(rutas.RAIZ, "data", "ultima-orden.wav")),
                     "sin grabación real")
class RealVadTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import wave
        import numpy
        cls.vad = transcripcion.Vad()
        with wave.open(os.path.join(rutas.RAIZ, "data", "ultima-orden.wav")) as w:
            cls.voice = w.readframes(w.getnframes())
        rng = numpy.random.default_rng(0)
        cls.noise = (rng.normal(0, 3000, microfono.RATE * 2)).astype("<i2").tobytes()
        t = numpy.arange(microfono.RATE * 2) / microfono.RATE
        cls.tones = (8000 * numpy.sin(2 * numpy.pi * 440 * t) * (numpy.sin(2 * numpy.pi * 2 * t) > 0)).astype("<i2").tobytes()

    def test_the_users_recorded_order_is_speech(self):
        self.assertTrue(self.vad.has_speech(self.voice))

    def test_noise_silence_and_beeps_are_not(self):
        for name, pcm in (("ruido", self.noise), ("silencio", b"\0\0" * microfono.RATE), ("pitidos", self.tones)):
            with self.subTest(name):
                self.assertFalse(self.vad.has_speech(pcm))


def tone(db, chunks=1):
    import numpy
    amp = 10 ** (db / 20) * 32767 * 2 ** 0.5
    t = numpy.arange(microfono.CHUNK // 2 * chunks) / microfono.RATE
    return (amp * numpy.sin(2 * numpy.pi * 220 * t)).astype("<i2").tobytes()


class EarlyTest(unittest.TestCase):
    """Whisper (~1.5 s) starts in the pause at the end of the order instead of after Vosk closes it (~1 s later)."""

    def setUp(self):
        self.calls = []

    def transcribe(self, pcm):
        self.calls.append(len(pcm))
        return "pon música"

    def feed(self, early, *chunks):
        audio = b""
        for chunk in chunks:
            for i in range(0, len(chunk), microfono.CHUNK):
                audio += chunk[i:i + microfono.CHUNK]
                early.feed(chunk[i:i + microfono.CHUNK], lambda: audio)
        return audio

    def test_a_pause_after_speaking_starts_whisper_and_its_text_is_used(self):
        early = transcripcion.Early(self.transcribe, room_db=-70)
        audio = self.feed(early, tone(-20, 10), tone(-80, 10))
        self.assertEqual(early.take(), "pon música")
        self.assertEqual(len(self.calls), 1)
        self.assertLess(self.calls[0], len(audio))

    def test_talking_again_drops_it(self):
        early = transcripcion.Early(self.transcribe, room_db=-70)
        self.feed(early, tone(-20, 10), tone(-80, 4), tone(-40, 2), tone(-80, 1))
        self.assertIsNone(early.take())

    def test_a_soft_last_word_also_drops_it(self):
        early = transcripcion.Early(self.transcribe, room_db=-70)
        self.feed(early, tone(-20, 10), tone(-80, 4), tone(-58, 3))
        self.assertIsNone(early.take())

    def test_nothing_said_starts_nothing(self):
        early = transcripcion.Early(self.transcribe, room_db=-70)
        self.feed(early, tone(-80, 20))
        self.assertIsNone(early.take())
        self.assertEqual(self.calls, [])

    def test_a_fan_in_the_room_is_quiet(self):
        early = transcripcion.Early(self.transcribe, room_db=-42)
        self.feed(early, tone(-15, 10), tone(-42, 10))
        self.assertEqual(early.take(), "pon música")


class DecoyTest(unittest.TestCase):
    """With only "jarvis" in its grammar Vosk mapped everyday talk onto it; common words now absorb that talk."""

    def test_wake_grammar_carries_everyday_words(self):
        listener = escucha.Listener(os.devnull, lambda f: None, lambda t: None, lambda f: None)
        grammar = listener._wake_recognizer(types.SimpleNamespace(KaldiRecognizer=FakeRecognizer), None).grammar
        words = json.loads(grammar)
        self.assertEqual(words[0], "jarvis")
        self.assertIn("jardín", grammar)  # Vosk takes "í" literally and drops the word
        self.assertGreater(len(words), 100)
        self.assertNotIn("jarvis", words[1:])


class SegmentRecognizer(FakeRecognizer):
    """The order recognizer closes a stretch at each b"ENDS"; b"TALK" is speech still going on."""
    texts = iter(["abre el navegador", "y busca dune tres"])

    def AcceptWaveform(self, data):
        if self.grammar is not None:
            return data == b"JARVIS"
        self.partial = data == b"TALK"
        return data == b"ENDS"

    def Result(self):
        if self.grammar is not None:
            return json.dumps({"result": [{"word": "jarvis", "end": 0.0}]})
        return json.dumps({"text": next(self.texts)})

    def FinalResult(self):
        return json.dumps({"text": ""})

    def PartialResult(self):
        return json.dumps({"partial": "algo" if getattr(self, "partial", False) else ""})


class PauseTest(unittest.TestCase):
    """A short breath in the middle of an order used to end it: the rest ("y busca Dune 3...") was lost."""

    def test_order_goes_on_after_a_pause(self):
        commands = []
        listener = escucha.Listener(os.devnull, lambda f: None, commands.append, lambda f: None)
        SegmentRecognizer.texts = iter(["abre el navegador", "y busca dune tres"])
        chunks = [b"JARVIS", b"TALK", b"ENDS", b"\0\0", b"\0\0", b"TALK", b"TALK", b"ENDS"] + [b"\0\0"] * 12
        mic = FakeMic(chunks)
        reads = iter(range(len(chunks)))
        listener.enabled = lambda: next(reads, None) is not None
        listener._loop(types.SimpleNamespace(KaldiRecognizer=SegmentRecognizer), None, mic)
        self.assertEqual(commands, [["abre el navegador y busca dune tres"]])


class LearnedDecoyTest(unittest.TestCase):
    """What Whisper heard on a false alarm becomes decoys, so the room's own talk stops firing the wake word."""

    def setUp(self):
        import tempfile
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, "senuelos.json")

    def tearDown(self):
        self.dir.cleanup()

    def listener(self, whisper_text):
        listener = escucha.Listener(os.devnull, lambda f: None, lambda t: None, lambda f: None,
                                   transcribe=lambda pcm: whisper_text, decoys_file=self.path)
        listener.audio, listener.wake_audio = [b"ORDER"], b"WAKE"
        return listener

    def grammar(self, listener):
        return json.loads(listener._wake_recognizer(types.SimpleNamespace(KaldiRecognizer=FakeRecognizer), None).grammar)

    def test_a_false_alarm_teaches_its_words(self):
        listener = self.listener("Pásame el Zarcillo, no, el otro.")
        listener._finish(FakeResult("pon musica"), final=False)
        listener._learn("dile a Harvis y a Yarvis")  # anything like the wake word must never become a decoy
        words = self.grammar(listener)
        self.assertIn("zarcillo", words)
        self.assertIn("pásame", words)
        self.assertIn("dile", words)
        self.assertNotIn("harvis", words)
        self.assertNotIn("yarvis", words)
        self.assertEqual(words.count("jarvis"), 1)
        # Kept for the next start.
        self.assertIn("zarcillo", self.grammar(self.listener("")))

    def test_a_real_order_teaches_nothing(self):
        listener = self.listener("Jarvis, pon la música.")
        listener._finish(FakeResult("pon musica"), final=False)
        self.assertFalse(os.path.exists(self.path))

    def test_the_list_is_capped(self):
        listener = self.listener(" ".join("palabra%s" % chr(97 + i % 26) * (1 + i // 26) for i in range(900)))
        listener._finish(FakeResult("pon musica"), final=False)
        self.assertLessEqual(len(json.load(open(self.path, encoding="utf-8"))), escucha.LEARNED_DECOYS_MAX)
