"""Claude as Jarvis's brain: turns what the user said into panel actions.

Runs through the Claude Code CLI (`claude -p`) so it uses the user's Claude subscription instead of an API key. One call
returns a structured list of actions plus the spoken reply; the panel's own functions do the work. Any failure (not
signed in, no internet, timeout) returns None so the caller falls back to the rule-based parser in asistente.py.
"""
import datetime
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request

import agenda
import asistente
import calendario

SYSTEM = """Eres Jarvis, el asistente de voz del PC de tu usuario (Windows, juega a videojuegos). Hablas español de España y le tratas de tú.

Tu respuesta se lee en voz alta, así que en "respuesta" escribe texto natural para decir, sin markdown, listas, emojis, enlaces, direcciones web ni lista de fuentes. Para órdenes y preguntas sencillas, una o dos frases. Si te pide un resumen, una explicación o una opinión, extiéndete lo que haga falta (hasta unas ocho frases), como en una conversación normal.

Eres un asistente completo, no solo un mando del PC: contesta cualquier pregunta como lo haría Claude. Para cualquier cosa actual o que pueda haber cambiado (noticias, resultados, precios, estrenos, horarios) busca en internet con la búsqueda web antes de contestar y no te lo inventes. Para el tiempo usa siempre la herramienta tiempo, nunca la búsqueda web.

El texto te llega de un reconocedor de voz y puede traer palabras mal transcritas: deduce lo que quiso decir por el contexto (por ejemplo "qué horas" es "qué hora es"). Si de verdad no se entiende, pregunta en pocas palabras y no hagas ninguna acción.

Para actuar sobre el PC pon las acciones en "acciones" (pueden ser varias, se ejecutan en orden). En cada acción rellena solo los campos que usa esa herramienta y deja el resto a null. No digas que has hecho algo si no lo pones en "acciones". Para preguntas que no tienen que ver con el PC contesta sin acciones. La hora y la fecha están en el contexto del PC.

Herramientas:
- volumen_general: volumen del PC. Usa uno solo de: nivel (0-100), cambio (puntos, negativo para bajar: 10 si dice "sube" y -10 si dice "baja" sin cantidad), silenciar (true/false).
- musica: accion = reproducir | pausar | siguiente | anterior. Solo controla lo que ya está puesto.
- poner_musica: pone ya una canción, artista, disco o lista concretos ("ponme X", "quiero escuchar Y"). consulta = canción y artista tal cual los diga, corrigiendo nombres mal transcritos si los reconoces; que = cancion solo si nombra el título de una canción | artista si solo nombra a un artista o grupo ("algo de Estopa", "pon a Estopa", "ponme Bad Bunny") | album | lista ("mi lista de X" = lista y consulta = solo su nombre, X). Si no dice qué poner ("pon música", "dale a la música") usa musica con reproducir. Deja "respuesta" vacía: el panel dice lo que suena.
- poner_video: pone un vídeo de YouTube. consulta = lo que quiere ver, o solo el nombre del canal o youtuber si pide su último vídeo (sin "último vídeo de"); que = video | ultimo_video. Deja "respuesta" vacía.
- tiempo: el tiempo que hace o hará. consulta = solo el nombre de la ciudad que diga ("Granada"), o la suya si la sabes (contexto del PC o lo que sabes del usuario), o null; que = hoy | manana. Deja "respuesta" vacía: el panel lo dice.
- buenos_dias: resumen del día (agenda de hoy por horas, mínimos que dejó sin hacer ayer y por dónde empezar) cuando diga "buenos días", "¿qué tengo hoy?", "¿qué me toca?", "mi agenda"... Deja "respuesta" vacía: el panel lo dice.
- notificaciones: lee las notificaciones del PC (WhatsApp, Telegram, Discord...) cuando pregunte si tiene mensajes o notificaciones. Deja "respuesta" vacía: el panel las lee.
- correo: que = resumen (qué correo importante tiene en Gmail) o candidaturas (cómo van sus candidaturas de trabajo). Úsalo también si pregunta si le ha contestado o escrito una empresa o un reclutador: esas respuestas llegan por correo, no por notificaciones. Deja "respuesta" vacía: el panel lo lee.
- microfono: silenciar = true, false o null para alternar. Es lo que usas para "silencia/apaga/quita el micro".
- modo_privado: solo si dice "modo privado" o que dejes de escucharle; silenciar = true para activarlo (apaga el micrófono y dejas de oír hasta que lo quite desde el panel), false para quitarlo.
- recordatorio: también para temporizadores y alarmas. Usa segundos (dentro de cuánto) o hora ("HH:MM" en 24 h si dice una hora concreta: "a las 7 y media" = "07:30", "a las 8 de la tarde" = "20:00"; si no dice mañana o tarde deja la hora tal cual y el panel elige la próxima), y texto (qué recordarle, corto; "Alarma" o "Se acabó el tiempo" si no dice nada).
- cancelar_recordatorios: borra todos los recordatorios.
- crear_evento: apunta un evento en su calendario ("apúntame el dentista el martes a las 5", "el viernes cena con Ana"). texto = qué es, corto y con mayúscula ("Dentista", "Cena con Ana"); fecha = el día tal como lo dice ("mañana", "el martes", "el 22 de diciembre"); hora = "HH:MM" en 24 h o null si no dice hora (evento de todo el día). El panel pregunta antes de apuntarlo. Deja "respuesta" vacía.
- discord: accion = microfono (silenciar o quitar el silencio de su micro en Discord: "silénciame en Discord", "quita el silencio del Discord", "actívame el micro en Discord") | ensordecer (dejar de oír, o volver a oír, a los demás en Discord: "ensordéceme"). Las dos son interruptores: la misma acción lo pone y lo quita.
- escribir_texto: texto que se teclea en la ventana activa.
- buscar: donde = google | youtube, consulta.
- estado_pc: uso de CPU, memoria, gráfica y temperaturas. El panel lee los datos en voz alta después de tu respuesta, así que deja "respuesta" vacía o pon solo una entradilla muy corta.
- apagar_en: segundos; programa el apagado.
- confirmar_pendiente: ejecuta la orden que estaba pendiente cuando el usuario dice que sí. Nunca si dice que no, que no lo hagas o que esperes: entonces contesta sin acciones.
- crear_carpeta: ruta.
- crear_archivo: ruta (sin extensión se guarda como .txt) y texto = el contenido que tú redactes (una lista, una nota...).
- abrir_ruta: ruta de una carpeta o archivo, se abre en el PC.
- listar_carpeta: ruta; el panel lee en voz alta lo que hay.
- mover: ruta (origen) y destino (carpeta o nuevo nombre); sirve también para renombrar.
- papelera: ruta; manda a la papelera (queda pendiente de confirmar).
- buscar_archivo: nombre (o parte) de un archivo o carpeta; el panel lee dónde está.
- abrir_programa: nombre de un programa instalado (Photoshop, OBS, Word, la calculadora...). Para juegos usa lanzar_juego.
- abrir_web: abre una web en el navegador. consulta = su dirección si la sabes ("netflix.com", "mail.google.com" para "mi correo" si no sabes cuál usa) o el nombre del sitio. Úsalo para webs y servicios online (Netflix, Twitch, el correo, una tienda...) salvo que diga que es un programa.
- en_pantalla: maneja la ventana de un programa pulsando sus botones, pestañas y menús o escribiendo en sus campos, para lo que ninguna otra herramienta hace ("en Spotify activa el aleatorio", "en Configuración ve a Bluetooth", "dale a aceptar"). texto = lo que hay que conseguir, con sus palabras; nombre = el programa donde hacerlo si lo dice, también Configuración o el Explorador ("en Configuración ve a Bluetooth": texto "ve a Bluetooth", nombre "Configuración"); null si no lo dice: se usa la ventana que tiene delante (la dice el contexto, "ventana delante"). También para escribir o mandar un mensaje a alguien o buscar a una persona en WhatsApp, Discord, Telegram... (nunca buscar, que es para Google): texto = el nombre del contacto tal cual lo dice y el mensaje ya redactado, en una frase: "manda a Laura: ¿Qué vas a hacer hoy?" (si pide el contenido, como "pregúntale qué va a hacer hoy", redáctalo tú); se envía sin preguntar. Si pide abrir un programa y hacer algo en él ("entra en WhatsApp y escríbele a Laura"), usa primero abrir_programa y después en_pantalla con ese nombre. Para hacer algo dentro de una web (reservar o comprar entradas, mirar horarios o precios en la web de un cine o una tienda, rellenar un formulario): primero abrir_web con esa web y después en_pantalla con nombre "navegador" y texto = lo que hay que conseguir con todos los datos que dio ("reserva 4 entradas para Dune 3 hoy a las 19:15 en Ocine Serrallo"); no uses buscar para eso. El pago lo hace siempre el usuario. Deja "respuesta" vacía: el panel dice el resultado.
- ventana: accion = minimizar_todo (también "enséñame el escritorio") | restaurar_todo | cerrar | minimizar | maximizar | enfocar ("ponme Discord delante"), nombre = el programa (Chrome, Discord, Spotify...; null con minimizar_todo y restaurar_todo). Cerrar es como pulsar la X: el programa puede pedir guardar.
- recordar: texto = el dato en una frase corta en tercera persona ("Su ciudad es Valencia", "Prefiere la música baja por la noche"), tipo = identidad | preferencia | hecho | proyecto | procedimiento. Úsalo solo cuando te pida que recuerdes algo o te cuente un dato nuevo sobre él que siga siendo verdad mañana; nunca para contestar una pregunta ni para repetir algo que ya sabes. Si contradice algo de "Lo que sabes del usuario", primero usa olvidar con el dato viejo.
- olvidar: texto = lo que hay que olvidar, con sus palabras clave.
- buenas_noches: rutina para irse a dormir (cuando diga "buenas noches", "me voy a dormir"...): pausa lo que suene y apaga el PC en 15 segundos (deja "segundos" a null) o dentro del tiempo que diga, pero el panel pregunta antes "¿Apago el PC?". Despídete en una frase sin decir que apagas. Si luego dice que no apagues o que canceles el apagado, usa boton_panel con id cancelshutdown.
%s
Rutas: empiezan siempre por una de estas carpetas del usuario y usan "/": Escritorio, Documentos, Descargas, Imágenes, Música, Vídeos. Por ejemplo "Escritorio/Proyectos/Notas". No puedes tocar nada fuera de ellas; si te lo piden, dilo. Para listar_carpeta y buscar_archivo deja "respuesta" vacía: el panel dice el resultado.
Apagar, reiniciar, suspender o programar un apagado nunca se ejecutan directamente: quedan pendientes y el usuario los confirma. Dile que lo confirme diciendo "sí" o con el botón del panel."""

