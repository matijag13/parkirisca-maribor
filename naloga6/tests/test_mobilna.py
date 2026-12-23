"""Testi zaledja za mobilno aplikacijo: prijava (Firebase ID token), lastništvo sej, potisna obvestila, zaščita."""

import datetime as dt
import os
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import test_integracija as ti                 # nastavi testno predpono vodila in sys.path
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID
from fastapi.testclient import TestClient
from google.auth import crypt, jwt

import app as aplikacija
import obracun
import nacrt
import obvestila
import okolje
import prazniki
import prevodi
import storitev_seje
import uporabniki
import vodilo
from baza import Baza
from osvezevanje import Osvezevalnik
from test_naloga6 import Osnova

A, B = {"X-Naprava": "a" * 32}, {"X-Naprava": "b" * 32}


def lazna_prijava(zeton):
    if not zeton.startswith("dober-"):
        raise ValueError("slab")
    return {"sub": zeton[6:]}


class TestZeton(unittest.TestCase):
    """Preverjanje pravega podpisa RS256 z lastnim potrdilom namesto Googlovega."""

    @classmethod
    def setUpClass(cls):
        cls.kljuc = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        ime = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "test")])
        zdaj = dt.datetime.now(dt.timezone.utc)
        cls.potrdilo = (x509.CertificateBuilder().subject_name(ime).issuer_name(ime).public_key(cls.kljuc.public_key())
                        .serial_number(1).not_valid_before(zdaj - dt.timedelta(days=1)).not_valid_after(zdaj + dt.timedelta(days=1))
                        .sign(cls.kljuc, hashes.SHA256()).public_bytes(serialization.Encoding.PEM).decode())

    def zeton(self, kljuc=None, **sprememba):
        pem = (kljuc or self.kljuc).private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
        t = int(time.time())
        p = {"iss": "https://securetoken.google.com/moj-projekt", "aud": "moj-projekt", "sub": "u1", "iat": t - 5, "exp": t + 3600, **sprememba}
        return jwt.encode(crypt.RSASigner.from_string(pem, "k1"), p).decode()

    def preveri(self, zeton):
        with mock.patch.dict(os.environ, FIREBASE_PROJEKT="moj-projekt"), \
                mock.patch("google.oauth2.id_token._fetch_certs", return_value={"k1": self.potrdilo}):
            return uporabniki.preveri_firebase(zeton)

    def test_veljaven(self):
        self.assertEqual(self.preveri(self.zeton())["sub"], "u1")

    def test_neveljavni(self):
        t = int(time.time())
        tuj = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        for opis, z in {"drug projekt": self.zeton(aud="tuj"), "drug izdajatelj": self.zeton(iss="https://zlo.si"),
                        "potekel": self.zeton(iat=t - 7200, exp=t - 3600), "tuj podpis": self.zeton(tuj), "ni žeton": "x.y.z"}.items():
            with self.subTest(opis), self.assertRaises(ValueError):
                self.preveri(z)


class TestZascita(Osnova):
    def setUp(self):
        super().setUp()
        self.napolni()
        self.c = TestClient(aplikacija.ustvari_app(self.baza, Osvezevalnik(self.baza), geokodiraj=ti.GEO, preveri_zeton=lazna_prijava))

    def test_geslo_za_urejanje(self):
        novo = {"ime": "Moje", "lat": 46.55, "lon": 15.64}
        with mock.patch.dict(os.environ, UREDI_GESLO="skrivnost"):
            self.assertEqual(self.c.post("/api/parkirisca", json=novo).status_code, 403)
            self.assertEqual(self.c.post("/api/parkirisca", json=novo, headers={"X-Geslo": "skrivnost"}).status_code, 201)
            self.assertEqual(self.c.get("/api/parkirisca").status_code, 200)
        self.assertEqual(self.c.post("/api/parkirisca", json=novo).status_code, 201)        # lokalno brez gesla

    def test_omejitev_klicev(self):
        kode = [self.c.get("/api/naslov", params={"q": "Glavni trg"}).status_code for _ in range(31)]
        self.assertEqual((kode[29], kode[30]), (200, 429))

    def test_prijava_in_zdravje(self):
        self.assertEqual(self.c.get("/api/seje", headers={"Authorization": "Bearer slab"}).status_code, 401)
        self.assertEqual(self.c.get("/api/seje", headers={"Authorization": "Bearer dober-u1"}).json(), [])
        self.assertEqual(self.c.get("/api/seje", headers={"X-Naprava": "kratko"}).status_code, 400)
        self.assertEqual(self.c.put("/api/telefon", json={"fid": "t" * 22}).status_code, 401)
        self.assertTrue(self.c.get("/api/zdravje").json()["ok"])

    def test_anglescina(self):
        en = {**A, "Accept-Language": "en"}
        n = {"lat": 46.5576, "lon": 15.6455, "datum": "2026-11-30", "ura": "10:00", "trajanje_ur": 2}
        self.assertIn("walk to your destination", self.c.post("/api/nacrt", json=n, headers=en).json()["moznosti"][0]["koraki"][0])
        self.assertIn("peš do cilja", self.c.post("/api/nacrt", json=n, headers=A).json()["moznosti"][0]["koraki"][0])
        self.assertEqual(self.c.get("/api/seje/ni/potrdilo", headers=en).json()["detail"], "This parking session doesn't exist.")
        # spletna stran je slovenska tudi v angleškem brskalniku
        self.assertEqual(self.c.get("/api/seje/ni/potrdilo", headers={"Accept-Language": "en-US"}).json()["detail"], "seja ne obstaja")
        self.assertEqual(prevodi.prevedi("3 min peš do postaje Trg Leona Štuklja (4 koles)"), "3 min walk to the Trg Leona Štuklja station (4 bikes)")
        self.assertEqual(prevodi.prevedi("neznano besedilo"), "neznano besedilo")


