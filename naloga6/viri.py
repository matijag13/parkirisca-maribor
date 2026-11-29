"""Osvežitev posameznih zunanjih virov: vsak prebere vir s svojo tehnologijo in zapiše podatke v bazo.

| vir      | tehnologija                 | kaj                                          |
|----------|-----------------------------|----------------------------------------------|
| marprom  | spletno strganje (HTML)     | cenik, ograjena parkirišča, čas plačljivosti |
| surs     | PC-Axis (SiStat)            | motorizacija, izbira prevoza, kraj parkiranja |
| vreme    | REST (Open-Meteo)           | napoved po urah za 2 dni                     |
| mbajk    | gRPC (lastna storitev nad GBFS) | postaje in prosta kolesa                 |
"""

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import grpc
import requests

import marprom_parser
import pcaxis
from baza import Baza, zdaj

MAPA = Path(__file__).resolve().parent
UA = "TIDS-student-projekt/1.0 (Maribor parkirisca)"
MARIBOR = (46.5547, 15.6467)

# Koordinate ograjenih parkirišč (OpenStreetMap, Nominatim; približne). Marprom koordinat ne objavlja.
LOKACIJE = {
    "Rakušev trg": (46.5614863, 15.6511923),
    "Mlinska ulica": (46.5604527, 15.6556793),
    "Sodna ulica/Ulica talcev": (46.5595110, 15.6515738),
}


# ---- 1. Marprom: spletno strganje --------------------------------------------

def _html_splet(kljuc: str) -> str:
    html, _ = marprom_parser.prenesi(marprom_parser.STRANI[kljuc]["url"], MAPA / ".cache", 1, True)
    return html


def osvezi_marprom(baza: Baza, beri_html: Callable[[str], str] = _html_splet,
                   geokodiraj: Optional[Callable[[str], Optional[tuple]]] = None) -> int:
    cenik = marprom_parser.razcleni_cenik(beri_html("cenik"))
    time.sleep(0 if beri_html is not _html_splet else marprom_parser.PREMOR_MED_ZAHTEVAMI_S)
    ograjena = marprom_parser.razcleni_ograjena(beri_html("ograjena"))
    p = marprom_parser.sestavi(cenik, ograjena, zdaj())
    og = p["ograjenaParkirisca"]
    vrstice = []
    for i, park in enumerate(og["parkirisca"], start=1):
        lok = LOKACIJE.get(park["ime"]) or (geokodiraj(park["ime"]) if geokodiraj else None)
        if lok is None:
            continue                         # novo parkirišče brez znane lokacije: ne ugibamo
        vrstice.append((f"m{i}", park["ime"], "ograjeno", lok[0], lok[1], park["steviloMest"], park["steviloMestEl"] or 0,
                        og["cenaNaUro"], "marprom", zdaj()))
    baza.zamenjaj("parkirisce", ["id", "ime", "tip", "lat", "lon", "mest", "mest_ev", "cena_na_uro", "vir", "posodobljeno"],
                  vrstice, "vir = 'marprom'")
    baza.zamenjaj("cena_cone", ["koda", "cena_na_uro", "avtodomi", "max_na_dan"],
                  [(o["koda"], o["cenaNaUro"], int(o["avtodomi"]), o["maxNaDan"]) for o in p["belaCona"]["urnaCena"]])
    baza.nastavi("placljivost", og["placljivost"])
    baza.nastavi("cenik_velja_od", p["meta"]["veljaOd"])
    return len(vrstice) + len(p["belaCona"]["urnaCena"])


# ---- 2. SURS: PC-Axis ---------------------------------------------------------------

PX_URL = "https://pxweb.stat.si/SiStatData/Resources/PX/Databases/Data/{koda}.PX"


def _px_splet(koda: str) -> bytes:
    r = requests.get(PX_URL.format(koda=koda), headers={"User-Agent": UA}, timeout=60)
    r.raise_for_status()
    return r.content


