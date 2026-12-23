"""Testi nadgradenj končne aplikacije: OpenRouteService, javni API /parking, XML (XSD, XSLT), računski proces
prek poimenovane cevi, pomočnik z LLM, polnilnice, tok gRPC in dogodkovno vodilo RabbitMQ (seje, obračun)."""

import json
import os
import sys
import tempfile
import threading
import time
import unittest
import uuid
from datetime import datetime
from pathlib import Path

os.environ["VODILO_PREDPONA"] = f"test-{uuid.uuid4().hex[:8]}"     # testi ne motijo prave aplikacije
os.environ["VODILO_UTRIP_S"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fastapi.testclient import TestClient  # noqa: E402
from lxml import etree  # noqa: E402

import app as aplikacija  # noqa: E402
import asistent  # noqa: E402
import cev  # noqa: E402
import llm  # noqa: E402
import nacrt  # noqa: E402
import obracun  # noqa: E402
import odjemalec_cevi  # noqa: E402
import racunski_streznik  # noqa: E402
import storitev_seje  # noqa: E402
import viri  # noqa: E402
import vodilo  # noqa: E402
import xml_izvoz  # noqa: E402
from baza import Baza  # noqa: E402
from osvezevanje import Osvezevalnik  # noqa: E402
from poslusalec_mbajk import PoslusalecMBajk  # noqa: E402
from pot import PesPot  # noqa: E402
from test_naloga6 import GLAVNI_TRG, VREME, Osnova  # noqa: E402

ZDAJ = datetime(2026, 11, 30, 10, 0)          # ponedeljek
GEO = lambda q: [{"ime": "Glavni trg, Maribor", "lat": GLAVNI_TRG[0], "lon": GLAVNI_TRG[1]}] if "glavni" in q.lower() else []  # noqa: E731


class Odgovor:
    def __init__(self, status, telo):
        self.status_code, self._telo, self.text = status, telo, json.dumps(telo)

    def json(self):
        return self._telo


class OrsLazni:
    """Nadomestek OpenRouteService: hoja je 1,5× zračna razdalja pri 75 m/min."""

    def __init__(self, status=200):
        self.status = status
        self.klici = []

    def post(self, url, json=None, **_):
        self.klici.append(url)
        if self.status != 200:
            return Odgovor(self.status, {"error": "x"})
        if "matrix" in url:
            cilj = json["locations"][0]
            d = [[nacrt.razdalja_m((lat, lon), (cilj[1], cilj[0])) * 1.5] for lon, lat in json["locations"][1:]]
            return Odgovor(200, {"distances": d, "durations": [[x[0] / 75 * 60] for x in d]})
        a, b = json["coordinates"]
        return Odgovor(200, {"features": [{"geometry": {"coordinates": [a, [(a[0] + b[0]) / 2, a[1]], b]},
                                           "properties": {"summary": {"distance": 420.0, "duration": 330.0}}}]})


def napolni_vse(o: Osnova):
    o.napolni()
    viri.osvezi_vreme(o.baza, lambda: VREME)


class TestOrs(Osnova):
    def setUp(self):
        super().setUp()
        napolni_vse(self)
        self.ors = OrsLazni()
        self.pot = PesPot(self.baza, kljuc="test", seja=self.ors)

    def test_matrika_in_predpomnilnik(self):
        park = self.baza.vrstice("SELECT * FROM parkirisce")
        r1 = self.pot.casi(GLAVNI_TRG, park, najvec_m=1500)
        self.assertTrue(r1)
        self.assertEqual(len(self.ors.klici), 1)
        r2 = self.pot.casi(GLAVNI_TRG, park, najvec_m=1500)
        self.assertEqual(r1, r2)
        self.assertEqual(len(self.ors.klici), 1)              # drugič iz baze, brez klica

    def test_nacrt_uporabi_ors(self):
        park = self.baza.vrstice("SELECT * FROM parkirisce")
        hoja = self.pot.casi(GLAVNI_TRG, park, najvec_m=1500)
        m = nacrt.nacrtuj(GLAVNI_TRG, ZDAJ, 2, park, [], None, max_hoje_min=30, hoja_pot=hoja)
        pes = [x for x in m if x["nacin"] == "peš"]
        self.assertTrue(all(x["hoja_vir"] == "OpenRouteService" for x in pes if x["parkirisce_id"] in hoja))
        self.assertEqual(pes[0]["hoja_min"], hoja[pes[0]["parkirisce_id"]]["min"])

    def test_napaka_in_brez_kljuca(self):
        slab = PesPot(self.baza, kljuc="napacen", seja=OrsLazni(401))
        self.assertEqual(slab.casi(GLAVNI_TRG, self.baza.vrstice("SELECT * FROM parkirisce"), 1500), {})
        self.assertIn("ključ", slab.zadnja_napaka)
        self.assertEqual(PesPot(self.baza, kljuc="").casi(GLAVNI_TRG, [], 1000), {})
        self.assertIsNone(PesPot(self.baza, kljuc="").crta(GLAVNI_TRG, GLAVNI_TRG))

    def test_crta_za_zemljevid(self):
        r = self.pot.crta((46.56, 15.65), GLAVNI_TRG)
        self.assertEqual((r["m"], r["min"]), (420, 6))
        self.assertEqual(r["tocke"][0], [46.56, 15.65])


class TestJavniApiInXml(Osnova):
    def setUp(self):
        super().setUp()
        napolni_vse(self)
        o = Osvezevalnik(self.baza)
        self.c = TestClient(aplikacija.ustvari_app(self.baza, o, geokodiraj=GEO, pes_pot=PesPot(self.baza, "t", OrsLazni()),
                                                   zdaj_fn=lambda: ZDAJ))

    def test_parking_json(self):
        r = self.c.get("/parking", params={"destination": "Glavni trg 1", "radius": 800, "arrival": "2026-11-30T10:00"}).json()
        self.assertEqual(r["cilj"]["lat"], GLAVNI_TRG[0])
        self.assertTrue(r["parkirisca"])
        self.assertEqual([p["rang"] for p in r["parkirisca"]], list(range(1, len(r["parkirisca"]) + 1)))
        self.assertTrue(all(nacrt.razdalja_m((p["lat"], p["lon"]), GLAVNI_TRG) <= 800 for p in r["parkirisca"]))
        self.assertEqual(r["pes_pot"], "OpenRouteService")
        self.assertEqual(self.c.get("/parking", params={"destination": "Neobstoječa 99"}).status_code, 404)
        self.assertEqual(self.c.get("/parking").status_code, 422)
        po_tocki = self.c.get("/parking", params={"lat": GLAVNI_TRG[0], "lon": GLAVNI_TRG[1], "arrival": "2026-11-30T10:00"}).json()
        self.assertEqual([p["id"] for p in po_tocki["parkirisca"]], [p["id"] for p in r["parkirisca"]])

    def test_parking_xml_po_shemi(self):
        r = self.c.get("/parking", params={"destination": "Glavni trg", "format": "xml", "ev": True})
        self.assertEqual(r.headers["content-type"], "application/xml")
        doc = etree.fromstring(r.content)
        self.assertTrue(xml_izvoz.shema().validate(doc))
        ns = {"p": xml_izvoz.NS}
        self.assertGreater(len(doc.xpath("//p:moznost", namespaces=ns)), 0)
        self.assertEqual(doc.xpath("string(/p:priporocila/p:zahteva/p:radij)", namespaces=ns), "800")
        # Accept: application/xml da isti rezultat brez parametra format
        self.assertTrue(self.c.get("/parking", params={"destination": "Glavni trg"}, headers={"Accept": "application/xml"}).text.startswith("<?xml"))
        self.assertEqual(self.c.get("/sheme/parkiranje.xsd").status_code, 200)

    def test_shema_zavrne_napacen_dokument(self):
        slab = etree.fromstring(f'<potrdilo xmlns="{xml_izvoz.NS}" stevilka="1" izdano="2026-11-30T10:00:00"><vozilo registrska="?"/></potrdilo>'.encode())
        self.assertFalse(xml_izvoz.shema().validate(slab))

    def test_potrdilo_xml_in_xslt(self):
        seja = {"id": "abc123", "registrska": "MB AB 123", "parkirisce_id": "m1", "parkirisce": "Rakušev trg", "zacetek": "2026-11-30T09:10",
                "konec": "2026-11-30T11:30", "trajanje_min": 140, "cena_na_uro": 1.6, "placljivih_ur": 2.33, "cena_eur": 3.73,
                "obracunal": "obracun-A", "stanje": "obracunana", "posodobljeno": "2026-11-30T11:30:05"}
        x = xml_izvoz.potrdilo(seja)
        self.assertTrue(xml_izvoz.shema().validate(etree.fromstring(x)))
        html = xml_izvoz.potrdilo_html(x)
        self.assertIn("3.73 €", html)
        self.assertIn("2 h 20 min", html)
        with self.assertRaises(xml_izvoz.NeveljavenXml):
            xml_izvoz.potrdilo({**seja, "stanje": "aktivna"})


class TestRacunskiProces(Osnova):
    def setUp(self):
        super().setUp()
        napolni_vse(self)
        self.naslov = cev.naslov(f"test-{uuid.uuid4().hex[:8]}")
        self.racunski = racunski_streznik.Streznik(self.naslov)
        threading.Thread(target=self.racunski.zazeni, daemon=True).start()
        self.odj = odjemalec_cevi.OdjemalecCevi(self.naslov, casovna_omejitev=3, zamik=0.05)
        for _ in range(50):
            try:
                self.odj.zahteva("ping", poskusi=1)
                break
            except odjemalec_cevi.CevNiNaVoljo:
                time.sleep(0.05)
        self.c = TestClient(aplikacija.ustvari_app(self.baza, Osvezevalnik(self.baza), geokodiraj=GEO, cev=self.odj))

    def tearDown(self):
        self.odj.zapri()
        self.racunski.ustavi()
        super().tearDown()

    TELO = {"lat": GLAVNI_TRG[0], "lon": GLAVNI_TRG[1], "datum": "2026-11-30", "ura": "10:00", "trajanje_ur": 2}

    def test_nacrt_izracuna_racunski_proces(self):
        r = self.c.post("/api/nacrt", json=self.TELO).json()
        self.assertEqual(r["racunal"]["kje"], "računski proces")
        self.assertEqual(r["racunal"]["pid"], os.getpid())     # v testu teče v isti proces, v praksi ločen
        lokalno = nacrt.nacrtuj(GLAVNI_TRG, ZDAJ, 2, self.baza.vrstice("SELECT * FROM parkirisce"), self.baza.vrstice("SELECT * FROM mbajk_postaja"),
                                self.baza.nastavitev("placljivost"), dez=False)
        self.assertEqual([m["parkirisce_id"] for m in r["moznosti"]], [m["parkirisce_id"] for m in lokalno[:8]])

    def test_brez_procesa_racuna_lokalno_in_to_oznaci(self):
        self.racunski.ustavi()
        self.odj.zapri()
        time.sleep(0.1)
        r = self.c.post("/api/nacrt", json=self.TELO).json()
        self.assertEqual(r["racunal"]["kje"], "lokalno")
        self.assertIn("ni na voljo", r["racunal"]["razlog"])
        self.assertTrue(r["moznosti"])

    def test_neveljaven_zahtevek_ne_podre_procesa(self):
        with self.assertRaises(odjemalec_cevi.NapakaStreznika) as e:
            self.odj.zahteva("nacrt", {"cilj": "x"})
        self.assertEqual(e.exception.koda, "NEVELJAVEN_ZAHTEVEK")
        self.assertIn("pid", self.odj.zahteva("ping")["rezultat"])
        self.assertTrue(self.c.get("/api/sistem").json()["racunski_proces"]["deluje"])


class LazniModel:
    """Nadomestek Groq: prvi klic vrne parametre, drugi izbiro (lahko tudi izmišljeno parkirišče)."""

    def __init__(self, izbira_id=None):
        self.izbira_id = izbira_id
        self.sporocila = []

    def __call__(self, sporocila):
        self.sporocila.append(sporocila)
        if "izlušči" in sporocila[0]["content"]:
            return json.dumps({"cilj": "Služba", "shranjeni_cilj": "Služba", "datum": "2026-12-01", "ura": "09:00",
                               "trajanje_ur": 3, "elektricni": True, "max_hoje_min": 20, "mbajk": False})
        moznosti = json.loads(sporocila[1]["content"].split("dejstev ne spreminjaj):\n", 1)[1])
        izbira = self.izbira_id or moznosti[0]["parkirisce_id"]
        return "```json\n" + json.dumps({"povzetek": "Najbolje je parkirati blizu.", "izbira": [{"parkirisce_id": izbira, "nacin": "peš", "razlog": "najcenejše"}],
                                          "opozorilo": None}) + "\n```"


class TestPomocnik(Osnova):
    def setUp(self):
        super().setUp()
        napolni_vse(self)
        self.baza.izvedi("INSERT INTO cilj (ime, naslov, lat, lon) VALUES ('Služba', 'Smetanova 17', 46.5590, 15.6380)")

    def app(self, model):
        return TestClient(aplikacija.ustvari_app(self.baza, Osvezevalnik(self.baza), geokodiraj=GEO, llm_klic=model, zdaj_fn=lambda: ZDAJ))

    def test_naravni_jezik_do_nacrta(self):
        model = LazniModel()
        r = self.app(model).post("/api/asistent", json={"besedilo": "jutri ob 9h grem v službo za 3 ure, imam električni avto"}).json()
        self.assertEqual(r["razumel"]["datum"], "2026-12-01")
        self.assertEqual(r["cilj"]["vir"], "shranjeni cilj")
        self.assertTrue(r["moznosti"])
        self.assertEqual(r["razlaga"]["izbira"][0]["parkirisce_id"], r["moznosti"][0]["parkirisce_id"])
        self.assertIn("2026-11-30", model.sporocila[0][1]["content"])         # model dobi današnji datum
        self.assertIn("Služba", model.sporocila[0][1]["content"])             # in seznam shranjenih ciljev

    def test_izmisljeno_parkirisce_zavrzemo(self):
        r = self.app(LazniModel(izbira_id="izmisljeno-99")).post("/api/asistent", json={"besedilo": "v službo"}).json()
        self.assertEqual(r["razlaga"]["izbira"][0]["parkirisce_id"], r["moznosti"][0]["parkirisce_id"])
        self.assertIn("ni izbral", r["razlaga"]["opozorilo"])

    def test_brez_kljuca_in_neveljaven_json(self):
        self.assertEqual(self.app(None).post("/api/asistent", json={"besedilo": "v službo"}).status_code, 503)
        with self.assertRaises(llm.LlmNapaka):
            asistent.razumi(lambda s: "ni json", "jutri", ZDAJ, [])
        self.assertEqual(self.app(lambda s: "{}").post("/api/asistent", json={"besedilo": "v službo"}).status_code, 502)


class TestPolnilniceInTok(Osnova):
    def test_polnilnice_in_bonus_v_nacrtu(self):
        self.napolni()
        n = viri.osvezi_polnilnice(self.baza, lambda: {"elements": [
            {"type": "node", "id": 1, "lat": 46.5582, "lon": 15.6448, "tags": {"amenity": "charging_station", "name": "Polnilnica Glavni trg", "capacity": "2"}},
            {"type": "node", "id": 2, "lat": 46.56, "lon": 15.65, "tags": {"amenity": "charging_station", "access": "private"}}]})
        self.assertEqual(n, 1)
        park = [{"id": "x", "ime": "Ob polnilnici", "tip": "lastno", "vir": "uporabnik", "lat": 46.5583, "lon": 15.6449,
                 "cena_na_uro": 1.0, "mest_ev": 0}]
        brez = nacrt.nacrtuj(GLAVNI_TRG, ZDAJ, 1, park, [], None, elektricni=True)[0]
        z = nacrt.nacrtuj(GLAVNI_TRG, ZDAJ, 1, park, [], None, elektricni=True, polnilnice=self.baza.vrstice("SELECT * FROM polnilnica"))[0]
        self.assertEqual(round(brez["ocena"] - z["ocena"], 2), 1.0)
        self.assertEqual(z["polnilnica"]["ime"], "Polnilnica Glavni trg")

    def test_tok_grpc_posodobi_bazo_in_objavi(self):
        viri.osvezi_mbajk(self.baza, self.stub)
        objave = []
        tok = PoslusalecMBajk(self.baza, self.stub, objave.append, interval_s=1)
        tok.zazeni()
        time.sleep(0.3)
        self.gbfs.kolesa["1"] = 2
        for _ in range(100):
            if objave:
                break
            time.sleep(0.05)
        tok.ustavi()
        self.assertEqual((objave[0]["id"], objave[0]["prej_kolesa"], objave[0]["kolesa"]), ("1", 5, 2))
        self.assertEqual(self.baza.vrstice("SELECT kolesa FROM mbajk_postaja WHERE id='1'")[0]["kolesa"], 2)

    def test_osvezitev_vira_pride_kot_obvestilo_tudi_brez_vodila(self):
        o = Osvezevalnik(self.baza)
        o.dodaj("vreme", "REST", "Vreme", 1800, lambda: viri.osvezi_vreme(self.baza, lambda: VREME))
        app = aplikacija.ustvari_app(self.baza, o)
        prejeto = []
        app.state.vodilo.razposlji = prejeto.append
        o.osvezi("vreme")
        self.assertEqual((prejeto[0]["tip"], prejeto[0]["podatki"]["vir"], prejeto[0]["podatki"]["ok"]), ("vir.osvezen", "vreme", True))


def _rabbitmq_tece() -> bool:
    try:
        vodilo.povezi().close()
        return True
    except vodilo.VodiloNiNaVoljo:
        return False


def pocakaj(pogoj, sekund=8.0, opis="pogoj"):
    konec = time.time() + sekund
    while time.time() < konec:
        r = pogoj()
        if r:
            return r
        time.sleep(0.05)
    raise AssertionError(f"ni izpolnjeno v {sekund} s: {opis}")


@unittest.skipUnless(_rabbitmq_tece(), "RabbitMQ ne teče (docker compose up -d)")
class TestVodiloSeje(unittest.TestCase):
    """Prava komunikacija prek RabbitMQ: aplikacija, storitev sej in dva primerka obračuna."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.baza = Baza(Path(cls.tmp.name) / "t.db")
        cls.baza.izvedi("INSERT INTO parkirisce (id, ime, tip, lat, lon, cena_na_uro, vir) VALUES ('m1', 'Rakušev trg', 'ograjeno', 46.5615, 15.6512, 1.6, 'marprom')")
        cls.baza.nastavi("placljivost", {"delavnik": {"od": 6, "do": 22}, "sobota": {"od": 8, "do": 13}})
        cls.ustavljen = threading.Event()
        cls.seje = storitev_seje.StoritevSej(cls.baza)
        cls.obracuna = [obracun.Obracun("obracun-A", 0.1), obracun.Obracun("obracun-B", 0.1)]
        threading.Thread(target=vodilo.poslusaj, args=(vodilo.VRSTA_SEJE, cls.seje.obdelaj, cls.ustavljen), daemon=True,
                         kwargs={"utrip": {"ime": "seje"}}).start()
        for o in cls.obracuna:
            threading.Thread(target=vodilo.poslusaj, args=(vodilo.VRSTA_OBRACUN, o.obdelaj, cls.ustavljen), daemon=True).start()
        cls.c = TestClient(aplikacija.ustvari_app(cls.baza, Osvezevalnik(cls.baza), vodilo_url=vodilo.URL))
        cls.c.__enter__()
        pocakaj(lambda: cls.c.get("/api/sistem").json()["vodilo"]["povezano"], opis="aplikacija povezana z vodilom")

    @classmethod
    def tearDownClass(cls):
        cls.c.__exit__(None, None, None)
        cls.ustavljen.set()
        time.sleep(0.5)
        p = vodilo.povezi()
        k = p.channel()
        for v in (vodilo.VRSTA_SEJE, vodilo.VRSTA_OBRACUN, vodilo.VRSTA_NAPAKE, vodilo.VRSTA_POTISNA):
            k.queue_delete(v)
        for i in (vodilo.DOGODKI, vodilo.OBVESTILA, vodilo.NAPAKE):
            k.exchange_delete(i)
        p.close()

    def seja(self, id_):
        r = self.baza.vrstice("SELECT * FROM seja WHERE id=?", (id_,))
        return r[0] if r else None

    def test_seja_od_zacetka_do_potrdila(self):
        r = self.c.post("/api/seje", json={"parkirisce_id": "m1", "registrska": "mb ab-123", "zacetek": "2026-11-30T09:10"})
        self.assertEqual(r.status_code, 202)
        id_ = r.json()["seja_id"]
        pocakaj(lambda: self.seja(id_), opis="seja zapisana")
        self.assertEqual(self.seja(id_)["registrska"], "MB AB 123")
        pocakaj(lambda: any(z["parkirisce_id"] == "m1" for z in self.c.get("/api/zasedenost").json()["parkirisca"]), opis="zasedenost")
        self.assertEqual(self.c.get(f"/api/seje/{id_}/potrdilo").status_code, 409)
        self.c.post(f"/api/seje/{id_}/konec", json={"konec": "2026-11-30T11:30"})
        pocakaj(lambda: self.seja(id_)["stanje"] == "obracunana", opis="obračun")
        s = self.seja(id_)
        self.assertEqual((s["trajanje_min"], s["cena_eur"]), (140, 3.73))       # 2,33 plačljive ure × 1,60 €
        self.assertIn(s["obracunal"], ("obracun-A", "obracun-B"))
        self.assertIn("3.73 €", self.c.get(f"/api/seje/{id_}/potrdilo").text)
        self.assertTrue(any(d["tip"] == "seja" for d in self.c.get("/api/dnevnik").json()))

    def test_isto_vozilo_ne_more_parkirati_dvakrat(self):
        id1 = self.c.post("/api/seje", json={"parkirisce_id": "m1", "registrska": "CE 777"}).json()["seja_id"]
        pocakaj(lambda: self.seja(id1), opis="prva seja")
        id2 = self.c.post("/api/seje", json={"parkirisce_id": "m1", "registrska": "CE 777"}).json()["seja_id"]
        pocakaj(lambda: any(d["tip"] == "seja.zavrnjena" and d["podatki"]["seja_id"] == id2 for d in self.c.get("/api/dnevnik").json()), opis="zavrnitev")
        self.assertIsNone(self.seja(id2))

    def test_dva_primerka_obracuna_in_vrsta_napak(self):
        pred = [o.obdelanih for o in self.obracuna]
        ids = []
        for i in range(6):
            id_ = self.c.post("/api/seje", json={"parkirisce_id": "m1", "registrska": f"KP {i}00", "zacetek": "2026-11-30T08:00"}).json()["seja_id"]
            ids.append(id_)
        for id_ in ids:
            pocakaj(lambda: self.seja(id_), opis="seja")
            self.c.post(f"/api/seje/{id_}/konec", json={"konec": "2026-11-30T09:00"})
        pocakaj(lambda: all(self.seja(i)["stanje"] == "obracunana" for i in ids), opis="vsi obračuni")
        self.assertTrue(all(o.obdelanih > p for o, p in zip(self.obracuna, pred)), "oba primerka morata dobiti delo")
        p = vodilo.povezi()
        k = p.channel()
        k.basic_publish("", vodilo.VRSTA_OBRACUN, b"to ni json")
        pocakaj(lambda: k.queue_declare(vodilo.VRSTA_NAPAKE, passive=True).method.message_count >= 1, opis="DLQ")
        p.close()

    def test_srcni_utrip_storitve(self):
        pocakaj(lambda: any(s["ime"] == "seje" and s["ziva"] for s in self.c.get("/api/sistem").json()["vodilo"]["storitve"]), opis="utrip")


class TestBrezVodila(Osnova):
    def test_seja_brez_rabbitmq_vrne_503(self):
        self.napolni()
        c = TestClient(aplikacija.ustvari_app(self.baza, Osvezevalnik(self.baza), vodilo_url="amqp://guest:guest@127.0.0.1:5999/%2F"))
        self.assertEqual(c.post("/api/seje", json={"parkirisce_id": "m1", "registrska": "MB 1"}).status_code, 503)
        self.assertEqual(c.post("/api/seje", json={"parkirisce_id": "neobstaja", "registrska": "MB 1"}).status_code, 404)
        s = c.get("/api/sistem").json()
        self.assertFalse(s["vodilo"]["povezano"])
        self.assertIn("parkirisce", s["baza"])


if __name__ == "__main__":
    unittest.main()
