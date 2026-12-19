import collections
import ctypes
import datetime
import html
import json
import math
import os
import re
import secrets
import shutil
import socket
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote_plus

import agenda
import archivos
import asistente
import calendario
import cerebro
import laboratorio
import correo
import memoria
import musica
import nombres
import notificaciones
import pantalla
import partida
import recordatorios
import tiempo
import ventanas

BASE = os.path.dirname(os.path.abspath(__file__))
# SERENO_DATA / SERENO_CONFIG let the tests run against a temporary folder instead of the user's real data and PIN.
DATA = os.environ.get("SERENO_DATA") or os.path.join(BASE, "data")
CONFIG_PATH = os.environ.get("SERENO_CONFIG") or os.path.join(BASE, "panel-config.json")
# data/ is git-ignored: a fresh clone run without instalar.bat does not have it, and every store below writes there.
os.makedirs(DATA, exist_ok=True)
STATIC = os.path.join(BASE, "web")
CREATE_NO_WINDOW = 0x08000000
CONFIG_VERSION = 4
LOCAL_MODEL = "nemotron-3.5-bolt-e4b-artemis"  # in LM Studio; panel-config.json "local_model" picks another

DEFAULT_ACTIONS = [
    {"id": "prev", "page": "musica", "label": "Anterior", "icon": "⏮", "type": "keys", "value": "media_prev"},
    {"id": "playpause", "page": "musica", "label": "Play / Pausa", "icon": "⏯", "type": "keys", "value": "media_play_pause"},
    {"id": "next", "page": "musica", "label": "Siguiente", "icon": "⏭", "type": "keys", "value": "media_next"},
    {"id": "mute", "page": "musica", "label": "Silenciar", "icon": "🔇", "type": "audio", "value": "mute_toggle"},
    {"id": "mic", "page": "musica", "label": "Micrófono", "icon": "🎙️", "type": "audio", "value": "mic_toggle"},

    {"id": "youtube", "page": "atajos", "label": "YouTube", "icon": "▶️", "type": "open", "value": "https://www.youtube.com"},
    {"id": "spotify", "page": "atajos", "label": "Spotify", "icon": "🎧", "type": "open", "value": "spotify:"},
    {"id": "discord", "page": "atajos", "label": "Discord", "icon": "💬", "type": "open", "value": "discord://"},
    {"id": "browser", "page": "atajos", "label": "Navegador", "icon": "🌐", "type": "open", "value": "https://www.google.com"},
    {"id": "explorer", "page": "atajos", "label": "Archivos", "icon": "📁", "type": "keys", "value": "win+e"},
    {"id": "desktop", "page": "atajos", "label": "Escritorio", "icon": "🖥️", "type": "keys", "value": "win+d"},
    {"id": "alttab", "page": "atajos", "label": "Cambiar ventana", "icon": "🔀", "type": "keys", "value": "alt+tab"},
    {"id": "whatsapp", "page": "atajos", "label": "WhatsApp", "icon": "💬", "type": "open",
     "value": r"shell:AppsFolder\5319275A.WhatsAppDesktop_cv1g1gvanyjgm!App"},
    {"id": "t3code", "page": "atajos", "label": "T3 Code", "icon": "⌨️", "type": "open",
     "value": os.path.expandvars(r"%APPDATA%\Microsoft\Windows\Start Menu\Programs\T3 Code (Beta).lnk")},
    {"id": "obs", "page": "atajos", "label": "OBS", "icon": "🎥", "type": "open",
     "value": r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\OBS Studio.lnk"},
    {"id": "terminal", "page": "atajos", "label": "Terminal", "icon": "🖥️", "type": "open",
     "value": r"shell:AppsFolder\Microsoft.WindowsTerminal_8wekyb3d8bbwe!App"},
    {"id": "taskmgr", "page": "atajos", "label": "Tareas", "icon": "📊", "type": "keys", "value": "ctrl+shift+esc"},

    {"id": "steam", "page": "juego", "label": "Steam", "icon": "🎮", "type": "open", "value": "steam://open/main"},
    {"id": "gamebar", "page": "juego", "label": "Game Bar", "icon": "🟩", "type": "keys", "value": "win+g"},
    {"id": "clip", "page": "juego", "label": "Clip 30 s", "icon": "⏪", "type": "keys", "value": "win+alt+g"},
    {"id": "record", "page": "juego", "label": "Grabar", "icon": "🔴", "type": "keys", "value": "win+alt+r"},
    {"id": "gameshot", "page": "juego", "label": "Captura", "icon": "📸", "type": "keys", "value": "win+alt+printscreen"},
    # Discord's own global keybinds (Ajustes > Atajos de teclado); its voice API needs an approval we don't have.
    {"id": "discordmute", "page": "juego", "label": "Silenciarme en Discord", "icon": "🎙️", "type": "keys",
     "value": "ctrl+shift+m"},
    {"id": "discorddeafen", "page": "juego", "label": "Ensordecer en Discord", "icon": "🎧", "type": "keys",
     "value": "ctrl+shift+d"},

    {"id": "lock", "page": "sistema", "label": "Bloquear", "icon": "🔒", "type": "system", "value": "lock"},
    {"id": "monitoroff", "page": "sistema", "label": "Apagar pantalla", "icon": "🌑", "type": "system", "value": "monitor_off"},
    {"id": "sleep", "page": "sistema", "label": "Suspender", "icon": "🌙", "type": "system", "value": "sleep", "confirm": True},
    {"id": "restart", "page": "sistema", "label": "Reiniciar", "icon": "🔄", "type": "system", "value": "restart", "confirm": True},
    {"id": "shutdown", "page": "sistema", "label": "Apagar", "icon": "⏻", "type": "system", "value": "shutdown", "confirm": True},
    {"id": "cancelshutdown", "page": "sistema", "label": "Cancelar apagado", "icon": "✋", "type": "system", "value": "cancel_shutdown"},
    {"id": "settings", "page": "sistema", "label": "Configuración", "icon": "⚙️", "type": "open", "value": "ms-settings:"},
    {"id": "calc", "page": "sistema", "label": "Calculadora", "icon": "🧮", "type": "run", "value": ["calc.exe"]},
]

VK = {
    "ctrl": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "tab": 0x09, "esc": 0x1B, "enter": 0x0D,
    "space": 0x20, "backspace": 0x08, "delete": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21,
    "pagedown": 0x22, "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "printscreen": 0x2C,
    "volume_mute": 0xAD, "volume_down": 0xAE, "volume_up": 0xAF, "media_next": 0xB0,
    "media_prev": 0xB1, "media_stop": 0xB2, "media_play_pause": 0xB3,
}
VK.update({chr(c): c - 32 for c in range(ord("a"), ord("z") + 1)})
VK.update({str(d): 0x30 + d for d in range(10)})
VK.update({"f%d" % n: 0x6F + n for n in range(1, 13)})
EXTENDED = {0x2E, 0x24, 0x23, 0x21, 0x22, 0x25, 0x26, 0x27, 0x28, 0x5B, 0x2C} | set(range(0xAD, 0xB4))

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ole32 = ctypes.windll.ole32
kernel32.GetTickCount64.restype = ctypes.c_ulonglong


def load_config():
    if os.path.exists(CONFIG_PATH):
        # utf-8-sig: Notepad and PowerShell 5.1 save JSON with a BOM.
        with open(CONFIG_PATH, encoding="utf-8-sig") as f:
            cfg = json.load(f)
    else:
        cfg = {}
    changed = False
    defaults = {"port": 8800, "pin": "%06d" % secrets.randbelow(1000000), "tokens": [], "actions": DEFAULT_ACTIONS}
    for key, value in defaults.items():
        if key not in cfg:
            cfg[key] = value
            changed = True
    if cfg.get("version", 1) < 3:
        cfg["actions"] = DEFAULT_ACTIONS
        changed = True
    if cfg.get("version", 1) < CONFIG_VERSION:
        # Version 4 only adds the Discord buttons: keep the user's own buttons.
        ids = {a["id"] for a in cfg["actions"]}
        cfg["actions"] += [a for a in DEFAULT_ACTIONS
                           if a["id"] in ("discordmute", "discorddeafen") and a["id"] not in ids]
        cfg["version"] = CONFIG_VERSION
        changed = True
    if changed:
        save_config(cfg)
    return cfg


def save_config(cfg):
    tmp = CONFIG_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, CONFIG_PATH)


# ---------- Windows audio (Core Audio through raw COM vtables, so no extra packages are needed) ----------

class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p("{%s}" % text), ctypes.byref(g))
    return g


CLSID_MMDeviceEnumerator = _guid("BCDE0395-E52F-467C-8E3D-C4579291692E")
IID_IMMDeviceEnumerator = _guid("A95664D2-9614-4F35-A746-DE8DB63617E6")
IID_IAudioEndpointVolume = _guid("5CDF2C82-841E-4546-9722-0CF74078229A")
RENDER, CAPTURE = 0, 1


def _vcall(obj, index, argtypes, *args):
    vtable = ctypes.cast(ctypes.c_void_p(obj), ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    fn = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, *argtypes)(vtable[index])
    hr = fn(obj, *args)
    if hr < 0:
        raise OSError("COM error 0x%08X" % (hr & 0xFFFFFFFF))
    return hr


def _with_endpoint(flow, work):
    init = ole32.CoInitializeEx(None, 0)
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 23,
                                    ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum))
        if hr < 0:
            return None
        try:
            _vcall(enum.value, 4, (ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)), flow, 1, ctypes.byref(dev))
        except OSError:
            return None
        _vcall(dev.value, 3, (ctypes.POINTER(GUID), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),
               ctypes.byref(IID_IAudioEndpointVolume), 23, None, ctypes.byref(vol))
        return work(vol.value)
    finally:
        for obj in (vol, dev, enum):
            if obj.value:
                _vcall(obj.value, 2, ())
        if init >= 0:
            ole32.CoUninitialize()


def _get_level(vol):
    level = ctypes.c_float()
    _vcall(vol, 9, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(level))
    return level.value


def _get_mute(vol):
    muted = ctypes.c_int()
    _vcall(vol, 15, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(muted))
    return bool(muted.value)


def audio_state():
    out = _with_endpoint(RENDER, lambda v: (round(_get_level(v) * 100), _get_mute(v)))
    mic = _with_endpoint(CAPTURE, _get_mute)
    return {"volume": out[0] if out else None, "muted": out[1] if out else None, "mic_muted": mic}


def set_volume(percent):
    if not math.isfinite(percent):
        raise ValueError("Volumen no válido")
    level = max(0.0, min(1.0, percent / 100.0))

    def work(v):
        _vcall(v, 7, (ctypes.c_float, ctypes.c_void_p), level, None)
        if level > 0 and _get_mute(v):
            _vcall(v, 14, (ctypes.c_int, ctypes.c_void_p), 0, None)
        return True
    if _with_endpoint(RENDER, work) is None:
        raise ValueError("No hay altavoces o auriculares activos")


def toggle_mute(flow):
    def work(v):
        new = 0 if _get_mute(v) else 1
        _vcall(v, 14, (ctypes.c_int, ctypes.c_void_p), new, None)
        return True
    if _with_endpoint(flow, work) is None:
        raise ValueError("No hay micrófono" if flow == CAPTURE else "No hay altavoces o auriculares activos")


def set_mute(flow, on):
    def work(v):
        _vcall(v, 14, (ctypes.c_int, ctypes.c_void_p), 1 if on else 0, None)
        return True
    if _with_endpoint(flow, work) is None:
        raise ValueError("No hay micrófono" if flow == CAPTURE else "No hay altavoces o auriculares activos")


# ---------- Output devices and per-app volume ----------

# IPolicyConfig is undocumented but is what the Windows sound settings use to change the default device.
CLSID_PolicyConfig = _guid("870AF99C-171D-4F9E-AF0D-E63DF40C2BC9")
IID_IPolicyConfig = _guid("F8679F50-850A-41CF-9C72-430F290290C8")
IID_IAudioSessionManager2 = _guid("77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F")
IID_IAudioSessionControl2 = _guid("BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D")
IID_ISimpleAudioVolume = _guid("87CE5498-68D6-44E5-9215-6DA47EF883D8")
ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("val", ctypes.c_void_p), ("pad", ctypes.c_void_p)]


PKEY_FriendlyName = PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)
APP_NAMES = {"chrome.exe": "Chrome", "msedge.exe": "Edge", "firefox.exe": "Firefox", "spotify.exe": "Spotify",
             "discord.exe": "Discord", "steam.exe": "Steam", "steamwebhelper.exe": "Steam", "brave.exe": "Brave",
             "opera.exe": "Opera", "opera_gx.exe": "Opera GX", "vlc.exe": "VLC", "teams.exe": "Teams",
             "ms-teams.exe": "Teams", "whatsapp.exe": "WhatsApp", "obs64.exe": "OBS"}


