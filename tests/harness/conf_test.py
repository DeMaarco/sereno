import os
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import sys, wave, json, vosk
vosk.SetLogLevel(-1)
m = vosk.Model(ROOT + r"\models\vosk-model-small-es-0.42")
for grammar in (["jarvis", "[unk]"], ["jarvis", "travis", "davis", "javier", "chavez", "jamás", "service", "[unk]"]):
    for f in sys.argv[1:]:
        w = wave.open(f); pcm = w.readframes(w.getnframes()) + b"\0" * 64000
        r = vosk.KaldiRecognizer(m, 16000, json.dumps(grammar)); r.SetWords(True)
        hits = []
        for i in range(0, len(pcm), 3200):
            if r.AcceptWaveform(pcm[i:i+3200]):
                hits += [(x["word"], round(x["conf"], 2), round(x["start"], 1)) for x in json.loads(r.Result()).get("result", [])]
        hits += [(x["word"], round(x["conf"], 2), round(x["start"], 1)) for x in json.loads(r.FinalResult()).get("result", [])]
        print(len(grammar), f, [h for h in hits if h[0] != "[unk]"])
