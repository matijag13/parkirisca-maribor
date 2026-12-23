"""Računski proces: posluša na poimenovani cevi in za spletno aplikacijo izračuna načrt parkiranja.

Aplikacija zbere podatke (parkirišča, postaje MBajk, vreme, peš poti iz OpenRouteService), jih pošlje po cevi,
ta proces pa jih razvrsti (nacrt.nacrtuj) in vrne možnosti. Izračun je tako ločen od spletnega strežnika.

Zagon:  py racunski_streznik.py
        py racunski_streznik.py --zamik-odgovora 6    (za preizkus časovne omejitve)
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
import nacrt

log = logging.getLogger("racunski")
ZAGNAN = datetime.now().isoformat(timespec="seconds")


class NapakaZahtevka(ValueError):
    pass


def _nacrt(p: dict) -> dict:
    try:
        cilj = (float(p["cilj"][0]), float(p["cilj"][1]))
        zacetek = datetime.fromisoformat(p["zacetek"])
        trajanje = float(p["trajanje_ur"])
    except (KeyError, TypeError, ValueError, IndexError):
        raise NapakaZahtevka("zahtevek potrebuje cilj [lat, lon], zacetek (ISO) in trajanje_ur")
    if not 0.5 <= trajanje <= 24:
        raise NapakaZahtevka("trajanje_ur mora biti med 0,5 in 24")
    moznosti = nacrt.nacrtuj(cilj, zacetek, trajanje, p.get("parkirisca") or [], p.get("postaje") or [], p.get("placljivost"),
                             bool(p.get("elektricni")), int(p.get("max_hoje_min", 15)), bool(p.get("dez")),
                             p.get("hoja_pot"), p.get("polnilnice"))
    return {"moznosti": moznosti[: int(p.get("najvec", 8))], "vseh": len(moznosti)}


OBDELAVA: Dict[str, Callable[[dict], dict]] = {
    "ping": lambda p: {"pid": os.getpid(), "zagnan": ZAGNAN},
    "nacrt": _nacrt,
}


def obdelaj(zahtevek: object) -> dict:
    """En zahtevek -> en odgovor. Napačen zahtevek ne podre procesa, ampak vrne odgovor z napako."""
    if not isinstance(zahtevek, dict):
        return {"id": None, "ok": False, "koda": "NEVELJAVEN_ZAHTEVEK", "napaka": "zahtevek mora biti slovar"}
    id_ = zahtevek.get("id")
    fn = OBDELAVA.get(zahtevek.get("tip"))
    if fn is None:
        return {"id": id_, "ok": False, "koda": "NEZNAN_TIP", "napaka": f"neznan tip zahtevka: {zahtevek.get('tip')!r}"}
    zacetek = time.perf_counter()
    try:
        rezultat = fn(zahtevek.get("podatki") or {})
    except NapakaZahtevka as e:
        return {"id": id_, "ok": False, "koda": "NEVELJAVEN_ZAHTEVEK", "napaka": str(e)}
    except Exception as e:                       # napaka v izračunu: proces ostane živ
        log.exception("napaka pri izračunu")
        return {"id": id_, "ok": False, "koda": "NAPAKA_IZRACUNA", "napaka": f"{type(e).__name__}: {e}"}
    return {"id": id_, "ok": True, "rezultat": rezultat, "pid": os.getpid(),
            "trajanje_ms": round((time.perf_counter() - zacetek) * 1000, 1)}


class Streznik:
    def __init__(self, naslov: str = cev.NASLOV, zamik_odgovora: float = 0.0):
        self.naslov = naslov
        self.zamik_odgovora = zamik_odgovora
        self.ustavljen = threading.Event()
        self.listener: Optional[Listener] = None

    def _odjemalec(self, povezava) -> None:
        with povezava:
            while not self.ustavljen.is_set():
                try:
                    zahtevek = povezava.recv()
                except (EOFError, OSError):
                    return
                except Exception:
                    zahtevek = None
                if self.zamik_odgovora:
                    time.sleep(self.zamik_odgovora)
                try:
                    povezava.send(obdelaj(zahtevek))
                except (EOFError, OSError):
                    return

    def zazeni(self) -> None:
        if cev.DRUZINA == "AF_UNIX" and os.path.exists(self.naslov):
            os.unlink(self.naslov)
        self.listener = Listener(self.naslov, family=cev.DRUZINA, authkey=cev.KLJUC)
        log.info("poslušam na %s", self.naslov)
        while not self.ustavljen.is_set():
            try:
                povezava = self.listener.accept()
            except OSError:
                if self.ustavljen.is_set():
                    break
                continue
            except Exception as e:
                log.warning("povezava zavrnjena: %s", e)
                continue
            threading.Thread(target=self._odjemalec, args=(povezava,), daemon=True).start()

    def ustavi(self) -> None:
        self.ustavljen.set()
        if self.listener:
            self.listener.close()


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zamik-odgovora", type=float, default=0, help="umetna zakasnitev vsakega odgovora (s)")
    args = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    s = Streznik(zamik_odgovora=args.zamik_odgovora)
    threading.Thread(target=s.zazeni, daemon=True).start()       # accept() na Windows ne reagira na Ctrl+C
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        s.ustavi()


if __name__ == "__main__":
    main()
