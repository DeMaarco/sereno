import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import archivos  # noqa: E402
import asistente  # noqa: E402
import cerebro  # noqa: E402
import memoria  # noqa: E402


class MemoryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.mem = memoria.Memory(os.path.join(self.tmp.name, "m.db"))

    def tearDown(self):
        self.mem.db.close()
        self.tmp.cleanup()

    def test_save_and_recall_ignores_accents(self):
        self.mem.save("Su ciudad es Málaga", "identidad")
        self.mem.save("Juega a Rocket League por las tardes", "hecho")
        texts = [m["text"] for m in self.mem.relevant("qué tiempo hace en malaga")]
        self.assertIn("Su ciudad es Málaga", texts)

    def test_repeated_memory_is_not_duplicated(self):
        _, new1 = self.mem.save("Prefiere la música baja por la noche", "preferencia")
        _, new2 = self.mem.save("prefiere la musica baja por la noche", "preferencia")
        self.assertTrue(new1)
        self.assertFalse(new2)
        self.assertEqual(len(self.mem.export()), 1)

    def test_only_relevant_memories_are_sent(self):
        for i in range(40):
            self.mem.save("Dato de relleno numero %d sobre plantas" % i)
        self.mem.save("Su perro se llama Toby")
        sent = self.mem.relevant("cómo se llama mi perro")
        self.assertLessEqual(len(sent), 5 + 8)
        self.assertEqual(sent[0]["text"], "Su perro se llama Toby")

    def test_forget_is_soft(self):
        self.mem.save("Su ciudad es Málaga", "identidad")
        self.assertEqual(self.mem.forget("ciudad málaga"), "Su ciudad es Málaga")
        self.assertEqual(self.mem.relevant("málaga"), [])
        self.assertEqual(self.mem.db.execute("SELECT count(*) FROM memories").fetchone()[0], 1)


class BrainToolsTest(unittest.TestCase):
    def test_schema_offers_memory_tools(self):
        props = cerebro.build_schema({})["properties"]["acciones"]["items"]["properties"]
        self.assertIn("recordar", props["herramienta"]["enum"])
        self.assertIn("olvidar", props["herramienta"]["enum"])
        self.assertIn("tipo", props)

    def test_remember_goes_to_memory_not_to_pc(self):
        saved, ran = [], []

        class FakeMemory:
            def save(self, text, kind):
                saved.append((text, kind))

            def forget(self, text):
                return None

        brain = cerebro.Brain("m", ran.append, lambda i: None, lambda: "", lambda *_: None, ".", memory=FakeMemory())
        self.assertEqual(brain._run_tool("recordar", {"texto": "Su ciudad es Málaga", "tipo": "identidad"}, {}, {}),
                         ("", False))
        self.assertEqual(saved, [("Su ciudad es Málaga", "identidad")])
        self.assertEqual(ran, [])
        self.assertTrue(brain._run_tool("olvidar", {"texto": "nada"}, {}, {})[1])

    def test_questions_never_store_memories(self):
        saved = []
        mem = type("M", (), {"save": lambda s, t, k: saved.append(t), "forget": lambda s, t: None})()
        brain = cerebro.Brain("m", lambda i: "", lambda i: None, lambda: "", lambda *_: None, ".", memory=mem)
        for order in ("cómo se llama mi perro", "¿Te acuerdas de mi ciudad?", "qué sabes de mí"):
            brain.order = order
            brain._run_tool("recordar", {"texto": "Su perro se llama Toby"}, {}, {})
        self.assertEqual(saved, [])
        brain.order = "recuerda que mi perro se llama Toby"
        brain._run_tool("recordar", {"texto": "Su perro se llama Toby"}, {}, {})
        self.assertEqual(saved, ["Su perro se llama Toby"])

    def test_goodnight_shuts_down_only_after_confirmation(self):
        intents = cerebro.to_intent("buenas_noches", {"segundos": None}, {})
        self.assertEqual(intents[0]["do"], "goodnight")
        self.assertGreaterEqual(intents[1]["seconds"], 15)
        rule = asistente.interpret("buenas noches", {})
        self.assertIn("confirm", rule)


class RoutingTest(unittest.TestCase):
    def brain(self, local, gpu_free=True):
        b = cerebro.Brain("m", lambda i: "", lambda i: None, lambda: "", lambda *_: None, ".",
                          local_model="qwen", use_local=lambda: gpu_free)
        b._call_local = local
        b._call = lambda *a: {"structured_output": {"acciones": [], "respuesta": "claude"}}
        return b

    def test_local_answers_when_it_can(self):
        b = self.brain(lambda *a: {"structured_output": {"acciones": [], "respuesta": "local"}})
        self.assertEqual(b._think({}, "hola")[1], "local")

    def test_internet_questions_escalate_to_claude(self):
        b = self.brain(lambda *a: {"structured_output": {"acciones": [{"herramienta": "consultar_internet"}]}})
        self.assertEqual(b._think({}, "qué tiempo hace")[1], "claude")

    def test_local_failure_falls_back_to_claude(self):
        def boom(*a):
            raise OSError("ollama apagado")
        self.assertEqual(self.brain(boom)._think({}, "hola")[1], "claude")

    def test_gaming_never_touches_the_gpu(self):
        called = []
        b = self.brain(lambda *a: called.append(1), gpu_free=False)
        self.assertEqual(b._think({}, "hola")[1], "claude")
        self.assertEqual(called, [])

    def test_spoken_data_replaces_model_guess(self):
        b = self.brain(None)
        b._think = lambda ctx, p: ({"structured_output": {"acciones": [{"herramienta": "estado_pc"}],
                                                          "respuesta": "CPU al 15%"}}, "local")
        b.run_intent = lambda i: "CPU al 3 por ciento."
        self.assertEqual(b.ask("cómo va el pc", {}, "lunes")["reply"], "CPU al 3 por ciento.")


class FileSandboxTest(unittest.TestCase):
    def test_paths_outside_user_folders_are_refused(self):
        for bad in ("C:/Windows/System32", "Escritorio/../../Windows", "AppData/Roaming", ""):
            with self.assertRaises(ValueError, msg=bad):
                archivos.resolve(bad)

    def test_executables_are_never_created(self):
        with self.assertRaises(ValueError):
            archivos.create_file("Escritorio/jarvis_test_no_debe_existir.bat", "echo hola")
        self.assertFalse(os.path.exists(os.path.join(archivos.known_folder("escritorio"),
                                                     "jarvis_test_no_debe_existir.bat")))


if __name__ == "__main__":
    unittest.main()