def _release(*objs):
    for obj in objs:
        if obj.value:
            _vcall(obj.value, 2, ())
            obj.value = None


def _with_enumerator(work):
    init = ole32.CoInitializeEx(None, 0)
    enum = ctypes.c_void_p()
    try:
        if ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 23,
                                  ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum)) < 0:
            return None
        return work(enum.value)
    finally:
        _release(enum)
        if init >= 0:
            ole32.CoUninitialize()


def _device_id(dev):
    p = ctypes.c_void_p()
    _vcall(dev, 5, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(p))
    try:
        return ctypes.wstring_at(p.value)
    finally:
        ole32.CoTaskMemFree(p)


def _device_name(dev):
    store = ctypes.c_void_p()
    _vcall(dev, 4, (wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)), 0, ctypes.byref(store))
    try:
        pv = PROPVARIANT()
        _vcall(store.value, 5, (ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)),
               ctypes.byref(PKEY_FriendlyName), ctypes.byref(pv))
        name = ctypes.wstring_at(pv.val) if pv.vt == 31 and pv.val else ""
        ole32.PropVariantClear(ctypes.byref(pv))
        return name
    finally:
        _release(store)


def output_devices():
    def work(enum):
        default, coll = ctypes.c_void_p(), ctypes.c_void_p()
        default_id = None
        try:
            _vcall(enum, 4, (ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)), RENDER, 1, ctypes.byref(default))
            default_id = _device_id(default.value)
        except OSError:
            pass
        finally:
            _release(default)
        out = []
        _vcall(enum, 3, (ctypes.c_int, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)), RENDER, 1, ctypes.byref(coll))
        try:
            count = wintypes.UINT()
            _vcall(coll.value, 3, (ctypes.POINTER(wintypes.UINT),), ctypes.byref(count))
            for i in range(count.value):
                dev = ctypes.c_void_p()
                _vcall(coll.value, 4, (wintypes.UINT, ctypes.POINTER(ctypes.c_void_p)), i, ctypes.byref(dev))
                try:
                    did = _device_id(dev.value)
                    name = _device_name(dev.value)
                    item = {"id": did, "name": name, "default": did == default_id}
                    item.update(device_info(name))
                    out.append(item)
                finally:
                    _release(dev)
        finally:
            _release(coll)
        return out
    return _with_enumerator(work) or []


def set_output_device(device_id):
    if device_id not in [d["id"] for d in output_devices()]:
        raise ValueError("Ese dispositivo ya no está conectado")
    init = ole32.CoInitializeEx(None, 0)
    policy = ctypes.c_void_p()
    try:
        hr = ole32.CoCreateInstance(ctypes.byref(CLSID_PolicyConfig), None, 23, ctypes.byref(IID_IPolicyConfig), ctypes.byref(policy))
        if hr < 0:
            raise OSError("No se puede cambiar la salida de audio")
        for role in (0, 1, 2):
            _vcall(policy.value, 13, (ctypes.c_wchar_p, ctypes.c_int), device_id, role)
    finally:
        _release(policy)
        if init >= 0:
            ole32.CoUninitialize()


def _each_session(enum, fn):
    """Calls fn(pid, simple_volume, state) for every audio session of the default output device."""
    dev, mgr, sessions = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        try:
            _vcall(enum, 4, (ctypes.c_int, ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)), RENDER, 1, ctypes.byref(dev))
        except OSError:
            return
        _vcall(dev.value, 3, (ctypes.POINTER(GUID), ctypes.c_uint, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)),
               ctypes.byref(IID_IAudioSessionManager2), 23, None, ctypes.byref(mgr))
        _vcall(mgr.value, 5, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(sessions))
        count = ctypes.c_int()
        _vcall(sessions.value, 3, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(count))
        for i in range(count.value):
            ctl, ctl2, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
            try:
                _vcall(sessions.value, 4, (ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)), i, ctypes.byref(ctl))
                qi = (ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p))
                _vcall(ctl.value, 0, qi, ctypes.byref(IID_IAudioSessionControl2), ctypes.byref(ctl2))
                _vcall(ctl.value, 0, qi, ctypes.byref(IID_ISimpleAudioVolume), ctypes.byref(vol))
                state = ctypes.c_int()
                _vcall(ctl.value, 3, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(state))
                pid = wintypes.DWORD()
                _vcall(ctl2.value, 14, (ctypes.POINTER(wintypes.DWORD),), ctypes.byref(pid))
                fn(pid.value, vol.value, state.value)
            except OSError:
                continue
            finally:
                _release(vol, ctl2, ctl)
    finally:
        _release(sessions, mgr, dev)


GENERIC_OUTPUTS = ("speakers", "altavoces", "auriculares", "headphones", "headset", "auricular")


def device_info(name):
    """Readable label and kind: Windows names are like "Speakers (2- HyperX Cloud ...)" or "1 - ASUS VG249 (AMD HD Audio)"."""
    m = re.match(r"^(.*?) \((.*)\)$", name)
    outer, inner = (m.group(1), m.group(2)) if m else (name, "")
    generic = outer.strip().lower() in GENERIC_OUTPUTS
    label = re.sub(r"^\d+\s*-\s*", "", inner if generic and inner else outer)
    # "HyperX Cloud Stinger Core (Wireless) – PS" -> "HyperX Cloud Stinger Core": the tail is driver noise.
    label = re.sub(r"\s*\([^)]*\)|\s+[–-]\s+.*$", "", label).strip()
    low = name.lower()
    if re.search(r"dualsense|controller|xbox|mando", low):
        kind = "pad"
    elif re.search(r"hyperx|headset|headphone|auricular|cloud|arctis|kraken|buds|airpods|cascos", low):
        kind = "headset"
    elif not generic or re.search(r"hdmi|displayport|high definition audio device", low):
        kind = "monitor"
    else:
        kind = "speaker"
    return {"label": label or name, "kind": kind}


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
        handle = kernel32.OpenProcess(0x1000, False, pid) if pid else None
        if handle:
            buf = ctypes.create_unicode_buffer(520)
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                desc = _file_description(buf.value)
            kernel32.CloseHandle(handle)
        # Some games leave FileDescription empty or put the engine name there; fall back to a cleaned exe name.
        if not desc or len(desc) > 32 or re.search(r"(?i)shipping|launcher|helper|host", desc):
            fallback = re.sub(r"(?i)(-win64)?-shipping|-win64|win64|\.exe$", "", exe).replace("_", " ").strip().capitalize()
            if not handle:
                return fallback  # the process could not be read this time: try again next time, do not cache
            desc = fallback
        _app_names[exe] = desc
    return _app_names[exe]


def audio_apps():
    apps = {}

    def each(pid, vol, state):
        exe = _process_name(pid) if pid else ""
        # State 2 = expired session; pid 0 = Windows system sounds.
        if not exe or state == 2 or re.search(r"(?i)overlay|crashpad|crashhandler", exe):
            return
        level, muted = ctypes.c_float(), ctypes.c_int()
        _vcall(vol, 4, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(level))
        _vcall(vol, 6, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(muted))
        app = apps.get(exe)
        if app is None:
            apps[exe] = {"app": exe, "name": app_label(exe, pid), "volume": round(level.value * 100),
                         "muted": bool(muted.value), "active": state == 1}
        else:
            app["active"] = app["active"] or state == 1
    _with_enumerator(lambda enum: _each_session(enum, each))
    return sorted(apps.values(), key=lambda a: (not a["active"], a["name"].lower()))


def set_app_volume(exe, level=None, mute=None, delta=None):
    if any(v is not None and not math.isfinite(v) for v in (level, delta)):
        raise ValueError("Volumen no válido")
    found = []

    def each(pid, vol, state):
        if not pid or _process_name(pid) != exe:
            return
        new = level
        if delta is not None:
            cur = ctypes.c_float()
            _vcall(vol, 4, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(cur))
            new = cur.value * 100 + delta
        if new is not None:
            _vcall(vol, 3, (ctypes.c_float, ctypes.c_void_p), max(0.0, min(1.0, new / 100.0)), None)
        if mute is not None:
            _vcall(vol, 5, (ctypes.c_int, ctypes.c_void_p), 1 if mute else 0, None)
        found.append(pid)
    _with_enumerator(lambda enum: _each_session(enum, each))
    if not found:
        raise ValueError("Esa app ya no tiene sonido abierto")


# ---------- What is playing (from window titles: cheap and needs no extra packages) ----------

EnumWindowsProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
BROWSERS = {"chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "opera_gx.exe", "vivaldi.exe", "arc.exe"}
_proc_names = {}
_proc_lock = threading.Lock()


def _process_name(pid):
    """Exe name of a pid, cached by (pid, creation time): Windows reuses pids, so a pid alone once named a game
    "Chrome" in the mixer, and a failed lookup cached as "" hid the next process with that pid for good."""
    name, created = "", 0
    handle = kernel32.OpenProcess(0x1000, False, pid)
    if handle:
        times = [wintypes.FILETIME() for _ in range(4)]
        if kernel32.GetProcessTimes(handle, *[ctypes.byref(t) for t in times]):
            created = filetime_to_int(times[0])
        with _proc_lock:
            cached = _proc_names.get(pid)
        if cached and cached[1] == created:
            kernel32.CloseHandle(handle)
            return cached[0]
        buf = ctypes.create_unicode_buffer(520)
        size = wintypes.DWORD(520)
        if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            name = os.path.basename(buf.value).lower()
        kernel32.CloseHandle(handle)
    if not name:
        return ""  # not cached: the pid may belong to a new process next time
    with _proc_lock:
        if len(_proc_names) > 500:
            _proc_names.clear()
        _proc_names[pid] = (name, created)
    return name


def now_playing():
    windows = []

    def collect(hwnd, _):
        if user32.IsWindowVisible(hwnd):
            n = user32.GetWindowTextLengthW(hwnd)
            if n:
                buf = ctypes.create_unicode_buffer(n + 1)
                user32.GetWindowTextW(hwnd, buf, n + 1)
                pid = wintypes.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                windows.append((buf.value, pid.value))
        return True

    user32.EnumWindows(EnumWindowsProc(collect), 0)
    youtube = None
    for title, pid in windows:
        if " - " not in title:
            continue
        name = _process_name(pid)
        # Spotify only shows "Artist - Song" while playing; paused it shows "Spotify ...".
        if name == "spotify.exe" and not title.lower().startswith("spotify"):
            artist, _, song = title.partition(" - ")
            return {"source": "Spotify", "title": song, "artist": artist}
        if name in BROWSERS and youtube is None:
            m = re.match(r"^(?:\(\d+\)\s*)?(.+?) - YouTube( Music)?(\s|$)", title)
            if m:
                youtube = {"source": "YouTube Music" if m.group(2) else "YouTube", "title": m.group(1), "artist": ""}
    return youtube


COVER_PATH = os.path.join(DATA, "cover.img")


class MediaWatcher:
    """Keeps media.ps1 running: it reads Windows' media controls (title, artist, cover, progress) with no extra packages."""

    def __init__(self):
        self.lock = threading.Lock()
        self.data = None
        self.seen_at = 0.0
        os.makedirs(os.path.dirname(COVER_PATH), exist_ok=True)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        script = os.path.join(BASE, "media.ps1")
        while True:
            try:
                proc = subprocess.Popen(
                    ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", script,
                     "-ParentPid", str(os.getpid()), "-CoverPath", COVER_PATH],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=CREATE_NO_WINDOW,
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


def media_source(app, title):
    low = (app or "").lower()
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
    m = MEDIA.current()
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


# ---------- System stats ----------

class MEMORYSTATUSEX(ctypes.Structure):
    _fields_ = [
        ("dwLength", wintypes.DWORD), ("dwMemoryLoad", wintypes.DWORD),
        ("ullTotalPhys", ctypes.c_ulonglong), ("ullAvailPhys", ctypes.c_ulonglong),
        ("ullTotalPageFile", ctypes.c_ulonglong), ("ullAvailPageFile", ctypes.c_ulonglong),
        ("ullTotalVirtual", ctypes.c_ulonglong), ("ullAvailVirtual", ctypes.c_ulonglong),
        ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
    ]


def filetime_to_int(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


def cpu_times():
    idle, kernel, user = wintypes.FILETIME(), wintypes.FILETIME(), wintypes.FILETIME()
    kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user))
    return filetime_to_int(idle), filetime_to_int(kernel) + filetime_to_int(user)


