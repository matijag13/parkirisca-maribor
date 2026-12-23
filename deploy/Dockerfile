# Ena slika za vse Python storitve; katera teče, pove ukaz v docker-compose.yml.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 TZ=Europe/Ljubljana
RUN apt-get update && apt-get install -y --no-install-recommends tzdata && rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY naloga6/requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY naloga6/ .
RUN python -c "import stubs" \
 && useradd --uid 1000 parkiranje && mkdir -p /podatki /cev .cache data && chown -R parkiranje /podatki /cev .cache data
USER parkiranje
CMD ["python", "app.py"]
