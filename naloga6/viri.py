"""Osvežitev posameznih zunanjih virov: vsak prebere vir s svojo tehnologijo in zapiše podatke v bazo.

| vir      | tehnologija                 | kaj                                          |
|----------|-----------------------------|----------------------------------------------|
| marprom  | spletno strganje (HTML)     | cenik, ograjena parkirišča, čas plačljivosti |
| surs     | PC-Axis (SiStat)            | motorizacija, izbira prevoza, kraj parkiranja |
| vreme    | REST (Open-Meteo)           | napoved po urah za 2 dni                     |
| mbajk    | gRPC (lastna storitev nad GBFS) | postaje in prosta kolesa                 |
| osm      | REST (Overpass API)         | ostala parkirišča iz OpenStreetMap           |
| polnilnice | REST (Overpass API)       | javne polnilnice za električna vozila (OSM)  |
"""

import time
from datetime import datetime
from pathlib import Path
from typing import Callable, Optional

import grpc
import requests

import json

import marprom_cone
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


# Parkirišča pod Pohorjem (OpenStreetMap; približno)
LOKACIJE_POHORJE = {
    "Vzpenjača 1": (46.5334697, 15.6000971),
    "Vzpenjača 2": (46.5339611, 15.6002004),
}


# ---- 1. Marprom: spletno strganje --------------------------------------------

def _html_splet(kljuc: str) -> str:
    strani = {**marprom_parser.STRANI, **marprom_cone.STRANI_CONE}
    html, _ = marprom_parser.prenesi(strani[kljuc]["url"], MAPA / ".cache", 1, True)
    time.sleep(marprom_parser.PREMOR_MED_ZAHTEVAMI_S)     # vljudno do strežnika
    return html


def _nominatim(naslov: str) -> Optional[tuple]:
    time.sleep(1.1)                                         # pravilo Nominatim: največ 1 zahteva na sekundo
    r = requests.get("https://nominatim.openstreetmap.org/search", headers={"User-Agent": UA}, timeout=20, params={
        "q": naslov, "format": "jsonv2", "limit": 1, "countrycodes": "si", "viewbox": "15.50,46.62,15.75,46.50", "bounded": 1})
    r.raise_for_status()
    z = r.json()
    return (float(z[0]["lat"]), float(z[0]["lon"])) if z else None


def geokodiraj(baza: Baza, naslov: str, splet: Callable[[str], Optional[tuple]] = _nominatim) -> Optional[tuple]:
    """Naslov -> (lat, lon); rezultat (tudi neuspeh) se shrani v bazo, da ulice ne iščemo ob vsaki osvežitvi znova."""
    r = baza.vrstice("SELECT lat, lon, najdeno FROM geokodirano WHERE naslov=?", (naslov,))
    if r:
        return (r[0]["lat"], r[0]["lon"]) if r[0]["najdeno"] else None
    tocka = splet(naslov)
    baza.izvedi("INSERT OR REPLACE INTO geokodirano VALUES (?,?,?,?,?)",
                (naslov, tocka[0] if tocka else None, tocka[1] if tocka else None, int(tocka is not None), zdaj()))
    return tocka


