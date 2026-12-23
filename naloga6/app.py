"""Parkiranje Maribor: pomoč pri iskanju parkirnih prostorov in načrtovanju poti (končni projekt).

Spletna aplikacija (FastAPI) združi vse tehnologije z vaj:
- zunanji viri: spletno strganje (Marprom), PC-Axis (SURS), REST (Open-Meteo, Overpass, Nominatim, OpenRouteService),
  gRPC (lastna storitev MBajk, tudi pretakanje);
- izračun načrta v ločenem računskem procesu prek poimenovane cevi;
- dogodkovno vodilo RabbitMQ (seje parkiranja, obračun, sprotna obvestila v brskalnik);
- veliki jezikovni model (Groq) za vnos v naravnem jeziku;
- izvoz XML s shemo XSD in pretvorbo XSLT.

Vse dele zažene  py zazeni.py  iz korena repozitorija (glej README).
Samo aplikacija:  py app.py  -> http://127.0.0.1:8000
"""

import asyncio
import json
import logging
import os
import secrets
import threading
import time
import uuid
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Callable, Dict, List, Literal, Optional

import grpc
import requests
from fastapi import Depends, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import asistent
import llm
import nacrt
import odjemalec_cevi
import prevodi
import viri
import vodilo
import xml_izvoz
from baza import Baza, zdaj
from osvezevanje import Osvezevalnik
from pot import PesPot
from uporabniki import Preveri, Uporabniki

MAPA = Path(__file__).resolve().parent
STATIC = MAPA / "static"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OKVIR_MARIBORA = (46.50, 46.62, 15.50, 15.75)   # južna, severna širina; zahodna, vzhodna dolžina
log = logging.getLogger("app")


class NovoParkirisce(BaseModel):
    ime: str = Field(min_length=2, max_length=80)
    lat: float = Field(ge=OKVIR_MARIBORA[0], le=OKVIR_MARIBORA[1])
    lon: float = Field(ge=OKVIR_MARIBORA[2], le=OKVIR_MARIBORA[3])
    mest: Optional[int] = Field(None, ge=1, le=5000)
    mest_ev: int = Field(0, ge=0, le=500)
    cena_na_uro: float = Field(0, ge=0, le=20)
    opomba: str = Field("", max_length=300)


class Opomba(BaseModel):
    opomba: str = Field("", max_length=300)


class NovCilj(BaseModel):
    ime: str = Field(min_length=1, max_length=80)
    naslov: str = Field("", max_length=200)
    lat: float = Field(ge=OKVIR_MARIBORA[0], le=OKVIR_MARIBORA[1])
    lon: float = Field(ge=OKVIR_MARIBORA[2], le=OKVIR_MARIBORA[3])
    opomba: str = Field("", max_length=300)


class Nacrt(BaseModel):
    lat: float = Field(ge=OKVIR_MARIBORA[0], le=OKVIR_MARIBORA[1])
    lon: float = Field(ge=OKVIR_MARIBORA[2], le=OKVIR_MARIBORA[3])
    datum: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    ura: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    trajanje_ur: float = Field(ge=0.5, le=24)
    elektricni: bool = False
    max_hoje_min: int = Field(15, ge=1, le=60)
    mbajk: bool = True


class NovaSeja(BaseModel):
    parkirisce_id: str = Field(min_length=1, max_length=40)
    registrska: str = Field(min_length=3, max_length=12)
    zacetek: Optional[datetime] = None          # privzeto zdaj


class KonecSeje(BaseModel):
    konec: Optional[datetime] = None


class Telefon(BaseModel):
    fid: str = Field(pattern=r"^[A-Za-z0-9_-]{16,64}$", description="Firebase Installation ID")
    jezik: Literal["sl", "en"] = "sl"


class Vprasanje(BaseModel):
    besedilo: str = Field(min_length=3, max_length=500)


# ---- vodilo: objave, poslušanje obvestil in sprotni tok do brskalnika (SSE) ---------------

