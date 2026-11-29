// Interaktiven vmesnik: zemljevid, načrt parkiranja, lastna parkirišča in cilji (CRUD), filtri, podatki virov.

const $ = (id) => document.getElementById(id);
const eur = (x) => Number(x || 0).toLocaleString("sl-SI", { style: "currency", currency: "EUR" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const VREME = { 0: "jasno", 1: "pretežno jasno", 2: "delno oblačno", 3: "oblačno", 45: "megla", 48: "megla", 51: "pršenje", 53: "pršenje", 55: "pršenje", 61: "dež", 63: "dež", 65: "močan dež", 71: "sneg", 73: "sneg", 75: "močan sneg", 80: "plohe", 81: "plohe", 82: "močne plohe", 95: "nevihta" };

const stanje = { cilj: null, parkirisca: [], postaje: [], cilji: [], dodajanje: false, novaTocka: null, viri: {}, grafi: {} };

async function api(pot, moznosti = {}) {
  const o = await fetch(pot, { headers: { "Content-Type": "application/json" }, ...moznosti });
  if (o.status === 204) return null;
  const telo = await o.json().catch(() => ({}));
  if (!o.ok) {
    const d = telo.detail;
    throw new Error(Array.isArray(d) ? "Neveljaven vnos: " + d.map((x) => x.loc.at(-1)).join(", ") : d || `Napaka ${o.status}`);
  }
  return telo;
}

function obvestilo(besedilo, vrsta = "") {
  $("obvestilo").className = `obvestilo ${vrsta}`;
  $("obvestilo").textContent = besedilo || "";
  $("obvestilo").hidden = !besedilo;
  if (besedilo) setTimeout(() => ($("obvestilo").hidden = true), 7000);
}
const varno = (fn) => async (...a) => { try { await fn(...a); } catch (e) { obvestilo(e.message); } };

// ---------------------------------------------------------------- zemljevid
const zemljevid = L.map("zemljevid").setView([46.5575, 15.6455], 14);
L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19, attribution: "&copy; OpenStreetMap" }).addTo(zemljevid);
const sloji = { parkirisca: L.layerGroup().addTo(zemljevid), mbajk: L.layerGroup().addTo(zemljevid), cilj: L.layerGroup().addTo(zemljevid), pot: L.layerGroup().addTo(zemljevid) };
L.control.layers(null, { "Parkirišča": sloji.parkirisca, "MBajk": sloji.mbajk }).addTo(zemljevid);
const ikona = (razred, besedilo, velikost = 24) => L.divIcon({ className: "", html: `<div class="ikona ${razred}" style="width:${velikost}px;height:${velikost}px">${besedilo}</div>`, iconSize: [velikost, velikost], iconAnchor: [velikost / 2, velikost / 2] });

zemljevid.on("click", (e) => {
  if (stanje.dodajanje) {
    stanje.novaTocka = e.latlng;
    obvestilo("");
    $("p-lokacija").textContent = `Lokacija: ${e.latlng.lat.toFixed(5)}, ${e.latlng.lng.toFixed(5)}`;
    $("obrazec-parkirisce").hidden = false;
    $("p-ime").focus();
    return;
  }
  nastaviCilj(e.latlng.lat, e.latlng.lng, "točka na zemljevidu");
});

const VIR_PARKIRISCA = { marprom: "Marprom, ograjeno", osm: "OpenStreetMap", uporabnik: "lastno parkirišče" };
const cenaBesedilo = (p) => (p.cena_znana === 0 ? `cena ni znana (ocena ${eur(p.cena_na_uro)}/h)` : `${eur(p.cena_na_uro)}/h`);

