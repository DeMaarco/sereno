import json
import os
import shutil
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.asistente import laboratorio  # noqa: E402


class FakeBrain:
    """Stands in for cerebro.Brain in dry-run: what it "does" goes to run_intent."""

    def __init__(self, decide=None, generate=None):
        self.decide, self.generate = decide or (lambda text: []), generate
        self.run_intent, self.history, self.spent, self.claude_off = None, [], ["", 0], False

    def ask(self, text, ctx, situation, alts=()):
        self.situation = situation
        if self.claude_off:
            return None  # what the real Brain gives when the local model hands over and Claude is off
        intents = self.decide(text)
        for intent in intents:
            self.run_intent(intent)
        self.spent = [laboratorio.time.strftime("%Y-%m-%d"), self.spent[1] + 1000]
        return {"reply": "" if not intents else "Vale.", "ok": True, "nothing": not intents}



class LabTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.logged, self.names = [], {}

    def tearDown(self):
        shutil.rmtree(self.dir)

    def lab(self, brain, heard=lambda text: text, quick=lambda text, ctx: None, budget=100000, **kw):
        names = type("N", (), {"data": self.names, "add": lambda s, n, h: self.names.__setitem__(n, list(h))})()
        kw.setdefault("generate", lambda prompt, schema: {"frases": brain.generate(prompt)})
        return laboratorio.Lab(self.dir, brain=brain, synth=lambda text, voice, lang: text,
                               recognize=heard, correct=lambda text: text, quick=quick, names=names,
                               log=self.logged.append, budget=budget, rand=laboratorio.random.Random(1), **kw)

    def test_phrases_are_generated_and_kept_per_case(self):
        brain = FakeBrain(generate=lambda prompt: [{"frase": "pon el volumen al %d" % n, "dato": str(n)}
                                                   for n in (20, 35, 50)])
        lab = self.lab(brain)
        phrases = lab.phrases(laboratorio.CASE["volumen_nivel"])
        self.assertEqual([p["frase"] for p in phrases], ["pon el volumen al 20", "pon el volumen al 35",
                                                         "pon el volumen al 50"])
        with open(os.path.join(self.dir, "frases.json"), encoding="utf-8") as f:
            self.assertEqual(len(json.load(f)["volumen_nivel"]), 3)

    def test_passed_phrases_retire_and_new_ones_come(self):
        made = iter(range(100))
        brain = FakeBrain(generate=lambda prompt: [{"frase": "frase %d" % next(made), "dato": ""} for _ in range(3)])
        lab = self.lab(brain)
        case = laboratorio.CASE["pausa_musica"]
        first = lab.phrases(case)
        for p in first:
            p["seguidas"] = laboratorio.RETIRE_AFTER
        lab.save()
        renewed = lab.phrases(case)
        self.assertTrue(set(p["frase"] for p in renewed).isdisjoint(p["frase"] for p in first))

    def test_dry_run_checks_the_decision_and_executes_nothing(self):
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        lab = self.lab(brain)
        row = lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "pon el volumen al 35", "dato": "35"})
        self.assertTrue(row["ok"], row)
        self.assertEqual(row["intents"], [{"do": "volume", "level": 35}])
        row = lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "pon el volumen al 35", "dato": "40"})
        self.assertFalse(row["ok"])
        self.assertIn("40", row["motivo"])

    def test_chat_must_do_nothing(self):
        case = laboratorio.CASE["charla"]
        lab = self.lab(FakeBrain(decide=lambda text: []))
        self.assertTrue(lab.test(case, {"frase": "tío pásame la munición", "dato": ""})["ok"])
        lab = self.lab(FakeBrain(decide=lambda text: [{"do": "media", "play": False}]))
        self.assertFalse(lab.test(case, {"frase": "tío pásame la munición", "dato": ""})["ok"])

    def test_rules_answer_before_the_brain(self):
        asked = []
        brain = FakeBrain(decide=lambda text: asked.append(text) or [])
        lab = self.lab(brain, quick=lambda text, ctx: {"do": "nav", "key": "pagina_abajo", "count": 1})
        row = lab.test(laboratorio.CASE["navegar_bajar"], {"frase": "baja", "dato": ""})
        self.assertTrue(row["ok"])
        self.assertEqual(asked, [])

    def test_budget_stops_claude_for_the_day(self):
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        lab = self.lab(brain, budget=1500)
        case = laboratorio.CASE["volumen_nivel"]
        self.assertTrue(lab.test(case, {"frase": "pon el volumen al 35", "dato": "35"})["ok"])
        self.assertTrue(lab.test(case, {"frase": "pon el volumen al 35", "dato": "35"})["ok"])
        self.assertEqual(lab.test(case, {"frase": "pon el volumen al 35", "dato": "35"})["motivo"], "sin presupuesto")

    def test_a_misheard_site_name_is_learnt(self):
        brain = FakeBrain(decide=lambda text: [{"do": "web", "site": "wiki pedía"}])
        lab = self.lab(brain, heard=lambda text: text.replace("Wikipedia", "Wiki pedía"))
        row = lab.test(laboratorio.CASE["abrir_web"], {"frase": "abre Wikipedia", "dato": "Wikipedia"})
        self.assertFalse(row["ok"])
        self.assertEqual(self.names, {"Wikipedia": ["wiki pedía"]})

    def test_volume_is_really_set_checked_and_restored(self):
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        calls = []
        lab = self.lab(brain, try_volume=lambda level: calls.append(level) or True)
        row = lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "pon el volumen al 35", "dato": "35"})
        self.assertTrue(row["hecho"])
        self.assertEqual(calls, [35])

    def test_round_stops_when_the_user_comes_back(self):
        brain = FakeBrain(decide=lambda text: [], generate=lambda prompt: [{"frase": "x %d" % i, "dato": ""}
                                                                            for i in range(3)])
        lab = self.lab(brain)
        away = iter([True, True, False])
        done = lab.round(lambda: next(away, False), limit=10)
        self.assertEqual(done, 2)

    def test_spend_survives_a_restart(self):
        # The cap reset with every panel restart; a manual run spent 93,743 tokens the lab never saw.
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        self.lab(brain, budget=1500).test(laboratorio.CASE["volumen_nivel"], {"frase": "al 35", "dato": "35"})
        again = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        lab = self.lab(again, budget=1500)
        self.assertEqual(again.spent[1], 1000)
        lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "al 35", "dato": "35"})
        self.assertEqual(lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "al 35", "dato": "35"})["motivo"],
                         "sin presupuesto")

    def test_a_spoken_answer_counts_when_data_was_asked(self):
        case = laboratorio.CASE["en_pantalla"]
        self.assertTrue(laboratorio.check(case, [], {"reply": "La entrada VIP cuesta 85 €."}, "")[0])
        self.assertFalse(laboratorio.check(case, [], {"reply": "¿Qué web quieres que mire?"}, "")[0])
        self.assertFalse(laboratorio.check(laboratorio.CASE["pausa_musica"], [], {"reply": "Vale."}, "")[0])

    def test_the_brain_is_not_told_it_is_a_test(self):
        # Told "laboratorio: nada se ejecuta", Claude answered "estamos en modo laboratorio, no he tocado nada".
        brain = FakeBrain(decide=lambda text: [])
        self.lab(brain).test(laboratorio.CASE["pausa_musica"], {"frase": "para la música", "dato": ""})
        self.assertNotIn("laboratorio", brain.situation.lower())
        self.assertTrue(brain.situation.startswith("Contexto del PC:"))

    def test_the_reply_is_kept(self):
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        row = self.lab(brain).test(laboratorio.CASE["volumen_nivel"], {"frase": "al 35", "dato": "35"})
        self.assertEqual(row["respuesta"], "Vale.")

    def test_nothing_heard_is_not_blamed_on_the_brain(self):
        # "adelanta el tema" came out as "" once in the first real round; Parakeet alone always got it right.
        asked = []
        lab = self.lab(FakeBrain(decide=lambda text: asked.append(text) or []), heard=lambda audio: "")
        row = lab.test(laboratorio.CASE["siguiente_cancion"], {"frase": "adelanta el tema", "dato": ""})
        self.assertEqual(row["motivo"], "no se oyó nada")
        self.assertEqual(asked, [])

    def test_a_round_without_phrases_ends(self):
        # The local model was unreachable and the round asked for phrases forever (10 min hung in the first real run).
        lab = self.lab(FakeBrain(), generate=lambda prompt, schema: (_ for _ in ()).throw(OSError("sin ollama")))
        self.assertEqual(lab.round(lambda: True, limit=10), 0)

    def test_a_daily_cap_spares_the_hardware(self):
        brain = FakeBrain(decide=lambda text: [], generate=lambda prompt: [{"frase": "x %d" % i, "dato": ""}
                                                                            for i in range(3)])
        lab = self.lab(brain, per_day=4)
        self.assertEqual(lab.round(lambda: True, limit=10), 4)
        self.assertEqual(self.lab(brain, per_day=4).round(lambda: True, limit=10), 0)  # also after a restart

    def test_summary_counts_by_case(self):
        brain = FakeBrain(decide=lambda text: [{"do": "volume", "level": 35}])
        lab = self.lab(brain)
        lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "pon el volumen al 35", "dato": "35"})
        lab.test(laboratorio.CASE["volumen_nivel"], {"frase": "pon el volumen al 35", "dato": "40"})
        summary = lab.summary()
        self.assertEqual(summary["pruebas"], 2)
        self.assertEqual(summary["casos"]["volumen_nivel"], {"pruebas": 2, "bien": 1})



class LabVolumeTest(unittest.TestCase):
    def test_sets_checks_and_always_puts_it_back(self):
        import types
        from unittest import mock
        import aislado  # noqa: F401
        from sereno import app
        from sereno.voz import puente
        from sereno.windows import audio
        state, sets = {"volume": 60}, []

        def set_volume(level):
            sets.append(level)
            state["volume"] = level
        stats = types.SimpleNamespace(audio=state, refresh_audio=lambda: None)
        with mock.patch.object(app, "STATS", stats), mock.patch.object(audio, "set_volume", set_volume):
            self.assertTrue(puente.lab_volume(35))
        self.assertEqual(sets, [35, 60])
        self.assertEqual(state["volume"], 60)


if __name__ == "__main__":
    unittest.main()
