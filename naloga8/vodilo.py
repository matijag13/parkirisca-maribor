"""Skupni del vseh komponent: povezava na RabbitMQ, izmenjave, vrste in oblika sporočil.

Topologija (AMQP):

    app.py --(topic) parkirisca.dogodki --[vozilo.*.*, stanje.zahteva]--> vrsta "zasedenost" --> zasedenost.py
    zasedenost.py --(privzeta izmenjava, direct)--> vrsta "obracun" --> obracun.py (lahko več primerkov, prefetch 1)
    zasedenost.py, obracun.py --(fanout) parkirisca.obvestila --> začasna vrsta vsake spletne aplikacije --> brskalnik (SSE)
    vrsta "obracun" --(zavrnjena sporočila)--> parkirisca.napake --> vrsta "obracun.napake" (DLQ)

Sporočilo je JSON:
    {"id": "9f1c...", "tip": "vozilo.prihod", "cas": "2026-12-07T10:15:00", "vir": "app", "podatki": {...}}
"""

import json
import logging
import os
import threading
import time
import uuid
import warnings
from datetime import datetime
from typing import Callable, Optional

import pika
from pika.exceptions import AMQPError

log = logging.getLogger("vodilo")

URL = os.environ.get("AMQP_URL", "amqp://guest:guest@localhost:5672/%2F")
_P = os.environ.get("VODILO_PREDPONA", "parkirisca")   # testi uporabijo svojo predpono, da ne motijo pravih vrst

DOGODKI = f"{_P}.dogodki"            # topic: dogodki uporabnikov (vozilo.prihod.p1, vozilo.odhod.p2, stanje.zahteva)
OBVESTILA = f"{_P}.obvestila"        # fanout: kar mora videti vsak uporabnik (stanje, obračun, opozorila)
NAPAKE = f"{_P}.napake"              # dead-letter izmenjava za sporočila, ki jih ni mogoče obdelati
VRSTA_ZASEDENOST = f"{_P}.zasedenost"
VRSTA_OBRACUN = f"{_P}.obracun"
VRSTA_NAPAKE = f"{_P}.obracun.napake"


class NeveljavnoSporocilo(ValueError):
    """Sporočila ni mogoče obdelati; ponovna dostava ne bi pomagala, zato gre v vrsto napak."""


class VodiloNiNaVoljo(ConnectionError):
    """Strežnik RabbitMQ ni dosegljiv."""


def sporocilo(tip: str, podatki: dict, vir: str) -> dict:
    return {"id": uuid.uuid4().hex, "tip": tip, "cas": datetime.now().isoformat(timespec="seconds"), "vir": vir, "podatki": podatki}


def preberi(telo: bytes) -> dict:
    try:
        s = json.loads(telo)
    except (UnicodeDecodeError, ValueError):
        raise NeveljavnoSporocilo("sporočilo ni veljaven JSON")
    if not isinstance(s, dict) or not isinstance(s.get("tip"), str) or not isinstance(s.get("podatki"), dict):
        raise NeveljavnoSporocilo("sporočilu manjka tip ali podatki")
    return s


def povezi(url: str = URL) -> pika.BlockingConnection:
    p = pika.URLParameters(url)
    p.connection_attempts, p.retry_delay, p.socket_timeout = 1, 0, 3
    try:
        with warnings.catch_warnings():   # novejši pika označi BlockingConnection kot zastarel; za ta primer zadošča
            warnings.simplefilter("ignore", DeprecationWarning)
            return pika.BlockingConnection(p)
    except AMQPError as e:
        raise VodiloNiNaVoljo(f"RabbitMQ ni dosegljiv ({url.split('@')[-1]}): {type(e).__name__}") from e


def pripravi(kanal) -> None:
    """Ustvari izmenjave in vrste (če že obstajajo, se nič ne zgodi). Kliče jo vsaka komponenta ob povezavi,
    zato vrstni red zagona ni pomemben: dogodki počakajo v vrsti, dokler se storitev ne zažene."""
    kanal.exchange_declare(DOGODKI, "topic", durable=True)
    kanal.exchange_declare(OBVESTILA, "fanout", durable=True)
    kanal.exchange_declare(NAPAKE, "direct", durable=True)

    kanal.queue_declare(VRSTA_ZASEDENOST, durable=True)
    kanal.queue_bind(VRSTA_ZASEDENOST, DOGODKI, routing_key="vozilo.*.*")
    kanal.queue_bind(VRSTA_ZASEDENOST, DOGODKI, routing_key="stanje.zahteva")

    kanal.queue_declare(VRSTA_NAPAKE, durable=True)
    kanal.queue_bind(VRSTA_NAPAKE, NAPAKE, routing_key=VRSTA_OBRACUN)
    kanal.queue_declare(VRSTA_OBRACUN, durable=True,
                        arguments={"x-dead-letter-exchange": NAPAKE, "x-dead-letter-routing-key": VRSTA_OBRACUN})


def _lastnosti() -> pika.BasicProperties:
    return pika.BasicProperties(content_type="application/json", delivery_mode=2)   # trajno sporočilo


def objavi_na_kanal(kanal, izmenjava: str, kljuc: str, s: dict) -> None:
    kanal.basic_publish(izmenjava, kljuc, json.dumps(s, ensure_ascii=False).encode(), _lastnosti())


