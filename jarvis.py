"""Always-on wake word for the panel: listens to the PC's default microphone with Vosk, fully offline.

A tiny grammar recognizer (only the wake word) runs all the time because it is cheap and rarely
fires by mistake; the full Spanish recognizer only runs for a few seconds after the wake word.
"""
import collections
import ctypes
import json
import os
import re
import threading
import time
from ctypes import wintypes

RATE = 16000
CHUNK = RATE // 10 * 2  # 100 ms of 16-bit mono audio
WAVE_MAPPER = 0xFFFFFFFF
WHDR_DONE = 1
winmm = ctypes.windll.winmm


class WAVEFORMATEX(ctypes.Structure):
    _fields_ = [("wFormatTag", wintypes.WORD), ("nChannels", wintypes.WORD), ("nSamplesPerSec", wintypes.DWORD),
                ("nAvgBytesPerSec", wintypes.DWORD), ("nBlockAlign", wintypes.WORD), ("wBitsPerSample", wintypes.WORD),
                ("cbSize", wintypes.WORD)]


class WAVEHDR(ctypes.Structure):
    _fields_ = [("lpData", ctypes.c_void_p), ("dwBufferLength", wintypes.DWORD), ("dwBytesRecorded", wintypes.DWORD),
                ("dwUser", ctypes.c_size_t), ("dwFlags", wintypes.DWORD), ("dwLoops", wintypes.DWORD),
                ("lpNext", ctypes.c_void_p), ("reserved", ctypes.c_size_t)]


winmm.waveInOpen.argtypes = [ctypes.POINTER(ctypes.c_void_p), wintypes.UINT, ctypes.POINTER(WAVEFORMATEX),
                             ctypes.c_size_t, ctypes.c_size_t, wintypes.DWORD]
for _name in ("waveInPrepareHeader", "waveInUnprepareHeader", "waveInAddBuffer"):
    getattr(winmm, _name).argtypes = [ctypes.c_void_p, ctypes.POINTER(WAVEHDR), wintypes.UINT]
for _name in ("waveInStart", "waveInStop", "waveInReset", "waveInClose"):
    getattr(winmm, _name).argtypes = [ctypes.c_void_p]


class WAVEINCAPS(ctypes.Structure):
    _fields_ = [("wMid", wintypes.WORD), ("wPid", wintypes.WORD), ("vDriverVersion", wintypes.UINT),
                ("szPname", ctypes.c_wchar * 32), ("dwFormats", wintypes.DWORD), ("wChannels", wintypes.WORD),
                ("wReserved1", wintypes.WORD)]


def microphones():
    out = []
    for i in range(winmm.waveInGetNumDevs()):
        caps = WAVEINCAPS()
        if not winmm.waveInGetDevCapsW(i, ctypes.byref(caps), ctypes.sizeof(caps)):
            out.append((i, caps.szPname))
    return out


# The Windows default was the DualSense controller's built-in mic, which made Whisper mishear half the commands.
MIC_RANK = [("fifine", 0), ("yeti", 0), ("rode", 0), ("quadcast", 0), ("seiren", 0), ("wave", 0),
            ("dualsense", 3), ("camera", 3), ("webcam", 3), ("cam", 3)]


def pick_microphone(wanted=None):
    """(waveIn index, name): the configured one by name if given, else the best-looking one."""
    mics = microphones()
    if wanted:
        for i, name in mics:
            if wanted.lower() in name.lower():
                return i, name
    def rank(mic):
        name = mic[1].lower()
        return next((r for key, r in MIC_RANK if key in name), 1 if "headset" not in name else 2)
    return min(mics, key=rank) if mics else (WAVE_MAPPER, "predeterminado")