function narisiParkirisca() {
  sloji.parkirisca.clearLayers();
  for (const p of stanje.parkirisca) {
    const html = `<b>${esc(p.ime)}</b><br>${p.tip === "bela cona" ? "Marprom, bela cona (ob cesti)" : VIR_PARKIRISCA[p.vir] || p.vir}<br>${cenaBesedilo(p)}${p.mest ? ` · ${p.mest} mest` : ""}${p.mest_ev ? ` · ${p.mest_ev} EV` : ""}${p.opomba ? `<br><i>${esc(p.opomba)}</i>` : ""}`;
    const [razred, velikost, crka] = p.tip === "bela cona" ? ["z", 20, "B"] : p.vir === "marprom" ? ["p", 26, "P"] : p.vir === "osm" ? ["o", 18, "P"] : ["u", 26, "P"];
    L.marker([p.lat, p.lon], { icon: ikona(razred, crka, velikost), zIndexOffset: p.vir === "osm" ? 0 : 500 }).bindPopup(html).addTo(sloji.parkirisca);
  }
}

function narisiPostaje() {
  sloji.mbajk.clearLayers();
  for (const s of stanje.postaje) {
    const m = L.marker([s.lat, s.lon], { icon: ikona(s.kolesa > 0 && s.deluje ? "b" : "b0", s.kolesa, 22) });
    m.bindPopup(`<b>${esc(s.ime)}</b><br>${s.kolesa} koles · ${s.prosta_mesta} prostih mest<br><span class="opomba">poročilo postaje: ${esc((s.posodobljeno || "").replace("T", " "))}</span><div style="height:90px;width:220px"><canvas></canvas></div>`);
    m.on("popupopen", varno(async (e) => {
      const z = await api(`/api/mbajk/${s.id}/zgodovina`);
      const platno = e.popup.getElement().querySelector("canvas");
      new Chart(platno, { type: "line", data: { labels: z.map((x) => x.cas.slice(11, 16)), datasets: [{ data: z.map((x) => x.kolesa), borderColor: "#8a5cc2", pointRadius: 0, stepped: true }] }, options: { animation: false, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { y: { beginAtZero: true, ticks: { precision: 0 } }, x: { ticks: { maxTicksLimit: 4 } } } } });
    }));
    m.addTo(sloji.mbajk);
  }
}

function nastaviCilj(lat, lon, opis) {
  stanje.cilj = { lat, lon, opis };
  sloji.cilj.clearLayers();
  L.marker([lat, lon], { icon: ikona("c", "★", 28) }).addTo(sloji.cilj);
  $("cilj-opis").textContent = `cilj: ${opis}`;
  $("nacrtuj").disabled = false;
  $("shrani-cilj").disabled = false;
}

// ---------------------------------------------------------------- nalaganje podatkov
async function naloziParkirisca() {
  const q = new URLSearchParams({ q: $("f-q").value, samo_ev: $("f-ev").checked });
  if ($("f-cena").value !== "") q.set("max_cena", $("f-cena").value);
  stanje.parkirisca = await api(`/api/parkirisca?${q}`);
  narisiParkirisca();
  $("seznam-parkirisc").replaceChildren(...stanje.parkirisca.map((p) => {
    const li = document.createElement("li");
    li.innerHTML = `<div><div>${esc(p.ime)} <span class="znacka">${p.tip === "bela cona" ? "bela cona" : { marprom: "Marprom", osm: "OSM", uporabnik: "lastno" }[p.vir] || p.vir}</span></div><div class="meta">${cenaBesedilo(p)}${p.mest ? ` · ${p.mest} mest` : ""}${p.mest_ev ? ` · ${p.mest_ev} EV` : ""}${p.opomba ? " · " + esc(p.opomba) : ""}</div></div><div class="gumbi"></div>`;
    const gumbi = li.querySelector(".gumbi");
    const gumb = (besedilo, fn) => { const b = document.createElement("button"); b.className = "mali drugotni"; b.textContent = besedilo; b.onclick = varno(fn); gumbi.append(b); };
    gumb("Pokaži", () => zemljevid.setView([p.lat, p.lon], 17));
    if (p.vir === "uporabnik") {
      gumb("Uredi", () => urediParkirisce(p));
      gumb("Briši", async () => { if (confirm(`Izbrišem »${p.ime}«?`)) { await api(`/api/parkirisca/${p.id}`, { method: "DELETE" }); await naloziParkirisca(); } });
    } else {
      gumb("Opomba", async () => {
        const o = prompt(`Opomba za ${p.ime}:`, p.opomba || "");
        if (o !== null) { await api(`/api/parkirisca/${p.id}/opomba`, { method: "PATCH", body: JSON.stringify({ opomba: o }) }); await naloziParkirisca(); }
      });
    }
    return li;
  }));
}

