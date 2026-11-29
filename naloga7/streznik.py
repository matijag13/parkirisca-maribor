"""Strežniški proces: posluša na poimenovani cevi in za aplikacijo izračuna priporočila parkiranja.

Zagon:  py streznik.py
        py streznik.py --zamik-zagona 10    (strežnik se pripravlja 10 s; za preizkus, ko proces ni takoj na voljo)
        py streznik.py --zamik-odgovora 3   (vsak odgovor zamudi 3 s; za preizkus časovne omejitve)
"""

import argparse
import logging
import os
import threading
import time
from datetime import datetime
from multiprocessing.connection import Listener
from typing import Callable, Dict, Optional

import cev
import podatki

log = logging.getLogger("streznik")


class NapakaZahtevka(ValueError):
    pass


# ---- obdelava zahtevkov ---------------------------------------------------

def _zacetek(p: dict) -> datetime:
    try:
        return datetime.strptime(f"{p['datum']} {p['ura']}", "%Y-%m-%d %H:%M")
    except (KeyError, ValueError):
        raise NapakaZahtevka("datum mora biti LLLL-MM-DD, ura pa HH:MM")


def _stevilo(p: dict, kljuc: str, od: float, do: float, privzeto=None) -> float:
    v = p.get(kljuc, privzeto)
    try:
        v = float(v)
    except (TypeError, ValueError):
        raise NapakaZahtevka(f"{kljuc} mora biti število")
    if not od <= v <= do:
        raise NapakaZahtevka(f"{kljuc} mora biti med {od:g} in {do:g}")
    return v


def priporoci(p: dict, cenik: dict) -> dict:
    """Razvrsti ograjena parkirišča za dani cilj in termin.

    Ocena = cena v EUR + vrednost časa hoje (privzeto 0,10 € na minuto) - bonus za polnilnico pri električnem avtu.
    Parkirišča z daljšo hojo od dovoljene so izločena, a jih vrnemo v seznamu »izlocena«.
    """
    zacetek = _zacetek(p)
    trajanje = _stevilo(p, "trajanje_ur", 0.5, 24)
    max_pes = _stevilo(p, "max_pes_min", 1, 60, 15)
    cena_minute = _stevilo(p, "cena_minute_hoje", 0, 2, 0.10)
    lat, lon = _stevilo(p, "lat", -90, 90), _stevilo(p, "lon", -180, 180)
    elektricni = bool(p.get("elektricni", False))

    ure = podatki.placljive_ure(zacetek, trajanje, cenik)
    ustrezna, izlocena = [], []
    for park in podatki.parkirisca(cenik):
        razdalja = podatki.razdalja_m((lat, lon), (park["lat"], park["lon"]))
        pes = podatki.minut_peske(razdalja)
        cena = round(ure * park["cena_na_uro"], 2)
        bonus = 1.0 if elektricni and park["mesta_ev"] else 0.0
        zapis = {"id": park["id"], "ime": park["ime"], "razdalja_m": round(razdalja), "pes_minut": pes, "cena_eur": cena,
                 "mesta": park["stevilo_mest"], "mesta_ev": park["mesta_ev"],
                 "ocena": round(cena + 2 * pes * cena_minute - bonus, 2)}   # hoja tja in nazaj
        (ustrezna if pes <= max_pes else izlocena).append(zapis)
    ustrezna.sort(key=lambda z: z["ocena"])
    return {"placljivih_ur": ure, "placljivo": podatki.opisi_placljivost(cenik), "priporocila": ustrezna,
            "izlocena": sorted(izlocena, key=lambda z: z["pes_minut"])}


def cenik_dneva(p: dict, cenik: dict) -> dict:
    """Za izbrani dan in uro prihoda: cena za 1–8 ur parkiranja (pokaže, kdaj se parkiranje splača podaljšati)."""
    zacetek = _zacetek(p)
    cena_h = cenik["ograjenaParkirisca"]["cenaNaUro"]
    vrstice = []
    for ure in range(1, 9):
        placljive = podatki.placljive_ure(zacetek, ure, cenik)
        vrstice.append({"ur": ure, "placljivih_ur": placljive, "cena_eur": round(placljive * cena_h, 2)})
    return {"dan": ["ponedeljek", "torek", "sreda", "četrtek", "petek", "sobota", "nedelja"][zacetek.weekday()], "vrstice": vrstice}


