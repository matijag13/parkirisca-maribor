#!/usr/bin/env bash
# Namestitev na svež strežnik Ubuntu. Vpraša za ključe, gesla ustvari sama in zažene vse storitve.
#   git clone https://github.com/matijag13/parkirisca-maribor.git && bash parkirisca-maribor/deploy/namesti.sh
# Ponovni zagon je varen: obstoječe nastavitve (.env) ostanejo, storitve se posodobijo.
set -euo pipefail
cd "$(dirname "$0")"

# strežnik z malo pomnilnika potrebuje izmenjalni prostor
if [ "$(free -m | awk '/^Mem/{print $2}')" -lt 3000 ] && [ ! -f /swapfile ]; then
  sudo fallocate -l 3G /swapfile && sudo chmod 600 /swapfile && sudo mkswap -q /swapfile && sudo swapon /swapfile
  echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab >/dev/null
fi

if ! command -v docker >/dev/null; then
  echo "Nameščam Docker ..."
  sudo apt-get update -qq
  sudo apt-get install -y -qq docker.io docker-compose-v2 docker-buildx >/dev/null
  sudo systemctl enable --now docker
fi

mkdir -p skrivnosti
if [ ! -f .env ]; then
  ip=$(curl -fsS -4 https://api.ipify.org)
  privzeta="${ip//./-}.sslip.io"      # javni DNS, ki ime z naslovom IP razreši v ta IP; lastna domena ni potrebna
  read -rp "Domena [$privzeta]: " domena
  read -rsp "Ključ Groq za pomočnika (Enter = brez): " groq; echo
  read -rsp "Ključ OpenRouteService za peš poti (Enter = brez): " ors; echo
  uredi=$(openssl rand -hex 8)
  umask 077
  cat > .env <<EOF
DOMENA=${domena:-$privzeta}
RABBITMQ_UPORABNIK=parkiranje
RABBITMQ_GESLO=$(openssl rand -hex 16)
CEV_KLJUC=$(openssl rand -hex 16)
UREDI_GESLO=$uredi
ORS_API_KEY=$ors
GROQ_API_KEY=$groq
FIREBASE_PROJEKT=parkiranje-maribor
FIREBASE_KLJUC=/skrivnosti/firebase-kljuc.json
EOF
  echo "Geslo za urejanje parkirišč na spletni strani: $uredi  (shranjeno v deploy/.env)"
fi

sudo docker compose up -d --build
domena=$(grep '^DOMENA=' .env | cut -d= -f2)
echo -n "Čakam na https://$domena "
for _ in $(seq 60); do
  if curl -fsS -m 5 "https://$domena/api/zdravje" >/dev/null 2>&1; then
    echo; echo "Deluje: https://$domena"
    [ -f skrivnosti/firebase-kljuc.json ] || echo "Potisna obvestila še niso vključena: manjka deploy/skrivnosti/firebase-kljuc.json"
    exit 0
  fi
  echo -n .; sleep 5
done
echo; echo "Stran se še ne odziva. Preveri, ali sta v požarnem zidu odprti vrati 80 in 443, nato: sudo docker compose logs --tail 50 caddy app"
exit 1