async function naloziPostaje() {
  stanje.postaje = await api(`/api/mbajk?min_koles=${Number($("f-kolesa").value) || 0}`);
  narisiPostaje();
}

async function naloziCilje() {
  stanje.cilji = await api("/api/cilji");
  $("shranjeni").replaceChildren(new Option("Shranjeni cilji ...", ""), ...stanje.cilji.map((c) => new Option(c.ime, c.id)));
  $("seznam-ciljev").replaceChildren(...stanje.cilji.map((c) => {
    const li = document.createElement("li");
    li.innerHTML = `<div><div>${esc(c.ime)}</div><div class="meta">${esc(c.naslov || `${c.lat.toFixed(4)}, ${c.lon.toFixed(4)}`)}${c.opomba ? " · " + esc(c.opomba) : ""}</div></div><div class="gumbi"></div>`;
    const g = li.querySelector(".gumbi");
    const gumb = (t, fn) => { const b = document.createElement("button"); b.className = "mali drugotni"; b.textContent = t; b.onclick = varno(fn); g.append(b); };
    gumb("Izberi", () => { nastaviCilj(c.lat, c.lon, c.ime); zemljevid.setView([c.lat, c.lon], 16); preklopi("z-nacrt"); });
    gumb("Uredi", async () => {
      const ime = prompt("Ime cilja:", c.ime); if (ime === null) return;
      const opomba = prompt("Opomba:", c.opomba || ""); if (opomba === null) return;
      await api(`/api/cilji/${c.id}`, { method: "PUT", body: JSON.stringify({ ...c, ime, opomba }) }); await naloziCilje();
    });
    gumb("Briši", async () => { if (confirm(`Izbrišem cilj »${c.ime}«?`)) { await api(`/api/cilji/${c.id}`, { method: "DELETE" }); await naloziCilje(); } });
    return li;
  }));
}

async function naloziVreme() {
  const v = await api("/api/vreme");
  $("vreme").replaceChildren(...v.slice(0, 12).map((h) => {
    const d = document.createElement("div");
    d.innerHTML = `${h.cas.slice(11, 16)}<b>${Math.round(h.temperatura)}°</b>${esc(VREME[h.koda] || "")}<br>${h.verjetnost_padavin ?? 0} %`;
    return d;
  }));
  if (!v.length) $("vreme").textContent = "Podatki o vremenu še niso naloženi.";
}

function graf(id, config) {
  if (stanje.grafi[id]) stanje.grafi[id].destroy();
  config.options = { maintainAspectRatio: false, animation: false, ...config.options };
  stanje.grafi[id] = new Chart($(id), config);
}

