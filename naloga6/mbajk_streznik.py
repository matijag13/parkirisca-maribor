"""gRPC storitev MBajk: podatke bere iz javnega vira GBFS (JCDecaux) in jih postreže aplikaciji.

Zagon:  py mbajk_streznik.py        (posluša na localhost:50052)
"""

import argparse
import math
import threading
import time
from concurrent import futures
from typing import Callable, Dict, List, Optional, Tuple

import grpc
import requests

from stubs import pb, pb_grpc

GBFS = "https://api.cyclocity.fr/contracts/maribor/gbfs/v2/{feed}.json"
UA = "TIDS-student-projekt/1.0 (Maribor parkirisca)"


def prenesi_gbfs(feed: str) -> dict:
    r = requests.get(GBFS.format(feed=feed), headers={"User-Agent": UA}, timeout=20)
    r.raise_for_status()
    return r.json()


def razdalja_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


class Storitev(pb_grpc.MBajkStoritevServicer):
    """Predpomni GBFS (statični podatki 1 h, stanje 30 s), da vira ne obremenjujemo ob vsakem klicu."""

    def __init__(self, prenos: Callable[[str], dict] = prenesi_gbfs, starost_stanja_s: float = 30,
                 spanje: Callable[[float], None] = time.sleep):
        self.prenos = prenos
        self.starost_stanja_s = starost_stanja_s
        self.spanje = spanje
        self._info: Tuple[float, Dict[str, dict]] = (0, {})
        self._stanje: Tuple[float, Dict[str, dict], int] = (0, {}, 0)
        self._kljuc = threading.Lock()

    def _postaje(self) -> Tuple[List["pb.Postaja"], int]:
        with self._kljuc:
            zdaj = time.time()
            if zdaj - self._info[0] > 3600 or not self._info[1]:
                info = self.prenos("station_information")["data"]["stations"]
                self._info = (zdaj, {s["station_id"]: s for s in info})
            if zdaj - self._stanje[0] > self.starost_stanja_s:
                st = self.prenos("station_status")
                self._stanje = (zdaj, {s["station_id"]: s for s in st["data"]["stations"]}, st.get("last_updated", 0))
            info, (_, stanje, posodobljen) = self._info[1], self._stanje
        postaje = []
        for id_, i in info.items():
            s = stanje.get(id_, {})
            postaje.append(pb.Postaja(
                id=id_, ime=i.get("name", "").title(), naslov=i.get("address", ""), lat=i["lat"], lon=i["lon"],
                kapaciteta=i.get("capacity", 0), kolesa=s.get("num_bikes_available", 0),
                prosta_mesta=s.get("num_docks_available", 0),
                deluje=bool(s.get("is_installed") and s.get("is_renting")), posodobljeno=s.get("last_reported", 0)))
        return postaje, posodobljen

    def _ali_vir(self, context):
        try:
            return self._postaje()
        except (requests.RequestException, KeyError, ValueError) as e:
            context.abort(grpc.StatusCode.UNAVAILABLE, f"vir MBajk (GBFS) ni dosegljiv: {e}")

    def SeznamPostaj(self, request, context):
        postaje, posodobljen = self._ali_vir(context)
        return pb.SeznamOdgovor(postaje=postaje, vir_posodobljen=posodobljen)

    def PridobiPostajo(self, request, context):
        postaje, _ = self._ali_vir(context)
        for p in postaje:
            if p.id == request.id:
                return p
        context.abort(grpc.StatusCode.NOT_FOUND, f"postaja {request.id!r} ne obstaja")

    def NajblizjePostaje(self, request, context):
        if not (-90 <= request.lat <= 90 and -180 <= request.lon <= 180) or (request.lat, request.lon) == (0, 0):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "neveljavne koordinate")
        postaje, _ = self._ali_vir(context)
        izbrane = [p for p in postaje if p.deluje
                   and (not request.samo_s_kolesi or p.kolesa > 0)
                   and (not request.samo_s_prostimi_mesti or p.prosta_mesta > 0)]
        zadetki = sorted((pb.PostajaRazdalja(postaja=p, razdalja_m=round(razdalja_m((request.lat, request.lon), (p.lat, p.lon))))
                          for p in izbrane), key=lambda z: z.razdalja_m)
        return pb.BlizuOdgovor(zadetki=zadetki[:request.stevilo or 3])

    def TokSprememb(self, request, context):
        """Pretakanje: pošlje postaje, pri katerih se je število koles spremenilo, dokler odjemalec posluša."""
        interval = min(max(request.interval_s or 30, 1), 600)
        prej: Dict[str, int] = {}
        poslanih = 0
        while context.is_active():
            postaje, _ = self._ali_vir(context)
            for p in postaje:
                if p.id in prej and prej[p.id] != p.kolesa:
                    yield pb.Sprememba(postaja=p, prej_kolesa=prej[p.id])
                    poslanih += 1
                    if request.najvec and poslanih >= request.najvec:
                        return
                prej[p.id] = p.kolesa
            self.spanje(interval)


def zazeni(naslov: str = "localhost:0", storitev: Optional[Storitev] = None):
    s = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb_grpc.add_MBajkStoritevServicer_to_server(storitev or Storitev(), s)
    vrata = s.add_insecure_port(naslov)
    s.start()
    return s, vrata


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--naslov", default="localhost:50052")
    args = ap.parse_args()
    s, _ = zazeni(args.naslov)
    print(f"gRPC storitev MBajk posluša na {args.naslov}; ustavi s Ctrl+C")
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        s.stop(1)


if __name__ == "__main__":
    main()
