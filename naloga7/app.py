"""Spletna aplikacija, ki s strežniškim procesom komunicira prek poimenovane cevi.

Zagon (dva terminala, vrstni red ni pomemben):
    py streznik.py
    py app.py          -> http://127.0.0.1:8000
"""

import time
from collections import deque
from datetime import datetime
from typing import Optional

from fastapi import FastAPI
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import cev
from odjemalec_cevi import CasovnaOmejitev, CevNiNaVoljo, NapakaStreznika, OdjemalecCevi

STATIC = __import__("pathlib").Path(__file__).resolve().parent / "static"


class Iskanje(BaseModel):
    lat: float
    lon: float
    datum: str
    ura: str
    trajanje_ur: float = Field(ge=0.5, le=24)
    max_pes_min: int = Field(15, ge=1, le=60)
    elektricni: bool = False


def ustvari_app(odjemalec: Optional[OdjemalecCevi] = None) -> FastAPI:
    app = FastAPI(title="Parkirišča Maribor: poimenovane cevi")
    o = odjemalec or OdjemalecCevi()
    dnevnik: deque = deque(maxlen=15)   # zadnje izmenjave sporočil, za prikaz na strani

    def poslji(tip: str, podatki: Optional[dict] = None, **kw) -> dict:
        zacetek = time.perf_counter()
        zapis = {"cas": datetime.now().strftime("%H:%M:%S"), "tip": tip}
        try:
            odgovor = o.zahteva(tip, podatki, **kw)
            zapis.update(ok=True, ms=round((time.perf_counter() - zacetek) * 1000, 1), id=odgovor["id"])
            return odgovor
        except (CevNiNaVoljo, CasovnaOmejitev, NapakaStreznika) as e:
            zapis.update(ok=False, ms=round((time.perf_counter() - zacetek) * 1000, 1), napaka=str(e))
            raise
        finally:
            if tip != "ping":
                dnevnik.appendleft(zapis)

    @app.exception_handler(CevNiNaVoljo)
    async def _ni(_, e):
        return JSONResponse(status_code=503, content={"napaka": "Strežniški proces trenutno ni na voljo.", "podrobno": str(e), "ponovi": True})

    @app.exception_handler(CasovnaOmejitev)
    async def _cas(_, e):
        return JSONResponse(status_code=504, content={"napaka": "Strežnik se ni odzval pravočasno.", "podrobno": str(e), "ponovi": True})

    @app.exception_handler(NapakaStreznika)
    async def _streznik(_, e):
        return JSONResponse(status_code=400, content={"napaka": str(e), "koda": e.koda, "ponovi": False})

    @app.get("/api/stanje")
    def stanje():
        """Hiter ping (en poskus, kratka omejitev), da stran pokaže, ali je strežnik dosegljiv."""
        zacetek = time.perf_counter()
        try:
            r = o.zahteva("ping", poskusi=1, casovna_omejitev=1.5)
            return {"dosegljiv": True, "pid": r["rezultat"]["pid"], "ms": round((time.perf_counter() - zacetek) * 1000, 1), "cev": cev.NASLOV}
        except (CevNiNaVoljo, CasovnaOmejitev) as e:
            return {"dosegljiv": False, "razlog": str(e), "cev": cev.NASLOV}

    @app.post("/api/priporoci")
    def priporoci(iskanje: Iskanje):
        r = poslji("priporoci", iskanje.model_dump())
        return {**r["rezultat"], "trajanje_ms": r["trajanje_ms"]}

    @app.get("/api/cenik-dneva")
    def cenik(datum: str, ura: str):
        return poslji("cenik_dneva", {"datum": datum, "ura": ura})["rezultat"]

    @app.get("/api/dnevnik")
    def dnevnik_():
        return list(dnevnik)

    @app.get("/")
    def domov():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    import uvicorn
    uvicorn.run(ustvari_app(), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
