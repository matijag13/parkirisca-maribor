"""Nastavitve iz datoteke .env (API ključi). Datoteka je v .gitignore, zato ključi ne končajo na GitHubu."""

import os
from pathlib import Path

MAPA = Path(__file__).resolve().parent


def pot_baze() -> Path:
    """Privzeto data/parkiranje.db; v vsebniku je baza na skupnem trajnem volumnu (BAZA_POT)."""
    return Path(os.environ.get("BAZA_POT") or MAPA / "data" / "parkiranje.db")


def nalozi_vse() -> None:
    """naloga6/.env; ključ za Groq se, če ga tam ni, vzame še iz naloga4/.env (Naloga 4 ga že ima)."""
    nalozi_env(MAPA / ".env")
    nalozi_env(MAPA.parent / "naloga4" / ".env")


def nalozi_env(pot: Path = MAPA / ".env") -> None:
    """Prebere vrstice KLJUČ=vrednost v okolje; že nastavljenih spremenljivk ne prepiše."""
    if not pot.exists():
        return
    for vrstica in pot.read_text(encoding="utf-8").splitlines():
        vrstica = vrstica.strip()
        if vrstica and not vrstica.startswith("#") and "=" in vrstica:
            k, v = vrstica.split("=", 1)
            v = v.strip().strip('"').strip("'")
            if v:                                    # prazna vrednost ne sme skriti ključa iz naloga4/.env
                os.environ.setdefault(k.strip(), v)