def net_bytes():
    # netstat -e works without admin rights or extra packages; its "Bytes" row keeps that label in every language.
    try:
        out = subprocess.run(["netstat", "-e"], capture_output=True, text=True, timeout=5,
                             creationflags=CREATE_NO_WINDOW).stdout
    except Exception:
        return None
    for line in out.splitlines():
        if line.strip().lower().startswith("bytes"):
            nums = re.findall(r"\d+", line)
            if len(nums) >= 2:
                return int(nums[-2]), int(nums[-1])
    return None


class PDH_FMT(ctypes.Structure):
    _fields_ = [("CStatus", wintypes.DWORD), ("pad", wintypes.DWORD), ("doubleValue", ctypes.c_double)]


class PDH_ITEM(ctypes.Structure):
    _fields_ = [("szName", ctypes.c_wchar_p), ("FmtValue", PDH_FMT)]


def vram_total():
    import winreg
    best = 0
    try:
        key = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                             r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}")
    except OSError:
        return 0
    for i in range(16):
        try:
            sub = winreg.OpenKey(key, "%04d" % i)
            value, _ = winreg.QueryValueEx(sub, "HardwareInformation.qwMemorySize")
            best = max(best, value if isinstance(value, int) else int.from_bytes(value, "little"))
        except OSError:
            continue
    return best


class GpuMonitor:
    """GPU load and VRAM from Windows performance counters (the same source as Task Manager), no drivers' tools needed."""

    def __init__(self):
        self.pdh = ctypes.windll.pdh
        self.query, self.engine, self.memory = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
        self.ok = (self.pdh.PdhOpenQueryW(None, 0, ctypes.byref(self.query)) == 0 and
                   self.pdh.PdhAddEnglishCounterW(self.query, r"\GPU Engine(*)\Utilization Percentage", 0, ctypes.byref(self.engine)) == 0 and
                   self.pdh.PdhAddEnglishCounterW(self.query, r"\GPU Adapter Memory(*)\Dedicated Usage", 0, ctypes.byref(self.memory)) == 0)
        self.total = vram_total()
        if self.ok:
            self.pdh.PdhCollectQueryData(self.query)

    def _values(self, counter):
        size, count = wintypes.DWORD(0), wintypes.DWORD(0)
        self.pdh.PdhGetFormattedCounterArrayW(counter, 0x200, ctypes.byref(size), ctypes.byref(count), None)
        if not size.value:
            return []
        # The instance list can grow between the size probe and the read (PDH_MORE_DATA): retry with the new size.
        for _ in range(3):
            buf = (ctypes.c_byte * size.value)()
            status = self.pdh.PdhGetFormattedCounterArrayW(counter, 0x200, ctypes.byref(size), ctypes.byref(count), buf)
            if status & 0xFFFFFFFF != 0x800007D2:  # PDH_MORE_DATA
                break
        if status != 0:
            return None
        items = ctypes.cast(buf, ctypes.POINTER(PDH_ITEM))
        # Skip items whose own status is not valid (a new instance with no previous sample).
        return [(items[i].szName, items[i].FmtValue.doubleValue) for i in range(count.value)
                if items[i].FmtValue.CStatus in (0, 1)]

    def sample(self):
        if not self.ok or self.pdh.PdhCollectQueryData(self.query) != 0:
            return None
        # Task Manager shows the busiest engine type (3D, Copy, Video...) summed over all processes.
        engines, memory = self._values(self.engine), self._values(self.memory)
        if engines is None or memory is None:
            return None  # unknown, not "0 %": status_reply said "Todo tranquilo" on a failed read
        sums = {}
        for name, value in engines:
            m = re.search(r"luid_(\w+?)_phys_\d+_eng_\d+_engtype_(\w+)", name)
            if m:
                key = (m.group(1), m.group(2))
                sums[key] = sums.get(key, 0.0) + value
        vram = max([v for _, v in memory] or [0])
        return {"gpu": round(min(100.0, max(sums.values() or [0.0])), 1), "vram_used": int(vram), "vram_total": self.total}


def _sensor_value(text):
    m = re.search(r"-?\d+(?:[.,]\d+)?", text or "")
    return float(m.group(0).replace(",", ".")) if m else None


def lhm_temps():
    """CPU/GPU temperature from LibreHardwareMonitor's web server, only if the user has it running."""
    import urllib.request
    with urllib.request.urlopen("http://127.0.0.1:8085/data.json", timeout=0.5) as r:
        tree = json.loads(r.read().decode("utf-8", "replace"))
    found = {"cpu": [], "gpu": []}

    def walk(node, hw):
        text = node.get("Text", "")
        img = (node.get("ImageURL") or "").lower()
        if re.search(r"cpu\.png|ryzen|intel core|core\(tm\)|xeon", img + " " + text.lower()):
            hw = "cpu"
        elif re.search(r"ati\.png|nvidia\.png|amd\.png|radeon|geforce|rtx|gtx|arc a", img + " " + text.lower()):
            hw = "gpu"
        value = node.get("Value", "")
        if hw and (node.get("Type") == "Temperature" or "°C" in value) and not node.get("Children"):
            v = _sensor_value(value)
            if v is not None and 0 < v < 130:
                found[hw].append((text.lower(), v))
        for child in node.get("Children", []):
            walk(child, hw)
    walk(tree, None)

    def pick(items, prefer):
        for p in prefer:
            for name, v in items:
                if p in name:
                    return round(v)
        return round(max(v for _, v in items)) if items else None
    return {"cpu_temp": pick(found["cpu"], ["tctl/tdie", "tdie", "package", "tctl", "core max", "core average"]),
            "gpu_temp": pick(found["gpu"], ["gpu core", "edge", "gpu hot spot"])}


# ---------- Steam library ----------

STEAM_SKIP = re.compile(r"(?i)redistributable|steamworks|steam linux runtime|proton|steamvr|soundtrack|dedicated server")
STEAM_CACHE = {"at": 0.0, "games": []}
COVER_NAMES = ("library_header.jpg", "header.jpg", "library_600x900.jpg", "library_capsule.jpg")


def steam_root():
    import winreg
    try:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        return os.path.normpath(winreg.QueryValueEx(key, "SteamPath")[0])
    except OSError:
        return None


def _steam_cover(root, appid):
    folder = os.path.join(root, "appcache", "librarycache", appid)
    found = {}
    for dirpath, _, files in os.walk(folder):
        for f in files:
            if f in COVER_NAMES and f not in found:
                found[f] = os.path.join(dirpath, f)
    for name in COVER_NAMES:
        if name in found:
            return found[name]
    return None


def steam_games():
    if time.time() - STEAM_CACHE["at"] < 60:
        return STEAM_CACHE["games"]
    games = []
    root = steam_root()
    if root:
        try:
            with open(os.path.join(root, "steamapps", "libraryfolders.vdf"), encoding="utf-8", errors="replace") as f:
                libraries = [p.replace("\\\\", "\\") for p in re.findall(r'"path"\s+"([^"]+)"', f.read())]
        except OSError:
            libraries = [root]
        for lib in libraries:
            apps = os.path.join(lib, "steamapps")
            try:
                names = os.listdir(apps)
            except OSError:
                continue
            for fname in names:
                if not (fname.startswith("appmanifest_") and fname.endswith(".acf")):
                    continue
                try:
                    with open(os.path.join(apps, fname), encoding="utf-8", errors="replace") as f:
                        acf = f.read()
                except OSError:
                    continue
                appid = re.search(r'"appid"\s+"(\d+)"', acf)
                name = re.search(r'"name"\s+"([^"]+)"', acf)
                if not appid or not name or STEAM_SKIP.search(name.group(1)):
                    continue
                last = re.search(r'"LastPlayed"\s+"(\d+)"', acf)
                cover = _steam_cover(root, appid.group(1))
                games.append({"appid": appid.group(1), "name": name.group(1), "last": int(last.group(1)) if last else 0,
                              "cover": cover})
    games += epic_games()
    games.sort(key=lambda g: (-g["last"], g["name"].lower()))
    STEAM_CACHE.update(at=time.time(), games=games)
    return games


EPIC_MANIFESTS = os.path.join(os.environ.get("ProgramData", r"C:\ProgramData"), "Epic", "EpicGamesLauncher", "Data", "Manifests")


