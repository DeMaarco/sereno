"""What Sereno tells or notes down: the time and date, the weather, the morning briefing, reminders, the calendar,
Windows notifications and mail."""
import datetime
import time

from sereno import app, rutas
from sereno.acciones import accion, buzon
from sereno.asistente import reglas
from sereno.servicios import agenda, calendario, tiempo
from sereno.windows import notificaciones


MONTH_NAMES = ["enero", "febrero", "marzo", "abril", "mayo", "junio", "julio", "agosto", "septiembre", "octubre",
               "noviembre", "diciembre"]


@accion("time")
def hora(intent):
    return "Son las %s." % time.strftime("%H:%M")


@accion("date")
def fecha(intent):
    t = time.localtime()
    return "Hoy es %s, %d de %s." % (agenda.DAY_NAMES[t.tm_wday], t.tm_mday, MONTH_NAMES[t.tm_mon - 1])


@accion("weather")
def el_tiempo(intent):
    return tiempo.forecast(intent.get("city") or app.CONFIG.get("ciudad"), intent.get("day", "hoy"))


@accion("briefing")
def buenos_dias(intent):
    return agenda.briefing(app.CONFIG.get("agenda_dir", agenda.WIDGET), app.CONFIG.get("daily_log", agenda.DAILY_LOG),
                           rutas.DATOS, mail_note=buzon.mail_note())


@accion("remind")
def recordatorio(intent):
    app.REMINDERS.add(intent["seconds"], intent["text"])
    if intent["seconds"] >= 3600:
        at = time.strftime("%H:%M", time.localtime(time.time() + intent["seconds"]))
        return "Vale, te aviso a las %s: %s." % (at, intent["text"])
    return "Vale, te aviso en %s: %s." % (reglas.human_time(intent["seconds"]), intent["text"])


@accion("cancel_reminders")
def borrar_recordatorios(intent):
    return "Recordatorios borrados." if app.REMINDERS.cancel_all() else "No tenías recordatorios."


@accion("reminders")
def recordatorios(intent):
    pending = app.REMINDERS.snapshot()["reminders"]
    if not pending:
        return "No tienes recordatorios pendientes."
    return " ".join("%s a las %s." % (r["text"], time.strftime("%H:%M", time.localtime(r["due"] / 1000)))
                    for r in pending)


@accion("event", confirmar=True)
def apuntar(intent):
    try:
        app.CALENDAR.create(intent["title"], datetime.date.fromisoformat(intent["date"]),
                            datetime.time.fromisoformat(intent["time"]) if intent.get("time") else None)
        return "Apuntado en tu calendario."
    except calendario.CalendarError as exc:
        return str(exc)


@accion("notifications")
def avisos(intent):
    return notificaciones.spoken_summary(notificaciones.read())


@accion("mail", "applications")
def correo(intent):
    return buzon.mail_say(intent["do"])
