"""Jarvis's long-term memory: facts the user asked it to remember, kept in SQLite on this PC.

Only the few memories relevant to the current order travel to the model, never the whole store. Forgetting is a soft
delete so a misheard "olvida" can be undone from the database.

Relevant memories are found by their words (SQLite full-text search) and, when an embedding model is available in LM
Studio, by their meaning too: "¿qué hago el martes?" finds "juega los martes" although they share no word but the day,
and "¿qué me gusta comer?" finds "le encanta la paella". Without the model it works as before, by words only."""
import array
import math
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


def _cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


class Memory:
    def __init__(self, path, embed=None, min_score=0.6, retry_after=300):
        """embed(texts, query=False) -> one vector per text (llm.Embedder); None searches by words only.
        min_score: how close in meaning a memory must be to come along (cosine similarity)."""
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.lock = threading.Lock()
        self.embed, self.min_score, self.retry_after = embed, min_score, retry_after
        self.model = getattr(embed, "model", "embed") if embed else None
        self.off_until = 0.0  # after a failure the model is not asked again for a while: it is on every order's path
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
                CREATE TABLE IF NOT EXISTS vectors (
                    id INTEGER NOT NULL, model TEXT NOT NULL, vec BLOB NOT NULL, PRIMARY KEY (id, model));
                CREATE TRIGGER IF NOT EXISTS memories_vec AFTER UPDATE OF text ON memories BEGIN
                    DELETE FROM vectors WHERE id = new.id; END;
            """)

    def _vectors(self, texts, query=False):
        """Vectors for the texts, or None when there is no model, it is not to be used now, or it just failed."""
        if not self.embed or time.time() < self.off_until:
            return None
        if not getattr(self.embed, "ready", lambda: True)():
            return None
        try:
            return self.embed(texts, query=query)
        except Exception:
            self.off_until = time.time() + self.retry_after
            return None

    def _store(self, rows):
        """rows: [(id, vector)], written under self.lock."""
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO vectors(id, model, vec) VALUES (?, ?, ?)",
                                [(mid, self.model, array.array("f", vec).tobytes()) for mid, vec in rows])

    def _backfill(self, limit=16):
        """Memories saved while the model was off get their vector now, a few at a time."""
        with self.lock:
            missing = self.db.execute(
                "SELECT m.id, m.text FROM memories m LEFT JOIN vectors v ON v.id = m.id AND v.model = ? "
                "WHERE m.deleted IS NULL AND v.id IS NULL LIMIT ?", (self.model, limit)).fetchall()
        if not missing:
            return
        vecs = self._vectors([t for _, t in missing])
        if vecs:
            with self.lock:
                self._store([(mid, vec) for (mid, _), vec in zip(missing, vecs)])

    def _close_in_meaning(self, query_vec, limit, skip):
        """[(id, kind, text)] of the memories closest in meaning to the query, best first, above min_score."""
        rows = self.db.execute(
            "SELECT m.id, m.kind, m.text, v.vec FROM memories m JOIN vectors v ON v.id = m.id AND v.model = ? "
            "WHERE m.deleted IS NULL", (self.model,)).fetchall()
        scored = []
        for mid, kind, text, blob in rows:
            if mid in skip:
                continue
            score = _cosine(query_vec, array.array("f", blob))
            if score >= self.min_score:
                scored.append((score, (mid, kind, text)))
        return [row for _, row in sorted(scored, reverse=True)[:limit]]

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
        vecs = self._vectors([text])  # before the lock: the model may take a moment
        with self.lock, self.db:
            for mid, _, old in self._match(text, 3):
                same = set(_words(old))
                # Near-identical wording is the same memory said again: refresh it instead of piling up copies.
                if new and len(new & same) / len(new | same) >= 0.8:
                    self.db.execute("UPDATE memories SET text=?, kind=?, updated=? WHERE id=?", (text, kind, now, mid))
                    if vecs:
                        self._store([(mid, vecs[0])])
                    return mid, False
            cur = self.db.execute("INSERT INTO memories(kind, text, project, created, updated) VALUES (?,?,?,?,?)",
                                  (kind, text, project, now, now))
            if vecs:
                self._store([(cur.lastrowid, vecs[0])])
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
        """Memories worth sending with this order: the user's identity/preferences plus the closest in meaning (when
        there is an embedding model) and the best word matches."""
        query = self._vectors([text], query=True)
        if query:
            self._backfill()
        with self.lock:
            fixed = self.db.execute(
                "SELECT id, kind, text FROM memories WHERE deleted IS NULL AND kind IN (%s) "
                "ORDER BY uses DESC, updated DESC LIMIT ?" % ",".join("?" * len(ALWAYS_KINDS)),
                list(ALWAYS_KINDS) + [always]).fetchall()
            seen = {r[0] for r in fixed}
            found = self._close_in_meaning(query[0], limit, seen) if query else []
            seen |= {r[0] for r in found}
            found += [r for r in self._match(text, limit + len(seen)) if r[0] not in seen]
            found = found[:limit]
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
