"""What is playing: Windows' media controls (through media.ps1) and, as a fallback, window titles."""
import ctypes
import json
import os
import re
import subprocess
import threading
import time
from ctypes import wintypes

from sereno import app, rutas
from sereno.windows import procesos, win32


# ---------- What is playing (from window titles: cheap and needs no extra packages) ----------

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe", "arc.exe"}


def now_playing():
    windows = []

    def collect(hwnd, _):
        if win32.user32.IsWindowVisible(hwnd):
            n = win32.user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                win32.user32.GetWindowTextW(hwnd, buf, n + 1)
                pid = wintypes.DWORD()
                win32.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                windows.append((buf.value, pid.value))
        return True

    win32.user32.EnumWindows(EnumWindowsProc(collect), 0)
    youtube = None
    for title, pid in windows:
        if " - " not in title:
            continue
        name = procesos.process_name(pid)
        # Spotify only shows "Artist - Song" while playing; paused it shows "Spotify ...".
        if name == "spotify.exe" and not title.lower().startswith("spotify"):
            artist, _, song = title.partition(" - ")
            return {"source": "Spotify", "title": song, "artist": artist}
        if name in BROWSERS and youtube is None:
            m = re.match(r"^(?:\(\d+\)\s*)?(.+?) - YouTube( Music)?(\s|$)", title)
            if m:
                youtube = {"source": "YouTube Music" if m.group(2) else "YouTube", "title": m.group(1), "artist": ""}
    return youtube


def cover_path():
    """Where media.ps1 leaves the cover of what is playing."""
    return rutas.datos("cover.img")


class MediaWatcher:
    """Keeps media.ps1 running: it reads Windows' media controls (title, artist, cover, progress) with no extra packages."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.seen_at = 0.0
        os.makedirs(os.path.dirname(cover_path()), exist_ok=True)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        script = rutas.MEDIA_PS1
        while True:
            try:
                proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                     "-ParentPid", str(os.getpid()), "-CoverPath", cover_path()],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=win32.CREATE_NO_WINDOW,
                    encoding="utf-8", errors="replace")
                for line in proc.stdout:
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    with self.lock:
                        self.data, self.seen_at = data, time.time()
                proc.wait()
            except Exception:
                pass
            time.sleep(5)

    def current(self):
        with self.lock:
            if time.time() - self.seen_at > 5:
                return None
            return self.data


def media_source(app_id, title):
    low = (app_id or "").lower()
    if "spotif" in low:
        return "Spotify"
    # The app id is an exe name ("chrome.exe"), a packaged app ("AppleInc.AppleMusicWin_nzyj5cx40ttqa!App") or, for
    # Firefox, a hash. Whole-word browser names only: "arc" used to match "search" and "starcraft".
    exe = re.split(r"[\\/]", low)[-1]
    words = set(re.findall(r"[a-z]+", low))
    if exe in BROWSERS or words & {b.split(".")[0] for b in BROWSERS} or re.fullmatch(r"[0-9a-f]{16}", low):
        win = now_playing()
        if win and win["source"].startswith("YouTube"):
            return win["source"]
        return "Navegador"
    # Packaged app: the name is before "!" (after it comes the entry point, usually just "App").
    name = low.split("!")[0].split("_")[0].replace(".exe", "")
    return name.split(".")[-1].capitalize() or "Reproduciendo"


def playing_info():
    m = app.MEDIA.current()
    if m is None:
        try:
            return now_playing()
        except Exception:
            return None
    if not m.get("title"):
        return None
    return {
        "source": media_source(m.get("app"), m.get("title")),
        "title": m.get("title"), "artist": m.get("artist", ""), "album": m.get("album", ""),
        "status": m.get("status", ""), "position": m.get("position", 0), "duration": m.get("duration", 0),
        "updated": m.get("updated", 0), "cover": m.get("cover"),
    }
