"""Pomoč pri iskanju parkirnih prostorov in načrtovanju poti v Mariboru (končni projekt, Naloga 6).

Zagon (dva terminala):
    py mbajk_streznik.py     # gRPC storitev MBajk
    py app.py                # http://127.0.0.1:8000
"""

import logging
import os
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import grpc
import requests
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import nacrt
import viri
from baza import Baza, zdaj
from osvezevanje import Osvezevalnik

MAPA = Path(__file__).resolve().parent
STATIC = MAPA / "static"
NOMINATIM = "https://nominatim.openstreetmap.org/search"
OKVIR_MARIBORA = (46.50, 46.62, 15.50, 15.75)   # južna, severna širina; zahodna, vzhodna dolžina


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


def ustvari_app(baza: Baza, osvezevalnik: Osvezevalnik, geokodiraj=None) -> FastAPI:
    app = FastAPI(title="Parkiranje Maribor")

    def _geokodiraj(q: str) -> List[dict]:
        r = requests.get(NOMINATIM, timeout=15, headers={"User-Agent": viri.UA}, params={
            "q": q if "maribor" in q.lower() else f"{q}, Maribor", "format": "jsonv2", "limit": 5, "countrycodes": "si",
            "viewbox": f"{OKVIR_MARIBORA[2]},{OKVIR_MARIBORA[1]},{OKVIR_MARIBORA[3]},{OKVIR_MARIBORA[0]}", "bounded": 1})
        r.raise_for_status()
        return [{"ime": z["display_name"], "lat": float(z["lat"]), "lon": float(z["lon"])} for z in r.json()]

    geokodiraj = geokodiraj or _geokodiraj

    # ---- viri in ažurnost ----------------------------------------------------
    @app.get("/api/obisk")
    def obisk():
        """Pokliče se ob vsakem odprtju strani: zapadle vire osveži v ozadju."""
        return {"osvezujem": osvezevalnik.osvezi_zapadle(v_ozadju=True)}

    @app.get("/api/viri")
    def seznam_virov():
        return baza.viri()

    @app.post("/api/viri/{ime}/osvezi")
    def osvezi_vir(ime: str):
        if ime not in osvezevalnik.viri:
            raise HTTPException(404, f"vir {ime!r} ne obstaja")
        ok, sporocilo = osvezevalnik.osvezi(ime)
        return {"ok": ok, "sporocilo": sporocilo, "vir": next(v for v in baza.viri() if v["ime"] == ime)}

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

    @app.post("/api/parkirisca", status_code=201)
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

    @app.put("/api/parkirisca/{id}")
    def uredi_parkirisce(id: str, p: NovoParkirisce):
        obstojece = baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))
        if not obstojece:
            raise HTTPException(404, "parkirišče ne obstaja")
        if obstojece[0]["vir"] != "uporabnik":
            raise HTTPException(403, "podatke iz zunanjega vira osvežuje vir; uredi lahko samo opombo")
        baza.izvedi("UPDATE parkirisce SET ime=?, lat=?, lon=?, mest=?, mest_ev=?, cena_na_uro=?, opomba=?, posodobljeno=? WHERE id=?",
                    (p.ime, p.lat, p.lon, p.mest, p.mest_ev, p.cena_na_uro, p.opomba, zdaj(), id))
        return baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))[0]

    @app.patch("/api/parkirisca/{id}/opomba")
    def opomba(id: str, o: Opomba):
        if not baza.izvedi("UPDATE parkirisce SET opomba=? WHERE id=?", (o.opomba, id)):
            raise HTTPException(404, "parkirišče ne obstaja")
        return baza.vrstice("SELECT * FROM parkirisce WHERE id=?", (id,))[0]

    @app.delete("/api/parkirisca/{id}", status_code=204)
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
        ura = datetime.now().strftime("%Y-%m-%dT%H:00")
        return baza.vrstice("SELECT * FROM vreme WHERE cas >= ? ORDER BY cas LIMIT 24", (ura,))

    @app.get("/api/surs")
    def surs():
        vrstice = baza.vrstice("SELECT * FROM surs ORDER BY tabela, kazalnik, obmocje, leto")
        izhod: dict = {}
        for v in vrstice:
            izhod.setdefault(v["tabela"], []).append({k: v[k] for k in ("kazalnik", "obmocje", "leto", "vrednost")})
        return izhod

    # ---- shranjeni cilji (CRUD) --------------------------------------------------------
    @app.get("/api/cilji")
    def cilji():
        return baza.vrstice("SELECT * FROM cilj ORDER BY ime")

    @app.post("/api/cilji", status_code=201)
    def dodaj_cilj(c: NovCilj):
        id_ = baza.izvedi("INSERT INTO cilj (ime, naslov, lat, lon, opomba, ustvarjen) VALUES (?,?,?,?,?,?)",
                          (c.ime, c.naslov, c.lat, c.lon, c.opomba, zdaj()))
        return baza.vrstice("SELECT * FROM cilj WHERE id=?", (id_,))[0]

    @app.put("/api/cilji/{id}")
    def uredi_cilj(id: int, c: NovCilj):
        if not baza.izvedi("UPDATE cilj SET ime=?, naslov=?, lat=?, lon=?, opomba=? WHERE id=?", (c.ime, c.naslov, c.lat, c.lon, c.opomba, id)):
            raise HTTPException(404, "cilj ne obstaja")
        return baza.vrstice("SELECT * FROM cilj WHERE id=?", (id,))[0]

    @app.delete("/api/cilji/{id}", status_code=204)
    def izbrisi_cilj(id: int):
        if not baza.izvedi("DELETE FROM cilj WHERE id=?", (id,)):
            raise HTTPException(404, "cilj ne obstaja")

    # ---- iskanje naslova in načrt -------------------------------------------------------
    @app.get("/api/naslov")
    def naslov(q: str = Query(min_length=2, max_length=120)):
        try:
            return geokodiraj(q)
        except requests.RequestException as e:
            raise HTTPException(503, f"iskanje naslova trenutno ne deluje: {e}")

    @app.post("/api/nacrt")
    def nacrt_poti(n: Nacrt):
        zacetek = datetime.strptime(f"{n.datum} {n.ura}", "%Y-%m-%d %H:%M")
        vreme_ = baza.vrstice("SELECT * FROM vreme WHERE cas = ?", (zacetek.strftime("%Y-%m-%dT%H:00"),))
        dez = bool(vreme_ and (vreme_[0]["verjetnost_padavin"] or 0) >= 50)
        postaje = baza.vrstice("SELECT * FROM mbajk_postaja") if n.mbajk else []
        moznosti = nacrt.nacrtuj((n.lat, n.lon), zacetek, n.trajanje_ur, baza.vrstice("SELECT * FROM parkirisce"), postaje,
                                 baza.nastavitev("placljivost"), n.elektricni, n.max_hoje_min, dez)
        return {"moznosti": moznosti[:8], "vreme": vreme_[0] if vreme_ else None, "dez": dez,
                "mbajk_podatki": baza.vrstice("SELECT MAX(posodobljeno) AS cas FROM mbajk_postaja")[0]["cas"]}

    @app.get("/")
    def domov():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def privzeti_osvezevalnik(baza: Baza, mbajk_naslov: str) -> Osvezevalnik:
    from stubs import pb_grpc
    stub = pb_grpc.MBajkStoritevStub(grpc.insecure_channel(mbajk_naslov))
    o = Osvezevalnik(baza)
    o.dodaj("marprom", "spletno strganje", "Cenik in ograjena parkirišča (marprom.si)", 24 * 3600, lambda: viri.osvezi_marprom(baza))
    o.dodaj("surs", "PC-Axis", "Motorizacija, izbira prevoza, kraj parkiranja (SURS, SiStat)", 7 * 24 * 3600, lambda: viri.osvezi_surs(baza))
    o.dodaj("vreme", "REST", "Vremenska napoved po urah (Open-Meteo)", 30 * 60, lambda: viri.osvezi_vreme(baza))
    o.dodaj("osm", "REST (Overpass)", "Ostala parkirišča iz OpenStreetMap", 7 * 24 * 3600, lambda: viri.osvezi_osm(baza))
    o.dodaj("mbajk", "gRPC", "Postaje in prosta kolesa MBajk (lastna gRPC storitev nad GBFS)", 2 * 60, lambda: viri.osvezi_mbajk(baza, stub))
    return o


def main() -> None:
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    (MAPA / "data").mkdir(exist_ok=True)
    baza = Baza(MAPA / "data" / "parkiranje.db")
    o = privzeti_osvezevalnik(baza, os.environ.get("MBAJK_NASLOV", "localhost:50052"))
    o.zazeni()
    uvicorn.run(ustvari_app(baza, o), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
