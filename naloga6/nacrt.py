"""Načrtovanje: kje parkirati za izbran cilj in termin, tudi z možnostjo »parkiraj dlje in nadaljuj z MBajkom«."""

import json
import math
from datetime import datetime, timedelta
from typing import Dict, List, Optional, Tuple

from prazniki import dela_prost

HOJA_M_MIN = 80        # m/min
KOLO_M_MIN = 250       # m/min
OVINKI = 1.3           # zračna razdalja -> pot
KAZEN_STRANKE = 5.0    # € v oceni: parkirišče samo za stranke pride na vrsto šele, če drugega ni blizu
VREDNOST_MINUTE = 0.10 # € na minuto potovanja (za primerjavo cene in časa)


def razdalja_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371000 * math.asin(math.sqrt(h))


def minut(razdalja: float, hitrost: float) -> int:
    return max(1, round(razdalja * OVINKI / hitrost))


def placljive_ure(zacetek: datetime, trajanje_ur: float, placljivost: Optional[dict]) -> float:
    """Plačljive ure po pravilih iz cenika (delavnik, sobota, nedelja; praznik kot nedelja). Brez pravil: vse ure.

    brezplacno_min: tako kratko parkiranje je v beli coni brezplačno; daljše štejemo od začetka, da cena ni prenizka.
    """
    if not placljivost:
        return trajanje_ur
    if trajanje_ur * 60 <= (placljivost.get("brezplacno_min") or 0):
        return 0.0
    konec = zacetek + timedelta(hours=trajanje_ur)
    skupaj, dan = 0.0, zacetek.date()
    while dan <= konec.date():
        okno = placljivost.get("nedelja" if dan.weekday() == 6 or dela_prost(dan) else "sobota" if dan.weekday() == 5 else "delavnik")
        if okno:
            polnoc = datetime.combine(dan, datetime.min.time())
            od, do = polnoc + timedelta(hours=okno["od"]), polnoc + timedelta(hours=okno["do"])
            skupaj += max(0.0, (min(konec, do) - max(zacetek, od)).total_seconds() / 3600)
        dan += timedelta(days=1)
    return round(skupaj, 2)


def najblizja(tocka: Tuple[float, float], postaje: List[Dict], pogoj) -> Optional[Tuple[Dict, float]]:
    kandidati = [(p, razdalja_m(tocka, (p["lat"], p["lon"]))) for p in postaje if p["deluje"] and pogoj(p)]
    return min(kandidati, key=lambda x: x[1]) if kandidati else None


POLNILNICA_BLIZU_M = 150    # polnilnica toliko od parkirišča šteje kot »ob parkirišču«


