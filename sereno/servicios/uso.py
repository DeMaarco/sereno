"""How often each button and game is used, to sort the panel."""
import json
import os
import threading

from sereno import rutas


USAGE_LOCK = threading.RLock()
USAGE = {}  # {"button id" or "game:appid" or "seen:epic:...": count or timestamp}, filled by cargar()


def usage_path():
    return rutas.datos("usage.json")


def load_usage():
    try:
        with open(usage_path(), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def cargar():
    """Reads usage.json into USAGE (in place: other modules hold a reference to it)."""
    with USAGE_LOCK:
        USAGE.clear()
        USAGE.update(load_usage())


def save_usage():
    # Temp file + replace: writing in place meant a crash mid-write reset every counter to zero.
    with USAGE_LOCK:
        try:
            path = usage_path()
            os.makedirs(os.path.dirname(path), exist_ok=True)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(USAGE, f)
            os.replace(tmp, path)
        except OSError:
            pass


def count_use(key):
    with USAGE_LOCK:
        USAGE[key] = USAGE.get(key, 0) + 1
    save_usage()
