"""gRPC strežnik: storitev ParkiriscaStoritev (4 preprosti RPC + 1 RPC s pretakanjem).

Zagon:  py streznik.py            (posluša na localhost:50051)
"""

import argparse
import time
from concurrent import futures
from datetime import datetime
from typing import Callable, Optional

import grpc

import podatki
from stubs import pb, pb_grpc


def _v_sporocilo(p: dict) -> "pb.Parkirisce":
    return pb.Parkirisce(id=p["id"], ime=p["ime"], tip=p["tip"], stevilo_mest=p["stevilo_mest"], mesta_ev=p["mesta_ev"],
                         lokacija=pb.Koordinate(lat=p["lat"], lon=p["lon"]), cena_na_uro=p["cena_na_uro"])


class Storitev(pb_grpc.ParkiriscaStoritevServicer):
    def __init__(self, cenik: Optional[dict] = None, spanje: Callable[[float], None] = time.sleep):
        self.cenik = cenik or podatki.nalozi_cenik()
        self.parkirisca = {p["id"]: p for p in podatki.parkirisca(self.cenik)}
        self.spanje = spanje

    def _najdi(self, id_: str, context) -> dict:
        p = self.parkirisca.get(id_)
        if p is None:
            context.abort(grpc.StatusCode.NOT_FOUND, f"parkirišče {id_!r} ne obstaja")
        return p

    # 1
    def SeznamParkirisc(self, request, context):
        izbrana = [p for p in self.parkirisca.values() if not request.tip or p["tip"] == request.tip]
        return pb.SeznamOdgovor(parkirisca=[_v_sporocilo(p) for p in izbrana])

    # 2
    def PridobiParkirisce(self, request, context):
        return _v_sporocilo(self._najdi(request.id, context))

    # 3
    def IzracunajCeno(self, request, context):
        p = self._najdi(request.id, context)
        try:
            zacetek = datetime.strptime(f"{request.datum} {request.ura}", "%Y-%m-%d %H:%M")
        except ValueError:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "datum mora biti LLLL-MM-DD, ura pa HH:MM")
        if not 0.5 <= request.trajanje_ur <= 24:
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "trajanje mora biti med 0,5 in 24 urami")
        ure = podatki.placljive_ure(zacetek, request.trajanje_ur, self.cenik)
        return pb.CenaOdgovor(id=p["id"], placljivih_ur=ure, cena_eur=round(ure * p["cena_na_uro"], 2),
                              pojasnilo=podatki.opisi_placljivost(self.cenik))

    # 4
    def NajblizjaParkirisca(self, request, context):
        cilj = (request.cilj.lat, request.cilj.lon)
        if not (-90 <= cilj[0] <= 90 and -180 <= cilj[1] <= 180) or cilj == (0.0, 0.0):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "neveljavne koordinate cilja")
        zadetki = []
        for p in self.parkirisca.values():
            d = podatki.razdalja_m(cilj, (p["lat"], p["lon"]))
            if request.max_razdalja_m and d > request.max_razdalja_m:
                continue
            zadetki.append(pb.ParkirisceRazdalja(parkirisce=_v_sporocilo(p), razdalja_m=round(d), pes_minut=podatki.minut_peske(d)))
        zadetki.sort(key=lambda z: z.razdalja_m)
        return pb.BlizuOdgovor(zadetki=zadetki)

    # 5 (streaming)
    def TokZasedenosti(self, request, context):
        p = self._najdi(request.id, context)
        n = request.stevilo_meritev or 20
        interval = request.interval_s or 1.0
        if not (1 <= n <= 200) or not (0.1 <= interval <= 10):
            context.abort(grpc.StatusCode.INVALID_ARGUMENT, "stevilo_meritev mora biti 1–200, interval_s pa 0,1–10")
        sim = podatki.ZasedenostSim(p["stevilo_mest"])
        for i in range(1, n + 1):
            if not context.is_active():      # odjemalec je prekinil tok
                return
            cas = datetime.now()
            zasedenih = sim.korak(cas)
            yield pb.ZasedenostPosodobitev(id=p["id"], zaporedna=i, cas=cas.isoformat(timespec="seconds"), zasedenih=zasedenih,
                                           prostih=p["stevilo_mest"] - zasedenih, delez=round(zasedenih / p["stevilo_mest"], 3),
                                           simulirano=True)
            if i < n:
                self.spanje(interval)


def zazeni(naslov: str = "localhost:0", storitev: Optional[Storitev] = None):
    """Vrne (strežnik, vrata); vrata 0 pomenijo prosta vrata (za teste)."""
    streznik = grpc.server(futures.ThreadPoolExecutor(max_workers=8))
    pb_grpc.add_ParkiriscaStoritevServicer_to_server(storitev or Storitev(), streznik)
    vrata = streznik.add_insecure_port(naslov)
    streznik.start()
    return streznik, vrata


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--naslov", default="localhost:50051")
    args = ap.parse_args()
    streznik, vrata = zazeni(args.naslov)
    print(f"gRPC strežnik posluša na {args.naslov} (vrata {vrata}); ustavi s Ctrl+C")
    try:
        streznik.wait_for_termination()
    except KeyboardInterrupt:
        streznik.stop(grace=1)


if __name__ == "__main__":
    main()
