"""Turns a spoken or typed Spanish sentence into an intent. Pure functions: the server executes the result."""
import difflib
import re
import unicodedata

UNITS = {"cero": 0, "un": 1, "uno": 1, "una": 1, "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7,
         "ocho": 8, "nueve": 9, "diez": 10, "once": 11, "doce": 12, "trece": 13, "catorce": 14, "quince": 15,
         "dieciseis": 16, "diecisiete": 17, "dieciocho": 18, "diecinueve": 19, "veinte": 20, "veintiuno": 21,
         "veintidos": 22, "veintitres": 23, "veinticuatro": 24, "veinticinco": 25, "veintiseis": 26,
         "veintisiete": 27, "veintiocho": 28, "veintinueve": 29, "treinta": 30, "cuarenta": 40, "cincuenta": 50,
         "sesenta": 60, "setenta": 70, "ochenta": 80, "noventa": 90, "cien": 100, "ciento": 100}

APP_WORDS = {
    "youtube": ["youtube", "yutub"], "spotify": ["spotify", "espotifai", "musica"], "discord": ["discord"],
    "browser": ["navegador", "google", "chrome", "internet"], "explorer": ["archivos", "explorador", "carpetas"],
    "desktop": ["escritorio"], "taskmgr": ["administrador de tareas", "tareas"], "settings": ["configuracion", "ajustes"],
    "calc": ["calculadora"], "steam": ["steam"], "gamebar": ["game bar", "barra de juego"],
}

HELP = ("Puedo: poner música, pausar, siguiente; subir o bajar el volumen (\"volumen 30\"); volumen por app "
        "(\"Discord al 20\"); cambiar la salida (\"pon los auriculares\"); abrir apps y juegos (\"abre Discord\", "
        "\"juega a Counter\"); buscar en Google o YouTube; escribir en el PC (\"escribe hola\"); recordatorios "
        "(\"recuérdame en 10 minutos la pizza\"); apagar o suspender el PC (también \"apaga en 30 minutos\"); "
        "y decirte la hora, qué suena o cómo va el PC.")


