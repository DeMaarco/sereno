import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.asistente import reglas  # noqa: E402
from sereno.asistente import herramientas  # noqa: E402

VOL = "volumen_general"


class LabFindingsTest(unittest.TestCase):
    """Found by the lab's first real round (data/lab/resultados.jsonl, 2026-12-18)."""

    def test_chat_does_not_change_the_volume(self):
        actions = [{"herramienta": VOL, "nivel": 50}]
        self.assertEqual(herramientas.fix_order(actions, "¿Para qué nos quedamos así de quietos?"), [])

    def test_a_little_louder_is_a_step_not_fifty(self):
        for order, sign in (("Porfa, sube un poco el volumen", 1), ("bájalo un poquito", -1),
                            ("¿Podrías subir el volumen general? Justo un poco más que ahora", 1)):
            fixed = herramientas.fix_order([{"herramienta": VOL, "nivel": 50}], order)
            self.assertIsNone(fixed[0].get("nivel"), order)
            self.assertEqual((fixed[0]["cambio"] > 0) - (fixed[0]["cambio"] < 0), sign, order)

    def test_quiet_sound_asked_up_goes_up(self):
        for order in ("El audio va muy bajito, oye y súbelo un mínimo sin exagerar.", "está bajo, ponlo más alto"):
            fixed = herramientas.fix_order([{"herramienta": VOL, "nivel": 50}], order)
            self.assertEqual(fixed[0]["cambio"], 10, order)
        fixed = herramientas.fix_order([{"herramienta": VOL, "nivel": 20}], "bájalo un poco que está muy alto")
        self.assertEqual(fixed[0]["cambio"], -10)

    def test_a_said_number_is_kept(self):
        for order in ("pon el volumen al 60", "pon el sonido al sesenta"):
            self.assertEqual(herramientas.fix_order([{"herramienta": VOL, "nivel": 60}], order)[0]["nivel"], 60, order)

    def test_rules_take_the_everyday_ways(self):
        for text in ("sube un poco el volumen", "baja el volumen un poco", "sube un poco más el volumen"):
            self.assertEqual(reglas.quick(text, {})["do"], "volume", text)
        for text in ("adelanta el tema de ahora", "pasa este tema", "siguiente tema", "salta el tema",
                     "Venga, adelanta el tema de ahora."):
            intent = reglas.quick(text, {})
            self.assertEqual((intent or {}).get("id"), "next", text)


if __name__ == "__main__":
    unittest.main()
