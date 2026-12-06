# Naloga 8: Dogodkovno vodilo (RabbitMQ)

Spletna aplikacija spremlja zasedenost ograjenih parkirišč Marproma v Mariboru. Komponente med seboj ne kličejo
neposredno, ampak si izmenjujejo **dogodke prek vodila RabbitMQ** (protokol AMQP). Klik na gumb v brskalniku
samo objavi dogodek; spremembe na strani so obvestila storitev, ki jih aplikacija brskalniku sproti posreduje
prek **Server-Sent Events**, zato strani ni treba osveževati.

```
                         topic: parkirisca.dogodki                                direct (privzeta izmenjava)
brskalnik --POST--> app.py ----vozilo.prihod.p2----> [zasedenost] --> zasedenost.py ----> [obracun] --> obracun.py A
    ^                           vozilo.odhod.p1                              |                     \--> obracun.py B
    |                           stanje.zahteva                               |                               |
    +--SSE-- app.py <-- [začasna vrsta] <------ fanout: parkirisca.obvestila <-----------------------------------+
                                                                                       [obracun.napake] (DLQ)
```

## Komponente

| Komponenta | Vloga |
|---|---|
| `app.py` | spletna aplikacija (FastAPI): dejanja uporabnika objavi na vodilo, obvestila pošilja brskalnikom (SSE) |
| `zasedenost.py` | storitev, ki vodi zasedenost: obdela prihode in odhode, objavi stanje, opozorila in zavrnitve, ob odhodu pošlje nalogo za obračun |
| `obracun.py` | storitev, ki izračuna ceno parkiranja po ceniku; lahko teče v več primerkih |
| RabbitMQ | posrednik sporočil (vodilo) |

## Izmenjave in vrste

| Izmenjava / vrsta | Tip | Kdo objavi | Kdo prejme |
|---|---|---|---|
| `parkirisca.dogodki` | **topic** | `app.py`: `vozilo.prihod.<parkirišče>`, `vozilo.odhod.<parkirišče>`, `stanje.zahteva` | vrsta `parkirisca.zasedenost` (vezava `vozilo.*.*` in `stanje.zahteva`) |
| `parkirisca.obracun` | vrsta, privzeta izmenjava (**direct**) | `zasedenost.py` ob odhodu | vsi primerki `obracun.py`, `prefetch=1` |
| `parkirisca.obvestila` | **fanout** | `zasedenost.py`, `obracun.py` | vsaka zagnana spletna aplikacija dobi svojo začasno (exclusive) vrsto |
| `parkirisca.napake` → `parkirisca.obracun.napake` | direct, **dead-letter** | RabbitMQ, ko storitev sporočilo zavrne | pregled v spletnem vmesniku RabbitMQ |

Sporočila so JSON:

```
dogodek:    {"id": "9f1c...", "tip": "vozilo.prihod", "cas": "2026-12-07T10:15:02", "vir": "app",
             "podatki": {"parkirisce": "p2", "registrska": "MB AB-123", "cas": "2026-12-07T10:15"}}
obvestilo:  {"id": "...", "tip": "prihod" | "odhod" | "stanje" | "obracun" | "zavrnjeno" | "opozorilo",
             "vir": "zasedenost" | "obracun-A", "na": "<id dogodka>", "podatki": {...}}
```

## Kako so izpolnjene zahteve

| Zahteva | Rešitev |
|---|---|
| RabbitMQ lokalno ali z Dockerjem | `docker-compose.yml` (slika z vmesnikom za upravljanje) ali namestitev RabbitMQ za Windows |
| povezava komponent prek RabbitMQ | aplikacija, storitev zasedenosti in storitev obračuna se pogovarjajo samo prek vodila |
| obveščanje brez osveževanja strani | obvestila iz fanout izmenjave gredo v začasno vrsto aplikacije, od tam po SSE (`/api/dogodki`) v vse odprte zavihke |
| dogodek ob dejanju uporabnika | gumb **Prihod vozila** (dodajanje), izbira parkirišča (izbira možnosti), gumb **Odhod** (brisanje) → sporočilo na vodilo → druga komponenta ga obdela, rezultat se prikaže uporabniku |
| vrste komunikacije | topic (usmerjanje po ključu), direct (delovna vrsta z uravnoteženjem obremenitve), fanout (obvestila vsem), dead-letter (napake) |

