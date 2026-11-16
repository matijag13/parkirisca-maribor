"""Spletna aplikacija: gRPC odjemalec za strežnik (streznik.py) in HTTP vmesnik za brskalnik.

Brskalnik ne zna govoriti gRPC neposredno, zato ta aplikacija sprejme zahtevek strani, pokliče gRPC strežnik
in odgovor pretvori v JSON; tok zasedenosti posreduje brskalniku kot Server-Sent Events.

Zagon (dva terminala):
    py streznik.py        # gRPC strežnik na localhost:50051
    py app.py             # spletna stran na http://127.0.0.1:8000
"""

import json
import os
from pathlib import Path
from typing import Iterator

import grpc
from fastapi import FastAPI, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from google.protobuf.json_format import MessageToDict

from stubs import pb, pb_grpc

MAPA = Path(__file__).resolve().parent
STATIC = MAPA / "static"

HTTP_KODE = {grpc.StatusCode.NOT_FOUND: 404, grpc.StatusCode.INVALID_ARGUMENT: 400, grpc.StatusCode.UNAVAILABLE: 503,
             grpc.StatusCode.DEADLINE_EXCEEDED: 504}


def v_slovar(sporocilo) -> dict:
    """Protobuf sporočilo -> slovar z imeni polj iz .proto (in z ničelnimi vrednostmi)."""
    try:
        return MessageToDict(sporocilo, preserving_proto_field_name=True, always_print_fields_with_no_presence=True)
    except TypeError:   # starejše različice protobuf
        return MessageToDict(sporocilo, preserving_proto_field_name=True, including_default_value_fields=True)


def opis_napake(e: grpc.RpcError) -> str:
    if e.code() == grpc.StatusCode.UNAVAILABLE:
        return "gRPC strežnik ni dosegljiv (zaženi ga: py streznik.py)"
    return e.details() or e.code().name


def ustvari_app(naslov: str) -> FastAPI:
    app = FastAPI(title="Parkirišča Maribor: gRPC")
    kanal = grpc.insecure_channel(naslov)
    stub = pb_grpc.ParkiriscaStoritevStub(kanal)

    @app.exception_handler(grpc.RpcError)
    async def _rpc(_, e):
        return JSONResponse(status_code=HTTP_KODE.get(e.code(), 502), content={"napaka": opis_napake(e), "koda": e.code().name})

    @app.get("/api/parkirisca")
    def seznam(tip: str = ""):
        return v_slovar(stub.SeznamParkirisc(pb.SeznamZahtevek(tip=tip), timeout=5))

    @app.get("/api/parkirisca/{id}")
    def podrobnosti(id: str):
        return v_slovar(stub.PridobiParkirisce(pb.ParkirisceZahtevek(id=id), timeout=5))

    @app.get("/api/cena")
    def cena(id: str, datum: str, ura: str, trajanje: float):
        return v_slovar(stub.IzracunajCeno(pb.CenaZahtevek(id=id, datum=datum, ura=ura, trajanje_ur=trajanje), timeout=5))

    @app.get("/api/blizu")
    def blizu(lat: float, lon: float, max_m: float = 0):
        return v_slovar(stub.NajblizjaParkirisca(pb.BlizuZahtevek(cilj=pb.Koordinate(lat=lat, lon=lon), max_razdalja_m=max_m), timeout=5))

    @app.get("/api/zasedenost/{id}/tok")
    def tok(id: str, n: int = Query(20, ge=1, le=200), interval: float = Query(1.0, ge=0.1, le=10)):
        """Server-Sent Events: vsaka posodobitev iz gRPC toka postane en dogodek."""
        def generator() -> Iterator[str]:
            klic = stub.TokZasedenosti(pb.ZasedenostZahtevek(id=id, stevilo_meritev=n, interval_s=interval))
            try:
                for posodobitev in klic:
                    yield f"data: {json.dumps(v_slovar(posodobitev))}\n\n"
                yield "event: konec\ndata: {}\n\n"
            except grpc.RpcError as e:
                if e.code() != grpc.StatusCode.CANCELLED:
                    yield f"event: napaka\ndata: {json.dumps({'napaka': opis_napake(e), 'koda': e.code().name})}\n\n"
            finally:
                klic.cancel()    # brskalnik je zaprl povezavo -> prekinemo tok na strežniku
        return StreamingResponse(generator(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})

    @app.get("/")
    def domov():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


def main() -> None:
    import uvicorn

    uvicorn.run(ustvari_app(os.environ.get("GRPC_NASLOV", "localhost:50051")), host="127.0.0.1", port=8000)


if __name__ == "__main__":
    main()