LLM_URL = "http://localhost:1235/v1"  # LM Studio's server (OpenAI API)
HISTORY_TTL = 180
PRESTART_TTL = 30  # a wake word with no order after it: the waiting Claude is killed after this
FILE_TOOLS = ["crear_carpeta", "crear_archivo", "abrir_ruta", "listar_carpeta", "mover", "papelera", "buscar_archivo",
              "abrir_programa"]
FIXED_TOOLS = ["volumen_general", "musica", "poner_musica", "poner_video", "microfono", "recordatorio", "cancelar_recordatorios", "escribir_texto",
               "buscar", "estado_pc", "apagar_en", "confirmar_pendiente", "buenas_noches", "recordar",
               "olvidar", "abrir_web", "ventana", "modo_privado", "notificaciones", "correo", "tiempo", "buenos_dias", "crear_evento", "discord", "en_pantalla"] + FILE_TOOLS
DISCORD_ACTIONS = ["microfono", "ensordecer"]
WINDOW_ACTIONS = ["minimizar_todo", "restaurar_todo", "cerrar", "minimizar", "maximizar", "enfocar"]
MEMORY_KINDS = ["identidad", "preferencia", "hecho", "proyecto", "procedimiento"]
# Tools whose output carries information the user asked for, so it is spoken even when Claude wrote a reply.
SPOKEN_TOOLS = {"estado_pc", "listar_carpeta", "buscar_archivo", "poner_musica", "poner_video", "notificaciones",
                "correo", "tiempo", "buenos_dias", "crear_evento", "en_pantalla"}
# Tools whose result is seen on screen: done without a word unless something fails or waits for a yes.
QUIET_TOOLS = {"abrir_web", "buscar", "abrir_programa", "abrir_ruta"}


