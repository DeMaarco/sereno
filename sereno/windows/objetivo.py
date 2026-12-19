"""Which window an on-screen task acts on: the app the user named, the one the goal mentions, or the one in front;
never the panel's own window."""
import ctypes
import re

from sereno.windows import pantalla, uia


BROWSER_WORDS = ("navegador", "el navegador", "browser", "internet", "la web")
BROWSERS = ("chrome", "msedge", "firefox", "brave", "opera", "vivaldi", "helium", "zen", "librewolf")


def is_panel(title):
    """The panel's page or its console ("Panel de escritorio"): never a window to act on."""
    title = pantalla.norm(title)
    return title in ("panel", "panel de escritorio") or title.startswith("panel -")


def find_window(name):
    """hwnd of the spoken app, or of the window in front when no app is named. Never the panel's own window."""
    from sereno.asistente import reglas
    from sereno.windows import ventanas
    if name and pantalla.norm(name) in BROWSER_WORDS:
        # The topmost browser window: the one a page was just opened in.
        return next((w[0] for w in ventanas.list_windows() if w[2].lower().split(".")[0] in BROWSERS), None)
    if name:
        windows = [w for w in ventanas.list_windows() if not is_panel(w[1])]
        hwnds = ventanas.match_windows(name, windows)
        if not hwnds:
            # Whisper writes "WhatsApp" as "Wasp" or "wasap": the closest app name still finds it. A window is known
            # by its process ("WhatsApp.Root" -> "WhatsApp") and the last part of its title ("... - Discord").
            names = [(w[0], n) for w in windows
                     for n in {w[2].split(".")[0], re.split(r" [-|] ", w[1])[-1], w[1]} if n]
            best = reglas.best_match(name, names, key=lambda x: x[1], threshold=0.6)
            hwnds = [best[0]] if best else []
        if not hwnds:
            return None
        # A Store app's process window (SystemSettings) is an empty shell; its controls hang from the
        # ApplicationFrameHost window with the same title.
        title = next(w[1] for w in windows if w[0] == hwnds[0])
        return next((w[0] for w in windows if w[2].lower() == "applicationframehost" and w[1] == title), hwnds[0])
    hwnd = uia.user32.GetForegroundWindow()
    return None if not hwnd or is_panel(window_title(hwnd)) else hwnd


def app_in_goal(goal):
    """App of an open window that the goal names ("escribe por WhatsApp que ya estoy"), for when the brain picked out
    no app: the window in front may be any app on any screen."""
    from sereno.windows import ventanas
    said = " %s " % pantalla.norm(goal)
    for _, title, process in ventanas.list_windows():
        if is_panel(title):
            continue
        for name in (process.split(".")[0], re.split(r" [-|] ", title)[-1]):
            if len(name) >= 3 and " %s " % pantalla.norm(name) in said:
                return name
    return None


def window_title(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    uia.user32.GetWindowTextW(hwnd, buf, 256)
    return buf.value
