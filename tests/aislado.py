"""Import this before `import server` in a test: points server.py at a throwaway data folder and config file.

server.py builds its stores (reminders, memory, mail, tokens...) and reads panel-config.json as it is imported, so
without this the tests would write into the user's real data/ and create a panel-config.json with a random PIN.
"""
import atexit
import os
import shutil
import tempfile

if "SERENO_DATA" not in os.environ:
    _dir = tempfile.mkdtemp(prefix="sereno-tests-")
    os.environ["SERENO_DATA"] = os.path.join(_dir, "data")
    os.environ["SERENO_CONFIG"] = os.path.join(_dir, "panel-config.json")
    atexit.register(shutil.rmtree, _dir, ignore_errors=True)
