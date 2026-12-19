import json, sys, time
sys.path.insert(0, sys.argv[1])
from sereno import config
from sereno.servicios import juegos
from sereno.windows import audio as win_audio
acts = [{k: a.get(k) for k in ('id','page','label','icon','confirm','type','value')} for a in config.DEFAULT_ACTIONS]
now = int(time.time() * 1000)
state = {'host':'DESKTOP-K5ONH2F','time':0,'cpu':23.5,'ram_used':13.2*2**30,'ram_total':32*2**30,'disk_used':610*2**30,'disk_total':953*2**30,
 'net_down':2.4*2**20,'net_up':180*2**10,'uptime':93780,'volume':62,'muted':False,'mic_muted':True,
 'gpu': 41.0, 'vram_used': 3.3*2**30, 'vram_total': 12*2**30, 'cpu_temp': 54, 'gpu_temp': 61,
 'reminders': [{'id': 1, 'text': 'pizza', 'due': now + 9*60000}], 'alerts': [],
 'playing':{'source':'Spotify','title':'SPICY','artist':'Fronti, Brytiago, Myke Towers','album':'','status':'Playing','position':40,'duration':191.6,'updated':0,'cover':'123'}}
audio = {'devices': win_audio.output_devices(), 'apps': win_audio.audio_apps()}
games = juegos.steam_games()
gl = [{'appid': g['appid'], 'name': g['name'], 'cover': bool(g['cover'])} for g in games]
gc = {g['appid']: 'file:///' + __import__('urllib.parse').parse.quote(g['cover'].replace(chr(92), '/'), safe=':/') for g in games if g['cover']}
mock = '''<script>
var TAB = location.hash.slice(1) || "musica"; try { localStorage.setItem("tab", TAB === "ai" ? "musica" : TAB); } catch (e) {}
var ST = %s, AC = %s, AU = %s, GL = %s, GC = %s, N = 0;
window.XMLHttpRequest = function () { var x = this; x.open = function (m, u) { x.u = u; }; x.setRequestHeader = function () {};
  x.send = function () { setTimeout(function () { x.readyState = 4; x.status = 200; ST.time = Date.now(); N++;
    ST.cpu = 18 + 30 * Math.abs(Math.sin(N / 5)) + 10 * Math.random(); ST.gpu = 30 + 20 * Math.abs(Math.sin(N / 9)); ST.net_down = 1.5e6 * Math.abs(Math.sin(N / 7)) + 2e5 * Math.random(); ST.net_up = 2e5 * Math.random();
    ST.playing.updated = Date.now() - 1000;
    var u = x.u, r = {ok: true};
    if (u.indexOf("actions") > -1) r = AC; else if (u.indexOf("state") > -1) r = ST; else if (u.indexOf("/api/audio") > -1) r = AU;
    else if (u.indexOf("/api/games") > -1) r = GL; else if (u.indexOf("/api/ask") > -1) r = {reply: "Procesador al 23%%, memoria al 41%%, gráfica al 38%%. Temperaturas: procesador a 54 grados, gráfica a 61 grados. Todo tranquilo.", ok: true};
    x.responseText = JSON.stringify(r); x.onreadystatechange(); }, 5); }; };
if (TAB === "ai") setTimeout(function () { document.getElementById("aibtn").click(); document.getElementById("chips").firstChild.click(); }, 400);
</script>''' % (json.dumps(state), json.dumps(acts, ensure_ascii=False), json.dumps(audio, ensure_ascii=False), json.dumps(gl, ensure_ascii=False), json.dumps(gc))
h = open(sys.argv[1] + '/sereno/panel/web/index.html', encoding='utf-8').read()
h = h.replace('<script>\n(function', mock + '\n<script>\n(function', 1).replace('/api/cover?v=', 'cover-test.jpg?v=')
h = h.replace('"url(/api/steamcover?id=" + g.appid + ")"', '"url(" + GC[g.appid] + ")"')
open(sys.argv[2], 'w', encoding='utf-8').write(h)
