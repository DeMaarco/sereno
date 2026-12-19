import datetime
import email.message
import email.policy
import imaplib
import json
import os
import re
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.servicios import agenda  # noqa: E402
from sereno.asistente import reglas  # noqa: E402
from sereno.asistente import herramientas  # noqa: E402
from sereno.servicios import correo  # noqa: E402

ME = "yo@example.com"
NOW = datetime.datetime(2026, 12, 14, 9, 0)
ALLOWED_FETCH = re.compile(r"^\((RFC822\.SIZE (X-GM-LABELS )?BODY\.PEEK\[HEADER\.FIELDS \(.*\)\]|"
                           r"BODY\.PEEK\[(1)?(<0\.\d+>)?\])\)$")


def raw(frm, subject, text=None, html=None, attach=False, date="Mon, 14 Dec 2026 07:56:07 +0000", mid="<a@x>"):
    msg = email.message.EmailMessage()
    msg["From"], msg["Subject"], msg["Date"], msg["Message-ID"], msg["To"] = frm, subject, date, mid, ME
    if text is not None:
        msg.set_content(text)
        if html is not None:
            msg.add_alternative(html, subtype="html")
    else:
        msg.set_content(html, subtype="html")
    if attach:
        msg.add_attachment(b"%PDF-1.4 binary", maintype="application", subtype="pdf", filename="resguardo.pdf")
    return msg.as_bytes(policy=email.policy.SMTP)


class FakeImap:
    """Just enough of IMAP4_SSL; anything beyond login/select/uid/logout (STORE, EXPUNGE...) raises AttributeError."""

    def __init__(self, messages, gmail=True, sizes=None, login_error=False):
        self.messages, self.gmail, self.sizes, self.login_error = messages, gmail, sizes or {}, login_error
        self.calls, self.closed, self.readonly = [], False, None
        self.tabs = {}

    def __call__(self, host, timeout=None):
        self.calls.append(("connect", host, timeout))
        return self

    def login(self, user, password):
        self.calls.append(("login",))
        if self.login_error:
            raise imaplib.IMAP4.error("AUTHENTICATIONFAILED")
        return "OK", [b"ok"]

    def select(self, mailbox, readonly=False):
        self.calls.append(("select", mailbox, readonly))
        self.readonly = readonly
        return "OK", [b"%d" % len(self.messages)]

    def uid(self, command, *args):
        self.calls.append(("uid", command) + args)
        if command == "SEARCH":
            if args[1] == "X-GM-RAW":
                if not self.gmail:
                    raise imaplib.IMAP4.error("SEARCH command error: BAD")
                tab = re.search(r"category:(\w+)", args[2]).group(1)
                return "OK", [b" ".join(b"%d" % u for u in self.tabs.get(tab, []))]
            return "OK", [b" ".join(b"%d" % u for u in sorted(self.messages))]
        uid, parts = int(args[0]), args[1]
        data = self.messages[uid]
        if "HEADER.FIELDS" in parts:
            if "X-GM-LABELS" in parts and not self.gmail:
                raise imaplib.IMAP4.error("FETCH BAD")
            head = data.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
            labels = b' X-GM-LABELS (\\Inbox "\\\\Important")' if "X-GM-LABELS" in parts else b""
            size = self.sizes.get(uid, len(data))
            return "OK", [(b"%d (UID %d RFC822.SIZE %d%s BODY[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)] {%d}"
                           % (uid, uid, size, labels, len(head)), head), b")"]
        if "<0." in parts:
            return "OK", [(b"%d (UID %d BODY[1]<0> {5}" % (uid, uid), data.split(b"\r\n\r\n", 1)[1][:20000]), b")"]
        return "OK", [(b"%d (UID %d BODY[] {%d}" % (uid, uid, len(data)), data), b")"]

    def logout(self):
        self.calls.append(("logout",))
        self.closed = True
        return "BYE", [b"bye"]


def fetch(fake, **kw):
    return correo.fetch(ME, "clave", imap=fake, now=datetime.datetime(2026, 12, 14, tzinfo=datetime.timezone.utc), **kw)