def running_paths():
    pids = (wintypes.DWORD * 4096)()
    needed = wintypes.DWORD()
    if not ctypes.windll.psapi.EnumProcesses(pids, ctypes.sizeof(pids), ctypes.byref(needed)):
        return []
    paths = []
    buf = ctypes.create_unicode_buffer(520)
    for i in range(needed.value // ctypes.sizeof(wintypes.DWORD)):
        handle = kernel32.OpenProcess(0x1000, False, pids[i]) if pids[i] else None
        if handle:
            size = wintypes.DWORD(520)
            if kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
                paths.append(os.path.normcase(buf.value))
            kernel32.CloseHandle(handle)
    return paths


def epic_games():
    """Epic does not record when a game was last played, so remember when the panel last saw it running."""
    try:
        names = [f for f in os.listdir(EPIC_MANIFESTS) if f.endswith(".item")]
    except OSError:
        return []
    running = running_paths() if names else []
    games = []
    for fname in names:
        try:
            game = _epic_game(fname, running)
        except (TypeError, AttributeError, KeyError, ValueError):
            continue  # one odd manifest ("AppCategories": null...) used to take the whole games list down
        if game:
            games.append(game)
    return games


def _epic_game(fname, running):
    try:
        with open(os.path.join(EPIC_MANIFESTS, fname), encoding="utf-8-sig") as f:
            m = json.load(f)
    except (OSError, ValueError):
        return None
    if not isinstance(m, dict):
        return None
    if m.get("bIsIncompleteInstall") or not m.get("AppName") or \
            "games" not in [str(c).lower() for c in (m.get("AppCategories") or ["games"])]:
        return None
    key = "seen:epic:" + m["AppName"]
    # The launch exe is often a small launcher; any process inside the install folder counts as playing.
    folder = os.path.normcase(os.path.normpath(m.get("InstallLocation") or "")) + os.sep
    if len(folder) > 4 and any(p.startswith(folder) for p in running):
        with USAGE_LOCK:
            USAGE[key] = int(time.time())
        save_usage()  # was only kept in memory, so a restart lost when the game was last played
    with USAGE_LOCK:
        last = USAGE.get(key, 0)
    if not last:
        try:
            last = int(os.path.getmtime(os.path.join(EPIC_MANIFESTS, fname)))
        except OSError:
            pass
    return {"appid": "epic:" + m["AppName"],
            "name": re.sub(r"[®™]", "", str(m.get("DisplayName") or m["AppName"])).strip(),
            "last": last, "cover": None,
            "uri": "com.epicgames.launcher://apps/%s%%3A%s%%3A%s?action=launch&silent=true" % (
                m.get("CatalogNamespace") or "", m.get("CatalogItemId") or "", m["AppName"])}


def launch_game(appid):
    game = next((g for g in steam_games() if g["appid"] == appid), None)
    if not game:
        raise ValueError("Ese juego no está instalado")
    os.startfile(game.get("uri") or "steam://rungameid/%s" % appid)
    if appid.startswith("epic:"):
        with USAGE_LOCK:
            USAGE["seen:" + appid] = int(time.time())
        save_usage()
    STEAM_CACHE["at"] = 0.0


# ---------- Usage counter, reminders and typing ----------

USAGE_PATH = os.path.join(DATA, "usage.json")
USAGE_LOCK = threading.RLock()


def load_usage():
    try:
        with open(USAGE_PATH, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


USAGE = load_usage()


def save_usage():
    # Temp file + replace: writing in place meant a crash mid-write reset every counter to zero.
    with USAGE_LOCK:
        try:
            os.makedirs(os.path.dirname(USAGE_PATH), exist_ok=True)
            tmp = USAGE_PATH + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(USAGE, f)
            os.replace(tmp, USAGE_PATH)
        except OSError:
            pass


def count_use(key):
    with USAGE_LOCK:
        USAGE[key] = USAGE.get(key, 0) + 1
    save_usage()


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [("wVk", wintypes.WORD), ("wScan", wintypes.WORD), ("dwFlags", wintypes.DWORD),
                ("time", wintypes.DWORD), ("dwExtraInfo", ctypes.c_size_t)]


class INPUT(ctypes.Structure):
    # The real union is as big as MOUSEINPUT, so pad KEYBDINPUT up to that size.
    _fields_ = [("type", wintypes.DWORD), ("ki", KEYBDINPUT), ("pad", ctypes.c_ubyte * 8)]


def type_text(text):
    events = []
    for ch in text[:2000]:
        if ch == "\n":
            events += [INPUT(1, KEYBDINPUT(0x0D, 0, 0, 0, 0)), INPUT(1, KEYBDINPUT(0x0D, 0, 2, 0, 0))]
            continue
        data = ch.encode("utf-16-le")
        for i in range(0, len(data), 2):
            unit = int.from_bytes(data[i:i + 2], "little")
            events += [INPUT(1, KEYBDINPUT(0, unit, 4, 0, 0)), INPUT(1, KEYBDINPUT(0, unit, 4 | 2, 0, 0))]
    if events:
        arr = (INPUT * len(events))(*events)
        user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


class Stats:
    def __init__(self):
        self.lock = threading.Lock()
        self.cpu = 0.0
        self.down = 0.0
        self.up = 0.0
        self.audio = {"volume": None, "muted": None, "mic_muted": None}
        self.playing = None
        self.gpu = None
        self.temps = {"cpu_temp": None, "gpu_temp": None}
        self.gpu_monitor = GpuMonitor()
        threading.Thread(target=self._loop, daemon=True).start()

    def _slow_sensors(self, tick):
        if tick % 2 == 0:
            try:
                gpu = self.gpu_monitor.sample()
            except Exception:
                gpu = None
            with self.lock:
                self.gpu = gpu
        # LibreHardwareMonitor is optional: probe it rarely while it is not running.
        if tick % (3 if self.temps.get("cpu_temp") is not None or self.temps.get("gpu_temp") is not None else 30) == 0:
            try:
                temps = lhm_temps()
            except Exception:
                temps = {"cpu_temp": None, "gpu_temp": None}
            with self.lock:
                self.temps = temps

    def refresh_audio(self):
        try:
            audio = audio_state()
        except Exception:
            return
        with self.lock:
            self.audio = audio

    def _loop(self):
        prev_cpu = cpu_times()
        prev_net = net_bytes()
        prev_t = time.time()
        tick = 0
        while True:
            time.sleep(1)
            tick += 1
            self._slow_sensors(tick)
            now_cpu = cpu_times()
            now_net = net_bytes()
            now_t = time.time()
            total = now_cpu[1] - prev_cpu[1]
            cpu = 100.0 * (1 - (now_cpu[0] - prev_cpu[0]) / total) if total > 0 else 0.0
            down = up = 0.0
            if prev_net and now_net:
                dt = max(now_t - prev_t, 0.001)
                down = max(now_net[0] - prev_net[0], 0) / dt
                up = max(now_net[1] - prev_net[1], 0) / dt
            try:
                playing = playing_info()
            except Exception:
                playing = None
            self.refresh_audio()
            with self.lock:
                self.cpu, self.down, self.up = max(0.0, min(100.0, cpu)), down, up
                self.playing = playing
            prev_cpu, prev_net, prev_t = now_cpu, now_net, now_t

    def snapshot(self):
        mem = MEMORYSTATUSEX()
        mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
        kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
        disk = shutil.disk_usage(os.environ.get("SystemDrive", "C:") + "\\")
        with self.lock:
            data = {
                "cpu": round(self.cpu, 1), "net_down": round(self.down), "net_up": round(self.up),
                "playing": self.playing,
            }
            data.update(self.audio)
            data.update(self.gpu or {"gpu": None, "vram_used": None, "vram_total": None})
            data.update(self.temps)
        data.update(REMINDERS.snapshot())
        data.update(VOICE.snapshot())
        try:
            data["ui"] = int(os.path.getmtime(os.path.join(STATIC, "index.html")))
        except OSError:
            pass
        data.update({
            "host": socket.gethostname(),
            "time": int(time.time() * 1000),
            "ram_used": mem.ullTotalPhys - mem.ullAvailPhys,
            "ram_total": mem.ullTotalPhys,
            "disk_used": disk.used,
            "disk_total": disk.total,
            "uptime": kernel32.GetTickCount64() // 1000,
        })
        return data


# ---------- Actions ----------

def press_keys(combo, repeat=1):
    codes = []
    for part in combo.lower().split("+"):
        part = part.strip()
        if part not in VK:
            raise ValueError("Tecla desconocida: %s" % part)
        codes.append(VK[part])
    for _ in range(max(1, int(repeat))):
        for code in codes:
            user32.keybd_event(code, 0, 1 if code in EXTENDED else 0, 0)
        for code in reversed(codes):
            user32.keybd_event(code, 0, (1 if code in EXTENDED else 0) | 2, 0)
        time.sleep(0.03)


def run_action(action):
    kind, value = action["type"], action["value"]
    if kind == "keys":
        press_keys(value, action.get("repeat", 1))
    elif kind == "open":
        os.startfile(value)
    elif kind == "run":
        subprocess.Popen(value if isinstance(value, list) else [value], cwd=os.path.expanduser("~"))
    elif kind == "audio":
        if value == "mute_toggle":
            toggle_mute(RENDER)
        elif value == "mic_toggle":
            toggle_mute(CAPTURE)
        else:
            raise ValueError("Acción de audio desconocida: %s" % value)
        STATS.refresh_audio()
    elif kind == "system":
        if value == "lock":
            user32.LockWorkStation()
        elif value == "monitor_off":
            # Delayed so the tap that triggered it does not wake the screen straight away.
            threading.Timer(0.8, lambda: user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)).start()
        elif value == "sleep":
            # Delayed so the HTTP reply reaches the panel before the PC goes to sleep.
            threading.Timer(1.0, lambda: ctypes.windll.powrprof.SetSuspendState(0, 1, 0)).start()
        elif value == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "15"], creationflags=CREATE_NO_WINDOW)
        elif value == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "15"], creationflags=CREATE_NO_WINDOW)
        elif value == "cancel_shutdown":
            subprocess.Popen(["shutdown", "/a"], creationflags=CREATE_NO_WINDOW)
        else:
            raise ValueError("Acción de sistema desconocida: %s" % value)
    else:
        raise ValueError("Tipo de acción desconocido: %s" % kind)


# ---------- Assistant ----------

PENDING = {"token": None, "intent": None, "until": 0.0}
PENDING_LOCK = threading.Lock()


def take_pending(token=None):
    """The parked intent, cleared in the same locked step, or None if there is none, it expired or the token is wrong.
    Checking and clearing separately let a double tap (or a tap plus a spoken "sí") run it twice."""
    with PENDING_LOCK:
        if not PENDING["intent"] or time.time() >= PENDING["until"]:
            return None
        if token is not None and not (PENDING["token"] and _same(token, PENDING["token"])):
            return None
        intent = PENDING["intent"]
        PENDING.update(token=None, intent=None)
        return intent


WEBS = {}  # {name: address} of the sites the user visits; the name learner fills it
SCREEN = {"stop": None}  # threading.Event of the on-screen task running now
SCREEN_WAIT = 8  # seconds an on-screen task may hold the reply; longer ones are announced when they end
# The whole sentence only: "para la música" during a task is still about the music.
STOP_SCREEN = re.compile(r"^(para|parar|paralo|parala|detente|stop|cancela|cancelalo|dejalo|quieto|basta)"
                         r"(?: ya)?(?: jarvis)?$")
DAY_NAMES = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
MONTH_NAMES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
               "noviembre", "diciembre"]


def find_action(action_id):
    with CONFIG_LOCK:
        return next((a for a in CONFIG["actions"] if a["id"] == action_id), None)


def assistant_context():
    with CONFIG_LOCK:
        actions = [{"id": a["id"], "label": a["label"]} for a in CONFIG["actions"]]
    ctx = {"actions": actions, "games": steam_games(), "apps": [], "devices": [], "reading": False}
    try:
        ctx["apps"] = audio_apps()
        ctx["devices"] = output_devices()
        ctx["reading"] = ventanas.front_is_reading()
    except Exception:
        pass
    return ctx


def status_reply():
    s = STATS.snapshot()
    parts = ["Procesador al %d%%" % round(s["cpu"]), "memoria al %d%%" % round(s["ram_used"] * 100 / s["ram_total"])]
    if s.get("gpu") is not None:
        parts.append("gráfica al %d%%" % round(s["gpu"]))
    temps = [("procesador", s.get("cpu_temp")), ("gráfica", s.get("gpu_temp"))]
    temp_txt = ", ".join("%s a %d grados" % (k, v) for k, v in temps if v is not None)
    reply = ", ".join(parts) + "."
    if temp_txt:
        reply += " Temperaturas: " + temp_txt + "."
    if s["cpu"] < 50 and (s.get("gpu") or 0) < 70:
        reply += " Todo tranquilo."
    return reply


def schedule_shutdown(seconds):
    # Windows refuses a new countdown while another is running, so a new time replaces the old one.
    subprocess.run(["shutdown", "/a"], capture_output=True, creationflags=CREATE_NO_WINDOW)
    subprocess.Popen(["shutdown", "/s", "/t", str(min(int(seconds), 315359999))], creationflags=CREATE_NO_WINDOW)


def execute(intent):
    do, say, extra = intent.get("do"), intent.get("say"), {}
    if do == "action":
        action = find_action(intent["id"])
        if not action:
            return {"reply": "Ese botón ya no está en el panel."}
        run_action(action)
        count_use(action["id"])
        if action["id"] in ("clip", "record", "gameshot"):
            SESSIONS.clip()
        if say is None:
            say = ("Abriendo %s." if action["type"] in ("open", "run") else "Hecho: %s.") % action["label"]
    elif do == "volume":
        current = STATS.audio.get("volume") or 0
        level = intent["level"] if "level" in intent else current + intent["delta"]
        set_volume(level)
        STATS.refresh_audio()
        wanted, now = max(0, min(100, round(level))), STATS.audio.get("volume")
        if now is not None and abs(round(now) - wanted) > 2:
            # Read back: "Volumen al 20%" was said whether or not Windows took it.
            say = "He intentado ponerlo al %d%%, pero sigue al %d%%." % (wanted, round(now))
        elif "level" not in intent:
            say = "Volumen al %d%%." % wanted
    elif do == "mute":
        set_mute(RENDER, intent["on"])
        STATS.refresh_audio()
    elif do == "mic":
        if intent.get("toggle"):
            toggle_mute(CAPTURE)
            STATS.refresh_audio()
            say = "Micrófono silenciado." if STATS.audio.get("mic_muted") else "Micrófono activado."
        else:
            set_mute(CAPTURE, intent["on"])
            STATS.refresh_audio()
    elif do == "media":
        status = (STATS.playing or {}).get("status")
        if status and (status == "Playing") == intent["play"]:
            say = "Ya está sonando." if intent["play"] else "Ya está en pausa."
        else:
            press_keys("media_play_pause")
    elif do == "device":
        set_output_device(intent["id"])
        STATS.refresh_audio()
    elif do == "app":
        set_app_volume(intent["app"], level=intent.get("level"), mute=intent.get("mute"), delta=intent.get("delta"))
    elif do == "game":
        launch_game(intent["appid"])
        count_use("game:" + intent["appid"])
    elif do == "search":
        base = "https://www.youtube.com/results?search_query=" if intent["where"] == "youtube" else "https://www.google.com/search?q="
        os.startfile(base + quote_plus(intent["query"]))
    elif do == "play":
        say = play_music(intent["query"], intent.get("kind", "cancion"))
    elif do == "video":
        say = play_video(intent["query"], intent.get("latest"))
    elif do == "type":
        type_text(intent["text"])
    elif do == "remind":
        REMINDERS.add(intent["seconds"], intent["text"])
        if intent["seconds"] >= 3600:
            say = "Vale, te aviso a las %s: %s." % (time.strftime("%H:%M", time.localtime(time.time() + intent["seconds"])),
                                                   intent["text"])
        else:
            say = "Vale, te aviso en %s: %s." % (asistente.human_time(intent["seconds"]), intent["text"])
    elif do == "cancel_reminders":
        n = REMINDERS.cancel_all()
        say = "Recordatorios borrados." if n else "No tenías recordatorios."
    elif do == "reminders":
        pending = REMINDERS.snapshot()["reminders"]
        if not pending:
            say = "No tienes recordatorios pendientes."
        else:
            say = " ".join("%s a las %s." % (r["text"], time.strftime("%H:%M", time.localtime(r["due"] / 1000)))
                           for r in pending)
    elif do == "shutdown_in":
        schedule_shutdown(intent["seconds"])
    elif do == "time":
        say = "Son las %s." % time.strftime("%H:%M")
    elif do == "date":
        t = time.localtime()
        say = "Hoy es %s, %d de %s." % (DAY_NAMES[t.tm_wday], t.tm_mday, MONTH_NAMES[t.tm_mon - 1])
    elif do == "playing":
        p = STATS.playing
        say = ("Suena %s%s." % (p["title"], " de " + p["artist"] if p.get("artist") else "")) if p else "No suena nada ahora mismo."
    elif do == "status":
        say = status_reply()
    elif do == "goodnight":
        if (STATS.playing or {}).get("status") == "Playing":
            press_keys("media_play_pause")
        secs = intent.get("shutdown")
        if secs:
            schedule_shutdown(secs)
            extra["cancel"] = "cancelshutdown"
        # With the PC about to go off, keep the screen on so Windows' countdown warning can be seen.
        if not secs or secs > 60:
            # Posted rather than sent: a broadcast SendMessage waits on every window and can hang on a frozen one.
            ctypes.windll.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)
        say = say or ("Buenas noches. Apago el PC en %s; si no quieres, dale a cancelar." % asistente.human_time(secs)
                      if secs else "Buenas noches. He pausado la música y apagado la pantalla.")
    elif do == "files":
        try:
            say = archivos.run(intent["op"], intent, asistente.best_match)
        except ValueError:
            site = ventanas.SITES.get(ventanas.norm(intent.get("nombre")))
            if intent["op"] != "abrir_programa" or not site:
                raise
            os.startfile(site)
            say = "No tienes %s instalado; te abro la web." % intent["nombre"]
    elif do == "web":
        try:
            programs = archivos.start_menu_programs()
            app = next(filter(None, (archivos.app_named(n, programs)
                                     for n in [intent["site"]] + ventanas.site_names(intent["site"]))), None)
        except (OSError, ValueError, subprocess.SubprocessError):
            app = None
        if app:
            say = archivos.open_program(app, asistente.best_match)
        else:
            os.startfile(ventanas.web_url(intent["site"], WEBS))
            say = say or "Abriendo %s." % intent["site"]
            threading.Thread(target=watch_opened, args=(intent["site"], VOICE.announce), daemon=True).start()
    elif do == "window":
        say = ventanas.run(intent["action"], intent.get("name"))
    elif do == "nav":
        if GAME.on:
            return {"reply": "Estás jugando; no toco el teclado.", "ok": False}
        ventanas.navigate(intent["key"], intent.get("count", 1))
        return {"reply": "", "ok": True, "quiet": True}
    elif do == "weather":
        say = tiempo.forecast(intent.get("city") or CONFIG.get("ciudad"), intent.get("day", "hoy"))
    elif do == "briefing":
        say = agenda.briefing(CONFIG.get("agenda_dir", agenda.WIDGET), CONFIG.get("daily_log", agenda.DAILY_LOG),
                              DATA, mail_note=mail_note())
    elif do == "event":
        try:
            CALENDAR.create(intent["title"], datetime.date.fromisoformat(intent["date"]),
                            datetime.time.fromisoformat(intent["time"]) if intent.get("time") else None)
            say = "Apuntado en tu calendario."
        except calendario.CalendarError as exc:
            say = str(exc)
    elif do == "notifications":
        say = notificaciones.spoken_summary(notificaciones.read())
    elif do in ("mail", "applications"):
        say = mail_say(do)
    elif do == "screen":
        say, token = screen_task(intent)
        if token:
            extra["confirm"] = token
    elif do == "hush":
        # The wake word already cut the reply; what was waiting for a yes is dropped too, and nothing is said.
        VOICE._cut("callado por voz")
        PENDING.update(token=None, intent=None)
        return {"reply": "", "ok": True}
    elif do == "private":
        VOICE.set_private(intent["on"])
        say = ("Modo privado: micrófono apagado y no escucho nada. Para volver, toca el candado del panel."
               if intent["on"] else "Modo privado desactivado. Vuelvo a escucharte.")
    return dict({"reply": say or "Hecho.", "ok": True}, **extra)


