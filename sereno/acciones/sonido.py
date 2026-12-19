"""Volume, mute, microphone, output device and each app's volume."""
from sereno import app
from sereno.acciones import action
from sereno.windows import audio


@action("volume")
def volume(intent):
    current = app.STATS.audio.get("volume") or 0
    level = intent["level"] if "level" in intent else current + intent["delta"]
    audio.set_volume(level)
    app.STATS.refresh_audio()
    wanted, now = max(0, min(100, round(level))), app.STATS.audio.get("volume")
    if now is not None and abs(round(now) - wanted) > 2:
        # Read back: "Volumen al 20%" was said whether or not Windows took it.
        return "He intentado ponerlo al %d%%, pero sigue al %d%%." % (wanted, round(now))
    if "level" not in intent:
        return "Volumen al %d%%." % wanted
    return None


@action("mute")
def mute(intent):
    audio.set_mute(audio.RENDER, intent["on"])
    app.STATS.refresh_audio()


@action("mic")
def mic(intent):
    if intent.get("toggle"):
        audio.toggle_mute(audio.CAPTURE)
        app.STATS.refresh_audio()
        return "Micrófono silenciado." if app.STATS.audio.get("mic_muted") else "Micrófono activado."
    audio.set_mute(audio.CAPTURE, intent["on"])
    app.STATS.refresh_audio()
    return None


@action("device")
def output_device(intent):
    audio.set_output_device(intent["id"])
    app.STATS.refresh_audio()


@action("app")
def app_volume(intent):
    audio.set_app_volume(intent["app"], level=intent.get("level"), mute=intent.get("mute"), delta=intent.get("delta"))
