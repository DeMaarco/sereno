import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys, wave, time, threading
sys.path.insert(0, ROOT)
from sereno.voz import escucha
from sereno.voz import microfono
w = wave.open(sys.argv[1]); pcm = w.readframes(w.getnframes())
silence = b"\0" * (16000 * 2 * 3)
pcm = silence + pcm + silence * 4
class FakeMic:
    pos = 0
    def __init__(self): pass
    def read(self, timeout=2):
        if self.pos >= len(pcm): time.sleep(0.2); raise OSError("fin")
        d = pcm[self.pos:self.pos + microfono.CHUNK]; self.pos += microfono.CHUNK; return d
    def close(self): pass
microfono.Microphone = FakeMic
escucha.time_ = time
out = []
done = threading.Event()
l = escucha.Listener(ROOT + r"\models\vosk-model-small-es-0.42",
    lambda: out.append("WAKE"), lambda t: (out.append(t), done.set()), lambda: (out.append("IDLE"), done.set()))
done.wait(25)
print(out, l.status)