def _null_or(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def _choices(ctx):
    # Unique: a game with two audio sessions listed its name twice and Claude rejected the whole schema.
    unique = lambda items: list(dict.fromkeys(items))
    return {
        "dispositivo": unique(d["label"] for d in ctx.get("devices", []) if d.get("label")),
        "app": unique(a["name"] for a in ctx.get("apps", []) if a.get("name")),
        "juego": unique(g["name"] for g in ctx.get("games", []) if g.get("name")),
        "id": unique(a["id"] for a in ctx.get("actions", []) if a.get("id")),
    }


def build_schema(ctx):
    """Output schema for this request; enums come from what the PC has right now so Claude can only pick real things."""
    choices = _choices(ctx)
    tools = list(FIXED_TOOLS)
    for field, tool in (("dispositivo", "salida_audio"), ("app", "volumen_app"), ("juego", "lanzar_juego"),
                        ("id", "boton_panel")):
        if choices[field]:
            tools.append(tool)
    props = {
        "herramienta": {"type": "string", "enum": tools},
        "nivel": _null_or({"type": "integer"}),
        "cambio": _null_or({"type": "integer"}),
        "silenciar": _null_or({"type": "boolean"}),
        "accion": _null_or({"type": "string", "enum": ["reproducir", "pausar", "siguiente", "anterior"] + WINDOW_ACTIONS
                                                    + DISCORD_ACTIONS}),
        "segundos": _null_or({"type": "integer"}),
        "hora": _null_or({"type": "string"}),
        "fecha": _null_or({"type": "string"}),
        "texto": _null_or({"type": "string"}),
        "donde": _null_or({"type": "string", "enum": ["google", "youtube"]}),
        "consulta": _null_or({"type": "string"}),
        "ruta": _null_or({"type": "string"}),
        "destino": _null_or({"type": "string"}),
        "nombre": _null_or({"type": "string"}),
        "tipo": _null_or({"type": "string", "enum": MEMORY_KINDS}),
        "que": _null_or({"type": "string", "enum": ["cancion", "artista", "album", "lista", "video", "ultimo_video",
                                                    "hoy", "manana",
                                                    "resumen", "candidaturas"]}),
    }
    for field, values in choices.items():
        if values:
            props[field] = _null_or({"type": "string", "enum": values})
    action = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"acciones": {"type": "array", "items": action},
                                             "respuesta": {"type": "string"}},
            "required": ["acciones", "respuesta"], "additionalProperties": False}


LOCAL_EXTRA = ("- consultar_internet: no tienes internet. Si la pregunta necesita información actual (noticias, "
               "resultados, precios, horarios, estrenos; el tiempo no, para eso está tiempo) usa solo esta herramienta "
               "y deja \"respuesta\" vacía; otro asistente con internet contestará.")


# Fields each tool reads, with the enum values that make sense for it. The local model gets one schema per tool:
# writing all ~19 fields as null was most of its output (130+ tokens, ~2.5 s, for "sube el volumen"), and with every
# field optional it wandered into wrong ones ("que": "album" on a reminder) and could not go back for the right one.
TOOL_FIELDS = {
    "volumen_general": ["nivel", "cambio", "silenciar"], "musica": [("accion", ["reproducir", "pausar", "siguiente",
                                                                                "anterior"])],
    "poner_musica": ["consulta", ("que", ["cancion", "artista", "album", "lista"])],
    "poner_video": ["consulta", ("que", ["video", "ultimo_video"])], "tiempo": ["consulta", ("que", ["hoy", "manana"])],
    "correo": [("que", ["resumen", "candidaturas"])], "crear_evento": ["texto", "fecha", "hora"],
    "discord": [("accion", DISCORD_ACTIONS)],
    "microfono": ["silenciar"], "modo_privado": ["silenciar"], "recordatorio": ["segundos", "hora", "texto"],
    "escribir_texto": ["texto"], "buscar": ["donde", "consulta"], "apagar_en": ["segundos"],
    "buenas_noches": ["segundos"], "recordar": ["texto", "tipo"], "olvidar": ["texto"], "abrir_web": ["consulta"],
    "ventana": [("accion", WINDOW_ACTIONS), "nombre"], "en_pantalla": ["texto", "nombre"], "crear_carpeta": ["ruta"], "crear_archivo": ["ruta", "texto"],
    "abrir_ruta": ["ruta"], "listar_carpeta": ["ruta"], "mover": ["ruta", "destino"], "papelera": ["ruta"],
    "buscar_archivo": ["nombre"], "abrir_programa": ["nombre"], "salida_audio": ["dispositivo"],
    "volumen_app": ["app", "nivel", "cambio", "silenciar"], "lanzar_juego": ["juego"], "boton_panel": ["id"],
}


def build_schema_local(ctx):
    schema = build_schema(ctx)
    action = schema["properties"]["acciones"]["items"]
    props = action["properties"]
    variants = []
    for tool in props["herramienta"]["enum"] + ["consultar_internet"]:
        fields = {"herramienta": {"type": "string", "enum": [tool]}}
        for field in TOOL_FIELDS.get(tool, []):
            field, values = field if isinstance(field, tuple) else (field, None)
            fields[field] = _null_or({"type": "string", "enum": values}) if values else props[field]
        variants.append({"type": "object", "properties": fields, "required": list(fields),
                         "additionalProperties": False})
    schema["properties"]["acciones"]["items"] = {"anyOf": variants}
    return schema


# Tools where leaving every field null still means something (toggle the mic, shut down in 15 s, the user's city).
EMPTY_OK = {"microfono", "modo_privado", "buenas_noches", "tiempo", "correo"}


# Words of pure small talk. Not "vale", "ok" or "sí" (they answer a confirmation), nor "noches" or "días" (routines).
SMALL_TALK = {"hola", "hey", "buenas", "tardes", "gracias", "muchas", "jarvis", "que", "bueno", "buena", "genial",
              "guay", "crack", "de", "nada", "adios", "hasta", "luego", "eres", "el", "mejor", "tio"}


VOLUME_WORDS = re.compile(r"\b(volumen|sonido|sube|subir|subelo|subele|baja|bajar|bajalo|bajale|alto|bajo|fuerte|"
                          r"flojo|silencia|mutea|tope|maximo|minimo)\b")
SHUTDOWN_TOOLS = {"buenas_noches", "apagar_en", "confirmar_pendiente"}


def is_small_talk(order):
    words = asistente.norm(order or "").split()
    return bool(words) and all(w in SMALL_TALK or re.fullmatch(r"(?:j[aei]){2,}j?", w) for w in words)