class TestCenaInPrazniki(Osnova):
    BELA = {"delavnik": {"od": 8, "do": 20}, "sobota": {"od": 8, "do": 13}, "brezplacno_min": 10}

    def ure(self, zacetek, ur, pravila=None):
        return nacrt.placljive_ure(dt.datetime.fromisoformat(zacetek), ur, pravila or self.BELA)

    def test_prazniki(self):
        self.assertEqual([str(prazniki.velikonocni_ponedeljek(l)) for l in (2024, 2025, 2026, 2027)], ["2024-04-01", "2025-04-21", "2026-04-06", "2027-03-29"])
        self.assertEqual(self.ure("2026-12-25T10:00", 2), 0)          # petek, božič
        self.assertEqual(self.ure("2026-04-06T10:00", 2), 0)          # velikonočni ponedeljek
        self.assertEqual(self.ure("2026-12-24T10:00", 2), 2)          # navaden četrtek
        vedno = {k: {"od": 0, "do": 24} for k in ("delavnik", "sobota", "nedelja")}
        self.assertEqual(self.ure("2026-12-25T10:00", 2, vedno), 2)   # pod Pohorjem se plačuje vse dni

    def test_prazna_nastavitev_ne_skrije_druge(self):
        with ti.tempfile.TemporaryDirectory() as m, mock.patch.dict(os.environ):
            os.environ.pop("X_KLJUC", None)
            for ime, vsebina in (("a", "X_KLJUC=\n"), ("b", "X_KLJUC=prava\n")):
                (Path(m) / ime).write_text(vsebina, encoding="utf-8")
                okolje.nalozi_env(Path(m) / ime)
            self.assertEqual(os.environ["X_KLJUC"], "prava")

    def test_brezplacne_minute(self):
        self.assertEqual(self.ure("2026-11-30T10:00", 10 / 60), 0)
        self.assertEqual(self.ure("2026-11-30T10:00", 0.5), 0.5)

    def test_samo_za_stranke_ni_na_vrhu(self):
        osnova = {"tip": "osm", "vir": "osm", "cena_znana": 1, "cena_na_uro": 0.0, "mest_ev": 0, "placljivost": None}
        p = [{**osnova, "id": "a", "ime": "Trgovina", "lat": 46.5576, "lon": 15.6455, "opomba": "garažna hiša, samo za stranke, brezplačno"},
             {**osnova, "id": "b", "ime": "Trg", "lat": 46.5590, "lon": 15.6480, "opomba": "", "cena_na_uro": 1.0}]
        m = nacrt.nacrtuj((46.5576, 15.6455), dt.datetime(2026, 11, 30, 10), 2, p, [], None)
        self.assertEqual([(x["parkirisce_id"], x["samo_stranke"]) for x in m], [("b", False), ("a", True)])


