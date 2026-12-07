"""Claude as Jarvis's brain: turns what the user said into panel actions.

Runs through the Claude Code CLI (`claude -p`) so it uses the user's Claude subscription instead of an API key. One call
returns a structured list of actions plus the spoken reply; the panel's own functions do the work. Any failure (not
signed in, no internet, timeout) returns None so the caller falls back to the rule-based parser in asistente.py.
"""
import json
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.request

SYSTEM = """Eres Jarvis, el asistente de voz del PC de tu usuario (Windows, juega a videojuegos). Hablas español de España y le tratas de tú.

Tu respuesta se lee en voz alta, así que en "respuesta" escribe texto natural para decir, sin markdown, listas, emojis, enlaces, direcciones web ni lista de fuentes. Para órdenes y preguntas sencillas, una o dos frases. Si te pide un resumen, una explicación o una opinión, extiéndete lo que haga falta (hasta unas ocho frases), como en una conversación normal.

Eres un asistente completo, no solo un mando del PC: contesta cualquier pregunta como lo haría Claude. Para cualquier cosa actual o que pueda haber cambiado (el tiempo, noticias, resultados, precios, estrenos, horarios) busca en internet con la búsqueda web antes de contestar y no te lo inventes. Para el tiempo usa la ciudad del contexto del PC; si no la hay, pregunta de qué ciudad.

El texto te llega de un reconocedor de voz y puede traer palabras mal transcritas: deduce lo que quiso decir por el contexto (por ejemplo "qué horas" es "qué hora es"). Si de verdad no se entiende, pregunta en pocas palabras y no hagas ninguna acción.

Para actuar sobre el PC pon las acciones en "acciones" (pueden ser varias, se ejecutan en orden). En cada acción rellena solo los campos que usa esa herramienta y deja el resto a null. No digas que has hecho algo si no lo pones en "acciones". Para preguntas que no tienen que ver con el PC contesta sin acciones. La hora y la fecha están en el contexto del PC.

Herramientas:
- volumen_general: volumen del PC. Usa uno solo de: nivel (0-100), cambio (+/- puntos; 10 si dice "sube" o "baja" sin cantidad), silenciar (true/false).
- musica: accion = reproducir | pausar | siguiente | anterior. Solo controla lo que ya está puesto.
- poner_musica: pone ya una canción, artista, disco o lista concretos ("ponme X", "quiero escuchar Y"). consulta = canción y artista tal cual los diga, corrigiendo nombres mal transcritos si los reconoces; que = cancion | artista ("algo de X", "pon a X") | album | lista ("mi lista de X" = lista y consulta = solo su nombre, X). Si no dice qué poner ("pon música", "dale a la música") usa musica con reproducir. Deja "respuesta" vacía: el panel dice lo que suena.
- poner_video: pone un vídeo de YouTube. consulta = lo que quiere ver, o solo el nombre del canal o youtuber si pide su último vídeo (sin "último vídeo de"); que = video | ultimo_video. Deja "respuesta" vacía.
- microfono: silenciar = true, false o null para alternar.
- recordatorio: segundos (dentro de cuánto) y texto (qué recordarle, corto).
- cancelar_recordatorios: borra todos los recordatorios.
- escribir_texto: texto que se teclea en la ventana activa.
- buscar: donde = google | youtube, consulta.
- estado_pc: uso de CPU, memoria, gráfica y temperaturas. El panel lee los datos en voz alta después de tu respuesta, así que deja "respuesta" vacía o pon solo una entradilla muy corta.
- apagar_en: segundos; programa el apagado.
- confirmar_pendiente: ejecuta la orden que estaba pendiente cuando el usuario dice que sí.
- crear_carpeta: ruta.
- crear_archivo: ruta (sin extensión se guarda como .txt) y texto = el contenido que tú redactes (una lista, una nota...).
- abrir_ruta: ruta de una carpeta o archivo, se abre en el PC.
- listar_carpeta: ruta; el panel lee en voz alta lo que hay.
- mover: ruta (origen) y destino (carpeta o nuevo nombre); sirve también para renombrar.
- papelera: ruta; manda a la papelera (queda pendiente de confirmar).
- buscar_archivo: nombre (o parte) de un archivo o carpeta; el panel lee dónde está.
- abrir_programa: nombre de un programa instalado (Photoshop, OBS, Word, la calculadora...).
- recordar: texto = el dato en una frase corta en tercera persona ("Su ciudad es Valencia", "Prefiere la música baja por la noche"), tipo = identidad | preferencia | hecho | proyecto | procedimiento. Úsalo solo cuando te pida que recuerdes algo o te cuente un dato nuevo sobre él que siga siendo verdad mañana; nunca para contestar una pregunta ni para repetir algo que ya sabes. Si contradice algo de "Lo que sabes del usuario", primero usa olvidar con el dato viejo.
- olvidar: texto = lo que hay que olvidar, con sus palabras clave.
- buenas_noches: rutina para irse a dormir (cuando diga "buenas noches", "me voy a dormir"...): pausa lo que suene, apaga la pantalla y deja pendiente apagar el PC ya (deja "segundos" a null) o dentro del tiempo que diga. Despídete en una frase y pregúntale si apagas el PC. Si luego quiere cancelar el apagado, usa el botón del panel de cancelar apagado.
%s
Rutas: empiezan siempre por una de estas carpetas del usuario y usan "/": Escritorio, Documentos, Descargas, Imágenes, Música, Vídeos. Por ejemplo "Escritorio/Proyectos/Notas". No puedes tocar nada fuera de ellas; si te lo piden, dilo. Para listar_carpeta y buscar_archivo deja "respuesta" vacía: el panel dice el resultado.
Apagar, reiniciar, suspender o programar un apagado nunca se ejecutan directamente: quedan pendientes y el usuario los confirma. Dile que lo confirme diciendo "sí" o con el botón del panel."""

