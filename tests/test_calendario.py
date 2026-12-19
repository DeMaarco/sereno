import datetime
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.servicios import calendario  # noqa: E402
from sereno.asistente import herramientas  # noqa: E402

TODAY = datetime.date(2026, 12, 17)  # Thursday

PRINCIPAL = """<?xml version="1.0"?><multistatus xmlns="DAV:"><response><href>/</href><propstat><prop>
<current-user-principal><href>/123456/principal/</href></current-user-principal></prop>
<status>HTTP/1.1 200 OK</status></propstat></response></multistatus>"""
HOME = """<?xml version="1.0"?><multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><response>
<href>/123456/principal/</href><propstat><prop><C:calendar-home-set>
<href>https://p52-caldav.icloud.com:443/123456/calendars/</href></C:calendar-home-set></prop>
<status>HTTP/1.1 200 OK</status></propstat></response></multistatus>"""
CALENDARS = """<?xml version="1.0"?><multistatus xmlns="DAV:" xmlns:C="urn:ietf:params:xml:ns:caldav"><response>
<href>/123456/calendars/</href><propstat><prop><resourcetype><collection/></resourcetype></prop></propstat></response>
<response><href>/123456/calendars/tasks/</href><propstat><prop><displayname>Recordatorios</displayname>
<resourcetype><collection/><C:calendar/></resourcetype><C:supported-calendar-component-set><C:comp name="VTODO"/>
</C:supported-calendar-component-set></prop></propstat></response>
<response><href>/123456/calendars/home/</href><propstat><prop><displayname>Casa</displayname>
<resourcetype><collection/><C:calendar/></resourcetype><C:supported-calendar-component-set><C:comp name="VEVENT"/>
</C:supported-calendar-component-set></prop></propstat></response>
<response><href>/123456/calendars/work/</href><propstat><prop><displayname>Trabajo</displayname>
<resourcetype><collection/><C:calendar/></resourcetype><C:supported-calendar-component-set><C:comp name="VEVENT"/>
</C:supported-calendar-component-set></prop></propstat></response></multistatus>"""


class FakeServer:
    def __init__(self, put_status=201):
        self.requests, self.put_status = [], put_status

    def __call__(self, req, timeout=None):
        body = req.data.decode("utf-8") if req.data else ""
        self.requests.append((req.get_method(), req.full_url, dict(req.header_items()), body))
        if req.get_method() == "PUT":
            if self.put_status >= 400:
                raise urllib.error.HTTPError(req.full_url, self.put_status, "x", {}, io.BytesIO(b""))
            return io.BytesIO(b"")
        if "current-user-principal" in body:
            return io.BytesIO(PRINCIPAL.encode())
        if "calendar-home-set" in body:
            return io.BytesIO(HOME.encode())
        return io.BytesIO(CALENDARS.encode())


class DayTest(unittest.TestCase):
    def day(self, text):
        return calendario.parse_day(text, TODAY)

    def test_relative_days(self):
        self.assertEqual(self.day("hoy"), TODAY)
        self.assertEqual(self.day("mañana"), datetime.date(2026, 12, 18))
        self.assertEqual(self.day("pasado mañana"), datetime.date(2026, 12, 19))

    def test_weekdays_are_the_next_one(self):
        self.assertEqual(self.day("el martes"), datetime.date(2026, 12, 22))
        self.assertEqual(self.day("el viernes"), datetime.date(2026, 12, 18))
        self.assertEqual(self.day("el jueves"), datetime.date(2026, 12, 24))  # today is Thursday: next week's
        self.assertEqual(self.day("el miércoles"), datetime.date(2026, 12, 23))

    def test_dates(self):
        self.assertEqual(self.day("2027-01-05"), datetime.date(2027, 1, 5))
        self.assertEqual(self.day("el 22"), datetime.date(2026, 12, 22))
        self.assertEqual(self.day("el 3"), datetime.date(2027, 1, 3))  # already past this month
        self.assertEqual(self.day("el veintidós de diciembre"), datetime.date(2026, 12, 22))
        self.assertEqual(self.day("5 de enero"), datetime.date(2027, 1, 5))
        self.assertEqual(self.day("22/12"), datetime.date(2026, 12, 22))

    def test_nonsense_is_none(self):
        self.assertIsNone(self.day("cuando pueda"))
        self.assertIsNone(self.day("el 31 de febrero"))


