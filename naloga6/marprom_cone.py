"""Strganje dodatnih strani Marproma: ulice bele cone po območnih kodah in parkirišča pod Pohorjem."""

import re
from typing import Dict, List, Optional

from bs4 import BeautifulSoup

import marprom_parser

STRANI_CONE = {
    "bela_cona": {"url": f"{marprom_parser.VIR}/bela-cona/", "datoteka": "bela-cona.html"},
    "pohorje": {"url": f"{marprom_parser.VIR}/parkirisca-pod-pohorjem/", "datoteka": "parkirisca-pod-pohorjem.html"},
}

_KODA = re.compile(r"Območna koda\s+(\d{3})\s*[–-]\s*(.+)")
_URE = r"med\s+(\d{1,2})\.\s*in\s+(\d{1,2})\.\s*uro"


def razcleni_belo_cono(html: str) -> Dict[str, object]:
    """Vrne {'cone': [{'koda', 'ime', 'ulice': [{'ime', 'del'}]}], 'placljivost': {...}, 'pobrezje': {...}}."""
    soup = BeautifulSoup(html, "html.parser")
    cone = []
    for h2 in soup.find_all(["h2", "h3"]):
        m = _KODA.match(marprom_parser.cisto(h2.get_text()))
        if not m:
            continue
        gradnik = h2.find_parent(class_="elementor-widget") or h2
        besedilo_el = gradnik.find_next_sibling(class_="elementor-widget-text-editor") or gradnik.find_next("p")
        if besedilo_el is None:
            continue
        for br in besedilo_el.find_all("br"):
            br.replace_with(", ")
        besedilo = marprom_parser.cisto(besedilo_el.get_text(" "))
        besedilo = re.sub(r"(Levi|Desni) breg Drave:", ",", besedilo)
        ulice = []
        for del_ in besedilo.split(","):
            ime = del_.strip(" .;")
            if not ime:
                continue
            je_del = "(del)" in ime
            ulice.append({"ime": ime.replace("(del)", "").strip(), "del": je_del})
        cone.append({"koda": m.group(1), "ime": m.group(2).strip(), "ulice": ulice})
    if not cone:
        raise marprom_parser.ParserNapaka("na strani Bela cona ni seznama območnih kod")

    tekst = marprom_parser.cisto(soup.get_text(" "))
    delavnik = re.search(r"plačljiva ob delavnikih\s+" + _URE, tekst)
    sobota = re.search(r"Ob sobotah\s+" + _URE, tekst)
    pobrezje = re.search(r"Pokopališču Pobrežje, ki je plačljivo ob delavnikih\s+" + _URE, tekst)
    placljivost = {"delavnik": {"od": int(delavnik.group(1)), "do": int(delavnik.group(2))} if delavnik else {"od": 8, "do": 20}}
    if sobota:
        placljivost["sobota"] = {"od": int(sobota.group(1)), "do": int(sobota.group(2))}
    zacetne = re.search(r"Do\s+(\d+)\s+začetnih minut parkiranja v beli coni", tekst)
    if zacetne:
        placljivost["brezplacno_min"] = int(zacetne.group(1))
    return {"cone": cone, "placljivost": placljivost,
            "pobrezje": {"delavnik": {"od": int(pobrezje.group(1)), "do": int(pobrezje.group(2))}} if pobrezje else None}


def razcleni_pohorje(html: str) -> Dict[str, object]:
    """Parkirišča pod Pohorjem: imena, število mest, cena na uro; plačljivo vse dni 24 ur."""
    tekst = marprom_parser.cisto(BeautifulSoup(html, "html.parser").get_text(" "))
    parkirisca = [{"ime": m.group(1).strip(), "mest": int(m.group(2))}
                  for m in re.finditer(r"([A-ZČŠŽ][\wčšžČŠŽ]*(?: [\wčšžČŠŽ]+)?)\s*\((\d+)\s+parkirnih mest", tekst)]
    cena = re.search(r"cena parkiranja znaša\s+(\d+,\d+)\s*EUR/uro", tekst)
    if not parkirisca or not cena:
        raise marprom_parser.ParserNapaka("na strani Parkirišča pod Pohorjem ni pričakovanih podatkov")
    vedno = {"od": 0, "do": 24}
    return {"parkirisca": parkirisca, "cena_na_uro": marprom_parser.v_stevilo(cena.group(1)),
            "placljivost": {"delavnik": vedno, "sobota": vedno, "nedelja": vedno} if "24 ur" in tekst else None}