## Zanesljivost

- **Trajne izmenjave, vrste in sporočila** (`durable`, `delivery_mode=2`): po ponovnem zagonu RabbitMQ se nič ne izgubi.
- **Potrditev po obdelavi** (ročni `ack`): če se storitev ustavi sredi obdelave, RabbitMQ sporočilo dostavi znova.
- **Ponovna dostava ne podvoji učinka**: zasedenost si zapomni ID-je obdelanih sporočil (tudi v `data/zasedenost.json`) in jih preskoči.
- **Vrstni red zagona ni pomemben**: vsaka komponenta ob povezavi ustvari vse vrste. Če storitev ne teče, dogodki počakajo v vrsti in se obdelajo, ko se zažene.
- **Uravnoteženje obremenitve**: `prefetch=1` pri obračunu; počasnejši primerek dobi manj nalog.
- **Neobdeljiva sporočila** (pokvarjen JSON, manjkajoči podatki) storitev zavrne brez ponovne dostave in gredo v vrsto `parkirisca.obracun.napake`.
- **Izpad RabbitMQ**: storitve in aplikacija se same povežejo znova (naraščajoč zamik). Aplikacija medtem vrne 503, stran pa pokaže, da vodilo ni dosegljivo.
- **Napačen dogodek** (vozilo že parkirano, polno parkirišče, odhod neznanega vozila) storitev zavrne z obvestilom `zavrnjeno`, ki ga vidi uporabnik.

## Zagon

RabbitMQ z Dockerjem:

```
docker compose up -d
```

Spletni vmesnik RabbitMQ: http://localhost:15672 (guest / guest). Tam so vidne izmenjave, vrste, vezave in število sporočil.
Drug strežnik nastaviš s spremenljivko `AMQP_URL` (privzeto `amqp://guest:guest@localhost:5672/%2F`).

Aplikacija:

```
py -m pip install -r requirements.txt
py zazeni.py          # zasedenost + dva primerka obračuna + aplikacija -> http://127.0.0.1:8000
```

ali vsak del v svojem terminalu:

```
py zasedenost.py
py obracun.py --ime A
py obracun.py --ime B --zamik 3     # počasnejši primerek
py app.py
```

Preizkusi:

- odpri stran v dveh zavihkih: prihod, vnesen v enem, se takoj pokaže v obeh;
- prihod nastavi nekaj ur nazaj in klikni **Odhod**: obračun se pokaže v tabeli, z imenom primerka, ki ga je obdelal;
- hitro odpelji več vozil: večino obračunov naredi hitrejši primerek A;
- ustavi `zasedenost.py`, dodaj nekaj prihodov in jo zaženi znova: dogodki iz vrste se obdelajo naknadno;
- ustavi RabbitMQ (`docker compose stop`): stran pokaže, da vodilo ni dosegljivo; po `docker compose start` se vse samo poveže znova.

## Datoteke

| Datoteka | Naloga |
|---|---|
| `vodilo.py` | povezava na RabbitMQ, izmenjave in vrste, objava, poslušanje z ponovno povezavo |
| `zasedenost.py` | storitev zasedenosti |
| `obracun.py` | storitev obračuna |
| `app.py` | spletna aplikacija in tok SSE |
| `zazeni.py` | zagon vseh delov naenkrat |
| `podatki.py`, `data/cenik.json` | parkirišča in cenik Marproma (iz Naloge 2) |
| `static/` | spletna stran |
| `docker-compose.yml` | RabbitMQ v Dockerju |

## Testi

```
py -m unittest discover -s tests
```

Testi logike storitev tečejo brez RabbitMQ. Če RabbitMQ teče, testi z ločenimi (testnimi) vrstami preverijo še
celoten tok prek vodila, tok SSE, porazdelitev dela med dva primerka obračuna, vrsto napak, odziv 503 brez vodila in
obdelavo dogodkov, ki so čakali v vrsti, dokler se storitev ni zagnala.

Cena: zaračuna se vsaka začeta plačljiva ura (delavnik 6–22, sobota 8–13, nedelja brezplačno); praznikov ne upoštevamo.
