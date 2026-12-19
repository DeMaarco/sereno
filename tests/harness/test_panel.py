import os
import json
import sys
import time
import urllib.error
import urllib.request

base = os.environ.get("PANEL_URL", "http://127.0.0.1:8800")
pin = json.load(open(sys.argv[1], encoding="utf-8"))["pin"]
results = {}


def call(method, path, body=None, headers=None):
    req = urllib.request.Request(base + path, data=body.encode() if body else None, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(req, timeout=5) as r:
            return r.status, r.read().decode(), r.headers
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode(), e.headers


time.sleep(4)
results["index"] = call("GET", "/")[0]
results["state_sin_login"] = call("GET", "/api/state")[0]
results["accion_sin_cabecera"] = call("POST", "/api/action", "id=lock")[0]
results["pin_malo"] = call("POST", "/api/login", "pin=000000x", {"X-Panel": "1"})[0]
status, _, headers = call("POST", "/api/login", "pin=" + pin, {"X-Panel": "1"})
results["pin_bueno"] = status
cookie = headers.get("Set-Cookie", "").split(";")[0]
auth = {"Cookie": cookie}
status, body, _ = call("GET", "/api/state", headers=auth)
state = json.loads(body)
results["state"] = {k: state[k] for k in ("host", "cpu", "net_down", "uptime")}
results["ram_pct"] = round(state["ram_used"] / state["ram_total"] * 100)
results["disk_pct"] = round(state["disk_used"] / state["disk_total"] * 100)
results["n_acciones"] = len(json.loads(call("GET", "/api/actions", headers=auth)[1]))
results["accion_inexistente"] = call("POST", "/api/action", "id=noexiste", dict(auth, **{"X-Panel": "1"}))[0]
results["path_traversal"] = call("GET", "/../../app.py")[0]
print(json.dumps(results, ensure_ascii=False))