def osvezi_surs(baza: Baza, beri_px: Callable[[str], bytes] = _px_splet) -> int:
    vrstice = []
    # stopnja motorizacije (avtomobili na 1000 prebivalcev)
    t = pcaxis.razcleni_bajte(beri_px("2221110S"))
    kaz = t.oznake["KAZALNIK"][t.indeks_vrednosti("KAZALNIK", "Število navadnih osebnih avtomobilov na 1.000")]
    for obcina in ("Maribor", "Ljubljana", "SLOVENIJA"):
        for leto, v in t.serija("LETO", {"KAZALNIK": kaz, "OBČINE": obcina}):
            vrstice.append(("2221110S", "avtomobilov na 1000 prebivalcev", obcina, leto, v))
    # poti po glavnem prevoznem sredstvu v MO Maribor in MO Ljubljana
    t = pcaxis.razcleni_bajte(beri_px("2281296S"))
    for mo in t.oznake["MESTNA OBČINA"]:
        for nacin in t.oznake["GLAVNO PREVOZNO SREDSTVO"]:
            if nacin.startswith(".."):
                continue                     # podkategorije (voznik/sopotnik) izpustimo
            for leto, v in t.serija("LETO", {"MESTNA OBČINA": mo, "GLAVNO PREVOZNO SREDSTVO": nacin}):
                vrstice.append(("2281296S", nacin, mo, leto, v))
    # kraj parkiranja avtomobila za pot na delo (Slovenija, oba spola)
    t = pcaxis.razcleni_bajte(beri_px("2281931S"))
    for kraj in t.oznake["KRAJ PARKIRANJA"]:
        for leto in t.oznake["LETO"]:
            vrstice.append(("2281931S", kraj, "Slovenija", leto, t.vrednost({"KRAJ PARKIRANJA": kraj, "LETO": leto, "SPOL": "TOT"})))
    baza.zamenjaj("surs", ["tabela", "kazalnik", "obmocje", "leto", "vrednost"], vrstice)
    return len(vrstice)


# ---- 3. Vreme: REST -------------------------------------------------------------------

def _vreme_splet() -> dict:
    r = requests.get("https://api.open-meteo.com/v1/forecast", timeout=20, params={
        "latitude": MARIBOR[0], "longitude": MARIBOR[1], "timezone": "Europe/Ljubljana", "forecast_days": 2,
        "hourly": "temperature_2m,precipitation_probability,precipitation,weather_code"})
    r.raise_for_status()
    return r.json()


def osvezi_vreme(baza: Baza, beri: Callable[[], dict] = _vreme_splet) -> int:
    h = beri()["hourly"]
    vrstice = list(zip(h["time"], h["temperature_2m"], h["precipitation_probability"], h["precipitation"], h["weather_code"]))
    baza.zamenjaj("vreme", ["cas", "temperatura", "verjetnost_padavin", "padavine", "koda"], vrstice)
    return len(vrstice)


# ---- 4. MBajk: gRPC ------------------------------------------------------------------

def osvezi_mbajk(baza: Baza, stub) -> int:
    from stubs import pb
    try:
        odgovor = stub.SeznamPostaj(pb.SeznamZahtevek(), timeout=15)
    except grpc.RpcError as e:
        if e.code() == grpc.StatusCode.UNAVAILABLE and "GBFS" not in (e.details() or ""):
            raise RuntimeError("gRPC storitev MBajk ni zagnana (py mbajk_streznik.py)") from e
        raise RuntimeError(e.details() or e.code().name) from e
    cas = zdaj()
    postaje = [(p.id, p.ime, p.naslov, p.lat, p.lon, p.kapaciteta, p.kolesa, p.prosta_mesta, int(p.deluje),
                datetime.fromtimestamp(p.posodobljeno).isoformat(timespec="seconds") if p.posodobljeno else None)
               for p in odgovor.postaje]
    baza.zamenjaj("mbajk_postaja", ["id", "ime", "naslov", "lat", "lon", "kapaciteta", "kolesa", "prosta_mesta", "deluje", "posodobljeno"], postaje)
    with baza._kljuc, baza.povezava() as c:
        c.executemany("INSERT OR REPLACE INTO mbajk_zgodovina VALUES (?,?,?)", [(cas, p.id, p.kolesa) for p in odgovor.postaje])
        c.execute("DELETE FROM mbajk_zgodovina WHERE cas < strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime', '-2 days')")
    return len(postaje)
