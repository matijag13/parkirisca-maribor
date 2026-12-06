import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from pathlib import Path

# testi uporabljajo svoje izmenjave in vrste, da ne motijo aplikacije, ki morda teče hkrati
os.environ["VODILO_PREDPONA"] = f"test-{uuid.uuid4().hex[:8]}"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from fastapi.testclient import TestClient  # noqa: E402

import app as aplikacija  # noqa: E402
import obracun  # noqa: E402
import podatki  # noqa: E402
import vodilo  # noqa: E402
import zasedenost  # noqa: E402

CENIK = podatki.nalozi_cenik()
NAPACEN_URL = "amqp://guest:guest@127.0.0.1:5999/%2F"     # tu ni nobenega strežnika


def dogodek(tip: str, **p) -> dict:
    return vodilo.sporocilo(tip, p, "test")


class Zbiralnik:
    """Nadomestek za objavo: zapomni si, kaj bi storitev poslala na vodilo."""

    def __init__(self):
        self.poslano = []

    def __call__(self, izmenjava, kljuc, s):
        self.poslano.append((izmenjava, kljuc, s))

    def tipi(self):
        return [s["tip"] for _, _, s in self.poslano]


class TestZasedenost(unittest.TestCase):
    """Logika storitve zasedenosti brez RabbitMQ."""

    def setUp(self):
        self.z = zasedenost.Zasedenost(CENIK, pot=None)
        self.o = Zbiralnik()

    def prihod(self, reg="MB AB-123", park="p2", cas="2026-12-07T09:10"):
        self.z.obdelaj(dogodek("vozilo.prihod", registrska=reg, parkirisce=park, cas=cas), "vozilo.prihod." + park, self.o)

    def test_prihod_posodobi_stanje(self):
        self.prihod()
        self.assertEqual(self.o.tipi(), ["prihod", "stanje"])
        stanje = self.o.poslano[-1][2]["podatki"]["parkirisca"][1]
        self.assertEqual(stanje["zasedeno"], 1)
        self.assertEqual(stanje["vozila"], [{"registrska": "MB AB 123", "prihod": "2026-12-07T09:10"}])
        self.assertTrue(all(izm == vodilo.OBVESTILA for izm, _, _ in self.o.poslano))

    def test_isto_vozilo_ne_more_biti_dvakrat(self):
        self.prihod("mb ab 123", "p2")
        self.prihod("MB-AB-123", "p1")
        self.assertEqual(self.o.tipi()[-1], "zavrnjeno")
        self.assertIn("Mlinska", self.o.poslano[-1][2]["podatki"]["razlog"])

    def test_polno_parkirisce_in_opozorilo(self):
        self.z.parkirisca["p2"]["mest"] = 10
        for i in range(9):
            self.prihod(f"MB A{i}")
        self.assertEqual(self.o.tipi()[-1], "opozorilo")           # 9/10 = 90 %
        self.prihod("MB A9")
        self.prihod("MB A10")
        self.assertEqual(self.o.tipi()[-1], "zavrnjeno")
        self.assertIn("polno", self.o.poslano[-1][2]["podatki"]["razlog"])

    def test_odhod_poslje_nalogo_za_obracun(self):
        self.prihod()
        self.o.poslano.clear()
        self.z.obdelaj(dogodek("vozilo.odhod", registrska="MB AB 123", parkirisce="p2", cas="2026-12-07T11:30"), "", self.o)
        izmenjava, kljuc, naloga = self.o.poslano[0]
        self.assertEqual((izmenjava, kljuc), ("", vodilo.VRSTA_OBRACUN))   # neposredno v vrsto
        self.assertEqual(naloga["podatki"]["prihod"], "2026-12-07T09:10")
        self.assertEqual(self.o.tipi()[1:], ["odhod", "stanje"])
        self.assertEqual(self.z.posnetek()["parkirisca"][1]["zasedeno"], 0)

    def test_odhod_neznanega_vozila(self):
        self.z.obdelaj(dogodek("vozilo.odhod", registrska="KR 1234", parkirisce="p1", cas="2026-12-07T11:30"), "", self.o)
        self.assertEqual(self.o.tipi(), ["zavrnjeno"])

    def test_ponovna_dostava_se_obdela_enkrat(self):
        s = dogodek("vozilo.prihod", registrska="CE 777", parkirisce="p1", cas="2026-12-07T08:00")
        self.z.obdelaj(s, "", self.o)
        self.z.obdelaj(s, "", self.o)
        self.assertEqual(self.o.tipi(), ["prihod", "stanje"])

    def test_neveljavni_dogodki(self):
        for s in (dogodek("vozilo.parkiraj", registrska="MB 1", parkirisce="p1", cas="2026-12-07T08:00"),
                  dogodek("vozilo.prihod", registrska="?", parkirisce="p1", cas="2026-12-07T08:00"),
                  dogodek("vozilo.prihod", registrska="MB 123", parkirisce="p9", cas="2026-12-07T08:00"),
                  dogodek("vozilo.prihod", registrska="MB 123", parkirisce="p1", cas="jutri")):
            with self.subTest(s=s["tip"]):
                with self.assertRaises(vodilo.NeveljavnoSporocilo):
                    self.z.obdelaj(s, "", self.o)

    def test_stanje_se_ohrani_ob_ponovnem_zagonu(self):
        with tempfile.TemporaryDirectory() as d:
            pot = Path(d) / "zasedenost.json"
            z = zasedenost.Zasedenost(CENIK, pot=pot)
            s = dogodek("vozilo.prihod", registrska="MB 42", parkirisce="p3", cas="2026-12-07T08:00")
            z.obdelaj(s, "", self.o)
            z2 = zasedenost.Zasedenost(CENIK, pot=pot)
            self.assertEqual(z2.posnetek()["parkirisca"][2]["zasedeno"], 1)
            z2.obdelaj(s, "", self.o)                            # isto sporočilo še enkrat: preskočeno
            self.assertEqual(z2.posnetek()["parkirisca"][2]["zasedeno"], 1)


