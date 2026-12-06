"""Storitev obračuna: iz vrste jemlje končana parkiranja in izračuna ceno po ceniku Marproma.

Lahko teče v več primerkih hkrati; zaradi prefetch=1 vsak naenkrat dobi le eno nalogo, zato hitrejši
primerek obdela več nalog (uravnoteženje obremenitve).

Zagon:  py obracun.py
        py obracun.py --ime B --zamik 3     (drugi, počasnejši primerek)
"""

import argparse
import logging
import math
import os
import time
from datetime import datetime
from typing import Callable

import podatki
import vodilo

log = logging.getLogger("obracun")


def izracunaj(p: dict, cenik: dict) -> dict:
    """Zaračuna se vsaka začeta plačljiva ura (delavnik 6–22, sobota 8–13, nedelja brezplačno)."""
    try:
        prihod, odhod = datetime.fromisoformat(p["prihod"]), datetime.fromisoformat(p["odhod"])
    except (KeyError, TypeError, ValueError):
        raise vodilo.NeveljavnoSporocilo("naloga mora imeti prihod in odhod v obliki LLLL-MM-DDTHH:MM")
    if odhod < prihod:
        raise vodilo.NeveljavnoSporocilo("odhod je pred prihodom")
    trajanje_h = (odhod - prihod).total_seconds() / 3600
    placljive = podatki.placljive_ure(prihod, trajanje_h, cenik)
    zaracunane = math.ceil(placljive - 1e-9)
    return {"trajanje_min": round(trajanje_h * 60), "placljivih_ur": placljive, "zaracunanih_ur": zaracunane,
            "cena_eur": round(zaracunane * cenik["ograjenaParkirisca"]["cenaNaUro"], 2)}


class Obracun:
    def __init__(self, cenik: dict, ime: str, zamik: float = 0.0):
        self.cenik, self.ime, self.zamik = cenik, ime, zamik
        self.obdelanih = 0

    def obdelaj(self, s: dict, _kljuc: str, objavi: Callable[[str, str, dict], None]) -> None:
        if s["tip"] != "obracun":
            raise vodilo.NeveljavnoSporocilo(f"neznan tip naloge: {s['tip']}")
        p = s["podatki"]
        rezultat = izracunaj(p, self.cenik)
        if self.zamik:
            time.sleep(self.zamik)               # počasnejši primerek, za prikaz porazdelitve dela
        self.obdelanih += 1
        log.info("%s: %s min -> %.2f EUR", p.get("registrska"), rezultat["trajanje_min"], rezultat["cena_eur"])
        o = vodilo.sporocilo("obracun", {**{k: p.get(k) for k in ("registrska", "parkirisce", "ime", "prihod", "odhod")}, **rezultat},
                             self.ime)
        o["na"] = s.get("na", s.get("id"))
        objavi(vodilo.OBVESTILA, "", o)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ime", default=f"obracun-{os.getpid()}", help="ime primerka (vidno na strani)")
    ap.add_argument("--zamik", type=float, default=0.0, help="umetna zakasnitev obdelave v sekundah")
    args = ap.parse_args()
    ime = args.ime if args.ime.startswith("obracun") else f"obracun-{args.ime}"
    vodilo.nastavi_belezenje()
    vodilo.zazeni_storitev(vodilo.VRSTA_OBRACUN, Obracun(podatki.nalozi_cenik(), ime, args.zamik).obdelaj, prefetch=1)


if __name__ == "__main__":
    main()
