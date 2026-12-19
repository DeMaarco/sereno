"""The PC itself: the panel's buttons, shutting down, good night, typing, games, windows and moving around a page,
private mode and being told to be quiet."""
import ctypes
import subprocess

from sereno import app, config
from sereno.acciones import accion, botones, confirmar
from sereno.asistente import reglas
from sereno.servicios import juegos, uso
from sereno.windows import monitor, teclado, ventanas, win32


def _boton_que_pregunta(intent):
    return bool((config.find_action(intent.get("id")) or {}).get("confirm"))


@accion("action", confirmar=_boton_que_pregunta)
def boton(intent):
    action = config.find_action(intent["id"])
    if not action:
        return {"reply": "Ese botón ya no está en el panel."}
    botones.run_action(action)
    uso.count_use(action["id"])
    if action["id"] in ("clip", "record", "gameshot"):
        app.SESSIONS.clip()
    if intent.get("say") is None:
        return ("Abriendo %s." if action["type"] in ("open", "run") else "Hecho: %s.") % action["label"]
    return None


def schedule_shutdown(seconds):
    # Windows refuses a new countdown while another is running, so a new time replaces the old one.
    subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=win32.CREATE_NO_WINDOW)
    subprocess.Popen(["shutdown", "/s", "/t", str(min(int(seconds), 315359999))], creationflags=win32.CREATE_NO_WINDOW)


@accion("shutdown_in", confirmar=True)
def apagar_en(intent):
    schedule_shutdown(intent["seconds"])


@accion("goodnight", confirmar=lambda intent: bool(intent.get("shutdown")))
def buenas_noches(intent):
    if (app.STATS.playing or {}).get("status") == "Playing":
        teclado.press_keys("media_play_pause")
    secs = intent.get("shutdown")
    extra = {}
    if secs:
        schedule_shutdown(secs)
        extra["cancel"] = "cancelshutdown"
    # With the PC about to go off, keep the screen on so Windows' countdown warning can be seen.
    if not secs or secs > 60:
        # Posted rather than sent: a broadcast SendMessage waits on every window and can hang on a frozen one.
        ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
    say = intent.get("say") or ("Buenas noches. Apago el PC en %s; si no quieres, dale a cancelar." %
                                reglas.human_time(secs) if secs else
                                "Buenas noches. He pausado la música y apagado la pantalla.")
    return dict(extra, say=say)


@accion("status")
def como_va_el_pc(intent):
    return monitor.status_reply(app.STATS.snapshot())


@accion("type")
def escribir(intent):
    teclado.type_text(intent["text"])


@accion("game")
def jugar(intent):
    juegos.launch_game(intent["appid"])
    uso.count_use("game:" + intent["appid"])


@accion("window")
def ventana(intent):
    return ventanas.run(intent["action"], intent.get("name"))


@accion("nav")
def moverse(intent):
    if app.GAME.on:
        return {"reply": "Estás jugando; no toco el teclado.", "ok": False}
    ventanas.navigate(intent["key"], intent.get("count", 1))
    return {"reply": "", "ok": True, "quiet": True}


@accion("hush")
def callar(intent):
    # The wake word already cut the reply; what was waiting for a yes is dropped too, and nothing is said.
    app.VOICE._cut("callado por voz")
    confirmar.descartar()
    return {"reply": "", "ok": True}


@accion("private")
def modo_privado(intent):
    app.VOICE.set_private(intent["on"])
    if intent["on"]:
        return "Modo privado: micrófono apagado y no escucho nada. Para volver, toca el candado del panel."
    return "Modo privado desactivado. Vuelvo a escucharte."
