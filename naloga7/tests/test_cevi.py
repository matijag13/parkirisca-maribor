import sys
import threading
import time
import unittest
import uuid
from multiprocessing.connection import Client
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from fastapi.testclient import TestClient  # noqa: E402

import app as aplikacija  # noqa: E402
import cev  # noqa: E402
import streznik  # noqa: E402
from odjemalec_cevi import CasovnaOmejitev, CevNiNaVoljo, NapakaStreznika, OdjemalecCevi  # noqa: E402

GLAVNI_TRG = {"lat": 46.557554, "lon": 15.645287}
PONEDELJEK = {"datum": "2026-11-30", "ura": "10:00", "trajanje_ur": 2}


def nov_naslov() -> str:
    return cev.naslov(f"test-{uuid.uuid4().hex[:8]}")


def zazeni(naslov: str, **kw) -> streznik.Streznik:
    s = streznik.Streznik(naslov, **kw)
    threading.Thread(target=s.zazeni, daemon=True).start()
    konec = time.time() + 3
    while time.time() < konec:            # počakamo, da cev obstaja
        try:
            Client(naslov, family=cev.DRUZINA, authkey=cev.KLJUC).close()
            return s
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("strežnik se ni zagnal")


class TestObdelava(unittest.TestCase):
    """Logika strežnika brez cevi."""

    @classmethod
    def setUpClass(cls):
        cls.cenik = streznik.podatki.nalozi_cenik()

    def test_razvrscanje_po_oceni(self):
        r = streznik.priporoci({**GLAVNI_TRG, **PONEDELJEK}, self.cenik)
        ocene = [p["ocena"] for p in r["priporocila"]]
        self.assertEqual(ocene, sorted(ocene))
        self.assertEqual(len(r["priporocila"]), 3)
        self.assertEqual(r["placljivih_ur"], 2)

    def test_omejitev_hoje_izloci(self):
        r = streznik.priporoci({**GLAVNI_TRG, **PONEDELJEK, "max_pes_min": 9}, self.cenik)
        self.assertEqual([p["ime"] for p in r["priporocila"]], ["Sodna ulica/Ulica talcev"])
        self.assertEqual(len(r["izlocena"]), 2)

    def test_elektricni_avto_dobi_bonus_pri_polnilnici(self):
        brez = {p["id"]: p["ocena"] for p in streznik.priporoci({**GLAVNI_TRG, **PONEDELJEK}, self.cenik)["priporocila"]}
        z = {p["id"]: p["ocena"] for p in streznik.priporoci({**GLAVNI_TRG, **PONEDELJEK, "elektricni": True}, self.cenik)["priporocila"]}
        self.assertEqual(round(brez["p2"] - z["p2"], 2), 1.0)   # Mlinska ima polnilnice
        self.assertEqual(brez["p1"], z["p1"])

    def test_nedelja_brezplacno(self):
        r = streznik.priporoci({**GLAVNI_TRG, **PONEDELJEK, "datum": "2026-11-29"}, self.cenik)
        self.assertTrue(all(p["cena_eur"] == 0 for p in r["priporocila"]))

    def test_cenik_dneva_sobota(self):
        r = streznik.cenik_dneva({"datum": "2026-11-28", "ura": "11:00"}, self.cenik)
        self.assertEqual(r["dan"], "sobota")
        self.assertEqual([v["placljivih_ur"] for v in r["vrstice"]][:3], [1, 2, 2])   # po 13. uri brezplačno

    def test_neveljavni_zahtevki_ne_podrejo_streznika(self):
        for z in (None, "besedilo", {"tip": "neznan"}, {"tip": "priporoci", "podatki": {"datum": "x"}},
                  {"tip": "priporoci", "podatki": {**GLAVNI_TRG, **PONEDELJEK, "trajanje_ur": 99}}):
            with self.subTest(z=z):
                self.assertFalse(streznik.obdelaj(z, self.cenik)["ok"])