HISTORY_TTL = 180
FILE_TOOLS = ["crear_carpeta", "crear_archivo", "abrir_ruta", "listar_carpeta", "mover", "papelera", "buscar_archivo",
              "abrir_programa"]
FIXED_TOOLS = ["volumen_general", "musica", "poner_musica", "poner_video", "microfono", "recordatorio", "cancelar_recordatorios", "escribir_texto",
               "buscar", "estado_pc", "apagar_en", "confirmar_pendiente", "buenas_noches", "recordar",
               "olvidar"] + FILE_TOOLS
MEMORY_KINDS = ["identidad", "preferencia", "hecho", "proyecto", "procedimiento"]
# Tools whose output carries information the user asked for, so it is spoken even when Claude wrote a reply.
SPOKEN_TOOLS = {"estado_pc", "listar_carpeta", "buscar_archivo", "poner_musica", "poner_video"}


def _null_or(schema):
    return {"anyOf": [schema, {"type": "null"}]}


def _choices(ctx):
    return {
        "dispositivo": [d["label"] for d in ctx.get("devices", []) if d.get("label")],
        "app": [a["name"] for a in ctx.get("apps", []) if a.get("name")],
        "juego": [g["name"] for g in ctx.get("games", []) if g.get("name")],
        "id": [a["id"] for a in ctx.get("actions", []) if a.get("id")],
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
        "accion": _null_or({"type": "string", "enum": ["reproducir", "pausar", "siguiente", "anterior"]}),
        "segundos": _null_or({"type": "integer"}),
        "texto": _null_or({"type": "string"}),
        "donde": _null_or({"type": "string", "enum": ["google", "youtube"]}),
        "consulta": _null_or({"type": "string"}),
        "ruta": _null_or({"type": "string"}),
        "destino": _null_or({"type": "string"}),
        "nombre": _null_or({"type": "string"}),
        "tipo": _null_or({"type": "string", "enum": MEMORY_KINDS}),
        "que": _null_or({"type": "string", "enum": ["cancion", "artista", "album", "lista", "video", "ultimo_video"]}),
    }
    for field, values in choices.items():
        if values:
            props[field] = _null_or({"type": "string", "enum": values})
    action = {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}
    return {"type": "object", "properties": {"acciones": {"type": "array", "items": action},
                                             "respuesta": {"type": "string"}},
            "required": ["acciones", "respuesta"], "additionalProperties": False}


