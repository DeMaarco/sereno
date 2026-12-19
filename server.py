"""Starts Sereno's panel: python server.py (what "Iniciar panel.bat" runs).

The code lives in the sereno/ package; this file stays so the .bat files, the instructions and any shortcut that
runs server.py keep working. `python server.py --permitir IP` / `--quitar IP` edit the allowed devices.
"""
from sereno.app import main

if __name__ == "__main__":
    main()
