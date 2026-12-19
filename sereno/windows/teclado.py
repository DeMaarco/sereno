"""Key presses and typed text through SendInput / keybd_event."""
import ctypes
import time
from ctypes import wintypes

from sereno.windows import win32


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
        win32.user32.SendInput(len(events), arr, ctypes.sizeof(INPUT))


def press_keys(combo, repeat=1):
    codes = []
    for part in combo.lower().split("+"):
        part = part.strip()
        if part not in VK:
            raise ValueError("Tecla desconocida: %s" % part)
        codes.append(VK[part])
    for _ in range(max(1, int(repeat))):
        for code in codes:
            win32.user32.keybd_event(code, 0, 1 if code in EXTENDED else 0, 0)
        for code in reversed(codes):
            win32.user32.keybd_event(code, 0, (1 if code in EXTENDED else 0) | 2, 0)
        time.sleep(0.03)
