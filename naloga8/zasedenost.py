"""Storitev zasedenosti: prejema dogodke prihodov in odhodov, vodi zasedenost parkirišč in o vsaki spremembi
obvesti vse spletne strani. Ob odhodu vozila pošlje nalogo v vrsto za obračun.

Zagon:  py zasedenost.py
"""

import json
import logging
import re
import threading
from collections import deque
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Optional

import podatki
import vodilo

log = logging.getLogger("zasedenost")

STANJE = Path(__file__).resolve().parent / "data" / "zasedenost.json"
OPOZORILO_PRI = 0.9          # pri 90 % zasedenosti pošljemo opozorilo
REGISTRSKA = re.compile(r"^[A-ZČŠŽ0-9][A-ZČŠŽ0-9 -]{2,11}$")


def normaliziraj(registrska: object) -> str:
    r = " ".join(str(registrska or "").upper().replace("-", " ").split())
    if not REGISTRSKA.match(r):
        raise vodilo.NeveljavnoSporocilo(f"neveljavna registrska številka: {registrska!r}")
    return r


def _cas(p: dict) -> str:
    try:
        return datetime.fromisoformat(str(p.get("cas"))).isoformat(timespec="minutes")
    except ValueError:
        raise vodilo.NeveljavnoSporocilo("cas mora biti v obliki LLLL-MM-DDTHH:MM")


class Zasedenost:
    """Stanje parkirišč. Vsak dogodek obdela enkrat: že videne ID-je sporočil (ponovna dostava) preskoči."""

    def __init__(self, cenik: dict, pot: Optional[Path] = STANJE, ime: str = "zasedenost"):
        self.ime = ime
        self.pot = pot
        self.parkirisca: Dict[str, dict] = {p["id"]: {"id": p["id"], "ime": p["ime"], "mest": p["stevilo_mest"], "vozila": {}}
                                            for p in podatki.parkirisca(cenik)}
        self.obdelani: deque = deque(maxlen=2000)
        self._kljucavnica = threading.Lock()
        if pot and Path(pot).exists():
            shranjeno = json.loads(Path(pot).read_text(encoding="utf-8"))
            for pid, vozila in shranjeno.get("vozila", {}).items():
                if pid in self.parkirisca:
                    self.parkirisca[pid]["vozila"] = vozila
            self.obdelani.extend(shranjeno.get("obdelani", []))

    def _shrani(self) -> None:
        if self.pot:
            Path(self.pot).parent.mkdir(exist_ok=True)
            vsebina = {"vozila": {pid: p["vozila"] for pid, p in self.parkirisca.items()}, "obdelani": list(self.obdelani)}
            Path(self.pot).write_text(json.dumps(vsebina, ensure_ascii=False, indent=1), encoding="utf-8")

    def posnetek(self) -> dict:
        return {"parkirisca": [{"id": p["id"], "ime": p["ime"], "mest": p["mest"], "zasedeno": len(p["vozila"]),
                                "vozila": [{"registrska": r, "prihod": c} for r, c in sorted(p["vozila"].items(), key=lambda x: x[1])]}
                               for p in self.parkirisca.values()]}

    def _kje(self, registrska: str) -> Optional[str]:
        return next((pid for pid, p in self.parkirisca.items() if registrska in p["vozila"]), None)

    def obdelaj(self, s: dict, kljuc: str, objavi: Callable[[str, str, dict], None]) -> None:
        with self._kljucavnica:
            if s.get("id") in self.obdelani:
                log.info("sporočilo %s je že obdelano (ponovna dostava), preskočim", s.get("id"))
                return
            obvestila = self._dogodek(s)
            if s.get("id"):
                self.obdelani.append(s["id"])
            self._shrani()
        for izmenjava, k, o in obvestila:
            objavi(izmenjava, k, o)

    def _obvestilo(self, tip: str, podatki_: dict, na: str = "") -> tuple:
        o = vodilo.sporocilo(tip, podatki_, self.ime)
        if na:
            o["na"] = na                         # na katero sporočilo se obvestilo nanaša
        return (vodilo.OBVESTILA, "", o)

    def _dogodek(self, s: dict) -> List[tuple]:
        tip, p, sid = s["tip"], s["podatki"], s.get("id", "")
        if tip == "stanje.zahteva":
            return [self._obvestilo("stanje", self.posnetek(), sid)]
        if tip not in ("vozilo.prihod", "vozilo.odhod"):
            raise vodilo.NeveljavnoSporocilo(f"neznan tip dogodka: {tip}")

        registrska = normaliziraj(p.get("registrska"))
        cas = _cas(p)
        pid = p.get("parkirisce")
        if pid not in self.parkirisca:
            raise vodilo.NeveljavnoSporocilo(f"neznano parkirišče: {pid!r}")
        park = self.parkirisca[pid]

        if tip == "vozilo.prihod":
            drugje = self._kje(registrska)
            if drugje:
                return [self._obvestilo("zavrnjeno", {"registrska": registrska, "razlog": f"vozilo je že parkirano ({self.parkirisca[drugje]['ime']})"}, sid)]
            if len(park["vozila"]) >= park["mest"]:
                return [self._obvestilo("zavrnjeno", {"registrska": registrska, "razlog": f"{park['ime']} je polno"}, sid)]
            park["vozila"][registrska] = cas
            izhod = [self._obvestilo("prihod", {"registrska": registrska, "parkirisce": pid, "ime": park["ime"], "cas": cas}, sid),
                     self._obvestilo("stanje", self.posnetek(), sid)]
            zasedeno = len(park["vozila"]) / park["mest"]
            if zasedeno >= OPOZORILO_PRI:
                izhod.append(self._obvestilo("opozorilo", {"parkirisce": pid, "ime": park["ime"], "prostih": park["mest"] - len(park["vozila"]),
                                                           "zasedenost": round(100 * zasedeno)}, sid))
            return izhod

        # vozilo.odhod
        prihod = park["vozila"].pop(registrska, None)
        if prihod is None:
            return [self._obvestilo("zavrnjeno", {"registrska": registrska, "razlog": f"vozila ni na parkirišču {park['ime']}"}, sid)]
        if cas < prihod:
            park["vozila"][registrska] = prihod
            return [self._obvestilo("zavrnjeno", {"registrska": registrska, "razlog": "odhod je pred prihodom"}, sid)]
        naloga = vodilo.sporocilo("obracun", {"registrska": registrska, "parkirisce": pid, "ime": park["ime"], "prihod": prihod, "odhod": cas}, self.ime)
        naloga["na"] = sid
        return [("", vodilo.VRSTA_OBRACUN, naloga),          # privzeta izmenjava = neposredno v vrsto (direct)
                self._obvestilo("odhod", {"registrska": registrska, "parkirisce": pid, "ime": park["ime"], "cas": cas}, sid),
                self._obvestilo("stanje", self.posnetek(), sid)]


def main() -> None:
    vodilo.nastavi_belezenje()
    z = Zasedenost(podatki.nalozi_cenik())
    # ob (ponovni) povezavi vsem stranem pošljemo trenutno stanje
    vodilo.zazeni_storitev(vodilo.VRSTA_ZASEDENOST, z.obdelaj,
                           ob_povezavi=lambda objavi: objavi(*z._obvestilo("stanje", z.posnetek())))


if __name__ == "__main__":
    main()