class Objavitelj:
    """Objavljanje iz spletne aplikacije: ena povezava, varna za več niti, ob prekinitvi se poveže znova."""

    def __init__(self, url: str = URL):
        self.url = url
        self._povezava = None
        self._kanal = None
        self._kljucavnica = threading.Lock()

    def _zapri(self) -> None:
        try:
            if self._povezava is not None and self._povezava.is_open:
                self._povezava.close()
        except AMQPError:
            pass
        self._povezava = self._kanal = None

    def objavi(self, izmenjava: str, kljuc: str, s: dict) -> None:
        with self._kljucavnica:
            for poskus in range(2):              # povezava je lahko medtem potekla (heartbeat) -> en ponovni poskus
                try:
                    if self._kanal is None:
                        self._povezava = povezi(self.url)
                        self._kanal = self._povezava.channel()
                        pripravi(self._kanal)
                        self._kanal.confirm_delivery()   # basic_publish počaka na potrditev strežnika
                    objavi_na_kanal(self._kanal, izmenjava, kljuc, s)
                    return
                except (AMQPError, OSError) as e:
                    self._zapri()
                    if poskus == 1:
                        raise e if isinstance(e, VodiloNiNaVoljo) else VodiloNiNaVoljo(f"objava ni uspela: {type(e).__name__}")

    def zapri(self) -> None:
        with self._kljucavnica:
            self._zapri()


Obdelava = Callable[[dict, str, Callable[[str, str, dict], None]], None]


def poslusaj(vrsta: Optional[str], obdelaj: Obdelava, ustavljen: threading.Event, url: str = URL, prefetch: int = 1,
             ob_povezavi: Optional[Callable[[Callable[[str, str, dict], None]], None]] = None,
             ob_stanju: Optional[Callable[[bool], None]] = None) -> None:
    """Prejema sporočila iz vrste, dokler `ustavljen` ni nastavljen; ob izpadu RabbitMQ se znova poveže.

    vrsta=None: ustvari začasno (exclusive) vrsto, vezano na fanout OBVESTILA – tako jo uporablja spletna aplikacija.
    obdelaj(sporocilo, routing_key, objavi): objavi(izmenjava, kljuc, sporocilo) objavlja na istem kanalu.
    Potrditev (ack) pošljemo šele po uspešni obdelavi; če se proces vmes ustavi, RabbitMQ sporočilo dostavi znova.
    """
    zamik = 0.5
    while not ustavljen.is_set():
        povezava = None
        try:
            povezava = povezi(url)
            kanal = povezava.channel()
            pripravi(kanal)
            kanal.basic_qos(prefetch_count=prefetch)
            if vrsta is None:
                ime = kanal.queue_declare("", exclusive=True, auto_delete=True).method.queue
                kanal.queue_bind(ime, OBVESTILA)
            else:
                ime = vrsta

            def objavi(izmenjava: str, kljuc: str, s: dict) -> None:
                objavi_na_kanal(kanal, izmenjava, kljuc, s)

            def prejeto(ch, method, _lastnosti, telo):
                try:
                    obdelaj(preberi(telo), method.routing_key, objavi)
                except NeveljavnoSporocilo as e:
                    log.warning("zavrnjeno sporočilo (%s): %s", method.routing_key, e)
                    ch.basic_reject(method.delivery_tag, requeue=False)    # -> dead-letter, če ga ima vrsta
                except Exception:
                    log.exception("napaka pri obdelavi")
                    ch.basic_reject(method.delivery_tag, requeue=False)
                else:
                    ch.basic_ack(method.delivery_tag)

            kanal.basic_consume(ime, prejeto)
            log.info("povezan z RabbitMQ, poslušam vrsto %s", ime)
            zamik = 0.5
            if ob_stanju:
                ob_stanju(True)
            if ob_povezavi:
                ob_povezavi(objavi)
            while not ustavljen.is_set():
                povezava.process_data_events(time_limit=0.3)
        except (VodiloNiNaVoljo, AMQPError, OSError) as e:
            if ob_stanju:
                ob_stanju(False)
            if ustavljen.is_set():
                break
            log.warning("RabbitMQ ni na voljo (%s), znova čez %.1f s", type(e).__name__, zamik)
            ustavljen.wait(zamik)
            zamik = min(zamik * 2, 5)
        finally:
            if povezava is not None and povezava.is_open:
                try:
                    povezava.close()
                except AMQPError:
                    pass
    if ob_stanju:
        ob_stanju(False)


def nastavi_belezenje() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("pika").setLevel(logging.CRITICAL)    # pika ob izpadu izpiše cel sklad klicev; izpad javimo sami


def zazeni_storitev(vrsta: str, obdelaj: Obdelava, prefetch: int = 1, **kw) -> None:
    """Zagon storitve v ospredju; Ctrl+C jo ustavi (sporočilo v obdelavi ostane nepotrjeno in se dostavi znova)."""
    ustavljen = threading.Event()
    nit = threading.Thread(target=poslusaj, args=(vrsta, obdelaj, ustavljen), kwargs={"prefetch": prefetch, **kw}, daemon=True)
    nit.start()
    try:
        while nit.is_alive():
            time.sleep(0.5)
    except KeyboardInterrupt:
        log.info("ustavljam")
        ustavljen.set()
        nit.join(3)
