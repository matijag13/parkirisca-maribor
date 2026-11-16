"""Konzolni gRPC odjemalec: pokliče vseh 5 RPC in izpiše odgovore (za preizkus in zagovor).

Zagon:  py odjemalec.py            (strežnik mora teči: py streznik.py)
"""

import argparse
from datetime import date

import grpc

from stubs import pb, pb_grpc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--naslov", default="localhost:50051")
    args = ap.parse_args()
    with grpc.insecure_channel(args.naslov) as kanal:
        stub = pb_grpc.ParkiriscaStoritevStub(kanal)
        try:
            print("1) SeznamParkirisc")
            seznam = stub.SeznamParkirisc(pb.SeznamZahtevek(), timeout=5)
            for p in seznam.parkirisca:
                print(f"   {p.id}: {p.ime}, {p.stevilo_mest} mest, {p.cena_na_uro:.2f} €/h")

            id_ = seznam.parkirisca[0].id
            print(f"2) PridobiParkirisce({id_})")
            print("  ", stub.PridobiParkirisce(pb.ParkirisceZahtevek(id=id_), timeout=5).ime)

            print("3) IzracunajCeno (danes ob 10:00, 2 uri)")
            c = stub.IzracunajCeno(pb.CenaZahtevek(id=id_, datum=date.today().isoformat(), ura="10:00", trajanje_ur=2), timeout=5)
            print(f"   {c.placljivih_ur} plačljivih ur = {c.cena_eur:.2f} € ({c.pojasnilo})")

            print("4) NajblizjaParkirisca (Glavni trg)")
            for z in stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=pb.Koordinate(lat=46.557554, lon=15.645287)), timeout=5).zadetki:
                print(f"   {z.parkirisce.ime}: {z.razdalja_m} m, {z.pes_minut} min peš")

            print("5) TokZasedenosti (5 posodobitev, simulirano)")
            for u in stub.TokZasedenosti(pb.ZasedenostZahtevek(id=id_, stevilo_meritev=5, interval_s=0.5)):
                print(f"   #{u.zaporedna} {u.cas}: zasedenih {u.zasedenih}, prostih {u.prostih} ({u.delez:.0%})")

            print("Napaka: neobstoječe parkirišče")
            try:
                stub.PridobiParkirisce(pb.ParkirisceZahtevek(id="x"), timeout=5)
            except grpc.RpcError as e:
                print(f"   {e.code().name}: {e.details()}")
        except grpc.RpcError as e:
            print(f"Napaka gRPC: {e.code().name}: {e.details()} (ali strežnik teče? py streznik.py)")


if __name__ == "__main__":
    main()
