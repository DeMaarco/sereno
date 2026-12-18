import os
import sys
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import cerebro  # noqa: E402
import pantalla  # noqa: E402
import server  # noqa: E402


def el(role, name, **kw):
    return dict({"role": role, "name": name}, **kw)


class FakeWindow:
    """A window whose controls change as steps run: on_act(step, element, window) may edit self.elements."""

    def __init__(self, elements, on_act=None, fail=None):
        self.elements, self.on_act, self.fail, self.done = elements, on_act, fail or {}, []

    def read(self):
        return "Ventana", [dict(e) for e in self.elements]

    def act(self, element, step):
        name = element and element["name"]
        if name in self.fail:
            raise self.fail[name]
        self.done.append((step["accion"], name, step.get("texto")))
        if self.on_act:
            self.on_act(step, element, self)


def planner(*plans):
    """decide() that answers with each plan in turn and records what it was shown."""
    seen, queue = [], list(plans)

    def decide(system, schema, prompt):
        seen.append((schema, prompt))
        return queue.pop(0)
    decide.seen = seen
    return decide


def plan(*steps, frase=""):
    return {"falta": "", "pasos": [{"accion": a, "control": c, "texto": t} for a, c, t in steps], "frase": frase}


class RunTest(unittest.TestCase):
    def test_runs_the_steps_in_order_then_says_the_final_sentence(self):
        win = FakeWindow([el("botón", "Siete"), el("botón", "Multiplicar por"), el("botón", "Ocho"),
                          el("botón", "Es igual a"), el("texto", "La pantalla muestra 0")])
        decide = planner(plan(("pulsar", "Siete", None), ("pulsar", "Multiplicar por", None),
                              ("pulsar", "Ocho", None), ("pulsar", "Es igual a", None)),
                         plan(frase="Da 56."))
        self.assertEqual(pantalla.run("7 por 8", decide, win), {"say": "Da 56."})
        self.assertEqual([d[1] for d in win.done], ["Siete", "Multiplicar por", "Ocho", "Es igual a"])
        self.assertIn("pulsar botón «Es igual a»", decide.seen[1][1])

    def test_controls_are_offered_by_name_and_repeated_names_get_numbered(self):
        win = FakeWindow([el("botón", "Cerrar"), el("botón", "Cerrar"), el("campo", "", value="hola")])
        decide = planner(plan(frase="Nada que hacer."))
        pantalla.run("nada", decide, win)
        schema, prompt = decide.seen[0]
        names = schema["properties"]["pasos"]["items"]["properties"]["control"]["anyOf"][0]["enum"]
        self.assertEqual(names, ["Cerrar", "Cerrar (2)", "campo sin nombre"])
        self.assertIn("campo «campo sin nombre» = «hola»", prompt)

    def test_password_fields_show_no_value_and_are_never_typed_into(self):
        win = FakeWindow([el("campo", "Contraseña", password=True, value="secreto"), el("botón", "Entrar")])
        decide = planner(plan(("escribir", "Contraseña", "1234")), plan(frase="No puedo."))
        self.assertEqual(pantalla.run("entra", decide, win)["say"], "No puedo.")
        self.assertEqual(win.done, [])
        self.assertNotIn("secreto", decide.seen[0][1])
        self.assertIn("no escribo en campos de contraseña", decide.seen[1][1])

    def test_typing_only_goes_into_fields(self):
        win = FakeWindow([el("botón", "Ocho")])
        decide = planner(plan(("escribir", "Ocho", "8")), plan(frase="Hecho."))
        pantalla.run("pon 8", decide, win)
        self.assertEqual(win.done, [])
        self.assertIn("solo se escribe en un campo", decide.seen[1][1])

    def test_search_boxes_that_are_comboboxes_take_text(self):
        # YouTube's search box reads as a combobox in Chromium; refusing it left the agent unable to search.
        win = FakeWindow([el("desplegable", "Buscar", value="")])
        decide = planner(plan(("escribir", "Buscar", "rxii"), ("tecla", None, "enter")), plan(frase="Buscado."))
        self.assertEqual(pantalla.run("busca rxii", decide, win)["say"], "Buscado.")
        self.assertEqual(win.done, [("escribir", "Buscar", "rxii"), ("tecla", None, "enter")])
        self.assertIn("desplegable «Buscar» = «»", decide.seen[0][1])

    def test_documents_take_text_but_their_content_is_not_shown(self):
        # Notepad's text area is a document: it was left out, so the agent could not write a note at all.
        win = FakeWindow([el("documento", "Editor de texto", value="línea privada")])
        decide = planner(plan(("escribir", "Editor de texto", "leche, pan")), plan(frase="Escrito."))
        self.assertEqual(pantalla.run("apunta leche y pan", decide, win)["say"], "Escrito.")
        self.assertEqual(win.done, [("escribir", "Editor de texto", "leche, pan")])
        self.assertIn("documento «Editor de texto»", decide.seen[0][1])
        self.assertNotIn("línea privada", decide.seen[0][1])

    def test_scrolls_and_safe_shortcuts_run_but_unknown_keys_do_not(self):
        # Without them it could not reach Windows' version (below the fold in Settings) nor open a browser tab.
        win = FakeWindow([el("botón", "Algo")])
        decide = planner(plan(("desplazar", None, "abajo"), ("tecla", None, "nueva pestaña"), ("tecla", None, "ctrl+w")),
                         plan(frase="Hecho."))
        pantalla.run("x", decide, win)
        self.assertEqual(win.done, [("desplazar", None, "abajo"), ("tecla", None, "nueva pestaña")])
        self.assertIn("esa tecla no la conozco", decide.seen[1][1])

    def test_a_step_that_cannot_be_undone_waits_for_a_yes_and_carries_on_after_it(self):
        sent = []
        win = FakeWindow([el("campo", "Escribe un mensaje"), el("botón", "Enviar")],
                         on_act=lambda s, e, w: sent.append(1) if e and e["name"] == "Enviar" else None)
        decide = planner(plan(("escribir", "Escribe un mensaje", "llego tarde"), ("pulsar", "Enviar", None)))
        out = pantalla.run("dile que llego tarde", decide, win)
        self.assertEqual(out["say"], "Voy a pulsar «Enviar». ¿Lo hago?")
        self.assertEqual(sent, [])
        self.assertEqual(win.done, [("escribir", "Escribe un mensaje", "llego tarde")])

        decide = planner(plan(frase="Enviado."))
        again = pantalla.run("dile que llego tarde", decide, win, history=out["pending"]["history"],
                             approved=out["pending"]["step"])
        self.assertEqual(again, {"say": "Enviado."})
        self.assertEqual(sent, [1])
        self.assertIn("pulsar botón «Enviar»", decide.seen[0][1])

    def test_greeting_or_calling_someone_asks_first(self):
        for name in ("👋 Saluda", "Iniciar llamada de voz", "Invitar amigos"):
            out = pantalla.run("x", planner(plan(("pulsar", name, None))), FakeWindow([el("botón", name)]))
            self.assertIn("¿Lo hago?", out["say"], name)

    def test_an_approved_step_whose_control_is_gone_is_not_run(self):
        win = FakeWindow([el("botón", "Otra cosa")])
        out = pantalla.run("x", planner(), win, approved={"accion": "pulsar", "control": "Enviar", "texto": None})
        self.assertEqual(out, {"say": "«Enviar» ya no está en la pantalla."})
        self.assertEqual(win.done, [])

    def test_enter_after_a_search_box_runs_but_after_a_message_box_asks(self):
        search = FakeWindow([el("campo", "Buscar en Spotify")])
        decide = planner(plan(("escribir", "Buscar en Spotify", "Quevedo"), ("tecla", None, "enter")),
                         plan(frase="Buscado."))
        self.assertEqual(pantalla.run("busca Quevedo", decide, search)["say"], "Buscado.")
        self.assertEqual(search.done[-1], ("tecla", None, "enter"))

        chat = FakeWindow([el("campo", "Mensaje para #general")])
        decide = planner(plan(("escribir", "Mensaje para #general", "hola"), ("tecla", None, "enter")))
        out = pantalla.run("saluda", decide, chat)
        self.assertIn("Intro", out["say"])
        self.assertEqual(out["pending"]["step"], {"accion": "tecla", "control": None, "texto": "enter"})

    def test_a_step_that_changed_nothing_is_reported_to_the_model(self):
        # In Discord it pressed «Volver» three times without noticing the window stayed the same.
        win = FakeWindow([el("botón", "Volver"), el("texto", "Mensajes directos")])
        decide = planner(plan(("pulsar", "Volver", None)), plan(frase="No he podido."))
        pantalla.run("vuelve a amigos", decide, win)
        self.assertIn("pulsar botón «Volver» (la ventana no cambió)", decide.seen[1][1])

    def test_a_control_that_changed_or_cannot_be_pressed_is_reported_to_the_model(self):
        win = FakeWindow([el("botón", "Aleatorio"), el("texto", "Lista")],
                         fail={"Aleatorio": pantalla.Stale(), "Lista": RuntimeError("ese control no se deja pulsar")})
        decide = planner(plan(("pulsar", "Aleatorio", None), ("pulsar", "Lista", None)),
                         plan(("pulsar", "Lista", None)), plan(frase="No he podido."))
        self.assertEqual(pantalla.run("aleatorio", decide, win)["say"], "No he podido.")
        self.assertIn("la ventana cambió antes de tocarlo", decide.seen[1][1])
        self.assertIn("ese control no se deja pulsar", decide.seen[2][1])

    def test_stops_when_it_keeps_repeating_the_same_step(self):
        win = FakeWindow([el("elemento", "Bluetooth y dispositivos")])
        decide = planner(*[plan(("pulsar", "Bluetooth y dispositivos", None))] * 5)
        out = pantalla.run("ve a bluetooth", decide, win)
        self.assertIn("atascado", out["say"])
        self.assertEqual(len(win.done), 3)

    def test_an_empty_window_is_said_plainly(self):
        out = pantalla.run("x", planner(), FakeWindow([]))
        self.assertIn("No veo ningún control", out["say"])

    def test_selected_and_toggled_controls_show_their_state(self):
        decide = planner(plan(frase="Ya está."))
        pantalla.run("x", decide, FakeWindow([el("elemento", "Sonido", state="seleccionado"),
                                              el("casilla", "Aleatorio", state="activado")]))
        self.assertIn("elemento «Sonido» (seleccionado)", decide.seen[0][1])
        self.assertIn("casilla «Aleatorio» (activado)", decide.seen[0][1])