class FetchTest(unittest.TestCase):
    def test_read_only_and_never_marks_as_read(self):
        fake = FakeImap({1: raw("Ana <ana@example.org>", "Hola", "Texto", mid="<1@x>"),
                         2: raw("b@example.org", "Otro", html="<p>Hola</p>", mid="<2@x>")})
        fetch(fake)
        self.assertTrue(fake.readonly)
        self.assertTrue(fake.closed)
        for call in fake.calls:
            self.assertIn(call[0], ("connect", "login", "select", "uid", "logout"))
            if call[0] == "uid":
                self.assertIn(call[1], ("SEARCH", "FETCH"))
                if call[1] == "FETCH":
                    self.assertRegex(call[3], ALLOWED_FETCH)
        self.assertFalse(any(c[0] == "uid" and c[1] == "STORE" for c in fake.calls))

    def test_decodes_headers_and_prefers_plain_text(self):
        fake = FakeImap({1: raw("=?UTF-8?B?U29mw61hIFJ1aXo=?= <sofia@example.org>",
                                "=?UTF-8?Q?Galer=C3=ADa:_contacto_pendiente?=", "Hola Alex, soy Sofía.",
                                html="<p>Versión <b>HTML</b></p>", mid="<c@x>")})
        (m,) = fetch(fake)
        self.assertEqual((m["name"], m["from"], m["subject"]), ("Sofía Ruiz", "sofia@example.org",
                                                                "Galería: contacto pendiente"))
        self.assertEqual((m["body"], m["id"], m["date"]), ("Hola Alex, soy Sofía.", "<c@x>",
                                                          "2026-12-14T07:56:07Z"))

    def test_html_only_loses_its_tags(self):
        fake = FakeImap({1: raw("a@example.org", "x", html="<html><head><style>p{}</style></head><body><p>Hola</p>"
                                                          "<div>mundo &amp; más</div></body></html>")})
        self.assertEqual(fetch(fake)[0]["body"], "Hola mundo & más")

    def test_attachment_is_not_the_body(self):
        fake = FakeImap({1: raw("a@example.org", "Resguardo", "Adjunto el resguardo.", attach=True)})
        self.assertEqual(fetch(fake)[0]["body"], "Adjunto el resguardo.")

    def test_own_messages_are_left_out_and_newest_first(self):
        fake = FakeImap({1: raw(ME, "mío", "x", mid="<1@x>"),
                         2: raw("a@example.org", "viejo", "x", date="Sun, 13 Dec 2026 10:00:00 +0000", mid="<2@x>"),
                         3: raw("a@example.org", "nuevo", "x", mid="<3@x>")})
        self.assertEqual([m["subject"] for m in fetch(fake)], ["nuevo", "viejo"])

    def test_gmail_labels_and_tabs(self):
        fake = FakeImap({1: raw("a@example.org", "x", "x", mid="<1@x>"), 2: raw("b@example.org", "y", "y", mid="<2@x>")})
        fake.tabs = {"social": [2], "promotions": [1]}
        labels = {m["subject"]: m["labels"] for m in fetch(fake)}
        self.assertEqual(labels["x"], ["INBOX", "IMPORTANT", "CATEGORY_PROMOTIONS"])
        self.assertEqual(labels["y"], ["INBOX", "IMPORTANT", "CATEGORY_SOCIAL"])

    def test_works_without_gmail_extensions(self):
        fake = FakeImap({1: raw("a@example.org", "x", "hola")}, gmail=False)
        (m,) = fetch(fake)
        self.assertEqual((m["body"], m["labels"]), ("hola", []))

    def test_huge_messages_only_download_the_start(self):
        fake = FakeImap({1: raw("a@example.org", "x", "hola grande")}, sizes={1: 5_000_000})
        self.assertEqual(fetch(fake)[0]["body"], "hola grande")
        parts = [c[3] for c in fake.calls if c[:2] == ("uid", "FETCH")]
        self.assertIn("(BODY.PEEK[1]<0.20000>)", parts)
        self.assertNotIn("(BODY.PEEK[])", parts)

    def test_errors_and_the_connection_is_always_closed(self):
        fake = FakeImap({}, login_error=True)
        with self.assertRaises(correo.MailError) as ctx:
            fetch(fake)
        self.assertEqual(ctx.exception.kind, "auth")
        self.assertTrue(fake.closed)

        def down(host, timeout=None):
            raise OSError("sin red")
        with self.assertRaises(correo.MailError) as ctx:
            correo.fetch(ME, "x", imap=down)
        self.assertEqual(ctx.exception.kind, "red")

    def test_credentials(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "correo.json")
            self.assertIsNone(correo.load_credentials(path))
            with open(path, "w") as f:
                json.dump({"usuario": ME, "clave_app": "abcd efgh ijkl mnop"}, f)
            self.assertEqual(correo.load_credentials(path), (ME, "abcdefghijklmnop"))
            with open(path, "w") as f:
                json.dump({"usuario": ME}, f)
            self.assertIsNone(correo.load_credentials(path))