class TestObracun(unittest.TestCase):
    def test_zacete_ure_ob_delavniku(self):
        r = obracun.izracunaj({"prihod": "2026-12-07T09:10", "odhod": "2026-12-07T11:30"}, CENIK)   # ponedeljek
        self.assertEqual((r["trajanje_min"], r["zaracunanih_ur"], r["cena_eur"]), (140, 3, 4.8))

    def test_nedelja_brezplacno(self):
        self.assertEqual(obracun.izracunaj({"prihod": "2026-12-06T10:00", "odhod": "2026-12-06T15:00"}, CENIK)["cena_eur"], 0)

    def test_sobota_do_13(self):
        r = obracun.izracunaj({"prihod": "2026-12-05T12:00", "odhod": "2026-12-05T16:00"}, CENIK)
        self.assertEqual((r["placljivih_ur"], r["cena_eur"]), (1, 1.6))

    def test_neveljavna_naloga(self):
        for p in ({}, {"prihod": "x", "odhod": "y"}, {"prihod": "2026-12-07T12:00", "odhod": "2026-12-07T10:00"}):
            with self.subTest(p=p):
                with self.assertRaises(vodilo.NeveljavnoSporocilo):
                    obracun.izracunaj(p, CENIK)

    def test_preberi_zavrne_pokvarjeno_sporocilo(self):
        for telo in (b"{", b"[]", b'{"tip": 1}', "šum".encode("cp1250")):
            with self.subTest(telo=telo):
                with self.assertRaises(vodilo.NeveljavnoSporocilo):
                    vodilo.preberi(telo)


def _rabbitmq_tece() -> bool:
    try:
        vodilo.povezi().close()
        return True
    except vodilo.VodiloNiNaVoljo:
        return False


def pocisti() -> None:
    """Odstrani testne vrste in izmenjave."""
    povezava = vodilo.povezi()
    k = povezava.channel()
    for v in (vodilo.VRSTA_ZASEDENOST, vodilo.VRSTA_OBRACUN, vodilo.VRSTA_NAPAKE):
        k.queue_delete(v)
    for i in (vodilo.DOGODKI, vodilo.OBVESTILA, vodilo.NAPAKE):
        k.exchange_delete(i)
    povezava.close()


def pocakaj(pogoj, sekund=8.0, opis="pogoj"):
    konec = time.time() + sekund
    while time.time() < konec:
        r = pogoj()
        if r:
            return r
        time.sleep(0.05)
    raise AssertionError(f"ni izpolnjeno v {sekund} s: {opis}")