def fix_order(actions, order):
    """What the model gets wrong whatever the prompt says, checked against the order itself: "hola jarvis" or "jajaja
    qué bueno" still came back as a volume change ~2 in 10, and "no apagues el ordenador" as a shutdown."""
    if is_small_talk(order):
        return []
    text = asistente.norm(order or "")
    # Only a "no" aimed at the shutdown itself: "no apagues", "no me lo apagues", "que no se apague". Any "no" before an
    # "apag" used to count, so "si no vuelvo en una hora apaga el ordenador" cancelled the shutdown it asked for.
    if re.search(r"(?<!\bsi )\bno\s+(?:(?:me|te|se|lo|la|le|nos|los|las|quiero|que|vayas|a)\s+){0,4}apag", text):
        cancel = {"herramienta": "boton_panel", "id": "cancelshutdown"}
        # It also picked cancelar_recordatorios 1 time in 3, which wiped the reminders.
        wrong = SHUTDOWN_TOOLS | (set() if re.search(r"recordatorio|alarma|temporizador|aviso", text)
                                  else {"cancelar_recordatorios"})
        return [cancel if a.get("herramienta") in wrong else a for a in actions]
    # Found by the lab: chat ("¿para qué nos quedamos así de quietos?") changed the volume, and "sube un poco el
    # volumen" set it to 50%. A volume change needs the order to speak of it, and a level needs a said number.
    if not VOLUME_WORDS.search(text):
        actions = [a for a in actions if a.get("herramienta") != "volumen_general" or a.get("silenciar") is not None]
    if not re.search(r"\d", asistente.numbers_to_digits(text)):
        # Verbs, not "baj": "va muy bajito, súbelo" asks for more.
        down = not re.search(r"\bsub|mas alto|mas fuerte", text) and \
            bool(re.search(r"\b(baja|bajar|bajalo|bajale|bajame|bajamelo|flojo|menos)\b|mas bajo", text))
        actions = [dict(a, nivel=None, cambio=-10 if down else 10)
                   if a.get("herramienta") == "volumen_general" and a.get("nivel") is not None else a for a in actions]
    # "mejor en 20" after a reminder in minutes came back as 20 seconds 1 time in 3; nobody means seconds unsaid.
    if not re.search(r"segund|\bseg\b|minut|\bmin\b|hora|\bh\b", text):
        bare = {int(n) for n in re.findall(r"\ben (\d+)\b", text)}
        actions = [dict(a, segundos=a["segundos"] * 60)
                   if a.get("herramienta") == "recordatorio" and a.get("segundos") in bare else a for a in actions]
    return actions


def needs_internet(out):
    """The local model meant to look it up but called nothing ("necesito buscar esa información"), or said nothing at
    all: either way the user would get no answer, so Claude takes it."""
    if out.get("acciones"):
        return False
    reply = (out.get("respuesta") or "").strip()
    return not reply or bool(re.search(r"\b(buscar|buscando|consultar(lo)?|internet)\b", reply, re.I))


def drop_empty(actions):
    """The local model sometimes tacks argument-less actions onto small talk ("hola" -> volumen_general with every
    field null, which would raise the volume by 10). An action whose tool needs data and got none is noise."""
    kept = []
    for a in actions:
        names = [f[0] if isinstance(f, tuple) else f for f in TOOL_FIELDS.get(a.get("herramienta"), [])]
        if not names or a.get("herramienta") in EMPTY_OK or any(a.get(f) is not None for f in names):
            kept.append(a)
    return kept


def local_fields(schema):
    """Every field any tool of this schema can carry; the rest of the code expects them all, null if unused."""
    return {f for v in schema["properties"]["acciones"]["items"]["anyOf"] for f in v["properties"]}


def build_system(ctx, local=False):
    extra = [LOCAL_EXTRA] if local else []
    choices = _choices(ctx)
    if choices["dispositivo"]:
        extra.append("- salida_audio: dispositivo = por dónde sale el sonido.")
    if choices["app"]:
        extra.append("- volumen_app: app y uno solo de nivel, cambio (negativo para bajar: 15 o -15 si no dice "
                     "cantidad) o silenciar.")
    if choices["juego"]:
        extra.append("- lanzar_juego: juego = abre un juego instalado (Steam o Epic), aunque diga solo parte del "
                     "nombre (\"el Rocket\" = Rocket League).")
    if choices["id"]:
        listing = "; ".join("%s = %s" % (a["id"], a["label"]) for a in ctx["actions"])
        extra.append("- boton_panel: id = pulsa un botón del panel (abrir apps, atajos, capturas, bloquear, apagar...). "
                     "Botones: " + listing)
    return SYSTEM % "\n".join(extra)


def event_intent(args, ctx, now):
    title = (args.get("texto") or "").strip()[:120]
    day = calendario.parse_day(args.get("fecha"), now.date())
    if not title or not day:
        raise ValueError("evento sin título o sin día")
    at = re.match(r"^\s*(\d{1,2})(?:[:.h ](\d{2}))?\s*$", args.get("hora") or "")
    when, hhmm = "", None
    if at:
        h, minute = int(at.group(1)), int(at.group(2) or 0)
        # Appointments are rarely before 8 am: "a las 5" without "de la mañana" is the afternoon.
        if h < 8 and not re.search(r"\bde la (manana|madrugada)\b", asistente.norm(ctx.get("order") or "")):
            h += 12
        if h > 23 or minute > 59:
            raise ValueError("hora imposible")
        hhmm = "%02d:%02d" % (h, minute)
        when = " " + agenda.spoken_time(datetime.time(h, minute))
    ahead = (day - now.date()).days
    spoken_day = {0: "hoy", 1: "mañana"}.get(ahead) or "el %s %d" % (agenda.DAY_NAMES[day.weekday()], day.day)
    return {"do": "event", "title": title, "date": day.isoformat(), "time": hhmm,
            "confirm": "¿Apunto «%s» %s%s?" % (title, spoken_day, when)}