LOCAL_EXTRA = ("- consultar_internet: no tienes internet. Si la pregunta necesita información actual (el tiempo, "
               "noticias, resultados, precios, horarios, estrenos) usa solo esta herramienta y deja \"respuesta\" "
               "vacía; otro asistente con internet contestará.")


def build_schema_local(ctx):
    schema = build_schema(ctx)
    schema["properties"]["acciones"]["items"]["properties"]["herramienta"]["enum"].append("consultar_internet")
    return schema


def build_system(ctx, local=False):
    extra = [LOCAL_EXTRA] if local else []
    choices = _choices(ctx)
    if choices["dispositivo"]:
        extra.append("- salida_audio: dispositivo = por dónde sale el sonido.")
    if choices["app"]:
        extra.append("- volumen_app: app y uno solo de nivel, cambio (15 si no dice cantidad) o silenciar.")
    if choices["juego"]:
        extra.append("- lanzar_juego: juego = abre un juego instalado (Steam o Epic).")
    if choices["id"]:
        listing = "; ".join("%s = %s" % (a["id"], a["label"]) for a in ctx["actions"])
        extra.append("- boton_panel: id = pulsa un botón del panel (abrir apps, atajos, capturas, bloquear, apagar...). "
                     "Botones: " + listing)
    return SYSTEM % "\n".join(extra)


def to_intent(name, args, ctx):
    """Maps a tool call to the same intent dicts the rule-based assistant produces, so execute() handles both."""
    if name == "volumen_general":
        if args.get("silenciar") is not None:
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
        return {"do": "remind", "seconds": max(1, args["segundos"]), "text": args["texto"][:120]}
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
        if args.get("silenciar") is not None:
            return {"do": "app", "app": app["app"], "mute": args["silenciar"]}
        if args.get("nivel") is not None:
            return {"do": "app", "app": app["app"], "level": max(0, min(100, args["nivel"]))}
        return {"do": "app", "app": app["app"], "delta": args.get("cambio") or 15}
    if name == "lanzar_juego":
        game = next(g for g in ctx["games"] if g["name"] == args["juego"])
        return {"do": "game", "appid": game["appid"]}
    if name == "buenas_noches":
        return [{"do": "goodnight", "say": ""}, {"do": "shutdown_in", "seconds": max(15, args.get("segundos") or 15)}]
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


def is_question(text):
    return bool(QUESTION.search((text or "").strip()))


