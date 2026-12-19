"""Jarvis's voice: Kokoro, sentence by sentence, so the first one plays while the rest is made."""
import os
import re
import threading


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
