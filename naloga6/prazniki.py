"""Dela prosti dnevi v Sloveniji (Zakon o praznikih in dela prostih dnevih). Parkirnina se zaračunava »ob delavnikih«,
zato za dela prost dan veljajo pravila za nedeljo."""

from datetime import date, timedelta
from functools import lru_cache

STALNI = {(1, 1), (1, 2), (2, 8), (4, 27), (5, 1), (5, 2), (6, 25), (8, 15), (10, 31), (11, 1), (12, 25), (12, 26)}


@lru_cache(maxsize=16)
def velikonocni_ponedeljek(leto: int) -> date:
    """Velika noč po gregorijanskem koledarju (Meeus/Jones/Butcher) + 1 dan."""
    a, b, c = leto % 19, leto // 100, leto % 100
    h = (19 * a + b - b // 4 - (b - (b + 8) // 25 + 1) // 3 + 15) % 30
    k = (32 + 2 * (b % 4) + 2 * (c // 4) - h - c % 4) % 7
    m = (a + 11 * h + 22 * k) // 451
    mesec, dan = divmod(h + k - 7 * m + 114, 31)
    return date(leto, mesec, dan + 1) + timedelta(days=1)


def dela_prost(dan: date) -> bool:
    return (dan.month, dan.day) in STALNI or dan == velikonocni_ponedeljek(dan.year)