class FindWindowTest(unittest.TestCase):
    def test_store_apps_use_their_frame_window(self):
        windows = [(1, "Configuración", "ApplicationFrameHost"), (2, "Configuración", "SystemSettings")]
        with mock.patch("ventanas.list_windows", return_value=windows):
            self.assertEqual(pantalla.find_window("configuración"), 1)
            self.assertIsNone(pantalla.find_window("spotify"))


class BrainTest(unittest.TestCase):
    def test_tool_maps_to_a_screen_intent(self):
        self.assertEqual(cerebro.to_intent("en_pantalla", {"texto": "activa el aleatorio", "nombre": "Spotify"}, {}),
                         {"do": "screen", "goal": "activa el aleatorio", "name": "Spotify"})
        with self.assertRaises(ValueError):
            cerebro.to_intent("en_pantalla", {"texto": None, "nombre": None}, {})

    def test_local_schema_has_the_tool_with_its_fields(self):
        variants = cerebro.build_schema_local({"devices": [], "apps": [], "games": [], "actions": []})
        variants = variants["properties"]["acciones"]["items"]["anyOf"]
        tool = next(v for v in variants if v["properties"]["herramienta"]["enum"] == ["en_pantalla"])
        self.assertEqual(set(tool["properties"]), {"herramienta", "texto", "nombre"})

    def test_a_question_from_the_screen_agent_keeps_its_confirmation_token(self):
        b = cerebro.Brain("m", lambda i: {"reply": "Voy a pulsar «Enviar». ¿Lo hago?", "confirm": "tok"},
                          lambda i: None, lambda: "", lambda *_: None, ".")
        b._think = lambda ctx, p: ({"structured_output": {"acciones": [{"herramienta": "en_pantalla",
                                                                        "texto": "envíalo", "nombre": None}],
                                                          "respuesta": ""}}, "claude")
        out = b.ask("envíalo", {}, "lunes")
        self.assertEqual(out["reply"], "Voy a pulsar «Enviar». ¿Lo hago?")
        self.assertEqual(out["confirm"], "tok")


