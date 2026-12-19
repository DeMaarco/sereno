import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys, time
sys.path.insert(0, ROOT)
from sereno.asistente import reglas
from sereno.asistente import cerebro
ctx = {"actions": [{"id": "cancelshutdown", "label": "Cancelar apagado"}, {"id": "sleep", "label": "Suspender"}]}
for t in ["buenas noches", "me voy a dormir", "suspende el pc"]:
    print("reglas:", t, "->", reglas.interpret(t, ctx).get("do"), reglas.interpret(t, ctx).get("id", ""))
ran, logs = [], []
def park(i): return "TOKEN" if i.get("do") == "shutdown_in" else None
b = cerebro.Brain("claude-haiku-5-5", lambda i: (ran.append(i), "")[1], park, lambda: "Apagado programado.", logs.append,
                  ROOT + r"\data\claude-cwd")
sit = cerebro.situation_line({"volume": 40}, {"title": "Lo-fi", "status": "Playing"}, [], "Altavoces")
for t in ["buenas noches Jarvis", "sí", "me voy a dormir, apaga el ordenador en una hora", "cancela el apagado"]:
    ran.clear(); t0 = time.time(); r = b.ask(t, ctx, sit)
    print("%.1fs | %s -> %s | ejecutado %s" % (time.time() - t0, t, r, ran))
print("\n".join(l for l in logs if "acciones" in l or "fallo" in l))