def osvezi_marprom(baza: Baza, beri_html: Callable[[str], str] = _html_splet,
                   geokodiraj_splet: Callable[[str], Optional[tuple]] = _nominatim) -> int:
    cenik = marprom_parser.razcleni_cenik(beri_html("cenik"))
    ograjena = marprom_parser.razcleni_ograjena(beri_html("ograjena"))
    p = marprom_parser.sestavi(cenik, ograjena, zdaj())
    og = p["ograjenaParkirisca"]
    vrstice = []
    for i, park in enumerate(og["parkirisca"], start=1):
        lok = LOKACIJE.get(park["ime"]) or geokodiraj(baza, f"{park['ime']}, Maribor", geokodiraj_splet)
        if lok is None:
            continue                         # novo parkirišče brez znane lokacije: ne ugibamo
        vrstice.append((f"m{i}", park["ime"], "ograjeno", lok[0], lok[1], park["steviloMest"], park["steviloMestEl"] or 0,
                        og["cenaNaUro"], "marprom", "", None, zdaj()))

    # bela cona: ulice po območnih kodah; lokacija je sredina ulice (Nominatim), cena po kodi iz cenika
    cene_kod = {o["koda"]: o for o in p["belaCona"]["urnaCena"]}
    bela = marprom_cone.razcleni_belo_cono(beri_html("bela_cona"))
    for cona in bela["cone"]:
        cone_cena = cene_kod.get(cona["koda"])
        if cone_cena is None or cone_cena["avtodomi"]:
            continue                         # koda 315 je samo za avtodome
        placljivost = bela["pobrezje"] if cona["koda"] == "316" and bela["pobrezje"] else bela["placljivost"]
        for j, ulica in enumerate(cona["ulice"], start=1):
            lok = geokodiraj(baza, f"{ulica['ime']}, Maribor", geokodiraj_splet)
            if lok is None:
                continue
            opomba = f"bela cona, območna koda {cona['koda']} ({cona['ime']}); lokacija je sredina ulice" + (", plačljiv le del ulice" if ulica["del"] else "")
            vrstice.append((f"c{cona['koda']}-{j}", f"{ulica['ime']} (bela cona {cona['koda']})", "bela cona", lok[0], lok[1], None, 0,
                            cone_cena["cenaNaUro"], "marprom", opomba, json.dumps(placljivost), zdaj()))

    # parkirišča pod Pohorjem: plačljivo vse dni, 24 ur
    pohorje = marprom_cone.razcleni_pohorje(beri_html("pohorje"))
    for j, park in enumerate(pohorje["parkirisca"], start=1):
        lok = LOKACIJE_POHORJE.get(park["ime"]) or geokodiraj(baza, f"{park['ime']}, Maribor", geokodiraj_splet)
        if lok is None:
            continue
        vrstice.append((f"h{j}", f"{park['ime']} (pod Pohorjem)", "ograjeno", lok[0], lok[1], park["mest"], 0, pohorje["cena_na_uro"],
                        "marprom", "pri spodnji postaji Pohorske vzpenjače; plačljivo vse dni 24 ur", json.dumps(pohorje["placljivost"]), zdaj()))

    baza.zamenjaj("parkirisce", ["id", "ime", "tip", "lat", "lon", "mest", "mest_ev", "cena_na_uro", "vir", "opomba", "placljivost", "posodobljeno"],
                  vrstice, "vir = 'marprom'")
    baza.zamenjaj("cena_cone", ["koda", "cena_na_uro", "avtodomi", "max_na_dan"],
                  [(o["koda"], o["cenaNaUro"], int(o["avtodomi"]), o["maxNaDan"]) for o in p["belaCona"]["urnaCena"]])
    baza.nastavi("placljivost", og["placljivost"])
    baza.nastavi("cena_ograjena", og["cenaNaUro"])
    baza.nastavi("cenik_velja_od", p["meta"]["veljaOd"])
    return len(vrstice)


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


# ---- 4. OpenStreetMap: REST (Overpass API) ---------------------------------------------

OVERPASS = ["https://overpass-api.de/api/interpreter", "https://overpass.private.coffee/api/interpreter"]
OVERPASS_POIZVEDBA = """[out:json][timeout:90];
area["name"="Maribor"]["boundary"="administrative"]["admin_level"="8"]->.a;
nwr["amenity"="parking"](area.a);
out center tags;"""
TIP_OSM = {"surface": "na prostem", "multi-storey": "garažna hiša", "underground": "podzemna garaža", "street_side": "ob cesti",
           "lane": "ob cesti", "rooftop": "na strehi"}


def _overpass_splet(poizvedba: str = OVERPASS_POIZVEDBA) -> dict:
    """Poskusi glavni strežnik Overpass, ob napaki še rezervnega."""
    napaka: Optional[Exception] = None
    for url in OVERPASS:
        try:
            r = requests.post(url, data={"data": poizvedba}, headers={"User-Agent": UA}, timeout=120)
            r.raise_for_status()
            return r.json()
        except (requests.RequestException, ValueError) as e:
            napaka = e
    raise RuntimeError(f"Overpass ni dosegljiv: {napaka}")


