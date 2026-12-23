"""Skrbi za ažurnost: vsak vir ima interval; zapadle vire osveži nit v ozadju in vsak obisk strani."""

import logging
import threading
import time
from datetime import datetime
from typing import Callable, Dict, List, Optional, Tuple

from baza import Baza

log = logging.getLogger("osvezevanje")


class Osvezevalnik:
    def __init__(self, baza: Baza):
        self.baza = baza
        self.viri: Dict[str, Callable[[], int]] = {}
        self._tece: set = set()
        self._kljuc = threading.Lock()
        self._ustavi = threading.Event()
        self.ob_osvezitvi: Optional[Callable[[str, bool, str], None]] = None   # npr. objava dogodka na vodilo

    def dodaj(self, ime: str, tehnologija: str, opis: str, interval_s: int, fn: Callable[[], int]) -> None:
        self.baza.registriraj_vir(ime, tehnologija, opis, interval_s)
        self.viri[ime] = fn

    def osvezi(self, ime: str) -> Tuple[bool, str]:
        """Osveži en vir; napaka se zapiše v bazo, stari podatki pa ostanejo (aplikacija dela naprej)."""
        with self._kljuc:
            if ime in self._tece:
                return False, "osveževanje že teče"
            self._tece.add(ime)
        try:
            zapisov = self.viri[ime]()
            self.baza.zabelezi_vir(ime, None, zapisov)
            izid = (True, f"{zapisov} zapisov")
        except Exception as e:                      # vir je zunanji: napako zapišemo, ne podremo aplikacije
            log.warning("vir %s: %s", ime, e)
            self.baza.zabelezi_vir(ime, f"{type(e).__name__}: {e}")
            izid = (False, str(e))
        finally:
            with self._kljuc:
                self._tece.discard(ime)
        if self.ob_osvezitvi:
            try:
                self.ob_osvezitvi(ime, *izid)
            except Exception as e:                  # obvestilo ni bistveno: osvežitev je uspela ne glede na to
                log.warning("obvestilo o osvežitvi %s: %s", ime, e)
        return izid

    def zapadli(self) -> List[str]:
        zdaj = datetime.now()
        rezultat = []
        for v in self.baza.viri():
            if v["ime"] not in self.viri:
                continue
            zadnja = v["zadnja_osvezitev"]
            # po napaki poskusimo znova najkasneje čez 2 minuti, ne šele po celem intervalu
            interval = v["interval_s"] if v["stanje"] == "ok" else min(v["interval_s"], 120)
            if not zadnja or (zdaj - datetime.fromisoformat(zadnja)).total_seconds() >= interval:
                rezultat.append(v["ime"])
        return rezultat

    def osvezi_zapadle(self, v_ozadju: bool = True) -> List[str]:
        imena = self.zapadli()
        for ime in imena:
            if v_ozadju:
                threading.Thread(target=self.osvezi, args=(ime,), daemon=True).start()
            else:
                self.osvezi(ime)
        return imena

    def zazeni(self, korak_s: float = 30) -> None:
        def zanka():
            while not self._ustavi.is_set():
                self.osvezi_zapadle(v_ozadju=True)
                self._ustavi.wait(korak_s)
        threading.Thread(target=zanka, daemon=True, name="osvezevanje").start()

    def ustavi(self) -> None:
        self._ustavi.set()
