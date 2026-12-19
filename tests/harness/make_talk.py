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
    else if (u.indexOf("/api/talk") > -1) { var on = b === "on=1"; ST.voice.conv = on; ST.voice.listening = on; r = {voice: ST.voice}; }
    else if (u.indexOf("/api/voice") > -1) { ST.voice.on = false; ST.voice.status = "apagado"; r = {voice: ST.voice}; }
    else if (u.indexOf("/api/ask") > -1) r = {reply: "Apagando en 15 segundos.", ok: true};
    x.responseText = JSON.stringify(r); x.onreadystatechange(); }, 5); }; };
var PLAYED = [];
window.Audio = function () { var a = this; a.play = function () { PLAYED.push(a.src.slice(0, 20)); }; a.pause = function () {}; };
setTimeout(function () { snap("start"); document.getElementById("aibtn").click(); }, 2500);
setTimeout(function () { snap("pressed"); ST.voice.listening = false; ST.voice.thinking = true; }, 4000);
setTimeout(function () { snap("thinking"); ST.voice.thinking = false; ST.voice.event = {id: 4, heard: "qué hora es", reply: "Son las tres.", audio: 7, dur: 1.2}; }, 6000);
setTimeout(function () { snap("reply"); ST.voice.listening = true; }, 8000);
setTimeout(function () { snap("followup"); document.getElementById("aibtn").click(); }, 10000);
setTimeout(function () { snap("stopped"); OUT.posts = POSTS; OUT.played = PLAYED; var p = document.createElement("pre"); p.id = "RESULT"; p.textContent = JSON.stringify(OUT); document.body.appendChild(p); }, 12000);
</script>''' % (json.dumps(ST), json.dumps(AC))
h = open(ROOT + r"\sereno\panel\web\index.html", encoding="utf-8").read()
h = h.replace('<script>\n(function', mock + '\n<script>\n(function', 1)
open("shots/talk.html", "w", encoding="utf-8").write(h)
