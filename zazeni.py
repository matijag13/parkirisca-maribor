"""Zažene celotno aplikacijo Parkiranje Maribor iz korena repozitorija.

    docker compose up -d      # RabbitMQ (enkrat; ostane prižgan v ozadju)
    py zazeni.py              # vsi procesi + odpre brskalnik na http://127.0.0.1:8000
    py zazeni.py --omrezje    # enako, dostopno tudi s telefona v istem omrežju

Procesi (vsak v svojem procesu, izpis z oznako):
    mbajk      gRPC storitev MBajk nad javnim virom GBFS          (Naloga 5)
    racun      računski proces na poimenovani cevi                (Naloga 7)
    seje       storitev parkirnih sej na vodilu RabbitMQ          (Naloga 8)
    obracun-A  obračun parkiranja (hitrejši primerek)             (Naloga 8)
    obracun-B  obračun parkiranja (počasnejši primerek, zamik 3 s) (Naloga 8)
    obvestila  potisna obvestila na telefon (Firebase)            (mobilna aplikacija)
    app        spletna aplikacija FastAPI                         (končna aplikacija)

Ctrl+C ustavi vse.
"""

import argparse
import importlib
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

KOREN = Path(__file__).resolve().parent
APLIKACIJA = KOREN / "naloga6"
PROCESI = [
    ("mbajk", ["mbajk_streznik.py"]),
    ("racun", ["racunski_streznik.py"]),
    ("seje", ["storitev_seje.py"]),
    ("obracun-A", ["obracun.py", "--ime", "A"]),
    ("obracun-B", ["obracun.py", "--ime", "B", "--zamik", "3"]),
    ("obvestila", ["obvestila.py"]),
    ("app", ["app.py"]),
]
KNJIZNICE = ["fastapi", "uvicorn", "requests", "bs4", "grpc", "grpc_tools", "pika", "lxml", "pydantic", "google.auth"]


def preveri_knjiznice() -> bool:
    manjka = []
    for k in KNJIZNICE:
        try:
            importlib.import_module(k)
        except ImportError:
            manjka.append(k)
    if manjka:
        print(f"Manjkajo knjižnice: {', '.join(manjka)}\nNamesti jih z:  py -m pip install -r requirements.txt")
        return False
    return True


def preveri_rabbitmq() -> None:
    sys.path.insert(0, str(APLIKACIJA))
    import vodilo
    try:
        vodilo.povezi().close()
        print("RabbitMQ: povezava uspešna.")
    except vodilo.VodiloNiNaVoljo:
        print("RabbitMQ ne teče. Zaženi ga z  docker compose up -d  (aplikacija dela tudi brez njega, a brez parkirnih sej in sprotnih obvestil).")


def naslov_v_omrezju() -> str:
    """Naslov tega računalnika v domačem omrežju (UDP povezava samo izbere omrežni vmesnik, nič se ne pošlje)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "naslov-racunalnika"


def izpisuj(ime: str, proces: subprocess.Popen) -> None:
    for vrstica in iter(proces.stdout.readline, ""):
        print(f"[{ime:<9}] {vrstica.rstrip()}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--brez-brskalnika", action="store_true", help="ne odpri brskalnika")
    ap.add_argument("--omrezje", action="store_true", help="dostop tudi s telefona v istem omrežju Wi-Fi (mobilna aplikacija)")
    args = ap.parse_args()
    if not preveri_knjiznice():
        sys.exit(1)
    preveri_rabbitmq()
    if not (APLIKACIJA / ".env").exists():
        print("Namig: za peš pot (OpenRouteService) in pomočnika (Groq) kopiraj naloga6/.env.example v naloga6/.env in vpiši ključe.")

    okolje = {**os.environ, "PYTHONIOENCODING": "utf-8"}
    if args.omrezje:
        okolje["HOST"] = "0.0.0.0"
    procesi = []
    for ime, ukaz in PROCESI:
        p = subprocess.Popen([sys.executable, "-u", *ukaz], cwd=APLIKACIJA, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             text=True, encoding="utf-8", errors="replace", env=okolje)
        threading.Thread(target=izpisuj, args=(ime, p), daemon=True).start()
        procesi.append((ime, p))
        time.sleep(0.3)               # storitve najprej, aplikacija zadnja

    if not args.brez_brskalnika:
        for _ in range(60):
            try:
                urllib.request.urlopen("http://127.0.0.1:8000/api/viri", timeout=1)
                webbrowser.open("http://127.0.0.1:8000")
                break
            except OSError:
                time.sleep(0.5)
    print("Vse teče: http://127.0.0.1:8000  ·  dokumentacija API: http://127.0.0.1:8000/docs  ·  RabbitMQ: http://localhost:15672  (Ctrl+C ustavi vse)")
    if args.omrezje:
        print(f"Naslov strežnika za mobilno aplikacijo: http://{naslov_v_omrezju()}:8000")
    try:
        while True:
            for ime, p in procesi:
                if p.poll() is not None and ime == "app":
                    raise SystemExit(f"aplikacija se je ustavila (koda {p.returncode})")
            time.sleep(0.5)
    except (KeyboardInterrupt, SystemExit) as e:
        if isinstance(e, SystemExit) and e.code:
            print(e.code)
    finally:
        for _, p in procesi:
            if p.poll() is None:
                p.terminate()
        for _, p in procesi:
            try:
                p.wait(5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    main()
