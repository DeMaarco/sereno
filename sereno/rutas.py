"""Where things live. The code is in sereno/; what the user installs or keeps (config, data, models) stays at the root
of the project, next to Iniciar panel.bat, as before the code moved into the package."""
import os


PAQUETE = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(PAQUETE)
MODELOS = os.path.join(RAIZ, "models")
WEB = os.path.join(PAQUETE, "panel", "web")
MEDIA_PS1 = os.path.join(PAQUETE, "windows", "media.ps1")

# data/ and panel-config.json are the user's: git-ignored, at the root. SERENO_DATA / SERENO_CONFIG point them
# elsewhere (the tests use a temporary folder so they never touch the real ones).
DATOS = os.environ.get("SERENO_DATA") or os.path.join(RAIZ, "data")
CONFIG = os.environ.get("SERENO_CONFIG") or os.path.join(RAIZ, "panel-config.json")


def datos(*partes):
    """A path inside data/."""
    return os.path.join(DATOS, *partes)


def usar(datos_dir=None, config=None):
    """Points data/ and the config file somewhere else (tests); call before arrancar()."""
    global DATOS, CONFIG
    if datos_dir:
        DATOS = datos_dir
    if config:
        CONFIG = config