async function naloziSurs() {
  const s = await api("/api/surs");
  const mot = s["2221110S"] || [];
  const leta = [...new Set(mot.map((x) => x.leto))];
  const barve = { Maribor: "#c2410c", Ljubljana: "#2f6f9f", SLOVENIJA: "#2f855a" };
  graf("g-motorizacija", { type: "line", data: { labels: leta, datasets: Object.keys(barve).map((o) => ({ label: o, borderColor: barve[o], backgroundColor: barve[o], pointRadius: 0, data: leta.map((l) => mot.find((x) => x.obmocje === o && x.leto === l)?.vrednost ?? null) })) } });
  const poti = (s["2281296S"] || []).filter((x) => x.obmocje === "Maribor" && !x.kazalnik.includes("SKUPAJ"));
  const zadnje = [...new Set(poti.map((x) => x.leto))].sort().at(-1);
  const izbor = poti.filter((x) => x.leto === zadnje && x.vrednost);
  graf("g-poti", { type: "doughnut", data: { labels: izbor.map((x) => x.kazalnik), datasets: [{ data: izbor.map((x) => x.vrednost), backgroundColor: ["#c2410c", "#2f6f9f", "#2f855a", "#8a5cc2", "#b7791f", "#0e7490", "#9b2c5b", "#64748b"] }] }, options: { plugins: { legend: { position: "right", labels: { boxWidth: 10, font: { size: 10 } } }, title: { display: true, text: `${zadnje}, tisoč poti na leto` } } } });
  const park = (s["2281931S"] || []).filter((x) => !x.kazalnik.includes("SKUPAJ") && x.vrednost);
  const lp = [...new Set(park.map((x) => x.leto))].sort().at(-1);
  const pz = park.filter((x) => x.leto === lp);
  graf("g-parkiranje", { type: "bar", data: { labels: pz.map((x) => x.kazalnik.replace(/^Na /, "").slice(0, 40)), datasets: [{ data: pz.map((x) => x.vrednost), backgroundColor: "#2f6f9f" }] }, options: { indexAxis: "y", plugins: { legend: { display: false }, title: { display: true, text: `${lp}, število oseb` } }, scales: { y: { ticks: { font: { size: 9 } } } } } });
}

// ---------------------------------------------------------------- viri in ažurnost
const OSVEZI = { marprom: naloziParkirisca, mbajk: naloziPostaje, vreme: naloziVreme, surs: naloziSurs };

async function naloziVire() {
  const viri = await api("/api/viri");
  for (const v of viri) {
    const prej = stanje.viri[v.ime];
    if (prej && prej.uspesna_osvezitev !== v.uspesna_osvezitev && OSVEZI[v.ime]) varno(OSVEZI[v.ime])();   // nov podatek -> osveži prikaz
    stanje.viri[v.ime] = v;
  }
  $("viri-trak").replaceChildren(...viri.map((v) => {
    const s = document.createElement("span");
    s.className = `vir-znak ${v.stanje === "ok" ? "ok" : v.stanje === "napaka" ? "napaka" : ""}`;
    s.textContent = `${v.ime} · ${v.tehnologija}`;
    s.title = v.stanje === "napaka" ? v.napaka : `osveženo ${v.uspesna_osvezitev || "še ne"}`;
    return s;
  }));
  $("viri").tBodies[0].replaceChildren(...viri.map((v) => {
    const tr = document.createElement("tr");
    tr.innerHTML = `<td><b>${esc(v.ime)}</b><br><span class="opomba">${esc(v.opis)}</span></td><td>${esc(v.tehnologija)}</td><td class="${v.stanje === "ok" ? "ok" : v.stanje === "napaka" ? "napaka-b" : ""}">${esc((v.uspesna_osvezitev || "še ne").replace("T", " "))}${v.stanje === "napaka" ? "<br>" + esc(v.napaka) : ` · ${v.zapisov} zap.`}</td><td></td>`;
    const b = document.createElement("button");
    b.className = "mali"; b.textContent = "Osveži";
    b.onclick = varno(async () => { b.disabled = true; try { const r = await api(`/api/viri/${v.ime}/osvezi`, { method: "POST" }); if (!r.ok) obvestilo(`${v.ime}: ${r.sporocilo}`); await naloziVire(); } finally { b.disabled = false; } });
    tr.lastChild.append(b);
    return tr;
  }));
}

