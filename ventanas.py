"""Window handling by voice ("minimiza todo", "cierra Chrome") and spoken site names to web addresses.

Windows are closed with WM_CLOSE, like clicking the X: the app can still ask to save, nothing is killed."""
import ctypes
import os
import re
import unicodedata
from ctypes import wintypes
from urllib.parse import quote_plus

SITES = {
    "netflix": "https://www.netflix.com", "youtube": "https://www.youtube.com", "twitch": "https://www.twitch.tv",
    "correo": "https://mail.google.com", "mi correo": "https://mail.google.com", "gmail": "https://mail.google.com",
    "outlook": "https://outlook.live.com", "hotmail": "https://outlook.live.com",
    "calendario": "https://calendar.google.com", "drive": "https://drive.google.com",
    "prime video": "https://www.primevideo.com", "amazon prime": "https://www.primevideo.com",
    "disney": "https://www.disneyplus.com", "disney plus": "https://www.disneyplus.com",
    "hbo": "https://www.max.com", "max": "https://www.max.com", "amazon": "https://www.amazon.es",
    "whatsapp": "https://web.whatsapp.com", "twitter": "https://x.com", "x": "https://x.com",
    "instagram": "https://www.instagram.com", "reddit": "https://www.reddit.com", "github": "https://github.com",
    "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai", "maps": "https://maps.google.com",
    "google maps": "https://maps.google.com", "wikipedia": "https://es.wikipedia.org",
}
# Spoken name -> process name, for apps whose .exe is not called what people say.
PROCESS_ALIASES = {
    "edge": "msedge", "word": "winword", "powerpoint": "powerpnt", "bloc de notas": "notepad", "notas": "notepad",
    "explorador": "explorer", "explorador de archivos": "explorer", "archivos": "explorer", "carpetas": "explorer",
    "administrador de tareas": "taskmgr", "calculadora": "calculatorapp", "ajustes": "systemsettings",
    "configuracion": "systemsettings", "obs": "obs64", "vs code": "code", "visual studio code": "code",
}
NEVER_CLOSE = {"python", "pythonw", "dwm", "shellexperiencehost", "startmenuexperiencehost", "searchhost",
               "textinputhost", "lockapp"}
NEVER_TITLES = {"program manager"}  # explorer's desktop window: closing it opens the shutdown dialog

WM_CLOSE, WM_COMMAND = 0x0010, 0x0111
SW = {"minimizar": 6, "maximizar": 3, "restaurar": 9}
GWL_EXSTYLE, WS_EX_TOOLWINDOW = -20, 0x80


def norm(text):
    text = unicodedata.normalize("NFD", (text or "").lower())
    text = "".join(c for c in text if unicodedata.category(c) != "Mn")
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 .]", " ", text)).strip()


def web_url(spoken):
    """Address to open for a spoken site: known name, an address as said ("marca.com"), or the first search hit."""
    raw = (spoken or "").strip()
    if re.match(r"^https?://[^\s/]+\.[^\s]+$", raw):
        return raw
    q = re.sub(r"^(la web de|la pagina de|la página de|web de|pagina de|página de)\s+", "", norm(raw))
    q = re.sub(r"^(el|la|los|las|mi|mis)\s+", "", q) if q not in SITES else q
    if not q:
        raise ValueError("No sé qué web abrir.")
    if q in SITES:
        return SITES[q]
    compact = q.replace(" punto ", ".").replace(" ", "")
    if re.match(r"^[a-z0-9-]+(\.[a-z0-9-]+)*\.[a-z]{2,}(/\S*)?$", compact):
        return "https://" + compact
    # DuckDuckGo's "!ducky" jumps straight to the first result, so "abre la web del Real Madrid" lands on the site.
    return "https://duckduckgo.com/?q=" + quote_plus("!ducky " + q)


