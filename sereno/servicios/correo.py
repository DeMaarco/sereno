"""Gmail for Jarvis: reads the inbox over IMAP (read-only), sorts what matters from the noise, follows job applications
and builds the spoken texts. Nothing here ever marks a message as read, moves it or deletes it."""
import datetime
import email
import email.errors
import email.header
import email.policy
import email.utils
import html.parser
import imaplib
import json
import os
import quopri
import re
import threading
import time
import unicodedata

from sereno.servicios import agenda
from sereno.windows import notificaciones


IMPORTANT = ("persona", "respuesta", "tramite", "seguridad")
MAX_BODY = 1500
FULL_LIMIT = 2_000_000
PARTIAL_BYTES = 20000
SILENT_DAYS = 21
MONTHS = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
          "noviembre", "diciembre"]
IMAP_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
NOT_CONFIGURED = ("El correo no está configurado: crea data/correo.json con tu usuario de Gmail y una contraseña "
                  "de aplicación de Google.")
ERRORS = {"auth": "Gmail no me deja entrar: revisa la contraseña de aplicación.",
          "red": "No consigo conectar con Gmail ahora mismo.",
          "imap": "Gmail me ha contestado algo que no entiendo.",
          "lento": "Gmail tarda demasiado en contestar; pregúntamelo en un minuto."}


class MailError(Exception):
    """kind: auth | red | imap."""

    def __init__(self, kind, detail=""):
        super().__init__("%s: %s" % (kind, detail) if detail else kind)
        self.kind = kind


def _n(text):
    text = unicodedata.normalize("NFD", (text or "").lower())
    return "".join(c for c in text if unicodedata.category(c) != "Mn")


def clean(text):
    """Zero-width characters (smartrecruiters puts them in subjects), emoji and extra whitespace out."""
    return notificaciones.clean(re.sub("[​-‏⁠﻿­]", "", text or ""))


# ---------------------------------------------------------------- credentials and IMAP

def load_credentials(path):
    """(user, app password) from data/correo.json, or None when it is missing or incomplete."""
    try:
        with open(path, encoding="utf-8-sig") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    user, key = data.get("usuario"), data.get("clave_app")
    return (user.strip(), key.replace(" ", "")) if isinstance(user, str) and isinstance(key, str) and user and key \
        else None


def _decode(value):
    try:
        return clean(str(email.header.make_header(email.header.decode_header(value or ""))))
    except (ValueError, LookupError, email.errors.HeaderParseError):
        # HeaderParseError is not a ValueError: one spam subject with broken base64 used to stop all mail fetching.
        return clean(value)


class _Text(html.parser.HTMLParser):
    SKIP = ("script", "style", "head")
    BREAK = ("br", "p", "div", "tr", "li", "td", "h1", "h2", "h3")

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts, self.skip = [], 0

    def handle_starttag(self, tag, attrs):
        self.skip += tag in self.SKIP
        if tag in self.BREAK:
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)


def html_to_text(source):
    parser = _Text()
    try:
        parser.feed(source)
        parser.close()
    except (ValueError, AssertionError):
        pass
    return clean(" ".join(parser.parts))


def body_from_message(raw):
    """Readable text (text/plain, else the HTML without tags) of a whole RFC 822 message, up to MAX_BODY."""
    msg = email.message_from_bytes(raw, policy=email.policy.default)
    part = msg.get_body(preferencelist=("plain", "html"))
    if part is None:
        return ""
    try:
        text = part.get_content()
    except (LookupError, ValueError, AttributeError):
        text = (part.get_payload(decode=True) or b"").decode("utf-8", "replace")
    if part.get_content_type() == "text/html":
        text = html_to_text(text)
    return clean(text)[:MAX_BODY]


def partial_body(raw):
    """Best effort on the first bytes of part 1 of a huge message: transfer encoding unknown, so only quoted-printable
    and HTML are undone."""
    if b"=3D" in raw or b"=\r\n" in raw:
        raw = quopri.decodestring(raw)
    text = raw.decode("utf-8", "replace")
    if re.search(r"<(html|body|div|p|table)\b", text, re.I):
        text = html_to_text(text)
    return clean(text)[:MAX_BODY]


def _flatten(data):
    """imaplib's FETCH answer -> (metadata text, literal bytes)."""
    meta, payload = [], b""
    for part in data or []:
        if isinstance(part, tuple):
            meta.append(part[0])
            payload += part[1]
        elif isinstance(part, bytes):
            meta.append(part)
    return b" ".join(meta).decode("latin-1"), payload


def _labels(meta):
    m = re.search(r"X-GM-LABELS \((.*?)\)(?: |$)", meta)
    if not m:
        return []
    found = re.findall(r'"((?:[^"\\]|\\.)*)"|(\S+)', m.group(1))
    return [(q or a).replace("\\\\", "").lstrip("\\").upper() for q, a in found]


