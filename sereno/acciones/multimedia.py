"""Music and video: play/pause, what is playing, Spotify (YouTube when it is not linked) and YouTube videos."""
import os

from sereno import app
from sereno.acciones import action
from sereno.servicios import musica
from sereno.windows import teclado


@action("media")
def play_or_pause(intent):
    status = (app.STATS.playing or {}).get("status")
    if status and (status == "Playing") == intent["play"]:
        return "Ya está sonando." if intent["play"] else "Ya está en pausa."
    teclado.press_keys("media_play_pause")
    return None


@action("playing")
def now_playing(intent):
    p = app.STATS.playing
    if not p:
        return "No suena nada ahora mismo."
    return "Suena %s%s." % (p["title"], " de " + p["artist"] if p.get("artist") else "")


@action("play")
def play(intent):
    return play_music(intent["query"], intent.get("kind", "cancion"))


@action("video")
def video(intent):
    return play_video(intent["query"], intent.get("latest"))


def play_music(query, kind):
    try:
        return app.SPOTIFY.play(query, kind)
    except musica.NotLinked:
        pass
    except OSError as exc:
        app.VOICE._log("spotify: %s" % exc)
    os.startfile(musica.youtube_first(query))
    return "Lo pongo en YouTube."


def play_video(query, latest):
    if latest:
        try:
            found = musica.youtube_latest(query)
        except OSError as exc:
            app.VOICE._log("youtube: %s" % exc)
            found = None
        if found:
            url, channel, title = found
            os.startfile(url)
            return "Pongo el último vídeo de %s: %s." % (channel, title)
    os.startfile(musica.youtube_first(query))
    return "Pongo %s en YouTube." % query