def msg(frm, subject, body="", name="", labels=(), date="2026-12-14T07:00:00Z", mid=None):
    return {"id": mid or "<%s|%s>" % (frm, subject), "from": frm, "name": name, "subject": subject, "body": body,
            "date": date, "labels": list(labels)}


CASES = {
    "persona": msg("lucia.mora@empresa-demo.es", "Envío de nómina", "Buenos días, adjunto la nómina de este mes.",
                   "Lucía Mora"),
    "respuesta": [
        msg("marta.vega@arbol-demo.com", "RE: Arbol: contacto pendiente",
            "Hola Alex, soy del área de Talento y querría tener una breve llamada contigo, ¿me das tu teléfono?",
            "Marta Vega"),
        msg("seleccion@demo-tech.com", "Candidatura Demo Tech", "Hemos revisado tu perfil. No obstante, no "
            "disponemos de vacantes que se ajusten.", "")],
    "candidatura": [
        msg("jobs-noreply@linkedin.com", "Alex, se ha enviado tu solicitud a ACME", "Se ha enviado tu solicitud a ACME."),
        msg("notification@smartrecruiters.com", "Demo​: Thank you for applying to ​Demo Iberia",
            "Hola Alex, Nos gustaría agradecerle su interés en Demo Iberia y en el puesto de Software Engineer "
            "(m/f/d). Actualmente estamos revisando todas las solicitudes.", "Demo Iberia"),
        msg("seleccion@demo-tech.com", "Confirmación candidatura", "Hola Alex, ¡Gracias por inscribirte a la "
            "posición de Programador/a con Demo Tech!", "DEPARTAMENTO SELECCIÓN")],
    "tramite": msg("notificaciones.citaprevia@junta-demo.es", "[Cita Previa] - Resguardo de cita del 22/12/26",
                   "Adjuntamos el resguardo para la cita del 22/12/2026 a las 09:40 h."),
    "seguridad": msg("no-reply@accounts.google.com", "Alerta de seguridad", "Nuevo inicio de sesión en Windows.",
                     "Google"),
    "oferta": [msg("jobalerts-noreply@linkedin.com", "Podrías encajar bien en el puesto de Dev en Demo",
                   "Demo está contratando para un puesto de Dev"),
               msg("jobs-noreply@linkedin.com", "Demo Tech busca personal para un puesto de Java")],
    "ruido": [msg("messages-noreply@linkedin.com", "Alguien ha visitado tu perfil", "", "LinkedIn",
                  ["CATEGORY_SOCIAL"]),
              msg("no-reply@revolut.com", "Tu extracto está disponible"),
              msg("noreply@wetransfer.com", "Your code is: ABCDEF"),
              msg("tienda@example.org", "Rebajas", "Todo al 50%", "Tienda", ["CATEGORY_PROMOTIONS"]),
              msg(ME, "Resumen diario", "nota para mí", "Yo")],
}


class ClassifyTest(unittest.TestCase):
    def test_one_case_per_kind(self):
        for kind, cases in CASES.items():
            for m in cases if isinstance(cases, list) else [cases]:
                self.assertEqual(correo.classify(m, ME), kind, m["subject"])

    def test_a_rejection_from_an_automated_sender_is_still_a_reply(self):
        m = msg("jobs-noreply@linkedin.com", "Actualización de tu solicitud a Demo", "Demo ha decidido no continuar.")
        self.assertEqual(correo.classify(m), "respuesta")


REJECTIONS = [
    "Desde DEMO Technology agradecemos mucho el tiempo dedicado. Valoramos mucho tu talento, sin embargo, esta posición "
    "es de modalidad híbrida y necesitamos que residas en Barcelona.",
    "Hemos revisado tu perfil. No obstante, en este momento no disponemos de vacantes que se ajusten a tu experiencia. "
    "En cualquier caso, conservaremos tu candidatura para futuras oportunidades."]


