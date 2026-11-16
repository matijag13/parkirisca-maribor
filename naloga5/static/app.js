// Stran kliče /api/*, aplikacija pa podatke pridobi prek gRPC. Tok zasedenosti pride kot Server-Sent Events.

const $ = (id) => document.getElementById(id);
let parkirisca = [];
let tok = null;
let graf = null;

async function api(pot) {
  const odgovor = await fetch(pot);
  const telo = await odgovor.json().catch(() => ({}));
  if (!odgovor.ok) throw new Error(telo.napaka || `Napaka ${odgovor.status}`);
  return telo;
}

function napaka(sporocilo) {
  $("napaka").textContent = sporocilo;
  $("napaka").hidden = !sporocilo;
}

async function varno(fn) {
  try { napaka(""); await fn(); } catch (e) { napaka(e.message); }
}

const eur = (x) => Number(x).toLocaleString("sl-SI", { style: "currency", currency: "EUR" });

// ---- podrobnosti (ob izbiri parkirišča se pokliče PridobiParkirisce) ----
async function pokaziPodrobnosti() {
  const p = await api(`/api/parkirisca/${$("izbira").value}`);
  const celice = [[p.stevilo_mest, "parkirnih mest"], [p.mesta_ev, "mest za električna vozila"], [eur(p.cena_na_uro), "na uro"], [p.tip, "tip"]];
  $("podrobnosti").replaceChildren(...celice.map(([v, o]) => {
    const d = document.createElement("div");
    d.innerHTML = "<b></b><span></span>";
    d.firstChild.textContent = v; d.lastChild.textContent = o;
    return d;
  }));
  ustaviTok();
  resetirajGraf();
  $("zasedenost").textContent = "";
  $("trak-polno").style.width = "0";
}

// ---- cena ----
async function izracunaj() {
  const q = new URLSearchParams({ id: $("izbira").value, datum: $("datum").value, ura: $("ura").value, trajanje: $("trajanje").value });
  const c = await api(`/api/cena?${q}`);
  $("cena").textContent = `${c.placljivih_ur} plačljivih ur = ${eur(c.cena_eur)} (${c.pojasnilo})`;
}

// ---- najbližja ----
async function najblizja(lat, lon) {
  const d = await api(`/api/blizu?lat=${lat}&lon=${lon}`);
  $("blizu").tBodies[0].replaceChildren(...d.zadetki.map((z) => {
    const tr = document.createElement("tr");
    [z.parkirisce.ime, `${z.razdalja_m} m`, `${z.pes_minut} min`, z.parkirisce.stevilo_mest].forEach((t, i) => {
      const td = document.createElement("td"); td.textContent = t; if (i) td.className = "st"; tr.append(td);
    });
    return tr;
  }));
}

// ---- tok zasedenosti (gRPC server streaming) ----
function resetirajGraf() {
  if (graf) graf.destroy();
  graf = new Chart($("graf"), {
    type: "line",
    data: { labels: [], datasets: [{ label: "Zasedenih mest", data: [], borderColor: getComputedStyle(document.documentElement).getPropertyValue("--poudarek"), tension: 0.2 }] },
    options: { maintainAspectRatio: false, animation: false, scales: { y: { beginAtZero: true, title: { display: true, text: "zasedenih mest" } } } },
  });
}

function ustaviTok() {
  if (tok) { tok.close(); tok = null; }
  $("zacni").disabled = false;
  $("ustavi").disabled = true;
}

function zacniTok() {
  ustaviTok();
  napaka("");
  resetirajGraf();
  const q = new URLSearchParams({ n: $("n").value, interval: $("interval").value });
  const id = $("izbira").value;
  const mest = parkirisca.find((p) => p.id === id).stevilo_mest;
  graf.options.scales.y.max = mest;
  tok = new EventSource(`/api/zasedenost/${id}/tok?${q}`);
  $("zacni").disabled = true;
  $("ustavi").disabled = false;
  tok.onmessage = (e) => {
    const u = JSON.parse(e.data);
    graf.data.labels.push(u.cas.slice(11));
    graf.data.datasets[0].data.push(u.zasedenih);
    graf.update();
    const odstotek = Math.round(u.delez * 100);
    $("trak-polno").style.width = `${odstotek}%`;
    $("trak-polno").style.background = odstotek > 85 ? "var(--poudarek)" : "var(--osnova)";
    $("zasedenost").textContent = `#${u.zaporedna}: ${u.zasedenih} zasedenih, ${u.prostih} prostih (${odstotek} %), simulirano`;
  };
  tok.addEventListener("konec", ustaviTok);
  tok.addEventListener("napaka", (e) => { napaka(JSON.parse(e.data).napaka); ustaviTok(); });
  tok.onerror = () => { if (tok && tok.readyState === EventSource.CLOSED) ustaviTok(); };
}

// ---- zagon ----
document.addEventListener("DOMContentLoaded", () => varno(async () => {
  const zdaj = new Date();
  const p = (n) => String(n).padStart(2, "0");
  $("datum").value = `${zdaj.getFullYear()}-${p(zdaj.getMonth() + 1)}-${p(zdaj.getDate())}`;
  $("ura").value = `${p(zdaj.getHours())}:${p(zdaj.getMinutes())}`;

  parkirisca = (await api("/api/parkirisca")).parkirisca;
  $("izbira").replaceChildren(...parkirisca.map((x) => { const o = document.createElement("option"); o.value = x.id; o.textContent = x.ime; return o; }));
  await pokaziPodrobnosti();
  const [lat, lon] = $("cilj").value.split(",");
  await najblizja(lat, lon);

  $("izbira").addEventListener("change", () => varno(pokaziPodrobnosti));
  $("izracun").addEventListener("click", () => varno(izracunaj));
  $("cilj").addEventListener("change", () => varno(() => { const [a, b] = $("cilj").value.split(","); return najblizja(a, b); }));
  $("lokacija").addEventListener("click", () => {
    navigator.geolocation.getCurrentPosition((poz) => varno(() => najblizja(poz.coords.latitude, poz.coords.longitude)), () => napaka("Lokacije ni mogoče pridobiti."));
  });
  $("zacni").addEventListener("click", zacniTok);
  $("ustavi").addEventListener("click", ustaviTok);
}));