class Brain:
    def __init__(self, model, run_intent, park, confirm_pending, log, workdir, timeout=60, memory=None,
                 local_model=None, use_local=lambda: True, ollama="http://127.0.0.1:11434"):
        """run_intent(intent) -> reply text; park(intent) -> confirmation token if the intent must wait for the
        user's yes, else None; confirm_pending() -> reply text; memory: memoria.Memory or None.
        local_model: Ollama model tried before Claude whenever use_local() says the GPU is free."""
        self.model, self.workdir, self.timeout, self.memory = model, workdir, timeout, memory
        self.local_model, self.use_local, self.ollama = local_model, use_local, ollama
        self.run_intent, self.park, self.confirm_pending, self.log = run_intent, park, confirm_pending, log
        self.lock = threading.Lock()
        self.history, self.last, self.order, self.forgot = [], 0.0, "", False

    def _call(self, system, schema, prompt):
        cmd = [_claude_exe(), "-p", "--model", self.model, "--effort", "low",
               "--tools", "WebSearch,WebFetch", "--allowedTools", "WebSearch", "WebFetch",
               "--no-session-persistence", "--strict-mcp-config", "--setting-sources", "local",
               "--system-prompt", system, "--output-format", "json", "--json-schema", json.dumps(schema)]
        # The panel may have been started from inside a Claude Code session; its variables would make this call
        # behave like a child of that session instead of a fresh one.
        env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
        os.makedirs(self.workdir, exist_ok=True)
        proc = subprocess.run(cmd, input=prompt, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              timeout=self.timeout, cwd=self.workdir, env=env,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        try:
            data = json.loads(proc.stdout)
        except ValueError:
            raise RuntimeError("salida no válida (código %s): %s" % (proc.returncode, (proc.stderr or proc.stdout)[-300:]))
        if data.get("is_error") or not isinstance(data.get("structured_output"), dict):
            raise RuntimeError("%s: %s" % (data.get("subtype"), str(data.get("result"))[:300]))
        return data

    def _call_local(self, system, schema, prompt):
        body = {"model": self.local_model, "stream": False, "think": False, "format": schema,
                "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                "options": {"temperature": 0.2, "num_ctx": 8192, "num_predict": 400}}
        req = urllib.request.Request(self.ollama + "/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"})
        # Short timeout: a cold load takes ~7 s; anything slower means the GPU is busy and Claude is the better bet.
        with urllib.request.urlopen(req, timeout=20) as r:
            out = json.loads(r.read())
        return {"structured_output": json.loads(out["message"]["content"]),
                "usage": {"input_tokens": out.get("prompt_eval_count"), "output_tokens": out.get("eval_count")}}

    def free_gpu(self):
        """Unloads every Ollama model now; returns their names. Used when a game starts so it gets all the VRAM."""
        with urllib.request.urlopen(self.ollama + "/api/ps", timeout=3) as r:
            names = [m["name"] for m in json.loads(r.read()).get("models", [])]
        for name in names:
            req = urllib.request.Request(self.ollama + "/api/generate", headers={"Content-Type": "application/json"},
                                         data=json.dumps({"model": name, "keep_alive": 0}).encode())
            urllib.request.urlopen(req, timeout=10).read()
        return names

    def _think(self, ctx, prompt):
        """(data, provider). Local first; Claude when the local model asks for internet, fails, or can't be used."""
        if self.local_model and self.use_local():
            try:
                data = self._call_local(build_system(ctx, local=True), build_schema_local(ctx), prompt)
                tools = [a.get("herramienta") for a in data["structured_output"].get("acciones") or []]
                if "consultar_internet" not in tools:
                    return data, "local"
                self.log("local: necesita internet, paso a Claude")
            except Exception as exc:
                self.log("local: %s, paso a Claude" % exc)
        return self._call(build_system(ctx), build_schema(ctx), prompt), "claude"

    def ask(self, text, ctx, situation):
        """Returns {"reply", "ok", "confirm"?} or None when Claude can't be used right now."""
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
            reply = " ".join([lead] + spoken).strip() or " ".join(done) or "Hecho."
            # Read aloud, a link is noise: keep the link text, drop the address.
            reply = re.sub(r"\s*\(?https?://\S+\)?", "", re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", reply)).strip()
            if self.forgot:
                self.forgot = False
            else:
                self.history += [("Usuario", text), ("Jarvis", reply)]
            self.history = self.history[-12:]
            self.last = time.time()
            usage = data.get("usage") or {}
            self.log("%s: %.1f s, %s tokens entrada, %s salida, acciones=%s" % (
                provider, time.time() - started, usage.get("input_tokens"), usage.get("output_tokens"),
                [a.get("herramienta") for a in out.get("acciones") or []]))
            result = {"reply": reply, "ok": True}
            if pending.get("token"):
                result["confirm"] = pending["token"]
            return result

    def _run_tool(self, name, args, ctx, pending):
        try:
            if name == "confirmar_pendiente":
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
            intents = to_intent(name, args, ctx)
            outputs = []
            for intent in intents if isinstance(intents, list) else [intents]:
                token = self.park(intent)
                if token:
                    pending["token"] = token
                else:
                    outputs.append(self.run_intent(intent) or "")
            return " ".join(o for o in outputs if o), False
        except Exception as exc:
            self.log("claude: fallo en %s %s: %s" % (name, args, exc))
            if isinstance(exc, ValueError) and name in FILE_TOOLS:
                return str(exc), True
            return "No he podido hacer %s." % (name or "eso").replace("_", " "), True


def situation_line(stats, playing, reminders, device_label, now=None, city=None):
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
