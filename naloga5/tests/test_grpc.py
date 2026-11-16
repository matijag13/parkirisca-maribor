import json
import sys
import unittest
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import grpc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as aplikacija  # noqa: E402
import podatki  # noqa: E402
import streznik  # noqa: E402
from stubs import pb, pb_grpc  # noqa: E402

GLAVNI_TRG = pb.Koordinate(lat=46.557554, lon=15.645287)


class Osnova(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.streznik, vrata = streznik.zazeni("localhost:0", streznik.Storitev(spanje=lambda s: None))
        cls.naslov = f"localhost:{vrata}"
        cls.kanal = grpc.insecure_channel(cls.naslov)
        cls.stub = pb_grpc.ParkiriscaStoritevStub(cls.kanal)

    @classmethod
    def tearDownClass(cls):
        cls.kanal.close()
        cls.streznik.stop(0)


class TestRpc(Osnova):
    def test_seznam(self):
        r = self.stub.SeznamParkirisc(pb.SeznamZahtevek())
        self.assertEqual([p.ime for p in r.parkirisca], ["Rakušev trg", "Mlinska ulica", "Sodna ulica/Ulica talcev"])
        self.assertEqual([p.stevilo_mest for p in r.parkirisca], [86, 53, 121])

    def test_seznam_filter_po_tipu(self):
        self.assertEqual(len(self.stub.SeznamParkirisc(pb.SeznamZahtevek(tip="ograjeno")).parkirisca), 3)
        self.assertEqual(len(self.stub.SeznamParkirisc(pb.SeznamZahtevek(tip="garaža")).parkirisca), 0)

    def test_podrobnosti(self):
        p = self.stub.PridobiParkirisce(pb.ParkirisceZahtevek(id="p2"))
        self.assertEqual((p.ime, p.mesta_ev, p.cena_na_uro), ("Mlinska ulica", 4, 1.6))
        self.assertAlmostEqual(p.lokacija.lat, 46.5604527)

    def test_neobstojece_je_not_found(self):
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.PridobiParkirisce(pb.ParkirisceZahtevek(id="x"))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.NOT_FOUND)

    def test_cena_delavnik(self):
        c = self.stub.IzracunajCeno(pb.CenaZahtevek(id="p1", datum="2026-11-16", ura="10:00", trajanje_ur=2))   # ponedeljek
        self.assertEqual((c.placljivih_ur, c.cena_eur), (2, 3.2))
        self.assertIn("nedeljah brezplačno", c.pojasnilo)

    def test_cena_nedelja_brezplacna(self):
        c = self.stub.IzracunajCeno(pb.CenaZahtevek(id="p1", datum="2026-11-15", ura="10:00", trajanje_ur=5))
        self.assertEqual(c.cena_eur, 0)

    def test_cena_napacen_datum(self):
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.IzracunajCeno(pb.CenaZahtevek(id="p1", datum="16.11.2026", ura="10:00", trajanje_ur=2))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_cena_napacno_trajanje(self):
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.IzracunajCeno(pb.CenaZahtevek(id="p1", datum="2026-11-16", ura="10:00", trajanje_ur=0))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_najblizja_urejena(self):
        z = self.stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=GLAVNI_TRG)).zadetki
        self.assertEqual(len(z), 3)
        self.assertEqual([x.razdalja_m for x in z], sorted(x.razdalja_m for x in z))
        self.assertGreater(z[0].pes_minut, 0)

    def test_najblizja_omejitev_razdalje(self):
        vsa = self.stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=GLAVNI_TRG)).zadetki
        manj = self.stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=GLAVNI_TRG, max_razdalja_m=vsa[0].razdalja_m + 1)).zadetki
        self.assertEqual(len(manj), 1)

    def test_najblizja_neveljavne_koordinate(self):
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=pb.Koordinate(lat=0, lon=0)))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)


