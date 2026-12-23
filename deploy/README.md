# Postavitev na strežnik

Vse storitve tečejo kot vsebniki Docker na enem strežniku (Ubuntu). Navzven sta odprti samo vrati 80 in 443 (Caddy).

1. Domena naj kaže na naslov IP strežnika; v požarnem zidu odpri 22, 80 in 443.
2. Na strežniku namesti Docker, nato:

```
git clone https://github.com/matijag13/parkirisca-maribor.git
cd parkirisca-maribor/deploy
cp .env.example .env && nano .env          # domena, gesla in ključi
mkdir -p skrivnosti                        # sem shrani firebase-kljuc.json (za potisna obvestila)
docker compose up -d --build
docker compose ps                          # app mora biti "healthy"
```

- Preizkus: `https://<domena>/api/zdravje`
- Dnevnik: `docker compose logs -f app`
- Nova različica: `git pull && docker compose up -d --build`
- Upravljanje RabbitMQ: `ssh -L 15672:localhost:15672 <uporabnik>@<strežnik>`, nato http://localhost:15672
- Varnostna kopija baze: `docker compose exec app python -c "import sqlite3; sqlite3.connect('/podatki/parkiranje.db').backup(sqlite3.connect('/podatki/kopija.db'))"`
