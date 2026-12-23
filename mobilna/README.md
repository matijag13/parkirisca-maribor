# Mobilna aplikacija Parkiranje Maribor

Aplikacija za Android (Flutter), ki uporablja isti strežnik kot spletna stran (`naloga6`). Vsa logika in podatki so na
strežniku; telefon doda lokacijo, navigacijo, prijavo z Googlom in potisna obvestila.

| Zaslon | Kaj naredi | API |
|---|---|---|
| Načrt | cilj po naslovu ali z dolgim pritiskom na zemljevid, razvrščena parkirišča, peš pot, navigacija | `/api/naslov`, `/api/nacrt`, `/api/pot` |
| Parkiram | začetek in konec, čas in cena v živo, pot do plačila, obračun, zgodovina | `/api/seje`, `/api/dogodki` (SSE) |
| Pomočnik | vprašanje v naravnem jeziku | `/api/asistent` |
| Mesta | seznam in filtri, koliko uporabnikov aplikacije parkira | `/api/parkirisca`, `/api/zasedenost` |

## Plačilo parkirnine

Aplikacija denarja ne obdeluje. EasyPark ponuja API samo pogodbenim partnerjem, zato zavihek Parkiram pripravi podatke
in odpre uradno pot do plačila:

- **EasyPark:** odpre aplikacijo (ali njeno stran v Trgovini Play), območna koda bele cone je že kopirana,
- **SMS:** pripravi sporočilo po navodilih Marproma, npr. `312 MBAB123 #2` na 031 20 90 20; pošlje ga uporabnik sam,
- izven časa plačljivosti pove, da ni treba plačati oziroma od kdaj je treba.

Kode 311–318 so del podatkov z Marpromove strani (`naloga6/marprom_cone.py`).

## Jezik

Slovenščina in angleščina (Nastavitve → Jezik; privzeto po jeziku telefona). Besedila aplikacije so v `lib/jezik.dart`
prek `tr(sl, en)`, odgovore strežnika prevede `naloga6/prevodi.py` glede na glavo `Accept-Language`.

## Preizkus z računalnikom kot strežnikom

1. V korenu repozitorija: `docker compose up -d` in `py zazeni.py --omrezje`. Izpiše se naslov, npr. `http://192.168.1.20:8000`.
   Ob prvem zagonu Windows vpraša za požarni zid: dovoli dostop v zasebnem omrežju.
2. Telefon naj bo v istem omrežju Wi-Fi. V aplikaciji odpri **Nastavitve → Strežnik**, vpiši naslov in pritisni **Poveži**.

## Gradnja

```
flutter pub get
flutter test
flutter build apk --release --split-per-abi
flutter build apk --release --dart-define=STREZNIK=https://moja-domena.si   # vgrajen naslov strežnika
```

Dve datoteki nista v gitu; brez njiju se aplikacija vseeno zgradi, le brez Firebase oziroma z razvojnim podpisom:

- `android/app/google-services.json`: nastavitve projekta Firebase (Project settings → Your apps),
- `android/key.properties` in `android/parkiranje.keystore`: ključ za podpis. Shrani si varnostno kopijo: z drugim
  ključem telefon posodobitve ne sprejme, prijava z Googlom pa ne deluje, dokler v Firebase ne dodaš novega odtisa SHA-1.

## Firebase

- **Authentication (Google):** aplikacija dobi ID token (JWT) in ga pošlje v glavi `Authorization`. Strežnik preveri podpis,
  projekt in veljavnost (`naloga6/uporabniki.py`). Brez prijave seje pripadajo naključnemu ID-ju naprave.
- **Cloud Messaging:** telefon strežniku pošlje svoj Firebase Installation ID. Ob dogodku `seja.obracunana` na vodilu
  RabbitMQ storitev `naloga6/obvestila.py` pošlje obvestilo lastniku seje, tudi če je aplikacija zaprta.

```
telefon ──konec──► app.py ──► RabbitMQ ──► storitev_seje.py ──► obracun.py ──seja.obracunana──┬─► storitev_seje.py ─► SSE
                                                                                              └─► obvestila.py ─► FCM ─► telefon
```
