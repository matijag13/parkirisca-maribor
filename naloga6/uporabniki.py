"""Kdo je poslal zahtevek: prijavljen uporabnik mobilne aplikacije (Firebase Auth) ali neprijavljena naprava.

- Authorization: Bearer <Firebase ID token>: žeton je JWT, podpisan z Googlovim zasebnim ključem. Strežnik podpis preveri
  z Googlovimi javnimi potrdili, preveri še izdajatelja, projekt (aud) in veljavnost; skrivnega ključa za to ne potrebuje.
- X-Naprava: <naključni ID>: aplikacija brez prijave. V bazo gre le zgoščena vrednost (SHA-256).
- brez glave: spletna stran. Njene seje so skupne vsem, ki odprejo spletno stran.
"""

import hashlib
import os
import re
from typing import Callable, List, Optional

from fastapi import HTTPException, Request

NAPRAVA = re.compile(r"^[A-Za-z0-9_-]{16,64}$")
Preveri = Callable[[str], dict]


def preveri_firebase(zeton: str) -> dict:
    """Preveri Firebase ID token in vrne podatke uporabnika; ob neveljavnem žetonu sproži ValueError."""
    from google.auth import exceptions
    from google.auth.transport.requests import Request as GoogleZahtevek
    from google.oauth2 import id_token

    projekt = os.environ.get("FIREBASE_PROJEKT", "")
    if not projekt:
        raise ValueError("FIREBASE_PROJEKT ni nastavljen")
    try:
        p = id_token.verify_firebase_token(zeton, GoogleZahtevek(), audience=projekt, clock_skew_in_seconds=10)
    except exceptions.TransportError as e:
        raise ConnectionError(str(e)) from e
    except exceptions.GoogleAuthError as e:
        raise ValueError(str(e)) from e
    if not p or p.get("iss") != f"https://securetoken.google.com/{projekt}" or not p.get("sub"):
        raise ValueError("žeton ni iz tega projekta")
    return p


class Uporabniki:
    def __init__(self, preveri: Optional[Preveri] = None):
        self.preveri = preveri or preveri_firebase

    def lastniki(self, request: Request) -> List[str]:
        """Oznake, pod katerimi zahtevek vidi seje; prva je lastnik novih sej. Prazen seznam = spletna stran."""
        izhod = []
        glava = request.headers.get("authorization", "")
        if glava.lower().startswith("bearer "):
            try:
                izhod.append(f"fb:{self.preveri(glava[7:].strip())['sub']}")
            except ConnectionError:
                raise HTTPException(503, "Prijave trenutno ni mogoče preveriti (Googlova potrdila niso dosegljiva).")
            except ValueError:
                raise HTTPException(401, "Prijava ni veljavna ali je potekla; prijavi se znova.")
        naprava = request.headers.get("x-naprava", "")
        if naprava:
            if not NAPRAVA.match(naprava):
                raise HTTPException(400, "neveljaven ID naprave")
            izhod.append("naprava:" + hashlib.sha256(naprava.encode()).hexdigest()[:32])
        return izhod