def osvezi_osm(baza: Baza, beri: Callable[[], dict] = _overpass_splet) -> int:
    """Parkirišča iz OpenStreetMap: vsa javna (ne zasebna); neimenovana z manj kot 5 mesti izpustimo.

    Parkirišč, ki so manj kot 80 m od parkirišča Marproma, ne dodamo (isto parkirišče, Marprom ima boljše podatke).
    Cena: fee=no -> 0 €; sicer cena ni znana in za načrt uporabimo ceno ograjenih parkirišč Marproma kot oceno.
    """
    ocena_cene = baza.nastavitev("cena_ograjena", 1.6)
    marprom = list(LOKACIJE.values()) + [(p["lat"], p["lon"]) for p in baza.vrstice("SELECT lat, lon FROM parkirisce WHERE vir='marprom'")]
    vrstice = []
    for e in beri().get("elements", []):
        t = e.get("tags", {})
        lat, lon = (e.get("lat"), e.get("lon")) if "lat" in e else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
        if lat is None or t.get("access") in ("private", "no", "permit", "delivery"):
            continue
        try:
            mest = int(t.get("capacity", "")) if t.get("capacity") else None
        except ValueError:
            mest = None
        if not t.get("name") and mest is not None and mest < 5:
            continue
        if any(_razdalja((lat, lon), m) < 80 for m in marprom):
            continue
        brezplacno = t.get("fee") == "no"
        vrsta = TIP_OSM.get(t.get("parking", ""), "parkirišče")
        pr = t.get("park_ride", "no") != "no"
        ime = t.get("name") or (f"Parkirišče ({vrsta}, {mest} mest)" if mest else f"Parkirišče ({vrsta})")
        if pr and "P+R" not in ime and "P&R" not in ime:
            ime = f"P+R {ime}"
        opomba = ", ".join(x for x in [vrsta, "samo za stranke" if t.get("access") == "customers" else "",
                                       "brezplačno" if brezplacno else ("plačljivo" if t.get("fee") == "yes" else ""),
                                       t.get("operator", "")] if x)
        try:
            ev = int(t.get("capacity:charging", 0) or 0)
        except ValueError:
            ev = 0
        vrstice.append((f"o{e['type'][0]}{e['id']}", ime, "osm", lat, lon, mest, ev, 0.0 if brezplacno else ocena_cene,
                        int(brezplacno), "osm", opomba, zdaj()))
    baza.zamenjaj("parkirisce", ["id", "ime", "tip", "lat", "lon", "mest", "mest_ev", "cena_na_uro", "cena_znana", "vir", "opomba", "posodobljeno"],
                  vrstice, "vir = 'osm'")
    return len(vrstice)


OVERPASS_POLNILNICE = """[out:json][timeout:60];
area["name"="Maribor"]["boundary"="administrative"]["admin_level"="8"]->.a;
nwr["amenity"="charging_station"](area.a);
out center tags;"""


def osvezi_polnilnice(baza: Baza, beri: Callable[[], dict] = lambda: _overpass_splet(OVERPASS_POLNILNICE)) -> int:
    """Javne polnilnice za električna vozila (OpenStreetMap, amenity=charging_station); zasebne izpustimo."""
    vrstice = []
    for e in beri().get("elements", []):
        t = e.get("tags", {})
        lat, lon = (e.get("lat"), e.get("lon")) if "lat" in e else (e.get("center", {}).get("lat"), e.get("center", {}).get("lon"))
        if lat is None or t.get("access") in ("private", "no"):
            continue
        try:
            prikljuckov = int(t.get("capacity") or t.get("sockets") or 0) or None
        except ValueError:
            prikljuckov = None
        placljivo = {"yes": "plačljivo", "no": "brezplačno"}.get(t.get("fee", ""), "")
        vrstice.append((f"e{e['type'][0]}{e['id']}", t.get("name") or t.get("operator") or "Polnilnica", lat, lon,
                        t.get("operator", ""), prikljuckov, placljivo, zdaj()))
    baza.zamenjaj("polnilnica", ["id", "ime", "lat", "lon", "operater", "prikljuckov", "placljivo", "posodobljeno"], vrstice)
    return len(vrstice)


def _razdalja(a, b) -> float:
    import math
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    h = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(b[1] - a[1]) / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


# ---- 5. MBajk: gRPC ------------------------------------------------------------------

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