# The lab: phrases per round, and seconds between rounds (so at most ~120 phrases an hour while away).
LAB_ROUND, LAB_EVERY = 10, 300


def lab_volume(level):
    """The lab's one real action: sets the volume, reads it back, and always puts it back as it was."""
    old = STATS.audio.get("volume")
    if old is None:
        return False
    try:
        set_volume(level)
        STATS.refresh_audio()
        now = STATS.audio.get("volume")
        return now is not None and abs(round(now) - level) <= 2
    finally:
        set_volume(old)
        STATS.refresh_audio()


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
                archivos.open_program(name, asistente.best_match)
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
            box["out"] = pantalla.run(intent["goal"], BRAIN.decide,
                                      pantalla.UIABackend(hwnd, type_text, background=GAME.on),
                                      history=intent.get("history"), approved=intent.get("approved"), stop=stop.is_set,
                                      site=intent.get("site"), login_ok=intent.get("login_ok", False))
        except Exception as exc:
            VOICE._log("pantalla: %s" % exc)
            box["out"] = {"say": "No he podido hacerlo en la pantalla."}
        finally:
            SCREEN["stop"] = None

    # A web booking takes minutes; run on the voice thread, it left Jarvis deaf to "para" all that time.
    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(SCREEN_WAIT)
    if not worker.is_alive():
        return park_screen(intent, hwnd, box["out"])

    def later():
        worker.join()
        if not stop.is_set():
            say, token = park_screen(intent, hwnd, box["out"])
            VOICE.announce(say, confirm=token)
    threading.Thread(target=later, daemon=True).start()
    return "Sigo con ello y te aviso cuando acabe. Si quieres que pare, dime «para».", None


def park_screen(intent, hwnd, out):
    """(spoken reply, token): when the agent stopped to wait for the user, parks the rest of the run for their yes."""
    if not out.get("pending"):
        return out["say"], None
    pending = out["pending"]
    token = secrets.token_urlsafe(12)
    # Signing in takes longer than saying yes.
    PENDING.update(token=token, until=time.time() + (300 if out["say"] == pantalla.LOGIN_SAY else 60),
                   intent={"do": "screen", "goal": intent["goal"], "name": intent.get("name"), "hwnd": hwnd,
                           "history": pending["history"], "approved": pending["step"], "site": pending.get("site"),
                           "login_ok": pending.get("login_ok", False)})
    return out["say"], token


def park_intent(intent):
    risky = intent.get("do") == "shutdown_in" or (intent.get("do") == "goodnight" and intent.get("shutdown")) or (
        intent.get("op") == "papelera") or intent.get("do") == "event" or (
        intent.get("do") == "action" and (find_action(intent.get("id")) or {}).get("confirm"))
    if not risky:
        return None
    token = secrets.token_urlsafe(12)
    PENDING.update(token=token, intent=intent, until=time.time() + 60)
    return token


def confirm_pending():
    intent = take_pending()
    if not intent:
        return "No hay nada pendiente de confirmar."
    return execute(intent)["reply"]


def play_music(query, kind):
    try:
        return SPOTIFY.play(query, kind)
    except musica.NotLinked:
        pass
    except OSError as exc:
        VOICE._log("spotify: %s" % exc)
    os.startfile(musica.youtube_first(query))
    return "Lo pongo en YouTube."


def play_video(query, latest):
    if latest:
        try:
            found = musica.youtube_latest(query)
        except OSError as exc:
            VOICE._log("youtube: %s" % exc)
            found = None
        if found:
            url, channel, title = found
            os.startfile(url)
            return "Pongo el último vídeo de %s: %s." % (channel, title)
    os.startfile(musica.youtube_first(query))
    return "Pongo %s en YouTube." % query


GAME = partida.GameMode()
MAIL = correo.Mailbox(DATA)
SESSIONS = partida.Sessions(os.path.join(DATA, "partidas.json"))


def watch_games():
    while True:
        try:
            name = partida.running_game()
            change = GAME.update(name is not None)
            if change == "start" and BRAIN.local_model:
                freed = BRAIN.free_gpu()
                VOICE._log("juego abierto (%s): VRAM liberada (%s); cerebro en Claude" % (
                    name or "pantalla completa", ", ".join(freed) or "nada cargado"))
            elif change == "end":
                VOICE._log("juego cerrado: vuelvo al modelo local")
                BRAIN.warm()
            with STATS.lock:
                stats = dict(STATS.gpu or {}, **STATS.temps)
            change = SESSIONS.update(name or None, stats)
            if change and change[0] == "end" and change[1]:
                VOICE._log("partida: " + change[1])
                if CONFIG.get("voice", True):
                    VOICE.announce(change[1])
        except Exception as exc:
            VOICE._log("vigilancia de juegos: %s" % exc)
        time.sleep(10)


def watch_notifications():
    """Says who wrote when a message arrives (WhatsApp, Telegram...). Quiet during a game, in private mode, with the
    voice off, or with "avisar_notificaciones": false."""
    seen = time.time()
    while True:
        time.sleep(15)
        try:
            new = notificaciones.read(since=seen)
            if new:
                seen = max(n["at"] for n in new)
            quiet = GAME.on or CONFIG.get("private") or not CONFIG.get("voice", True) or \
                not CONFIG.get("avisar_notificaciones", True)
            line = None if quiet else notificaciones.heads_up(new)
            if line:
                VOICE._log("notificación: " + line)
                VOICE.announce(line)
        except Exception as exc:
            VOICE._log("notificaciones: %s" % exc)
            time.sleep(60)


def mail_credentials():
    return correo.load_credentials(os.path.join(DATA, "correo.json"))


def mail_llm():
    """The local model reading mail; None during a game, which would reload it into the VRAM the game needs."""
    if GAME.on:
        return None

    def ask(system, schema, prompt):
        return cerebro.llm_json(BRAIN.llm, BRAIN.local_model,
                                [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                                schema, 0, 250, 20)[0]
    return ask


def mail_fetcher(creds):
    return lambda days: correo.fetch(creds[0], creds[1], days, limit=min(300, 25 * days))


def mail_refresh():
    """Fetches now; the important mail not seen before, or None when Gmail is not configured."""
    creds = mail_credentials()
    if not creds:
        return None
    with MAIL.busy:
        return MAIL.refresh(mail_fetcher(creds), mail_llm(), creds[0])


def mail_ready(wait=8):
    """Brings the cached mail up to date (waiting at most `wait` seconds) and says what is wrong when it cannot."""
    creds = mail_credentials()
    if not creds:
        return correo.NOT_CONFIGURED
    MAIL.ensure(mail_fetcher(creds), mail_llm(), creds[0], wait=wait)
    if MAIL.error:
        VOICE._log("correo: " + MAIL.error)
        return correo.ERRORS.get(MAIL.error, correo.ERRORS["imap"])
    if not MAIL.at:
        return correo.ERRORS["lento"]
    return None


def mail_say(do):
    problem = mail_ready()
    if problem:
        return problem
    now = datetime.datetime.now()
    if do == "applications":
        return correo.applications_summary(MAIL.apps, now)
    with MAIL.lock:
        items = list(MAIL.items)
    return correo.spoken_summary(items, MAIL.analyses_for(items), now)


def mail_note():
    """One line of mail for the morning briefing; empty when there is nothing to say or Gmail does not answer."""
    if mail_ready():
        return ""
    now = datetime.datetime.now()
    with MAIL.lock:
        items = list(MAIL.items)
    return correo.briefing_line(items, MAIL.analyses_for(items), MAIL.apps, now)


def watch_mail():
    """Refreshes Gmail every 5 minutes and says who wrote when something important arrives (a reply to an
    application, a recruiter, an appointment, a security alert). During a game it waits and tells at the end; silent
    in private mode, with the voice off or with "avisar_correo": false. The first cycle only marks what is there."""
    held, next_fetch = [], 0.0
    while True:
        time.sleep(15)
        try:
            new = []
            if time.time() >= next_fetch:
                next_fetch = time.time() + 300
                new = mail_refresh() or []
            if CONFIG.get("private") or not CONFIG.get("voice", True) or not CONFIG.get("avisar_correo", True):
                held.clear()
                continue
            if GAME.on:
                held += new
                continue
            if held:
                line, held = correo.catch_up(held + new, MAIL.analyses_for(held + new)), []
            elif new:
                analyses = MAIL.analyses_for(new)
                line = " ".join(correo.heads_up(m, analyses[m["id"]]) for m in new[:3])
            else:
                continue
            VOICE._log("correo: " + line)
            VOICE.announce(line)
        except Exception as exc:
            VOICE._log("correo: %s" % exc)


def situation():
    s = STATS.snapshot()
    try:
        device = next((d["label"] for d in output_devices() if d.get("default")), None)
    except Exception:
        device = None
    try:
        hwnd = pantalla.find_window(None)
        front = pantalla.window_title(hwnd) if hwnd else None
    except OSError:
        front = None
    line = cerebro.situation_line(s, s.get("playing"), s.get("reminders"), device, city=CONFIG.get("ciudad"),
                                  front=front)
    game = SESSIONS.situation()
    return line + "; " + game if game else line


def ask(text, token="", alts=()):
    if token:
        intent = take_pending(token)
        if intent:
            return execute(intent)
        return {"reply": "Esa confirmación ha caducado. Pídemelo otra vez."}
    if SCREEN["stop"] and STOP_SCREEN.match(asistente.clean(text)):
        SCREEN["stop"].set()
        return {"reply": "Vale, lo dejo."}
    ctx = assistant_context()
    intent = asistente.quick(text[:500], ctx)
    if intent:
        result = execute(intent)
        if BRAIN:
            BRAIN.note(text[:500], result.get("reply", ""))
        return result
    if BRAIN and CONFIG.get("claude", True):
        result = BRAIN.ask(text[:500], ctx, situation(), [a[:300] for a in alts[:3]])
        if result:
            return result
    intent = asistente.interpret(text[:500], ctx)
    if not intent.get("do"):
        return {"reply": intent.get("say") or "No te he entendido.", "ok": False}
    if intent.get("confirm"):
        token = secrets.token_urlsafe(12)
        PENDING.update(token=token, intent=intent, until=time.time() + 60)
        return {"reply": intent["confirm"], "confirm": token}
    return execute(intent)


def is_move(text):
    return bool(asistente.nav(asistente.clean(text)))


# Seconds after a quiet move during which the next one needs no wake word.
NAV_WINDOW = 8
REPEAT_NAV = re.compile(r"^(?:y )?(?:mas|otra vez|otra|sigue|mas todavia)$")

CHIMES = {"wake": ((784, 0.0), (1175, 0.07)), "miss": ((587, 0.0), (440, 0.09)), "ok": ((988, 0.0),),
          "alarm": ((659, 0.0), (880, 0.12), (1319, 0.24))}


def ring_alarm(item):
    """A timer or alarm also sounds on the PC: the phone that speaks it may be locked or in another room."""
    import winsound

    def ring():
        try:
            path = chime_file("alarm")
            for _ in range(4):
                winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_NODEFAULT)
                time.sleep(0.35)
        except (OSError, RuntimeError) as exc:
            VOICE._log("alarma: %s" % exc)
    threading.Thread(target=ring, daemon=True).start()


