"""Odjemalec poimenovane cevi z obravnavo napak: ponovni poskusi, časovna omejitev, ponovna povezava."""

import itertools
import threading
import time
from multiprocessing.connection import Client
from typing import Optional

import cev


class CevNiNaVoljo(ConnectionError):
    """Strežniškega procesa ni (še ni zagnan ali se je ustavil)."""


class CasovnaOmejitev(TimeoutError):
    """Strežnik je povezan, a ni odgovoril pravočasno."""


class NapakaStreznika(RuntimeError):
    """Strežnik je odgovoril z napako (npr. neveljaven zahtevek)."""

    def __init__(self, koda: str, sporocilo: str):
        super().__init__(sporocilo)
        self.koda = koda


class OdjemalecCevi:
    def __init__(self, naslov: str = cev.NASLOV, casovna_omejitev: float = 5.0, poskusi: int = 3, zamik: float = 0.3):
        self.naslov = naslov
        self.casovna_omejitev = casovna_omejitev
        self.poskusi = poskusi
        self.zamik = zamik
        self._povezava = None
        self._kljucavnica = threading.Lock()     # ena povezava, en zahtevek naenkrat
        self._stevec = itertools.count(1)

    def _zapri(self) -> None:
        if self._povezava is not None:
            try:
                self._povezava.close()
            except OSError:
                pass
        self._povezava = None

    def zahteva(self, tip: str, podatki: Optional[dict] = None, poskusi: Optional[int] = None,
                casovna_omejitev: Optional[float] = None) -> dict:
        """Pošlje zahtevek in vrne rezultat. Ob prekinjeni ali manjkajoči cevi se poveže znova (do `poskusi`-krat)."""
        poskusi = poskusi or self.poskusi
        omejitev = casovna_omejitev or self.casovna_omejitev
        zahtevek = {"id": f"z{next(self._stevec)}", "tip": tip, "podatki": podatki or {}}
        zadnja: Optional[Exception] = None
        with self._kljucavnica:
            for poskus in range(poskusi):
                try:
                    if self._povezava is None:
                        self._povezava = Client(self.naslov, family=cev.DRUZINA, authkey=cev.KLJUC)
                    self._povezava.send(zahtevek)
                    if not self._povezava.poll(omejitev):
                        # odgovor bo morda prišel kasneje; povezavo zapremo, da ga ne preberemo pri naslednjem zahtevku
                        self._zapri()
                        raise CasovnaOmejitev(f"strežnik ni odgovoril v {omejitev:g} s")
                    odgovor = self._povezava.recv()
                except CasovnaOmejitev:
                    raise
                except (OSError, EOFError) as e:     # cevi ni, ali se je strežnik vmes ustavil
                    zadnja = e
                    self._zapri()
                    if poskus < poskusi - 1:
                        time.sleep(self.zamik * 2 ** poskus)
                    continue
                if odgovor.get("id") != zahtevek["id"]:
                    self._zapri()
                    raise NapakaStreznika("NAPACEN_ODGOVOR", "odgovor ne pripada zahtevku")
                if not odgovor.get("ok"):
                    raise NapakaStreznika(odgovor.get("koda", "NAPAKA"), odgovor.get("napaka", "neznana napaka"))
                return odgovor
        raise CevNiNaVoljo(f"strežniški proces ni na voljo ({type(zadnja).__name__})")

    def zapri(self) -> None:
        with self._kljucavnica:
            self._zapri()
