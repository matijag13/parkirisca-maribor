import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import grpc  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

import app as aplikacija  # noqa: E402
import mbajk_streznik  # noqa: E402
import nacrt  # noqa: E402
import viri  # noqa: E402
from baza import Baza  # noqa: E402
from osvezevanje import Osvezevalnik  # noqa: E402
from stubs import pb, pb_grpc  # noqa: E402

FIX = Path(__file__).resolve().parent / "fixtures"
GLAVNI_TRG = (46.557554, 15.645287)


def html(kljuc):
    strani = {**viri.marprom_parser.STRANI, **viri.marprom_cone.STRANI_CONE}
    return (FIX / strani[kljuc]["datoteka"]).read_text(encoding="utf-8")


ULICE = {"Orožnova": (46.5585, 15.6430), "Slomškov trg": (46.5590, 15.6440), "Aškerčeva": (46.5600, 15.6470),
         "Gregorčičeva": (46.5610, 15.6420), "Ulica talcev": (46.5568, 15.6513), "Meljska": (46.5620, 15.6600),
         "Plinarniška": (46.5630, 15.6580), "Betnavska": (46.5509, 15.6408), "Cesta zmage": (46.5473, 15.6376),
         "Koresova": (46.5498, 15.6372), "Osojnikova": (46.5518, 15.6644)}
GEO_KLICI = []


def geo(naslov):
    GEO_KLICI.append(naslov)
    return ULICE.get(naslov.replace(", Maribor", ""))


def osvezi_marprom(baza):
    return viri.osvezi_marprom(baza, html, geo)


def px(koda):
    return (FIX / f"{koda}.px").read_bytes()


VREME = {"hourly": {"time": [f"2026-11-30T{h:02d}:00" for h in range(24)], "temperature_2m": [3.0] * 24,
                    "precipitation_probability": [10] * 12 + [80] * 12, "precipitation": [0.0] * 24, "weather_code": [3] * 24}}


class GbfsLazni:
    """Nadomestek javnega vira GBFS: dve postaji blizu centra in ena na Taboru."""

    def __init__(self):
        self.kolesa = {"1": 5, "2": 0, "3": 7}
        self.klici = 0

    def __call__(self, feed):
        self.klici += 1
        if feed == "station_information":
            return {"data": {"stations": [
                {"station_id": "1", "name": "GLAVNI TRG", "address": "Glavni trg", "lat": 46.5580, "lon": 15.6450, "capacity": 20},
                {"station_id": "2", "name": "TABOR", "address": "Ulica Pariške komune", "lat": 46.5500, "lon": 15.6350, "capacity": 15},
                {"station_id": "3", "name": "EUROPARK", "address": "Pobreška cesta", "lat": 46.5530, "lon": 15.6550, "capacity": 20}]}}
        return {"last_updated": 1795946695, "data": {"stations": [
            {"station_id": k, "num_bikes_available": v, "num_docks_available": 10, "is_installed": True, "is_renting": True,
             "last_reported": 1795946000} for k, v in self.kolesa.items()]}}


