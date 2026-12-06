"""Spletna aplikacija: uporabnikova dejanja objavi kot dogodke na vodilo RabbitMQ, obvestila storitev pa
brskalniku sproti posreduje prek Server-Sent Events (brez osveževanja strani).

Zagon:  py app.py        -> http://127.0.0.1:8000
"""

import asyncio
import json
import threading
from collections import deque
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import podatki
import vodilo

STATIC = Path(__file__).resolve().parent / "static"


class Vozilo(BaseModel):
    parkirisce: str = Field(pattern=r"^p\d+$")
    registrska: str = Field(min_length=3, max_length=12)
    cas: Optional[datetime] = None          # privzeto zdaj


class Vodilo:
    """Povezava aplikacije z vodilom: objavitelj + nit, ki posluša obvestila in jih razpošilja odprtim stranem."""

    def __init__(self, url: str = vodilo.URL):
        self.url = url
        self.objavitelj = vodilo.Objavitelj(url)
        self.povezano = False
        self.stanje: Optional[dict] = None        # zadnji posnetek zasedenosti
        self.dnevnik: deque = deque(maxlen=40)    # zadnja obvestila, za stran, ki se odpre kasneje
        self.narocniki: set = set()
        self.zanka: Optional[asyncio.AbstractEventLoop] = None
        self.ustavljen = threading.Event()
        self.nit: Optional[threading.Thread] = None

    def zazeni(self) -> None:
        self.nit = threading.Thread(target=vodilo.poslusaj, args=(None, self._prejeto, self.ustavljen),
                                    kwargs={"url": self.url, "ob_povezavi": self._ob_povezavi, "ob_stanju": self._ob_stanju},
                                    daemon=True)
        self.nit.start()

    def ustavi(self) -> None:
        self.ustavljen.set()
        if self.nit:
            self.nit.join(3)
        self.objavitelj.zapri()

    def _ob_povezavi(self, objavi) -> None:
        # stanja ob zagonu ne poznamo: vprašamo storitev zasedenosti (odgovor pride kot obvestilo "stanje")
        objavi(vodilo.DOGODKI, "stanje.zahteva", vodilo.sporocilo("stanje.zahteva", {}, "app"))

    def _ob_stanju(self, povezano: bool) -> None:
        if povezano != self.povezano:
            self.povezano = povezano
            self._razposlji({"tip": "vodilo", "podatki": {"povezano": povezano}, "cas": datetime.now().isoformat(timespec="seconds")})

    def _prejeto(self, s: dict, _kljuc: str, _objavi) -> None:
        if s["tip"] == "stanje":
            self.stanje = s["podatki"]
        else:
            self.dnevnik.appendleft(s)
        self._razposlji(s)

    def _razposlji(self, s: dict) -> None:
        if self.zanka is None:
            return
        for q in list(self.narocniki):
            self.zanka.call_soon_threadsafe(_dodaj, q, s)

    def objavi_dogodek(self, tip: str, kljuc: str, p: dict) -> dict:
        s = vodilo.sporocilo(tip, p, "app")
        zapis = {**s, "kljuc": kljuc, "tip": f"poslano:{tip}"}
        # v dnevnik ga zapišemo pred objavo, sicer bi bil odgovor storitve lahko prikazan pred njim
        self.dnevnik.appendleft(zapis)
        self._razposlji(dict(zapis))
        try:
            self.objavitelj.objavi(vodilo.DOGODKI, kljuc, s)
        except vodilo.VodiloNiNaVoljo:
            zapis["tip"] = f"neposlano:{tip}"
            self._razposlji(dict(zapis))
            raise
        return s


def _dodaj(q: asyncio.Queue, s: dict) -> None:
    try:
        q.put_nowait(s)
    except asyncio.QueueFull:          # stran ne bere (npr. zavihek v ozadju): odvečna obvestila izpustimo
        pass


def ustvari_app(url: str = vodilo.URL, poslusaj: bool = True) -> FastAPI:
    v = Vodilo(url)

    @asynccontextmanager
    async def zivljenje(_app):
        v.zanka = asyncio.get_running_loop()
        if poslusaj:
            v.zazeni()
        yield
        v.ustavi()

    app = FastAPI(title="Parkirišča Maribor: dogodkovno vodilo", lifespan=zivljenje)
    app.state.vodilo = v
    parkirisca = [{"id": p["id"], "ime": p["ime"], "mest": p["stevilo_mest"]} for p in podatki.parkirisca(podatki.nalozi_cenik())]

    @app.exception_handler(vodilo.VodiloNiNaVoljo)
    async def _ni(_, e):
        return JSONResponse(status_code=503, content={"napaka": "Vodilo RabbitMQ ni dosegljivo; dogodek ni bil poslan.", "podrobno": str(e)})

    def _dogodek(tip: str, x: Vozilo) -> dict:
        cas = (x.cas or datetime.now()).isoformat(timespec="minutes")
        s = v.objavi_dogodek(tip, f"{tip}.{x.parkirisce}", {"parkirisce": x.parkirisce, "registrska": x.registrska, "cas": cas})
        return {"poslano": True, "id": s["id"]}

    @app.post("/api/prihod", status_code=202)
    def prihod(x: Vozilo):
        return _dogodek("vozilo.prihod", x)

    @app.post("/api/odhod", status_code=202)
    def odhod(x: Vozilo):
        return _dogodek("vozilo.odhod", x)

    @app.get("/api/parkirisca")
    def seznam():
        return parkirisca

    @app.get("/api/stanje")
    def stanje():
        return {"vodilo": v.povezano, "zasedenost": v.stanje}

    @app.get("/api/dnevnik")
    def dnevnik():
        return list(v.dnevnik)

    @app.get("/api/dogodki")
    async def dogodki(request: Request):
        """Tok Server-Sent Events: najprej trenutno stanje, nato vsako novo obvestilo z vodila."""
        q: asyncio.Queue = asyncio.Queue(maxsize=200)
        v.narocniki.add(q)

        async def tok():
            try:
                zdaj = datetime.now().isoformat(timespec="seconds")
                yield _sse({"tip": "vodilo", "podatki": {"povezano": v.povezano}, "cas": zdaj})
                if v.stanje is not None:
                    yield _sse({"tip": "stanje", "podatki": v.stanje, "cas": zdaj, "vir": "app (zadnje znano)"})
                while not v.ustavljen.is_set():
                    if await request.is_disconnected():
                        break
                    try:
                        s = await asyncio.wait_for(q.get(), timeout=10)
                    except asyncio.TimeoutError:
                        yield ": ping\n\n"          # ohranja povezavo odprto
                        continue
                    yield _sse(s)
            finally:
                v.narocniki.discard(q)

        return StreamingResponse(tok(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/")
    def domov():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def _sse(s: dict) -> str:
    return f"data: {json.dumps(s, ensure_ascii=False)}\n\n"


def main() -> None:
    import uvicorn
    vodilo.nastavi_belezenje()
    uvicorn.run(ustvari_app(), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
