# Naloga 5: gRPC

Aplikacija za parkirišča v Mariboru, v kateri podatke od strežnika pridobiva prek **gRPC**. Strežnik (`streznik.py`)
ponuja eno storitev s petimi RPC klici, spletna aplikacija (`app.py`) je gRPC odjemalec, brskalnik pa dobi podatke od nje.

```
brskalnik  --HTTP/JSON, SSE-->  app.py (gRPC odjemalec)  --gRPC-->  streznik.py (ParkiriscaStoritev)
```

Brskalniki ne znajo govoriti gRPC neposredno (potrebovali bi gRPC-Web), zato aplikacija deluje kot vmesnik:
HTTP zahtevek pretvori v gRPC klic, odgovor pa v JSON. Tok zasedenosti posreduje brskalniku kot Server-Sent Events.

## Protokol (`proto/parkirisca.proto`)

Storitev `ParkiriscaStoritev`:

| RPC | Tip | Zahtevek → odgovor |
|---|---|---|
| `SeznamParkirisc` | preprost | `SeznamZahtevek` → `SeznamOdgovor` |
| `PridobiParkirisce` | preprost | `ParkirisceZahtevek` → `Parkirisce` |
| `IzracunajCeno` | preprost | `CenaZahtevek` → `CenaOdgovor` |
| `NajblizjaParkirisca` | preprost | `BlizuZahtevek` → `BlizuOdgovor` |
| `TokZasedenosti` | **pretakanje na strani strežnika** | `ZasedenostZahtevek` → `stream ZasedenostPosodobitev` |

Podatkovni tipi (message): `Koordinate`, `Parkirisce` (z vgnezdenimi `Koordinate`), `ParkirisceRazdalja` ter zahtevki
in odgovori za vsak klic. Napake so gRPC kode: neobstoječe parkirišče `NOT_FOUND`, neveljaven datum ali parametri
`INVALID_ARGUMENT`; aplikacija jih pretvori v HTTP 404/400, ob nedosegljivem strežniku v 503.

## Kaj uporabnik vidi

- **Ob izbiri parkirišča** (dropdown) se pokliče `PridobiParkirisce` in pokažejo podrobnosti.
- **Cena:** datum, ura in trajanje → `IzracunajCeno` (plačljivo delavnik 6–22, sobota 8–13, nedelja brezplačno).
- **Najbližja parkirišča** do izbranega cilja ali do uporabnikove lokacije → `NajblizjaParkirisca`.
- **Zasedenost v živo:** `TokZasedenosti` pošilja posodobitve, graf in trak se osvežujeta ob vsaki.

**Pomembno:** Marprom zasedenosti parkirišč ne objavlja. Tok zato pošilja **simulirane** vrednosti (tipična krivulja
čez dan z naključnimi spremembami); polje `simulirano` je vedno `true`, stran pa to jasno označi. Namen toka je
pokazati gRPC pretakanje, ne prava zasedenost. Podatki o parkiriščih (imena, število mest, cena) so iz cenika
Marproma (Naloga 2, `data/cenik.json`), koordinate pa iz OpenStreetMap (približne, središče ulice).

## Zagon

Zahteva: Python 3.9 ali novejši.

```
py -m pip install -r requirements.txt
py streznik.py        # terminal 1: gRPC strežnik na localhost:50051
py app.py             # terminal 2: stran na http://127.0.0.1:8000
```

Kodi `parkirisca_pb2.py` in `parkirisca_pb2_grpc.py` ob prvem zagonu samodejno nastaneta iz `.proto` (`stubs.py`),
da se ujemata z nameščenimi knjižnicami; zato nista v repozitoriju. Ročno:
`py -m grpc_tools.protoc -Iproto --python_out=. --grpc_python_out=. proto/parkirisca.proto`

Konzolni odjemalec, ki pokliče vseh 5 RPC in izpiše odgovore: `py odjemalec.py`.
Če strežnik teče drugje: `GRPC_NASLOV=host:vrata` za aplikacijo, `--naslov` za odjemalca.

## Datoteke

| Datoteka | Naloga |
|---|---|
| `proto/parkirisca.proto` | definicija sporočil in storitve |
| `streznik.py` | implementacija storitve in zagon strežnika |
| `app.py` | spletna aplikacija, gRPC odjemalec |
| `odjemalec.py` | konzolni gRPC odjemalec |
| `podatki.py` | parkirišča, izračun cene, simulacija zasedenosti |
| `stubs.py` | generiranje in uvoz gRPC kode |
| `static/` | spletna stran (Chart.js, lokalno) |

## Testi

```
py -m unittest discover -s tests
```

Testi zaženejo pravi gRPC strežnik na prostih vratih in preizkusijo vse RPC klice, tok (tudi prekinitev odjemalca),
napake in HTTP vmesnik; interneta ne potrebujejo.