def _iso(date_header):
    try:
        d = email.utils.parsedate_to_datetime(date_header)
    except (TypeError, ValueError, IndexError):
        return ""
    if d.tzinfo is None:
        d = d.replace(tzinfo=datetime.timezone.utc)
    return d.astimezone(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _search(conn, *criteria):
    try:
        typ, data = conn.uid("SEARCH", None, *criteria)
    except imaplib.IMAP4.error:
        return []
    return data[0].split() if typ == "OK" and data and data[0] else []


def _fetch_one(conn, uid, parts):
    typ, data = conn.uid("FETCH", uid, parts)
    if typ != "OK":
        raise imaplib.IMAP4.error("FETCH " + typ)
    return _flatten(data)


def fetch(user, password, days=3, imap=imaplib.IMAP4_SSL, host="imap.gmail.com", timeout=8, now=None, limit=80):
    """Inbox messages of the last days, newest first: [{id, from, name, subject, body, date, labels}].
    Read-only on purpose: EXAMINE-style select and BODY.PEEK only, so nothing is flagged as read."""
    now = now or datetime.datetime.now(datetime.timezone.utc)
    since = now - datetime.timedelta(days=days)
    conn = None
    try:
        conn = imap(host, timeout=timeout)
        try:
            conn.login(user, password)
        except imaplib.IMAP4.error as exc:
            raise MailError("auth", str(exc))
        typ, _ = conn.select("INBOX", readonly=True)
        if typ != "OK":
            raise MailError("imap", "SELECT " + typ)
        uids = _search(conn, "SINCE", "%02d-%s-%d" % (since.day, IMAP_MONTHS[since.month - 1], since.year))
        tabs = {}
        for tab in ("social", "promotions"):
            query = '"category:%s after:%s"' % (tab, since.strftime("%Y/%m/%d"))
            for uid in _search(conn, "X-GM-RAW", query):
                tabs.setdefault(uid, []).append("CATEGORY_" + tab.upper())
        out, with_labels = [], True
        for uid in uids[-limit:]:
            fields = "BODY.PEEK[HEADER.FIELDS (FROM SUBJECT DATE MESSAGE-ID)]"
            try:
                meta, head = _fetch_one(conn, uid, "(RFC822.SIZE %s%s)" % ("X-GM-LABELS " if with_labels else "", fields))
            except imaplib.IMAP4.error:
                if not with_labels:
                    raise
                with_labels = False
                meta, head = _fetch_one(conn, uid, "(RFC822.SIZE %s)" % fields)
            headers = email.message_from_bytes(head)
            name, address = email.utils.parseaddr(headers.get("From", ""))
            address = address.lower()
            if address == user.lower():
                continue
            size = re.search(r"RFC822\.SIZE (\d+)", meta)
            try:
                if size and int(size.group(1)) >= FULL_LIMIT:
                    body = partial_body(_fetch_one(conn, uid, "(BODY.PEEK[1]<0.%d>)" % PARTIAL_BYTES)[1])
                else:
                    body = body_from_message(_fetch_one(conn, uid, "(BODY.PEEK[])")[1])
            except (imaplib.IMAP4.error, ValueError):
                body = ""
            subject = _decode(headers.get("Subject", ""))
            date = _iso(headers.get("Date", ""))
            out.append({"id": (headers.get("Message-ID") or "").strip() or "%s|%s|%s" % (address, subject, date),
                        "from": address, "name": _decode(name), "subject": subject, "body": body, "date": date,
                        "labels": _labels(meta) + tabs.get(uid, [])})
        out.sort(key=lambda m: m["date"], reverse=True)
        return out
    except MailError:
        raise
    except imaplib.IMAP4.error as exc:
        raise MailError("imap", str(exc))
    except (OSError, EOFError) as exc:
        raise MailError("red", str(exc))
    finally:
        if conn is not None:
            try:
                conn.logout()
            except (imaplib.IMAP4.error, OSError, EOFError):
                pass


# ---------------------------------------------------------------- classification

NOISE_DOMAINS = ("linkedin.com", "revolut.com", "wetransfer.com", "discord.com", "discordapp.com", "spotify.com",
                 "steampowered.com", "paypal.com", "amazon.es", "amazon.com", "twitter.com", "x.com", "facebookmail.com")
SECURITY_DOMAINS = ("google.com", "accounts.google.com", "microsoft.com", "github.com", "apple.com")
AUTOMATED = re.compile(r"(no-?reply|do-?not-?reply|notification|notificacion|newsletter|mailer|invitations?|alerts?|"
                       r"digest|bounce|marketing|billing|^info$|^news$|^updates?$|^support$|^hello$|^hola$)")
RECRUITING = re.compile(r"(talent|seleccion|rrhh|recruit|reclut|careers|empleo)")
CODE = re.compile(r"\b(your code|verification code|codigo de (verificacion|seguridad|acceso)|tu codigo|"
                  r"one-?time|otp|codigo de un solo uso)\b")
SECURITY = re.compile(r"\b(alerta de seguridad|security alert|nuevo inicio de sesion|new sign-?in|inicio de sesion "
                      r"(sospechoso|nuevo)|actividad sospechosa|contrasena (cambiada|modificada)|se ha cambiado tu "
                      r"contrasena|cambio de contrasena|acceso no autorizado)\b")
APPOINTMENT = re.compile(r"\b(cita previa|resguardo de cita|cita del \d|tu cita|confirmacion de (tu )?cita)\b")
CONFIRMATION = re.compile(r"(se ha enviado tu solicitud|tu solicitud para el puesto|thank you for applying|"
                          r"gracias por (inscribirte|aplicar|postularte)|inscripcion correcta|hemos recibido tu "
                          r"candidatura|confirmacion (de )?(tu )?candidatura|candidatura recibida|application received|"
                          r"hemos recibido tu solicitud)")
OFFER = re.compile(r"(busca personal|necesita personal|nuevos empleos|esta contratando|podrias encajar|solicita ya|"
                   r"empleo guardado|empleos guardados|empleos que te podrian|empleos similares|empleos mas)")
REPLY_SUBJECT = re.compile(r"((actualizacion|novedades|estado|update|status).{0,25}(solicitud|candidatura|application)|"
                           r"(solicitud|candidatura|application).{0,25}(actualizacion|update|status)|"
                           r"about your application|tu solicitud (no|ha sido|fue))")
HIRING_SUBJECT = re.compile(r"(candidatura|solicitud|application|proceso de seleccion|puesto|posicion)")
HIRING = re.compile(r"(candidatura|proceso de seleccion|vacante|oferta de trabajo|oferta laboral|talent|talento|"
                    r"reclut|recruit|\bcv\b|curriculum|entrevista|rrhh|recursos humanos|posicion de)")
REJECTION = ("sin embargo", "no obstante", "no disponemos", "otros candidatos", "otros perfiles",
             "no ha sido seleccionad", "no continuar", "no seguiremos", "seguir adelante con otr", "en esta ocasion",
             "residas en", "lamentamos", "lamentablemente", "no hemos podido", "no encaja")
INTERVIEW = ("entrevista", "llamada", "llamarte", "te llamo", "disponibilidad", "videollamada")
GENERIC_NAME = re.compile(r"(linkedin|alertas?|google|departamento|seleccion|talent|rrhh|recursos|equipo|team|"
                          r"notific|portal|empleo|careers)", re.I)


def _address_parts(msg):
    address = (msg.get("from") or "").lower()
    local, _, domain = address.partition("@")
    return address, local, domain


def _in_domains(domain, domains):
    return any(domain == d or domain.endswith("." + d) for d in domains)


def is_automated(msg):
    _, local, domain = _address_parts(msg)
    return bool(AUTOMATED.search(local)) or _in_domains(domain, NOISE_DOMAINS)


def classify(msg, me=None):
    """persona | respuesta | candidatura | tramite | seguridad | oferta | ruido."""
    address, local, domain = _address_parts(msg)
    if me and address == me.lower():
        return "ruido"
    subject, body = _n(msg.get("subject")), _n(msg.get("body"))
    text = subject + " " + body
    labels = msg.get("labels") or []
    automated = is_automated(msg)
    recruiting = bool(RECRUITING.search(local)) and not AUTOMATED.search(local)

    if CODE.search(subject):
        return "ruido"
    if _in_domains(domain, SECURITY_DOMAINS) and SECURITY.search(subject):
        return "seguridad"
    if APPOINTMENT.search(subject) or "juntadeandalucia" in domain:
        return "tramite"
    if OFFER.search(subject) or address.startswith("jobalerts-"):
        return "oferta"
    rejected = any(p in text for p in REJECTION)
    if REPLY_SUBJECT.search(subject) or (automated and rejected and HIRING_SUBJECT.search(subject)):
        return "respuesta"
    if CONFIRMATION.search(subject) or CONFIRMATION.search(body[:400]):
        return "candidatura"
    hiring = bool(HIRING.search(text))
    if (automated or "CATEGORY_SOCIAL" in labels or "CATEGORY_PROMOTIONS" in labels) and not recruiting:
        return "ruido"
    return "respuesta" if recruiting or hiring else "persona"


def annotate(msgs, me=None):
    for m in msgs:
        m["kind"] = classify(m, me)
    return msgs


# ---------------------------------------------------------------- analysis

TIPOS = ["rechazo", "avance", "entrevista", "informativo", "otro"]
SCHEMA = {"type": "object", "additionalProperties": False, "required": ["tipo", "empresa", "puesto", "resumen"],
          "properties": {"tipo": {"type": "string", "enum": TIPOS},
                         "empresa": {"type": ["string", "null"]}, "puesto": {"type": ["string", "null"]},
                         "resumen": {"type": "string"}}}
SYSTEM = (
    "Lees correos de una persona que busca trabajo como desarrollador full stack y los resumes para decírselos en "
    "voz alta. Responde solo con el JSON pedido.\n"
    "tipo: rechazo si la empresa descarta la candidatura o no sigue adelante, aunque lo diga con educación (\"no "
    "disponemos de vacantes que se ajusten\", \"sin embargo, esta posición es híbrida y necesitamos que residas en\", \"conservaremos tu candidatura para el futuro\", "
    "\"necesitamos que residas en\", \"otros perfiles\"); avance si pasa a la siguiente fase; entrevista si propone o "
    "pide una llamada, una entrevista, un teléfono o disponibilidad; informativo si solo informa; otro si no encaja.\n"
    "empresa: la empresa que contrata o escribe (no la plataforma de empleo), null si no consta. puesto: el puesto, "
    "null si no consta.\n"
    "resumen: máximo 14 palabras, en español de España, en minúscula, sin sujeto, dirigido a \"ti\" y empezando por un "
    "verbo en tercera persona del singular: \"quiere llamarte para una entrevista\", \"te pide el "
    "teléfono para una llamada\", \"te envía la liquidación de diciembre\". Si es un rechazo, el resumen es solo el "
    "motivo, sin verbo introductorio: \"no hay vacantes para tu perfil\", \"necesitan a alguien que viva en "
    "Barcelona\". Las horas, tal como vienen (12:15). Sin saludos ni enlaces.")


def _words(text, n=14):
    return " ".join(text.split()[:n])


def _prompt(msg):
    return "De: %s <%s>\nAsunto: %s\nCuerpo: %s" % (msg.get("name", ""), msg.get("from", ""), msg.get("subject", ""),
                                                    (msg.get("body") or "")[:MAX_BODY])


def rules_analysis(msg):
    text = _n(msg.get("subject") + " " + msg.get("body"))
    subject = (msg.get("subject") or "").strip()
    if any(p in text for p in REJECTION):
        tipo, resumen = "rechazo", "no siguen adelante con tu candidatura"
    elif any(p in text for p in INTERVIEW):
        tipo, resumen = "entrevista", "quiere hablar contigo"
    else:
        tipo, resumen = "informativo", "te escribe: " + _words(subject, 9)
    return {"tipo": tipo, "empresa": None, "puesto": None, "resumen": resumen, "fuente": "reglas"}


def analyze(msg, llm=None):
    """Type, company, position and a short spoken summary of a message. llm(system, schema, prompt) -> dict; without
    it, or when it fails, simple phrase rules answer."""
    if llm:
        try:
            data = llm(SYSTEM, SCHEMA, _prompt(msg))
            resumen = clean(str(data.get("resumen") or ""))
            if data.get("tipo") in TIPOS and resumen:
                fallback = rules_analysis(msg)
                if data["tipo"] in ("informativo", "otro") and fallback["tipo"] == "rechazo":
                    # The small model sometimes reads a polite "sin embargo..." as plain information.
                    data = dict(data, tipo="rechazo")
                    resumen = fallback["resumen"]
                empresa = (data.get("empresa") or "").strip()
                return {"tipo": data["tipo"], "empresa": (empresa.title() if empresa.islower() else empresa) or None,
                        "puesto": (data.get("puesto") or "").strip() or None, "resumen": _words(resumen),
                        "fuente": "llm"}
        except Exception:
            pass
    return rules_analysis(msg)


class Analyses:
    """LLM analyses cached by message-id, so each mail costs one model call at most."""

    def __init__(self, path):
        self.path, self.data = path, {}
        try:
            with open(path, encoding="utf-8") as f:
                self.data = json.load(f)
        except (OSError, ValueError):
            pass

    def get(self, mid):
        return self.data.get(mid)

    def analyze(self, msg, llm=None):
        cached = self.data.get(msg["id"])
        if cached:
            return cached
        result = analyze(msg, llm)
        if result["fuente"] == "llm":
            self.data[msg["id"]] = result
            _write(self.path, self.data)
        return result


def _write(path, data):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- companies and dates

GENERIC_DOMAINS = {"gmail", "googlemail", "outlook", "hotmail", "yahoo", "icloud", "live", "msn", "proton", "protonmail"}
PLATFORMS = {"viterbit", "viterbit-mail", "smartrecruiters", "linkedin", "greenhouse", "lever", "workday",
             "teamtailor", "personio", "infojobs", "recruitee", "jobtoolz"}
GENDER = re.compile(r"\s*\(\s*[mfdxw]\s*/\s*[mfdxw](?:\s*/\s*[mfdxw])?\s*\)", re.I)
NAME = r"([A-ZÁÉÍÓÚÑ][\w.&\-]*(?: (?:[A-ZÁÉÍÓÚÑ][\w.&\-]*|de|del)){0,3})"


def when(msg):
    """Message date as a naive local datetime."""
    try:
        d = datetime.datetime.fromisoformat((msg.get("date") or "").replace("Z", "+00:00"))
    except ValueError:
        return datetime.datetime.min
    try:
        return d.astimezone().replace(tzinfo=None) if d.tzinfo else d
    except (OSError, OverflowError, ValueError):
        return datetime.datetime.min  # Windows' localtime() refuses dates before 1970 (spam with "Date: 1969")


def _day(msg):
    d = when(msg)
    return "" if d == datetime.datetime.min else d.date().isoformat()


def _title(text):
    return text.strip(" .:-") if text else None


def _tidy_position(text):
    return _title(GENDER.sub("", clean(text or ""))) or None


def company_key(name):
    t = _n(name)
    t = re.sub(r"\b(s\.?l\.?u?\.?|s\.?a\.?|iberia|group|grupo|spain|espana)(?=\W|$)", " ", t)
    return re.sub(r"[^a-z0-9]", "", t) or re.sub(r"[^a-z0-9]", "", _n(name))


def same_company(a, b):
    """Equal keys, or one a prefix of the other ("Cívica" / "Cívica Soft")."""
    ka, kb = company_key(a), company_key(b)
    return ka == kb or (min(len(ka), len(kb)) >= 4 and (ka.startswith(kb) or kb.startswith(ka)))


def _domain_name(address):
    labels = address.partition("@")[2].lower().split(".")
    base = labels[-2] if len(labels) >= 2 else labels[0]
    if base in ("com", "co", "org", "net") and len(labels) >= 3:
        base = labels[-3]
    return base.split("-")[0].capitalize()


def _person_name(msg):
    """First name of a human sender, or None for mailboxes and robots."""
    name = (msg.get("name") or "").strip()
    if not name or GENERIC_NAME.search(name) or re.search(r"\d", name) or is_automated(msg):
        return None
    first = name.split()[0]
    return first.capitalize() if first.isupper() or first.islower() else first


def _sender_company(msg):
    address = (msg.get("from") or "")
    local, _, domain = address.partition("@")
    base = _domain_name(address)
    name = (msg.get("name") or "").strip()
    if _person_name(msg) is None and name and not GENERIC_NAME.search(name) and not name.isupper():
        return name
    if base.lower() in PLATFORMS and "+" in local:
        return local.partition("+")[2].split("+")[0].capitalize()
    if base.lower() in GENERIC_DOMAINS or base.lower() in PLATFORMS:
        return None if _person_name(msg) else name or None
    return base


def _body_company(msg):
    text = msg.get("subject", "") + ". " + msg.get("body", "")
    for pattern in (r"formar parte de " + NAME, r"[Tt]alento de " + NAME, r"Desde " + NAME + r" agradecemos",
                    r"inter[eé]s en " + NAME + r"(?: y en| y | para)"):
        m = re.search(pattern, text)
        if m and m.group(1).lower() not in ("el", "la", "los", "las"):
            return m.group(1).strip()
    return None


def application_info(msg):
    """(company, position) of an application confirmation; either may be None."""
    subject, body = msg.get("subject", ""), msg.get("body", "")
    m = re.search(r"se ha enviado tu solicitud a (.+?)\.?$", subject, re.I)
    if m:
        return _title(m.group(1)), None
    m = re.search(r"tu solicitud para el puesto de (.+) en (.+?)\.?$", subject, re.I)
    if m:
        return _title(m.group(2)), _tidy_position(m.group(1))
    m = re.search(r"thank you for applying to (.+?)\.?$", subject, re.I)
    if m:
        puesto = re.search(r"en el puesto de (.+?)\.(?:\s|$)", body)
        return _title(m.group(1)), _tidy_position(puesto.group(1)) if puesto else None
    m = re.search(r"inscribirte a la posici[oó]n de (.+?) con (.+?)[!.]", body, re.I)
    if m:
        return _title(m.group(2)), _tidy_position(m.group(1))
    m = re.search(r"inscripci[oó]n correcta (?:portal web )?(.+)$", subject, re.I)
    if m:
        return _title(m.group(1)), None
    return _body_company(msg) or _sender_company(msg), None


def company_of(msg, analysis=None):
    return (analysis or {}).get("empresa") or _body_company(msg) or _sender_company(msg)


def _date_time(msg):
    text = msg.get("subject", "") + " " + msg.get("body", "")
    d = re.search(r"\b(\d{1,2})/(\d{1,2})/(\d{2,4})\b", text)
    day = None
    if d:
        year = int(d.group(3)) + (2000 if len(d.group(3)) == 2 else 0)
        try:
            day = datetime.date(year, int(d.group(2)), int(d.group(1)))
        except ValueError:
            pass
    t = re.search(r"\b(\d{1,2}):(\d{2})\b", msg.get("body", ""))
    at = datetime.time(int(t.group(1)), int(t.group(2))) if t and int(t.group(1)) < 24 and int(t.group(2)) < 60 \
        else None
    return day, at


# ---------------------------------------------------------------- application tracking

class Applications:
    """Job applications followed from the mail: [{empresa, puesto, estado, enviada, ultima}], estado = enviada |
    en_marcha | rechazada. Each message-id is applied once."""

    def __init__(self, path="data/candidaturas.json"):
        self.path, self.seen, self.items = path, set(), []
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            self.seen, self.items = set(data.get("seen", [])), data.get("items", [])
        except (OSError, ValueError):
            pass

    def exists(self):
        return os.path.exists(self.path)

    def save(self):
        _write(self.path, {"seen": sorted(self.seen), "items": self.items})

    def _find(self, empresa, puesto, strict):
        same = [a for a in self.items if same_company(a["empresa"], empresa)]
        if puesto:
            key = company_key(GENDER.sub("", puesto))
            for a in reversed(same):
                if a.get("puesto") and company_key(GENDER.sub("", a["puesto"])) == key:
                    return a
            blank = [a for a in same if not a.get("puesto")]
            if blank:
                return blank[-1]
            return None if strict or len(same) != 1 else same[0]
        open_ones = [a for a in same if a["estado"] != "rechazada"]
        return (open_ones or same or [None])[-1]

    def _touch(self, empresa, puesto, day, strict):
        found = self._find(empresa, puesto, strict)
        if found:
            found["ultima"] = max(found.get("ultima") or "", day)
            if puesto and not found.get("puesto"):
                found["puesto"] = puesto
        return found

    def apply(self, msg, kind, analysis=None):
        """Folds one message into the list; False when it was already applied."""
        mid = msg["id"]
        if mid in self.seen:
            return False
        # A rules guess (no model while gaming or with Ollama down) is not stored: the message is retried later.
        if kind in ("persona", "respuesta") and (analysis or {}).get("fuente") == "reglas":
            return False
        self.seen.add(mid)
        day = _day(msg)
        if kind == "candidatura":
            empresa, puesto = application_info(msg)
            if empresa and not self._touch(empresa, puesto, day, True):
                self.items.append({"empresa": empresa, "puesto": puesto, "estado": "enviada", "enviada": day,
                                   "ultima": day})
        elif kind in ("persona", "respuesta") and analysis:
            empresa = company_of(msg, analysis)
            if empresa:
                found = self._touch(empresa, analysis.get("puesto"), day, False)
                state = {"rechazo": "rechazada", "avance": "en_marcha", "entrevista": "en_marcha"}.get(analysis["tipo"])
                if found and state:
                    found["estado"] = state
                elif state:
                    self.items.append({"empresa": empresa, "puesto": analysis.get("puesto"), "estado": state,
                                       "enviada": None, "ultima": day})
        return True

    def apply_all(self, msgs, analyses):
        """Oldest first, so a rejection lands after the confirmation it answers."""
        changed = False
        for m in sorted(msgs, key=lambda m: m.get("date", "")):
            changed |= self.apply(m, m.get("kind") or classify(m), analyses.get(m["id"]))
        if changed or not self.exists():
            self.save()
        return changed

    def groups(self, now):
        out = {"en_marcha": [], "rechazada": [], "esperando": [], "sin_respuesta": []}
        for a in self.items:
            days = (now.date() - datetime.date.fromisoformat(a["ultima"])).days if a.get("ultima") else 0
            if a["estado"] == "enviada":
                out["sin_respuesta" if days >= SILENT_DAYS else "esperando"].append((a, days))
            else:
                out[a["estado"]].append((a, days))
        return out

    def open_count(self, now):
        g = self.groups(now)
        return len(g["en_marcha"]) + len(g["esperando"])


# ---------------------------------------------------------------- spoken texts

def _plural(n, one, many):
    return "%d %s" % (n, one if n == 1 else many)


def _join(parts):
    return parts[0] if len(parts) == 1 else "%s y %s" % (", ".join(parts[:-1]), parts[-1])


def _kind(m):
    return m.get("kind") or classify(m)


def _analysis(msg, analyses):
    return (analyses or {}).get(msg["id"]) or rules_analysis(msg)


def _spoken(text):
    text = re.sub(r"(?:\ba las? )?(\d{1,2}:\d{2})\s*h?\b", r"\1", re.sub(r"https?://\S+", "", text or ""))
    return agenda.speakable(text).strip(" .")


def _lower_first(text):
    return text[0].lower() + text[1:] if len(text) > 1 and text[1].islower() else text


def _lead(msg, empresa):
    person = _person_name(msg)
    if person and empresa:
        return "%s, de %s," % (person, empresa)
    return person or empresa or "Alguien"


def _spoken_date(day):
    return "%d de %s" % (day.day, MONTHS[day.month - 1])


def appointment_line(msg):
    org = re.search(r"\b[A-Z]{3,}\b", msg.get("subject", ""))
    what = "Cita del %s" % org.group(0) if org else "Cita"
    day, at = _date_time(msg)
    if not day:
        return "%s: te ha llegado el resguardo." % what
    return "%s el %s%s." % (what, _spoken_date(day), " " + agenda.spoken_time(at) if at else "")


def security_line(msg):
    return "Alerta de seguridad de %s: comprueba que fuiste tú." % _domain_name(msg.get("from", ""))


def _important_line(msg, analyses):
    kind = _kind(msg)
    if kind == "tramite":
        return appointment_line(msg)
    if kind == "seguridad":
        return security_line(msg)
    a = _analysis(msg, analyses)
    empresa = company_of(msg, a)
    resumen = _lower_first(_spoken(a["resumen"]))
    if a["tipo"] == "rechazo":
        return "%s te ha dado calabazas: %s." % (empresa or _lead(msg, None).rstrip(","), resumen)
    return "%s %s." % (_lead(msg, empresa), resumen)


def heads_up(msg, analysis=None):
    """One short line to say when something important arrives; None for the rest."""
    kind = _kind(msg)
    if kind not in IMPORTANT:
        return None
    if kind == "tramite":
        return "Ha llegado un trámite. " + appointment_line(msg)
    if kind == "seguridad":
        return "Ojo, " + security_line(msg)[0].lower() + security_line(msg)[1:]
    a = analysis or rules_analysis(msg)
    empresa = company_of(msg, a)
    if a["tipo"] == "rechazo":
        return "Ha contestado %s a tu candidatura, y no es un sí." % (empresa or _lead(msg, None).rstrip(","))
    return "Te ha escrito %s: %s." % (_lead(msg, empresa).rstrip(","), _lower_first(_spoken(a["resumen"])))


def catch_up(msgs, analyses):
    """What arrived during a game, for when it ends."""
    msgs = _ranked(msgs, analyses)
    lines = [heads_up(m, _analysis(m, analyses)) for m in msgs[:3]]
    extra = " Y %d más." % (len(msgs) - 3) if len(msgs) > 3 else ""
    return "Mientras jugabas: " + " ".join(l for l in lines if l) + extra


PRIORITY = ["entrevista", "avance", "rechazo", "tramite", "seguridad"]


def _rank(msg, analyses):
    kind = _kind(msg)
    key = _analysis(msg, analyses)["tipo"] if kind in ("persona", "respuesta") else kind
    return PRIORITY.index(key) if key in PRIORITY else len(PRIORITY)


def _ranked(msgs, analyses):
    """Most important first (interview, advance, rejection, appointment, security, the rest), newest first among
    equals, and one entry per company: a rejection hides the acknowledgement of the same application."""
    out = []
    # Sorted on the datetime itself: datetime.min (no usable Date) has no .timestamp() on Windows, and that error
    # made the mail announcer fail every 15 s until a restart.
    for m in sorted(sorted(msgs, key=when, reverse=True), key=lambda m: _rank(m, analyses)):
        company = company_of(m, _analysis(m, analyses)) if _kind(m) in ("persona", "respuesta") else None
        if company and any(c and same_company(c, company) for _, c in out):
            continue
        out.append((m, company))
    return [m for m, _ in out]


def _since(items, start):
    return sorted((m for m in items if when(m) >= start), key=when, reverse=True)


def _counts(recent):
    n = {k: sum(_kind(m) == k for m in recent) for k in ("oferta", "candidatura", "ruido")}
    offers = [m for m in recent if _kind(m) == "oferta"]
    of_linkedin = offers and all("linkedin" in m.get("from", "") for m in offers)
    return n, " de LinkedIn" if of_linkedin else ""


def spoken_summary(items, analyses, now, hours=24):
    """"¿Tengo correo?": what matters first (up to three), then how much noise there is."""
    recent = _since(items, now - datetime.timedelta(hours=hours))
    important = _ranked([m for m in recent if _kind(m) in IMPORTANT], analyses)
    n, source = _counts(recent)
    if not recent:
        span = "en las últimas 24 horas" if hours <= 24 else "en los últimos %d días" % (hours // 24)
        return "No ha llegado nada %s. Qué paz." % span
    count = []
    if n["oferta"]:
        count.append(_plural(n["oferta"], "oferta", "ofertas") + source)
    if n["candidatura"]:
        count.append(_plural(n["candidatura"], "confirmación de candidatura", "confirmaciones de candidatura"))
    if not important:
        if n["ruido"]:
            count.append(_plural(n["ruido"], "de relleno", "de relleno"))
        return "Nada que merezca tu atención: %s." % _join(count)
    if n["ruido"]:
        count.append(_plural(n["ruido"], "correo de ruido", "correos de ruido") + " que no te voy a leer")
    tail = "Además, %s." % _join(count) if count else ""
    shown = min(3, len(important))
    while True:
        lines = [_important_line(m, analyses) for m in important[:shown]]
        if shown < len(important):
            rest = len(important) - shown
            lines.append("Y una más importante." if rest == 1 else "Y %d más importantes." % rest)
        text = " ".join(lines + ([tail] if tail else []))
        if len(text) <= 450 or shown <= 1:
            return text[:450]
        shown -= 1


def briefing_line(items, analyses, apps, now):
    """One short sentence for the morning briefing: what matters since yesterday 00:00 plus the open applications."""
    start = datetime.datetime.combine(now.date() - datetime.timedelta(days=1), datetime.time(0))
    important = _ranked([m for m in _since(items, start) if _kind(m) in IMPORTANT], analyses)
    if not important:
        return ""
    line = _important_line(important[0], analyses)
    if len(important) > 1:
        rest = len(important) - 1
        line = "%s, y hay %s más en el correo." % (line.rstrip("."), "1 cosa" if rest == 1 else "%d cosas" % rest)
    open_apps = apps.open_count(now) if apps else 0
    extra = " Tienes %s." % _plural(open_apps, "candidatura abierta", "candidaturas abiertas") if open_apps else ""
    for text in (line + extra, line):
        if len(text) <= 170:
            return text
    return line[:170].rsplit(" ", 1)[0].rstrip(",;:") + "."


def applications_summary(apps, now):
    """"¿Cómo van mis candidaturas?"."""
    g = apps.groups(now)
    total = sum(len(v) for v in g.values())
    if not total:
        return "No tengo ninguna candidatura apuntada: o no has aplicado a nada o no me lo has contado."
    parts = []
    if g["en_marcha"]:
        names = _join([a["empresa"] for a, _ in g["en_marcha"][:3]])
        parts.append("%d en marcha (con %s)" % (len(g["en_marcha"]), names))
    if g["rechazada"]:
        parts.append(_plural(len(g["rechazada"]), "rechazada", "rechazadas"))
    if g["esperando"]:
        parts.append("%d esperando" % len(g["esperando"]))
    if g["sin_respuesta"]:
        parts.append("%d sin respuesta" % len(g["sin_respuesta"]))
    text = "Llevas %s: %s." % (_plural(total, "candidatura", "candidaturas"), _join(parts))
    waiting = g["esperando"] + g["sin_respuesta"]
    if waiting:
        a, days = max(waiting, key=lambda x: x[1])
        if days >= 3:
            text = text[:-1] + "; la que más lleva callada es %s, %d días." % (a["empresa"], days)
    return text[:400]


# ---------------------------------------------------------------- shared state

class Mailbox:
    """What the server keeps in memory: the last fetch, the analyses and the applications, behind a lock."""

    def __init__(self, data_dir):
        self.lock = threading.Lock()
        self.busy = threading.Lock()
        self.apps = Applications(os.path.join(data_dir, "candidaturas.json"))
        self.analyses = Analyses(os.path.join(data_dir, "correo-analisis.json"))
        self.items, self.at, self.error, self.known = [], 0.0, None, None

    def refresh(self, fetcher, llm=None, me=None):
        """fetcher(days) -> messages. Returns the important messages not seen before; nothing on the first cycle."""
        days = 3 if self.apps.exists() else 30
        try:
            msgs = annotate(fetcher(days), me)
        except MailError as exc:
            with self.lock:
                self.error = exc.kind
            raise
        for m in msgs:
            if m["kind"] in ("persona", "respuesta"):
                self.analyses.analyze(m, llm)
        with self.lock:
            analyses = {m["id"]: self._analysis(m) for m in msgs if m["kind"] in ("persona", "respuesta")}
            self.apps.apply_all(msgs, analyses)
            ids = {m["id"] for m in msgs}
            new = [m for m in msgs if m["id"] not in (self.known or ()) and m["kind"] in IMPORTANT] \
                if self.known is not None else []
            self.known = (self.known or set()) | ids
            self.items, self.at, self.error = msgs, time.time(), None
        return new

    def _analysis(self, msg):
        return self.analyses.get(msg["id"]) or analyze(msg, None)

    def analyses_for(self, msgs):
        with self.lock:
            return {m["id"]: self._analysis(m) for m in msgs}

    def ensure(self, fetcher, llm=None, me=None, max_age=300, wait=8):
        """Refreshes in a thread when the state is older than max_age and waits up to `wait` seconds for it."""
        if time.time() - self.at <= max_age:
            return

        def run():
            with self.busy:
                if time.time() - self.at > max_age:
                    try:
                        self.refresh(fetcher, llm, me)
                    except MailError:
                        pass

        t = threading.Thread(target=run, daemon=True)
        t.start()
        t.join(wait)
