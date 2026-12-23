"""Poslušalec toka gRPC: kliče TokSprememb (pretakanje na strani strežnika) storitve MBajk in vsako spremembo
števila koles zapiše v bazo ter objavi kot dogodek »mbajk.sprememba« (prek vodila do vseh odprtih strani).

Celoten seznam postaj se še vedno osvežuje periodično (vir »mbajk«); tok poskrbi, da se spremembe pokažejo sproti.
"""

import logging
import threading
from datetime import datetime
from typing import Callable, Optional

import grpc

from baza import Baza, zdaj

log = logging.getLogger("mbajk-tok")


class PoslusalecMBajk:
    def __init__(self, baza: Baza, stub, objavi: Callable[[dict], None], interval_s: float = 30):
        self.baza, self.stub, self.objavi, self.interval_s = baza, stub, objavi, interval_s
        self.ustavljen = threading.Event()
        self.povezan = False
        self.sprememb = 0
        self.zadnja: Optional[str] = None
        self.napaka: Optional[str] = None
        self._klic = None

    def stanje(self) -> dict:
        return {"povezan": self.povezan, "sprememb": self.sprememb, "zadnja": self.zadnja, "napaka": self.napaka}

    def _zapisi(self, s) -> dict:
        p = s.postaja
        posodobljeno = datetime.fromtimestamp(p.posodobljeno).isoformat(timespec="seconds") if p.posodobljeno else zdaj()
        self.baza.izvedi("UPDATE mbajk_postaja SET kolesa=?, prosta_mesta=?, deluje=?, posodobljeno=? WHERE id=?",
                         (p.kolesa, p.prosta_mesta, int(p.deluje), posodobljeno, p.id))
        self.baza.izvedi("INSERT OR REPLACE INTO mbajk_zgodovina VALUES (?,?,?)", (zdaj(), p.id, p.kolesa))
        return {"id": p.id, "ime": p.ime, "kolesa": p.kolesa, "prej_kolesa": s.prej_kolesa, "prosta_mesta": p.prosta_mesta,
                "deluje": p.deluje, "lat": p.lat, "lon": p.lon}

    def _zanka(self) -> None:
        from stubs import pb
        zamik = 2.0
        while not self.ustavljen.is_set():
            try:
                self._klic = self.stub.TokSprememb(pb.TokZahtevek(interval_s=self.interval_s))
                self.povezan, self.napaka = True, None
                zamik = 2.0
                for s in self._klic:
                    podatki = self._zapisi(s)
                    self.sprememb += 1
                    self.zadnja = zdaj()
                    self.objavi(podatki)
            except grpc.RpcError as e:
                if self.ustavljen.is_set():
                    break
                self.napaka = e.details() or e.code().name
            self.povezan = False
            self.ustavljen.wait(zamik)                  # storitev ni dosegljiva: poskusimo znova
            zamik = min(zamik * 2, 60)

    def zazeni(self) -> None:
        threading.Thread(target=self._zanka, daemon=True, name="mbajk-tok").start()

    def ustavi(self) -> None:
        self.ustavljen.set()
        if self._klic is not None:
            self._klic.cancel()
