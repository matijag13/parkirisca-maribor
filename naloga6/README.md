# Končna aplikacija: Parkiranje Maribor

Spletna aplikacija za iskanje parkirnih prostorov in načrtovanje poti v Mariboru. Za izbran cilj in termin predlaga,
kje parkirati (tudi »parkiraj dlje in nadaljuj z MBajkom«), spremlja parkiranje do obračuna in izda potrdilo.
Združuje vse tehnologije z vaj: spletno strganje, PC-Axis, REST, gRPC, LLM, poimenovane cevi, RabbitMQ ter XML
(XSD, XSLT, XPath).

Celoten sistem se zažene iz korena repozitorija (glej [README v korenu](../README.md)):

```
docker compose up -d
py zazeni.py
```

## Arhitektura

```
                      ┌─────────────── zunanji viri ───────────────────────────────────────────┐
                      │ marprom.si (strganje) · SiStat (PC-Axis) · Open-Meteo, Overpass,      │
                      │ Nominatim, OpenRouteService (REST) · Groq (LLM) · GBFS MBajk           │
                      └───────────────┬────────────────────────────────────────┬───────────────┘
                                      │                                        │ REST (GBFS)
 brskalnik ──HTTP/JSON, SSE──► app.py (FastAPI, SQLite) ◄──── gRPC ────── mbajk_streznik.py
                                │   │   │                    (tudi tok TokSprememb)
              poimenovana cev ──┘   │   └── AMQP (RabbitMQ) ──► storitev_seje.py ──► obracun.py ×2
                                    ▼                                ▲   (direct, prefetch 1, DLQ)
                          racunski_streznik.py                       └── seja.obracunana (topic)
```

| Komponenta | Proces | Tehnologija |
|---|---|---|
| spletna aplikacija, javni API `/parking` | `app.py` | FastAPI, REST/JSON, SSE, SQLite |
| storitev MBajk | `mbajk_streznik.py` | gRPC (4 RPC, en s pretakanjem) nad javnim virom GBFS |
| računski proces | `racunski_streznik.py` | poimenovana cev (`\\.\pipe\parkiranje-maribor-racun`) |
| storitev parkirnih sej | `storitev_seje.py` | RabbitMQ (topic, fanout) |
| obračun parkiranja | `obracun.py` (2 primerka) | RabbitMQ (delovna vrsta, prefetch 1, vrsta napak) |
| potisna obvestila | `obvestila.py` | RabbitMQ (topic), Firebase Cloud Messaging |

## Zunanji viri

