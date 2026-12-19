import json
import os
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from sereno.servicios import recordatorios  # noqa: E402


class RemindersTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.tmp.name, "recordatorios.json")

    def tearDown(self):
        self.tmp.cleanup()

    def test_pending_reminders_survive_a_restart(self):
        recordatorios.Reminders(path=self.path).add(3600, "gimnasio")
        again = recordatorios.Reminders(path=self.path)
        self.assertEqual([r["text"] for r in again.snapshot()["reminders"]], ["gimnasio"])

    def test_one_missed_while_off_still_rings_and_an_old_one_is_dropped(self):
        now = time.time() * 1000
        with open(self.path, "w", encoding="utf-8") as f:
            json.dump([{"id": 1, "text": "llamar", "due": int(now - 300000)},
                       {"id": 2, "text": "viejo", "due": int(now - 2 * 86400000)}], f)
        rang, done = [], threading.Event()
        recordatorios.Reminders(on_fire=lambda item: (rang.append(item["text"]), done.set()), path=self.path,
                                missed_delay=0)
        self.assertTrue(done.wait(3))
        self.assertEqual(rang, ["llamar"])

    def test_cancel_all_is_saved(self):
        r = recordatorios.Reminders(path=self.path)
        r.add(3600, "x")
        r.cancel_all()
        self.assertEqual(recordatorios.Reminders(path=self.path).snapshot()["reminders"], [])


if __name__ == "__main__":
    unittest.main()