class Osnova(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.baza = Baza(Path(self.tmp.name) / "t.db")
        self.gbfs = GbfsLazni()
        self.streznik, vrata = mbajk_streznik.zazeni("localhost:0", mbajk_streznik.Storitev(self.gbfs, starost_stanja_s=0, spanje=lambda s: None))
        self.kanal = grpc.insecure_channel(f"localhost:{vrata}")
        self.stub = pb_grpc.MBajkStoritevStub(self.kanal)

    def tearDown(self):
        self.kanal.close()
        self.streznik.stop(0)
        self.tmp.cleanup()

    def napolni(self):
        osvezi_marprom(self.baza)
        viri.osvezi_surs(self.baza, px)
        viri.osvezi_vreme(self.baza, lambda: VREME)
        viri.osvezi_mbajk(self.baza, self.stub)


class TestViri(Osnova):
    def test_marprom_strganje(self):
        n = osvezi_marprom(self.baza)
        self.assertEqual(n, 3 + 11 + 2)        # ograjena + ulice bele cone (brez »Koroška kampus« in kode 315) + Pohorje
        p = self.baza.vrstice("SELECT * FROM parkirisce WHERE id LIKE 'm%' ORDER BY id")
        self.assertEqual([(x["ime"], x["mest"], x["cena_na_uro"]) for x in p],
                         [("Rakušev trg", 86, 1.6), ("Mlinska ulica", 53, 1.6), ("Sodna ulica/Ulica talcev", 121, 1.6)])
        self.assertEqual(self.baza.nastavitev("placljivost")["delavnik"], {"od": 6, "do": 22})

    def test_bela_cona(self):
        import json
        osvezi_marprom(self.baza)
        k = {x["ime"]: x for x in self.baza.vrstice("SELECT * FROM parkirisce WHERE tip='bela cona'")}
        self.assertEqual(k["Koresova (bela cona 313)"]["cena_na_uro"], 0.6)
        self.assertEqual(k["Orožnova (bela cona 311)"]["cena_na_uro"], 1.8)
        self.assertIn("le del ulice", k["Gregorčičeva (bela cona 312)"]["opomba"])
        self.assertFalse([x for x in k if "315" in x])                  # koda 315 je samo za avtodome
        self.assertEqual(json.loads(k["Koresova (bela cona 313)"]["placljivost"])["delavnik"], {"od": 8, "do": 20})
        self.assertEqual(json.loads(k["Osojnikova (bela cona 316)"]["placljivost"]), {"delavnik": {"od": 6, "do": 18}})

    def test_pohorje_in_geokodiranje_v_predpomnilniku(self):
        GEO_KLICI.clear()
        osvezi_marprom(self.baza)
        prvic = len(GEO_KLICI)
        p = {x["ime"]: x for x in self.baza.vrstice("SELECT * FROM parkirisce WHERE id LIKE 'h%'")}
        self.assertEqual((p["Vzpenjača 1 (pod Pohorjem)"]["mest"], p["Vzpenjača 1 (pod Pohorjem)"]["cena_na_uro"]), (270, 1.0))
        self.assertNotIn("Snežni stadion (pod Pohorjem)", p)            # lokacija ni znana: ne ugibamo
        osvezi_marprom(self.baza)
        self.assertEqual(len(GEO_KLICI), prvic)                         # drugič vse iz baze, brez zahtevkov

    def test_marprom_ne_brise_lastnih_parkirisc(self):
        self.baza.izvedi("INSERT INTO parkirisce (id, ime, tip, lat, lon, vir) VALUES ('u1','Moje','lastno',46.55,15.64,'uporabnik')")
        osvezi_marprom(self.baza)
        self.assertEqual(len(self.baza.vrstice("SELECT * FROM parkirisce WHERE vir='uporabnik'")), 1)

    def test_surs_pcaxis(self):
        viri.osvezi_surs(self.baza, px)
        mar = self.baza.vrstice("SELECT * FROM surs WHERE tabela='2281296S' AND obmocje='Maribor' AND kazalnik='Osebni avto - skupaj' AND leto='2025'")
        self.assertEqual(mar[0]["vrednost"], 79153)
        self.assertTrue(self.baza.vrstice("SELECT * FROM surs WHERE tabela='2221110S' AND obmocje='Maribor'"))
        self.assertFalse(self.baza.vrstice("SELECT * FROM surs WHERE kazalnik LIKE '..%'"))

    def test_vreme_rest(self):
        self.assertEqual(viri.osvezi_vreme(self.baza, lambda: VREME), 24)

    def test_mbajk_grpc(self):
        self.assertEqual(viri.osvezi_mbajk(self.baza, self.stub), 3)
        p = {x["id"]: x for x in self.baza.vrstice("SELECT * FROM mbajk_postaja")}
        self.assertEqual((p["1"]["ime"], p["1"]["kolesa"]), ("Glavni Trg", 5))
        self.assertEqual(len(self.baza.vrstice("SELECT * FROM mbajk_zgodovina")), 3)

    def test_mbajk_storitev_ni_zagnana(self):
        stub = pb_grpc.MBajkStoritevStub(grpc.insecure_channel("localhost:1"))
        with self.assertRaisesRegex(RuntimeError, "ni zagnana"):
            viri.osvezi_mbajk(self.baza, stub)


OVERPASS = {"elements": [
    {"type": "node", "id": 1, "lat": 46.5520, "lon": 15.6500, "tags": {"amenity": "parking", "name": "Europark", "access": "customers", "fee": "no", "capacity": "1200"}},
    {"type": "way", "id": 2, "center": {"lat": 46.5490, "lon": 15.6400}, "tags": {"amenity": "parking", "capacity": "40", "parking": "surface"}},
    {"type": "way", "id": 3, "center": {"lat": 46.5600, "lon": 15.6300}, "tags": {"amenity": "parking", "name": "Zasebno", "access": "private"}},
    {"type": "way", "id": 4, "center": {"lat": 46.5610, "lon": 15.6310}, "tags": {"amenity": "parking", "capacity": "4"}},
    {"type": "way", "id": 5, "center": {"lat": 46.5615, "lon": 15.6512}, "tags": {"amenity": "parking", "name": "Rakušev trg (OSM)"}},
    {"type": "way", "id": 7, "center": {"lat": 46.5497, "lon": 15.6340}, "tags": {"amenity": "parking", "parking": "surface", "park_ride": "yes"}},
    {"type": "node", "id": 6, "lat": 46.5530, "lon": 15.6450, "tags": {"amenity": "parking", "name": "Garaža", "fee": "yes", "parking": "multi-storey", "capacity": "abc"}},
]}


class TestOsm(Osnova):
    def test_filtriranje_in_cene(self):
        osvezi_marprom(self.baza)
        self.assertEqual(viri.osvezi_osm(self.baza, lambda: OVERPASS), 4)
        p = {x["id"]: x for x in self.baza.vrstice("SELECT * FROM parkirisce WHERE vir='osm'")}
        self.assertEqual(set(p), {"on1", "ow2", "on6", "ow7"})
        self.assertEqual(p["ow7"]["ime"], "P+R Parkirišče (na prostem)")   # neimenovano brez števila mest je vključeno            # brez zasebnega, majhnega neimenovanega in podvojenega Marproma
        self.assertEqual((p["on1"]["cena_na_uro"], p["on1"]["cena_znana"]), (0.0, 1))
        self.assertIn("samo za stranke", p["on1"]["opomba"])
        self.assertEqual((p["on6"]["cena_na_uro"], p["on6"]["cena_znana"], p["on6"]["mest"]), (1.6, 0, None))
        self.assertEqual(p["ow2"]["ime"], "Parkirišče (na prostem, 40 mest)")
        self.assertEqual(len(self.baza.vrstice("SELECT * FROM parkirisce WHERE vir='marprom'")), 16)   # Marprom ostane

    def test_podvojitev_tudi_brez_marproma_v_bazi(self):
        viri.osvezi_osm(self.baza, lambda: OVERPASS)
        self.assertFalse(self.baza.vrstice("SELECT * FROM parkirisce WHERE id='ow5'"))

    def test_migracija_stare_baze(self):
        import sqlite3
        pot = Path(self.tmp.name) / "stara.db"
        c = sqlite3.connect(pot)
        c.execute("CREATE TABLE parkirisce (id TEXT PRIMARY KEY, ime TEXT NOT NULL, tip TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL, "
                  "mest INTEGER, mest_ev INTEGER DEFAULT 0, cena_na_uro REAL NOT NULL DEFAULT 0, vir TEXT NOT NULL, opomba TEXT DEFAULT '', posodobljeno TEXT)")
        c.commit(); c.close()
        b = Baza(pot)
        viri.osvezi_osm(b, lambda: OVERPASS)
        self.assertEqual(len(b.vrstice("SELECT * FROM parkirisce")), 4)

    def test_nacrt_oznaci_neznano_ceno(self):
        viri.osvezi_osm(self.baza, lambda: OVERPASS)
        m = nacrt.nacrtuj(GLAVNI_TRG, datetime(2026, 11, 30, 10), 2, self.baza.vrstice("SELECT * FROM parkirisce"), [], {"delavnik": {"od": 6, "do": 22}}, max_hoje_min=30)
        po_id = {x["parkirisce_id"]: x for x in m}
        self.assertFalse(po_id["on6"]["cena_znana"])
        self.assertTrue(po_id["on1"]["cena_znana"])


class TestGrpc(Osnova):
    def test_seznam_in_postaja(self):
        self.assertEqual(len(self.stub.SeznamPostaj(pb.SeznamZahtevek()).postaje), 3)
        self.assertEqual(self.stub.PridobiPostajo(pb.PostajaZahtevek(id="3")).kolesa, 7)
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.PridobiPostajo(pb.PostajaZahtevek(id="x"))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.NOT_FOUND)

    def test_najblizje_s_kolesi(self):
        z = self.stub.NajblizjePostaje(pb.BlizuZahtevek(lat=46.5500, lon=15.6350, stevilo=1, samo_s_kolesi=True)).zadetki
        self.assertNotEqual(z[0].postaja.id, "2")      # Tabor nima koles
        self.assertEqual(len(self.stub.NajblizjePostaje(pb.BlizuZahtevek(lat=46.55, lon=15.635, stevilo=5)).zadetki), 3)

    def test_neveljavne_koordinate(self):
        with self.assertRaises(grpc.RpcError) as cm:
            self.stub.NajblizjePostaje(pb.BlizuZahtevek(lat=0, lon=0))
        self.assertEqual(cm.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

    def test_tok_sprememb(self):
        prvotno = self.gbfs.__call__

        def spremenljivo(feed, stevec=[0]):
            if feed == "station_status":
                stevec[0] += 1
                self.gbfs.kolesa["1"] = 5 + stevec[0]
            return prvotno(feed)
        self.streznik.stop(0)
        self.streznik, vrata = mbajk_streznik.zazeni("localhost:0", mbajk_streznik.Storitev(spremenljivo, starost_stanja_s=0, spanje=lambda s: None))
        stub = pb_grpc.MBajkStoritevStub(grpc.insecure_channel(f"localhost:{vrata}"))
        spremembe = list(stub.TokSprememb(pb.TokZahtevek(interval_s=1, najvec=2), timeout=5))
        self.assertEqual([s.postaja.id for s in spremembe], ["1", "1"])
        self.assertEqual(spremembe[1].postaja.kolesa, spremembe[1].prej_kolesa + 1)

    def test_vir_gbfs_ni_dosegljiv(self):
        import requests

        def napaka(feed):
            raise requests.ConnectionError("ni omrežja")
        self.streznik.stop(0)
        self.streznik, vrata = mbajk_streznik.zazeni("localhost:0", mbajk_streznik.Storitev(napaka))
        stub = pb_grpc.MBajkStoritevStub(grpc.insecure_channel(f"localhost:{vrata}"))
        with self.assertRaises(grpc.RpcError) as cm:
            stub.SeznamPostaj(pb.SeznamZahtevek())
        self.assertEqual(cm.exception.code(), grpc.StatusCode.UNAVAILABLE)

    def test_predpomnjenje_vira(self):
        s = mbajk_streznik.Storitev(self.gbfs, starost_stanja_s=60)
        s._postaje(); s._postaje(); s._postaje()
        self.assertEqual(self.gbfs.klici, 2)           # info + stanje samo enkrat


class TestOsvezevanje(Osnova):
    def test_zapadli_in_napaka_ne_unici_podatkov(self):
        o = Osvezevalnik(self.baza)
        stanje = {"ok": True}

        def vreme():
            if not stanje["ok"]:
                raise ConnectionError("Open-Meteo ne odgovarja")
            return viri.osvezi_vreme(self.baza, lambda: VREME)
        o.dodaj("vreme", "REST", "x", 1800, vreme)
        self.assertEqual(o.zapadli(), ["vreme"])
        self.assertTrue(o.osvezi("vreme")[0])
        self.assertEqual(o.zapadli(), [])
        stanje["ok"] = False
        ok, sporocilo = o.osvezi("vreme")
        self.assertFalse(ok)
        v = self.baza.viri()[0]
        self.assertEqual(v["stanje"], "napaka")
        self.assertIn("Open-Meteo", v["napaka"])
        self.assertEqual(len(self.baza.vrstice("SELECT * FROM vreme")), 24)   # stari podatki ostanejo
        self.assertIsNotNone(v["uspesna_osvezitev"])

    def test_po_napaki_ponovni_poskus_po_2_minutah(self):
        o = Osvezevalnik(self.baza)
        o.dodaj("surs", "PC-Axis", "x", 7 * 24 * 3600, lambda: 1 / 0)
        o.osvezi("surs")
        self.assertEqual(o.zapadli(), [])
        star = (datetime.now() - timedelta(minutes=3)).isoformat(timespec="seconds")
        self.baza.izvedi("UPDATE vir SET zadnja_osvezitev=?", (star,))
        self.assertEqual(o.zapadli(), ["surs"])


class TestNacrt(unittest.TestCase):
    PARK = [{"id": "m1", "ime": "Center", "tip": "ograjeno", "vir": "marprom", "lat": 46.5585, "lon": 15.6455, "cena_na_uro": 1.6, "mest_ev": 0},
            {"id": "u1", "ime": "Daleč zastonj", "tip": "lastno", "vir": "uporabnik", "lat": 46.5435, "lon": 15.6550, "cena_na_uro": 0, "mest_ev": 0}]
    POSTAJE = [{"id": "a", "ime": "A", "lat": 46.5440, "lon": 15.6548, "kolesa": 3, "prosta_mesta": 5, "deluje": 1},
               {"id": "b", "ime": "B", "lat": 46.5578, "lon": 15.6452, "kolesa": 0, "prosta_mesta": 4, "deluje": 1}]
    PL = {"delavnik": {"od": 6, "do": 22}, "sobota": {"od": 8, "do": 13}}
    PON = datetime(2026, 11, 30, 10, 0)

    def test_nedelja_na_pohorju_placljiva(self):
        park = [dict(self.PARK[0], placljivost='{"delavnik": {"od": 0, "do": 24}, "sobota": {"od": 0, "do": 24}, "nedelja": {"od": 0, "do": 24}}')]
        m = nacrt.nacrtuj(GLAVNI_TRG, datetime(2026, 11, 29, 10), 2, park, [], self.PL)
        self.assertEqual(m[0]["cena_eur"], 3.2)
        self.assertEqual(nacrt.nacrtuj(GLAVNI_TRG, datetime(2026, 11, 29, 10), 2, self.PARK[:1], [], self.PL)[0]["cena_eur"], 0)

    def test_placljive_ure(self):
        self.assertEqual(nacrt.placljive_ure(datetime(2026, 11, 28, 11), 4, self.PL), 2)   # sobota do 13h
        self.assertEqual(nacrt.placljive_ure(self.PON, 3, None), 3)

    def test_mbajk_moznost_za_oddaljeno_brezplacno_parkirisce(self):
        m = nacrt.nacrtuj(GLAVNI_TRG, self.PON, 4, self.PARK, self.POSTAJE, self.PL)
        mb = [x for x in m if x["nacin"] == "MBajk"]
        self.assertEqual(len(mb), 1)
        self.assertEqual(mb[0]["parkirisce_id"], "u1")
        self.assertEqual(mb[0]["cena_eur"], 0)
        self.assertEqual(m[0]["nacin"], "MBajk")       # zastonj + kolo je najbolje ocenjeno

    def test_brez_koles_ni_mbajk(self):
        postaje = [dict(p, kolesa=0) for p in self.POSTAJE]
        self.assertFalse([x for x in nacrt.nacrtuj(GLAVNI_TRG, self.PON, 4, self.PARK, postaje, self.PL) if x["nacin"] == "MBajk"])

    def test_dez_poslabsa_kolo(self):
        suho = next(x for x in nacrt.nacrtuj(GLAVNI_TRG, self.PON, 4, self.PARK, self.POSTAJE, self.PL) if x["nacin"] == "MBajk")
        dez = next(x for x in nacrt.nacrtuj(GLAVNI_TRG, self.PON, 4, self.PARK, self.POSTAJE, self.PL, dez=True) if x["nacin"] == "MBajk")
        self.assertGreater(dez["ocena"], suho["ocena"])

    def test_omejitev_hoje(self):
        m = nacrt.nacrtuj(GLAVNI_TRG, self.PON, 2, self.PARK, [], self.PL, max_hoje_min=5)
        self.assertEqual([x["parkirisce_id"] for x in m], ["m1"])


class TestApi(Osnova):
    def setUp(self):
        super().setUp()
        self.napolni()
        o = Osvezevalnik(self.baza)
        o.dodaj("vreme", "REST", "Vreme", 1800, lambda: viri.osvezi_vreme(self.baza, lambda: VREME))
        self.c = TestClient(aplikacija.ustvari_app(self.baza, o, geokodiraj=lambda q: [{"ime": "Glavni trg, Maribor", "lat": 46.5575, "lon": 15.6453}]))

    NOVO = {"ime": "Parkirišče Tabor", "lat": 46.5435, "lon": 15.655, "cena_na_uro": 0, "opomba": "brezplačno"}

    def test_crud_lastnega_parkirisca(self):
        r = self.c.post("/api/parkirisca", json=self.NOVO)
        self.assertEqual(r.status_code, 201)
        id_ = r.json()["id"]
        self.assertEqual(self.c.put(f"/api/parkirisca/{id_}", json={**self.NOVO, "ime": "Tabor (zastonj)"}).json()["ime"], "Tabor (zastonj)")
        self.assertEqual(len(self.c.get("/api/parkirisca", params={"vir": "uporabnik"}).json()), 1)
        self.assertEqual(self.c.delete(f"/api/parkirisca/{id_}").status_code, 204)
        self.assertEqual(self.c.delete(f"/api/parkirisca/{id_}").status_code, 404)

    def test_marprom_samo_opomba(self):
        self.assertEqual(self.c.delete("/api/parkirisca/m1").status_code, 403)
        self.assertEqual(self.c.put("/api/parkirisca/m1", json=self.NOVO).status_code, 403)
        self.assertEqual(self.c.patch("/api/parkirisca/m1/opomba", json={"opomba": "vhod z Gregorčičeve"}).json()["opomba"], "vhod z Gregorčičeve")

    def test_lokacija_izven_maribora_zavrnjena(self):
        self.assertEqual(self.c.post("/api/parkirisca", json={**self.NOVO, "lat": 46.05}).status_code, 422)

    def test_filtri_in_iskanje(self):
        self.assertEqual([p["ime"] for p in self.c.get("/api/parkirisca", params={"samo_ev": True}).json()], ["Mlinska ulica"])
        self.assertEqual(len(self.c.get("/api/parkirisca", params={"q": "Koresova"}).json()), 1)
        self.assertEqual({p["cena_na_uro"] for p in self.c.get("/api/parkirisca", params={"max_cena": 1}).json()}, {0.6, 1.0})
        self.assertEqual(len(self.c.get("/api/mbajk", params={"min_koles": 1}).json()), 2)

    def test_crud_ciljev(self):
        c = self.c.post("/api/cilji", json={"ime": "Služba", "lat": 46.559, "lon": 15.638}).json()
        self.assertEqual(self.c.put(f"/api/cilji/{c['id']}", json={**c, "opomba": "FERI"}).json()["opomba"], "FERI")
        self.assertEqual(len(self.c.get("/api/cilji").json()), 1)
        self.assertEqual(self.c.delete(f"/api/cilji/{c['id']}").status_code, 204)
        self.assertEqual(self.c.get("/api/cilji").json(), [])

    def test_nacrt(self):
        self.c.post("/api/parkirisca", json=self.NOVO)
        r = self.c.post("/api/nacrt", json={"lat": GLAVNI_TRG[0], "lon": GLAVNI_TRG[1], "datum": "2026-11-30", "ura": "14:00", "trajanje_ur": 2}).json()
        self.assertTrue(r["moznosti"])
        self.assertTrue(r["dez"])                      # popoldne 80 % padavin v laznem vremenu
        self.assertEqual(r["vreme"]["temperatura"], 3.0)

    def test_naslov_viri_surs_vreme(self):
        self.assertEqual(self.c.get("/api/naslov", params={"q": "Glavni trg"}).json()[0]["lat"], 46.5575)
        self.assertEqual(self.c.post("/api/viri/vreme/osvezi").json()["vir"]["stanje"], "ok")
        self.assertEqual(self.c.post("/api/viri/neznan/osvezi").status_code, 404)
        self.assertIn("2281296S", self.c.get("/api/surs").json())
        self.assertIn("osvezujem", self.c.get("/api/obisk").json())
        self.assertEqual(len(self.c.get("/api/cene-con").json()["cone"]), 8)
        self.assertEqual(self.c.get("/").status_code, 200)


if __name__ == "__main__":
    unittest.main()