class IcsTest(unittest.TestCase):
    def test_timed_event_in_utc_with_escaping(self):
        start = datetime.datetime(2026, 12, 22, 17, 0)
        text = calendario.build_ics("abc", "Dentista; revisión, 2ª", start, 60, datetime.datetime(2026, 12, 17, 10))
        self.assertIn("BEGIN:VEVENT\r\n", text)
        self.assertIn("UID:abc\r\n", text)
        self.assertIn("SUMMARY:Dentista\\; revisión\\, 2ª\r\n", text)
        utc = start.astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.assertIn("DTSTART:%s\r\n" % utc, text)
        end = (start + datetime.timedelta(hours=1)).astimezone(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        self.assertIn("DTEND:%s\r\n" % end, text)
        self.assertTrue(text.endswith("END:VCALENDAR\r\n"))

    def test_all_day_event(self):
        text = calendario.build_ics("abc", "Cumple de Ana", datetime.date(2026, 12, 31), None,
                                    datetime.datetime(2026, 12, 17, 10))
        self.assertIn("DTSTART;VALUE=DATE:20261231\r\n", text)
        self.assertIn("DTEND;VALUE=DATE:20270101\r\n", text)

    def test_long_lines_are_folded_without_splitting_characters(self):
        text = calendario.build_ics("abc", "ñ" * 100, datetime.date(2026, 12, 31), None,
                                    datetime.datetime(2026, 12, 17, 10))
        for line in text.split("\r\n"):
            self.assertLessEqual(len(line.encode("utf-8")), 75)
        unfolded = text.replace("\r\n ", "")
        self.assertIn("SUMMARY:" + "ñ" * 100 + "\r\n", unfolded)


class CalendarTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.creds = os.path.join(self.dir, "icloud.json")
        with open(self.creds, "w", encoding="utf-8") as f:
            json.dump({"usuario": "yo@icloud.com", "clave_app": "abcd-efgh-ijkl-mnop"}, f)

    def cal(self, server, **kw):
        return calendario.Calendar(self.creds, os.path.join(self.dir, "cache.json"), opener=server, **kw)

    def test_discovers_the_first_event_calendar_and_caches_it(self):
        server = FakeServer()
        self.assertEqual(self.cal(server).calendar_url(), "https://p52-caldav.icloud.com:443/123456/calendars/home/")
        self.assertEqual([r[0] for r in server.requests], ["PROPFIND"] * 3)
        self.assertTrue(server.requests[0][2]["Authorization"].startswith("Basic "))
        again = FakeServer()
        self.cal(again).calendar_url()
        self.assertEqual(again.requests, [])

    def test_a_named_calendar_wins(self):
        with open(self.creds, "w", encoding="utf-8") as f:
            json.dump({"usuario": "u", "clave_app": "p", "calendario": "trabajo"}, f)
        self.assertTrue(self.cal(FakeServer()).calendar_url().endswith("/calendars/work/"))

    def test_create_puts_a_new_ics(self):
        server = FakeServer()
        self.cal(server).create("Dentista", datetime.date(2026, 12, 22), datetime.time(17, 0))
        method, url, headers, body = server.requests[-1]
        self.assertEqual(method, "PUT")
        self.assertTrue(url.startswith("https://p52-caldav.icloud.com:443/123456/calendars/home/"))
        self.assertTrue(url.endswith(".ics"))
        self.assertEqual(headers["If-none-match"], "*")
        self.assertIn("SUMMARY:Dentista", body)

    def test_a_failed_put_forgets_the_cached_calendar(self):
        cal = self.cal(FakeServer(put_status=404))
        with self.assertRaises(calendario.CalendarError):
            cal.create("Dentista", datetime.date(2026, 12, 22), None)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "cache.json")))

    def test_without_credentials_says_how_to_set_it_up(self):
        cal = calendario.Calendar(os.path.join(self.dir, "nada.json"), os.path.join(self.dir, "c.json"),
                                  opener=FakeServer())
        with self.assertRaises(calendario.CalendarError) as err:
            cal.create("x", TODAY, None)
        self.assertIn("icloud.json", str(err.exception))


class BrainEventTest(unittest.TestCase):
    def intent(self, args, order="", now=datetime.datetime(2026, 12, 17, 10, 0)):
        return herramientas.to_intent("crear_evento", dict({"texto": None, "fecha": None, "hora": None}, **args),
                                 {"order": order}, now=now)

    def test_always_asks_before_writing(self):
        intent = self.intent({"texto": "Dentista", "fecha": "el martes", "hora": "17:00"})
        self.assertEqual(intent["do"], "event")
        self.assertEqual((intent["title"], intent["date"], intent["time"]), ("Dentista", "2026-12-22", "17:00"))
        self.assertEqual(intent["confirm"], "¿Apunto «Dentista» el martes 22 a las cinco de la tarde?")

    def test_an_early_hour_without_period_is_the_afternoon(self):
        self.assertEqual(self.intent({"texto": "Dentista", "fecha": "mañana", "hora": "05:00"})["time"], "17:00")
        self.assertEqual(self.intent({"texto": "Vuelo", "fecha": "mañana", "hora": "05:00"},
                                     order="el vuelo sale a las 5 de la mañana")["time"], "05:00")

    def test_without_hour_it_is_all_day(self):
        intent = self.intent({"texto": "Cena con Ana", "fecha": "el sábado"})
        self.assertIsNone(intent["time"])
        self.assertEqual(intent["confirm"], "¿Apunto «Cena con Ana» el sábado 19?")

    def test_missing_title_or_day_is_an_error(self):
        with self.assertRaises(ValueError):
            self.intent({"texto": "Dentista", "fecha": "cuando pueda"})
        with self.assertRaises(ValueError):
            self.intent({"fecha": "mañana"})


if __name__ == "__main__":
    unittest.main()
