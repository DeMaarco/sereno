"""Import this before anything that needs Sereno running (app.CONFIG, app.VOICE...): builds the shared state once,
with a temporary data folder and config file, so the tests never touch the user's data/ or panel-config.json."""
import atexit
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno import app  # noqa: E402

if app.CONFIG is None:
    _dir = tempfile.mkdtemp(prefix="sereno-tests-")
    app.arrancar(os.path.join(_dir, "data"), os.path.join(_dir, "panel-config.json"))
    atexit.register(shutil.rmtree, _dir, ignore_errors=True)
