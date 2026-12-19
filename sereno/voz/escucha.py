"""Always-on wake word for the panel: listens to the PC's default microphone with Vosk, fully offline.

A tiny grammar recognizer (only the wake word) runs all the time because it is cheap and rarely
fires by mistake; the full Spanish recognizer only runs for a few seconds after the wake word.
"""
import collections
import json
import os
import re
import threading
import time

from sereno.voz import microfono, transcripcion


# 100 ms chunks of voice in a row that cut Jarvis off: long enough that a cough or a click doesn't.
BARGE_CHUNKS = 4

# Vosk closes a stretch of speech at a short breath; the order only ends after this much more silence (100 ms chunks).
ORDER_PAUSE_CHUNKS = 7

# In the short-move window, an order that already reads as a move ends after this much of no change (100 ms chunks).
EAGER_CHUNKS = 4

# Everyday words for the wake grammar. With only "jarvis" in it, Vosk mapped any talk onto it (16 of 78 test phrases);
# with these, 0 of 123, and still 36 of 36 phrases with "Jarvis" (.local/sereno-stt/wake_decoys.py).
WAKE_DECOYS = (
    "travis davis harvey jarabe javi javier garbí barbie marvin elvis chavales chaval jaleo jamás verás vas "
    "ya la lo le las los el un una y que de no si sí es va vale pues bueno claro nada vamos más pero ahí "
    "aquí así tío tía joder hostia verdad mira oye ver vez mal bien pasa parte casa cosa luego hasta "
    "madre padre gordo hay hace hacer tengo tienes voy arriba abajo base partida juego jugar "
    "barras hierro jardín cervezas cerveza servís sirve sales sabes vista visto carlos charlie "
    "arma armas armario harías haría jarra jarras barco carbón carvajal gervasio servicio serbia "
    "harto tarde carne darte jardines javis yavé llaves llave avis").split()

# Words learnt from false alarms (what Whisper heard instead of the wake word); the oldest go first past this.
LEARNED_DECOYS_MAX = 600


# How the recognizer may spell "Jarvis" in Spanish: Jarvis, Yarvis, Harvis, Charvis, Carvis, Jarbis, Jervis...
# Parakeet writes "Harvey" or "Harveys" more often than not, and "Arvis", "Sarvis" or "Farvis" when the "J" is clipped.
JARVIS_LIKE = r"(?:(?:j|y|ll|h|ch|sh|g|dj|c|k)[aáeé]r{0,2}[vb][ií]e?s?|[hj]arveys?|\w?[aáeé]r{1,2}[vb][ií]e?s?)"


def wake_pattern(wake_word):
    return re.compile(r"\b%s\b" % (JARVIS_LIKE if wake_word == "jarvis" else re.escape(wake_word)), re.I)