| Vir | Tehnologija | Kaj | Osvežitev |
|---|---|---|---|
| [Marprom](https://www.marprom.si/ograjena-parkirisca/) | **spletno strganje** (BeautifulSoup, razčlenjevalnik iz Naloge 2) | ograjena parkirišča, cene, ulice bele cone, parkirišča pod Pohorjem, čas plačljivosti | 1× na dan |
| [SURS, SiStat](https://pxweb.stat.si) (OPSI) | **PC-Axis** (lasten razčlenjevalnik iz Naloge 3) | motorizacija, izbira prevoza v MO Maribor, kraj parkiranja vozačev | 1× na teden |
| [Open-Meteo](https://open-meteo.com) | **REST** (JSON) | vremenska napoved po urah | 30 min |
| [OpenStreetMap, Overpass API](https://overpass-api.de) | **REST** (Overpass QL) | ostala javna parkirišča in **javne polnilnice** za električna vozila | 1× na teden |
| [MBajk, GBFS](https://api.cyclocity.fr/contracts/maribor/gbfs/v2/gbfs.json) | **gRPC**: lastna storitev nad GBFS; seznam postaj + **tok sprememb** (pretakanje) | postaje, prosta kolesa in stojala | 2 min + sproti |
| [OpenRouteService](https://openrouteservice.org) | **REST** (GeoJSON), Matrix in Directions API | peš razdalja in čas od parkirišč do cilja, pot na zemljevidu | ob načrtu (shranjeno v bazi) |
| [Nominatim](https://nominatim.org) | **REST** (JSON) | naslov → koordinate | ob iskanju |
| [Groq](https://console.groq.com) (Llama) | **LLM** prek REST, odgovor JSON + Pydantic | razumevanje vnosa v naravnem jeziku, razlaga izbire | ob vprašanju |

Vsak vir ima interval; nit v ozadju vsakih 30 s osveži zastarele vire, po napaki poskusi znova čez 2 minuti, prej
shranjeni podatki pa ostanejo v uporabi. O vsaki osvežitvi aplikacija objavi dogodek `vir.osvezen.<vir>` na vodilo,
zato se prikaz na vseh odprtih straneh posodobi sam.

## Kaj lahko uporabnik naredi

- **Načrt:** poišče naslov (ali klikne na zemljevid), izbere datum, uro, trajanje, največ hoje in ali ima električni avto.
  Aplikacija razvrsti možnosti po oceni (cena + vrednost časa poti tja in nazaj, bonus za polnilnico na parkirišču ali
  javno polnilnico do 150 m stran). Čas hoje je iz OpenRouteService (oznaka »pot ORS«), sicer ocena iz zračne razdalje.
  Kjer je parkirišče daleč, preveri pot z MBajkom; ob napovedanem dežju je kolo slabše ocenjeno. Izbrana možnost se
  nariše na zemljevidu po dejanski peš poti. Isti načrt je na voljo kot JSON ali XML prek javnega API.
- **Pomočnik:** napiše npr. »jutri ob 9h grem v službo za 3 ure, imam električni avto«. Model vrne parametre kot JSON
  (preveri jih Pydantic), aplikacija najde cilj (shranjeni cilj ali Nominatim) in izračuna načrt, model pa izbere do
  3 možnosti in razloži izbiro. Model sme izbrati le parkirišča z izračunanega seznama; drugačne izbire se zavržejo,
  cene in časi pa so vedno iz izračuna.
- **Parkiram:** začne parkiranje (registrska številka, parkirišče) in ga konča. Dogodka gresta prek vodila do storitve
  sej, ta pošlje nalogo v vrsto za obračun, obračun izračuna ceno, rezultat se pokaže sam. Za vsako obračunano
  parkiranje je **potrdilo** (XML po shemi, pretvorjen z XSLT v natisljivo stran). Vidi se, koliko uporabnikov
  aplikacije trenutno parkira na posameznem parkirišču.
- **Mesta:** lastna parkirišča (dodajanje s klikom na zemljevid, urejanje, brisanje), opombe k parkiriščem Marproma,
  shranjeni cilji, filtriranje in iskanje.
- **Podatki:** vreme za 12 ur, grafi SURS, zgodovina koles na postaji (klik na postajo), stanje virov z ročno osvežitvijo.
- **Sistem:** stanje vseh komponent (viri, tok gRPC, računski proces, vodilo s srčnimi utripi storitev, LLM, ORS, XML)
  in sporočila, ki tečejo po vodilu.

## Javni API (iz obrazca projekta)

```
GET /parking?destination=Glavni trg 1&radius=800&arrival=2026-12-15T10:00&duration=2&ev=false
GET /parking?lat=46.5575&lon=15.6453&radius=800                         (namesto naslova)
GET /parking?destination=Glavni trg 1&format=xml                        (ali glava Accept: application/xml)
```

Odgovor je razvrščen seznam parkirišč z imenom, koordinatami, peš razdaljo in časom, ceno, vremenom ob prihodu,
skupno oceno ter oznakama, ali sta hoja in cena ocena. Dokumentacija vseh končnih točk: http://127.0.0.1:8000/docs.

## XML

- `sheme/parkiranje.xsd`: shema za `<priporocila>` (odgovor `/parking` v XML) in `<potrdilo>` (potrdilo o parkiranju),
  z imenskim prostorom `urn:tids:parkiranje-maribor`, lastnimi enostavnimi tipi (`Znesek`, `Registrska`, koordinate
  Maribora, `Nacin` kot naštevni tip), `simpleContent` z atributi in obveznimi/neobveznimi elementi.
- Vsak dokument se pred vrnitvijo preveri s shemo (lxml); neveljavnega aplikacija ne vrne.
- `sheme/potrdilo.xsl`: XSLT 1.0, ki potrdilo pretvori v HTML (XPath: `p:obracun/@znesek`, `format-number`, `floor`, `mod`).

## Poimenovana cev

Načrt izračuna ločen **računski proces**. Aplikacija zbere podatke (parkirišča, postaje, vreme, poti ORS, polnilnice)
in jih pošlje po cevi; proces jih razvrsti in vrne možnosti. Obravnava napak je iz Naloge 7: ponovni poskus z
zamikom, časovna omejitev, preverjanje `id` odgovora, skupni ključ (HMAC). Če proces ne teče, aplikacija izračuna
sama in to na strani jasno označi (»Izračunano v aplikaciji: računski proces ni na voljo«).

## Dogodkovno vodilo (RabbitMQ)

| Izmenjava / vrsta | Tip | Kdo objavi | Kdo prejme |
|---|---|---|---|
| `parkiranje.dogodki` | topic | aplikacija: `seja.zacetek`, `seja.konec`, `vir.osvezen.<vir>`, `mbajk.sprememba`; obračun: `seja.obracunana` | vrsta `parkiranje.seje` (`seja.*`), začasne vrste aplikacij (`vir.#`, `mbajk.#`) |
| `parkiranje.obracun` | vrsta (privzeta izmenjava, direct) | storitev sej ob koncu parkiranja | `obracun.py` ×2, `prefetch=1` |
| `parkiranje.obvestila` | fanout | storitev sej (seje, zasedenost), storitve (srčni utrip) | začasna vrsta vsake aplikacije → brskalnik (SSE) |
| `parkiranje.napake` → `parkiranje.obracun.napake` | direct, dead-letter | RabbitMQ, ko obračun sporočilo zavrne | pregled v upravljanju RabbitMQ |

Zanesljivost: trajne vrste in sporočila, potrditev šele po obdelavi, ponovna dostava ne podvoji učinka (ID-ji
obdelanih sporočil), vrstni red zagona ni pomemben (vsak proces ustvari topologijo), samodejna ponovna povezava.
Brez RabbitMQ aplikacija dela naprej; parkiranje vrne 503, obvestila o virih pa gredo neposredno brskalniku.

## Uporabniki in zaščita

Zahtevek mobilne aplikacije pove, čigav je: s Firebase ID tokenom (`uporabniki.py` preveri podpis, projekt in veljavnost)
ali z naključnim ID-jem naprave, ki se shrani kot zgoščena vrednost. Uporabnik vidi samo svoje seje; za tujo sejo dobi 404.
Skupni kanal SSE o teh sejah ne razkrije registrske številke. Seje spletne strani so skupne, kot prej.

Na javnem strežniku `UREDI_GESLO` zaščiti spreminjanje parkirišč in ciljev; iskanje naslova in pomočnik imata omejitev
klicev na minuto.

## Nastavitve (`.env`)

Kopiraj `.env.example` v `.env` (je v `.gitignore`):

| Ključ | Za kaj | Brez njega |
|---|---|---|
| `ORS_API_KEY` | peš pot (OpenRouteService, brezplačen ključ) | čas hoje je ocena iz zračne razdalje |
| `GROQ_API_KEY` | pomočnik (če ga ni tukaj, se vzame iz `naloga4/.env`) | zavihek Pomočnik javi, da ni nastavljen |
| `FIREBASE_PROJEKT` | preverjanje prijave iz mobilne aplikacije | prijava z Googlom je zavrnjena, seje naprave delujejo |
| `FIREBASE_KLJUC` | potisna obvestila (datoteka storitvenega računa) | obvestil ni |
| `UREDI_GESLO` | geslo za urejanje na javnem strežniku | urejanje brez gesla |

## Zagon posameznih delov

```
py -m pip install -r requirements.txt
py mbajk_streznik.py          # gRPC MBajk (localhost:50052)
py racunski_streznik.py       # računski proces na poimenovani cevi
py storitev_seje.py           # potrebuje RabbitMQ
py obracun.py --ime A         # potrebuje RabbitMQ; lahko več primerkov
py obvestila.py               # potisna obvestila na telefon (Firebase)
py app.py                     # http://127.0.0.1:8000
```

## Zgradba

| Datoteka | Naloga |
|---|---|
| `app.py` | FastAPI: končne točke, javni API, izračun prek cevi, seje, pomočnik, SSE, stanje sistema |
| `baza.py` | SQLite shema in poizvedbe |
| `viri.py`, `osvezevanje.py` | osvežitev zunanjih virov in ažurnost |
| `nacrt.py` | izračun možnosti parkiranja in poti z MBajkom |
| `pot.py` | OpenRouteService (matrika časov hoje, pot za zemljevid) |
| `mbajk_streznik.py`, `proto/mbajk.proto`, `poslusalec_mbajk.py` | gRPC storitev in poslušalec toka sprememb |
| `racunski_streznik.py`, `cev.py`, `odjemalec_cevi.py` | računski proces in odjemalec poimenovane cevi |
| `vodilo.py`, `storitev_seje.py`, `obracun.py` | dogodkovno vodilo, storitev sej, obračun |
| `uporabniki.py`, `obvestila.py` | prijava iz mobilne aplikacije (Firebase ID token), potisna obvestila (FCM) |
| `prazniki.py` | dela prosti dnevi; takrat veljajo pravila za nedeljo |
| `prevodi.py` | angleška besedila za mobilno aplikacijo |
| `llm.py`, `asistent.py` | klic Groq in pomočnik |
| `xml_izvoz.py`, `sheme/` | izvoz XML, shema XSD, pretvorba XSLT |
| `marprom_parser.py`, `marprom_cone.py`, `pcaxis.py` | razčlenjevalnika iz Naloge 2 in 3 |
| `static/` | vmesnik (Leaflet in Chart.js sta shranjena lokalno) |

Tabele v bazi: `vir`, `parkirisce`, `cena_cone`, `nastavitev`, `mbajk_postaja`, `mbajk_zgodovina`, `vreme`, `surs`,
`geokodirano`, `pes_pot`, `polnilnica`, `seja`, `telefon`, `cilj`. Manjkajoči stolpci v starejši bazi se dodajo sami.

## Testi

```
py -m unittest discover -s tests
```

Testi ne potrebujejo interneta: uporabljajo shranjene strani Marproma, PX datoteke, lažen vir GBFS za pravo gRPC
storitev, lažna ORS in LLM. Preverijo vse vire, osveževanje, načrt, vse končne točke, javni API v JSON in XML
(validacija s shemo), XSLT, računski proces prek prave cevi (tudi izpad), pomočnika (tudi izmišljeno parkirišče in
neveljaven JSON) in tok gRPC. Če teče RabbitMQ, preverijo še celotno pot seje prek vodila, porazdelitev dela med dva
primerka obračuna, vrsto napak in srčne utripe storitev.

## Omejitve

- Zasedenosti parkirišč Marprom ne objavlja; aplikacija pokaže le, koliko njenih uporabnikov parkira na parkirišču.
- Koordinate parkirišč so iz OpenStreetMap (približne); pri beli coni je točka sredina ulice.
  Sobotna plačljivost bele cone velja po Marpromu le v nekaterih občinskih conah; aplikacija jo upošteva za vse kode (razen 316).
- Brez ključa ORS je čas hoje ocenjen iz zračne razdalje (×1,3); praznikov aplikacija ne pozna.
- Obračun uporablja cenik in čas plačljivosti; ni uradni račun upravljavca.
