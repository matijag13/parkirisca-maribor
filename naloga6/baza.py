"""SQLite baza: shema in vse poizvedbe na enem mestu."""

import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional

SHEMA = """
CREATE TABLE IF NOT EXISTS vir (
    ime TEXT PRIMARY KEY, tehnologija TEXT NOT NULL, opis TEXT, interval_s INTEGER NOT NULL,
    zadnja_osvezitev TEXT, uspesna_osvezitev TEXT, stanje TEXT DEFAULT 'še ni osveženo', napaka TEXT, zapisov INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS parkirisce (
    id TEXT PRIMARY KEY, ime TEXT NOT NULL, tip TEXT NOT NULL, lat REAL NOT NULL, lon REAL NOT NULL,
    mest INTEGER, mest_ev INTEGER DEFAULT 0, cena_na_uro REAL NOT NULL DEFAULT 0,
    vir TEXT NOT NULL, opomba TEXT DEFAULT '', posodobljeno TEXT, cena_znana INTEGER DEFAULT 1, placljivost TEXT
);
CREATE TABLE IF NOT EXISTS cena_cone (koda TEXT PRIMARY KEY, cena_na_uro REAL, avtodomi INTEGER, max_na_dan REAL);
CREATE TABLE IF NOT EXISTS nastavitev (kljuc TEXT PRIMARY KEY, vrednost TEXT);
CREATE TABLE IF NOT EXISTS mbajk_postaja (
    id TEXT PRIMARY KEY, ime TEXT, naslov TEXT, lat REAL, lon REAL, kapaciteta INTEGER,
    kolesa INTEGER, prosta_mesta INTEGER, deluje INTEGER, posodobljeno TEXT
);
CREATE TABLE IF NOT EXISTS mbajk_zgodovina (cas TEXT, postaja_id TEXT, kolesa INTEGER, PRIMARY KEY (cas, postaja_id));
CREATE TABLE IF NOT EXISTS vreme (cas TEXT PRIMARY KEY, temperatura REAL, verjetnost_padavin INTEGER, padavine REAL, koda INTEGER);
CREATE TABLE IF NOT EXISTS surs (tabela TEXT, kazalnik TEXT, obmocje TEXT, leto TEXT, vrednost REAL, PRIMARY KEY (tabela, kazalnik, obmocje, leto));
CREATE TABLE IF NOT EXISTS geokodirano (naslov TEXT PRIMARY KEY, lat REAL, lon REAL, najdeno INTEGER, cas TEXT);
CREATE TABLE IF NOT EXISTS pes_pot (od TEXT, do TEXT, razdalja_m REAL, trajanje_s REAL, cas TEXT, PRIMARY KEY (od, do));
CREATE TABLE IF NOT EXISTS polnilnica (
    id TEXT PRIMARY KEY, ime TEXT, lat REAL NOT NULL, lon REAL NOT NULL, operater TEXT, prikljuckov INTEGER,
    placljivo TEXT, posodobljeno TEXT
);
CREATE TABLE IF NOT EXISTS seja (
    id TEXT PRIMARY KEY, parkirisce_id TEXT NOT NULL, parkirisce TEXT NOT NULL, registrska TEXT NOT NULL,
    zacetek TEXT NOT NULL, konec TEXT, stanje TEXT NOT NULL DEFAULT 'aktivna', cena_eur REAL, placljivih_ur REAL,
    cena_na_uro REAL, placljivost TEXT, trajanje_min INTEGER, obracunal TEXT, posodobljeno TEXT, lastnik TEXT,
    cena_znana INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS telefon (fid TEXT PRIMARY KEY, lastnik TEXT NOT NULL, posodobljeno TEXT, jezik TEXT NOT NULL DEFAULT 'sl');
CREATE TABLE IF NOT EXISTS cilj (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ime TEXT NOT NULL, naslov TEXT, lat REAL NOT NULL, lon REAL NOT NULL,
    opomba TEXT DEFAULT '', ustvarjen TEXT
);
"""


def zdaj() -> str:
    return datetime.now().isoformat(timespec="seconds")


