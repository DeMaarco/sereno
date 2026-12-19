"""The PC's microphone through winmm (no extra packages): 16 kHz mono in 100 ms chunks, and which device to use."""
import ctypes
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


def rms_db(pcm):
    import numpy
    a = numpy.frombuffer(pcm, dtype=numpy.int16).astype(numpy.float32) / 32768.0
    return float(10 * numpy.log10(numpy.mean(a * a) + 1e-10)) if len(a) else -100.0
