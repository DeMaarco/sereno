"""What Sereno tells or notes down: the time and date, the weather, the morning briefing, reminders, the calendar,
Windows notifications and mail."""
import datetime
import time

from sereno import app, rutas
from sereno.acciones import action, buzon
from sereno.asistente import reglas
from sereno.servicios import agenda, calendario, tiempo
from sereno.windows import notificaciones


MONTH_NAMES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
               "noviembre", "diciembre"]


@action("time")
def say_time(intent):
    return "Son las %s." % time.strftime("%H:%M")


@action("date")
def say_date(intent):
    t = time.localtime()
    return "Hoy es %s, %d de %s." % (agenda.DAY_NAMES[t.tm_wday], t.tm_mday, MONTH_NAMES[t.tm_mon - 1])


@action("weather")
def weather(intent):
    return tiempo.forecast(intent.get("city") or app.CONFIG.get("ciudad"), intent.get("day", "hoy"))


@action("briefing")
def briefing(intent):
    return agenda.briefing(app.CONFIG.get("agenda_dir", agenda.WIDGET), app.CONFIG.get("daily_log", agenda.DAILY_LOG),
                           rutas.DATA, mail_note=buzon.mail_note())


@action("remind")
def remind(intent):
    app.REMINDERS.add(intent["seconds"], intent["text"])
    if intent["seconds"] >= 3600:
        at = time.strftime("%H:%M", time.localtime(time.time() + intent["seconds"]))
        return "Vale, te aviso a las %s: %s." % (at, intent["text"])
    return "Vale, te aviso en %s: %s." % (reglas.human_time(intent["seconds"]), intent["text"])


@action("cancel_reminders")
def cancel_reminders(intent):
    return "Recordatorios borrados." if app.REMINDERS.cancel_all() else "No tenías recordatorios."


@action("reminders")
def list_reminders(intent):
    pending = app.REMINDERS.snapshot()["reminders"]
    if not pending:
        return "No tienes recordatorios pendientes."
    return " ".join("%s a las %s." % (r["text"], time.strftime("%H:%M", time.localtime(r["due"] / 1000)))
                    for r in pending)


def target_calendar():
    """Where a new event goes: "calendario_destino" in the config ("google" or "icloud"); without it, Google when it
    is linked, else iCloud."""
    chosen = app.CONFIG.get("calendario_destino")
    if chosen == "google" or (chosen != "icloud" and app.GOOGLE_CALENDAR.linked()):
        return app.GOOGLE_CALENDAR
    return app.CALENDAR


@action("event", confirm=True)
def add_event(intent):
    try:
        target_calendar().create(intent["title"], datetime.date.fromisoformat(intent["date"]),
                            datetime.time.fromisoformat(intent["time"]) if intent.get("time") else None)
        return "Apuntado en tu calendario."
    except calendario.CalendarError as exc:
        return str(exc)


@action("notifications")
def notifications(intent):
    return notificaciones.spoken_summary(notificaciones.read())


@action("mail", "applications")
def mail(intent):
    return buzon.mail_say(intent["do"])
