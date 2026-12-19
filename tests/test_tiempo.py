import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.asistente import herramientas  # noqa: E402
from sereno.servicios import tiempo  # noqa: E402

DATA = {"current": {"temperature_2m": 6.9, "apparent_temperature": 3.4, "weather_code": 1, "wind_speed_10m": 6.5},
        "daily": {"temperature_2m_max": [14.2, 12.6], "temperature_2m_min": [2.1, 4.4],
                  "precipitation_probability_max": [5, 60], "weather_code": [1, 63]}}


class WeatherTest(unittest.TestCase):
    def test_today(self):
        self.assertEqual(tiempo.describe("Granada", DATA),
                         "En Granada ahora hace 7 grados, casi despejado, con sensación de 3. "
                         "Hoy máxima de 14 y mínima de 2.")

    def test_tomorrow_with_rain(self):
        self.assertEqual(tiempo.describe("Granada", DATA, "manana"),
                         "Mañana en Granada, con lluvia, máxima de 13 y mínima de 4, "
                         "con un 60% de probabilidad de lluvia.")

    def test_city_out_of_a_whole_question(self):
        self.assertEqual(tiempo.city_from("¿Qué temperatura hace en Granada?"), "Granada")
        self.assertEqual(tiempo.city_from("qué tiempo hace en San Sebastián mañana"), "San Sebastián")
        self.assertEqual(tiempo.city_from("Granada"), "Granada")
        self.assertEqual(tiempo.city_from("Alcalá de Henares"), "Alcalá de Henares")

    def test_no_city_asks_for_one(self):
        self.assertTrue(tiempo.forecast(None).startswith("¿De qué ciudad?"))

    def test_brain_uses_the_tool_not_the_web(self):
        self.assertEqual(herramientas.to_intent("tiempo", {"consulta": "Granada", "que": "manana"}, {}),
                         {"do": "weather", "city": "Granada", "day": "manana"})
        self.assertIn("tiempo", herramientas.SPOKEN_TOOLS)
        self.assertNotIn("el tiempo, ", herramientas.LOCAL_EXTRA)


if __name__ == "__main__":
    unittest.main()
