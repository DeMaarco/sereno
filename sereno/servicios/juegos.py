"""The games installed with Steam and Epic, and launching them."""
import json
import os
import re
import time

from sereno.servicios import uso
from sereno.windows import procesos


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


def epic_games():
    """Epic does not record when a game was last played, so remember when the panel last saw it running."""
    try:
        names = [f for f in os.listdir(EPIC_MANIFESTS) if f.endswith(".item")]
    except OSError:
        return []
    running = procesos.running_paths() if names else []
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
        with uso.USAGE_LOCK:
            uso.USAGE[key] = int(time.time())
        uso.save_usage()  # was only kept in memory, so a restart lost when the game was last played
    with uso.USAGE_LOCK:
        last = uso.USAGE.get(key, 0)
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
        with uso.USAGE_LOCK:
            uso.USAGE["seen:" + appid] = int(time.time())
        uso.save_usage()
    STEAM_CACHE["at"] = 0.0