class AnalyzeTest(unittest.TestCase):
    def test_rules_find_both_disguised_rejections(self):
        for body in REJECTIONS:
            self.assertEqual(correo.analyze(msg("a@demo.com", "Candidatura", body)).get("tipo"), "rechazo")

    def test_rules_interview_and_default(self):
        self.assertEqual(correo.analyze(msg("a@demo.com", "Contacto", "Te llamo ahora a las 12:15"))["tipo"],
                         "entrevista")
        a = correo.analyze(msg("a@demo.com", "Envío de nómina", "Adjunto."))
        self.assertEqual((a["tipo"], a["resumen"]), ("informativo", "te escribe: Envío de nómina"))

    def test_llm_answer_is_used_and_cleaned(self):
        def llm(system, schema, prompt):
            self.assertIn("Cuerpo:", prompt)
            return {"tipo": "entrevista", "empresa": "Galería", "puesto": None,
                    "resumen": "quiere llamarte para una entrevista de trabajo muy importante que dura bastante rato"}
        a = correo.analyze(msg("a@demo.com", "x", "y"), llm)
        self.assertEqual((a["tipo"], a["empresa"], a["fuente"]), ("entrevista", "Galería", "llm"))
        self.assertLessEqual(len(a["resumen"].split()), 14)

    def test_a_polite_rejection_read_as_information_is_corrected(self):
        llm = lambda *a: {"tipo": "informativo", "empresa": "Demo", "puesto": None,  # noqa: E731
                          "resumen": "informa que la posición requiere residencia"}
        a = correo.analyze(msg("a@demo.com", "Oferta", REJECTIONS[0]), llm)
        self.assertEqual((a["tipo"], a["empresa"], a["fuente"]), ("rechazo", "Demo", "llm"))
        self.assertEqual(a["resumen"], "no siguen adelante con tu candidatura")

    def test_failing_or_invalid_llm_falls_back_to_rules(self):
        def boom(*a):
            raise OSError("ollama caído")
        self.assertEqual(correo.analyze(msg("a@demo.com", "x", REJECTIONS[0]), boom)["fuente"], "reglas")
        bad = lambda *a: {"tipo": "inventado", "resumen": "x"}  # noqa: E731
        self.assertEqual(correo.analyze(msg("a@demo.com", "x", REJECTIONS[1]), bad)["tipo"], "rechazo")

    def test_cache_by_message_id(self):
        calls = []

        def llm(*a):
            calls.append(1)
            return {"tipo": "informativo", "empresa": None, "puesto": None, "resumen": "te manda algo"}
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "a.json")
            m = msg("a@demo.com", "x", "y", mid="<id1>")
            correo.Analyses(path).analyze(m, llm)
            self.assertEqual(correo.Analyses(path).analyze(m, llm)["resumen"], "te manda algo")
            self.assertEqual(len(calls), 1)


def ids(items):
    return [(a["empresa"], a.get("puesto"), a["estado"]) for a in items]


class ApplicationsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "candidaturas.json")
        self.apps = correo.Applications(self.path)

    def tearDown(self):
        self.tmp.cleanup()

    def apply(self, m, analysis=None):
        return self.apps.apply(m, correo.classify(m), analysis)

    def test_linkedin_pair_is_one_application_and_a_rejection_closes_it(self):
        self.apply(msg("jobs-noreply@linkedin.com", "Alex, se ha enviado tu solicitud a ACME",
                       date="2026-12-10T15:20:00Z", mid="<1>"))
        self.apply(msg("jobs-noreply@linkedin.com", "Tu solicitud para el puesto de Full Stack Specialist en ACME",
                       date="2026-12-13T15:20:00Z", mid="<2>"))
        self.assertEqual(ids(self.apps.items), [("ACME", "Full Stack Specialist", "enviada")])
        self.assertEqual((self.apps.items[0]["enviada"], self.apps.items[0]["ultima"]), ("2026-12-10", "2026-12-13"))
        self.apply(msg("rrhh@acme-demo.com", "Tu candidatura", REJECTIONS[1], date="2026-12-14T09:00:00Z", mid="<3>"),
                   {"tipo": "rechazo", "empresa": "ACME", "puesto": None, "resumen": "x"})
        self.assertEqual(ids(self.apps.items), [("ACME", "Full Stack Specialist", "rechazada")])

    def test_same_message_id_is_applied_once(self):
        m = msg("jobs-noreply@linkedin.com", "Alex, se ha enviado tu solicitud a ACME", mid="<1>")
        self.assertTrue(self.apply(m))
        self.assertFalse(self.apply(m))
        self.assertEqual(len(self.apps.items), 1)
        self.assertEqual(len(correo.Applications(self.path).items), 0)  # nothing saved until apply_all
        self.apps.save()
        self.assertEqual(correo.Applications(self.path).seen, {"<1>"})

    def test_company_names_match_loosely_and_other_positions_are_other_applications(self):
        self.apply(msg("jobs-noreply@linkedin.com", "Alex, se ha enviado tu solicitud a Demo Iberia", mid="<1>"))
        self.apply(msg("notification@smartrecruiters.com", "Demo: Thank you for applying to DEMO",
                       "Hola. Nos gustaría agradecerle su interés en DEMO y en el puesto de Dev Senior (m/f/d). Gracias",
                       "Demo", mid="<2>"))
        self.apply(msg("notification@smartrecruiters.com", "Demo: Thank you for applying to Demo Group",
                       "Hola. Nos gustaría agradecerle su interés en Demo Group y en el puesto de DevOps. Gracias",
                       "Demo", mid="<3>"))
        self.assertEqual([(a["puesto"]) for a in self.apps.items], ["Dev Senior", "DevOps"])

    def test_reply_without_prior_application_creates_one(self):
        self.apply(msg("marta.vega@arbol-demo.com", "Arbol", "Te llamo", "Marta Vega", mid="<1>"),
                   {"tipo": "entrevista", "empresa": "Árbol", "puesto": None, "resumen": "x"})
        self.apply(msg("marta.vega@arbol-demo.com", "RE: Arbol", "Gracias", "Marta Vega", mid="<2>"),
                   {"tipo": "informativo", "empresa": "Arbol Soft", "puesto": None, "resumen": "x"})
        self.assertEqual(ids(self.apps.items), [("Árbol", None, "en_marcha")])

    def test_a_rules_guess_waits_for_the_model(self):
        m = msg("rrhh@acme-demo.com", "Tu candidatura", "¿Tienes disponibilidad para una llamada?", mid="<r>")
        self.assertFalse(self.apply(m, {"tipo": "entrevista", "empresa": "ACME", "puesto": None, "resumen": "x",
                                        "fuente": "reglas"}))
        self.assertEqual(self.apps.items, [])
        self.assertTrue(self.apply(m, {"tipo": "rechazo", "empresa": "ACME", "puesto": None, "resumen": "x",
                                       "fuente": "llm"}))
        self.assertEqual(ids(self.apps.items), [("ACME", None, "rechazada")])

    def test_informative_replies_do_not_create_applications(self):
        self.apply(msg("lucia.mora@empresa-demo.es", "Nómina", "x", "Lucía", mid="<1>"),
                   {"tipo": "informativo", "empresa": "Empresa", "puesto": None, "resumen": "x"})
        self.assertEqual(self.apps.items, [])

    def test_company_from_the_sender_when_nothing_else(self):
        m = msg("talent@orbitademo.com", "Inscripción correcta Portal Web ORBITA DEMO", "Hemos recibido tu candidatura")
        self.assertEqual(correo.application_info(m), ("ORBITA DEMO", None))
        m = msg("lgarcia+norteldemo@viterbit-mail.com", "Oferta", "Texto", "Laura García")
        self.assertEqual(correo.company_of(m), "Norteldemo")
        m = msg("sofia@galeria-demo.com", "Hola", "Texto", "Sofía")
        self.assertEqual(correo.company_of(m), "Galeria")


def at(day, hour=9):
    return "2026-12-%02dT%02d:00:00Z" % (day, hour)


class TextsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.apps = correo.Applications(os.path.join(self.tmp.name, "c.json"))
        sofia = msg("sofia.ruiz@galeria-demo.com", "RE: Galería: contacto pendiente", "Te llamo ahora a las 12:15h",
                     "Sofía Ruiz", date=at(14, 7), mid="<sofia>")
        orbita = msg("talent@orbita-demo.com", "Candidatura - ORBITA DEMO", REJECTIONS[1], "",
                  date=at(14, 6), mid="<orbita>")
        cita = msg("notificaciones.citaprevia@junta-demo.es", "[Cita Previa] - Resguardo de cita del 22/12/26",
                  "la cita para el 22/12/2026 a las 09:40 h.", date=at(14, 5), mid="<cita>")
        junk = [msg("messages-noreply@linkedin.com", "Visita %d" % i, "", "LinkedIn", ["CATEGORY_SOCIAL"],
                    date=at(14, 4), mid="<n%d>" % i) for i in range(3)]
        offers = [msg("jobalerts-noreply@linkedin.com", "Podrías encajar en Dev %d" % i, date=at(14, 3),
                      mid="<o%d>" % i) for i in range(2)]
        self.items = correo.annotate([sofia, orbita, cita] + junk + offers, ME)
        self.analyses = {"<sofia>": {"tipo": "entrevista", "empresa": "Galería", "puesto": None,
                                      "resumen": "quiere llamarte para una entrevista", "fuente": "llm"},
                         "<orbita>": {"tipo": "rechazo", "empresa": "ORBITA DEMO", "puesto": None,
                                   "resumen": "no tienen vacantes para tu perfil", "fuente": "llm"}}

    def tearDown(self):
        self.tmp.cleanup()

    def test_summary_important_first_then_the_count(self):
        text = correo.spoken_summary(self.items, self.analyses, datetime.datetime(2026, 12, 15, 0, 0))
        self.assertLessEqual(len(text), 450)
        self.assertIn("Sofía, de Galería, quiere llamarte para una entrevista.", text)
        self.assertIn("ORBITA DEMO te ha dado calabazas: no tienen vacantes para tu perfil.", text)
        self.assertIn("Cita el 22 de diciembre a las nueve y 40.", text)
        self.assertTrue(text.endswith("Además, 2 ofertas de LinkedIn y 3 correos de ruido que no te voy a leer."), text)
        self.assertLess(text.index("Sofía"), text.index("ORBITA"))
        self.assertLess(text.index("ORBITA"), text.index("Cita"))

    def test_priority_beats_recency_and_one_line_per_company(self):
        ack = msg("talent@orbita-demo.com", "Candidatura - ORBITA DEMO", "Gracias por tu interés.",
                  "", date=at(14, 11), mid="<ack>")
        items = correo.annotate(self.items + [ack], ME)
        analyses = dict(self.analyses, **{"<ack>": {"tipo": "informativo", "empresa": "Orbita Demo", "puesto": None,
                                                    "resumen": "agradece tu interés", "fuente": "llm"}})
        text = correo.spoken_summary(items, analyses, datetime.datetime(2026, 12, 15, 0, 0))
        self.assertEqual(text.count("ORBITA"), 1)
        self.assertIn("calabazas", text)
        self.assertNotIn("agradece", text)
        line = correo.briefing_line(items, analyses, self.apps, datetime.datetime(2026, 12, 15, 9, 0))
        self.assertTrue(line.startswith("Sofía, de Galería, quiere llamarte"), line)
        self.assertNotIn("última", line)
        catch = correo.catch_up(items, analyses)
        self.assertLess(catch.index("Sofía"), catch.index("ORBITA"))

    def test_summary_without_anything_important(self):
        boring = [m for m in self.items if m["kind"] in ("oferta", "ruido")]
        text = correo.spoken_summary(boring, {}, datetime.datetime(2026, 12, 15, 0, 0))
        self.assertEqual(text, "Nada que merezca tu atención: 2 ofertas de LinkedIn y 3 de relleno.")
        self.assertIn("No ha llegado nada", correo.spoken_summary([], {}, NOW))

    def test_summary_only_looks_at_the_last_24_hours(self):
        text = correo.spoken_summary(self.items, self.analyses, datetime.datetime(2026, 12, 16, 12, 0))
        self.assertIn("No ha llegado nada", text)
        self.assertIn("Sofía", correo.spoken_summary(self.items, self.analyses, datetime.datetime(2026, 12, 16, 12, 0),
                                                      hours=72))

    def test_many_important_ones_are_capped(self):
        many = [dict(self.items[2], id="<c%d>" % i) for i in range(6)]
        text = correo.spoken_summary(many, self.analyses, datetime.datetime(2026, 12, 15, 0, 0))
        self.assertLessEqual(len(text), 450)
        self.assertIn("Y 3 más importantes.", text)
        self.assertIn("Y una más importante.", correo.spoken_summary(many[:4], self.analyses,
                                                                      datetime.datetime(2026, 12, 15, 0, 0)))

    def test_briefing_line(self):
        self.apps.items = [{"empresa": "Galería", "puesto": None, "estado": "en_marcha", "enviada": None,
                            "ultima": "2026-12-14"}]
        text = correo.briefing_line(self.items, self.analyses, self.apps, datetime.datetime(2026, 12, 15, 9, 0))
        self.assertLessEqual(len(text), 170)
        self.assertEqual(text, "Sofía, de Galería, quiere llamarte para una entrevista, y hay 2 cosas más en el "
                               "correo. Tienes 1 candidatura abierta.")
        self.assertEqual(correo.briefing_line(self.items[3:], {}, self.apps, datetime.datetime(2026, 12, 15, 9, 0)), "")
        one = correo.briefing_line(self.items[:1], self.analyses, self.apps, datetime.datetime(2026, 12, 15, 9, 0))
        self.assertTrue(one.startswith("Sofía, de Galería, quiere llamarte"))
        self.assertTrue(one.endswith(" Tienes 1 candidatura abierta."), one)

    def test_applications_summary(self):
        self.assertIn("No tengo ninguna candidatura", correo.applications_summary(self.apps, NOW))
        self.apps.items = [
            {"empresa": "Galería", "puesto": None, "estado": "en_marcha", "enviada": None, "ultima": "2026-12-12"},
            {"empresa": "Alfa", "puesto": None, "estado": "rechazada", "enviada": None, "ultima": "2026-12-12"},
            {"empresa": "Beta", "puesto": None, "estado": "enviada", "enviada": "2026-12-10", "ultima": "2026-12-10"},
            {"empresa": "Gamma", "puesto": None, "estado": "enviada", "enviada": "2026-11-20", "ultima": "2026-11-20"}]
        text = correo.applications_summary(self.apps, NOW)
        self.assertEqual(text, "Llevas 4 candidaturas: 1 en marcha (con Galería), 1 rechazada, 1 esperando y 1 sin "
                               "respuesta; la que más lleva callada es Gamma, 24 días.")
        self.assertLessEqual(len(text), 400)

    def test_silent_for_21_days_is_computed_not_stored(self):
        self.apps.items = [{"empresa": "Beta", "puesto": None, "estado": "enviada", "enviada": "2026-11-23",
                            "ultima": "2026-11-23"}]
        self.assertEqual(len(self.apps.groups(datetime.datetime(2026, 12, 13))["esperando"]), 1)
        self.assertEqual(len(self.apps.groups(datetime.datetime(2026, 12, 14))["sin_respuesta"]), 1)
        self.assertEqual(self.apps.items[0]["estado"], "enviada")

    def test_heads_up_one_short_line(self):
        by_id = {m["id"]: m for m in self.items}
        self.assertEqual(correo.heads_up(by_id["<sofia>"], self.analyses["<sofia>"]),
                         "Te ha escrito Sofía, de Galería: quiere llamarte para una entrevista.")
        self.assertIn("ORBITA DEMO", correo.heads_up(by_id["<orbita>"], self.analyses["<orbita>"]))
        self.assertIn("22 de diciembre", correo.heads_up(by_id["<cita>"]))
        self.assertIsNone(correo.heads_up(self.items[-1]))

    def test_nothing_in_the_texts_is_a_url_or_an_emoji(self):
        dirty = dict(self.analyses["<sofia>"], resumen="te manda https://x.example/abc el CV 😀")
        text = correo.spoken_summary(self.items, dict(self.analyses, **{"<sofia>": dirty}),
                                     datetime.datetime(2026, 12, 15, 0, 0))
        self.assertNotIn("http", text)