def chime_file(kind):
    """Renders (once) a soft two-note chime: sine tones with a fast attack and exponential decay, quiet."""
    import wave
    import numpy as np
    path = os.path.join(DATA, "chime-%s-v1.wav" % kind)
    if os.path.exists(path):
        return path
    rate, length = 44100, 0.45
    t = np.arange(int(rate * length)) / rate
    out = np.zeros_like(t)
    for freq, start in CHIMES[kind]:
        local = np.clip(t - start, 0, None)
        env = np.where(t >= start, (1 - np.exp(-local * 400)) * np.exp(-local * 9), 0)
        out += env * (np.sin(2 * np.pi * freq * local) + 0.15 * np.sin(4 * np.pi * freq * local))
    out *= 0.22 / max(1e-9, np.abs(out).max())
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with wave.open(path, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes((out * 32767).astype("<i2").tobytes())
    return path


# Outputs the microphone can't hear: on them, talking over Jarvis can cut him off.
HEADSET = re.compile(r"auricular|headset|headphone|cascos|hyperx|arctis|buds|airpods", re.I)


class Voice:
    """Bridges the PC-side wake word listener and the phone, which polls /api/state and speaks the reply."""

    def __init__(self):
        self.lock = threading.Lock()
        self.listening = False
        self.event = None
        self.seq = 0
        self.listener = None
        self.whisper = None
        self.stt = None
        self.names = None
        self.speaker = None
        self.thinking = False
        self.conv_until = 0.0
        self.speak_until = 0.0
        self.stt_secs = 0.0
        self.hush = 0  # bumped when the wake word cuts a reply short; the phone stops talking when it changes
        self.clips = collections.OrderedDict()
        self.pc_turn = 0
        # Bumped by each PC reply; the sentences left of an older one are dropped. Not called "talk": that attribute
        # used to hide the push-to-talk method talk(), so POST /api/talk always failed.
        self.reply_turn = 0
        self.headset = False  # whether the reply being spoken goes to a headset; checked once per reply
        self.nav_turn = False  # the turn being heard was opened by a quiet move: only moves count in it
        self.last_nav = ""  # what "más" repeats

    def conversing(self):
        return time.time() < self.conv_until

    def _prompt(self):
        try:
            games = ", ".join(g["name"] for g in steam_games()[:15])
        except Exception:
            games = ""
        return ("Jarvis, ¿qué hora es? Sube el volumen. Volumen al 30. Siguiente canción. Pon los auriculares. "
                "Abre Discord. Abre WhatsApp y mándale un mensaje. Juega al %s. Recuérdame en 10 minutos la pizza." % games)

    def start(self):
        import jarvis
        self.stt = jarvis.Parakeet(os.path.join(BASE, "models", "parakeet"))
        self.names = nombres.Names(os.path.join(DATA, "nombres.json"))
        self.listener = jarvis.Listener(
            os.path.join(BASE, "models", "vosk-model-small-es-0.42"), self._wake, self._command, self._idle,
            wake_word=CONFIG.get("wake_word", "jarvis"),
            # The microphone also opens for a conversation started from the phone when the wake word is off.
            # Private mode wins over everything: the microphone device is closed, not just ignored.
            enabled=lambda: not CONFIG.get("private") and (CONFIG.get("voice", True) or self.conversing()),
            wake_enabled=lambda: CONFIG.get("voice", True),
            mic=lambda: CONFIG.get("mic"),
            debug_wav=os.path.join(DATA, "ultima-orden.wav"),
            transcribe=self._transcribe, before_wake=asistente.BEFORE_WAKE,
            on_reject=lambda text: self._log("falsa activación, no era para mí: %s" % text),
            vad=self._vad(jarvis), speaking=self._can_be_cut, on_barge=self._barge,
            decoys_file=os.path.join(DATA, "senuelos.json"))
        self.speaker = jarvis.Speaker(os.path.join(BASE, "models", "kokoro"), CONFIG.get("tts_voice", "em_alex"))
        threading.Thread(target=self._learn_names, daemon=True).start()
        threading.Thread(target=self._lab_loop, daemon=True).start()

    def _learn_names(self):
        """Teaches the recognizer this PC's programs, games and most visited sites with the synthetic voices; new ones
        every 30 min."""
        while True:
            if self.stt.model and self.speaker.tts:
                try:
                    try:
                        WEBS.update(ventanas.browser_sites())
                    except Exception as exc:
                        self._log("nombres: no he podido leer las webs del navegador (%s)" % exc)
                    names = [g["name"] for g in steam_games()] + list(archivos.start_menu_programs()) + list(WEBS)
                    names = [n for n in dict.fromkeys(names) if nombres.worth(n)]
                    learnt = nombres.learn(names, self.names, self._synth, self.stt.text, busy=self._busy)
                    if learnt:
                        self._log("nombres: aprendidos %d programas, juegos y webs nuevos" % learnt)
                except Exception as exc:
                    self._log("nombres: no he podido aprender (%s)" % exc)
                time.sleep(1800)
            else:
                time.sleep(10)

    def _away(self):
        """The lab may run: the user has not touched the PC for a while, no game, and Jarvis is not busy."""
        return (CONFIG.get("lab", True) and not self._busy()
                and laboratorio.idle_seconds() >= CONFIG.get("lab_idle_min", 10) * 60)

    def _lab_loop(self):
        """Jarvis tests himself while the user is away: rounds of a few phrases, at most every 5 minutes."""
        lab = None
        while True:
            time.sleep(LAB_EVERY if lab else 60)
            try:
                if not (self.stt.model and self.speaker.tts and self._away()):
                    continue
                if lab is None:
                    brain = cerebro.Brain(CONFIG.get("claude_model", "claude-haiku-5-5"), None, lambda intent: None,
                                          lambda: "", lambda line: self._log(line.replace("claude:", "lab claude:")),
                                          os.path.join(DATA, "claude-cwd"),
                                          local_model=CONFIG.get("local_model", LOCAL_MODEL))
                    lab = laboratorio.Lab(os.path.join(DATA, "lab"), brain, self._synth, self.stt.text,
                                          self.names.correct, asistente.quick, self.names, self._log,
                                          budget=CONFIG.get("lab_tokens_dia", 100000), try_volume=lab_volume,
                                          per_day=CONFIG.get("lab_frases_dia", 60))
                lab.round(self._away, limit=LAB_ROUND)
            except Exception as exc:
                self._log("lab: %s" % exc)

    def _busy(self):
        return GAME.on or self.listening or self.thinking or time.time() < self.speak_until

    def _synth(self, text, voice, lang):
        import numpy
        with self.speaker.lock:
            samples, rate = self.speaker.tts.create(text, voice=voice, speed=1.05, lang=lang)
        idx = numpy.round(numpy.arange(0, len(samples), rate / 16000.0)).astype(int)
        quiet = numpy.zeros(4000, numpy.float32)  # 0.25 s at 16 kHz
        return numpy.concatenate([quiet, samples[idx[idx < len(samples)]].astype(numpy.float32), quiet])

    def talk(self, on):
        if not self.listener:
            raise RuntimeError("la escucha por voz no está disponible")
        if on and CONFIG.get("private"):
            raise RuntimeError("estás en modo privado; quítalo con el candado")
        with self.lock:
            if on:
                self.conv_until = time.time() + 30
                self.listening = True
                self.listener.listen_now(0, 8)
            else:
                self.conv_until = 0.0
                self.listening = False
                self.listener.cancel()

    def _transcribe(self, pcm):
        started = time.time()
        try:
            if self.stt.model:
                return self.names.correct(self.stt(pcm))
            if self.stt.status.startswith("no disponible") and not self.whisper:
                import jarvis
                self.whisper = jarvis.Whisper(os.path.join(BASE, "models", "whisper"))
            return self.names.correct(self.whisper(pcm, self._prompt())) if self.whisper else ""
        finally:
            self.stt_secs = time.time() - started

    def set_private(self, on):
        """Private mode: Jarvis closes the microphone and the Windows mic is muted too, so nothing hears the room.
        Only the panel can end it, since Jarvis can no longer hear."""
        with CONFIG_LOCK:
            if bool(CONFIG.get("private")) == on:
                return
            if on:
                CONFIG["private_mic_was_muted"] = bool(STATS.audio.get("mic_muted"))
            CONFIG["private"] = on
            save_live_config()
        with self.lock:
            self.conv_until, self.listening = 0.0, False
        if self.listener:
            self.listener.cancel()
        set_mute(CAPTURE, on or CONFIG.get("private_mic_was_muted", False))
        STATS.refresh_audio()
        self._log("modo privado %s" % ("activado" if on else "desactivado"))

    def _speak(self, text):
        try:
            return self.speaker(text) if self.speaker else None
        except Exception as exc:
            self._log("voz: %s" % exc)
            return None

    def clip(self, reply):
        """Speaks the reply with the PC's neural voice: {"audio": id, "dur": seconds}, or {} to let the phone use its own."""
        made = self._speak(reply)
        if not made:
            return {}
        with self.lock:
            self.seq += 1
            self.clips[self.seq] = made[0]
            while len(self.clips) > 6:
                self.clips.popitem(last=False)
            return {"audio": self.seq, "dur": round(made[1], 1)}

    def say(self, text):
        """Voice for a reply to the microphone. With pc_voice (default) the PC plays it on its own output (the
        headset) and the event carries no clip, so phone and tablet stay quiet; otherwise the phone fetches the clip.
        The PC voice goes sentence by sentence: Kokoro needs ~3.5 s for a briefing but ~0.3 s for its first sentence."""
        import jarvis
        parts = jarvis.sentences(text)
        if not CONFIG.get("pc_voice", True) or not parts:
            return self.clip(text)
        first = self._speak(parts[0])
        if not first:
            return {}
        self.headset = self._headset()
        with self.lock:
            self.reply_turn += 1
            turn, hush = self.reply_turn, self.hush
        try:
            self._play(first[0])
        except (OSError, RuntimeError) as exc:
            self._log("voz en el PC: %s" % exc)
            return self.clip(text)
        if len(parts) > 1:
            threading.Thread(target=self._say_rest, args=(parts[1:], time.time() + first[1], turn, hush),
                             daemon=True).start()
        # Only the first sentence is measured. Scaling it overshot by 4 s on a briefing (a short first sentence carries
        # proportionally more silence), and the follow-up listening waits that long; Kokoro reads ~16 characters/s.
        return {"dur": round(first[1] + len(" ".join(parts[1:])) / 16.0, 1), "pc": True}

    def _say_rest(self, parts, free_at, turn, hush):
        for part in parts:
            made = self._speak(part)
            if not made:
                return
            time.sleep(max(0.0, free_at - time.time()))
            with self.lock:
                if (self.reply_turn, self.hush) != (turn, hush):
                    return
            try:
                self._play(made[0])
            except (OSError, RuntimeError) as exc:
                self._log("voz en el PC: %s" % exc)
                return
            free_at = time.time() + made[1]

    def _play(self, wav):
        import winsound
        # PlaySound can't play from memory asynchronously, and the file still playing can't be rewritten: alternate.
        with self.lock:
            self.pc_turn ^= 1
            path = os.path.join(DATA, "voz-pc-%d.wav" % self.pc_turn)
        with open(path, "wb") as f:
            f.write(wav)
        winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)

    def _beep(self, kind):
        # winsound.Beep is a harsh square wave; a soft pre-rendered chime played async costs nothing.
        import winsound
        if not CONFIG.get("wake_sound", True):
            return
        try:
            path = chime_file(kind)
            winsound.PlaySound(path, winsound.SND_FILENAME | winsound.SND_ASYNC | winsound.SND_NODEFAULT)
        except (OSError, RuntimeError) as exc:
            self._log("sonido: %s" % exc)

    def _vad(self, jarvis):
        try:
            return jarvis.Vad()
        except Exception as exc:
            self._log("silero no disponible: %s" % exc)
            return None

    def _cut(self, why):
        with self.lock:
            cut = time.time() < self.speak_until
            if cut:
                self.hush += 1
                self.speak_until = 0.0
                self._log(why)
        if cut and CONFIG.get("pc_voice", True):
            import winsound
            winsound.PlaySound(None, 0)

    def _barge(self):
        self._cut("interrumpido al hablarle")

    def _headset(self):
        try:
            out = next((d["label"] for d in output_devices() if d.get("default")), "")
        except Exception:
            return False
        return bool(HEADSET.search(out))

    def _can_be_cut(self):
        """Talking over Jarvis cuts him off only if the microphone can't hear him: a reply on speakers would cut itself."""
        if time.time() >= self.speak_until or not CONFIG.get("pc_voice", True):
            return False
        # Off unless asked for: with friends on Discord, talking to them cut every reply.
        forced = CONFIG.get("cortar_hablando", False)
        return self.headset if forced == "auto" else bool(forced)

    def _wake(self, followup):
        if not followup:
            self._cut("interrumpido mientras hablaba")
            self._beep("wake")
        if CONFIG.get("claude", True):
            BRAIN.warm(assistant_context)
        with self.lock:
            self.listening = True
            self.conv_until = max(self.conv_until, time.time() + 30)

    def _idle(self, followup):
        with self.lock:
            self.listening, self.nav_turn = False, False
            # Silence ends the conversation, like hanging up; only a wake word that led nowhere deserves the beep.
            self.conv_until = 0.0
            if followup:
                # Logged so a "sí" that never reached the brain (after «¿Lo hago?») shows up in voz.log.
                self._log("seguimiento: no oí nada")
                return
        self._log("activado pero no entendí nada")
        self._beep("miss")

    def _log(self, line):
        path = os.path.join(DATA, "voz.log")
        try:
            if os.path.exists(path) and os.path.getsize(path) > 200000:
                os.replace(path, path + ".1")
            with open(path, "a", encoding="utf-8") as f:
                f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + line + "\n")
        except OSError:
            pass

    def _command(self, texts):
        if BRAIN and CONFIG.get("claude", True):
            # Claude copes with Whisper's wording; a Vosk alternative that merely parses would mislead it.
            text = texts[0]
        else:
            ctx = assistant_context()
            text = next((t for t in texts if asistente.interpret(t, ctx).get("do")), texts[0])
        if len(text.split()) <= 3 and not asistente.nav(asistente.clean(text)):
            # Parakeet writes a lone "baja" as "Back up." or "Bye hurt."; Vosk only knows Spanish.
            text = next((t for t in texts[1:] if asistente.nav(asistente.clean(t))), text)
        nav_turn, self.nav_turn = self.nav_turn, False
        if nav_turn and not getattr(self.listener, "woke", True):
            said = asistente.clean(text)
            if REPEAT_NAV.match(said) and self.last_nav:
                text = self.last_nav
            elif not asistente.nav(said):
                # Opened without the wake word: friends' chat or a video must not become an order.
                self._log("navegación: ignoro «%s»" % text)
                with self.lock:
                    self.listening, self.conv_until = False, 0.0
                return
        with self.lock:
            self.listening, self.thinking = False, True
        started = time.time()
        try:
            result = ask(text, alts=texts[1:])
        except Exception as exc:
            result = {"reply": "No he podido hacerlo: %s" % exc}
        reply = result.get("reply", "")
        self._log("oído=%s | elegido=%s | respuesta=%s" % (" / ".join(texts), text, reply))
        thought = time.time()
        voice = self.say(reply) if reply else {}
        self._log("tiempos: transcripción %.1f s, cerebro y acción %.1f s, voz %.1f s" % (
            self.stt_secs, thought - started, time.time() - thought))
        # The phone polls every second and then fetches the audio; without the PC voice it reads ~14 characters/s.
        speaking = voice.get("dur", len(reply) / 14.0) + 1.5
        with self.lock:
            self.thinking = False
            self.seq += 1
            self.event = dict({"id": self.seq, "heard": text, "reply": reply, "confirm": result.get("confirm"),
                               "cancel": result.get("cancel"), "at": time.time()}, **voice)
            self.speak_until = time.time() + speaking
            # Only a question opens a turn without the wake word: after any reply it took friends' chat as orders.
            asks = result.get("confirm") or reply.rstrip().endswith("?")
            if self.conversing() and asks:
                self.conv_until = time.time() + speaking + 10
                self.listener.listen_now(speaking, 6, followup=True)
            elif self.conversing() and result.get("quiet") and not GAME.on:
                # Seen on screen, so no words: a chime, then the next short move ("baja", "más") needs no wake word.
                if asistente.nav(asistente.clean(text)):
                    self.last_nav = text
                self.nav_turn = True
                self.conv_until = time.time() + NAV_WINDOW + 2
                self.listener.listen_now(0.2, NAV_WINDOW, followup=True, eager=is_move)
        if result.get("quiet"):
            self._beep("ok")
        elif result.get("nothing"):
            self._beep("miss")

    def announce(self, text, confirm=None):
        """Jarvis speaks on his own (game summary, an on-screen task that ended): same path as a reply, so the phone
        plays it. confirm: token of what waits for a yes; the user can then answer without the wake word."""
        voice = self.say(text)
        with self.lock:
            self.seq += 1
            self.event = dict({"id": self.seq, "heard": "", "reply": text, "confirm": confirm, "at": time.time()},
                              **voice)
            speaking = voice.get("dur", len(text) / 14.0) + 1.5
            self.speak_until = time.time() + speaking
            if confirm:
                self.conv_until = time.time() + speaking + 10
                self.listener.listen_now(speaking, 6, followup=True)

    def snapshot(self):
        with self.lock:
            event = self.event if self.event and time.time() - self.event["at"] < 30 else None
            return {"voice": {"on": CONFIG.get("voice", True), "listening": self.listening, "event": event,
                              "hush": self.hush, "private": bool(CONFIG.get("private")),
                              "thinking": self.thinking, "conv": self.conversing(),
                              "status": ("%s · transcripción %s · voz %s" % (self.listener.status, self.stt.status,
                                                                       self.speaker.status))
                              if self.listener else "no disponible"}}