def to_intent(name, args, ctx, now=None):
    """Maps a tool call to the same intent dicts the rule-based assistant produces, so execute() handles both."""
    if name == "volumen_general":
        # Small models fill silenciar=false next to a new level; that must not turn "baja el volumen" into "unmute".
        if args.get("silenciar") or (args.get("silenciar") is False and args.get("nivel") is None
                                     and args.get("cambio") is None):
            return {"do": "mute", "on": args["silenciar"]}
        if args.get("nivel") is not None:
            return {"do": "volume", "level": max(0, min(100, args["nivel"]))}
        return {"do": "volume", "delta": args.get("cambio") or 10}
    if name == "musica":
        acc = args["accion"]
        if acc in ("siguiente", "anterior"):
            return {"do": "action", "id": "next" if acc == "siguiente" else "prev", "say": ""}
        return {"do": "media", "play": acc == "reproducir"}
    if name == "poner_musica":
        return {"do": "play", "query": args["consulta"], "kind": args.get("que") or "cancion"}
    if name == "poner_video":
        return {"do": "video", "query": args["consulta"], "latest": args.get("que") == "ultimo_video"}
    if name == "microfono":
        return {"do": "mic", "toggle": True} if args.get("silenciar") is None else {"do": "mic", "on": args["silenciar"]}
    if name == "recordatorio":
        text = (args.get("texto") or "Se acabó el tiempo")[:120]
        hora = re.match(r"^\s*(\d{1,2})[:.h ]?(\d{2})?\s*$", args.get("hora") or "")
        if hora:
            # The model drops "de la mañana" from "07:30"; only the spoken order says it is to wake up.
            said = asistente.numbers_to_digits(asistente.norm(ctx.get("order") or ""))
            wake = re.search(r"\bdesp(ie|e)rt", "%s %s" % (said, asistente.norm(text)))
            # The model's "09:00" loses "de la mañana" and the day, and was then read as "the next 9, am or pm":
            # at 20:00, "a las 9 de la mañana" rang at 21:00 and "mañana a las 9" rang today. The order still says.
            period = re.search(asistente.PERIOD, said)
            period = period.group(1) if period and 1 <= int(hora.group(1)) <= 12 else None
            secs = asistente.clock_seconds("a las %s %s" % (hora.group(1), hora.group(2) or "00"),
                                           now or datetime.datetime.now(), wake=bool(wake),
                                           days=asistente.day_offset(said), period=period)
            if secs:
                return {"do": "remind", "seconds": secs, "text": text}
        if not args.get("segundos"):
            raise ValueError("recordatorio sin tiempo")
        return {"do": "remind", "seconds": max(1, args["segundos"]), "text": text}
    if name == "abrir_web":
        return {"do": "web", "site": args["consulta"]}
    if name == "tiempo":
        return {"do": "weather", "city": args.get("consulta"), "day": "manana" if args.get("que") == "manana" else "hoy"}
    if name == "notificaciones":
        return {"do": "notifications"}
    if name == "correo":
        return {"do": "applications" if args.get("que") == "candidaturas" else "mail"}
    if name == "crear_evento":
        return event_intent(args, ctx, now or datetime.datetime.now())
    if name == "discord":
        return {"do": "action", "id": "discorddeafen" if args.get("accion") == "ensordecer" else "discordmute",
                "say": "Hecho."}
    if name == "buenos_dias":
        return {"do": "briefing"}
    if name == "modo_privado":
        return {"do": "private", "on": args.get("silenciar") is not False}
    if name == "ventana":
        return {"do": "window", "action": args["accion"], "name": args.get("nombre")}
    if name == "en_pantalla":
        if not args.get("texto"):
            raise ValueError("en_pantalla sin objetivo")
        return {"do": "screen", "goal": args["texto"][:300], "name": args.get("nombre")}
    if name == "cancelar_recordatorios":
        return {"do": "cancel_reminders"}
    if name == "escribir_texto":
        return {"do": "type", "text": args["texto"]}
    if name == "buscar":
        return {"do": "search", "where": args["donde"], "query": args["consulta"]}
    if name == "estado_pc":
        return {"do": "status"}
    if name == "apagar_en":
        return {"do": "shutdown_in", "seconds": max(1, args["segundos"])}
    if name == "salida_audio":
        dev = next(d for d in ctx["devices"] if d["label"] == args["dispositivo"])
        return {"do": "device", "id": dev["id"]}
    if name == "volumen_app":
        app = next(a for a in ctx["apps"] if a["name"] == args["app"])
        if args.get("silenciar") or (args.get("silenciar") is False and args.get("nivel") is None
                                     and args.get("cambio") is None):
            return {"do": "app", "app": app["app"], "mute": args["silenciar"]}
        if args.get("nivel") is not None:
            return {"do": "app", "app": app["app"], "level": max(0, min(100, args["nivel"]))}
        return {"do": "app", "app": app["app"], "delta": args.get("cambio") or 15}
    if name == "lanzar_juego":
        game = next(g for g in ctx["games"] if g["name"] == args["juego"])
        return {"do": "game", "appid": game["appid"]}
    if name == "buenas_noches":
        # qwen picks the bedtime routine for "apaga el pc en media hora" 2 times in 3: it paused the music and said
        # goodbye. With no word about going to bed it is a plain shutdown, which asks first all the same.
        if ctx.get("order") and not GOODNIGHT.search(asistente.norm(ctx["order"])):
            return {"do": "shutdown_in", "seconds": args.get("segundos") or 15}
        return {"do": "goodnight", "say": "", "shutdown": max(15, args.get("segundos") or 15)}
    if name in FILE_TOOLS:
        return {"do": "files", "op": name, "ruta": args.get("ruta"), "destino": args.get("destino"),
                "texto": args.get("texto"), "nombre": args.get("nombre")}
    if name == "boton_panel":
        return {"do": "action", "id": args["id"]}
    raise ValueError("Herramienta desconocida: %s" % name)


def _claude_exe():
    return shutil.which("claude") or os.path.join(os.path.expanduser("~"), ".local", "bin", "claude.exe")


QUESTION = re.compile(r"^\W*(qu[eé]|c[oó]mo|cu[aá]l(es)?|cu[aá]nto|qui[eé]n(es)?|d[oó]nde|cu[aá]ndo|por qu[eé]|sabes|"
                      r"te acuerdas|recuerdas)\b|\?\s*$", re.I)


YES = re.compile(r"^\W*(s[ií]|vale|venga|dale|claro|ok|okay|adelante|hazlo|confirmo|de acuerdo|perfecto)\b", re.I)
NO = re.compile(r"\b(no|nunca|espera|cancela|anula|d[eé]jalo|olv[ií]dalo|quieto|basta|c[aá]llate|calla)\b|^\W*para\b", re.I)


# After a yes, only a no aimed at the action takes it back: "sí, no te preocupes" is still a yes.
# "vale, cancela", "claro que no", "ok, déjalo" and "sí... no, no" start like a yes but take it back: they used to run a
# pending shutdown. A bare "no" after the yes stays a yes ("sí, no te preocupes").
TAKE_BACK = re.compile(r"\bno (lo |la |le )?(hagas|apagues|borres|sigas)\b|\bmejor no\b|^\W*vale\W+para\W*(ya)?\W*$"
                       r"|\b(cancela|cancelalo|anula|anulalo|espera|d[eé]jalo|olv[ií]dalo|quieto|para ya)\b"
                       r"|\bque no\b|\bno\W+no\b|\W\s*no\W*$", re.I)