class MailboxTest(unittest.TestCase):
    def test_first_cycle_marks_as_seen_and_the_next_returns_only_new_important_mail(self):
        old = msg("marta@arbol-demo.com", "Hola", "Te llamo", "Marta", mid="<old>")
        new = msg("ana@otra-demo.com", "Hola", "Un saludo", "Ana", mid="<new>")
        junk = msg("no-reply@revolut.com", "Extracto", mid="<junk>")
        batches = [[old], [old, new, junk]]
        with tempfile.TemporaryDirectory() as d:
            box = correo.Mailbox(d)
            self.assertEqual(box.refresh(lambda days: batches[0], None, ME), [])
            self.assertEqual([m["id"] for m in box.refresh(lambda days: batches[1], None, ME)], ["<new>"])
            self.assertEqual(box.refresh(lambda days: batches[1], None, ME), [])
            self.assertEqual(len(box.items), 3)

    def test_error_is_kept_and_raised(self):
        def down(days):
            raise correo.MailError("auth")
        with tempfile.TemporaryDirectory() as d:
            box = correo.Mailbox(d)
            with self.assertRaises(correo.MailError):
                box.refresh(down, None, ME)
            self.assertEqual(box.error, "auth")
            self.assertIn("contraseña de aplicación", correo.ERRORS["auth"])

    def test_first_run_looks_back_further_than_later_ones(self):
        seen = []
        with tempfile.TemporaryDirectory() as d:
            box = correo.Mailbox(d)
            for _ in range(2):
                box.refresh(lambda days: seen.append(days) or [], None, ME)
        self.assertEqual(seen, [30, 3])