@unittest.skipUnless(_rabbitmq_tece(), "RabbitMQ ne teče (docker compose up -d)")
class TestVodilo(unittest.TestCase):
    """Prava komunikacija prek RabbitMQ: aplikacija, storitev zasedenosti in dva primerka obračuna."""

    @classmethod
    def setUpClass(cls):
        cls.ustavljen = threading.Event()
        cls.zasedenost = zasedenost.Zasedenost(CENIK, pot=None)
        cls.primerka = [obracun.Obracun(CENIK, "obracun-A", zamik=0.15), obracun.Obracun(CENIK, "obracun-B", zamik=0.15)]
        storitve = [(vodilo.VRSTA_ZASEDENOST, cls.zasedenost.obdelaj)] + [(vodilo.VRSTA_OBRACUN, o.obdelaj) for o in cls.primerka]
        for vrsta, fn in storitve:
            threading.Thread(target=vodilo.poslusaj, args=(vrsta, fn, cls.ustavljen), daemon=True).start()
        cls.odjemalec = TestClient(aplikacija.ustvari_app())
        cls.odjemalec.__enter__()                                  # zažene poslušanje obvestil v aplikaciji
        pocakaj(lambda: cls.odjemalec.get("/api/stanje").json()["vodilo"], opis="aplikacija povezana")

    @classmethod
    def tearDownClass(cls):
        cls.odjemalec.__exit__(None, None, None)
        cls.ustavljen.set()
        time.sleep(0.5)
        pocisti()

    def vozila(self, pid):
        s = self.odjemalec.get("/api/stanje").json()["zasedenost"]
        return [v["registrska"] for p in (s or {}).get("parkirisca", []) if p["id"] == pid for v in p["vozila"]]

    def obvestila(self, tip):
        return [s for s in self.odjemalec.get("/api/dnevnik").json() if s["tip"] == tip]

    def test_aplikacija_ob_zagonu_dobi_stanje(self):
        pocakaj(lambda: self.odjemalec.get("/api/stanje").json()["zasedenost"], opis="posnetek stanja")

    def test_prihod_in_odhod_skozi_vodilo(self):
        r = self.odjemalec.post("/api/prihod", json={"parkirisce": "p2", "registrska": "MB TEST 1", "cas": "2026-12-07T09:10"})
        self.assertEqual(r.status_code, 202)
        pocakaj(lambda: "MB TEST 1" in self.vozila("p2"), opis="vozilo v stanju")
        self.odjemalec.post("/api/odhod", json={"parkirisce": "p2", "registrska": "MB TEST 1", "cas": "2026-12-07T11:30"})
        o = pocakaj(lambda: [s for s in self.obvestila("obracun") if s["podatki"]["registrska"] == "MB TEST 1"], opis="obračun")[0]
        self.assertEqual(o["podatki"]["cena_eur"], 4.8)
        self.assertIn(o["vir"], ("obracun-A", "obracun-B"))
        self.assertNotIn("MB TEST 1", self.vozila("p2"))

    def test_zavrnitev_pride_kot_obvestilo(self):
        self.odjemalec.post("/api/prihod", json={"parkirisce": "p1", "registrska": "MB TEST 2"})
        self.odjemalec.post("/api/prihod", json={"parkirisce": "p3", "registrska": "MB TEST 2"})
        pocakaj(lambda: [s for s in self.obvestila("zavrnjeno") if s["podatki"]["registrska"] == "MB TEST 2"], opis="zavrnitev")

    def test_neveljaven_zahtevek_aplikacija_zavrne(self):
        self.assertEqual(self.odjemalec.post("/api/prihod", json={"parkirisce": "x", "registrska": "MB 1"}).status_code, 422)

    def test_dva_primerka_si_razdelita_delo(self):
        pred = [o.obdelanih for o in self.primerka]
        obj = vodilo.Objavitelj()
        for i in range(8):
            obj.objavi("", vodilo.VRSTA_OBRACUN, vodilo.sporocilo("obracun", {"registrska": f"KP {i}", "parkirisce": "p1", "ime": "Rakušev trg",
                                                                                "prihod": "2026-12-07T08:00", "odhod": "2026-12-07T09:00"}, "test"))
        obj.zapri()
        pocakaj(lambda: sum(o.obdelanih for o in self.primerka) - sum(pred) == 8, opis="8 obračunov")
        self.assertTrue(all(o.obdelanih > p for o, p in zip(self.primerka, pred)), "oba primerka morata dobiti delo")

    def test_neobdeljivo_sporocilo_gre_v_vrsto_napak(self):
        povezava = vodilo.povezi()
        k = povezava.channel()
        k.basic_publish("", vodilo.VRSTA_OBRACUN, b"to ni json")
        k.basic_publish("", vodilo.VRSTA_OBRACUN, json.dumps(vodilo.sporocilo("obracun", {"prihod": "x"}, "test")).encode())
        pocakaj(lambda: k.queue_declare(vodilo.VRSTA_NAPAKE, passive=True).method.message_count >= 2, opis="2 sporočili v DLQ")
        povezava.close()

    def test_sse_tok_posreduje_obvestila(self):
        """Pravi strežnik uvicorn (TestClient neskončnega toka ne posreduje sproti)."""
        import httpx
        import uvicorn
        streznik = uvicorn.Server(uvicorn.Config(aplikacija.ustvari_app(), host="127.0.0.1", port=0, log_level="warning"))
        threading.Thread(target=streznik.run, daemon=True).start()
        pocakaj(lambda: streznik.started and streznik.servers, opis="uvicorn zagnan")
        naslov = "http://127.0.0.1:%d" % streznik.servers[0].sockets[0].getsockname()[1]
        prejeto = []

        def beri():
            with httpx.stream("GET", naslov + "/api/dogodki", timeout=10) as r:
                for vrstica in r.iter_lines():
                    if vrstica.startswith("data: "):
                        prejeto.append(json.loads(vrstica[6:]))
                        if any(s["tip"] == "prihod" and s["podatki"]["registrska"] == "MB SSE 1" for s in prejeto):
                            return

        try:
            nit = threading.Thread(target=beri, daemon=True)
            nit.start()
            pocakaj(lambda: any(s["tip"] == "vodilo" and s["podatki"]["povezano"] for s in prejeto), opis="tok SSE povezan z vodilom")
            httpx.post(naslov + "/api/prihod", json={"parkirisce": "p1", "registrska": "MB SSE 1"})
            nit.join(8)
            self.assertFalse(nit.is_alive(), "obvestilo o prihodu ni prišlo po toku SSE")
            self.assertIn("poslano:vozilo.prihod", [s["tip"] for s in prejeto])
        finally:
            streznik.should_exit = True