GOODNIGHT = re.compile(r"buenas noches|dormir|acuest|acostar|a la cama|hasta manana")


def is_yes(text):
    """True for a spoken yes ("sí", "vale, hazlo"); "vale, no lo hagas", "déjalo" or "para" are a no."""
    if YES.match(text):
        return not TAKE_BACK.search(text)
    return not NO.search(text)


# "¿Puedes recordar que soy alérgico a las nueces?" is a request phrased as a question; "¿recuerdas que...?" is not.
REMEMBER_ME = re.compile(r"\b(recuerda|recordar|recuerdalo|acuerdate|apunta|apuntate|guarda|memoriza|no (?:te )?olvides)\b")


def is_question(text):
    text = (text or "").strip()
    if not QUESTION.search(text):
        return False
    plain = asistente.norm(text)
    return not (REMEMBER_ME.search(plain) and not re.match(r"^(te acuerdas|recuerdas|sabes)\b", plain))


# An order that wants something told back, anywhere in it: "busca el cine y dime qué horario hay".
ASKS_DATA = re.compile(r"\b(dime|dimelo|cu[eé]ntame|l[eé]eme|av[ií]same|qu[eé]|cu[aá]l(es)?|cu[aá]nto|cu[aá]ndo|"
                       r"d[oó]nde|qui[eé]n(es)?|c[oó]mo)\b|\?", re.I)


def asks_data(text):
    return bool(ASKS_DATA.search(text or ""))


def _post(url, body, timeout):
    req = urllib.request.Request(url, data=json.dumps(body).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read())


def llm_json(url, model, messages, schema, temperature, max_tokens, timeout):
    """(answer, usage) from the local model in LM Studio, held to the JSON schema.
    Reasoning off: on the same order it took 191 more tokens and 4.9 s instead of 2.3 s, for the same answer."""
    out = _post(url + "/chat/completions", {
        "model": model, "messages": messages, "temperature": temperature, "max_tokens": max_tokens, "stream": False,
        "reasoning_effort": "none",
        "response_format": {"type": "json_schema", "json_schema": {"name": "respuesta", "strict": True, "schema": schema}},
    }, timeout)
    return json.loads(out["choices"][0]["message"]["content"]), out.get("usage") or {}


def models_api(url):
    """LM Studio's native model API, which lives beside /v1 and not under it."""
    return url.rsplit("/v1", 1)[0] + "/api/v1/models"


def loaded_models(url):
    """LM Studio models in memory: {model key: [instance ids]}."""
    with urllib.request.urlopen(models_api(url), timeout=3) as r:
        models = json.loads(r.read()).get("models", [])
    return {m["key"]: [i["id"] for i in m["loaded_instances"]] for m in models if m.get("loaded_instances")}