// ---------------------------------------------------------------- načrt
async function nacrtuj() {
  if (!stanje.cilj) return;
  $("nacrtuj").disabled = true;
  try {
    const r = await api("/api/nacrt", { method: "POST", body: JSON.stringify({ lat: stanje.cilj.lat, lon: stanje.cilj.lon, datum: $("datum").value, ura: $("ura").value, trajanje_ur: Number($("trajanje").value), max_hoje_min: Number($("hoja").value), elektricni: $("ev").checked, mbajk: $("z-mbajk").checked }) });
    $("nacrt-vreme").textContent = r.vreme ? `Vreme ob prihodu: ${Math.round(r.vreme.temperatura)} °C, ${VREME[r.vreme.koda] || ""}, padavine ${r.vreme.verjetnost_padavin} %${r.dez ? " – kolo je zato manj priporočljivo" : ""}.` : "Vremenske napovedi za ta termin ni.";
    if (!r.moznosti.length) { $("moznosti").innerHTML = "<li>Nobena možnost ne ustreza; povečaj največ hoje ali dodaj lastno parkirišče.</li>"; sloji.pot.clearLayers(); return; }
    $("moznosti").replaceChildren(...r.moznosti.map((m, i) => {
      const li = document.createElement("li");
      li.innerHTML = `<div class="glava"><span>${i + 1}. ${esc(m.parkirisce)} ${m.nacin === "MBajk" ? '<span class="znacka">+ MBajk</span>' : ""}</span><span>${m.cena_znana ? "" : "≈ "}${eur(m.cena_eur)}</span></div><div class="meta">${m.minut} min do cilja · ${m.placljivih_ur} plačljivih ur${m.mest_ev ? ` · ${m.mest_ev} EV` : ""} · ocena ${m.ocena.toFixed(2)}${m.cena_znana ? "" : " · cena ni znana, ocenjena po ceniku Marproma"}</div><ul>${m.koraki.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>`;
      li.onclick = () => { document.querySelectorAll("#moznosti li").forEach((x) => x.classList.remove("izbrana")); li.classList.add("izbrana"); pokaziPot(m); };
      return li;
    }));
    $("moznosti").firstChild.click();
  } finally {
    $("nacrtuj").disabled = false;
  }
}

function pokaziPot(m) {
  sloji.pot.clearLayers();
  const tocke = [[m.lat, m.lon]];
  if (m.nacin === "MBajk") {
    const a = stanje.postaje.find((s) => s.id === m.postaja_od), b = stanje.postaje.find((s) => s.id === m.postaja_do);
    if (a && b) {
      L.polyline([[m.lat, m.lon], [a.lat, a.lon]], { color: "#5b6675", dashArray: "4 6" }).addTo(sloji.pot);
      L.polyline([[a.lat, a.lon], [b.lat, b.lon]], { color: "#8a5cc2", weight: 5 }).addTo(sloji.pot);
      L.polyline([[b.lat, b.lon], [stanje.cilj.lat, stanje.cilj.lon]], { color: "#5b6675", dashArray: "4 6" }).addTo(sloji.pot);
      tocke.push([a.lat, a.lon], [b.lat, b.lon]);
    }
  } else {
    L.polyline([[m.lat, m.lon], [stanje.cilj.lat, stanje.cilj.lon]], { color: "#5b6675", dashArray: "4 6" }).addTo(sloji.pot);
  }
  tocke.push([stanje.cilj.lat, stanje.cilj.lon]);
  zemljevid.fitBounds(tocke, { padding: [60, 60], maxZoom: 17 });
}

// ---------------------------------------------------------------- lastna parkirišča
function urediParkirisce(p) {
  $("p-id").value = p ? p.id : "";
  $("p-ime").value = p ? p.ime : "";
  $("p-cena").value = p ? p.cena_na_uro : 0;
  $("p-mest").value = p && p.mest ? p.mest : "";
  $("p-ev").value = p ? p.mest_ev : 0;
  $("p-opomba").value = p ? p.opomba : "";
  stanje.novaTocka = p ? L.latLng(p.lat, p.lon) : null;
  $("p-lokacija").textContent = p ? `Lokacija: ${p.lat.toFixed(5)}, ${p.lon.toFixed(5)} (klik na zemljevid jo spremeni)` : "";
  stanje.dodajanje = true;
  $("obrazec-parkirisce").hidden = !p;
  if (!p) obvestilo("Klikni na zemljevid, kjer je parkirišče.", "info");
}

function koncajDodajanje() {
  stanje.dodajanje = false;
  stanje.novaTocka = null;
  $("obrazec-parkirisce").hidden = true;
}

