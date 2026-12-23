# Parkiranje Maribor

Projekt pri predmetu Tehnologije integracije in digitalizacije storitev (TIDS). Spletna storitev voznikom v Mariboru
pomaga najti primerno parkirišče blizu cilja: upošteva ceno in čas plačljivosti, peš pot, vreme, MBajk in polnilnice,
spremlja parkiranje do obračuna in izda potrdilo.

**Končna aplikacija je v mapi [`naloga6`](naloga6/README.md)** in združuje tehnologije vseh vaj. Mobilna
aplikacija za Android je v mapi [`mobilna`](mobilna/README.md), postavitev na strežnik v mapi [`deploy`](deploy/README.md).
Mape `naloga1` do `naloga8` vsebujejo posamezne naloge, kot so bile oddane.

## Zagon celotnega sistema

Potrebno: Python 3.9 ali novejši in Docker Desktop.

```
py -m pip install -r requirements.txt
docker compose up -d          # RabbitMQ (upravljanje: http://localhost:15672, guest / guest)
py zazeni.py                  # vsi procesi; odpre http://127.0.0.1:8000
py zazeni.py --omrezje        # enako, dostopno tudi za mobilno aplikacijo v istem omrežju Wi-Fi
```

`zazeni.py` zažene sedem procesov (storitev gRPC MBajk, računski proces na poimenovani cevi, storitev parkirnih sej,
dva primerka obračuna, potisna obvestila, spletno aplikacijo), izpis vsakega označi z imenom in jih ob Ctrl+C ustavi.

Za peš pot in pomočnika kopiraj `naloga6/.env.example` v `naloga6/.env` in vpiši ključa (OpenRouteService in Groq).
Brez njiju aplikacija deluje, le da je čas hoje ocenjen in pomočnik ni na voljo.

## Tehnologije z vaj v končni aplikaciji

| Vaja | Tehnologija | Kje v končni aplikaciji |
|---|---|---|
| 1 | XML in JSON | javni API `/parking` vrne JSON ali XML; shema XSD, pretvorba XSLT za potrdilo o parkiranju |
| 2 | razčlenjevanje spletnih strani | cenik, ograjena parkirišča, bela cona in Pohorje z marprom.si |
| 3 | odprti podatki, PC-Axis | motorizacija, izbira prevoza in kraj parkiranja iz SiStat (OPSI) |
| 4 | LLM kot storitev | pomočnik: vnos v naravnem jeziku → JSON → načrt, razlaga izbire |
| 5 | gRPC | lastna storitev MBajk nad GBFS; seznam postaj in tok sprememb (pretakanje) |
| 6 | končna aplikacija | FastAPI, SQLite, zemljevid, CRUD, ažurnost virov |
| 7 | poimenovane cevi | računski proces, ki izračuna načrt parkiranja |
| 8 | dogodkovno vodilo (RabbitMQ) | seje parkiranja, obračun (dva primerka, DLQ), sprotna obvestila v brskalnik |
| dodatno | Flutter, Firebase | mobilna aplikacija; prijava z Googlom (JWT), potisna obvestila (FCM) ob dogodku z vodila |
| obrazec | REST storitve | Nominatim, Overpass, Open-Meteo, OpenRouteService |

Zavihek **Sistem** v aplikaciji v živo pokaže, katera komponenta teče in ali deluje.

## Predlog predstavitve

1. `py zazeni.py`, zavihek **Sistem**: vse komponente so zelene, storitve pošiljajo srčne utripe.
2. **Načrt** za Glavni trg: računski proces (PID) prek cevi, pot ORS na zemljevidu, povezavi na JSON in XML.
3. **Pomočnik**: »jutri ob 9h grem v službo za 3 ure, imam električni avto«.
4. **Parkiram tukaj** → **Končaj** → obračun se pokaže sam; **Potrdilo** (XSLT) in **XML** (po shemi).
5. Odprti dve okni: parkiranje v enem se takoj pokaže v drugem (RabbitMQ → SSE).
6. Ustavi računski proces ali storitev obračuna: aplikacija dela naprej, nalog ne izgubi (obdelajo se ob ponovnem zagonu).
7. http://localhost:15672: izmenjave, vrste, vezave in vrsta napak.

## Testi

```
cd naloga6
py -m unittest discover -s tests
```
