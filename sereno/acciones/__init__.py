"""What Sereno can do: one function per kind of intent, registered under the intent's "do".

An intent is the dict the rules (asistente/reglas.py) or the brain (asistente/cerebro.py) build from an order, such as
{"do": "remind", "seconds": 600, "text": "la pizza"}. ejecutar() runs it and returns the reply:
{"reply": "...", "ok": True, ...}.

A handler is registered with @accion("do", ...) and returns:
- None: the reply is the intent's own "say" (or "Hecho.");
- a str: that is the reply;
- a dict with "reply": the whole result, as is;
- a dict without "reply": "say" is the reply and the other keys go with it (such as "confirm" or "cancel").

`confirmar` says whether the intent waits for the user's yes before it runs (True, or a function of the intent). It is
the one place that decides what cannot be done without asking: acciones/confirmar.py parks those.
"""

_REGISTRO = {}


def accion(*nombres, confirmar=False):
    """Registers the decorated function as the handler of the intents whose "do" is any of `nombres`."""
    def registrar(fn):
        for nombre in nombres:
            if nombre in _REGISTRO:
                raise ValueError("La acción %r ya está registrada" % nombre)
            _REGISTRO[nombre] = (fn, confirmar)
        return fn
    return registrar


def ejecutar(intent):
    """Runs the intent and returns {"reply", "ok", ...}. An unknown "do" only says the intent's "say"."""
    fn, _ = _REGISTRO.get(intent.get("do"), (None, None))
    out = fn(intent) if fn else None
    if isinstance(out, dict) and "reply" in out:
        return out
    extra = dict(out) if isinstance(out, dict) else {}
    say = extra.pop("say", None) if isinstance(out, dict) else out
    if say is None:
        say = intent.get("say")
    return dict({"reply": say or "Hecho.", "ok": True}, **extra)


def pide_confirmacion(intent):
    """True when the intent may only run after the user says yes (shutting down, deleting, writing in the calendar...)."""
    _, confirmar = _REGISTRO.get(intent.get("do"), (None, False))
    return bool(confirmar(intent) if callable(confirmar) else confirmar)


def registradas():
    return set(_REGISTRO)


# The handlers register themselves when imported. Last, so @accion exists when they import this package.
from sereno.acciones import en_pantalla, info, multimedia, sistema, sonido, web  # noqa: E402,F401