class AgendaTest(unittest.TestCase):
    def compose(self, mail_note, n=12):
        start = datetime.datetime(2026, 12, 14, 9, 0)
        events = [{"all_day": False, "start": start + datetime.timedelta(hours=i % 10),
                   "end": start + datetime.timedelta(hours=i % 10 + 1),
                   "title": "Reunión muy importante número %d con el equipo" % i} for i in range(n)]
        return agenda.compose(datetime.datetime(2026, 12, 14, 8, 0), events, [], {}, [], {},
                              ["Una prioridad bastante larga para ver qué pasa con el texto"] * 3,
                              "iCloud no contesta, así que tiro de la copia guardada.", mail_note)

    def test_mail_note_goes_after_the_plan_and_never_breaks_the_limit(self):
        text = self.compose("Aviso de correo de prueba, " + "palabra " * 17)
        self.assertLessEqual(len(text), agenda.MAX_CHARS)
        self.assertIn("Aviso de correo de prueba", text)
        self.assertLess(text.index("Aviso de correo"), text.index("Yo empezaría"))

    def test_without_mail_note_nothing_changes(self):
        self.assertEqual(self.compose(""), self.compose(""))
        self.assertNotIn("correo", self.compose(""))


class RoutingTest(unittest.TestCase):
    def test_spoken_rules(self):
        for said in ("¿Tengo correo?", "revisa mi bandeja", "me ha llegado algo al correo", "dime los emails",
                     "¿tengo algún e-mail?", "mira el mail"):
            self.assertEqual(reglas.interpret(said, {}), {"do": "mail"}, said)
        for said in ("¿Cómo van mis candidaturas?", "¿me han contestado de las ofertas?",
                     "¿alguna respuesta de las empresas?"):
            self.assertEqual(reglas.interpret(said, {}), {"do": "applications"}, said)

    def test_existing_rules_are_not_stolen(self):
        self.assertEqual(reglas.interpret("¿tengo mensajes?", {})["do"], "notifications")
        self.assertEqual(reglas.interpret("¿qué tengo hoy?", {})["do"], "briefing")
        self.assertEqual(reglas.interpret("abre el correo", {})["do"], "web")

    def test_brain_tool(self):
        self.assertEqual(herramientas.to_intent("correo", {"que": "candidaturas"}, {}), {"do": "applications"})
        self.assertEqual(herramientas.to_intent("correo", {"que": "resumen"}, {}), {"do": "mail"})
        self.assertEqual(herramientas.to_intent("correo", {"que": None}, {}), {"do": "mail"})
        self.assertIn("correo", herramientas.SPOKEN_TOOLS)
        variants = herramientas.build_schema_local({"games": [], "apps": [], "devices": [], "actions": []})
        tool = next(v for v in variants["properties"]["acciones"]["items"]["anyOf"]
                    if v["properties"]["herramienta"]["enum"] == ["correo"])
        self.assertEqual(tool["properties"]["que"]["anyOf"][0]["enum"], ["resumen", "candidaturas"])
        self.assertEqual(herramientas.drop_empty([{"herramienta": "correo", "que": None}]),
                         [{"herramienta": "correo", "que": None}])


if __name__ == "__main__":
    unittest.main()
