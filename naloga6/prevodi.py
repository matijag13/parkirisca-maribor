"""Angleški prevodi besedil, ki jih strežnik pošlje mobilni aplikaciji (glava Accept-Language: en).

Izračun ostane v slovenščini; prevede se šele odgovor. Besedilo brez prevoda ostane slovensko.
"""

import re
from typing import List

_PRAVILA = [(re.compile(vzorec, re.S), zamenjava) for vzorec, zamenjava in [
    # koraki načrta
    (r"(\d+) min peš do cilja \((\d+) m, ocena\)", r"\1 min walk to your destination (\2 m, estimate)"),
    (r"(\d+) min peš do cilja \((\d+) m\)", r"\1 min walk to your destination (\2 m)"),
    (r"(\d+) min peš do cilja", r"\1 min walk to your destination"),
    (r"(\d+) min peš do postaje (.+) \((\d+) koles\)", r"\1 min walk to the \2 station (\3 bikes)"),
    (r"(\d+) min z MBajkom do postaje (.+) \((\d+) prostih mest\)", r"\1 min by MBajk to the \2 station (\3 free docks)"),
    (r"polnilnica (.+) (\d+) m od parkirišča", r"charger \1, \2 m from the parking place"),
    # napake
    (r"Prijave trenutno ni mogoče preveriti.*", "Your sign-in can't be verified right now."),
    (r"Prijava ni veljavna ali je potekla.*", "Your sign-in has expired; please sign in again."),
    (r"Preveč zahtevkov.*", "Too many requests; try again in a minute."),
    (r"iskanje naslova trenutno ne deluje.*", "Address search isn't working right now."),
    (r"parkirišče ne obstaja", "This parking place doesn't exist."),
    (r"seja ne obstaja", "This parking session doesn't exist."),
    (r"seja še ni obračunana", "This parking session hasn't been calculated yet."),
    (r"Pomočnik ni nastavljen.*", "The assistant isn't set up on this server."),
    (r"Cilja »(.+)« v Mariboru ne najdem.*", r"Can't find “\1” in Maribor. Try an address."),
    # pomočnik
    (r"najboljša ocena izračuna", "best calculated score"),
    (r"(.*)Model ni izbral možnosti s seznama; prikazana je najboljša po izračunu\.", r"\1The best calculated option is shown."),
]]


def angleski(glave) -> bool:
    """Velja samo za mobilno aplikacijo (pošlje X-Naprava): spletna stran je slovenska tudi v angleškem brskalniku."""
    return "x-naprava" in glave and glave.get("accept-language", "").strip().lower().startswith("en")


def prevedi(besedilo: str) -> str:
    for vzorec, zamenjava in _PRAVILA:
        m = vzorec.fullmatch(besedilo)
        if m:
            return m.expand(zamenjava)
    return besedilo


def prevedi_moznosti(moznosti: List[dict]) -> List[dict]:
    return [{**m, "koraki": [prevedi(k) for k in m["koraki"]]} for m in moznosti]
