"""Potisna obvestila na telefon (Firebase Cloud Messaging, HTTP v1).

Storitev posluša dogodek seja.obracunana na vodilu RabbitMQ (svoja vrsta, zato obračuna ne upočasni), poišče lastnika
seje in njegovim telefonom pošlje obvestilo. Telefon ga pokaže tudi, ko je aplikacija zaprta.

Potrebuje ključ storitvenega računa (Firebase > Project settings > Service accounts); pot do datoteke je v naloga6/.env
(FIREBASE_KLJUC). Brez ključa storitev teče, a obvestil ne pošilja.

Zagon:  py obvestila.py
"""

import logging
import os
from pathlib import Path
from typing import Callable, List, Optional, Tuple

import vodilo
from baza import Baza

log = logging.getLogger("obvestila")
MAPA = Path(__file__).resolve().parent
OBSEG = "https://www.googleapis.com/auth/firebase.messaging"
Poslji = Callable[[str, str, str, dict], bool]      # (fid, naslov, besedilo, podatki) -> ali je naprava še prijavljena


def fcm_iz_okolja() -> Optional[Poslji]:
    pot = os.environ.get("FIREBASE_KLJUC", "")
    if not pot:
        return None
    pot_ = Path(pot) if Path(pot).is_absolute() else MAPA / pot
    if not pot_.is_file():
        log.warning("ključa %s ni; obvestil ne pošiljam", pot_.name)
        return None
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2 import service_account

    poverilnice = service_account.Credentials.from_service_account_file(str(pot_), scopes=[OBSEG])
    seja = AuthorizedSession(poverilnice)
    url = f"https://fcm.googleapis.com/v1/projects/{poverilnice.project_id}/messages:send"

    def poslji(fid: str, naslov: str, besedilo: str, podatki: dict) -> bool:
        r = seja.post(url, timeout=10, json={"message": {
            "fid": fid, "notification": {"title": naslov, "body": besedilo},
            "data": {k: str(v) for k, v in podatki.items()},
            "android": {"priority": "high", "notification": {"channel_id": "parkiranje"}}}})
        if r.status_code == 404:
            return False                                # UNREGISTERED: aplikacija je odstranjena
        r.raise_for_status()
        return True

    return poslji


def cena(v: float) -> str:
    return f"{v:.2f} €".replace(".", ",")


class Obvestila:
    def __init__(self, baza: Baza, poslji: Optional[Poslji]):
        self.baza, self.poslji = baza, poslji
        self.poslanih = 0

    def telefoni(self, lastnik: str) -> List[Tuple[str, str]]:
        return [(r["fid"], r["jezik"]) for r in self.baza.vrstice("SELECT fid, jezik FROM telefon WHERE lastnik=?", (lastnik,))]

    def obdelaj(self, s: dict, _kljuc: str, _objavi) -> None:
        if s["tip"] != "seja.obracunana":
            raise vodilo.NeveljavnoSporocilo(f"nepričakovan tip: {s['tip']}")
        p = s["podatki"]
        seja = self.baza.vrstice("SELECT * FROM seja WHERE id=?", (str(p.get("seja_id") or ""),))
        if not seja or not seja[0]["lastnik"] or not self.poslji:
            return
        minut = int(p["trajanje_min"])
        for fid, jezik in self.telefoni(seja[0]["lastnik"]):
            en = jezik == "en"
            if not seja[0]["cena_znana"]:
                cena_b = "price unknown" if en else "cena ni znana"
            else:
                cena_b = cena(p["cena_eur"]) if p["cena_eur"] else "free" if en else "brezplačno"
            besedilo = f"{seja[0]['parkirisce']}: {minut // 60} h {minut % 60} min, " + cena_b
            try:
                if self.poslji(fid, "Your parking has been calculated" if en else "Parkiranje je obračunano", besedilo, {"tip": "obracun", "seja_id": seja[0]["id"]}):
                    self.poslanih += 1
                else:
                    self.baza.izvedi("DELETE FROM telefon WHERE fid=?", (fid,))
            except Exception as e:      # noqa: BLE001 – obvestilo ni bistveno; obračun je že v bazi
                log.warning("obvestilo ni poslano: %s", type(e).__name__)


def main() -> None:
    import okolje

    okolje.nalozi_vse()
    vodilo.nastavi_belezenje()
    (MAPA / "data").mkdir(exist_ok=True)
    poslji = fcm_iz_okolja()
    log.info("pošiljanje na telefone: %s", "vključeno" if poslji else "izključeno (ni ključa FIREBASE_KLJUC)")
    o = Obvestila(Baza(okolje.pot_baze()), poslji)
    vodilo.zazeni_storitev(vodilo.VRSTA_POTISNA, o.obdelaj, utrip={"ime": "obvestila", "opis": "potisna obvestila (FCM)", "vkljuceno": bool(poslji)})


if __name__ == "__main__":
    main()
