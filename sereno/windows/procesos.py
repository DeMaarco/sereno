"""Running processes: exe names by pid, readable app names and the paths of everything running."""
import ctypes
import os
import re
import threading
from ctypes import wintypes

from sereno.windows import win32


# Names for the usual apps; the others are read from the exe's FileDescription.
APP_NAMES = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "spotify.exe": "Spotify",
             "discord.exe": "Discord", "steam.exe": "Steam", "steamwebhelper.exe": "Steam", "brave.exe": "Brave",
             "opera.exe": "Opera", "opera_gx.exe": "Opera GX", "vlc.exe": "VLC", "teams.exe": "Teams",
             "ms-teams.exe": "Teams", "whatsapp.exe": "WhatsApp", "obs64.exe": "OBS"}
_app_names = {}
version = ctypes.windll.version


def _file_description(path):
    size = version.GetFileVersionInfoSizeW(path, None)
    if not size:
        return ""
    buf = ctypes.create_string_buffer(size)
    if not version.GetFileVersionInfoW(path, 0, size, buf):
        return ""
    ptr, length = ctypes.c_void_p(), wintypes.UINT()
    if not version.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(ptr), ctypes.byref(length)) or length.value < 4:
        return ""
    lang, codepage = ctypes.cast(ptr, ctypes.POINTER(ctypes.c_ushort))[0:2]
    key = "\\StringFileInfo\\%04x%04x\\FileDescription" % (lang, codepage)
    if not version.VerQueryValueW(buf, key, ctypes.byref(ptr), ctypes.byref(length)) or not length.value:
        return ""
    return ctypes.wstring_at(ptr.value).strip()


def app_label(exe, pid=0):
    if exe in APP_NAMES:
        return APP_NAMES[exe]
    if exe not in _app_names:
        desc = ""
        handle = win32.kernel32.OpenProcess(0x1000, False, pid) if pid else None
        if handle:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if win32.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                desc = _file_description(buf.value)
            win32.kernel32.CloseHandle(handle)
        # Some games leave FileDescription empty or put the engine name there; fall back to a cleaned exe name.
        if not desc or len(desc) > 32 or re.search(r"(?i)shipping|launcher|helper|host", desc):
            fallback = re.sub(r"(?i)(-win64)?-shipping|-win64|win64|\.exe$", "", exe).replace("_", " ").strip().capitalize()
            if not handle:
                return fallback  # the process could not be read this time: try again next time, do not cache
            desc = fallback
        _app_names[exe] = desc
    return _app_names[exe]


_proc_names = {}
_proc_lock = threading.Lock()


def process_name(pid):
    """Exe name of a pid, cached by (pid, creation time): Windows reuses pids, so a pid alone once named a game
    "Chrome" in the mixer, and a failed lookup cached as "" hid the next process with that pid for good."""
    name, created = "", 0
    handle = win32.kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        times = [wintypes.FILETIME() for _ in range(4)]
        if win32.kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            created = filetime_to_int(times[0])
        with _proc_lock:
            cached = _proc_names.get(pid)
        if cached and cached[1] == created:
            win32.kernel32.CloseHandle(handle)
            return cached[0]
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if win32.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            name = os.path.basename(buf.value).lower()
        win32.kernel32.CloseHandle(handle)
    if not name:
        return ""  # not cached: the pid may belong to a new process next time
    with _proc_lock:
        if len(_proc_names) > 500:
            _proc_names.clear()
        _proc_names[pid] = (name, created)
    return name


def filetime_to_int(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def running_paths():
    pids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not ctypes.windll.psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
        return []
    paths = []
    buf = ctypes.create_unicode_buffer(520)
    for i in range(needed.value // ctypes.sizeof(wintypes.DWORD)):
        handle = win32.kernel32.OpenProcess(0x1000, False, pids[i]) if pids[i] else None
        if handle:
            size = wintypes.DWORD(520)
            if win32.kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                paths.append(os.path.normcase(buf.value))
            win32.kernel32.CloseHandle(handle)
    return paths
