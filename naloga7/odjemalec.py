"""Konzolni odjemalec za hiter preizkus cevi:  py odjemalec.py"""

from datetime import date

from odjemalec_cevi import CevNiNaVoljo, NapakaStreznika, OdjemalecCevi


def main() -> None:
    o = OdjemalecCevi()
    try:
        print("ping:", o.zahteva("ping")["rezultat"])
        r = o.zahteva("priporoci", {"lat": 46.557554, "lon": 15.645287, "datum": date.today().isoformat(), "ura": "10:00",
                                    "trajanje_ur": 2, "max_pes_min": 15})
        for p in r["rezultat"]["priporocila"]:
            print(f"  {p['ime']}: {p['cena_eur']:.2f} €, {p['pes_minut']} min peš, ocena {p['ocena']}")
        print(f"  (strežnik je računal {r['trajanje_ms']} ms)")
        try:
            o.zahteva("priporoci", {"datum": "napaka"})
        except NapakaStreznika as e:
            print("napaka strežnika:", e.koda, e)
    except CevNiNaVoljo as e:
        print(e, "- zaženi: py streznik.py")
    finally:
        o.zapri()


if __name__ == "__main__":
    main()