def norm(text):
    text = unicodedata.normalize("NFD", text.lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    text = re.sub(r"[¿?¡!.,;:\"]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def numbers_to_digits(text):
    # Dictation usually writes digits, but "treinta y cinco" or "media hora" also happen.
    text = re.sub(r"\bmedia hora\b", "30 minutos", text)
    text = re.sub(r"\buna hora y media\b", "90 minutos", text)
    words = text.split(" ")
    out, i = [], 0
    while i < len(words):
        w = words[i]
        if w in UNITS and not (w in ("un", "una") and i + 1 < len(words) and words[i + 1] not in
                               ("minuto", "minutos", "hora", "horas", "segundo", "segundos")):
            n = UNITS[w]
            if n >= 20 and n % 10 == 0 and i + 2 < len(words) and words[i + 1] == "y" and UNITS.get(words[i + 2], 99) < 10:
                n += UNITS[words[i + 2]]
                i += 2
            elif n == 100 and i + 1 < len(words) and UNITS.get(words[i + 1], 999) < 100:
                n += UNITS[words[i + 1]]
                i += 1
            out.append(str(n))
        else:
            out.append(w)
        i += 1
    return " ".join(out)


def seconds_in(text):
    m = re.search(r"(\d+)\s*(segundos?|seg|minutos?|min|horas?|h)\b", text)
    if not m:
        return None
    n, unit = int(m.group(1)), m.group(2)
    if unit.startswith("h"):
        return n * 3600
    if unit.startswith("min"):
        return n * 60
    return n


def percent_in(text):
    m = re.search(r"(\d{1,3})\s*(%|por ?ciento)?", text)
    return max(0, min(100, int(m.group(1)))) if m else None


def initials(name):
    return "".join(w[0] for w in re.findall(r"[a-z0-9]+", norm(name)) if w)


def best_match(query, items, key=lambda x: x, threshold=0.6):
    """Fuzzy match a spoken name against a list (games, apps, devices). Returns the item or None."""
    q = norm(query)
    if not q:
        return None
    best, score = None, 0.0
    for item in items:
        name = norm(key(item))
        compact = re.sub(r"[^a-z0-9]", "", name)
        ini = initials(key(item))
        if q == name or q == ini or q.replace(" ", "") == compact:
            s = 1.0
        elif len(q) >= 2 and " " not in q and ini.startswith(q) and len(ini) - len(q) <= 1:
            s = 0.95
        elif q in name or (len(name) > 3 and name in q):
            s = 0.9
        else:
            s = difflib.SequenceMatcher(None, q, name).ratio()
            qw = set(q.split())
            if qw and qw <= set(name.split()):
                s = max(s, 0.85)
        if s > score:
            best, score = item, s
    return best if score >= threshold else None


def strip_lead(text, words):
    for w in sorted(words, key=len, reverse=True):
        if text.startswith(w + " "):
            return text[len(w) + 1:].strip()
        if text == w:
            return ""
    return text


def drop_articles(text):
    return re.sub(r"^(el|la|los|las|a|al|en|de|del|un|una)\s+", "", text).strip()


def interpret(raw, ctx):
    """ctx: games [{appid, name}], apps [{app, name}] (audio sessions), devices [{id, name}], actions [{id, label}]."""
    original = raw.strip()
    text = numbers_to_digits(norm(raw))
    text = re.sub(r"^(oye|hey|eh|por favor|porfa)\s+", "", text)
    text = re.sub(r"\s+(por favor|porfa|porfavor)$", "", text)
    if not text:
        return {"say": "No te he oído. Prueba otra vez."}

    if re.search(r"\b(ayuda|que puedes hacer|que sabes hacer|comandos)\b", text):
        return {"say": HELP}

    # Typing must win over everything else: whatever comes after "escribe" is literal text.
    m = re.match(r"^(escribe|escribir|teclea)\s+(.+)$", text)
    if m:
        lead = re.match(r"^\s*\S+\s+", original)
        literal = original[lead.end():] if lead else m.group(2)
        return {"do": "type", "text": literal, "say": "Escrito."}

    m = re.match(r"^(recuerdame|avisame|recordatorio|temporizador|alarma|pon un temporizador|pon una alarma)\b(.*)$", text)
    if m:
        secs = seconds_in(text)
        if not secs:
            return {"say": "¿Dentro de cuánto? Por ejemplo: recuérdame en 10 minutos sacar la pizza."}
        what = re.sub(r"(en|dentro de|de)?\s*\d+\s*(segundos?|seg|minutos?|min|horas?|h)\b", "", m.group(2)).strip()
        what = re.sub(r"^(que|de|para)\s+", "", what).strip() or "Se acabó el tiempo"
        return {"do": "remind", "seconds": secs, "text": what[:120]}

    if re.search(r"\b(cancela|anula|borra|quita)\b.*\b(recordatorios?|temporizador(es)?|alarmas?)\b", text):
        return {"do": "cancel_reminders"}

    if re.search(r"\b(cancela|anula|para)\b.*\b(apagado|apagar|reinicio)\b", text):
        return {"do": "action", "id": "cancelshutdown", "say": "Apagado cancelado."}

    if re.search(r"\b(apaga|apagar)\b.*\b(pantalla|monitor)\b", text):
        return {"do": "action", "id": "monitoroff", "say": "Pantalla apagada."}

    if re.search(r"\b(apaga|apagar|apagate)\b", text) and not re.search(r"\b(micro|microfono|sonido|volumen|musica)\b", text):
        secs = seconds_in(text)
        if secs:
            return {"do": "shutdown_in", "seconds": secs, "confirm": "¿Apago el PC dentro de %s?" % human_time(secs),
                    "say": "Apagaré el PC en %s." % human_time(secs)}
        return {"do": "action", "id": "shutdown", "confirm": "¿Apago el PC? Tendrás 15 segundos para cancelarlo.", "say": "Apagando el PC en 15 segundos."}

    if re.search(r"\b(reinicia|reiniciar|reinicio)\b", text):
        return {"do": "action", "id": "restart", "confirm": "¿Reinicio el PC?", "say": "Reiniciando en 15 segundos."}

    if re.search(r"\b(buenas noches|me voy a (dormir|acostar|la cama)|me acuesto)\b", text):
        return {"do": "action", "id": "shutdown", "confirm": "Buenas noches. ¿Apago el PC?",
                "say": "Buenas noches. Apagando el PC en 15 segundos."}

    if re.search(r"\b(suspende|suspender|a dormir|duerme|hibernar?)\b", text):
        return {"do": "action", "id": "sleep", "confirm": "¿Suspendo el PC?", "say": "Suspendiendo el PC."}

    if re.search(r"\b(bloquea|bloquear)\b", text):
        return {"do": "action", "id": "lock", "say": "PC bloqueado."}

    if re.search(r"\b(que horas? es|la hora|dime la hora|hora es)\b", text) or re.match(r"^que horas?$", text):
        return {"do": "time"}
    if re.search(r"\b(que dia es|que fecha|dia es hoy)\b", text):
        return {"do": "date"}
    if re.search(r"\b(que suena|que cancion|que esta sonando|quien canta)\b", text):
        return {"do": "playing"}
    if re.search(r"\b(como va|como esta|estado|temperatura|rendimiento|cpu|ram|grafica|gpu)\b", text) and \
            not re.search(r"\b(abre|lanza)\b", text):
        return {"do": "status"}
    if re.search(r"\b(recordatorios|que tengo pendiente|alarmas)\b", text):
        return {"do": "reminders"}

    # Microphone before generic mute so "silencia el micro" does not mute the speakers.
    if re.search(r"\b(micro|microfono)\b", text):
        if re.search(r"\b(activa|enciende|abre|quita el silencio|desmutea|desilencia)\b", text):
            return {"do": "mic", "on": False, "say": "Micrófono activado."}
        if re.search(r"\b(silencia|mutea|apaga|desactiva|cierra|calla)\b", text):
            return {"do": "mic", "on": True, "say": "Micrófono silenciado."}
        return {"do": "mic", "toggle": True}

    # Output device: "pon los auriculares", "salida altavoces", "cambia el sonido a la tele".
    m = re.search(r"\b(?:salida|sonido por|sonido en|cambia (?:el sonido |la salida )?a|pasa(?: el sonido)? a|pon (?:el sonido en )?(?:los|las|el|la)?)\s*(.+)$", text)
    if m and ctx.get("devices"):
        dev = match_device(m.group(1), ctx["devices"])
        if dev:
            return {"do": "device", "id": dev["id"], "say": "Sonido por %s." % dev["label"]}

    # Per-app volume: "discord al 20", "baja spotify", "silencia discord".
    for app in ctx.get("apps", []):
        aname = norm(app["name"])
        if not aname or not re.search(r"\b%s\b" % re.escape(aname), text):
            continue
        if re.search(r"\b(silencia|mutea|calla)\b", text):
            return {"do": "app", "app": app["app"], "mute": True, "say": "%s silenciado." % app["name"]}
        if re.search(r"\b(quita el silencio|desmutea|desilencia|activa)\b", text):
            return {"do": "app", "app": app["app"], "mute": False, "say": "%s con sonido." % app["name"]}
        pct = percent_in(text)
        if pct is not None:
            return {"do": "app", "app": app["app"], "level": pct, "say": "%s al %d%%." % (app["name"], pct)}
        if re.search(r"\b(sube|mas alto|mas fuerte)\b", text):
            return {"do": "app", "app": app["app"], "delta": 15, "say": "Subo %s." % app["name"]}
        if re.search(r"\b(baja|mas bajo|mas flojo)\b", text):
            return {"do": "app", "app": app["app"], "delta": -15, "say": "Bajo %s." % app["name"]}

    if re.search(r"\b(volumen|sube|baja|mas alto|mas bajo|mas fuerte|mas flojo)\b", text) and \
            not re.search(r"\b(abre|busca)\b", text):
        pct = percent_in(text)
        if pct is not None and not re.search(r"\b(sube|baja)\b.*\b(un|en)\b", text):
            return {"do": "volume", "level": pct, "say": "Volumen al %d%%." % pct}
        step = pct if pct is not None else 10
        if re.search(r"\b(baja|mas bajo|mas flojo)\b", text):
            return {"do": "volume", "delta": -step, "say": "Bajo el volumen."}
        return {"do": "volume", "delta": step, "say": "Subo el volumen."}

    if re.search(r"\b(silencia|mutea|silencio|calla|quita el sonido)\b", text):
        return {"do": "mute", "on": True, "say": "Silenciado."}
    if re.search(r"\b(quita el silencio|desmutea|desilencia|activa el sonido)\b", text):
        return {"do": "mute", "on": False, "say": "Sonido activado."}

    if re.search(r"\b(siguiente|pasa(la)?|salta(la)?|otra cancion|la proxima)\b", text):
        return {"do": "action", "id": "next", "say": ""}
    if re.search(r"\b(anterior|atras|la de antes|repite)\b", text):
        return {"do": "action", "id": "prev", "say": ""}
    if re.search(r"^(pausa|pausar|para|parar|stop|quita la musica)$", text) or re.search(r"\b(pausa|pausar)\b", text):
        return {"do": "media", "play": False, "say": ""}
    if re.search(r"^(play|reproduce|reproducir|continua|sigue|dale|reanuda|pon (la )?musica|pon algo)$", text):
        return {"do": "media", "play": True, "say": ""}

    m = re.match(r"^(?:busca|buscar|googlea)\s+(?:en\s+)?youtube\s+(.+)$", text) or \
        re.match(r"^pon\s+en\s+youtube\s+(.+)$", text) or re.match(r"^(?:busca|buscar)\s+(.+)\s+en\s+youtube$", text)
    if m:
        return {"do": "search", "where": "youtube", "query": m.group(1), "say": "Buscando en YouTube."}
    m = re.match(r"^(?:busca|buscar|googlea|que es|quien es)\s+(?:en google\s+)?(.+)$", text)
    if m:
        return {"do": "search", "where": "google", "query": m.group(1), "say": "Buscando %s." % m.group(1)}

    if re.search(r"\b(captura|pantallazo)\b", text):
        return {"do": "action", "id": "gameshot", "say": "Captura hecha."}
    if re.search(r"\b(clip|guarda (lo|los) ultimo)\b", text):
        return {"do": "action", "id": "clip", "say": "Clip guardado."}
    if re.search(r"\b(graba|grabar|grabacion)\b", text):
        return {"do": "action", "id": "record", "say": "Grabación alternada."}
    if re.search(r"\b(recorte|recortar)\b", text):
        return {"do": "action", "id": "screenshot", "say": ""}

    wants_game = re.match(r"^(juega|jugar|quiero jugar|vamos a jugar|echa|echar)\b", text)
    target = strip_lead(text, ["abre", "abrir", "lanza", "lanzar", "ejecuta", "inicia", "arranca", "juega a",
                               "jugar a", "juega al", "jugar al", "juega", "jugar", "pon", "quiero jugar a",
                               "vamos a jugar a", "echa un", "echar un"])
    # A bare word with no verb only counts on a near-exact name: speech recognition turned "qué horas" into
    # "quedarás", which fuzzy-matched "Bloquear" and locked the PC.
    loose = 0.6 if target != text else 0.9
    target = drop_articles(target)
    if target:
        game = best_match(target, ctx.get("games", []), key=lambda g: g["name"], threshold=loose)
        for action_id, words in APP_WORDS.items():
            if any(re.search(r"\b%s\b" % re.escape(w), target) for w in words):
                if not game or norm(game["name"]) != target:
                    return {"do": "action", "id": action_id, "say": None}
        if game:
            return {"do": "game", "appid": game["appid"], "say": "Lanzando %s." % game["name"]}
        action = best_match(target, ctx.get("actions", []), key=lambda a: a["label"], threshold=loose)
        if action:
            return {"do": "action", "id": action["id"], "say": None}
        if wants_game:
            return {"say": "No encuentro %s entre tus juegos de Steam." % target}

    return {"say": "No te he entendido. Di \"ayuda\" para ver lo que sé hacer."}


def match_device(query, devices):
    q = norm(query)
    q = re.sub(r"^(los|las|el|la)\s+", "", q)
    kinds = {"headset": ["auricular", "cascos", "casco", "headset", "cabeza"],
             "monitor": ["tele", "television", "tv", "monitor", "pantalla", "hdmi"],
             "speaker": ["altavoz", "altavoces", "bafles", "speakers"],
             "pad": ["mando", "dualsense", "controller"]}
    for kind, words in kinds.items():
        if any(w in q for w in words):
            matches = [d for d in devices if d.get("kind") == kind]
            if len(matches) == 1:
                return matches[0]
            if matches:
                return best_match(q, matches, key=lambda d: d["label"]) or matches[0]
    return best_match(q, devices, key=lambda d: d["label"])


def human_time(secs):
    if secs >= 3600 and secs % 3600 == 0:
        h = secs // 3600
        return "%d hora%s" % (h, "" if h == 1 else "s")
    if secs >= 60:
        m = round(secs / 60)
        return "%d minuto%s" % (m, "" if m == 1 else "s")
    return "%d segundo%s" % (secs, "" if secs == 1 else "s")
