"""XML izvoz: priporočila (GET /parking?format=xml) in potrdilo o parkiranju.

Vsak dokument se pred vrnitvijo preveri s shemo sheme/parkiranje.xsd (lxml); potrdilo se s pretvorbo
sheme/potrdilo.xsl (XSLT) pretvori v natisljivo HTML stran.
"""

from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional

from lxml import etree

MAPA = Path(__file__).resolve().parent / "sheme"
NS = "urn:tids:parkiranje-maribor"
_SHEMA: Optional[etree.XMLSchema] = None
_XSLT: Optional[etree.XSLT] = None


class NeveljavenXml(ValueError):
    pass


def shema() -> etree.XMLSchema:
    global _SHEMA
    if _SHEMA is None:
        _SHEMA = etree.XMLSchema(etree.parse(str(MAPA / "parkiranje.xsd")))
    return _SHEMA


def _el(stars, ime: str, besedilo: Optional[str] = None, **atributi) -> etree._Element:
    e = etree.SubElement(stars, f"{{{NS}}}{ime}", {k: str(v) for k, v in atributi.items() if v is not None})
    if besedilo is not None:
        e.text = str(besedilo)
    return e


def _bool(v) -> str:
    return "true" if v else "false"


def _preveri(koren: etree._Element) -> bytes:
    if not shema().validate(koren):
        raise NeveljavenXml(str(shema().error_log.last_error))
    return etree.tostring(koren, xml_declaration=True, encoding="UTF-8", pretty_print=True)


def priporocila(cilj: Dict, radij: int, prihod: datetime, trajanje_ur: float, moznosti: List[Dict],
                vreme: Optional[Dict], racunal: str = "") -> bytes:
    koren = etree.Element(f"{{{NS}}}priporocila", nsmap={None: NS},
                          ustvarjeno=datetime.now().isoformat(timespec="seconds"), racunal=racunal or "aplikacija")
    z = _el(koren, "zahteva")
    _el(z, "cilj", cilj.get("ime", ""), lat=f"{cilj['lat']:.6f}", lon=f"{cilj['lon']:.6f}")
    _el(z, "radij", radij)
    _el(z, "prihod", prihod.strftime("%Y-%m-%dT%H:%M"))
    _el(z, "trajanjeUr", trajanje_ur)
    if vreme:
        _el(koren, "vreme", temperatura=vreme["temperatura"], verjetnostPadavin=vreme["verjetnost_padavin"] or 0,
            padavine=vreme["padavine"] or 0)
    for i, m in enumerate(moznosti, start=1):
        e = _el(koren, "moznost", rang=i, nacin=m["nacin"])
        p = _el(e, "parkirisce", id=m["parkirisce_id"], tip=m["tip"], vir=m["vir"], mestEV=m.get("mest_ev") or 0)
        _el(p, "ime", m["parkirisce"])
        _el(p, "lokacija", lat=f"{m['lat']:.6f}", lon=f"{m['lon']:.6f}")
        if m.get("polnilnica"):
            _el(p, "polnilnica", m["polnilnica"]["ime"], razdalja=m["polnilnica"]["razdalja_m"])
        _el(e, "hoja", razdalja=m.get("hoja_m", 0), minut=max(1, m.get("hoja_min") or 1),
            ocena=_bool(m.get("hoja_vir") != "OpenRouteService"))
        _el(e, "cena", znesek=f"{m['cena_eur']:.2f}", valuta="EUR", placljivihUr=m["placljivih_ur"], ocena=_bool(not m["cena_znana"]))
        _el(e, "minutDoCilja", m["minut"])
        _el(e, "ocena", m["ocena"])
        k = _el(e, "koraki")
        for korak in m["koraki"]:
            _el(k, "korak", korak)
    return _preveri(koren)


def potrdilo(seja: Dict) -> bytes:
    if seja.get("stanje") != "obracunana":
        raise NeveljavenXml("seja še ni obračunana")
    koren = etree.Element(f"{{{NS}}}potrdilo", nsmap={None: NS}, stevilka=seja["id"],
                          izdano=(seja.get("posodobljeno") or datetime.now().isoformat(timespec="seconds")))
    _el(koren, "vozilo", registrska=seja["registrska"])
    _el(koren, "parkirisce", seja["parkirisce"], id=seja["parkirisce_id"])
    _el(koren, "zacetek", seja["zacetek"])
    _el(koren, "konec", seja["konec"])
    _el(koren, "trajanjeMinut", seja["trajanje_min"])
    _el(koren, "obracun", cenaNaUro=f"{seja['cena_na_uro']:.2f}", placljivihUr=seja["placljivih_ur"],
        znesek=f"{seja['cena_eur']:.2f}", valuta="EUR", obracunal=seja.get("obracunal") or "obracun")
    return _preveri(koren)


def potrdilo_html(xml: bytes) -> str:
    global _XSLT
    if _XSLT is None:
        _XSLT = etree.XSLT(etree.parse(str(MAPA / "potrdilo.xsl")))
    return str(_XSLT(etree.fromstring(xml)))
