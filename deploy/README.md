# Postavitev na strežnik

Vse storitve tečejo kot vsebniki Docker na enem strežniku (Ubuntu). Navzven sta odprti samo vrati 80 in 443 (Caddy).

Na svežem strežniku z odprtimi vrati 22, 80 in 443:

```
git clone https://github.com/matijag13/parkirisca-maribor.git
bash parkirisca-maribor/deploy/namesti.sh
```

Skripta namesti Docker, vpraša za ključa Groq in OpenRouteService, ustvari gesla in zažene vse storitve. Brez lastne
domene uporabi `<ip>.sslip.io`, potrdilo HTTPS pa Caddy pridobi sam. Za potisna obvestila s svojega računalnika prenesi
ključ Firebase in ponovno zaženi storitev:

```
scp naloga6/firebase-kljuc.json <uporabnik>@<strežnik>:parkirisca-maribor/deploy/skrivnosti/
ssh <uporabnik>@<strežnik> "cd parkirisca-maribor/deploy && sudo docker compose restart obvestila"
```

- Preizkus: `https://<domena>/api/zdravje`
- Dnevnik: `sudo docker compose logs -f app`
- Nova različica: `git pull && bash deploy/namesti.sh`
- Upravljanje RabbitMQ: `ssh -L 15672:localhost:15672 <uporabnik>@<strežnik>`, nato http://localhost:15672
- Varnostna kopija baze: `sudo docker compose exec app python -c "import sqlite3; sqlite3.connect('/podatki/parkiranje.db').backup(sqlite3.connect('/podatki/kopija.db'))"`