CONFIG = load_config()
CONFIG_LOCK = threading.Lock()
ALLOWED = {"mtime": None, "ips": set()}
BLOCKED_SEEN = set()


def save_live_config():
    """save_config for the running panel (call with CONFIG_LOCK held). `server.py --permitir/--quitar` edits the file
    from another process; writing the in-memory list back would undo it, so the file's current list wins."""
    CONFIG["allowed_ips"] = sorted(allowed_ips())
    save_config(CONFIG)


def allowed_ips():
    # Re-read on change so "server.py --permitir IP" works without restarting the panel.
    try:
        mtime = os.path.getmtime(CONFIG_PATH)
    except OSError:
        return ALLOWED["ips"]
    if mtime != ALLOWED["mtime"]:
        try:
            with open(CONFIG_PATH, encoding="utf-8-sig") as f:
                ips = json.load(f).get("allowed_ips", [])
            ALLOWED["ips"], ALLOWED["mtime"] = set(ips), mtime
        except (OSError, ValueError):
            pass
    return ALLOWED["ips"]


OWN_IPS = {"ips": set(), "at": 0.0}


def own_ips():
    """This PC's own addresses: a browser here that opens the panel by its LAN address is still this PC.
    Re-read every minute because the router may hand out a new address."""
    if time.time() - OWN_IPS["at"] > 60:
        try:
            OWN_IPS["ips"] = set(socket.gethostbyname_ex(socket.gethostname())[2])
        except OSError:
            pass
        OWN_IPS["at"] = time.time()
    return OWN_IPS["ips"]


def host_allowed(host):
    """The Host header names this PC: localhost, one of its addresses, its computer name, or a name added to
    "hosts" in panel-config.json (for a router DNS name such as "pc.lan")."""
    host = (host or "").strip().lower()
    if host.startswith("["):
        host = host[1:].split("]", 1)[0]
    elif host.count(":") == 1:
        host = host.split(":", 1)[0]
    if not host:
        return True  # HTTP/1.0 clients may omit it; the IP check still applies
    name = socket.gethostname().lower()
    names = {"localhost", "127.0.0.1", "::1", name, name + ".local", name + ".lan", name + ".home"}
    names |= {h.lower() for h in CONFIG.get("hosts", [])}
    return host in names or host in own_ips() or host == lan_ip()


def ip_allowed(ip):
    ips = allowed_ips()
    # Closed by default: an emptied list must not open the panel (shutdown, files, Claude) to the whole network.
    return ip in ips or ip in ("127.0.0.1", "::1") or ip in own_ips()
MEDIA = None
STATS = None
CALENDAR = calendario.Calendar(os.path.join(DATA, "icloud.json"),
                              os.path.join(DATA, "icloud-cache.json"))
REMINDERS = recordatorios.Reminders(on_fire=ring_alarm, path=os.path.join(DATA, "recordatorios.json"))
VOICE = Voice()
BRAIN = cerebro.Brain(CONFIG.get("claude_model", "claude-haiku-5-5"), execute,
                      park_intent, confirm_pending, VOICE._log,
                      os.path.join(DATA, "claude-cwd"),
                      memory=memoria.Memory(os.path.join(DATA, "memoria.db")),
                      local_model=CONFIG.get("local_model", LOCAL_MODEL), use_local=lambda: not GAME.on)
SPOTIFY = musica.Spotify(os.path.join(DATA, "spotify.json"),
                         "http://127.0.0.1:%d/spotify/callback" % CONFIG.get("port", 8800),
                         prefer_pc=lambda: CONFIG.get("spotify_pc", True), can_open=lambda: not GAME.on)
FAILED = {"count": 0, "until": 0.0}
LOGIN_LOCK = threading.Lock()
# One-time value the Spotify page embeds in its form: a GET from another website cannot read it, so it cannot
# swap the linked Client ID (which would unlink Spotify) by loading /spotify?client_id=... in an <img>.
SPOTIFY_FORM = {"nonce": secrets.token_urlsafe(16)}
MIME = {".html": "text/html; charset=utf-8", ".js": "application/javascript; charset=utf-8",
        ".css": "text/css; charset=utf-8", ".png": "image/png", ".json": "application/json"}


