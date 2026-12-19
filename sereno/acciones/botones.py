"""The panel's buttons (panel-config.json "actions"): keys, programs, audio and system actions."""
import ctypes
import os
import subprocess
import threading

from sereno import app
from sereno.windows import audio, teclado, win32


def run_action(action):
    kind, value = action["type"], action["value"]
    if kind == "keys":
        teclado.press_keys(value, action.get("repeat", 1))
    elif kind == "open":
        os.startfile(value)
    elif kind == "run":
        subprocess.Popen(value if isinstance(value, list) else [value], cwd=os.path.expanduser("~"))
    elif kind == "audio":
        if value == "mute_toggle":
            audio.toggle_mute(audio.RENDER)
        elif value == "mic_toggle":
            audio.toggle_mute(audio.CAPTURE)
        else:
            raise ValueError("Acción de audio desconocida: %s" % value)
        app.STATS.refresh_audio()
    elif kind == "system":
        if value == "lock":
            win32.user32.LockWorkStation()
        elif value == "monitor_off":
            # Delayed so the tap that triggered it does not wake the screen straight away.
            threading.Timer(0.8, lambda: win32.user32.PostMessageW(0xFFFF, 0x0112, 0xF170, 2)).start()
        elif value == "sleep":
            # Delayed so the HTTP reply reaches the panel before the PC goes to sleep.
            threading.Timer(1.0, lambda: ctypes.windll.powrprof.SetSuspendState(0, 1, 0)).start()
        elif value == "shutdown":
            subprocess.Popen(["shutdown", "/s", "/t", "15"], creationflags=win32.CREATE_NO_WINDOW)
        elif value == "restart":
            subprocess.Popen(["shutdown", "/r", "/t", "15"], creationflags=win32.CREATE_NO_WINDOW)
        elif value == "cancel_shutdown":
            subprocess.Popen(["shutdown", "/a"], creationflags=win32.CREATE_NO_WINDOW)
        else:
            raise ValueError("Acción de sistema desconocida: %s" % value)
    else:
        raise ValueError("Tipo de acción desconocido: %s" % kind)
