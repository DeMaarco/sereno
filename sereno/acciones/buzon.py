"""The Gmail mailbox as the assistant uses it: credentials, the local model that reads it and what to say."""
import datetime
import os

from sereno import app, rutas
from sereno.asistente import cerebro
from sereno.servicios import correo


def mail_credentials():
    return correo.load_credentials(os.path.join(rutas.DATOS, "correo.json"))


def mail_llm():
    """The local model reading mail; None during a game, which would reload it into the VRAM the game needs."""
    if app.GAME.on:
        return None

    def ask(system, schema, prompt):
        return cerebro.llm_json(app.BRAIN.llm, app.BRAIN.local_model,
                                [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                                schema, 0, 250, 20)[0]
    return ask


def mail_fetcher(creds):
    return lambda days: correo.fetch(creds[0], creds[1], days, limit=min(300, 25 * days))


def mail_refresh():
    """Fetches now; the important mail not seen before, or None when Gmail is not configured."""
    creds = mail_credentials()
    if not creds:
        return None
    with app.MAIL.busy:
        return app.MAIL.refresh(mail_fetcher(creds), mail_llm(), creds[0])


def mail_ready(wait=8):
    """Brings the cached mail up to date (waiting at most `wait` seconds) and says what is wrong when it cannot."""
    creds = mail_credentials()
    if not creds:
        return correo.NOT_CONFIGURED
    app.MAIL.ensure(mail_fetcher(creds), mail_llm(), creds[0], wait=wait)
    if app.MAIL.error:
        app.VOICE._log("correo: " + app.MAIL.error)
        return correo.ERRORS.get(app.MAIL.error, correo.ERRORS["imap"])
    if not app.MAIL.at:
        return correo.ERRORS["lento"]
    return None


def mail_say(do):
    problem = mail_ready()
    if problem:
        return problem
    now = datetime.datetime.now()
    if do == "applications":
        return correo.applications_summary(app.MAIL.apps, now)
    with app.MAIL.lock:
        items = list(app.MAIL.items)
    return correo.spoken_summary(items, app.MAIL.analyses_for(items), now)


def mail_note():
    """One line of mail for the morning briefing; empty when there is nothing to say or Gmail does not answer."""
    if mail_ready():
        return ""
    now = datetime.datetime.now()
    with app.MAIL.lock:
        items = list(app.MAIL.items)
    return correo.briefing_line(items, app.MAIL.analyses_for(items), app.MAIL.apps, now)