class TestCev(unittest.TestCase):
    """Prava komunikacija prek cevi med nitjo strežnika in odjemalcem."""

    def setUp(self):
        self.naslov = nov_naslov()
        self.s = zazeni(self.naslov)
        self.o = OdjemalecCevi(self.naslov, zamik=0.05)

    def tearDown(self):
        self.o.zapri()
        self.s.ustavi()

    def test_ping_in_priporocila(self):
        self.assertIn("pid", self.o.zahteva("ping")["rezultat"])
        r = self.o.zahteva("priporoci", {**GLAVNI_TRG, **PONEDELJEK})
        self.assertEqual(len(r["rezultat"]["priporocila"]), 3)
        self.assertIn("trajanje_ms", r)

    def test_napaka_streznika(self):
        with self.assertRaises(NapakaStreznika) as cm:
            self.o.zahteva("priporoci", {"datum": "napaka"})
        self.assertEqual(cm.exception.koda, "NEVELJAVEN_ZAHTEVEK")
        self.assertTrue(self.o.zahteva("ping")["ok"])          # povezava ostane uporabna

    def test_vec_odjemalcev_hkrati(self):
        rezultati = []

        def delo():
            o = OdjemalecCevi(self.naslov)
            rezultati.append(all(o.zahteva("ping")["ok"] for _ in range(5)))
            o.zapri()
        niti = [threading.Thread(target=delo) for _ in range(4)]
        [n.start() for n in niti]
        [n.join(5) for n in niti]
        self.assertEqual(rezultati, [True] * 4)

    def test_tuj_kljuc_je_zavrnjen(self):
        with self.assertRaises(Exception):
            Client(self.naslov, family=cev.DRUZINA, authkey=b"napacen").send({"tip": "ping"})
        self.assertTrue(self.o.zahteva("ping")["ok"])           # strežnik dela naprej

    def test_ponovna_povezava_po_ponovnem_zagonu(self):
        self.o.zahteva("ping")
        self.s.ustavi()
        time.sleep(0.1)
        self.s = zazeni(self.naslov)
        self.assertTrue(self.o.zahteva("ping")["ok"])


class TestNedosegljivStreznik(unittest.TestCase):
    def test_strezniika_ni(self):
        o = OdjemalecCevi(nov_naslov(), poskusi=3, zamik=0.05)
        zacetek = time.time()
        with self.assertRaises(CevNiNaVoljo):
            o.zahteva("ping")
        self.assertGreaterEqual(time.time() - zacetek, 0.15)   # počakal 0,05 + 0,1 med poskusi

    def test_streznik_se_zazene_kasneje(self):
        naslov = nov_naslov()
        o = OdjemalecCevi(naslov, poskusi=6, zamik=0.1)         # 0,1+0,2+0,4+0,8+1,6 s
        rezultat = {}

        def zahtevaj():
            rezultat["r"] = o.zahteva("ping")
        nit = threading.Thread(target=zahtevaj)
        nit.start()
        time.sleep(0.4)
        s = zazeni(naslov)
        nit.join(5)
        self.assertTrue(rezultat["r"]["ok"])
        o.zapri()
        s.ustavi()

    def test_casovna_omejitev_in_nato_svez_odgovor(self):
        naslov = nov_naslov()
        s = zazeni(naslov, zamik_odgovora=0.6)
        o = OdjemalecCevi(naslov, casovna_omejitev=0.2)
        with self.assertRaises(CasovnaOmejitev):
            o.zahteva("ping")
        r = o.zahteva("ping", casovna_omejitev=2)
        self.assertTrue(r["ok"])                                # zamujeni odgovor se ne pomeša z novim
        o.zapri()
        s.ustavi()


class TestAplikacija(unittest.TestCase):
    def setUp(self):
        self.naslov = nov_naslov()
        self.c = TestClient(aplikacija.ustvari_app(OdjemalecCevi(self.naslov, poskusi=2, zamik=0.05)))

    def test_brez_streznika_503_nato_deluje(self):
        self.assertFalse(self.c.get("/api/stanje").json()["dosegljiv"])
        r = self.c.post("/api/priporoci", json={**GLAVNI_TRG, **PONEDELJEK})
        self.assertEqual(r.status_code, 503)
        self.assertTrue(r.json()["ponovi"])
        s = zazeni(self.naslov)
        try:
            self.assertTrue(self.c.get("/api/stanje").json()["dosegljiv"])
            r = self.c.post("/api/priporoci", json={**GLAVNI_TRG, **PONEDELJEK})
            self.assertEqual(r.status_code, 200)
            self.assertEqual(len(r.json()["priporocila"]), 3)
            self.assertEqual(self.c.get("/api/cenik-dneva", params={"datum": "2026-11-30", "ura": "10:00"}).json()["dan"], "ponedeljek")
            dnevnik = self.c.get("/api/dnevnik").json()
            self.assertTrue(dnevnik[0]["ok"])
            self.assertTrue(any(not z["ok"] for z in dnevnik))   # tudi neuspeli poskus je zapisan
        finally:
            s.ustavi()

    def test_napacen_vnos(self):
        s = zazeni(self.naslov)
        try:
            r = self.c.get("/api/cenik-dneva", params={"datum": "x", "ura": "10:00"})
            self.assertEqual(r.status_code, 400)
            self.assertFalse(r.json()["ponovi"])
            self.assertEqual(self.c.post("/api/priporoci", json={**GLAVNI_TRG, **PONEDELJEK, "trajanje_ur": 0}).status_code, 422)
        finally:
            s.ustavi()

    def test_stran(self):
        self.assertEqual(self.c.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
