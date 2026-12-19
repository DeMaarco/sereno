import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys, time
sys.path.insert(0, ROOT)
from sereno.asistente import cerebro
ran = []
logs = []
b = cerebro.Brain("claude-haiku-5-5", lambda i: (ran.append(i), "ok")[1], lambda i: None, lambda: "", logs.append,
                  ROOT + r"\data\claude-cwd")
ctx = {"games": [{"appid": "epic:Sugar", "name": "Rocket League"}]}
for t, city in [("qué temperatura hace", None), ("hazme un resumen de lo que ha pasado hoy en el mundo", None),
                ("qué tiempo hará mañana", "Madrid"), ("pon el volumen al 20", None)]:
    sit = cerebro.situation_line({"volume": 40}, None, [], "Altavoces", city=city)
    ran.clear(); t0 = time.time(); r = b.ask(t, ctx, sit)
    print("%.1fs | %s\n   -> %s | intents %s" % (time.time() - t0, t, r and r["reply"], ran))
print("\n".join(l for l in logs if not l.startswith("claude: ") or "fallo" in l or "s," in l))