class Microphone:
    """A Windows microphone through the old waveIn API: in every Windows, no audio packages needed."""

    def __init__(self, device=WAVE_MAPPER, buffers=6):
        fmt = WAVEFORMATEX(1, 1, RATE, RATE * 2, 2, 16, 0)
        self.handle = ctypes.c_void_p()
        err = winmm.waveInOpen(ctypes.byref(self.handle), device, ctypes.byref(fmt), 0, 0, 0)
        if err:
            raise OSError("No hay micrófono disponible (waveIn %d)" % err)
        self.bufs, self.hdrs = [], []
        for _ in range(buffers):
            buf = ctypes.create_string_buffer(CHUNK)
            hdr = WAVEHDR(ctypes.cast(buf, ctypes.c_void_p), CHUNK, 0, 0, 0, 0, None, 0)
            winmm.waveInPrepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            winmm.waveInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
            self.bufs.append(buf)
            self.hdrs.append(hdr)
        winmm.waveInStart(self.handle)
        self.next = 0

    def read(self, timeout=2.0):
        hdr, buf = self.hdrs[self.next], self.bufs[self.next]
        deadline = time.time() + timeout
        while not hdr.dwFlags & WHDR_DONE:
            if time.time() > deadline:
                raise OSError("El micrófono dejó de enviar audio")
            time.sleep(0.02)
        data = buf.raw[:hdr.dwBytesRecorded]
        hdr.dwFlags &= ~WHDR_DONE
        hdr.dwBytesRecorded = 0
        winmm.waveInAddBuffer(self.handle, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
        self.next = (self.next + 1) % len(self.hdrs)
        return data

    def close(self):
        winmm.waveInReset(self.handle)
        for hdr in self.hdrs:
            winmm.waveInUnprepareHeader(self.handle, ctypes.byref(hdr), ctypes.sizeof(WAVEHDR))
        winmm.waveInClose(self.handle)


class Whisper:
    """Accurate transcription of the few seconds after the wake word. Vosk's small model is cheap enough to listen
    all day but gets too many command words wrong; Whisper is too heavy to listen all day but only runs on demand."""

    def __init__(self, root, size="small"):
        self.model = None
        self.status = "cargando"
        threading.Thread(target=self._load, args=(root, size), daemon=True).start()

    def _load(self, root, size):
        try:
            from faster_whisper import WhisperModel
            self.model = WhisperModel(size, device="cpu", compute_type="int8", cpu_threads=4, download_root=root)
            self.status = "listo"
        except Exception as exc:
            self.status = "no disponible: %s" % exc

    def __call__(self, pcm, prompt=None):
        if not self.model:
            return ""
        import numpy
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        segments, _ = self.model.transcribe(audio, language="es", beam_size=3, initial_prompt=prompt, vad_filter=True,
                                            condition_on_previous_text=False, without_timestamps=True)
        return " ".join(s.text.strip() for s in segments if is_speech(s)).strip()


class Parakeet:
    """NVIDIA's Parakeet TDT 0.6B v3 through onnx-asr, on the CPU: 0.1 s an order against Whisper small's 1.2 s on a
    Ryzen 5 7600X, as good on everyday Spanish. It takes no prompt; installed names are fixed afterwards by nombres.py
    (.local/sereno-stt/parakeet_vs_whisper.py). Downloaded into `root` (~670 MB) the first time."""

    def __init__(self, root, threads=4):
        self.model = None
        self.status = "cargando"
        threading.Thread(target=self._load, args=(root, threads), daemon=True).start()

    def _load(self, root, threads):
        try:
            import onnx_asr
            import onnxruntime
            # Capped like Whisper's, so an order spoken mid-game doesn't take every core from the game.
            opts = onnxruntime.SessionOptions()
            opts.intra_op_num_threads = threads
            self.model = onnx_asr.load_model("nemo-parakeet-tdt-0.6b-v3", root, quantization="int8", sess_options=opts)
            self.status = "listo"
        except Exception as exc:
            self.status = "no disponible: %s" % exc

    def text(self, audio):
        """`audio`: float32 samples at 16 kHz."""
        return self.model.recognize(audio, sample_rate=RATE).strip() if self.model else ""

    def __call__(self, pcm):
        import numpy
        return self.text(numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0)


# What Whisper writes over noise or silence, learnt from subtitled videos; never a real order.
HALLUCINATION = re.compile(r"amara\.org|subt[ií]tulos (realizados|por)|gracias por ver|suscr[ií]bete", re.I)


def is_speech(segment):
    """Whisper's own thresholds for "this was noise": no speech and low confidence, or a looping repetition.
    Dropping a segment is safe: with nothing left, the order falls back to what Vosk heard."""
    if segment.no_speech_prob > 0.6 and segment.avg_logprob < -1.0:
        return False
    return segment.compression_ratio <= 2.4 and not HALLUCINATION.search(segment.text)


class Vad:
    """Silero, the voice detector faster-whisper already ships (Whisper runs it inside): is someone talking?"""
    FRAME = 512  # 32 ms

    def __init__(self):
        from faster_whisper.vad import get_vad_model
        self.model = get_vad_model()

    def has_speech(self, pcm, frames=6):
        """At least `frames` frames (6 is ~0.2 s) that Silero rates as speech."""
        import numpy
        audio = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
        usable = len(audio) // self.FRAME * self.FRAME
        if usable < self.FRAME * frames:
            return False
        return int((self.model(audio[:usable]) > 0.5).sum()) >= frames


def rms_db(pcm):
    import numpy
    a = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
    return float(10 * numpy.log10(numpy.mean(a * a) + 1e-10)) if len(a) else -100.0


class Early:
    """Idea from Freefall (audio/early.py): Whisper starts in the pause at the end of the order. Vosk only closes it
    after ~1 s of silence and Whisper then took ~1.5 s more; now most of that is done by the time Vosk closes it.
    Talking again after the pause, even softly, drops the early text and the whole order is transcribed as before."""
    PAUSE_CHUNKS = 3

    def __init__(self, transcribe, room_db=-60.0):
        self.transcribe, self.room, self.heard, self.quiet, self.job = transcribe, room_db, False, 0, None

    def feed(self, chunk, audio):
        """`audio` returns the order so far; it is only copied when Whisper starts."""
        db = rms_db(chunk)
        if db > max(-45.0, self.room + 12):
            level = "voice"
        elif db > max(-62.0, self.room + 6):
            level = "sound"
        else:
            level = "quiet"
        # Before any voice the room level follows whatever is there (a fan); after it only quiet moves it, so a soft
        # last word can't raise the room over itself.
        if not self.heard or level == "quiet":
            self.room = 0.85 * self.room + 0.15 * db
        self.heard = self.heard or level == "voice"
        if level == "quiet" or not self.heard:
            self.quiet += 1
        else:
            self.quiet = 0
            if self.job:
                self.job["valid"] = False
        if self.heard and self.quiet >= self.PAUSE_CHUNKS and not (self.job and self.job["valid"]):
            if self.job and not self.job["done"].is_set():
                return  # one Whisper at a time; the next pause retries
            job = {"valid": True, "text": "", "done": threading.Event(), "pcm": audio()}
            threading.Thread(target=self._run, args=(job,), daemon=True).start()
            self.job = job

    def _run(self, job):
        try:
            job["text"] = self.transcribe(job["pcm"])
        except Exception:
            job["text"] = ""
        finally:
            job["done"].set()

    def ready(self):
        """The early text if it is done and still covers everything said, without waiting; else None."""
        job = self.job
        return job["text"] if job and job["done"].is_set() and job["valid"] else None

    def take(self):
        """The early text if it covers everything said, else None (the caller transcribes the whole order)."""
        job, self.job = self.job, None
        if not job:
            return None
        # Also when it was dropped: the full transcription would only queue behind it.
        job["done"].wait()
        return (job["text"] or None) if job["valid"] else None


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
                index, name = pick_microphone(self.mic())
                mic = Microphone(index)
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
        rec = vosk.KaldiRecognizer(model, RATE, json.dumps([self.wake_word] + decoys + ["[unk]"], ensure_ascii=False))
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
                self.room_db = min(rms_db(data), self.room_db + 0.1)
                while recent and recent[0][0] < fed - RATE * 2 * 8:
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
                start = int(hit["end"] * RATE * 2)
                start -= start % 2
                # The wake word itself, so Whisper can check it later: Vosk's tiny grammar maps "la", "lo" or a
                # streamer's voice to "jarvis" (about 1 in 4 orders in the log were never meant for Jarvis).
                # 0.6 s ahead: Vosk's start is a little late and Parakeet drops a clipped "J" ("Arvis").
                begin = int(max(0.0, hit.get("start", hit["end"]) - 0.6) * RATE * 2)
                begin -= begin % 2
                self.wake_audio = b"".join(chunk[max(0, begin - offset):start - offset] for offset, chunk in recent
                                           if offset + len(chunk) > begin and offset < start)
                if self.before_wake:
                    pre = max(0, begin - RATE * 2 * 3)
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
            if not finished and self.pre_audio and not self.segments and sum(map(len, self.audio)) >= RATE * 2 * 1.2 \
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
        self.early = Early(self.transcribe, self.room_db) if self.transcribe else None
        rec = vosk.KaldiRecognizer(model, RATE)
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
                w.setframerate(RATE)
                w.writeframes(b"".join(self.audio))
        except OSError:
            pass


def sentences(text, limit=80):
    """Pieces to speak one after another. Long sentences are cut at commas: Kokoro makes ~55 characters/s, so a piece
    must be short to be ready before the one playing ends."""
    out = []
    for sentence in re.split(r"(?<=[.!?…])\s+", text.strip()):
        piece = ""
        for chunk in re.split(r"(?<=,)\s+", sentence) if len(sentence) > limit else [sentence]:
            if piece and len(piece) + 1 + len(chunk) > limit:
                out.append(piece)
                piece = chunk
            else:
                piece = (piece + " " + chunk).strip()
        if piece:
            out.append(piece)
    return out


def voice_model(root):
    """The int8 voice when it is installed: after speaking it keeps ~124 MB, the full model ~340 MB."""
    small = os.path.join(root, "kokoro-v1.0.int8.onnx")
    return small if os.path.exists(small) else os.path.join(root, "kokoro-v1.0.onnx")


class Speaker:
    """Neural Spanish voice (Kokoro) for the replies. Optional: without the package or the model files the phone falls
    back to its own built-in voice."""

    def __init__(self, root, voice="em_alex", speed=1.05, threads=4):
        self.voice, self.speed, self.tts, self.status = voice, speed, None, "cargando"
        self.lock = threading.Lock()
        threading.Thread(target=self._load, args=(root, threads), daemon=True).start()

    def _load(self, root, threads):
        try:
            import onnxruntime
            from kokoro_onnx import Kokoro
        except ImportError:
            self.status = "sin kokoro (voz del móvil)"
            return
        model, voices = voice_model(root), os.path.join(root, "voices-v1.0.bin")
        if not (os.path.exists(model) and os.path.exists(voices)):
            self.status = "faltan los ficheros de la voz en %s" % root
            return
        try:
            # Capped so a reply spoken mid-game doesn't take every core from the game.
            opts = onnxruntime.SessionOptions()
            opts.intra_op_num_threads = threads
            # The arena keeps the biggest buffer a reply ever needed: ~200 MB more for good, for 0.06 s per sentence.
            opts.enable_cpu_mem_arena = False
            session = onnxruntime.InferenceSession(model, opts, providers=["CPUExecutionProvider"])
            self.tts = Kokoro.from_session(session, voices)
            self.status = "listo (%s)" % self.voice
        except Exception as exc:
            self.status = "no disponible: %s" % exc

    def __call__(self, text):
        """Returns (wav bytes, seconds) or None when there is no voice."""
        if not self.tts or not text:
            return None
        import io
        import wave
        import numpy as np
        with self.lock:
            samples, rate = self.tts.create(text, voice=self.voice, speed=self.speed, lang="es")
        buf = io.BytesIO()
        with wave.open(buf, "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(rate)
            w.writeframes((np.clip(samples, -1, 1) * 32767).astype("<i2").tobytes())
        return buf.getvalue(), len(samples) / float(rate)
