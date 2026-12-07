import json, sys, time, urllib.request, urllib.parse, http.cookiejar
BASE = "http://127.0.0.1:8800"
cfg = json.load(open(sys.argv[1], encoding="utf-8-sig"))
jar = http.cookiejar.CookieJar()
op = urllib.request.build_opener(urllib.request.HTTPCookieProcessor(jar))
def call(path, data=None):
    body = urllib.parse.urlencode(data).encode() if data is not None else None
    r = urllib.request.Request(BASE + path, data=body, headers={"X-Panel": "1"} if body is not None else {})
    try:
        with op.open(r, timeout=10) as resp:
            raw = resp.read()
            return resp.status, (json.loads(raw) if resp.headers.get_content_type() == "application/json" else len(raw))
    except urllib.error.HTTPError as e:
        return e.code, None
out = {}
out["login"] = call("/api/login", {"pin": cfg["pin"]})[0]
time.sleep(2.5)
st = call("/api/state")[1]
out["state"] = {k: st.get(k) for k in ("cpu", "gpu", "vram_used", "cpu_temp", "gpu_temp", "volume", "reminders", "alerts")}
s, a = call("/api/audio"); out["audio"] = (s, [d["label"] for d in a["devices"]], [x["name"] for x in a["apps"]])
s, g = call("/api/games"); out["games"] = (s, len(g), g[0]["name"])
out["cover"] = call("/api/steamcover?id=" + g[0]["appid"])
out["cover_bad"] = call("/api/steamcover?id=..%5C..%5Cwindows")[0]
acts = call("/api/actions")[1]; out["actions"] = (len(acts), sorted({x["page"] for x in acts}), "uses" in acts[0])
for q in ["¿Qué hora es?", "cómo va el pc", "qué suena", "recuérdame en 3 segundos probar el panel", "apaga el pc", "abre zzzz"]:
    out[q] = call("/api/ask", {"text": q})[1]
time.sleep(4.5)
out["alerts_after"] = [x["text"] for x in call("/api/state")[1]["alerts"]]
out["bad_token"] = call("/api/ask", {"token": "nope"})[1]
out["no_header"] = urllib.request.urlopen(urllib.request.Request(BASE + "/api/ask", data=b"text=hola"), timeout=5).status if False else "skip"
print(json.dumps(out, ensure_ascii=False, indent=1))