class ServerTest(unittest.TestCase):
    def tearDown(self):
        server.PENDING.update(token=None, intent=None)

    def test_a_risky_step_is_parked_and_the_yes_carries_on(self):
        step = {"accion": "pulsar", "control": "Enviar", "texto": None}
        runs = []

        def run(goal, decide, backend, history=None, approved=None):
            runs.append((goal, history, approved))
            return {"say": "Enviado."} if approved else {"say": "¿Lo envío?", "pending": {"step": step,
                                                                                      "history": ["h"]}}
        with mock.patch.object(pantalla, "find_window", return_value=42), \
                mock.patch.object(pantalla, "UIABackend"), mock.patch.object(pantalla, "run", run), \
                mock.patch.object(pantalla.user32, "IsWindow", return_value=True):
            out = server.execute({"do": "screen", "goal": "envíalo", "name": None})
            self.assertEqual(out["reply"], "¿Lo envío?")
            self.assertEqual(out["confirm"], server.PENDING["token"])
            self.assertEqual(server.PENDING["intent"]["hwnd"], 42)
            self.assertGreater(server.PENDING["until"], time.time())
            self.assertEqual(server.confirm_pending(), "Enviado.")
        self.assertEqual(runs[1], ("envíalo", ["h"], step))

    def test_no_window_is_said_plainly(self):
        with mock.patch.object(pantalla, "find_window", return_value=None):
            self.assertEqual(server.execute({"do": "screen", "goal": "x", "name": "Spotify"})["reply"],
                             "No veo ninguna ventana de Spotify abierta.")
            self.assertEqual(server.execute({"do": "screen", "goal": "x", "name": None})["reply"],
                             "Dime en qué programa lo hago.")


if __name__ == "__main__":
    unittest.main()