class Vodilo:
    def __init__(self, url: Optional[str]):
        self.url = url
        self.objavitelj = vodilo.Objavitelj(url) if url else None
        self.povezano = False
        self.dnevnik: deque = deque(maxlen=60)       # zadnja obvestila za stran, ki se odpre kasneje
        self.storitve: Dict[str, dict] = {}          # srčni utripi storitev (seje, obračun)
        self.zasedenost: Optional[dict] = None
        self.narocniki: set = set()
        self.zanka: Optional[asyncio.AbstractEventLoop] = None
        self.ustavljen = threading.Event()

    def zazeni(self) -> None:
        if not self.url:
            return
        threading.Thread(target=vodilo.poslusaj, args=(None, self._prejeto, self.ustavljen), daemon=True,
                         kwargs={"url": self.url, "ob_stanju": self._ob_stanju}).start()

    def ustavi(self) -> None:
        self.ustavljen.set()
        if self.objavitelj:
            self.objavitelj.zapri()

    def _ob_stanju(self, povezano: bool) -> None:
        if povezano != self.povezano:
            self.povezano = povezano
            self.razposlji({"tip": "vodilo", "podatki": {"povezano": povezano}, "cas": zdaj()})

    def _prejeto(self, s: dict, kljuc: str, _objavi) -> None:
        if s["tip"] == "storitev.ziva":
            self.storitve[s["podatki"]["ime"]] = {**s["podatki"], "nazadnje": time.time()}
        elif s["tip"] == "zasedenost":
            self.zasedenost = s["podatki"]
        elif s["tip"] != "mbajk.sprememba":
            self.dnevnik.appendleft({**s, "kljuc": kljuc})
        self.razposlji(s)

    def razposlji(self, s: dict) -> None:
        if self.zanka is None:
            return
        for q in list(self.narocniki):
            self.zanka.call_soon_threadsafe(_dodaj, q, s)

    def objavi(self, kljuc: str, tip: str, podatki: dict) -> dict:
        """Objavi dogodek na topic izmenjavo; sproži VodiloNiNaVoljo, če RabbitMQ ni dosegljiv."""
        if not self.objavitelj:
            raise vodilo.VodiloNiNaVoljo("vodilo ni nastavljeno")
        s = vodilo.sporocilo(tip, podatki, "app")
        self.objavitelj.objavi(vodilo.DOGODKI, kljuc, s)
        return s

    def objavi_ali_lokalno(self, kljuc: str, tip: str, podatki: dict) -> None:
        """Obvestilo, ki ni bistveno (osvežen vir, sprememba koles): brez vodila ga dobijo vsaj strani te aplikacije."""
        try:
            self.objavi(kljuc, tip, podatki)
        except vodilo.VodiloNiNaVoljo:
            self.razposlji({**vodilo.sporocilo(tip, podatki, "app"), "kljuc": kljuc})

    def stanje_storitev(self) -> List[dict]:
        zdaj_ = time.time()
        return [{**v, "nazadnje_pred_s": round(zdaj_ - v["nazadnje"]), "ziva": zdaj_ - v["nazadnje"] < 3 * vodilo.UTRIP_S}
                for v in sorted(self.storitve.values(), key=lambda x: x["ime"])]


def _dodaj(q: asyncio.Queue, s: dict) -> None:
    try:
        q.put_nowait(s)
    except asyncio.QueueFull:
        pass


def _sse(s: dict) -> str:
    return f"data: {json.dumps(s, ensure_ascii=False)}\n\n"