$("obrazec-parkirisce").addEventListener("submit", varno(async (e) => {
  e.preventDefault();
  if (!stanje.novaTocka) throw new Error("Najprej klikni na zemljevid.");
  const telo = { ime: $("p-ime").value, lat: stanje.novaTocka.lat, lon: stanje.novaTocka.lng, cena_na_uro: Number($("p-cena").value) || 0, mest: $("p-mest").value ? Number($("p-mest").value) : null, mest_ev: Number($("p-ev").value) || 0, opomba: $("p-opomba").value };
  const id = $("p-id").value;
  await api(id ? `/api/parkirisca/${id}` : "/api/parkirisca", { method: id ? "PUT" : "POST", body: JSON.stringify(telo) });
  koncajDodajanje();
  await naloziParkirisca();
}));

// ---------------------------------------------------------------- dogodki
function preklopi(id) {
  document.querySelectorAll(".zavihek").forEach((z) => (z.hidden = z.id !== id));
  document.querySelectorAll(".zavihki button").forEach((b) => b.classList.toggle("aktiven", b.dataset.zavihek === id));
  if (id === "z-podatki") Object.values(stanje.grafi).forEach((g) => g.resize());
}
document.querySelectorAll(".zavihki button").forEach((b) => (b.onclick = () => preklopi(b.dataset.zavihek)));

$("isci").onclick = varno(async () => {
  const q = $("iskanje").value.trim();
  if (q.length < 2) return;
  const z = await api(`/api/naslov?q=${encodeURIComponent(q)}`);
  $("zadetki").replaceChildren(...(z.length ? z : [{ ime: "Ni zadetkov v Mariboru." }]).map((x) => {
    const li = document.createElement("li");
    li.textContent = x.ime;
    if (x.lat) li.onclick = () => { nastaviCilj(x.lat, x.lon, x.ime.split(",")[0]); stanje.cilj.naslov = x.ime; zemljevid.setView([x.lat, x.lon], 16); $("zadetki").replaceChildren(); };
    return li;
  }));
});
$("iskanje").addEventListener("keydown", (e) => { if (e.key === "Enter") $("isci").click(); });
$("nacrtuj").onclick = varno(nacrtuj);
$("shrani-cilj").onclick = varno(async () => {
  const ime = prompt("Ime cilja (npr. Služba):", stanje.cilj.opis);
  if (!ime) return;
  await api("/api/cilji", { method: "POST", body: JSON.stringify({ ime, naslov: stanje.cilj.naslov || "", lat: stanje.cilj.lat, lon: stanje.cilj.lon }) });
  await naloziCilje();
});
$("shranjeni").onchange = () => { const c = stanje.cilji.find((x) => String(x.id) === $("shranjeni").value); if (c) { nastaviCilj(c.lat, c.lon, c.ime); zemljevid.setView([c.lat, c.lon], 16); } };
$("dodaj-parkirisce").onclick = () => urediParkirisce(null);
$("p-preklici").onclick = koncajDodajanje;
["f-q", "f-cena", "f-ev"].forEach((id) => $(id).addEventListener("input", varno(naloziParkirisca)));
$("f-kolesa").addEventListener("input", varno(naloziPostaje));

// ---------------------------------------------------------------- zagon
(async () => {
  const zdaj = new Date(), p2 = (n) => String(n).padStart(2, "0");
  $("datum").value = `${zdaj.getFullYear()}-${p2(zdaj.getMonth() + 1)}-${p2(zdaj.getDate())}`;
  $("ura").value = `${p2(zdaj.getHours())}:${p2(zdaj.getMinutes())}`;
  await varno(() => api("/api/obisk"))();            // ob obisku: osveži zastarele vire
  await Promise.all([naloziVire, naloziParkirisca, naloziPostaje, naloziCilje, naloziVreme, naloziSurs].map((f) => varno(f)()));
  setInterval(varno(naloziVire), 15000);             // spremembe virov se samodejno prikažejo
})();
