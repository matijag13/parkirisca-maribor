# Naloga 6: Pomoč pri iskanju parkirnih prostorov in načrtovanju poti (Maribor)

Spletna aplikacija z zaledjem (Python, FastAPI), podatkovno bazo (SQLite) in interaktivnim vmesnikom (zemljevid
Leaflet, Chart.js). Za izbran cilj in termin predlaga, kje parkirati, tudi z možnostjo »parkiraj dlje in nadaljuj z
MBajkom«. Podatke pridobiva iz petih zunanjih virov s štirimi različnimi tehnologijami.

## Zunanji viri

| Vir | Tehnologija | Kaj | Osvežitev |
|---|---|---|---|
| [Marprom](https://www.marprom.si/ograjena-parkirisca/) | **spletno strganje** (BeautifulSoup, razčlenjevalnik iz Naloge 2) | ograjena parkirišča, cene, ulice bele cone po območnih kodah (lokacija ulice prek Nominatim, shranjena v bazi), parkirišča pod Pohorjem, čas plačljivosti | 1× na dan |
| [SURS, SiStat](https://pxweb.stat.si) (OPSI) | **PC-Axis** (lasten razčlenjevalnik iz Naloge 3) | motorizacija, izbira prevoza v MO Maribor, kraj parkiranja vozačev | 1× na teden |
| [Open-Meteo](https://open-meteo.com) | **REST** (JSON) | vremenska napoved po urah | 30 min |
| [OpenStreetMap, Overpass API](https://overpass-api.de) | **REST** (Overpass QL) | ostala javna parkirišča v MO Maribor (oznaka P+R, kjer je v OSM vpisana) | 1× na teden |
| [MBajk, GBFS](https://api.cyclocity.fr/contracts/maribor/gbfs/v2/gbfs.json) (JCDecaux) | **gRPC**: lastna storitev `mbajk_streznik.py` bere javni vir GBFS, aplikacija pa jo kliče prek gRPC | postaje, prosta kolesa in stojala | 2 min |

Parkirišča iz OpenStreetMap, ki ležijo na mestu parkirišč Marproma, se izpustijo (podatki Marproma so natančnejši). Cena je znana le, če je parkirišče v OSM označeno kot brezplačno; sicer načrt uporabi ceno ograjenih parkirišč Marproma kot oceno in to označi (»≈«).

Dodatno: iskanje naslova z Nominatim (OpenStreetMap, REST) in zemljevid OpenStreetMap.

**Ažurnost:** vsak vir ima interval; nit v ozadju vsakih 30 s preveri, kateri viri so zastareli, in jih osveži, prav
tako ob vsakem odprtju strani. Po napaki se vir poskusi znova čez 2 minuti, prej shranjeni podatki pa ostanejo v
uporabi. Stanje virov (zelena/rdeča pika, čas osvežitve, napaka) je vidno na vrhu strani in v zavihku Podatki, kjer
lahko vir osvežiš tudi ročno. Stran preverja stanje virov vsakih 15 s in ob novih podatkih sama osveži prikaz.

## Kaj lahko uporabnik naredi

- **Načrt:** poišče naslov (ali klikne na zemljevid), izbere datum, uro, trajanje, največ hoje in ali ima električni avto.
  Aplikacija razvrsti možnosti po oceni (cena + vrednost časa poti tja in nazaj, bonus za polnilnico). Kjer je
  parkirišče daleč od cilja, preveri pot z MBajkom (postaja s prostimi kolesi ob parkirišču, postaja s prostim
  stojalom ob cilju); ob napovedanem dežju je kolo slabše ocenjeno. Izbrana možnost se nariše na zemljevidu.
- **Lastna parkirišča (dodajanje, urejanje, brisanje):** s klikom na zemljevid doda parkirišče, ki ga pozna (npr.
  brezplačno), s ceno, številom mest in opombo; aplikacija ga upošteva v načrtu. Parkiriščem Marproma lahko doda opombo.
- **Shranjeni cilji (dodajanje, urejanje, brisanje):** npr. »Služba«, »Faks«.
- **Filtriranje in iskanje:** parkirišča po imenu ali opombi, največji ceni, polnilnicah; postaje MBajk po številu koles.
- **Podatki:** vreme za 12 ur, grafi SURS, zgodovina koles na postaji (klik na postajo).

## Zagon

Zahteva: Python 3.9 ali novejši.

```
py -m pip install -r requirements.txt
py mbajk_streznik.py     # terminal 1: gRPC storitev MBajk (localhost:50052)
py app.py                # terminal 2: aplikacija -> http://127.0.0.1:8000
```

Ob prvem zagonu aplikacija ustvari bazo `data/parkiranje.db` in naloži vse vire (nekaj sekund). Če gRPC storitev ne
teče, je vir MBajk označen z napako, ostalo deluje naprej. gRPC koda (`mbajk_pb2*.py`) se ob prvem zagonu ustvari sama
iz `proto/mbajk.proto`.

## Zgradba

| Datoteka | Naloga |
|---|---|
| `app.py` | FastAPI: končne točke, preverjanje vnosa, zagon osveževanja |
| `baza.py` | SQLite shema in poizvedbe |
| `viri.py` | osvežitev posameznih virov (strganje, PC-Axis, REST, gRPC) |
| `osvezevanje.py` | intervali, zapadli viri, nit v ozadju, beleženje napak |
| `nacrt.py` | izračun možnosti parkiranja in poti z MBajkom |
| `mbajk_streznik.py`, `proto/mbajk.proto` | gRPC storitev nad virom GBFS (4 RPC, eden s pretakanjem) |
| `marprom_parser.py`, `pcaxis.py` | razčlenjevalnika iz Naloge 2 in 3 |
| `static/` | vmesnik (Leaflet in Chart.js sta shranjena lokalno) |

Tabele v bazi (stolpec `parkirisce.cena_znana` se v starejši bazi doda sam): `vir`, `parkirisce`, `cena_cone`, `nastavitev`, `mbajk_postaja`, `mbajk_zgodovina`, `vreme`, `surs`, `cilj`.

## Testi

```
py -m unittest discover -s tests
```

Testi ne potrebujejo interneta: uporabljajo shranjene strani Marproma, PX datoteke in lažen vir GBFS za pravo gRPC
storitev na prostih vratih. Preverijo vse štiri vire, osveževanje in napake, načrt ter vse končne točke.

## Omejitve

- Zasedenosti parkirišč Marprom ne objavlja; aplikacija je ne prikazuje.
- Koordinate parkirišč so iz OpenStreetMap (približne); pri beli coni je točka sredina ulice, ne posamezno parkirno mesto.
  Sobotna plačljivost bele cone velja po Marpromu le v nekaterih občinskih conah, ki se ne ujemajo z območnimi kodami;
  aplikacija jo upošteva za vse kode (razen 316).
- Čas hoje in vožnje je ocenjen iz zračne razdalje (×1,3), praznikov aplikacija ne pozna.