def match_windows(name, windows, closing=False):
    """windows: [(hwnd, title, process)] -> the hwnds that belong to the spoken app. Process name wins over title.
    closing: only sure matches, since a title guess could close the terminal or browser running something else."""
    spoken = re.sub(r"^(el|la|los|las)\s+", "", norm(name))
    q = PROCESS_ALIASES.get(spoken, spoken)
    if not q:
        return []
    compact = q.replace(" ", "")
    by_process = [w for w in windows if norm(w[2]).replace(" ", "") in (compact, compact + ".exe")]
    if by_process:
        return [w[0] for w in by_process]
    if closing:
        word = re.compile(r"\b%s\b" % re.escape(spoken))
        return [w[0] for w in windows if norm(w[2]).split(".")[0] == compact
                or norm(w[2]) == "applicationframehost" and word.search(norm(w[1]))]
    # Store apps all live in ApplicationFrameHost, so only their title says which app they are.
    return [w[0] for w in windows if len(compact) >= 3 and (compact in norm(w[2]).replace(" ", "")
                                                           or q in norm(w[1]) or spoken in norm(w[1]))]


user32 = ctypes.windll.user32 if os.name == "nt" else None


def _process_name(hwnd):
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
    if not handle:
        return ""
    try:
        buf, size = ctypes.create_unicode_buffer(520), wintypes.DWORD(520)
        if ctypes.windll.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            return os.path.splitext(os.path.basename(buf.value))[0]
    finally:
        ctypes.windll.kernel32.CloseHandle(handle)
    return ""


def list_windows():
    """Visible top-level app windows (the ones in the taskbar): [(hwnd, title, process)]."""
    found = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def visit(hwnd, _):
        if not user32.IsWindowVisible(hwnd) or user32.GetWindow(hwnd, 4) or \
                user32.GetWindowLongW(hwnd, GWL_EXSTYLE) & WS_EX_TOOLWINDOW:
            return True
        length = user32.GetWindowTextLengthW(hwnd)
        if not length:
            return True
        buf = ctypes.create_unicode_buffer(length + 1)
        user32.GetWindowTextW(hwnd, buf, length + 1)
        process = _process_name(hwnd)
        if buf.value.lower() not in NEVER_TITLES and process.lower() not in NEVER_CLOSE:
            found.append((hwnd, buf.value, process))
        return True
    user32.EnumWindows(visit, 0)
    return found


def minimize_all():
    # The taskbar's own "show desktop" command: same as Win+M, without faking keys while a game has focus.
    user32.PostMessageW(user32.FindWindowW("Shell_TrayWnd", None), WM_COMMAND, 419, 0)


def restore_all():
    user32.PostMessageW(user32.FindWindowW("Shell_TrayWnd", None), WM_COMMAND, 416, 0)


def act(action, name):
    """action: cerrar | minimizar | maximizar | restaurar | enfocar. Returns how many windows it touched."""
    hwnds = match_windows(name, list_windows(), closing=action == "cerrar")
    for hwnd in hwnds:
        if action == "cerrar":
            user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
        elif action == "enfocar":
            user32.ShowWindow(hwnd, SW["restaurar"] if user32.IsIconic(hwnd) else 5)
            user32.SetForegroundWindow(hwnd)
        else:
            user32.ShowWindow(hwnd, SW[action])
    return len(hwnds)


def run(action, name=None):
    """Spoken reply for a window order."""
    if action == "minimizar_todo":
        minimize_all()
        return "Ventanas minimizadas."
    if action == "restaurar_todo":
        restore_all()
        return "Ventanas restauradas."
    if not name:
        raise ValueError("¿Qué ventana?")
    n = act(action, name)
    if not n:
        return "No veo ninguna ventana de %s abierta." % name
    verb = {"cerrar": "Cierro", "minimizar": "Minimizo", "maximizar": "Maximizo", "restaurar": "Restauro",
            "enfocar": "Te pongo"}[action]
    return "%s %s." % (verb, name)
