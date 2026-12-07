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

    def test_goodnight_shuts_down_only_after_confirmation(self):
        intents = cerebro.to_intent("buenas_noches", {"segundos": None}, {})
        self.assertEqual(intents[0]["do"], "goodnight")
        self.assertGreaterEqual(intents[1]["seconds"], 15)
        rule = asistente.interpret("buenas noches", {})
        self.assertIn("confirm", rule)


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
