# Naloga 7: Poimenovane cevi (Named Pipes)

Spletna aplikacija za izbiro parkirišča v Mariboru se za izračun obrne na **ločen strežniški proces**, s katerim
komunicira prek **poimenovane cevi**. Strežnik za izbran cilj in termin razvrsti ograjena parkirišča Marproma
(cena po ceniku, plačljive ure, čas hoje, polnilnice za električne avtomobile) in vrne še ceno za 1–8 ur parkiranja.

```
brskalnik --HTTP--> app.py (odjemalec cevi) ==== poimenovana cev \\.\pipe\parkirisca-maribor ==== streznik.py
```

## Poimenovana cev

- Na **Windows** je to prava poimenovana cev `\\.\pipe\parkirisca-maribor`, ki jo ustvari `multiprocessing.connection.Listener`
  z `family="AF_PIPE"` (v ozadju `CreateNamedPipe`). Cev je dvosmerna; vsak odjemalec dobi svojo instanco, strežnik pa
  vsako povezavo obdeluje v svoji niti.
- Na Linuxu/macOS takšne cevi ni; ista koda tam uporabi vtičnico Unix (`AF_UNIX`), ki se prav tako pojavi kot datoteka.
- Ob povezavi se obe strani preverita s skupnim ključem (HMAC, `authkey`), zato se tuj proces ne more pogovarjati s strežnikom.

Sporočila so slovarji (`cev.py`):

```
zahtevek: {"id": "z7", "tip": "priporoci", "podatki": {"lat": ..., "lon": ..., "datum": "2026-11-30", "ura": "10:00", ...}}
odgovor:  {"id": "z7", "ok": true, "rezultat": {...}, "trajanje_ms": 0.4}
napaka:   {"id": "z7", "ok": false, "koda": "NEVELJAVEN_ZAHTEVEK", "napaka": "datum mora biti LLLL-MM-DD ..."}
```

Tipi zahtevkov: `ping`, `priporoci` (razvrstitev parkirišč), `cenik_dneva` (cena za 1–8 ur).

## Ko proces ni na voljo

| Primer | Kaj se zgodi |
|---|---|
| strežnik še ni zagnan / se je ustavil | odjemalec poskusi znova z naraščajočim zamikom (0,3 s, 0,6 s ...); če ne uspe, aplikacija vrne 503, stran pa iskanje **sama ponovi** z odštevanjem (do 5-krat) |
| strežnik se zažene kasneje ali znova | odjemalec se ob naslednjem zahtevku samodejno poveže na novo |
| strežnik je počasen | časovna omejitev (5 s); povezava se zapre, da zamujeni odgovor ne pride k naslednjemu zahtevku (preverja se tudi `id`) |
| napačen zahtevek | strežnik vrne odgovor z napako, ne pade; stran pokaže sporočilo |

Stanje strežnika (PID, odzivni čas) je ves čas vidno v zgornjem desnem kotu, spodaj pa je dnevnik zadnjih izmenjav prek cevi.

## Zagon

```
py -m pip install -r requirements.txt
py streznik.py        # terminal 1
py app.py             # terminal 2 -> http://127.0.0.1:8000
```

Vrstni red ni pomemben. Preizkus obravnave napak:

- zaženi samo `py app.py`, klikni »Poišči« in nato v drugem terminalu zaženi `py streznik.py`: iskanje se dokonča samo;
- `py streznik.py --zamik-zagona 10`: proces potrebuje 10 s, preden odpre cev;
- `py streznik.py --zamik-odgovora 6`: odgovori so prepočasni, stran javi časovno omejitev;
- med delom ustavi strežnik (Ctrl+C) in ga zaženi znova.

Konzolni odjemalec: `py odjemalec.py`.

## Datoteke

| Datoteka | Naloga |
|---|---|
| `cev.py` | ime cevi, ključ, oblika sporočil |
| `streznik.py` | strežniški proces in obdelava zahtevkov |
| `odjemalec_cevi.py` | odjemalec: ponovni poskusi, časovna omejitev, ponovna povezava |
| `app.py` | spletna aplikacija (FastAPI), ki uporablja odjemalca |
| `podatki.py`, `data/cenik.json` | parkirišča in cene (cenik Marproma iz Naloge 2) |
| `static/` | spletna stran |

## Testi

```
py -m unittest discover -s tests
```

Testi zaženejo strežnik v ločeni niti na naključno poimenovani cevi in preverijo: pravilne odgovore, več odjemalcev
hkrati, zavrnitev tujega ključa, poznejši zagon strežnika, ponovni zagon, časovno omejitev in odziv aplikacije (503 → 200).

Koordinate parkirišč so iz OpenStreetMap in približne; zasedenosti parkirišč Marprom ne objavlja.