@unittest.skipUnless(ti._rabbitmq_tece(), "RabbitMQ ne teče (docker compose up -d)")
class TestLastnistvoInObvestila(unittest.TestCase):
    def setUp(self):
        self.tmp = ti.tempfile.TemporaryDirectory()
        self.baza = Baza(Path(self.tmp.name) / "t.db")
        self.baza.izvedi("INSERT INTO parkirisce (id, ime, tip, lat, lon, cena_na_uro, vir) VALUES ('m1', 'Rakušev trg', 'ograjeno', 46.5615, 15.6512, 1.6, 'marprom')")
        self.baza.nastavi("placljivost", {"delavnik": {"od": 6, "do": 22}})
        self.poslano, self.odstranjeni = [], set()
        self.obv = obvestila.Obvestila(self.baza, lambda z, n, b, p: self.poslano.append((z, b, p)) or z not in self.odstranjeni)
        self.ustavljen = threading.Event()
        self.niti = [threading.Thread(target=vodilo.poslusaj, args=(v, o, self.ustavljen), daemon=True) for v, o in (
            (vodilo.VRSTA_SEJE, storitev_seje.StoritevSej(self.baza).obdelaj), (vodilo.VRSTA_OBRACUN, obracun.Obracun("A").obdelaj),
            (vodilo.VRSTA_POTISNA, self.obv.obdelaj))]
        for n in self.niti:
            n.start()
        self.c = TestClient(aplikacija.ustvari_app(self.baza, Osvezevalnik(self.baza), vodilo_url=vodilo.URL, preveri_zeton=lazna_prijava))
        self.c.__enter__()
        ti.pocakaj(lambda: self.c.get("/api/zdravje").json()["vodilo"], opis="vodilo")

    def tearDown(self):
        self.c.__exit__(None, None, None)
        self.ustavljen.set()
        for n in self.niti:
            n.join(3)
        p = vodilo.povezi()
        for v in (vodilo.VRSTA_SEJE, vodilo.VRSTA_OBRACUN, vodilo.VRSTA_NAPAKE, vodilo.VRSTA_POTISNA):
            p.channel().queue_delete(v)
        for i in (vodilo.DOGODKI, vodilo.OBVESTILA, vodilo.NAPAKE):
            p.channel().exchange_delete(i)
        p.close()
        self.tmp.cleanup()

    def zacni(self, glave, registrska):
        id_ = self.c.post("/api/seje", headers=glave, json={"parkirisce_id": "m1", "registrska": registrska, "zacetek": "2026-11-30T09:00"}).json()["seja_id"]
        ti.pocakaj(lambda: self.baza.vrstice("SELECT 1 FROM seja WHERE id=?", (id_,)), opis="seja")
        return id_

    def vidi(self, glave):
        return {s["id"] for s in self.c.get("/api/seje", headers=glave).json()}

    def test_vsak_vidi_samo_svoje(self):
        a, splet = self.zacni(A, "MB A1"), self.zacni({}, "MB W1")
        self.assertEqual((self.vidi(A), self.vidi(B), self.vidi({})), ({a}, set(), {splet}))
        self.assertEqual(self.c.post(f"/api/seje/{a}/konec", headers=B, json={}).status_code, 404)
        self.assertEqual(self.c.get(f"/api/seje/{a}/potrdilo").status_code, 404)
        self.assertNotIn("lastnik", self.c.get("/api/seje", headers=A).json()[0])
        self.assertNotIn("MB A1", self.c.get("/api/dnevnik").text)                      # skupni kanal ne izda registrske
        # po prijavi na isti napravi ostanejo vidne tudi seje od prej, nova pa pripada računu
        prijavljen = {**A, "Authorization": "Bearer dober-u1"}
        b = self.zacni(prijavljen, "MB A2")
        self.assertEqual(self.vidi(prijavljen), {a, b})
        self.assertEqual(self.vidi({"Authorization": "Bearer dober-u1"}), {b})
        self.assertEqual(self.vidi(A), {a})

    def test_obvestilo_ob_obracunu(self):
        for glave, z in ((A, "ta" * 11), (A, "tx" * 11), (B, "tb" * 11)):
            self.assertEqual(self.c.put("/api/telefon", headers=glave, json={"fid": z}).status_code, 204)
        self.odstranjeni.add("tx" * 11)
        id_ = self.zacni(A, "MB A3")
        self.c.post(f"/api/seje/{id_}/konec", headers=A, json={"konec": "2026-11-30T11:30"})
        ti.pocakaj(lambda: len(self.poslano) == 2, opis="obvestilo")
        self.assertEqual({z for z, _, _ in self.poslano}, {"ta" * 11, "tx" * 11})       # telefon B ne dobi ničesar
        self.assertEqual(self.poslano[0][1], "Rakušev trg: 2 h 30 min, 4,00 €")
        self.assertEqual(self.poslano[0][2]["seja_id"], id_)
        ti.pocakaj(lambda: self.obv.telefoni(self.baza.vrstice("SELECT lastnik FROM seja")[0]["lastnik"]) == [("ta" * 11, "sl")], opis="odstranjen telefon brez aplikacije")


if __name__ == "__main__":
    unittest.main()
