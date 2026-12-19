"""Gmail for Jarvis: reads the inbox over IMAP (read-only), sorts what matters from the noise, follows job applications
and builds the spoken texts. Nothing here ever marks a message as read, moves it or deletes it.

This package's public face: the rest of Sereno uses correo.X; the pieces live in its modules."""
from sereno.servicios.correo.analisis import Analyses, analyze
from sereno.servicios.correo.bandeja import Mailbox
from sereno.servicios.correo.candidaturas import Applications
from sereno.servicios.correo.clasificacion import annotate, classify
from sereno.servicios.correo.comun import ERRORS, MailError, NOT_CONFIGURED
from sereno.servicios.correo.empresas import application_info, company_of, when
from sereno.servicios.correo.imap import fetch, load_credentials
from sereno.servicios.correo.textos import applications_summary, briefing_line, catch_up, heads_up, spoken_summary


__all__ = [
    "Analyses", "Applications", "ERRORS", "MailError", "Mailbox", "NOT_CONFIGURED", "analyze", "annotate",
    "application_info", "applications_summary", "briefing_line", "catch_up", "classify", "company_of", "fetch",
    "heads_up", "load_credentials", "spoken_summary", "when",
]
