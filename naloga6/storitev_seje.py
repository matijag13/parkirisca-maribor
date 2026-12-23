"""Storitev parkirnih sej: prek vodila RabbitMQ prejema začetke in konce parkiranja, jih zapiše v bazo in
o vsaki spremembi obvesti vse odprte strani. Ob koncu parkiranja pošlje nalogo v vrsto za obračun.

Zasedenost parkirišč Marprom ne objavlja; aplikacija zato pokaže, koliko njenih uporabnikov trenutno parkira
na posameznem parkirišču (to je podatek aplikacije, ne prava zasedenost).

Zagon:  py storitev_seje.py
"""

import logging
import re
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable, List, Optional

import okolje
import vodilo
from baza import Baza, zdaj

log = logging.getLogger("seje")
MAPA = Path(__file__).resolve().parent
REGISTRSKA = re.compile(r"^[A-ZČŠŽ0-9][A-ZČŠŽ0-9 -]{2,11}$")


def normaliziraj(registrska: object) -> str:
    r = " ".join(str(registrska or "").upper().replace("-", " ").split())
    if not REGISTRSKA.match(r):
        raise vodilo.NeveljavnoSporocilo(f"neveljavna registrska številka: {registrska!r}")
    return r


def _cas(v: object, polje: str) -> str:
    try:
        return datetime.fromisoformat(str(v)).isoformat(timespec="minutes")
    except ValueError:
        raise vodilo.NeveljavnoSporocilo(f"{polje} mora biti v obliki LLLL-MM-DDTHH:MM")


