"""Podatki o parkiriščih (cenik Marproma) in pomožni izračuni: razdalja, hoja, plačljive ure."""

import json
import math
from datetime import datetime, timedelta
from pathlib import Path
from typing import Dict, List, Optional, Tuple

CENIK = Path(__file__).resolve().parent / "data" / "cenik.json"

# Koordinate so središče ulice iz OpenStreetMap (Nominatim), zato so približne.
LOKACIJE = {
    "Rakušev trg": (46.5614863, 15.6511923),
    "Mlinska ulica": (46.5604527, 15.6556793),
    "Sodna ulica/Ulica talcev": (46.5595110, 15.6515738),
}


def nalozi_cenik(pot: Path = CENIK) -> dict:
    return json.loads(Path(pot).read_text(encoding="utf-8"))


def parkirisca(cenik: dict) -> List[Dict[str, object]]:
    """Ograjena parkirišča Marproma z ID-ji p1, p2, ... (v vrstnem redu iz cenika)."""
    og = cenik["ograjenaParkirisca"]
    rezultat = []
    for i, p in enumerate(og["parkirisca"], start=1):
        lat, lon = LOKACIJE[p["ime"]]
        rezultat.append({"id": f"p{i}", "ime": p["ime"], "tip": "ograjeno", "stevilo_mest": p["steviloMest"],
                         "mesta_ev": p["steviloMestEl"] or 0, "lat": lat, "lon": lon, "cena_na_uro": og["cenaNaUro"]})
    return rezultat


def razdalja_m(a: Tuple[float, float], b: Tuple[float, float]) -> float:
    r = 6371000.0
    p1, p2 = math.radians(a[0]), math.radians(b[0])
    dp, dl = p2 - p1, math.radians(b[1] - a[1])
    h = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(h))


def minut_peske(razdalja: float) -> int:
    """Zračna razdalja ×1,3 (ovinki), hitrost 80 m/min."""
    return max(1, round(razdalja * 1.3 / 80))


def placljive_ure(zacetek: datetime, trajanje_ur: float, cenik: dict) -> float:
    """Plačljive ure: delavnik 6–22, sobota 8–13, nedelja brezplačno (praznikov ne poznamo)."""
    p = cenik["ograjenaParkirisca"]["placljivost"]
    konec = zacetek + timedelta(hours=trajanje_ur)
    skupaj = 0.0
    dan = zacetek.date()
    while dan <= konec.date():
        okno = p["delavnik"] if dan.weekday() < 5 else (p["sobota"] if dan.weekday() == 5 else None)
        if okno:
            polnoc = datetime.combine(dan, datetime.min.time())
            od, do = polnoc + timedelta(hours=okno["od"]), polnoc + timedelta(hours=okno["do"])
            skupaj += max(0.0, (min(konec, do) - max(zacetek, od)).total_seconds() / 3600)
        dan += timedelta(days=1)
    return round(skupaj, 2)


def opisi_placljivost(cenik: dict) -> str:
    p = cenik["ograjenaParkirisca"]["placljivost"]
    return f"plačljivo ob delavnikih {p['delavnik']['od']}–{p['delavnik']['do']}, sobotah {p['sobota']['od']}–{p['sobota']['do']}, ob nedeljah brezplačno"