SPOTIFY_PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width">
<title>Jarvis y Spotify</title><style>body{font:16px system-ui;max-width:640px;margin:2em auto;padding:0 16px;
background:#111;color:#eee}input{width:100%%;padding:.5em;font:inherit}button{margin-top:.6em;padding:.5em 1.2em;
font:inherit}code{background:#222;padding:2px 4px}b{color:#1db954}</style>
<h1>Jarvis y Spotify</h1><p>Estado: <b>%(status)s</b></p><p>%(msg)s</p>
<ol><li>Entra en <a href="https://developer.spotify.com/dashboard" style="color:#1db954">developer.spotify.com/dashboard</a>
y pulsa <i>Create app</i>.</li><li>Nombre: Jarvis. Redirect URI: <code>%(redirect)s</code>. Marca <i>Web API</i>.</li>
<li>Copia el <i>Client ID</i> de la app, pégalo aquí y acepta en Spotify.</li></ol>
<form><input name="client_id" placeholder="Client ID" autocomplete="off"><input type="hidden" name="n"
value="%(nonce)s"><button>Conectar</button></form>"""


def _same(a, b):
    """compare_digest raises on non-ASCII str or a PIN stored as a number in the JSON; compare bytes instead."""
    return secrets.compare_digest(str(a).encode("utf-8"), str(b).encode("utf-8"))


class Handler(BaseHTTPRequestHandler):
    server_version = "PanelEscritorio/2.0"
    # Socket timeout: a client that connects and stalls (or sends a short body) no longer pins a thread forever.
    timeout = 30

    def log_message(self, fmt, *args):
        pass

    def _send(self, code, body, ctype="application/json; charset=utf-8", headers=None):
        data = body if isinstance(body, bytes) else json.dumps(body, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        headers = headers or {}
        if "Cache-Control" not in headers:
            self.send_header("Cache-Control", "no-store")
        for k, v in headers.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def _token(self):
        cookie = SimpleCookie(self.headers.get("Cookie", ""))
        return cookie["pt"].value if "pt" in cookie else None

    def _authed(self):
        token = self._token()
        with CONFIG_LOCK:
            return bool(token) and any(_same(token, t) for t in CONFIG["tokens"])

    def _form(self):
        try:
            length = int(self.headers.get("Content-Length") or 0)
        except ValueError:
            length = 0
        # A negative length used to mean "read until the client hangs up", which never came.
        length = max(0, min(length, 65536))
        body = self.rfile.read(length).decode("utf-8", "replace") if length else ""
        return {k: v[0] for k, v in parse_qs(body).items()}

    def _blocked(self):
        ip = self.client_address[0]
        if not host_allowed(self.headers.get("Host", "")):
            # DNS rebinding: a page on evil.example that re-points its name at this PC would be same-origin with the
            # panel. Its requests still say "Host: evil.example", so only this PC's own names and addresses pass.
            self._send(421, "Nombre de host no reconocido.".encode("utf-8"), "text/plain; charset=utf-8")
            return True
        if ip_allowed(ip):
            return False
        if ip not in BLOCKED_SEEN:
            BLOCKED_SEEN.add(ip)
            print("  Bloqueado: %s intentó entrar. Para autorizarlo: python server.py --permitir %s" % (ip, ip))
            if sys.stdout:
                sys.stdout.flush()
        self._send(403, "Este dispositivo no está autorizado para usar el panel.".encode("utf-8"), "text/plain; charset=utf-8")
        return True

    def do_GET(self):
        if self._blocked():
            return
        path, _, query = self.path.partition("?")
        params = {k: v[0] for k, v in parse_qs(query).items()}
        if path.startswith("/spotify"):
            return self._spotify(path, params)
        if path == "/api/state":
            if not self._authed():
                return self._send(401, {"error": "login"})
            return self._send(200, STATS.snapshot())
        if path == "/api/actions":
            if not self._authed():
                return self._send(401, {"error": "login"})
            with CONFIG_LOCK:
                public = [{k: a.get(k) for k in ("id", "page", "label", "icon", "confirm", "type", "value")}
                          for a in CONFIG["actions"]]
            with USAGE_LOCK:
                for a in public:
                    a["uses"] = USAGE.get(a["id"], 0)
                    if a["type"] not in ("audio",):
                        a["value"] = None
            return self._send(200, public)
        if path == "/api/tts":
            if not self._authed():
                return self._send(401, {"error": "login"})
            cid = params.get("id", "")
            with VOICE.lock:
                clip = VOICE.clips.get(int(cid)) if cid.isdigit() else None
            if clip is None:
                return self._send(404, {"error": "sin audio"})
            # Safari asks for media in byte ranges and won't play a file served without them.
            m = re.match(r"bytes=(\d*)-(\d*)$", self.headers.get("Range", ""))
            if m and (m.group(1) or m.group(2)):
                if not m.group(1):  # "bytes=-500": the last 500 bytes
                    start, end = max(0, len(clip) - int(m.group(2))), len(clip) - 1
                else:
                    start = int(m.group(1))
                    end = min(int(m.group(2)) if m.group(2) else len(clip) - 1, len(clip) - 1)
                if start >= len(clip) or start > end:
                    return self._send(416, b"", "audio/wav", headers={"Content-Range": "bytes */%d" % len(clip)})
                return self._send(206, clip[start:end + 1], "audio/wav", headers={
                    "Content-Range": "bytes %d-%d/%d" % (start, end, len(clip)), "Accept-Ranges": "bytes"})
            return self._send(200, clip, "audio/wav", headers={"Accept-Ranges": "bytes"})
        if path in ("/api/audio", "/api/games", "/api/steamcover") and not self._authed():
            return self._send(401, {"error": "login"})
        if path == "/api/audio":
            try:
                return self._send(200, {"devices": output_devices(), "apps": audio_apps()})
            except Exception as exc:
                return self._send(500, {"error": str(exc)})
        if path == "/api/games":
            installed = steam_games()
            with USAGE_LOCK:
                games = [{"appid": g["appid"], "name": g["name"], "cover": bool(g["cover"]),
                          "uses": USAGE.get("game:" + g["appid"], 0)} for g in installed]
            return self._send(200, games)
        if path == "/api/steamcover":
            game = next((g for g in steam_games() if g["appid"] == params.get("id")), None)
            if not game or not game["cover"]:
                return self._send(404, {"error": "sin portada"})
            try:
                with open(game["cover"], "rb") as f:
                    img = f.read()
            except OSError:
                return self._send(404, {"error": "sin portada"})
            # Covers never change for an app id, so let Safari keep them.
            return self._send(200, img, "image/jpeg", headers={"Cache-Control": "private, max-age=604800"})
        if path == "/api/cover":
            if not self._authed():
                return self._send(401, {"error": "login"})
            try:
                with open(COVER_PATH, "rb") as f:
                    img = f.read()
            except OSError:
                return self._send(404, {"error": "sin portada"})
            ctype = "image/png" if img[:4] == b"\x89PNG" else "image/jpeg"
            return self._send(200, img, ctype)
        if path == "/":
            path = "/index.html"
        full = os.path.normpath(os.path.join(STATIC, path.lstrip("/")))
        if not full.startswith(STATIC + os.sep) or not os.path.isfile(full):
            return self._send(404, {"error": "no encontrado"})
        with open(full, "rb") as f:
            self._send(200, f.read(), MIME.get(os.path.splitext(full)[1], "application/octet-stream"))

    def _spotify(self, path, params):
        # Linking hands Jarvis your Spotify account, so only this PC's own browser may do it.
        if self.client_address[0] not in ("127.0.0.1", "::1"):
            return self._send(403, "Conecta Spotify desde el navegador del PC.".encode("utf-8"), "text/plain; charset=utf-8")
        msg = ""
        try:
            if path == "/spotify/callback":
                if params.get("error"):
                    raise ValueError("Spotify no ha dado permiso (%s)." % params["error"])
                SPOTIFY.finish_login(params.get("code", ""), params.get("state"))
                msg = "Listo: Spotify conectado. Ya puedes decir \"Jarvis, ponme...\". Puedes cerrar esta pestaña."
            elif params.get("client_id"):
                if not _same(params.get("n", ""), SPOTIFY_FORM["nonce"]):
                    raise ValueError("Pega el Client ID en el formulario de esta página.")
                SPOTIFY_FORM["nonce"] = secrets.token_urlsafe(16)
                return self._send(302, b"", headers={"Location": SPOTIFY.login_url(params["client_id"])})
        except (ValueError, OSError, KeyError, TypeError) as exc:
            msg = str(exc)
        status = "Conectado." if SPOTIFY.linked() else "Sin conectar."
        # msg can carry the callback's ?error=..., i.e. text from whoever built the URL: escape it.
        page = SPOTIFY_PAGE % {"status": html.escape(status), "msg": html.escape(msg),
                               "redirect": html.escape(SPOTIFY.redirect_uri), "nonce": SPOTIFY_FORM["nonce"]}
        return self._send(200, page.encode("utf-8"), "text/html; charset=utf-8")

    def do_POST(self):
        if self._blocked():
            return
        path = self.path.split("?", 1)[0]
        # A custom header forces a CORS preflight, which this server never answers, so other websites cannot trigger actions.
        if self.headers.get("X-Panel") != "1":
            return self._send(403, {"error": "prohibido"})
        if path == "/api/login":
            # Body first, then check-and-count in one locked step: checking the lockout before a slow body arrived
            # let many parallel attempts all pass the check before any failure was counted.
            pin = self._form().get("pin", "").strip()
            with LOGIN_LOCK:
                now = time.time()
                if now < FAILED["until"]:
                    return self._send(429, {"error": "Demasiados intentos. Espera un minuto."})
                if not _same(pin, CONFIG["pin"]):
                    FAILED["count"] += 1
                    if FAILED["count"] >= 5:
                        FAILED["count"], FAILED["until"] = 0, now + 60
                    return self._send(401, {"error": "PIN incorrecto"})
                FAILED["count"] = 0
            token = secrets.token_urlsafe(32)
            with CONFIG_LOCK:
                CONFIG["tokens"] = (CONFIG["tokens"] + [token])[-20:]
                # Keep devices authorised from the command line while the panel was running.
                save_live_config()
            cookie = "pt=%s; Path=/; Max-Age=31536000; HttpOnly; SameSite=Strict" % token
            return self._send(200, {"ok": True}, headers={"Set-Cookie": cookie})
        if not self._authed():
            return self._send(401, {"error": "login"})
        if path == "/api/action":
            action_id = self._form().get("id", "")
            with CONFIG_LOCK:
                action = next((a for a in CONFIG["actions"] if a["id"] == action_id), None)
            if not action:
                return self._send(404, {"error": "Acción no encontrada"})
            try:
                run_action(action)
            except Exception as exc:
                return self._send(500, {"error": str(exc)})
            count_use(action["id"])
            return self._send(200, {"ok": True})
        if path in ("/api/device", "/api/appvol", "/api/game", "/api/ask"):
            form = self._form()
            try:
                if path == "/api/device":
                    set_output_device(form.get("id", ""))
                    STATS.refresh_audio()
                elif path == "/api/appvol":
                    level = float(form["level"]) if "level" in form else None
                    mute = form["mute"] == "1" if "mute" in form else None
                    set_app_volume(form.get("app", ""), level=level, mute=mute)
                elif path == "/api/game":
                    launch_game(form.get("appid", ""))
                    count_use("game:" + form.get("appid", ""))
                else:
                    result = ask(form.get("text", ""), form.get("token", ""))
                    return self._send(200, dict(result, **VOICE.clip(result.get("reply", ""))))
            except Exception as exc:
                if path == "/api/ask":
                    return self._send(200, {"reply": "No he podido hacerlo: %s" % exc, "ok": False})
                return self._send(400, {"error": str(exc)})
            return self._send(200, {"ok": True})
        if path == "/api/volume":
            try:
                set_volume(float(self._form().get("level", "")))
            except Exception as exc:
                return self._send(400, {"error": str(exc)})
            STATS.refresh_audio()
            return self._send(200, {"ok": True})
        if path == "/api/talk":
            try:
                VOICE.talk(self._form().get("on") == "1")
            except Exception as exc:
                return self._send(200, dict(VOICE.snapshot(), error=str(exc)))
            return self._send(200, VOICE.snapshot())
        if path == "/api/voice":
            on = self._form().get("on") == "1"  # read the body before taking the lock every request needs
            with CONFIG_LOCK:
                CONFIG["voice"] = on
                save_live_config()
            return self._send(200, VOICE.snapshot())
        if path == "/api/private":
            VOICE.set_private(self._form().get("on") == "1")
            return self._send(200, VOICE.snapshot())
        if path == "/api/say":
            text = self._form().get("text", "").strip()[:500]
            if not text:
                return self._send(400, {"error": "sin texto"})
            VOICE.announce(text)
            return self._send(200, {"ok": True})
        return self._send(404, {"error": "no encontrado"})


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.168.0.1", 9))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def main():
    if len(sys.argv) == 3 and sys.argv[1] in ("--permitir", "--quitar"):
        ip = sys.argv[2]
        with CONFIG_LOCK:
            ips = list(CONFIG.get("allowed_ips", []))
            if sys.argv[1] == "--permitir" and ip not in ips:
                ips.append(ip)
            if sys.argv[1] == "--quitar" and ip in ips:
                ips.remove(ip)
            CONFIG["allowed_ips"] = ips
            save_config(CONFIG)
        print("Dispositivos autorizados: %s" % (", ".join(ips) or "ninguno (solo este PC)"))
        return
    global MEDIA, STATS
    MEDIA = MediaWatcher()
    STATS = Stats()
    VOICE.start()
    threading.Thread(target=watch_games, daemon=True).start()
    threading.Thread(target=watch_notifications, daemon=True).start()
    threading.Thread(target=watch_mail, daemon=True).start()
    port = int(CONFIG["port"])
    server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
    print("Panel de escritorio en marcha")
    print("  Abre en el iPhone:  http://%s:%d" % (lan_ip(), port))
    print("  PIN: el de panel-config.json")
    print("  Dispositivos autorizados: %s" % (", ".join(CONFIG.get("allowed_ips", [])) or "ninguno (solo este PC)"))
    print("  Cierra esta ventana para pararlo.")
    # pythonw (start with Windows, no window) has no console: sys.stdout is None there.
    if sys.stdout:
        sys.stdout.flush()
    server.serve_forever()


if __name__ == "__main__":
    main()