class Baza:
    def __init__(self, pot: Path):
        self.pot = str(pot)
        self._kljuc = threading.Lock()      # pisanje iz niti za osveževanje in iz zahtevkov
        with self.povezava() as c:
            c.executescript(SHEMA)
            # baze, ustvarjene pred dodajanjem vira OSM, nimajo stolpca cena_znana
            stolpci = {r["name"] for r in c.execute("PRAGMA table_info(parkirisce)")}
            if "cena_znana" not in stolpci:
                c.execute("ALTER TABLE parkirisce ADD COLUMN cena_znana INTEGER DEFAULT 1")
            if "placljivost" not in stolpci:      # čas plačljivosti posameznega parkirišča (JSON); prazno = splošni
                c.execute("ALTER TABLE parkirisce ADD COLUMN placljivost TEXT")
            if "jezik" not in {r["name"] for r in c.execute("PRAGMA table_info(telefon)")}:
                c.execute("ALTER TABLE telefon ADD COLUMN jezik TEXT NOT NULL DEFAULT 'sl'")
            if "cena_znana" not in {r["name"] for r in c.execute("PRAGMA table_info(seja)")}:
                c.execute("ALTER TABLE seja ADD COLUMN cena_znana INTEGER NOT NULL DEFAULT 1")
            if "lastnik" not in {r["name"] for r in c.execute("PRAGMA table_info(seja)")}:   # prazno = spletna stran
                c.execute("ALTER TABLE seja ADD COLUMN lastnik TEXT")

    @contextmanager
    def povezava(self):
        c = sqlite3.connect(self.pot, timeout=10)
        c.row_factory = sqlite3.Row
        c.execute("PRAGMA foreign_keys = ON")
        try:
            yield c
            c.commit()
        finally:
            c.close()

    def vrstice(self, sql: str, parametri: Iterable = ()) -> List[Dict]:
        with self.povezava() as c:
            return [dict(r) for r in c.execute(sql, tuple(parametri))]

    def izvedi(self, sql: str, parametri: Iterable = ()) -> int:
        with self._kljuc, self.povezava() as c:
            cur = c.execute(sql, tuple(parametri))
            return cur.lastrowid if sql.lstrip().upper().startswith("INSERT") else cur.rowcount

    # ---- viri ------------------------------------------------------------
    def registriraj_vir(self, ime: str, tehnologija: str, opis: str, interval_s: int) -> None:
        self.izvedi("INSERT INTO vir (ime, tehnologija, opis, interval_s) VALUES (?,?,?,?) "
                    "ON CONFLICT(ime) DO UPDATE SET tehnologija=excluded.tehnologija, opis=excluded.opis, interval_s=excluded.interval_s",
                    (ime, tehnologija, opis, interval_s))

    def zabelezi_vir(self, ime: str, napaka: Optional[str], zapisov: Optional[int] = None) -> None:
        if napaka:
            self.izvedi("UPDATE vir SET zadnja_osvezitev=?, stanje='napaka', napaka=? WHERE ime=?", (zdaj(), napaka[:500], ime))
        else:
            self.izvedi("UPDATE vir SET zadnja_osvezitev=?, uspesna_osvezitev=?, stanje='ok', napaka=NULL, zapisov=? WHERE ime=?",
                        (zdaj(), zdaj(), zapisov or 0, ime))

    def viri(self) -> List[Dict]:
        return self.vrstice("SELECT * FROM vir ORDER BY rowid")

    # ---- nastavitve (npr. čas plačljivosti iz cenika) ------------------------
    def nastavi(self, kljuc: str, vrednost) -> None:
        self.izvedi("INSERT INTO nastavitev VALUES (?,?) ON CONFLICT(kljuc) DO UPDATE SET vrednost=excluded.vrednost",
                    (kljuc, json.dumps(vrednost, ensure_ascii=False)))

    def nastavitev(self, kljuc: str, privzeto=None):
        r = self.vrstice("SELECT vrednost FROM nastavitev WHERE kljuc=?", (kljuc,))
        return json.loads(r[0]["vrednost"]) if r else privzeto

    # ---- zamenjava podatkov enega vira v eni transakciji --------------------
    def zamenjaj(self, tabela: str, stolpci: List[str], vrstice: List[tuple], pogoj: str = "", parametri: tuple = ()) -> None:
        """Izbriše stare zapise (po pogoju) in vstavi nove; ob napaki ostanejo stari podatki (transakcija)."""
        znaki = ",".join("?" * len(stolpci))
        with self._kljuc, self.povezava() as c:
            c.execute(f"DELETE FROM {tabela} {('WHERE ' + pogoj) if pogoj else ''}", parametri)
            c.executemany(f"INSERT OR REPLACE INTO {tabela} ({','.join(stolpci)}) VALUES ({znaki})", vrstice)
