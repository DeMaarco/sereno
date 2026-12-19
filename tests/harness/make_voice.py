import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import json
ST = json.load(open("mock_state.json", encoding="utf-8")); AC = open("mock_actions.json", encoding="utf-8").read()
mock = '''<script>
var ST = %s, AC = %s, N = 0, POSTS = [], OUT = {};
ST.voice = {on: true, listening: false, status: "escuchando", event: {id: 3, heard: "viejo", reply: "viejo"}};
function snap(k) { OUT[k] = {ai: document.getElementById("ai").className, btn: document.getElementById("aibtn").className,
  log: document.getElementById("ailog").innerText, focus: (document.activeElement || {}).id, wake: document.getElementById("aiwake").textContent}; }
window.XMLHttpRequest = function () { var x = this; x.open = function (m, u) { x.m = m; x.u = u; }; x.setRequestHeader = function () {};
  x.send = function (b) { if (x.m === "POST") POSTS.push(x.u + " " + b); setTimeout(function () { x.readyState = 4; x.status = 200; ST.time = Date.now();
    var u = x.u, r = {ok: true};
    if (u.indexOf("actions") > -1) r = JSON.parse(AC); else if (u.indexOf("state") > -1) { N++; r = ST; }
    else if (u.indexOf("/api/voice") > -1) { ST.voice.on = false; ST.voice.status = "apagado"; r = {voice: ST.voice}; }
    else if (u.indexOf("/api/ask") > -1) r = {reply: "Apagando en 15 segundos.", ok: true};
    x.responseText = JSON.stringify(r); x.onreadystatechange(); }, 5); }; };
setTimeout(function () { snap("start"); ST.voice.listening = true; }, 2500);
setTimeout(function () { snap("listening"); ST.voice.listening = false; ST.voice.event = {id: 4, heard: "apaga el pc", reply: "¿Apago el PC? Tendrás 15 segundos para cancelarlo.", confirm: "tok123"}; }, 5000);
setTimeout(function () { snap("event"); document.querySelector("#ailog .yes").click(); }, 7500);
setTimeout(function () { ST.voice.listening = true; }, 8000);
setTimeout(function () { ST.voice.listening = false; }, 10000);
setTimeout(function () { snap("idle"); document.getElementById("aiwake").click(); }, 12500);
setTimeout(function () { snap("off"); OUT.posts = POSTS; var p = document.createElement("pre"); p.id = "RESULT"; p.textContent = JSON.stringify(OUT); document.body.appendChild(p); }, 14000);
</script>''' % (json.dumps(ST), json.dumps(AC))
h = open(ROOT + r"\sereno\panel\web\index.html", encoding="utf-8").read()
h = h.replace('<script>\n(function', mock + '\n<script>\n(function', 1)
open("shots/voice.html", "w", encoding="utf-8").write(h)