OBDELAVA: Dict[str, Callable[[dict, dict], dict]] = {
    "ping": lambda p, c: {"pid": os.getpid(), "cas": datetime.now().isoformat(timespec="seconds")},
    "priporoci": priporoci,
    "cenik_dneva": cenik_dneva,
}


def obdelaj(zahtevek: object, cenik: dict) -> dict:
    """En zahtevek -> en odgovor. Napačen zahtevek nikoli ne podre strežnika, ampak vrne odgovor z napako."""
    if not isinstance(zahtevek, dict):
        return {"id": None, "ok": False, "koda": "NEVELJAVEN_ZAHTEVEK", "napaka": "zahtevek mora biti slovar"}
    id_ = zahtevek.get("id")
    fn = OBDELAVA.get(zahtevek.get("tip"))
    if fn is None:
        return {"id": id_, "ok": False, "koda": "NEZNAN_TIP", "napaka": f"neznan tip zahtevka: {zahtevek.get('tip')!r}"}
    zacetek = time.perf_counter()
    try:
        rezultat = fn(zahtevek.get("podatki") or {}, cenik)
    except NapakaZahtevka as e:
        return {"id": id_, "ok": False, "koda": "NEVELJAVEN_ZAHTEVEK", "napaka": str(e)}
    return {"id": id_, "ok": True, "rezultat": rezultat, "trajanje_ms": round((time.perf_counter() - zacetek) * 1000, 1)}


# ---- strežnik --------------------------------------------------------------

class Streznik:
    def __init__(self, naslov: str = cev.NASLOV, cenik: Optional[dict] = None, zamik_odgovora: float = 0.0):
        self.naslov = naslov
        self.cenik = cenik or podatki.nalozi_cenik()
        self.zamik_odgovora = zamik_odgovora
        self.ustavljen = threading.Event()
        self.listener: Optional[Listener] = None

    def _odjemalec(self, povezava) -> None:
        """Ena povezava (en odjemalec): bere zahtevke, dokler odjemalec ne zapre cevi."""
        with povezava:
            while not self.ustavljen.is_set():
                try:
                    zahtevek = povezava.recv()
                except (EOFError, OSError):
                    return                      # odjemalec je zaprl cev
                except Exception:               # npr. sporočilo, ki se ga ne da prebrati
                    zahtevek = None
                if self.zamik_odgovora:
                    time.sleep(self.zamik_odgovora)
                try:
                    povezava.send(obdelaj(zahtevek, self.cenik))
                except (EOFError, OSError):
                    return

    def zazeni(self) -> None:
        if cev.DRUZINA == "AF_UNIX" and os.path.exists(self.naslov):
            os.unlink(self.naslov)              # ostanek prejšnjega zagona
        self.listener = Listener(self.naslov, family=cev.DRUZINA, authkey=cev.KLJUC)
        log.info("poslušam na %s", self.naslov)
        while not self.ustavljen.is_set():
            try:
                povezava = self.listener.accept()
            except OSError:
                if self.ustavljen.is_set():
                    break
                continue
            except Exception as e:              # napačen ključ ipd.: tujega odjemalca zavrnemo
                log.warning("povezava zavrnjena: %s", e)
                continue
            threading.Thread(target=self._odjemalec, args=(povezava,), daemon=True).start()

    def ustavi(self) -> None:
        self.ustavljen.set()
        if self.listener:
            self.listener.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zamik-zagona", type=float, default=0, help="sekunde čakanja pred odprtjem cevi")
    ap.add_argument("--zamik-odgovora", type=float, default=0, help="umetna zakasnitev vsakega odgovora (s)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s", datefmt="%H:%M:%S")
    if args.zamik_zagona:
        log.info("pripravljam se %s s ...", args.zamik_zagona)
        time.sleep(args.zamik_zagona)
    s = Streznik(zamik_odgovora=args.zamik_odgovora)
    # accept() na Windows ne reagira na Ctrl+C, zato teče v ločeni niti, glavna nit pa le čaka
    threading.Thread(target=s.zazeni, daemon=True).start()
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("ustavljam")
        s.ustavi()


if __name__ == "__main__":
    main()
