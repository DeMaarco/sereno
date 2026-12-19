"""From an order to a reply: rules first, then the brain, then the rules' best guess."""
from sereno import acciones, app
from sereno.acciones import confirmar, en_pantalla
from sereno.asistente import cerebro, reglas
from sereno.servicios import juegos
from sereno.windows import audio, objetivo, ventanas


def assistant_context():
    with app.CONFIG_LOCK:
        actions = [{"id": a["id"], "label": a["label"]} for a in app.CONFIG["actions"]]
    ctx = {"actions": actions, "games": juegos.steam_games(), "apps": [], "devices": [], "reading": False}
    try:
        ctx["apps"] = audio.audio_apps()
        ctx["devices"] = audio.output_devices()
        ctx["reading"] = ventanas.front_is_reading()
    except Exception:
        pass
    return ctx


def situation():
    s = app.STATS.snapshot()
    try:
        device = next((d["label"] for d in audio.output_devices() if d.get("default")), None)
    except Exception:
        device = None
    try:
        hwnd = objetivo.find_window(None)
        front = objetivo.window_title(hwnd) if hwnd else None
    except OSError:
        front = None
    line = cerebro.situation_line(s, s.get("playing"), s.get("reminders"), device, city=app.CONFIG.get("ciudad"),
                                  front=front)
    game = app.SESSIONS.situation()
    return line + "; " + game if game else line


def ask(text, token="", alts=(), on_sentence=None):
    """The reply to an order (typed, said or a confirmation token): {"reply", "ok", "confirm"?, ...}.
    on_sentence(text): the voice, to say a reply with no actions while the brain is still writing it; "spoken" in
    the result is what was already said that way."""
    if token:
        intent = confirmar.take_pending(token)
        if intent:
            return acciones.run(intent)
        return {"reply": "Esa confirmación ha caducado. Pídemelo otra vez."}
    if en_pantalla.SCREEN["stop"] and en_pantalla.STOP_SCREEN.match(reglas.clean(text)):
        en_pantalla.SCREEN["stop"].set()
        return {"reply": "Vale, lo dejo."}
    ctx = assistant_context()
    intent = reglas.quick(text[:500], ctx)
    if intent:
        result = acciones.run(intent)
        if app.BRAIN:
            app.BRAIN.note(text[:500], result.get("reply", ""))
        return result
    if app.BRAIN and app.CONFIG.get("claude", True):
        result = app.BRAIN.ask(text[:500], ctx, situation(), [a[:300] for a in alts[:3]], on_sentence=on_sentence)
        if result:
            return result
    intent = reglas.interpret(text[:500], ctx)
    if not intent.get("do"):
        return {"reply": intent.get("say") or "No te he entendido.", "ok": False}
    if intent.get("confirm"):
        return {"reply": intent["confirm"], "confirm": confirmar.park(intent)}
    return acciones.run(intent)


def is_move(text):
    return bool(reglas.nav(reglas.clean(text)))
