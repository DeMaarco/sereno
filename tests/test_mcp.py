import json
import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mcp_sereno  # noqa: E402


class FakePanel:
    def __init__(self, answers=None, down=False):
        self.answers, self.down, self.calls = answers or {}, down, []

    def call(self, path, data=None):
        self.calls.append((path, data))
        if self.down:
            raise mcp_sereno.PanelDown("El panel de Sereno no está en marcha.")
        return self.answers.get(path, {"ok": True})


def rpc(panel, method, params=None, id=1):
    return mcp_sereno.handle({"jsonrpc": "2.0", "id": id, "method": method, "params": params or {}}, panel)


def tool(panel, name, args):
    out = rpc(panel, "tools/call", {"name": name, "arguments": args})["result"]
    return out["content"][0]["text"], out.get("isError", False)


class ProtocolTest(unittest.TestCase):
    def test_initialize_echoes_a_known_version(self):
        out = rpc(FakePanel(), "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}})["result"]
        self.assertEqual(out["protocolVersion"], "2025-06-18")
        self.assertIn("tools", out["capabilities"])
        self.assertEqual(out["serverInfo"]["name"], "sereno")

    def test_unknown_version_gets_ours(self):
        out = rpc(FakePanel(), "initialize", {"protocolVersion": "1999-01-01"})["result"]
        self.assertIn(out["protocolVersion"], mcp_sereno.VERSIONS)

    def test_notifications_get_no_answer(self):
        self.assertIsNone(mcp_sereno.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, FakePanel()))

    def test_unknown_method_and_tool_are_protocol_errors(self):
        # A client of the 2026 spec probes with server/discover and falls back to initialize on any other error.
        self.assertEqual(rpc(FakePanel(), "server/discover")["error"]["code"], -32601)
        self.assertEqual(rpc(FakePanel(), "tools/call", {"name": "nope", "arguments": {}})["error"]["code"], -32602)

    def test_lists_the_three_tools(self):
        names = [t["name"] for t in rpc(FakePanel(), "tools/list")["result"]["tools"]]
        self.assertEqual(names, ["orden", "estado", "decir"])


class ToolsTest(unittest.TestCase):
    def test_order_goes_to_ask(self):
        panel = FakePanel({"/api/ask": {"reply": "Volumen al 30%.", "ok": True}})
        self.assertEqual(tool(panel, "orden", {"texto": "pon el volumen al 30"}), ("Volumen al 30%.", False))
        self.assertEqual(panel.calls, [("/api/ask", {"text": "pon el volumen al 30"})])

    def test_an_order_that_needs_confirming_is_not_done(self):
        panel = FakePanel({"/api/ask": {"reply": "¿Apago el PC?", "confirm": "abc"}})
        text, error = tool(panel, "orden", {"texto": "apaga el pc"})
        self.assertTrue(error)
        self.assertIn("¿Apago el PC?", text)
        self.assertNotIn("abc", text)

    def test_a_failed_order_is_an_error(self):
        panel = FakePanel({"/api/ask": {"reply": "No te he entendido.", "ok": False}})
        self.assertEqual(tool(panel, "orden", {"texto": "zzz"}), ("No te he entendido.", True))

    def test_say(self):
        panel = FakePanel()
        self.assertFalse(tool(panel, "decir", {"texto": "Ha terminado la compilación."})[1])
        self.assertEqual(panel.calls, [("/api/say", {"text": "Ha terminado la compilación."})])

    def test_state_keeps_what_matters(self):
        panel = FakePanel({"/api/state": {"cpu": 12.5, "gpu": 30, "cpu_temp": 55, "volume": 40, "net_down": 1,
                                          "playing": {"title": "Pa ti", "artist": "Estopa", "status": "Playing",
                                                      "thumb": "x" * 9000},
                                          "reminders": [{"text": "pizza", "at": 1}],
                                          "ram_used": 8 * 2 ** 30, "ram_total": 32 * 2 ** 30, "voice": {"on": True}}})
        state = json.loads(tool(panel, "estado", {})[0])
        self.assertEqual(state["cpu"], 12.5)
        self.assertEqual(state["cpu_temp"], 55)
        self.assertEqual(state["playing"], {"title": "Pa ti", "artist": "Estopa", "status": "Playing"})
        self.assertEqual(state["ram_gb"], "8.0/32.0")
        self.assertNotIn("voice", state)
        self.assertNotIn("net_down", state)

    def test_panel_down_is_a_tool_error(self):
        text, error = tool(FakePanel(down=True), "orden", {"texto": "hola"})
        self.assertTrue(error)
        self.assertIn("no está en marcha", text)

    def test_empty_text_is_rejected(self):
        panel = FakePanel()
        self.assertTrue(tool(panel, "decir", {"texto": "  "})[1])
        self.assertEqual(panel.calls, [])


if __name__ == "__main__":
    unittest.main()
