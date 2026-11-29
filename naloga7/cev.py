"""Skupni del odjemalca in strežnika: naslov poimenovane cevi in oblika sporočil.

Na Windows je to prava poimenovana cev (\\\\.\\pipe\\ime), ki jo multiprocessing.connection ustvari s
CreateNamedPipe. Na Linuxu/macOS te vrste cevi ni, zato se ista koda poveže prek vtičnice Unix (AF_UNIX),
ki se prav tako pojavi kot datoteka; vmesnik (Listener/Client, send/recv) ostane enak.

Sporočilo je slovar (pošlje se kot serializiran Python objekt):
    zahtevek: {"id": "...", "tip": "ping" | "priporoci" | "cenik_dneva", "podatki": {...}}
    odgovor:  {"id": "...", "ok": True,  "rezultat": {...}, "trajanje_ms": 3}
              {"id": "...", "ok": False, "napaka": "...", "koda": "NEVELJAVEN_ZAHTEVEK"}
"""

import os
import sys
import tempfile
from pathlib import Path

IME = os.environ.get("CEV_IME", "parkirisca-maribor")
# skupni ključ: obe strani se ob povezavi preverita (HMAC), tuj proces se ne more pogovarjati s strežnikom
KLJUC = os.environ.get("CEV_KLJUC", "tids-parkirisca").encode()

if sys.platform == "win32":
    DRUZINA = "AF_PIPE"
    NASLOV = rf"\\.\pipe\{IME}"
else:
    DRUZINA = "AF_UNIX"
    NASLOV = str(Path(tempfile.gettempdir()) / f"{IME}.sock")


def naslov(ime: str = IME) -> str:
    return rf"\\.\pipe\{ime}" if DRUZINA == "AF_PIPE" else str(Path(tempfile.gettempdir()) / f"{ime}.sock")