class TestTok(Osnova):
    def test_tok_poslje_n_posodobitev(self):
        u = list(self.stub.TokZasedenosti(pb.ZasedenostZahtevek(id="p1", stevilo_meritev=7, interval_s=1)))
        self.assertEqual([x.zaporedna for x in u], list(range(1, 8)))
        for x in u:
            self.assertEqual(x.zasedenih + x.prostih, 86)
            self.assertTrue(0 <= x.delez <= 1)
            self.assertTrue(x.simulirano)

    def test_tok_neobstojece_parkirisce(self):
        with self.assertRaises(grpc.RpcError) as cm:
            list(self.stub.TokZasedenosti(pb.ZasedenostZahtevek(id="x")))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.NOT_FOUND)

    def test_tok_neveljavni_parametri(self):
        with self.assertRaises(grpc.RpcError) as cm:
            list(self.stub.TokZasedenosti(pb.ZasedenostZahtevek(id="p1", stevilo_meritev=1000, interval_s=1)))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_prekinitev_toka(self):
        klic = self.stub.TokZasedenosti(pb.ZasedenostZahtevek(id="p1", stevilo_meritev=100, interval_s=1))
        self.assertEqual(next(klic).zaporedna, 1)
        klic.cancel()
        with self.assertRaises(grpc.RpcError) as cm:
            list(klic)
        self.assertEqual(cm.exception.code(), grpc.StatusCode.CANCELLED)


class TestApi(Osnova):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.c = TestClient(aplikacija.ustvari_app(cls.naslov))

    def test_stran(self):
        self.assertEqual(self.c.get("/").status_code, 200)

    def test_seznam_in_podrobnosti(self):
        seznam = self.c.get("/api/parkirisca").json()["parkirisca"]
        self.assertEqual(len(seznam), 3)
        p = self.c.get("/api/parkirisca/p3").json()
        self.assertEqual(p["ime"], "Sodna ulica/Ulica talcev")
        self.assertEqual(p["mesta_ev"], 0)          # ničelne vrednosti so vključene

    def test_neobstojece_je_404(self):
        r = self.c.get("/api/parkirisca/x")
        self.assertEqual(r.status_code, 404)
        self.assertIn("ne obstaja", r.json()["napaka"])

    def test_cena_in_napaka_vnosa(self):
        self.assertEqual(self.c.get("/api/cena", params={"id": "p1", "datum": "2026-11-16", "ura": "10:00", "trajanje": 3}).json()["cena_eur"], 4.8)
        r = self.c.get("/api/cena", params={"id": "p1", "datum": "napaka", "ura": "10:00", "trajanje": 3})
        self.assertEqual(r.status_code, 400)

    def test_blizu(self):
        d = self.c.get("/api/blizu", params={"lat": 46.557554, "lon": 15.645287}).json()
        self.assertEqual(len(d["zadetki"]), 3)

    def test_tok_kot_sse(self):
        with self.c.stream("GET", "/api/zasedenost/p1/tok", params={"n": 4, "interval": 0.1}) as r:
            besedilo = "".join(r.iter_text())
        podatki_ = [json.loads(v[6:]) for v in besedilo.split("\n\n") if v.startswith("data: {") and "zaporedna" in v]
        self.assertEqual([x["zaporedna"] for x in podatki_], [1, 2, 3, 4])
        self.assertIn("event: konec", besedilo)

    def test_tok_neobstojece_javi_napako_kot_dogodek(self):
        with self.c.stream("GET", "/api/zasedenost/x/tok") as r:
            besedilo = "".join(r.iter_text())
        self.assertIn("event: napaka", besedilo)

    def test_strezniik_ni_dosegljiv(self):
        c = TestClient(aplikacija.ustvari_app("localhost:1"))
        r = c.get("/api/parkirisca")
        self.assertEqual(r.status_code, 503)
        self.assertIn("py streznik.py", r.json()["napaka"])


class TestPodatki(unittest.TestCase):
    def test_zasedenost_je_omejena_in_deterministicna(self):
        a, b = podatki.ZasedenostSim(86, 1), podatki.ZasedenostSim(86, 1)
        cas = datetime(2026, 11, 16, 11, 0)
        va, vb = [a.korak(cas) for _ in range(50)], [b.korak(cas) for _ in range(50)]
        self.assertEqual(va, vb)
        self.assertTrue(all(0 <= x <= 86 for x in va))

    def test_zasedenost_dopoldne_vec_kot_ponoci(self):
        self.assertGreater(podatki.ciljni_delez(datetime(2026, 11, 16, 11)), podatki.ciljni_delez(datetime(2026, 11, 16, 3)))
        self.assertLess(podatki.ciljni_delez(datetime(2026, 11, 15, 11)), podatki.ciljni_delez(datetime(2026, 11, 16, 11)))


if __name__ == "__main__":
    unittest.main()
