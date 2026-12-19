"""Runs the on-screen agent (windows/pantalla.py) in the background, so "para" can stop it."""
import re
import subprocess
import threading
import time

from sereno import app
from sereno.acciones import accion, confirmar
from sereno.asistente import reglas
from sereno.windows import archivos, pantalla, teclado, ventanas


SCREEN = {"stop": None}  # threading.Event of the on-screen task running now
SCREEN_WAIT = 8  # seconds an on-screen task may hold the reply; longer ones are announced when they end
# The whole sentence only: "para la música" during a task is still about the music.
STOP_SCREEN = re.compile(r"^(para|parar|paralo|parala|detente|stop|cancela|cancelalo|dejalo|quieto|basta)"
                         r"(?: ya)?(?: jarvis)?$")


def watch_opened(name, announce, titles=None, sleep=time.sleep, tries=16):
    """Says so when no window named like `name` shows up within ~8 s: opening is done quietly now, so a page that
    never opened would otherwise go unnoticed. Runs in the background, so it adds no wait when all goes well."""
    titles = titles or (lambda: [w[1] for w in ventanas.list_windows()])
    words = [w for w in ventanas.norm(name).split() if len(w) >= 3] or [ventanas.norm(name)]
    for _ in range(tries):
        if any(any(w in ventanas.norm(t) for w in words) for t in titles()):
            return
        sleep(0.5)
    announce("No veo que se haya abierto %s." % name)


def screen_task(intent):
    """Runs the on-screen agent; when it stops before a step it cannot undo, parks the rest for the user's yes.
    Returns (spoken reply, confirmation token or None)."""
    hwnd, name = intent.get("hwnd"), intent.get("name")
    if not hwnd or not pantalla.user32.IsWindow(hwnd):
        name = name or pantalla.app_in_goal(intent["goal"])
        hwnd = pantalla.find_window(name)
        if not hwnd and name:
            # Closed with the X, WhatsApp keeps running in the tray with no window; opening the app brings it back.
            try:
                archivos.open_program(name, reglas.best_match)
            except (OSError, ValueError, subprocess.SubprocessError):
                pass
        # "Abre WhatsApp y escríbele a Paco": the app was launched a moment ago and its window may not be there yet.
        for _ in range(16 if name else 0):
            if hwnd:
                break
            time.sleep(0.5)
            hwnd = pantalla.find_window(name)
    if not hwnd:
        return ("No veo ninguna ventana de %s abierta." % name if name
                else "Dime en qué programa lo hago."), None
    if SCREEN["stop"]:
        return "Ya estoy con otra cosa en la pantalla. Si quieres que la deje, dime «para».", None
    stop, box = threading.Event(), {}
    SCREEN["stop"] = stop

    def work():
        try:
            # While gaming the window stays behind the game: a key press that needs it in front asks first.
            box["out"] = pantalla.run(intent["goal"], app.BRAIN.decide,
                                      pantalla.UIABackend(hwnd, teclado.type_text, background=app.GAME.on),
                                      history=intent.get("history"), approved=intent.get("approved"), stop=stop.is_set,
                                      site=intent.get("site"), login_ok=intent.get("login_ok", False))
        except Exception as exc:
            app.VOICE._log("pantalla: %s" % exc)
            box["out"] = {"say": "No he podido hacerlo en la pantalla."}
        finally:
            SCREEN["stop"] = None

    # A web booking takes minutes; run on the voice thread, it left Jarvis deaf to "para" all that time.
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(SCREEN_WAIT)
    if not worker.is_alive():
        return confirmar.park_screen(intent, hwnd, box["out"])

    def later():
        worker.join()
        if not stop.is_set():
            say, token = confirmar.park_screen(intent, hwnd, box["out"])
            app.VOICE.announce(say, confirm=token)
    threading.Thread(target=later, daemon=True).start()
    return "Sigo con ello y te aviso cuando acabe. Si quieres que pare, dime «para».", None


@accion("screen")
def en_la_pantalla(intent):
    say, token = screen_task(intent)
    return {"say": say, "confirm": token} if token else say
