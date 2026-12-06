"""Zažene vse dele naenkrat: storitev zasedenosti, dva primerka obračuna (B je počasnejši) in spletno aplikacijo.

Zagon:  py zazeni.py        -> http://127.0.0.1:8000   (Ctrl+C ustavi vse)
"""

import subprocess
import sys
import time
from pathlib import Path

MAPA = Path(__file__).resolve().parent
DELI = [
    ["zasedenost.py"],
    ["obracun.py", "--ime", "A"],
    ["obracun.py", "--ime", "B", "--zamik", "3"],
    ["app.py"],
]


def main() -> None:
    procesi = [subprocess.Popen([sys.executable, *d], cwd=MAPA) for d in DELI]
    try:
        while all(p.poll() is None for p in procesi):
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        for p in procesi:
            p.terminate()
        for p in procesi:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
