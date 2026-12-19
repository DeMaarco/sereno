"""Composition root: the one place that builds Sereno's shared state and starts it.

Importing any module of the package has no side effects. arrancar() reads the config and builds the objects the
rest of the code reaches through this module (app.CONFIG, app.VOICE, app.BRAIN...); main() also starts the threads,
the microphone and the web server. The tests call arrancar() with a temporary data folder and never call main().
"""
import os
import sys
import threading

from sereno import rutas


# Built by arrancar(); None until then.
CONFIG = None
CONFIG_LOCK = threading.Lock()
GAME = None  # servicios.partida.GameMode: a game is running (the local model and the keyboard stay out of its way)
SESSIONS = None  # servicios.partida.Sessions: what happened in each game, for the summary at the end
MAIL = None  # servicios.correo.Mailbox
CALENDAR = None  # servicios.calendario.Calendar (iCloud)
REMINDERS = None  # servicios.recordatorios.Reminders
SPOTIFY = None  # servicios.musica.Spotify
VOICE = None  # voz.puente.Voice
BRAIN = None  # asistente.cerebro.Brain
# Started by main() only: they read the PC all the time.
MEDIA = None  # windows.multimedia.MediaWatcher
STATS = None  # windows.monitor.Stats


def arrancar(datos=None, config=None):
    """Builds the shared state. datos/config point data/ and panel-config.json elsewhere (the tests)."""
    global CONFIG, GAME, SESSIONS, MAIL, CALENDAR, REMINDERS, SPOTIFY, VOICE, BRAIN
    from sereno import config as configuracion
    from sereno import acciones
    from sereno.acciones import confirmar
    from sereno.asistente import cerebro, memoria
    from sereno.servicios import calendario, correo, musica, partida, recordatorios, uso
    from sereno.voz import puente

    rutas.usar(datos, config)
    # data/ is git-ignored: a fresh clone run without instalar.bat does not have it, and every store writes there.
    os.makedirs(rutas.DATOS, exist_ok=True)
    CONFIG = configuracion.load_config()
    uso.cargar()
    GAME = partida.GameMode()
    SESSIONS = partida.Sessions(rutas.datos("partidas.json"))
    MAIL = correo.Mailbox(rutas.DATOS)
    CALENDAR = calendario.Calendar(rutas.datos("icloud.json"), rutas.datos("icloud-cache.json"))
    REMINDERS = recordatorios.Reminders(on_fire=puente.ring_alarm, path=rutas.datos("recordatorios.json"))
    VOICE = puente.Voice()
    BRAIN = cerebro.Brain(CONFIG.get("claude_model", "claude-haiku-5-5"), acciones.ejecutar,
                          confirmar.park_intent, confirmar.confirm_pending, VOICE._log, rutas.datos("claude-cwd"),
                          memory=memoria.Memory(rutas.datos("memoria.db")),
                          local_model=CONFIG.get("local_model", configuracion.LOCAL_MODEL),
                          use_local=lambda: not GAME.on)
    SPOTIFY = musica.Spotify(rutas.datos("spotify.json"),
                             "http://127.0.0.1:%d/spotify/callback" % CONFIG.get("port", 8800),
                             prefer_pc=lambda: CONFIG.get("spotify_pc", True), can_open=lambda: not GAME.on)


def permitir(accion, ip):
    """`--permitir IP` / `--quitar IP`: edits the allowed devices in panel-config.json (also while the panel runs)."""
    from sereno import config as configuracion
    with CONFIG_LOCK:
        ips = list(CONFIG.get("allowed_ips", []))
        if accion == "--permitir" and ip not in ips:
            ips.append(ip)
        if accion == "--quitar" and ip in ips:
            ips.remove(ip)
        CONFIG["allowed_ips"] = ips
        configuracion.save_config(CONFIG)
    print("Dispositivos autorizados: %s" % (", ".join(ips) or "ninguno (solo este PC)"))


def main(argv=None):
    global MEDIA, STATS
    argv = sys.argv[1:] if argv is None else argv
    arrancar()
    if len(argv) == 2 and argv[0] in ("--permitir", "--quitar"):
        return permitir(argv[0], argv[1])
    from sereno import vigilantes
    from sereno.panel import servidor
    from sereno.windows import monitor, multimedia

    MEDIA = multimedia.MediaWatcher()
    STATS = monitor.Stats()
    VOICE.start()
    for watcher in (vigilantes.watch_games, vigilantes.watch_notifications, vigilantes.watch_mail):
        threading.Thread(target=watcher, daemon=True).start()
    servidor.servir(int(CONFIG["port"]))
