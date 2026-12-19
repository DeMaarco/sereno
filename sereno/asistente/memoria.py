"""Jarvis's long-term memory: facts the user asked it to remember, kept in SQLite on this PC.

Only the few memories relevant to the current order travel to the model, never the whole store. Forgetting is a soft
delete so a misheard "olvida" can be undone from the database."""
import os
import re
import sqlite3
import threading
import time
import unicodedata


KINDS = ("identidad", "preferencia", "hecho", "proyecto", "procedimiento")
# Always sent: who the user is and how they like things, capped so the prompt stays small.
ALWAYS_KINDS = ("identidad", "preferencia")
STOP = set("""a al algo con como de del el ella ellos en es esa ese eso esta este esto ha la las le lo los me mi mis
muy no nos o para pero por que se si sin su sus te tu tus un una uno y ya yo""".split())


def _words(text):
    text = unicodedata.normalize("NFKD", (text or "").lower())
    text = "".join(c for c in text if not unicodedata.combining(c))
    return [w for w in re.findall(r"[a-z0-9ñ]+", text) if len(w) > 2 and w not in STOP]


class Memory:
    def __init__(self, path):
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        with self.lock, self.db:
            self.db.executescript("""
                CREATE TABLE IF NOT EXISTS memories (
                    id INTEGER PRIMARY KEY, kind TEXT NOT NULL, text TEXT NOT NULL, project TEXT,
                    created REAL NOT NULL, updated REAL NOT NULL, uses INTEGER NOT NULL DEFAULT 0, deleted REAL);
                CREATE VIRTUAL TABLE IF NOT EXISTS memories_fts USING fts5(
                    text, content='memories', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
                CREATE TRIGGER IF NOT EXISTS memories_ai AFTER INSERT ON memories BEGIN
                    INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text); END;
                CREATE TRIGGER IF NOT EXISTS memories_au AFTER UPDATE OF text ON memories BEGIN
                    INSERT INTO memories_fts(memories_fts, rowid, text) VALUES ('delete', old.id, old.text);
                    INSERT INTO memories_fts(rowid, text) VALUES (new.id, new.text); END;
            """)

    def _match(self, text, limit, kinds=None):
        words = _words(text)
        if not words:
            return []
        query = " OR ".join('"%s"' % w for w in words)
        sql = ("SELECT m.id, m.kind, m.text FROM memories_fts f JOIN memories m ON m.id = f.rowid "
               "WHERE memories_fts MATCH ? AND m.deleted IS NULL")
        args = [query]
        if kinds:
            sql += " AND m.kind IN (%s)" % ",".join("?" * len(kinds))
            args += list(kinds)
        sql += " ORDER BY bm25(memories_fts) LIMIT ?"
        return self.db.execute(sql, args + [limit]).fetchall()

    def save(self, text, kind="hecho", project=None):
        text = re.sub(r"\s+", " ", (text or "").strip())
        if len(text) < 3:
            raise ValueError("No me has dicho qué recordar.")
        kind = kind if kind in KINDS else "hecho"
        now = time.time()
        new = set(_words(text))
        with self.lock, self.db:
            for mid, _, old in self._match(text, 3):
                same = set(_words(old))
                # Near-identical wording is the same memory said again: refresh it instead of piling up copies.
                if new and len(new & same) / len(new | same) >= 0.8:
                    self.db.execute("UPDATE memories SET text=?, kind=?, updated=? WHERE id=?", (text, kind, now, mid))
                    return mid, False
            cur = self.db.execute("INSERT INTO memories(kind, text, project, created, updated) VALUES (?,?,?,?,?)",
                                  (kind, text, project, now, now))
            return cur.lastrowid, True

    def forget(self, text):
        """Soft-deletes the memory that best matches the text; returns its text or None. The match must share most
        of the words asked about: any single shared word used to do, so "olvida que me gusta el fútbol" deleted
        "le gusta el café solo"."""
        asked = set(_words(text))
        with self.lock, self.db:
            for mid, _, old in self._match(text, 5):
                if asked and len(asked & set(_words(old))) / len(asked) > 0.5:
                    self.db.execute("UPDATE memories SET deleted=? WHERE id=?", (time.time(), mid))
                    return old
            return None

    def relevant(self, text, limit=5, always=8):
        """Memories worth sending with this order: the user's identity/preferences plus the best text matches."""
        with self.lock:
            fixed = self.db.execute(
                "SELECT id, kind, text FROM memories WHERE deleted IS NULL AND kind IN (%s) "
                "ORDER BY uses DESC, updated DESC LIMIT ?" % ",".join("?" * len(ALWAYS_KINDS)),
                list(ALWAYS_KINDS) + [always]).fetchall()
            seen = {r[0] for r in fixed}
            found = [r for r in self._match(text, limit + len(fixed)) if r[0] not in seen][:limit]
            rows = fixed + found
            if found:
                with self.db:
                    self.db.executemany("UPDATE memories SET uses = uses + 1 WHERE id=?", [(r[0],) for r in found])
        return [{"id": r[0], "kind": r[1], "text": r[2]} for r in rows]

    def export(self):
        with self.lock:
            rows = self.db.execute("SELECT id, kind, text, project, created, updated, uses FROM memories "
                                   "WHERE deleted IS NULL ORDER BY id").fetchall()
        keys = ("id", "kind", "text", "project", "created", "updated", "uses")
        return [dict(zip(keys, r)) for r in rows]
