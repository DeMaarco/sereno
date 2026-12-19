"""Windows DLL handles shared by the modules that call the Win32 API through ctypes."""
import ctypes


CREATE_NO_WINDOW = 0x08000000


user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
ole32 = ctypes.windll.ole32
kernel32.GetTickCount64.restype = ctypes.c_ulonglong
