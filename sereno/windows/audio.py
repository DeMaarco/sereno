"""Windows audio through Core Audio's COM vtables (no extra packages): volume, mute, output device and per-app
volume."""
import ctypes
import math
import re
from ctypes import wintypes

from sereno.windows import procesos, win32


class GUID(ctypes.Structure):
    _fields_ = [("Data1", ctypes.c_ulong), ("Data2", ctypes.c_ushort), ("Data3", ctypes.c_ushort), ("Data4", ctypes.c_ubyte * 8)]


def _guid(text):
    g = GUID()
    win32.ole32.CLSIDFromString(ctypes.c_wchar_p("{%s}" % text), ctypes.byref(g))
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
    init = win32.ole32.CoInitializeEx(None, 0)
    enum, dev, vol = ctypes.c_void_p(), ctypes.c_void_p(), ctypes.c_void_p()
    try:
        hr = win32.ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 23,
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
            win32.ole32.CoUninitialize()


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
win32.ole32.CoTaskMemFree.argtypes = [ctypes.c_void_p]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("val", ctypes.c_void_p), ("pad", ctypes.c_void_p)]


PKEY_FriendlyName = PROPERTYKEY(_guid("A45C254E-DF1C-4EFD-8020-67D146A850E0"), 14)


def _release(*objs):
    for obj in objs:
        if obj.value:
            _vcall(obj.value, 2, ())
            obj.value = None


def _with_enumerator(work):
    init = win32.ole32.CoInitializeEx(None, 0)
    enum = ctypes.c_void_p()
    try:
        if win32.ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 23,
                                  ctypes.byref(IID_IMMDeviceEnumerator), ctypes.byref(enum)) < 0:
            return None
        return work(enum.value)
    finally:
        _release(enum)
        if init >= 0:
            win32.ole32.CoUninitialize()


def _device_id(dev):
    p = ctypes.c_void_p()
    _vcall(dev, 5, (ctypes.POINTER(ctypes.c_void_p),), ctypes.byref(p))
    try:
        return ctypes.wstring_at(p.value)
    finally:
        win32.ole32.CoTaskMemFree(p)


def _device_name(dev):
    store = ctypes.c_void_p()
    _vcall(dev, 4, (wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p)), 0, ctypes.byref(store))
    try:
        pv = PROPVARIANT()
        _vcall(store.value, 5, (ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)),
               ctypes.byref(PKEY_FriendlyName), ctypes.byref(pv))
        name = ctypes.wstring_at(pv.val) if pv.vt == 31 and pv.val else ""
        win32.ole32.PropVariantClear(ctypes.byref(pv))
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
    init = win32.ole32.CoInitializeEx(None, 0)
    policy = ctypes.c_void_p()
    try:
        hr = win32.ole32.CoCreateInstance(ctypes.byref(CLSID_PolicyConfig), None, 23, ctypes.byref(IID_IPolicyConfig), ctypes.byref(policy))
        if hr < 0:
            raise OSError("No se puede cambiar la salida de audio")
        for role in (0, 1, 2):
            _vcall(policy.value, 13, (ctypes.c_wchar_p, ctypes.c_int), device_id, role)
    finally:
        _release(policy)
        if init >= 0:
            win32.ole32.CoUninitialize()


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


def audio_apps():
    apps = {}

    def each(pid, vol, state):
        exe = procesos.process_name(pid) if pid else ""
        # State 2 = expired session; pid 0 = Windows system sounds.
        if not exe or state == 2 or re.search(r"(?i)overlay|crashpad|crashhandler", exe):
            return
        level, muted = ctypes.c_float(), ctypes.c_int()
        _vcall(vol, 4, (ctypes.POINTER(ctypes.c_float),), ctypes.byref(level))
        _vcall(vol, 6, (ctypes.POINTER(ctypes.c_int),), ctypes.byref(muted))
        app = apps.get(exe)
        if app is None:
            apps[exe] = {"app": exe, "name": procesos.app_label(exe, pid), "volume": round(level.value * 100),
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
        if not pid or procesos.process_name(pid) != exe:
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
