"""Storitev obračuna: iz vrste jemlje končana parkiranja in izračuna ceno (enak izračun kot v načrtu:
plačljive ure po času plačljivosti parkirišča × cena na uro).

Lahko teče v več primerkih; zaradi prefetch=1 vsak naenkrat dobi le eno nalogo, zato hitrejši primerek obdela
več nalog (uravnoteženje obremenitve). Sporočila, ki jih ni mogoče obdelati, gredo v vrsto napak (DLQ).

Zagon:  py obracun.py --ime A
        py obracun.py --ime B --zamik 3     (počasnejši primerek)
"""

import argparse
import json
import logging
import os
import time
from datetime import datetime
from typing import Callable

import nacrt
import vodilo

log = logging.getLogger("obracun")


def izracunaj(p: dict) -> dict:
    try:
        zacetek, konec = datetime.fromisoformat(p["zacetek"]), datetime.fromisoformat(p["konec"])
        cena_na_uro = float(p.get("cena_na_uro") or 0)
        placljivost = json.loads(p["placljivost"]) if isinstance(p.get("placljivost"), str) and p["placljivost"] else p.get("placljivost")
    except (KeyError, TypeError, ValueError):
        raise vodilo.NeveljavnoSporocilo("naloga mora imeti zacetek, konec (LLLL-MM-DDTHH:MM) in cena_na_uro")
    if konec < zacetek:
        raise vodilo.NeveljavnoSporocilo("konec je pred začetkom")
    trajanje_h = (konec - zacetek).total_seconds() / 3600
    ure = nacrt.placljive_ure(zacetek, trajanje_h, placljivost) if trajanje_h > 0 else 0.0
    return {"trajanje_min": round(trajanje_h * 60), "placljivih_ur": ure, "cena_eur": round(ure * cena_na_uro, 2)}


class Obracun:
    def __init__(self, ime: str, zamik: float = 0.0):
        self.ime, self.zamik = ime, zamik
        self.obdelanih = 0

    def obdelaj(self, s: dict, _kljuc: str, objavi: Callable[[str, str, dict], None]) -> None:
        if s["tip"] != "obracun":
            raise vodilo.NeveljavnoSporocilo(f"neznan tip naloge: {s['tip']}")
        p = s["podatki"]
        if not p.get("seja_id"):
            raise vodilo.NeveljavnoSporocilo("naloga nima seja_id")
        rezultat = izracunaj(p)
        if self.zamik:
            time.sleep(self.zamik)
        self.obdelanih += 1
        log.info("%s: %s min -> %.2f EUR", p.get("registrska"), rezultat["trajanje_min"], rezultat["cena_eur"])
        o = vodilo.sporocilo("seja.obracunana", {"seja_id": p["seja_id"], **rezultat}, self.ime)
        o["na"] = s.get("na", s.get("id"))
        objavi(vodilo.DOGODKI, "seja.obracunana", o)      # storitev sej zapiše ceno in obvesti strani


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ime", default=str(os.getpid()), help="ime primerka (vidno na strani)")
    ap.add_argument("--zamik", type=float, default=0.0, help="umetna zakasnitev obdelave v sekundah")
    args = ap.parse_args()
    ime = f"obracun-{args.ime}"
    vodilo.nastavi_belezenje()
    vodilo.zazeni_storitev(vodilo.VRSTA_OBRACUN, Obracun(ime, args.zamik).obdelaj, prefetch=1,
                           utrip={"ime": ime, "opis": "obračun parkiranja"})


if __name__ == "__main__":
    main()
