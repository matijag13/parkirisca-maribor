"""Pomočnik z velikim jezikovnim modelom (Groq, Llama): uporabnik napiše, kaj potrebuje, v naravnem jeziku.

1. razumi(): iz besedila model izlušči parametre načrta kot JSON (razred Namen), npr.
   »jutri ob 9h grem v službo za 3 ure, imam električni avto« -> cilj, datum, ura, trajanje, električni avto.
2. Aplikacija sama poišče cilj (shranjeni cilj ali Nominatim) in izračuna načrt (številke so vedno iz izračuna).
3. razlozi(): model izbere do 3 možnosti IZKLJUČNO iz izračunanega seznama (po id) in razloži izbiro.
   Izbire z id-jem, ki ga ni na seznamu, se zavržejo (zaščita pred izmišljenimi parkirišči).
"""

import json
from datetime import datetime, timedelta
from typing import Dict, List, Optional

from pydantic import BaseModel, Field

import llm
import prevodi

DNEVI = ["ponedeljek", "torek", "sreda", "četrtek", "petek", "sobota", "nedelja"]


class Namen(BaseModel):
    cilj: str = Field(min_length=2, max_length=120, description="naslov ali ime kraja v Mariboru")
    shranjeni_cilj: Optional[str] = Field(None, description="ime shranjenega cilja, če ga uporabnik omeni")
    datum: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    ura: str = Field(pattern=r"^([01]\d|2[0-3]):[0-5]\d$")
    trajanje_ur: float = Field(ge=0.5, le=24)
    elektricni: bool = False
    max_hoje_min: int = Field(15, ge=1, le=60)
    mbajk: bool = True


class Izbira(BaseModel):
    parkirisce_id: str
    nacin: str = "peš"
    razlog: str = Field(max_length=400)


class Razlaga(BaseModel):
    povzetek: str = Field(max_length=600)
    izbira: List[Izbira] = Field(min_length=1, max_length=3)
    opozorilo: Optional[str] = None


SISTEM_RAZUMI = """Si pomočnik aplikacije za parkiranje v Mariboru. Iz uporabnikovega besedila izlušči podatke za načrt
parkiranja. Odgovori SAMO z JSON v tej obliki:
{"cilj": "naslov ali kraj v Mariboru", "shranjeni_cilj": "ime shranjenega cilja ali null",
 "datum": "LLLL-MM-DD", "ura": "HH:MM", "trajanje_ur": 2, "elektricni": false, "max_hoje_min": 15, "mbajk": true}
Pravila: relativne datume (danes, jutri, v petek) pretvori glede na današnji datum. Če ura ni navedena, uporabi trenutno
uro. Če trajanje ni navedeno, uporabi 2. Če uporabnik omeni enega od shranjenih ciljev, ga vpiši v "shranjeni_cilj"
natanko tako, kot je zapisan na seznamu, in ga ponovi v "cilj". "mbajk" je false, če uporabnik ne želi kolesa.
"""

SISTEM_RAZLOZI = """Si svetovalec za parkiranje v Mariboru in odgovarjaš v slovenščini. Izbereš od 1 do 3 možnosti
IZKLJUČNO s podanega seznama (polje "parkirisce_id" mora biti natanko id s seznama) in na kratko utemeljiš izbiro.
Ne izmišljaj parkirišč, cen ali časov; uporabljaj samo podane številke. Možnost s "samo_za_stranke": true predlagaj le, če
drugih ni, in to povej v opozorilu. Odgovori SAMO z JSON:
{"povzetek": "1-2 stavka", "izbira": [{"parkirisce_id": "...", "nacin": "peš ali MBajk", "razlog": "..."}],
 "opozorilo": "neobvezno, npr. dež ali ocenjena cena, sicer null"}"""


def razumi(klic: llm.Klic, besedilo: str, zdaj: datetime, shranjeni: List[str]) -> Namen:
    uporabnik = (f"Danes je {DNEVI[zdaj.weekday()]}, {zdaj:%Y-%m-%d}, ura je {zdaj:%H:%M}.\n"
                 f"Jutri je {(zdaj + timedelta(days=1)):%Y-%m-%d}.\n"
                 f"Shranjeni cilji uporabnika: {', '.join(shranjeni) if shranjeni else 'jih ni'}.\n\n"
                 f"Besedilo uporabnika: {besedilo}")
    return llm.pridobi_odgovor(klic, [{"role": "system", "content": SISTEM_RAZUMI}, {"role": "user", "content": uporabnik}], Namen)


def _za_model(m: Dict) -> Dict:
    """Za model samo dejstva, ki jih potrebuje (manj besedila, manj možnosti za napako)."""
    return {"parkirisce_id": m["parkirisce_id"], "ime": m["parkirisce"], "nacin": m["nacin"], "minut_do_cilja": m["minut"],
            "cena_eur": m["cena_eur"], "cena_znana": m["cena_znana"], "placljivih_ur": m["placljivih_ur"],
            "mesta_ev": m["mest_ev"], "polnilnica_blizu": bool(m.get("polnilnica")), "samo_za_stranke": bool(m.get("samo_stranke")), "koraki": m["koraki"]}


def razlozi(klic: llm.Klic, namen: Namen, moznosti: List[Dict], vreme: Optional[Dict], angleski: bool = False) -> Razlaga:
    if not moznosti:
        return Razlaga(povzetek="Za ta cilj in omejitev hoje ni nobene možnosti.", izbira=[Izbira(parkirisce_id="-", razlog="-")])
    dan = DNEVI[datetime.fromisoformat(namen.datum).weekday()]
    vreme_b = (f"{vreme['temperatura']:.0f} °C, verjetnost padavin {vreme['verjetnost_padavin']} %" if vreme else "napoved ni na voljo")
    uporabnik = (f"Cilj: {namen.cilj}; {dan} {namen.datum} ob {namen.ura}; parkiranje {namen.trajanje_ur} ur; "
                 f"{'električni avto' if namen.elektricni else 'avto'}; največ {namen.max_hoje_min} min hoje.\n"
                 f"Vreme ob prihodu: {vreme_b}.\n"
                 f"Izračunane možnosti (urejene po oceni, dejstev ne spreminjaj):\n"
                 f"{json.dumps([_za_model(m) for m in moznosti[:6]], ensure_ascii=False, indent=1)}")
    sistem = SISTEM_RAZLOZI.replace("odgovarjaš v slovenščini", "besedila v poljih povzetek, razlog in opozorilo pišeš v angleščini") if angleski else SISTEM_RAZLOZI
    r = llm.pridobi_odgovor(klic, [{"role": "system", "content": sistem}, {"role": "user", "content": uporabnik}], Razlaga)
    dovoljeni = {m["parkirisce_id"] for m in moznosti[:6]}
    veljavne = [i for i in r.izbira if i.parkirisce_id in dovoljeni]
    if not veljavne:      # model je izbral nekaj, česar ni na seznamu: vzamemo najboljšo izračunano možnost
        veljavne = [Izbira(parkirisce_id=moznosti[0]["parkirisce_id"], nacin=moznosti[0]["nacin"], razlog="najboljša ocena izračuna")]
        r.opozorilo = ((r.opozorilo + " ") if r.opozorilo else "") + "Model ni izbral možnosti s seznama; prikazana je najboljša po izračunu."
    r.izbira = veljavne
    if angleski:
        r.opozorilo = prevodi.prevedi(r.opozorilo) if r.opozorilo else None
        for i in r.izbira:
            i.razlog = prevodi.prevedi(i.razlog)
    return r
