import json
import os
import threading
import time


# An alarm missed while the PC was off still rings at start-up if it is this recent; older ones are dropped.
MISSED_MS = 12 * 3600 * 1000
CHUNK = 7 * 24 * 3600  # longest single wait, well under threading.TIMEOUT_MAX


class Reminders:
    def __init__(self, on_fire=None, path=None, missed_delay=10):
        self.on_fire, self.path = on_fire, path
        self.lock, self.save_lock = threading.Lock(), threading.Lock()
        self.pending = []
        self.fired = []
        self.next_id = int(time.time())
        now = time.time() * 1000
        for item in self._load():
            left = (item["due"] - now) / 1000
            if left > 0:
                self._schedule(item, left)
            elif now - item["due"] < MISSED_MS:
                # A short delay so the voice is up before it speaks.
                self._schedule(item, missed_delay)
        self._save()

    def _load(self):
        if not self.path or not os.path.exists(self.path):
            return []
        try:
            with open(self.path, encoding="utf-8") as f:
                return [r for r in json.load(f) if isinstance(r, dict) and "due" in r and "text" in r]
        except (OSError, ValueError):
            return []

    def _save(self):
        if not self.path:
            return
        # One writer at a time: a timer firing during start-up would otherwise race for the same temp file.
        with self.save_lock:
            with self.lock:
                data = [dict(r) for r in self.pending]
            tmp = self.path + ".tmp"
            # data/ is git-ignored, so a fresh clone that skipped instalar.bat does not have it yet.
            os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, ensure_ascii=False)
            os.replace(tmp, self.path)

    def _schedule(self, item, seconds):
        with self.lock:
            self.pending.append(item)
        self._arm(item, seconds)

    def _arm(self, item, seconds):
        # threading.Timer cannot wait longer than threading.TIMEOUT_MAX (~49.7 days on Windows): the wait failed
        # inside the timer thread and a "recuérdame en dos meses" never rang. Long waits go in hops.
        hop = min(seconds, CHUNK)
        timer = threading.Timer(hop, self._fire if hop >= seconds else self._rearm, args=(item,))
        timer.daemon = True
        timer.start()

    def _rearm(self, item):
        with self.lock:
            if item not in self.pending:
                return  # cancelled meanwhile
        self._arm(item, max(0.0, (item["due"] - time.time() * 1000) / 1000))

    def add(self, seconds, text):
        with self.lock:
            self.next_id += 1
            item = {"id": self.next_id, "text": text, "due": int((time.time() + seconds) * 1000)}
        self._schedule(item, seconds)
        self._save()
        return item

    def _fire(self, item):
        with self.lock:
            if item not in self.pending:
                return
            self.pending.remove(item)
            self.fired = [f for f in self.fired if time.time() * 1000 - f["due"] < 600000] + [item]
        self._save()
        if self.on_fire:
            self.on_fire(item)

    def cancel_all(self):
        with self.lock:
            n = len(self.pending)
            self.pending = []
        self._save()
        return n

    def snapshot(self):
        with self.lock:
            return {"reminders": [dict(r) for r in self.pending], "alerts": [dict(f) for f in self.fired]}