def ustvari_app(baza: Baza, osvezevalnik: Osvezevalnik, geokodiraj=None, pes_pot: Optional[PesPot] = None,
                cev: Optional[odjemalec_cevi.OdjemalecCevi] = None, llm_klic: Optional[llm.Klic] = None,
                vodilo_url: Optional[str] = None, mbajk_tok=None, zdaj_fn: Callable[[], datetime] = datetime.now,
                preveri_zeton: Optional[Preveri] = None) -> FastAPI:
    pes_pot = pes_pot or PesPot(baza)
    v = Vodilo(vodilo_url)
    osvezevalnik.ob_osvezitvi = lambda ime, ok, sporocilo: v.objavi_ali_lokalno(
        f"vir.osvezen.{ime}", "vir.osvezen", {"vir": ime, "ok": ok, "sporocilo": sporocilo})

    @asynccontextmanager
    async def zivljenje(_app):
        v.zanka = asyncio.get_running_loop()
        v.zazeni()
        if mbajk_tok:
            mbajk_tok.zazeni()
        yield
        v.ustavi()
        if mbajk_tok:
            mbajk_tok.ustavi()

    app = FastAPI(title="Parkiranje Maribor", lifespan=zivljenje,
                  description="Pomoč pri iskanju parkirnih prostorov in načrtovanju poti v Mariboru. "
                              "Javni API: GET /parking (JSON ali XML po shemi /sheme/parkiranje.xsd).")
    app.state.vodilo = v
    uporabniki = Uporabniki(preveri_zeton)

    # ---- zaščita na javnem strežniku: geslo za spreminjanje skupnih podatkov, omejitev dragih klicev ------
    def urejanje(request: Request) -> None:
        geslo = os.environ.get("UREDI_GESLO", "")
        if geslo and not secrets.compare_digest(request.headers.get("x-geslo", "").encode(), geslo.encode()):
            raise HTTPException(403, "Za spreminjanje skupnih podatkov je potrebno geslo.")

    klici: Dict[str, deque] = {}
    klici_kljuc = threading.Lock()

    def omejitev(na_minuto: int):
        def preveri(request: Request) -> None:
            kljuc, t = f"{request.url.path}|{request.client.host if request.client else '-'}", time.monotonic()
            with klici_kljuc:
                if len(klici) > 5000:
                    klici.clear()
                d = klici.setdefault(kljuc, deque())
                while d and t - d[0] > 60:
                    d.popleft()
                if len(d) >= na_minuto:
                    raise HTTPException(429, "Preveč zahtevkov; poskusi čez minuto.")
                d.append(t)
        return Depends(preveri)

    ureja = [Depends(urejanje)]

    def _geokodiraj(q: str) -> List[dict]:
        r = requests.get(NOMINATIM, timeout=15, headers={"User-Agent": viri.UA}, params={
            "q": q if "maribor" in q.lower() else f"{q}, Maribor", "format": "jsonv2", "limit": 5, "countrycodes": "si",
            "viewbox": f"{OKVIR_MARIBORA[2]},{OKVIR_MARIBORA[1]},{OKVIR_MARIBORA[3]},{OKVIR_MARIBORA[0]}", "bounded": 1})
        r.raise_for_status()
        return [{"ime": z["display_name"], "lat": float(z["lat"]), "lon": float(z["lon"])} for z in r.json()]

    geokodiraj = geokodiraj or _geokodiraj

    @app.exception_handler(HTTPException)
    async def _napaka(request: Request, e: HTTPException):
        d = prevodi.prevedi(e.detail) if prevodi.angleski(request.headers) else e.detail
        return JSONResponse(status_code=e.status_code, content={"detail": d}, headers=e.headers)

    @app.exception_handler(vodilo.VodiloNiNaVoljo)
    async def _ni_vodila(request: Request, e):
        if prevodi.angleski(request.headers):
            return JSONResponse(status_code=503, content={"detail": "Parking sessions aren't available right now (RabbitMQ is not running)."})
        return JSONResponse(status_code=503, content={"detail": "Vodilo RabbitMQ ni dosegljivo (docker compose up -d); dogodek ni bil poslan."})

    @app.exception_handler(llm.LlmNapaka)
    async def _llm_napaka(request: Request, e):
        if prevodi.angleski(request.headers):
            return JSONResponse(status_code=502, content={"detail": "The assistant couldn't answer. Please try again."})
        return JSONResponse(status_code=502, content={"detail": str(e)})

    # ---- izračun načrta: zbere podatke, izračun opravi računski proces prek poimenovane cevi ------
    def izracunaj(cilj: tuple, zacetek: datetime, trajanje_ur: float, elektricni: bool, max_hoje_min: int, mbajk: bool,
                  radij_m: Optional[int] = None, najvec: int = 8) -> dict:
        vreme_ = baza.vrstice("SELECT * FROM vreme WHERE cas = ?", (zacetek.strftime("%Y-%m-%dT%H:00"),))
        dez = bool(vreme_ and (vreme_[0]["verjetnost_padavin"] or 0) >= 50)
        parkirisca = baza.vrstice("SELECT * FROM parkirisce")
        if radij_m:
            parkirisca = [p for p in parkirisca if nacrt.razdalja_m((p["lat"], p["lon"]), cilj) <= radij_m]
        postaje = baza.vrstice("SELECT * FROM mbajk_postaja") if mbajk else []
        polnilnice = baza.vrstice("SELECT ime, lat, lon FROM polnilnica") if elektricni else []
        hoja_pot = pes_pot.casi(cilj, parkirisca, najvec_m=max_hoje_min * nacrt.HOJA_M_MIN)
        podatki = {"cilj": list(cilj), "zacetek": zacetek.isoformat(), "trajanje_ur": trajanje_ur, "parkirisca": parkirisca,
                   "postaje": postaje, "placljivost": baza.nastavitev("placljivost"), "elektricni": elektricni,
                   "max_hoje_min": max_hoje_min, "dez": dez, "hoja_pot": hoja_pot, "polnilnice": polnilnice, "najvec": najvec}
        racunal = {"kje": "lokalno", "razlog": "računski proces ni nastavljen"}
        moznosti = None
        if cev is not None:
            try:
                odg = cev.zahteva("nacrt", podatki, poskusi=2)
                moznosti = odg["rezultat"]["moznosti"]
                racunal = {"kje": "računski proces", "pid": odg.get("pid"), "ms": odg.get("trajanje_ms")}
            except odjemalec_cevi.NapakaStreznika as e:
                if e.koda == "NEVELJAVEN_ZAHTEVEK":
                    raise HTTPException(400, str(e))
                racunal = {"kje": "lokalno", "razlog": f"napaka računskega procesa: {e}"}
            except (odjemalec_cevi.CevNiNaVoljo, odjemalec_cevi.CasovnaOmejitev) as e:
                racunal = {"kje": "lokalno", "razlog": f"računski proces ni na voljo ({e})"}
        if moznosti is None:      # aplikacija dela naprej tudi brez računskega procesa, a to jasno označi
            moznosti = nacrt.nacrtuj(cilj, zacetek, trajanje_ur, parkirisca, postaje, podatki["placljivost"], elektricni,
                                     max_hoje_min, dez, hoja_pot, polnilnice)[:najvec]
        return {"moznosti": moznosti, "vreme": vreme_[0] if vreme_ else None, "dez": dez, "racunal": racunal,
                "pes_pot": "OpenRouteService" if hoja_pot else ("ocena (ORS ni nastavljen)" if not pes_pot.omogocen else "ocena (ORS ni dosegljiv)"),
                "mbajk_podatki": baza.vrstice("SELECT MAX(posodobljeno) AS cas FROM mbajk_postaja")[0]["cas"]}

    # ---- javni API iz obrazca projekta ---------------------------------------------------------
    @app.get("/parking", summary="Razvrščena parkirišča za cilj (JSON ali XML)")
    def parking(request: Request, destination: Optional[str] = Query(None, min_length=2, max_length=120, description="naslov cilja v Mariboru"),
                lat: Optional[float] = Query(None, ge=OKVIR_MARIBORA[0], le=OKVIR_MARIBORA[1], description="namesto naslova: širina cilja"),
                lon: Optional[float] = Query(None, ge=OKVIR_MARIBORA[2], le=OKVIR_MARIBORA[3], description="namesto naslova: dolžina cilja"),
                radius: int = Query(800, ge=100, le=5000, description="radij iskanja v metrih"),
                arrival: Optional[datetime] = Query(None, description="predviden čas prihoda (ISO 8601), privzeto zdaj"),
                duration: float = Query(2, ge=0.5, le=24, description="trajanje parkiranja v urah"),
                ev: bool = False, format: str = Query("json", pattern="^(json|xml)$")):
        if lat is not None and lon is not None:
            cilj = {"ime": destination or f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon}
        elif destination:
            try:
                zadetki = geokodiraj(destination)
            except requests.RequestException as e:
                raise HTTPException(503, f"iskanje naslova trenutno ne deluje: {e}")
            if not zadetki:
                raise HTTPException(404, f"naslova »{destination}« v Mariboru ni mogoče najti")
            cilj = zadetki[0]
        else:
            raise HTTPException(422, "podaj destination (naslov) ali lat in lon")
        prihod = (arrival or zdaj_fn()).replace(second=0, microsecond=0, tzinfo=None)
        r = izracunaj((cilj["lat"], cilj["lon"]), prihod, duration, ev, max(1, round(radius * nacrt.OVINKI / nacrt.HOJA_M_MIN)) + 1,
                      mbajk=False, radij_m=radius, najvec=20)
        if format == "xml" or "application/xml" in request.headers.get("accept", ""):
            vsebina = xml_izvoz.priporocila(cilj, radius, prihod, duration, r["moznosti"], r["vreme"], r["racunal"]["kje"])
            return Response(vsebina, media_type="application/xml")
        return {"cilj": cilj, "radij_m": radius, "prihod": prihod.isoformat(timespec="minutes"), "trajanje_ur": duration,
                "vreme": r["vreme"], "pes_pot": r["pes_pot"], "racunal": r["racunal"],
                "parkirisca": [{"rang": i, "ime": m["parkirisce"], "id": m["parkirisce_id"], "lat": m["lat"], "lon": m["lon"],
                                "hoja_m": m["hoja_m"], "hoja_min": m["hoja_min"], "hoja_ocena": m["hoja_vir"] != "OpenRouteService",
                                "cena_eur": m["cena_eur"], "cena_ocena": not m["cena_znana"], "placljivih_ur": m["placljivih_ur"],
                                "ocena": m["ocena"]} for i, m in enumerate(r["moznosti"], start=1)]}

    # ---- viri in ažurnost ----------------------------------------------------
    @app.get("/api/obisk")
    def obisk():
        """Pokliče se ob vsakem odprtju strani: zapadle vire osveži v ozadju."""
        return {"osvezujem": osvezevalnik.osvezi_zapadle(v_ozadju=True)}

    @app.get("/api/viri")
    def seznam_virov():
        return baza.viri()

    @app.post("/api/viri/{ime}/osvezi", dependencies=ureja)
    def osvezi_vir(ime: str):
        if ime not in osvezevalnik.viri:
            raise HTTPException(404, f"vir {ime!r} ne obstaja")
        ok, sporocilo = osvezevalnik.osvezi(ime)
        return {"ok": ok, "sporocilo": sporocilo, "vir": next(x for x in baza.viri() if x["ime"] == ime)}

    # ---- parkirišča (iskanje, filtriranje, dodajanje, urejanje, brisanje) -----
    @app.get("/api/parkirisca")
    def parkirisca(q: str = "", samo_ev: bool = False, max_cena: Optional[float] = None, vir: str = ""):
        sql, par = "SELECT * FROM parkirisce WHERE 1=1", []
        if q:
            sql += " AND (ime LIKE ? OR opomba LIKE ?)"
            par += [f"%{q}%", f"%{q}%"]
        if samo_ev:
            sql += " AND mest_ev > 0"
        if max_cena is not None:
            sql += " AND cena_na_uro <= ?"
            par.append(max_cena)
        if vir:
            sql += " AND vir = ?"
            par.append(vir)
        return baza.vrstice(sql + " ORDER BY vir, ime", par)

    @app.post("/api/parkirisca", status_code=201, dependencies=ureja)
    def dodaj_parkirisce(p: NovoParkirisce):
        n = baza.vrstice("SELECT COUNT(*) AS n FROM parkirisce WHERE vir='uporabnik'")[0]["n"]
        id_ = f"u{n + 1}"
        while baza.vrstice("SELECT 1 FROM parkirisce WHERE id=?", (id_,)):
            n += 1
            id_ = f"u{n + 1}"
        baza.izvedi("INSERT INTO parkirisce (id, ime, tip, lat, lon, mest, mest_ev, cena_na_uro, vir, opomba, posodobljeno) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (id_, p.ime, "lastno", p.lat, p.lon, p.mest, p.mest_ev, p.cena_na_uro, "uporabnik", p.opomba, zdaj()))
        return baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id_,))[0]

    @app.put("/api/parkirisca/{id}", dependencies=ureja)
    def uredi_parkirisce(id: str, p: NovoParkirisce):
        obstojece = baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))
        if not obstojece:
            raise HTTPException(404, "parkirišče ne obstaja")
        if obstojece[0]["vir"] != "uporabnik":
            raise HTTPException(403, "podatke iz zunanjega vira osvežuje vir; uredi lahko samo opombo")
        baza.izvedi("UPDATE parkirisce SET ime=?, lat=?, lon=?, mest=?, mest_ev=?, cena_na_uro=?, opomba=?, posodobljeno=? WHERE id=?",
                    (p.ime, p.lat, p.lon, p.mest, p.mest_ev, p.cena_na_uro, p.opomba, zdaj(), id))
        return baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))[0]

    @app.patch("/api/parkirisca/{id}/opomba", dependencies=ureja)
    def opomba(id: str, o: Opomba):
        if not baza.izvedi("UPDATE parkirisce SET opomba=? WHERE id=?", (o.opomba, id)):
            raise HTTPException(404, "parkirišče ne obstaja")
        return baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))[0]

    @app.delete("/api/parkirisca/{id}", status_code=204, dependencies=ureja)
    def izbrisi_parkirisce(id: str):
        obstojece = baza.vrstice("SELECT vir FROM parkirisce WHERE id=?", (id,))
        if not obstojece:
            raise HTTPException(404, "parkirišče ne obstaja")
        if obstojece[0]["vir"] != "uporabnik":
            raise HTTPException(403, "parkirišč iz zunanjih virov ni mogoče brisati")
        baza.izvedi("DELETE FROM parkirisce WHERE id=?", (id,))

    @app.get("/api/cene-con")
    def cene_con():
        return {"cone": baza.vrstice("SELECT * FROM cena_cone ORDER BY koda"), "placljivost": baza.nastavitev("placljivost"),
                "velja_od": baza.nastavitev("cenik_velja_od")}

    @app.get("/api/polnilnice")
    def polnilnice():
        return baza.vrstice("SELECT * FROM polnilnica ORDER BY ime")

    # ---- MBajk --------------------------------------------------------------------
    @app.get("/api/mbajk")
    def mbajk(min_koles: int = Query(0, ge=0)):
        return baza.vrstice("SELECT * FROM mbajk_postaja WHERE kolesa >= ? ORDER BY ime", (min_koles,))

    @app.get("/api/mbajk/{id}/zgodovina")
    def mbajk_zgodovina(id: str):
        return baza.vrstice("SELECT cas, kolesa FROM mbajk_zgodovina WHERE postaja_id=? ORDER BY cas", (id,))

    # ---- vreme in SURS ---------------------------------------------------------------
    @app.get("/api/vreme")
    def vreme():
        ura = zdaj_fn().strftime("%Y-%m-%dT%H:00")
        return baza.vrstice("SELECT * FROM vreme WHERE cas >= ? ORDER BY cas LIMIT 24", (ura,))

    @app.get("/api/surs")
    def surs():
        vrstice = baza.vrstice("SELECT * FROM surs ORDER BY tabela, kazalnik, obmocje, leto")
        izhod: dict = {}
        for x in vrstice:
            izhod.setdefault(x["tabela"], []).append({k: x[k] for k in ("kazalnik", "obmocje", "leto", "vrednost")})
        return izhod

    # ---- shranjeni cilji (CRUD) --------------------------------------------------------
    @app.get("/api/cilji")
    def cilji():
        return baza.vrstice("SELECT * FROM cilj ORDER BY ime")

    @app.post("/api/cilji", status_code=201, dependencies=ureja)
    def dodaj_cilj(c: NovCilj):
        id_ = baza.izvedi("INSERT INTO cilj (ime, naslov, lat, lon, opomba, ustvarjen) VALUES (?,?,?,?,?,?)",
                          (c.ime, c.naslov, c.lat, c.lon, c.opomba, zdaj()))
        return baza.vrstice("SELECT * FROM cilj WHERE id=?", (id_,))[0]

    @app.put("/api/cilji/{id}", dependencies=ureja)
    def uredi_cilj(id: int, c: NovCilj):
        if not baza.izvedi("UPDATE cilj SET ime=?, naslov=?, lat=?, lon=?, opomba=? WHERE id=?", (c.ime, c.naslov, c.lat, c.lon, c.opomba, id)):
            raise HTTPException(404, "cilj ne obstaja")
        return baza.vrstice("SELECT * FROM cilj WHERE id=?", (id,))[0]

    @app.delete("/api/cilji/{id}", status_code=204, dependencies=ureja)
    def izbrisi_cilj(id: int):
        if not baza.izvedi("DELETE FROM cilj WHERE id=?", (id,)):
            raise HTTPException(404, "cilj ne obstaja")

    # ---- iskanje naslova, načrt in peš pot -------------------------------------------------------
    @app.get("/api/naslov", dependencies=[omejitev(30)])
    def naslov(q: str = Query(min_length=2, max_length=120)):
        try:
            return geokodiraj(q)
        except requests.RequestException as e:
            raise HTTPException(503, f"iskanje naslova trenutno ne deluje: {e}")

    @app.post("/api/nacrt")
    def nacrt_poti(n: Nacrt, request: Request):
        zacetek = datetime.strptime(f"{n.datum} {n.ura}", "%Y-%m-%d %H:%M")
        r = izracunaj((n.lat, n.lon), zacetek, n.trajanje_ur, n.elektricni, n.max_hoje_min, n.mbajk)
        return {**r, "moznosti": prevodi.prevedi_moznosti(r["moznosti"])} if prevodi.angleski(request.headers) else r

    @app.get("/api/pot")
    def pes_pot_crta(od_lat: float, od_lon: float, do_lat: float, do_lon: float):
        """Peš pot za zemljevid (OpenRouteService); brez ključa vrne ravno črto in to označi."""
        r = pes_pot.crta((od_lat, od_lon), (do_lat, do_lon))
        return r or {"tocke": [[od_lat, od_lon], [do_lat, do_lon]], "ocena": True, "napaka": pes_pot.zadnja_napaka}

    # ---- pomočnik z LLM -------------------------------------------------------------------------
    @app.post("/api/asistent", dependencies=[omejitev(10)])
    def pomocnik(v_: Vprasanje, request: Request):
        en = prevodi.angleski(request.headers)
        if llm_klic is None:
            raise HTTPException(503, "Pomočnik ni nastavljen: v naloga6/.env vpiši GROQ_API_KEY (glej README).")
        shranjeni = baza.vrstice("SELECT * FROM cilj ORDER BY ime")
        namen = asistent.razumi(llm_klic, v_.besedilo, zdaj_fn(), [c["ime"] for c in shranjeni])
        cilj = next((c for c in shranjeni if namen.shranjeni_cilj and c["ime"].lower() == namen.shranjeni_cilj.lower()), None)
        if cilj:
            cilj = {"ime": cilj["ime"], "lat": cilj["lat"], "lon": cilj["lon"], "vir": "shranjeni cilj"}
        else:
            try:
                zadetki = geokodiraj(namen.cilj)
            except requests.RequestException as e:
                raise HTTPException(503, f"iskanje naslova trenutno ne deluje: {e}")
            if not zadetki:
                raise HTTPException(404, f"Cilja »{namen.cilj}« v Mariboru ne najdem. Poskusi z naslovom.")
            cilj = {**zadetki[0], "vir": "Nominatim"}
        zacetek = datetime.strptime(f"{namen.datum} {namen.ura}", "%Y-%m-%d %H:%M")
        r = izracunaj((cilj["lat"], cilj["lon"]), zacetek, namen.trajanje_ur, namen.elektricni, namen.max_hoje_min, namen.mbajk)
        if en:
            r = {**r, "moznosti": prevodi.prevedi_moznosti(r["moznosti"])}
        razlaga = asistent.razlozi(llm_klic, namen, r["moznosti"], r["vreme"], angleski=en) if r["moznosti"] else None
        return {"razumel": namen.model_dump(), "cilj": cilj, **r, "razlaga": razlaga.model_dump() if razlaga else None}

    # ---- seje parkiranja (RabbitMQ) ------------------------------------------------------------------
    @app.post("/api/seje", status_code=202)
    def zacni_sejo(n: NovaSeja, request: Request):
        lastniki = uporabniki.lastniki(request)
        p = baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (n.parkirisce_id,))
        if not p:
            raise HTTPException(404, "parkirišče ne obstaja")
        p = p[0]
        placljivost = p["placljivost"] or json.dumps(baza.nastavitev("placljivost"))
        seja_id = uuid.uuid4().hex[:10]
        s = v.objavi("seja.zacetek", "seja.zacetek", {
            "seja_id": seja_id, "parkirisce_id": p["id"], "parkirisce": p["ime"], "registrska": n.registrska,
            "zacetek": (n.zacetek or zdaj_fn()).replace(tzinfo=None).isoformat(timespec="minutes"),
            "cena_na_uro": p["cena_na_uro"], "placljivost": placljivost,
            "cena_znana": bool(p["cena_znana"]), "lastnik": lastniki[0] if lastniki else None})
        return {"seja_id": seja_id, "dogodek": s["id"]}

    def _moja_seja(id: str, request: Request) -> dict:
        """Tuje seje ne razkrijemo: odgovor je enak, kot da ne obstaja."""
        r = baza.vrstice("SELECT * FROM seja WHERE id=?", (id,))
        if not r or (r[0]["lastnik"] and r[0]["lastnik"] not in uporabniki.lastniki(request)):
            raise HTTPException(404, "seja ne obstaja")
        return r[0]

    @app.post("/api/seje/{id}/konec", status_code=202)
    def koncaj_sejo(id: str, request: Request, k: KonecSeje = KonecSeje()):
        _moja_seja(id, request)
        s = v.objavi("seja.konec", "seja.konec", {"seja_id": id, "konec": (k.konec or zdaj_fn()).replace(tzinfo=None).isoformat(timespec="minutes")})
        return {"seja_id": id, "dogodek": s["id"]}

    @app.get("/api/seje")
    def seje(request: Request):
        """Mobilna aplikacija dobi samo seje svojega uporabnika oziroma naprave, spletna stran samo spletne."""
        lastniki = uporabniki.lastniki(request)
        pogoj = f"lastnik IN ({','.join('?' * len(lastniki))})" if lastniki else "lastnik IS NULL"
        vrstice = baza.vrstice(f"SELECT * FROM seja WHERE {pogoj} ORDER BY zacetek DESC LIMIT 30", lastniki)
        return [{k: x for k, x in s.items() if k != "lastnik"} for s in vrstice]

    # ---- telefoni za potisna obvestila (obvestila.py) --------------------------------------------------
    @app.put("/api/telefon", status_code=204)
    def shrani_telefon(t: Telefon, request: Request):
        lastniki = uporabniki.lastniki(request)
        if not lastniki:
            raise HTTPException(401, "obvestila so na voljo samo v mobilni aplikaciji")
        baza.izvedi("INSERT INTO telefon (fid, lastnik, posodobljeno, jezik) VALUES (?,?,?,?) ON CONFLICT(fid) DO UPDATE SET "
                    "lastnik=excluded.lastnik, posodobljeno=excluded.posodobljeno, jezik=excluded.jezik", (t.fid, lastniki[0], zdaj(), t.jezik))

    @app.delete("/api/telefon", status_code=204)
    def odstrani_telefon(t: Telefon, request: Request):
        for lastnik in uporabniki.lastniki(request):
            baza.izvedi("DELETE FROM telefon WHERE fid=? AND lastnik=?", (t.fid, lastnik))

    @app.get("/api/zasedenost")
    def zasedenost():
        return {"parkirisca": baza.vrstice("SELECT parkirisce_id, parkirisce, COUNT(*) AS n FROM seja WHERE stanje='aktivna' GROUP BY parkirisce_id"),
                "opomba": "uporabniki aplikacije, ki trenutno parkirajo (Marprom prave zasedenosti ne objavlja)"}

    def _seja_za_potrdilo(id: str, request: Request) -> dict:
        s = _moja_seja(id, request)
        if s["stanje"] != "obracunana":
            raise HTTPException(409, "seja še ni obračunana")
        return s

    @app.get("/api/seje/{id}/potrdilo.xml")
    def potrdilo_xml(id: str, request: Request):
        return Response(xml_izvoz.potrdilo(_seja_za_potrdilo(id, request)), media_type="application/xml")

    @app.get("/api/seje/{id}/potrdilo", response_class=HTMLResponse)
    def potrdilo_html(id: str, request: Request):
        return xml_izvoz.potrdilo_html(xml_izvoz.potrdilo(_seja_za_potrdilo(id, request)))

    # ---- sprotna obvestila (SSE) in stanje sistema --------------------------------------------------
    @app.get("/api/dogodki")
    async def dogodki(request: Request):
        q: asyncio.Queue = asyncio.Queue(maxsize=300)
        v.narocniki.add(q)

        async def tok():
            try:
                yield _sse({"tip": "vodilo", "podatki": {"povezano": v.povezano}, "cas": zdaj()})
                while not v.ustavljen.is_set():
                    if await request.is_disconnected():
                        break
                    try:
                        s = await asyncio.wait_for(q.get(), timeout=10)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"
                        continue
                    yield _sse(s)
            finally:
                v.narocniki.discard(q)

        return StreamingResponse(tok(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/api/dnevnik")
    def dnevnik():
        return list(v.dnevnik)

    @app.get("/api/zdravje")
    def zdravje():
        """Za nadzor vsebnika in za preizkus povezave iz mobilne aplikacije."""
        return {"ok": True, "aplikacija": "parkiranje-maribor", "parkirisc": baza.vrstice("SELECT COUNT(*) AS n FROM parkirisce")[0]["n"],
                "vodilo": v.povezano, "pomocnik": llm_klic is not None, "prijava": bool(os.environ.get("FIREBASE_PROJEKT"))}

    @app.get("/api/sistem")
    def sistem():
        """Stanje vseh komponent (zavihek Sistem): katera tehnologija z vaj kje teče in ali deluje."""
        cev_stanje = {"nastavljen": cev is not None}
        if cev is not None:
            try:
                z = time.perf_counter()
                odg = cev.zahteva("ping", poskusi=1, casovna_omejitev=2)
                cev_stanje.update(deluje=True, pid=odg["rezultat"]["pid"], zagnan=odg["rezultat"]["zagnan"],
                                  ms=round((time.perf_counter() - z) * 1000, 1), naslov=cev.naslov)
            except (odjemalec_cevi.CevNiNaVoljo, odjemalec_cevi.CasovnaOmejitev, odjemalec_cevi.NapakaStreznika) as e:
                cev_stanje.update(deluje=False, napaka=str(e), naslov=cev.naslov)
        try:
            xml_izvoz.shema()
            xml_ok = True
        except Exception:                 # noqa: BLE001 – shema se ne naloži: prikažemo kot napako
            xml_ok = False
        return {
            "viri": baza.viri(),
            "racunski_proces": cev_stanje,
            "vodilo": {"nastavljeno": bool(v.url), "povezano": v.povezano, "storitve": v.stanje_storitev()},
            "mbajk_tok": mbajk_tok.stanje() if mbajk_tok else {"povezan": False, "napaka": "ni nastavljen"},
            "llm": {"nastavljen": llm_klic is not None, "model": os.environ.get("GROQ_MODEL") or "samodejno"},
            "ors": pes_pot.stanje(),
            "xml": {"shema": xml_ok, "xsd": "/sheme/parkiranje.xsd", "xslt": "/sheme/potrdilo.xsl", "primer": "/parking?destination=Glavni%20trg&format=xml"},
            "baza": {t: baza.vrstice(f"SELECT COUNT(*) AS n FROM {t}")[0]["n"] for t in ("parkirisce", "mbajk_postaja", "polnilnica", "vreme", "surs", "seja", "cilj")},
        }

    @app.get("/")
    def domov():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.mount("/sheme", StaticFiles(directory=MAPA / "sheme"), name="sheme")
    return app


def privzeti_osvezevalnik(baza: Baza, stub) -> Osvezevalnik:
    o = Osvezevalnik(baza)
    o.dodaj("marprom", "spletno strganje", "Cenik in ograjena parkirišča (marprom.si)", 24 * 3600, lambda: viri.osvezi_marprom(baza))
    o.dodaj("surs", "PC-Axis", "Motorizacija, izbira prevoza, kraj parkiranja (SURS, SiStat)", 7 * 24 * 3600, lambda: viri.osvezi_surs(baza))
    o.dodaj("vreme", "REST", "Vremenska napoved po urah (Open-Meteo)", 30 * 60, lambda: viri.osvezi_vreme(baza))
    o.dodaj("osm", "REST (Overpass)", "Ostala parkirišča iz OpenStreetMap", 7 * 24 * 3600, lambda: viri.osvezi_osm(baza))
    o.dodaj("polnilnice", "REST (Overpass)", "Javne polnilnice za električna vozila (OpenStreetMap)", 7 * 24 * 3600, lambda: viri.osvezi_polnilnice(baza))
    o.dodaj("mbajk", "gRPC", "Postaje in prosta kolesa MBajk (lastna gRPC storitev nad GBFS)", 2 * 60, lambda: viri.osvezi_mbajk(baza, stub))
    return o


def main() -> None:
    import uvicorn

    import okolje
    from poslusalec_mbajk import PoslusalecMBajk
    from stubs import pb_grpc

    okolje.nalozi_vse()
    vodilo.nastavi_belezenje()
    (MAPA / "data").mkdir(exist_ok=True)
    baza = Baza(okolje.pot_baze())
    stub = pb_grpc.MBajkStoritevStub(grpc.insecure_channel(os.environ.get("MBAJK_NASLOV", "localhost:50052")))
    o = privzeti_osvezevalnik(baza, stub)
    o.zazeni()
    tok = PoslusalecMBajk(baza, stub, objavi=lambda podatki: None)
    app = ustvari_app(baza, o, pes_pot=PesPot(baza), cev=odjemalec_cevi.OdjemalecCevi(casovna_omejitev=8),
                      llm_klic=llm.klic_iz_okolja(), vodilo_url=vodilo.URL, mbajk_tok=tok)
    v: Vodilo = app.state.vodilo
    tok.objavi = lambda podatki: v.objavi_ali_lokalno("mbajk.sprememba", "mbajk.sprememba", podatki)
    # HOST=0.0.0.0: dostop s telefona v istem omrežju; za posrednikom (Caddy) je pravi naslov odjemalca v X-Forwarded-For
    uvicorn.run(app, host=os.environ.get("HOST", "127.0.0.1"), port=int(os.environ.get("PORT", 8000)),
                proxy_headers=bool(os.environ.get("ZA_POSREDNIKOM")), forwarded_allow_ips=os.environ.get("ZA_POSREDNIKOM") or None)


if __name__ == "__main__":
    main()