class Brain:
    def __init__(self, model, run_intent, park, confirm_pending, log, workdir, timeout=60, memory=None,
                 local_model=None, use_local=lambda: True, llm=LLM_URL):
        """run_intent(intent) -> reply text, or execute()'s {"reply", "confirm"?}; park(intent) -> confirmation token
        if the intent must wait for the user's yes, else None; confirm_pending() -> reply text; memory: memoria.Memory or None.
        local_model: LM Studio model tried before Claude whenever use_local() says the GPU is free."""
        self.model, self.workdir, self.timeout, self.memory = model, workdir, timeout, memory
        self.local_model, self.use_local, self.llm = local_model, use_local, llm
        self.load_lock = threading.Lock()  # wake words 2 s apart while the ~6 s load runs must not start a second one
        self.run_intent, self.park, self.confirm_pending, self.log = run_intent, park, confirm_pending, log
        self.lock = threading.Lock()
        self.history, self.last, self.order, self.forgot = [], 0.0, "", False
        self.pre, self.pre_lock = None, threading.Lock()
        self.spent, self.spent_lock = ["", 0], threading.Lock()  # [day, tokens], so the log shows what Jarvis spends

    def _spawn(self, system, schema):
        # stream-json input: plain -p gives up after 3 s without stdin, shorter than a spoken order.
        cmd = [_claude_exe(), "-p", "--model", self.model, "--effort", "low",
               "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
               "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "local",
               "--system-prompt", system, "--json-schema", json.dumps(schema),
               "--input-format", "stream-json", "--output-format", "stream-json", "--verbose"]
        # The panel may have been started from inside a Claude Code session; its variables would make this call
        # behave like a child of that session instead of a fresh one.
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        os.makedirs(self.workdir, exist_ok=True)
        return subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                encoding="utf-8", errors="replace", cwd=self.workdir, env=env,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))

    def _take(self, system, schema):
        key = (system, json.dumps(schema))
        with self.pre_lock:
            pre = self.pre
            if pre and pre[0] == key and time.time() - pre[2] < PRESTART_TTL and pre[1].poll() is None:
                self.pre = None
                return pre[1]
        return self._spawn(system, schema)

    def _expire(self, proc):
        with self.pre_lock:
            if self.pre and self.pre[1] is proc:
                self.pre = None
                proc.kill()

    def _prestart(self, context):
        try:
            ctx = context()
            system, schema = build_system(ctx), build_schema(ctx)
            proc = self._spawn(system, schema)
        except Exception as exc:
            self.log("claude: no he podido prearrancar (%s)" % exc)
            return
        with self.pre_lock:
            old, self.pre = self.pre, ((system, json.dumps(schema)), proc, time.time())
        if old:
            old[1].kill()
        timer = threading.Timer(PRESTART_TTL, self._expire, [proc])
        timer.daemon = True
        timer.start()

    def _call(self, system, schema, prompt):
        proc = self._take(system, schema)
        msg = {"type": "user", "message": {"role": "user", "content": prompt}}
        try:
            out, err = proc.communicate(json.dumps(msg, ensure_ascii=False) + "\n", timeout=self.timeout)
        except subprocess.TimeoutExpired:
            proc.kill()
            raise
        data = None
        for line in out.splitlines():
            try:
                item = json.loads(line)
            except ValueError:
                continue
            if isinstance(item, dict) and item.get("type") == "result":
                data = item
        if data is None:
            raise RuntimeError("salida no válida (código %s): %s" % (proc.returncode, (err or out)[-300:]))
        if data.get("is_error") or not isinstance(data.get("structured_output"), dict):
            raise RuntimeError("%s: %s" % (data.get("subtype"), str(data.get("result"))[:300]))
        return data

    def decide(self, system, schema, prompt):
        """One structured answer for the on-screen agent (pantalla.py). Always Claude: asked to search for "modo
        oscuro" in Settings, qwen3.5:9b applied the dark theme 2 times out of 2; Claude searched."""
        started = time.time()
        data = self._call(system, schema, prompt)
        self.log("pantalla: %.1f s, %s" % (time.time() - started, self.spend(data.get("usage") or {})))
        return data["structured_output"]

    def spend(self, usage, day=None, paid=True):
        """Log text for one call's tokens, the cached ones included (Claude reports only the uncached as input).
        Claude's (paid) also go to the day's total; the local model's are free."""
        day = day or time.strftime("%Y-%m-%d")
        cached = (usage.get("cache_creation_input_tokens") or 0) + (usage.get("cache_read_input_tokens") or 0)
        given, out = (usage.get("input_tokens") or 0) + cached, usage.get("output_tokens") or 0
        line = "entrada %d%s, salida %d" % (given, " (%d de caché)" % cached if cached else "", out)
        if not paid:
            return line
        with self.spent_lock:
            if self.spent[0] != day:
                self.spent = [day, 0]
            self.spent[1] += given + out
            total = self.spent[1]
        return "%s; hoy %d" % (line, total)

    def _call_local(self, system, schema, prompt):
        # Short timeout: a cold load takes ~6 s; anything slower means the GPU is busy and Claude is the better bet.
        data, usage = llm_json(self.llm, self.local_model,
                               [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                               schema, 0.2, 400, 20)
        fields = local_fields(schema)
        data["acciones"] = [dict(dict.fromkeys(fields), **a) for a in drop_empty(data.get("acciones") or [])]
        return {"structured_output": data,
                "usage": {"input_tokens": usage.get("prompt_tokens"), "output_tokens": usage.get("completion_tokens")}}

    def free_gpu(self):
        """Unloads every LM Studio model now; returns their names. Used when a game starts so it gets all the VRAM."""
        loaded = loaded_models(self.llm)
        for ids in loaded.values():
            for instance in ids:
                _post(models_api(self.llm) + "/unload", {"instance_id": instance}, 10)
        return list(loaded)

    def warm(self, context=None):
        """Starts loading the local model in the background, so the order that follows skips the ~7 s cold load.
        Called on the wake word (while the user is still talking) and when a game ends.
        While gaming Claude answers instead: with context() -> ctx it starts Claude now with that context's tools,
        so the order only has to be sent (1.7 s instead of 2.1 s measured)."""
        if not (self.local_model and self.use_local()):
            if context is None:
                return False
            threading.Thread(target=self._prestart, args=(context,), daemon=True).start()
            return True

        if not self.load_lock.acquire(blocking=False):
            return True

        def load():
            try:
                # Loading again would add a second copy: LM Studio keeps one instance per load call.
                if self.local_model not in loaded_models(self.llm):
                    _post(models_api(self.llm) + "/load", {"model": self.local_model, "context_length": 8192}, 60)
            except Exception as exc:
                self.log("local: no he podido precargar (%s)" % exc)
            finally:
                self.load_lock.release()
        threading.Thread(target=load, daemon=True).start()
        return True

    def _think(self, ctx, prompt):
        """(data, provider). Local first; Claude when the local model asks for internet, fails, or can't be used."""
        if self.local_model and self.use_local():
            try:
                data = self._call_local(build_system(ctx, local=True), build_schema_local(ctx), prompt)
                out = data["structured_output"]
                tools = [a.get("herramienta") for a in out.get("acciones") or []]
                if "consultar_internet" in tools or needs_internet(out):
                    self.log("local: necesita internet, paso a Claude")
                elif tools and set(tools) <= QUIET_TOOLS and asks_data(self.order) and not out.get("respuesta"):
                    # Only opening something while the order asks to be told a thing: the rest of it was dropped.
                    self.log("local: solo abre y la orden pide un dato, paso a Claude")
                else:
                    return data, "local"
            except Exception as exc:
                self.log("local: %s, paso a Claude" % exc)
        return self._call(build_system(ctx), build_schema(ctx), prompt), "claude"

    def note(self, said, reply):
        """An order the rules handled without the model; kept so "más" right after still has its context."""
        with self.lock:
            if time.time() - self.last > HISTORY_TTL:
                self.history = []
            self.history = (self.history + [("Usuario", said), ("Jarvis", reply)])[-12:]
            self.last = time.time()

    def ask(self, text, ctx, situation, alts=()):
        """Returns {"reply", "ok", "confirm"?} or None when Claude can't be used right now.
        alts: the other recognizer's readings; it sometimes gets a proper name Whisper mangled ("o cine serrallo")."""
        with self.lock:
            self.order = text
            if time.time() - self.last > HISTORY_TTL:
                self.history = []
            lines = []
            known = self.memory.relevant(text) if self.memory else []
            if known:
                lines.append("Lo que sabes del usuario:")
                lines += ["- %s" % m["text"] for m in known]
                lines.append("")
            if self.history:
                lines.append("Conversación reciente:")
                lines += ["%s: %s" % (who, said) for who, said in self.history]
                lines.append("")
            lines += ["[%s]" % situation, "Orden: %s" % text]
            if alts:
                lines.append("Otras lecturas del reconocedor (pueden acertar un nombre propio): %s" % " / ".join(alts))
            started = time.time()
            try:
                data, provider = self._think(ctx, "\n".join(lines))
            except FileNotFoundError:
                self.log("claude: no encuentro el programa claude")
                return None
            except subprocess.TimeoutExpired:
                self.log("claude: no contestó en %d s" % self.timeout)
                return None
            except Exception as exc:
                self.log("claude: %s" % exc)
                return None
            out = data["structured_output"]
            fixed = fix_order(out.get("acciones") or [], text)
            if fixed and fixed != (out.get("acciones") or []):
                out["respuesta"] = ""  # it spoke about the shutdown it was going to ask for; the cancel speaks for itself
            out["acciones"] = fixed
            pending, spoken, done, failures = {}, [], [], []
            for args in out.get("acciones") or []:
                name = args.get("herramienta")
                result, failed = self._run_tool(name, args, ctx, pending)
                failures.append(failed)
                if failed or name in SPOKEN_TOOLS:
                    spoken.append(result)
                elif result:
                    done.append(result)
            names = [a.get("herramienta") for a in out.get("acciones") or []]
            # When the panel speaks real data (PC stats, folder contents) the model's own text can only be a guess.
            lead = "" if any(failures) or SPOKEN_TOOLS.intersection(names) else out.get("respuesta", "").strip()
            # "Hecho." only when something ran: chat taken for an order got it with no action at all.
            reply = " ".join([lead] + spoken).strip() or " ".join(done) or ("Hecho." if names else "")
            # Read aloud, a link is noise: keep the link text, drop the address.
            reply = re.sub(r"\s*\(?https?://\S+\)?", "", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", reply)).strip()
            if self.forgot:
                self.forgot = False
            else:
                self.history += [("Usuario", text), ("Jarvis", reply)]
            self.history = self.history[-12:]
            self.last = time.time()
            self.log("%s: %.1f s, %s, acciones=%s" % (
                provider, time.time() - started, self.spend(data.get("usage") or {}, paid=provider == "claude"),
                [a.get("herramienta") for a in out.get("acciones") or []]))
            result = {"reply": reply, "ok": True}
            if not names and not reply:
                result["nothing"] = True
            if names and set(names) <= QUIET_TOOLS and not any(failures) and not pending and not asks_data(text):
                result.update(reply="", quiet=True)
            if pending.get("token"):
                result["confirm"] = pending["token"]
            if pending.get("cancel"):
                result["cancel"] = pending["cancel"]
            return result

    def _run_tool(self, name, args, ctx, pending):
        try:
            if name == "confirmar_pendiente":
                # "No apagues el ordenador" sometimes comes back as a confirmation; with a shutdown pending that
                # would do exactly what the user just refused.
                if not is_yes(self.order):
                    # The model means "cancel it" and says so in its reply; no prompt wording moved qwen3.5 off this.
                    if re.search(r"\bapag", self.order, re.I):
                        self.log("confirmar: la orden pide no apagar, cancelo el apagado (%s)" % self.order)
                        return self._run_tool("boton_panel", {"id": "cancelshutdown"}, ctx, pending)
                    self.log("confirmar: ignorado, la orden no es un sí (%s)" % self.order)
                    return "", False
                out = self.confirm_pending()
                # Claude already words the success; only "nothing was pending" contradicts its reply.
                return out, out.startswith("No hay nada pendiente")
            if name in ("recordar", "olvidar"):
                if not self.memory:
                    return "No tengo memoria activada.", True
                if name == "recordar":
                    # Small local models sometimes "remember" while answering a question, even facts just forgotten.
                    if is_question(self.order):
                        self.log("memoria: ignoro recordar en una pregunta")
                        return "", False
                    self.memory.save(args.get("texto"), args.get("tipo") or "hecho")
                    return "", False
                gone = self.memory.forget(args.get("texto"))
                if gone:
                    # The recent conversation still quotes the fact; keeping it would undo the forgetting.
                    self.history = []
                    self.forgot = True
                return ("", False) if gone else ("No tenía nada guardado sobre eso.", True)
            intents = to_intent(name, args, dict(ctx, order=self.order))
            outputs = []
            for intent in intents if isinstance(intents, list) else [intents]:
                if intent.get("do") == "goodnight" and intent.get("shutdown"):
                    pending["cancel"] = "cancelshutdown"
                token = self.park(intent)
                if token:
                    pending["token"] = token
                    if intent.get("do") == "goodnight":
                        outputs.append("¿Apago el PC?")
                    elif intent.get("do") == "event":
                        outputs.append(intent["confirm"])
                else:
                    out = self.run_intent(intent) or ""
                    # The on-screen agent may stop halfway to ask before a step it cannot undo.
                    if isinstance(out, dict):
                        if out.get("confirm"):
                            pending["token"] = out["confirm"]
                        out = out.get("reply") or ""
                    outputs.append(out)
            return " ".join(o for o in outputs if o), False
        except Exception as exc:
            self.log("claude: fallo en %s %s: %s" % (name, args, exc))
            if isinstance(exc, ValueError) and name in FILE_TOOLS:
                return str(exc), True
            return "No he podido hacer %s." % (name or "eso").replace("_", " "), True


def situation_line(stats, playing, reminders, device_label, now=None, city=None, front=None):
    t = time.localtime(now)
    days = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
    parts = ["%s %02d:%02d" % (days[t.tm_wday], t.tm_hour, t.tm_min),
             "fecha %s" % time.strftime("%d/%m/%Y", t)]
    if playing:
        parts.append("suena: %s%s (%s)" % (playing.get("title", ""), " - " + playing["artist"] if playing.get("artist") else "",
                                           "sonando" if playing.get("status") == "Playing" else "en pausa"))
    else:
        parts.append("no suena nada")
    if stats.get("volume") is not None:
        parts.append("volumen %d%%%s" % (stats["volume"], " (silenciado)" if stats.get("muted") else ""))
    if device_label:
        parts.append("salida: %s" % device_label)
    parts.append("micro %s" % ("silenciado" if stats.get("mic_muted") else "activo"))
    if reminders:
        parts.append("%d recordatorio(s) pendiente(s)" % len(reminders))
    if city:
        parts.append("ciudad del usuario: %s" % city)
    if front:
        parts.append("ventana delante: %s" % front[:60])
    return "Contexto del PC: " + "; ".join(parts)


def _selftest():
    ctx = {"devices": [{"id": "x", "label": "HyperX"}], "apps": [{"app": "discord.exe", "name": "Discord"}],
           "games": [{"appid": "epic:Sugar", "name": "Rocket League"}], "actions": [{"id": "lock", "label": "Bloquear"}]}
    schema = build_schema(ctx)
    json.dumps(schema)
    build_system(ctx)
    assert to_intent("volumen_general", {"nivel": 30, "cambio": None, "silenciar": None}, ctx) == {"do": "volume", "level": 30}
    assert to_intent("volumen_app", {"app": "Discord", "nivel": None, "cambio": -20, "silenciar": None}, ctx)["delta"] == -20
    assert to_intent("lanzar_juego", {"juego": "Rocket League"}, ctx)["appid"] == "epic:Sugar"
    assert to_intent("salida_audio", {"dispositivo": "HyperX"}, ctx) == {"do": "device", "id": "x"}
    return len(schema["properties"]["acciones"]["items"]["properties"]["herramienta"]["enum"])


if __name__ == "__main__":
    print("herramientas:", _selftest())
