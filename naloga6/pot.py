"""Peš pot s storitvijo OpenRouteService (REST, GeoJSON): čas hoje od parkirišč do cilja in pot za zemljevid.

- Matrix API (en klic za vsa parkirišča v okolici): POST /v2/matrix/foot-walking -> razdalje (m) in trajanja (s).
- Directions API (izbrana možnost): POST /v2/directions/foot-walking/geojson -> črta poti za zemljevid.

Brezplačen ključ (https://account.heigit.org) je v .env kot ORS_API_KEY. Brez ključa ali ob napaki
aplikacija dela naprej z oceno iz zračne razdalje (×1,3), možnost pa je označena kot ocena.
Rezultati se shranijo v bazo, da iste poti ne računamo znova (brezplačni ključ ima omejeno število klicev na dan).
"""

import logging
import os
from typing import Dict, List, Optional, Tuple

import requests

from baza import Baza, zdaj
from nacrt import razdalja_m

log = logging.getLogger("pot")

ORS = "https://api.heigit.org/openrouteservice"      # od 24. 11. 2026 namesto api.openrouteservice.org


def _kljuc_tocke(t: Tuple[float, float]) -> str:
    return f"{t[0]:.5f},{t[1]:.5f}"


class PesPot:
    def __init__(self, baza: Baza, kljuc: Optional[str] = None, seja=requests, najvec: int = 50):
        self.baza = baza
        self.kljuc = kljuc if kljuc is not None else os.environ.get("ORS_API_KEY", "")
        self.seja = seja
        self.najvec = najvec                 # največ parkirišč v enem klicu matrike
        self.zadnja_napaka: Optional[str] = None
        self.zadnji_uspeh: Optional[str] = None
        self.klicev = 0

    @property
    def omogocen(self) -> bool:
        return bool(self.kljuc)

    def stanje(self) -> dict:
        return {"omogocen": self.omogocen, "zadnji_uspeh": self.zadnji_uspeh, "zadnja_napaka": self.zadnja_napaka, "klicev": self.klicev}

    def _post(self, pot: str, telo: dict) -> dict:
        self.klicev += 1
        r = self.seja.post(ORS + pot, json=telo, timeout=20, headers={"Authorization": self.kljuc, "Content-Type": "application/json"})
        if r.status_code == 401 or r.status_code == 403:
            raise RuntimeError("OpenRouteService: neveljaven ključ (ORS_API_KEY v .env)")
        if r.status_code == 429:
            raise RuntimeError("OpenRouteService: presežena omejitev klicev")
        if r.status_code >= 400:
            raise RuntimeError(f"OpenRouteService: napaka {r.status_code}: {r.text[:200]}")
        return r.json()

    def casi(self, cilj: Tuple[float, float], parkirisca: List[Dict], najvec_m: float) -> Dict[str, Dict]:
        """Za parkirišča do `najvec_m` zračne razdalje vrne {id: {"m": razdalja, "min": minut}} po peš poti.

        Najprej pogleda v bazo, manjkajoče izračuna z enim klicem matrike. Ob napaki vrne, kar ima (ostalo je ocena).
        """
        if not self.omogocen:
            return {}
        cilj_k = _kljuc_tocke(cilj)
        blizu = sorted(((razdalja_m((p["lat"], p["lon"]), cilj), p) for p in parkirisca), key=lambda x: x[0])
        blizu = [p for d, p in blizu if d <= najvec_m][: self.najvec]
        rezultat: Dict[str, Dict] = {}
        manjka = []
        for p in blizu:
            r = self.baza.vrstice("SELECT razdalja_m, trajanje_s FROM pes_pot WHERE od=? AND do=?", (_kljuc_tocke((p["lat"], p["lon"])), cilj_k))
            if r:
                rezultat[p["id"]] = {"m": round(r[0]["razdalja_m"]), "min": max(1, round(r[0]["trajanje_s"] / 60))}
            else:
                manjka.append(p)
        if not manjka:
            return rezultat
        try:
            lokacije = [[cilj[1], cilj[0]]] + [[p["lon"], p["lat"]] for p in manjka]       # ORS: [dolžina, širina]
            m = self._post("/v2/matrix/foot-walking", {"locations": lokacije, "sources": list(range(1, len(lokacije))),
                                                         "destinations": [0], "metrics": ["distance", "duration"]})
            vrstice = []
            for i, p in enumerate(manjka):
                d, t = m["distances"][i][0], m["durations"][i][0]
                if d is None or t is None:
                    continue                        # ORS ne najde poti (npr. točka sredi zgradbe)
                rezultat[p["id"]] = {"m": round(d), "min": max(1, round(t / 60))}
                vrstice.append((_kljuc_tocke((p["lat"], p["lon"])), cilj_k, d, t, zdaj()))
            with self.baza._kljuc, self.baza.povezava() as c:
                c.executemany("INSERT OR REPLACE INTO pes_pot VALUES (?,?,?,?,?)", vrstice)
            self.zadnji_uspeh, self.zadnja_napaka = zdaj(), None
        except (requests.RequestException, RuntimeError, KeyError, IndexError, ValueError) as e:
            self.zadnja_napaka = f"{type(e).__name__}: {e}"
            log.warning("ORS matrika: %s", e)
        return rezultat

    def crta(self, od: Tuple[float, float], do: Tuple[float, float]) -> Optional[Dict]:
        """Peš pot za zemljevid: {"tocke": [[lat, lon], ...], "m": ..., "min": ...} ali None."""
        if not self.omogocen:
            return None
        try:
            g = self._post("/v2/directions/foot-walking/geojson", {"coordinates": [[od[1], od[0]], [do[1], do[0]]]})
            f = g["features"][0]
            povzetek = f["properties"]["summary"]
            self.zadnji_uspeh, self.zadnja_napaka = zdaj(), None
            return {"tocke": [[lat, lon] for lon, lat in f["geometry"]["coordinates"]], "m": round(povzetek.get("distance", 0)),
                    "min": max(1, round(povzetek.get("duration", 0) / 60))}
        except (requests.RequestException, RuntimeError, KeyError, IndexError, ValueError) as e:
            self.zadnja_napaka = f"{type(e).__name__}: {e}"
            log.warning("ORS pot: %s", e)
            return None
