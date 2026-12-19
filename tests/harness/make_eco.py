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

</script>''' % (json.dumps(ST), json.dumps(AC))
h = open(ROOT + r"\sereno\panel\web\index.html", encoding="utf-8").read()
h = h.replace('<script>\n(function', mock + '\n<script>\n(function', 1)
open("shots/voice.html", "w", encoding="utf-8").write(h)
extra = '''<script>
var LOG = [];
function cnt() { return N; }
[5000, 20000, 60000, 95000, 125000].forEach(function (t) { setTimeout(function () { LOG.push({t: t / 1000, body: document.body.className, polls: N,
  wrap: getComputedStyle(document.getElementById("wrap")).visibility}); }, t); });
setTimeout(function () { ST.voice.listening = true; }, 126000);
setTimeout(function () { LOG.push({t: 129, body: document.body.className, ai: document.getElementById("ai").className, btn: document.getElementById("aibtn").className});
  var p = document.createElement("pre"); p.id = "RESULT"; p.textContent = JSON.stringify(LOG); document.body.appendChild(p); }, 129000);
</script>'''
h = open("shots/voice.html", encoding="utf-8").read().replace("</body>", extra + "</body>")
open("shots/eco.html", "w", encoding="utf-8").write(h)