class StoritevSej:
    def __init__(self, baza: Baza, ime: str = "seje"):
        self.baza = baza
        self.ime = ime
        self.obdelani: deque = deque(maxlen=2000)      # ID-ji že obdelanih sporočil (ponovna dostava)
        self._kljucavnica = threading.Lock()

    # ---- pomožno -----------------------------------------------------------
    def seja(self, id_: str) -> Optional[dict]:
        r = self.baza.vrstice("SELECT * FROM seja WHERE id=?", (id_,))
        return r[0] if r else None

    def _za_vse(self, id_: str) -> dict:
        """Podatki seje za skupni kanal. Obvestila dobijo vsi, zato pri seji iz mobilne aplikacije ni osebnih podatkov."""
        s = self.seja(id_)
        return {k: s[k] for k in ("id", "parkirisce_id", "stanje")} | {"zasebna": True} if s["lastnik"] else s

    def zasedenost(self) -> dict:
        vrstice = self.baza.vrstice("SELECT parkirisce_id, parkirisce, COUNT(*) AS n FROM seja WHERE stanje='aktivna' "
                                    "GROUP BY parkirisce_id ORDER BY n DESC")
        return {"parkirisca": vrstice, "skupaj": sum(v["n"] for v in vrstice)}

    def _obvestilo(self, tip: str, podatki: dict, na: str = "") -> tuple:
        o = vodilo.sporocilo(tip, podatki, self.ime)
        if na:
            o["na"] = na
        return (vodilo.OBVESTILA, "", o)

    # ---- obdelava ----------------------------------------------------------
    def obdelaj(self, s: dict, _kljuc: str, objavi: Callable[[str, str, dict], None]) -> None:
        with self._kljucavnica:
            if s.get("id") in self.obdelani:
                log.info("sporočilo %s je že obdelano (ponovna dostava), preskočim", s.get("id"))
                return
            izhod = self._dogodek(s)
            if s.get("id"):
                self.obdelani.append(s["id"])
        for izmenjava, kljuc, o in izhod:
            objavi(izmenjava, kljuc, o)

    def _dogodek(self, s: dict) -> List[tuple]:
        tip, p, sid = s["tip"], s["podatki"], s.get("id", "")
        id_ = str(p.get("seja_id") or "")
        if not id_:
            raise vodilo.NeveljavnoSporocilo("manjka seja_id")

        if tip == "seja.zacetek":
            registrska = normaliziraj(p.get("registrska"))
            zacetek = _cas(p.get("zacetek"), "zacetek")
            if not p.get("parkirisce_id") or not p.get("parkirisce"):
                raise vodilo.NeveljavnoSporocilo("manjka parkirišče")
            if self.seja(id_):
                return []
            aktivna = self.baza.vrstice("SELECT parkirisce FROM seja WHERE registrska=? AND stanje='aktivna'", (registrska,))
            if aktivna:
                return [self._obvestilo("seja.zavrnjena", {"seja_id": id_, "razlog": "vozilo s to registrsko že parkira"}, sid)]
            self.baza.izvedi("INSERT INTO seja (id, parkirisce_id, parkirisce, registrska, zacetek, stanje, cena_na_uro, placljivost, posodobljeno, lastnik, cena_znana) "
                             "VALUES (?,?,?,?,?, 'aktivna', ?,?,?,?,?)",
                             (id_, p["parkirisce_id"], p["parkirisce"], registrska, zacetek, float(p.get("cena_na_uro") or 0),
                              p.get("placljivost"), zdaj(), p.get("lastnik"), int(p.get("cena_znana", True))))
            return [self._obvestilo("seja", self._za_vse(id_), sid), self._obvestilo("zasedenost", self.zasedenost(), sid)]

        if tip == "seja.konec":
            seja = self.seja(id_)
            if not seja:
                return [self._obvestilo("seja.zavrnjena", {"seja_id": id_, "razlog": "seja ne obstaja"}, sid)]
            if seja["stanje"] != "aktivna":
                return []                                  # že zaključena (npr. dvojni klik)
            konec = _cas(p.get("konec"), "konec")
            if konec < seja["zacetek"]:
                return [self._obvestilo("seja.zavrnjena", {"seja_id": id_, "razlog": "konec je pred začetkom"}, sid)]
            self.baza.izvedi("UPDATE seja SET konec=?, stanje='zakljucena', posodobljeno=? WHERE id=?", (konec, zdaj(), id_))
            seja = self.seja(id_)
            naloga = vodilo.sporocilo("obracun", {k: seja[k] for k in ("registrska", "parkirisce", "zacetek", "konec", "cena_na_uro", "placljivost")}
                                      | {"seja_id": id_}, self.ime)
            naloga["na"] = sid
            return [("", vodilo.VRSTA_OBRACUN, naloga),           # privzeta izmenjava = neposredno v vrsto
                    self._obvestilo("seja", self._za_vse(id_), sid), self._obvestilo("zasedenost", self.zasedenost(), sid)]

        if tip == "seja.obracunana":
            seja = self.seja(id_)
            if not seja:
                raise vodilo.NeveljavnoSporocilo(f"obračun za neznano sejo {id_}")
            try:
                cena, ure, minut = float(p["cena_eur"]), float(p["placljivih_ur"]), int(p["trajanje_min"])
            except (KeyError, TypeError, ValueError):
                raise vodilo.NeveljavnoSporocilo("obračun mora imeti cena_eur, placljivih_ur in trajanje_min")
            self.baza.izvedi("UPDATE seja SET stanje='obracunana', cena_eur=?, placljivih_ur=?, trajanje_min=?, obracunal=?, posodobljeno=? WHERE id=?",
                             (cena, ure, minut, s.get("vir") or "obracun", zdaj(), id_))
            return [self._obvestilo("seja", self._za_vse(id_), sid)]

        raise vodilo.NeveljavnoSporocilo(f"neznan tip dogodka: {tip}")


def main() -> None:
    vodilo.nastavi_belezenje()
    (MAPA / "data").mkdir(exist_ok=True)
    s = StoritevSej(Baza(okolje.pot_baze()))
    vodilo.zazeni_storitev(vodilo.VRSTA_SEJE, s.obdelaj, utrip={"ime": "seje", "opis": "storitev parkirnih sej"},
                           ob_povezavi=lambda objavi: objavi(*s._obvestilo("zasedenost", s.zasedenost())))


if __name__ == "__main__":
    main()