def nacrtuj(cilj: Tuple[float, float], zacetek: datetime, trajanje_ur: float, parkirisca: List[Dict], postaje: List[Dict],
            placljivost: Optional[dict], elektricni: bool = False, max_hoje_min: int = 15,
            dez: bool = False, hoja_pot: Optional[Dict[str, Dict]] = None,
            polnilnice: Optional[List[Dict]] = None) -> List[Dict]:
    """Vrne možnosti, urejene po oceni = cena + vrednost časa potovanja tja in nazaj (- bonus za polnilnico).

    Za vsako parkirišče: (1) peš do cilja, če je hoja dovolj kratka; (2) z MBajkom, če je parkirišče dlje od cilja:
    peš do najbližje postaje s kolesi, vožnja do postaje s prostim mestom ob cilju, peš do cilja.
    Ob dežju dobi kolo kazen (dvojna vrednost časa vožnje).
    hoja_pot: {id parkirišča: {"m", "min"}} iz OpenRouteService; za ostala parkirišča je čas hoje ocena.
    polnilnice: javne polnilnice (OpenStreetMap); pri električnem avtu je bonus tudi za polnilnico ob parkirišču.
    """
    hoja_pot = hoja_pot or {}
    polnilnice = polnilnice or []
    moznosti = []
    for p in parkirisca:
        # parkirišče ima lahko svoj čas plačljivosti (bela cona 8–20, Pohorje 24 ur); sicer velja splošni
        ure = placljive_ure(zacetek, trajanje_ur, json.loads(p["placljivost"]) if p.get("placljivost") else placljivost)
        cena = round(ure * (p["cena_na_uro"] or 0), 2)
        polnilnica = None
        if elektricni and not p.get("mest_ev") and polnilnice:
            blizu = [(razdalja_m((p["lat"], p["lon"]), (x["lat"], x["lon"])), x) for x in polnilnice]
            blizu = [b for b in blizu if b[0] <= POLNILNICA_BLIZU_M]
            if blizu:
                d_, x = min(blizu, key=lambda b: b[0])
                polnilnica = {"ime": x.get("ime") or "javna polnilnica", "razdalja_m": round(d_)}
        stranke = "samo za stranke" in (p.get("opomba") or "")
        bonus = 1.0 if elektricni and (p.get("mest_ev") or polnilnica) else 0.0
        if stranke:
            bonus -= KAZEN_STRANKE
        osnova = {"parkirisce_id": p["id"], "parkirisce": p["ime"], "tip": p["tip"], "vir": p["vir"], "lat": p["lat"], "lon": p["lon"],
                  "cena_eur": cena, "placljivih_ur": ure, "mest_ev": p.get("mest_ev") or 0,
                  "cena_znana": bool(p.get("cena_znana", 1)), "cena_na_uro": p["cena_na_uro"] or 0,
                  "placljivost": p.get("placljivost"), "polnilnica": polnilnica,
                  "samo_stranke": stranke}
        d = razdalja_m((p["lat"], p["lon"]), cilj)
        if p["id"] in hoja_pot:
            hoja, hoja_m, hoja_vir = hoja_pot[p["id"]]["min"], hoja_pot[p["id"]]["m"], "OpenRouteService"
        else:
            hoja, hoja_m, hoja_vir = minut(d, HOJA_M_MIN), round(d * OVINKI), "ocena"
        if hoja <= max_hoje_min:
            moznosti.append({**osnova, "nacin": "peš", "minut": hoja, "hoja_min": hoja, "hoja_m": hoja_m, "hoja_vir": hoja_vir,
                             "koraki": [f"{hoja} min peš do cilja ({hoja_m} m{'' if hoja_vir != 'ocena' else ', ocena'})"]
                             + ([f"polnilnica {polnilnica['ime']} {polnilnica['razdalja_m']} m od parkirišča"] if polnilnica else []),
                             "ocena": round(cena + 2 * hoja * VREDNOST_MINUTE - bonus, 2)})
        if hoja > 8 and postaje:
            a = najblizja((p["lat"], p["lon"]), postaje, lambda s: s["kolesa"] > 0)
            b = najblizja(cilj, postaje, lambda s: s["prosta_mesta"] > 0)
            if a and b and a[0]["id"] != b[0]["id"]:
                pes1, pes2 = minut(a[1], HOJA_M_MIN), minut(b[1], HOJA_M_MIN)
                voznja = minut(razdalja_m((a[0]["lat"], a[0]["lon"]), (b[0]["lat"], b[0]["lon"])), KOLO_M_MIN)
                skupaj = pes1 + voznja + pes2
                if pes1 + pes2 <= max_hoje_min and skupaj < hoja:
                    utez = VREDNOST_MINUTE * (2 if dez else 1)
                    moznosti.append({**osnova, "nacin": "MBajk", "minut": skupaj, "hoja_min": pes1 + pes2, "hoja_m": round((a[1] + b[1]) * OVINKI), "hoja_vir": "ocena",
                                     "koraki": [f"{pes1} min peš do postaje {a[0]['ime']} ({a[0]['kolesa']} koles)",
                                                f"{voznja} min z MBajkom do postaje {b[0]['ime']} ({b[0]['prosta_mesta']} prostih mest)",
                                                f"{pes2} min peš do cilja"],
                                     "postaja_od": a[0]["id"], "postaja_do": b[0]["id"],
                                     "ocena": round(cena + 2 * ((pes1 + pes2) * VREDNOST_MINUTE + voznja * utez) - bonus, 2)})
    moznosti.sort(key=lambda m: (m["ocena"], m["minut"]))
    return moznosti