@unittest.skipUnless(_rabbitmq_tece(), "RabbitMQ ne teče")
class TestOdpornost(unittest.TestCase):
    @classmethod
    def tearDownClass(cls):
        pocisti()

    def test_brez_vodila_aplikacija_vrne_503(self):
        with TestClient(aplikacija.ustvari_app(url=NAPACEN_URL, poslusaj=False)) as c:
            r = c.post("/api/prihod", json={"parkirisce": "p1", "registrska": "MB 1"})
            self.assertEqual(r.status_code, 503)
            self.assertFalse(c.get("/api/stanje").json()["vodilo"])
            self.assertTrue(c.get("/api/dnevnik").json()[0]["tip"].startswith("neposlano:"))

    def test_dogodek_pocaka_v_vrsti_dokler_se_storitev_ne_zazene(self):
        obj = vodilo.Objavitelj()
        obj.objavi(vodilo.DOGODKI, "vozilo.prihod.p3", dogodek("vozilo.prihod", registrska="MB KASNEJE", parkirisce="p3", cas="2026-12-07T08:00"))
        obj.zapri()
        time.sleep(0.3)
        z = zasedenost.Zasedenost(CENIK, pot=None)                 # storitev se zažene šele zdaj
        ustavljen = threading.Event()
        threading.Thread(target=vodilo.poslusaj, args=(vodilo.VRSTA_ZASEDENOST, z.obdelaj, ustavljen), daemon=True).start()
        try:
            pocakaj(lambda: z.posnetek()["parkirisca"][2]["zasedeno"] == 1, opis="zakasnjen dogodek obdelan")
        finally:
            ustavljen.set()
            time.sleep(0.5)


if __name__ == "__main__":
    unittest.main()