class Listener:
    """Runs in a background thread. on_wake() fires when the wake word is heard, on_command(texts) with what followed
    (the recognizer's alternatives, most likely first), on_reject(text) when Whisper shows the wake word was a mishearing.
    """

    def __init__(self, model_dir, on_wake, on_command, on_idle, wake_word="jarvis", enabled=lambda: True, debug_wav=None,
                 transcribe=None, wake_enabled=lambda: True, mic=lambda: None, on_reject=lambda text: None,
                 before_wake=None, vad=None, speaking=lambda: False, on_barge=lambda: None, decoys_file=None):
        self.model_dir, self.wake_word, self.debug_wav, self.audio = model_dir, wake_word, debug_wav, []
        # speaking() is only true when Jarvis can't hear himself (headset): then talking over him cuts him off.
        self.vad, self.speaking, self.on_barge, self.replay = vad, speaking, on_barge, b""
        self.transcribe, self.wake_enabled, self.mic = transcribe, wake_enabled, mic
        self.on_reject, self.wake_audio, self.wake_re = on_reject, b"", wake_pattern(wake_word)
        # Orders that may come before the wake word ("Buenos días, Jarvis"); anything else ending in it is ignored.
        self.before_wake, self.pre_audio = re.compile(before_wake, re.I) if before_wake else None, b""
        self.armed, self.followup, self.cancelled, self.eager = None, False, False, None
        # Whether the last order began with the wake word: in a turn opened without it, that marks a new order.
        self.woke = False
        self.early, self.room_db, self.segments = None, -60.0, []
        self.decoys_file = decoys_file
        self.learned = self._load_decoys()
        self.on_wake, self.on_command, self.on_idle, self.enabled = on_wake, on_command, on_idle, enabled
        self.status = "arrancando"
        threading.Thread(target=self._run, daemon=True).start()

    def listen_now(self, delay=0.0, timeout=7.0, followup=False, eager=None):
        """Captures a command without the wake word: a button press, or the next turn of a conversation once the
        reply has been spoken (delay) so the microphone doesn't hear Jarvis himself.
        eager(text): true for an order complete as heard so far; it then ends after EAGER_CHUNKS of no change."""
        self.cancelled = False
        self.armed = (time.time() + delay, timeout, followup, eager)

    def cancel(self):
        self.armed, self.cancelled = None, True

    def _run(self):
        try:
            import vosk
        except ImportError:
            self.status = "falta vosk (pip install vosk)"
            return
        if not os.path.isdir(self.model_dir):
            self.status = "falta el modelo de voz en %s" % self.model_dir
            return
        vosk.SetLogLevel(-1)
        try:
            model = vosk.Model(self.model_dir)
        except Exception as exc:
            # A half-downloaded model used to kill this thread with the status stuck on "arrancando".
            self.status = "el modelo de voz de %s está incompleto o dañado (%s): vuelve a descargarlo" % (
                self.model_dir, exc)
            return
        while True:
            if not self.enabled():
                self.status = "apagado"
                time.sleep(0.3)
                continue
            mic = None
            try:
                index, name = microfono.pick_microphone(self.mic())
                mic = microfono.Microphone(index)
                self.status = "escuchando (%s)" % name
                self._loop(vosk, model, mic)
                self.status = "apagado"
            except Exception as exc:
                self.status = "error: %s" % exc
                time.sleep(3)
            finally:
                if mic:
                    mic.close()

    def _wake_recognizer(self, vosk, model):
        # Grammar mode reports conf ~1.0 for anything vaguely similar, so decoys have to absorb those words instead
        # ("Travis" fired the wake word in tests). ensure_ascii=False: Vosk reads "í" literally and drops the word.
        decoys = [w for w in dict.fromkeys(WAKE_DECOYS + self.learned) if w != self.wake_word]
        rec = vosk.KaldiRecognizer(model, microfono.RATE, json.dumps([self.wake_word] + decoys + ["[unk]"], ensure_ascii=False))
        rec.SetWords(True)
        return rec

    def _loop(self, vosk, model, mic):
        wake = self._wake_recognizer(vosk, model)
        fed = 0
        recent = collections.deque()  # (byte offset in the wake stream, chunk) for the last few seconds
        cmd, cmd_until, voiced, paused = None, 0.0, 0, 0
        seen, steady = "", 0
        while self.enabled():
            data = mic.read()
            if self.cancelled:
                # Cleared even with no order under way: a cancel() while idle (entering or leaving private mode)
                # used to stay set and throw away the next "Jarvis, ..." as soon as it started.
                self.cancelled = False
                if cmd is not None:
                    cmd, wake, fed = None, self._wake_recognizer(vosk, model), 0
                    recent.clear()
                    continue
            if cmd is None:
                armed = self.armed
                if armed and time.time() >= armed[0]:
                    self.armed, self.followup, self.eager = None, armed[2], armed[3]
                    seen, steady = "", 0
                    self.on_wake(armed[2])
                    cmd = self._command_recognizer(vosk, model)
                    cmd_until = time.time() + armed[1]
                    if self.replay:
                        replay, self.replay = self.replay + data, b""
                        self._heard(replay)
                        cmd.AcceptWaveform(replay)
                    continue
                # While a reply is being spoken (armed, not yet due) the wake word still counts: it cuts Jarvis off.
                if not self.wake_enabled():
                    continue
                recent.append((fed, data))
                fed += len(data)
                # The room's level while waiting for the wake word: falls at once, rises 1 dB a second.
                self.room_db = min(microfono.rms_db(data), self.room_db + 0.1)
                while recent and recent[0][0] < fed - microfono.RATE * 2 * 8:
                    recent.popleft()
                voiced = voiced + 1 if self.vad and self.speaking() and self.vad.has_speech(data, frames=2) else 0
                if voiced >= BARGE_CHUNKS:
                    voiced = 0
                    self.on_barge()
                    if self.armed:
                        # The conversation's next turn opens now, starting with what was already said over him.
                        self.armed = (time.time(),) + self.armed[1:]
                        self.replay = b"".join(chunk for _, chunk in list(recent)[-(BARGE_CHUNKS + 2):])
                        continue
                if not wake.AcceptWaveform(data):
                    continue
                words = json.loads(wake.Result()).get("result", [])
                hit = next((w for w in words if w["word"] == self.wake_word), None)
                if not hit:
                    continue
                self.armed, self.followup, self.eager = None, False, None
                self.on_wake(False)
                cmd = self._command_recognizer(vosk, model)
                cmd_until = time.time() + 7
                # Whatever was said right after the wake word ("Jarvis, pon música") is already buffered: replay it.
                start = int(hit["end"] * microfono.RATE * 2)
                start -= start % 2
                # The wake word itself, so Whisper can check it later: Vosk's tiny grammar maps "la", "lo" or a
                # streamer's voice to "jarvis" (about 1 in 4 orders in the log were never meant for Jarvis).
                # 0.6 s ahead: Vosk's start is a little late and Parakeet drops a clipped "J" ("Arvis").
                begin = int(max(0.0, hit.get("start", hit["end"]) - 0.6) * microfono.RATE * 2)
                begin -= begin % 2
                self.wake_audio = b"".join(chunk[max(0, begin - offset):start - offset] for offset, chunk in recent
                                           if offset + len(chunk) > begin and offset < start)
                if self.before_wake:
                    pre = max(0, begin - microfono.RATE * 2 * 3)
                    self.pre_audio = b"".join(chunk[max(0, pre - offset):begin - offset] for offset, chunk in recent
                                              if offset + len(chunk) > pre and offset < begin)
                for offset, chunk in recent:
                    if offset + len(chunk) <= start:
                        continue
                    piece = chunk[max(0, start - offset):]
                    self._heard(piece)
                    if cmd.AcceptWaveform(piece):
                        self._segment(json.loads(cmd.Result()))
                paused = 0
                continue
            self._heard(data)
            closed = cmd.AcceptWaveform(data)
            partial = "" if closed else json.loads(cmd.PartialResult()).get("partial", "")
            talking = bool(partial)
            if closed:
                self._segment(json.loads(cmd.Result()))
                paused = 0
            elif self.segments:
                paused = 0 if talking else paused + 1
            # A breath closes a stretch, not the order: "abre el navegador, ... y busca Dune 3" is one order.
            finished = bool(self.segments) and paused >= ORDER_PAUSE_CHUNKS and self._finish(cmd, final=True)
            if not finished and self.eager:
                now = " ".join([alts[0] for alts in self.segments] + [partial]).strip()
                steady = steady + 1 if now and now == seen else 0
                seen = now
                early = self.early.ready() if self.early else None
                if (steady >= EAGER_CHUNKS and self.eager(now)) or (early and self.eager(early)):
                    finished = self._finish(cmd, final=True)
            # Vosk only closes an utterance of pure silence after ~5 s; 1.2 s of nothing after "Jarvis" is enough.
            if not finished and self.pre_audio and not self.segments and sum(map(len, self.audio)) >= microfono.RATE * 2 * 1.2 \
                    and not talking:
                finished = self._before_wake()
            # Someone still mid-sentence at the deadline gets more time instead of being cut off (long chained orders).
            if not finished and time.time() > cmd_until and not (time.time() < cmd_until + 13 and talking):
                self._finish(cmd, final=True)
                finished = True
            if finished:
                cmd, wake, fed = None, self._wake_recognizer(vosk, model), 0
                recent.clear()

    def _load_decoys(self):
        try:
            with open(self.decoys_file, encoding="utf-8") as f:
                return list(json.load(f))
        except (OSError, ValueError, TypeError):
            return []

    def _learn(self, heard):
        """A false alarm's words become decoys; the wake recognizer is rebuilt after every order, so they count at once."""
        if not self.decoys_file:
            return
        known = set(WAKE_DECOYS) | set(self.learned)
        new = [w for w in dict.fromkeys(re.findall(r"[a-záéíóúüñ]{2,}", heard.lower()))
               if w not in known and not self.wake_re.fullmatch(w)]
        if not new:
            return
        self.learned = (self.learned + new)[-LEARNED_DECOYS_MAX:]
        try:
            with open(self.decoys_file, "w", encoding="utf-8") as f:
                json.dump(self.learned, f, ensure_ascii=False)
        except OSError:
            pass

    def _command_recognizer(self, vosk, model):
        self.audio, self.wake_audio, self.pre_audio, self.segments = [], b"", b"", []
        self.early = transcripcion.Early(self.transcribe, self.room_db) if self.transcribe else None
        rec = vosk.KaldiRecognizer(model, microfono.RATE)
        # The small model often gets one word wrong; the caller picks the first alternative the assistant understands.
        rec.SetMaxAlternatives(5)
        return rec

    def _heard(self, data):
        self.audio.append(data)
        if self.early:
            self.early.feed(data, lambda: self.wake_audio + b"".join(self.audio))

    def _before_wake(self):
        """Nothing followed the wake word: it may have closed the order ("¿Qué tengo hoy, Jarvis?")."""
        pre, self.pre_audio = self.pre_audio, b""
        if not self.transcribe:
            return False
        try:
            said = self.transcribe(pre + self.wake_audio)
        except Exception:
            return False
        wakes = list(self.wake_re.finditer(said))
        if not wakes:
            return False
        before = said[:wakes[-1].start()].rstrip(" ,.;:!?¡¿")
        if not self.before_wake.search(before):
            return False
        self._save_audio()
        self.on_command([before])
        return True

    def _segment(self, result):
        """One stretch of the order, closed by Vosk at a pause: its alternatives, most likely first."""
        alts = []
        for alt in result.get("alternatives") or [result]:
            text = alt.get("text", "").strip()
            if not self.segments and text.startswith(self.wake_word):
                text = text[len(self.wake_word):].strip()
            if text and text not in alts:
                alts.append(text)
        if alts:
            self.segments.append(alts)

    def _finish(self, rec, final):
        self._segment(json.loads(rec.FinalResult() if final else rec.Result()))
        head = " ".join(alts[0] for alts in self.segments[:-1])
        texts = [(head + " " + alt).strip() for alt in self.segments[-1]] if self.segments else []
        self.segments = []
        if not texts:
            if final:
                # An empty follow-up turn (the move window) would overwrite the last real order's recording.
                if not self.followup:
                    self._save_audio()
                self.on_idle(self.followup)
            return final
        self._save_audio()
        self.woke = bool(self.wake_audio)
        if self.transcribe:
            try:
                better = (self.early and self.early.take()) or self.transcribe(self.wake_audio + b"".join(self.audio))
            except Exception:
                better = ""
            # Whisper hearing nothing used to mean "trust Vosk", which let noise or a video's "la" through as an order.
            if self.wake_audio and not better and self.vad and not self.vad.has_speech(
                    self.wake_audio + b"".join(self.audio)):
                self.on_reject("(Silero no oye a nadie hablando)")
                self.on_idle(True)
                return True
            if self.wake_audio and better:
                said = self.wake_re.search(better)
                if not said:
                    # Whisper heard the whole thing and no wake word in it; an empty transcription (Whisper not loaded
                    # yet, or only noise) can't tell, so that case keeps trusting Vosk.
                    self.on_reject(better)
                    self._learn(better)
                    self.on_idle(True)
                    return True
                better = better[said.end():]
            self.woke = bool(self.wake_audio) or bool(re.match(r"^\W*(%s)" % self.wake_re.pattern, better, re.I))
            better = re.sub(r"^\W*(%s)?\W*" % self.wake_re.pattern, "", better, flags=re.I).strip()
            if better and better not in texts:
                texts.insert(0, better)
        self.on_command(texts)
        return True

    def _save_audio(self):
        if not self.debug_wav:
            return
        try:
            import wave
            with wave.open(self.debug_wav, "wb") as w:
                w.setnchannels(1)
                w.setsampwidth(2)
                w.setframerate(microfono.RATE)
                w.writeframes(b"".join(self.audio))
        except OSError:
            pass
