// Interaktiven vmesnik: zemljevid, načrt parkiranja, lastna parkirišča in cilji (CRUD), filtri, podatki virov.

const $ = (id) => document.getElementById(id);
const eur = (x) => Number(x || 0).toLocaleString("sl-SI", { style: "currency", currency: "EUR" });
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const VREME = { 0: "jasno", 1: "pretežno jasno", 2: "delno oblačno", 3: "oblačno", 45: "megla", 48: "megla", 51: "pršenje", 53: "pršenje", 55: "pršenje", 61: "dež", 63: "dež", 65: "močan dež", 71: "sneg", 73: "sneg", 75: "močan sneg", 80: "plohe", 81: "plohe", 82: "močne plohe", 95: "nevihta" };

const stanje = { cilj: null, parkirisca: [], postaje: [], cilji: [], polnilnice: [], seje: [], zasedenost: {}, dodajanje: false, novaTocka: null, viri: {}, grafi: {}, zadnjiNacrt: null };

let geslo = "";       // samo na javnem strežniku: geslo za spreminjanje skupnih podatkov (velja do osvežitve strani)
async function api(pot, moznosti = {}, znova = true) {
  const o = await fetch(pot, { headers: { "Content-Type": "application/json", ...(geslo ? { "X-Geslo": geslo } : {}) }, ...moznosti });
  if (o.status === 204) return null;
  const telo = await o.json().catch(() => ({}));
  if (o.status === 403 && znova && String(telo.detail).includes("geslo")) {
    geslo = prompt("Geslo za urejanje:") || "";
    if (geslo) return api(pot, moznosti, false);
  }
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
const sloji = { parkirisca: L.layerGroup().addTo(zemljevid), mbajk: L.layerGroup().addTo(zemljevid), polnilnice: L.layerGroup(), cilj: L.layerGroup().addTo(zemljevid), pot: L.layerGroup().addTo(zemljevid) };
L.control.layers(null, { "Parkirišča": sloji.parkirisca, "MBajk": sloji.mbajk, "Polnilnice EV": sloji.polnilnice }).addTo(zemljevid);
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
    const html = `<b>${esc(p.ime)}</b><br>${p.tip === "bela cona" ? "Marprom, bela cona (ob cesti)" : VIR_PARKIRISCA[p.vir] || p.vir}<br>${cenaBesedilo(p)}${p.mest ? ` · ${p.mest} mest` : ""}${p.mest_ev ? ` · ${p.mest_ev} EV` : ""}${p.opomba ? `<br><i>${esc(p.opomba)}</i>` : ""}${stanje.zasedenost[p.id] ? `<br><b>${stanje.zasedenost[p.id]}</b> uporabnikov aplikacije zdaj parkira tukaj` : ""}`;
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
  napolniIzbiroParkirisc();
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
const RACUNAL = (r) => r.kje === "računski proces"
  ? `Izračunal računski proces (poimenovana cev, PID ${r.pid}) v ${r.ms} ms.`
  : `Izračunano v aplikaciji: ${r.razlog}.`;

function narisiMoznosti(moznosti, ol, poudari = new Set()) {
  ol.replaceChildren(...moznosti.map((m, i) => {
    const li = document.createElement("li");
    const hoja = m.hoja_vir === "OpenRouteService" ? '<span class="znacka">pot ORS</span>' : '<span class="znacka">hoja ocenjena</span>';
    li.innerHTML = `<div class="glava"><span>${i + 1}. ${esc(m.parkirisce)} ${m.nacin === "MBajk" ? '<span class="znacka">+ MBajk</span>' : ""}${m.samo_stranke ? ' <span class="znacka">samo za stranke</span>' : ""}${poudari.has(m.parkirisce_id) ? ' <span class="znacka izbor">priporoča pomočnik</span>' : ""}</span><span>${m.cena_znana ? "" : "≈ "}${eur(m.cena_eur)}</span></div><div class="meta">${m.minut} min do cilja · ${m.placljivih_ur} plačljivih ur${m.mest_ev ? ` · ${m.mest_ev} EV` : ""} · ocena ${m.ocena.toFixed(2)} ${hoja}${m.cena_znana ? "" : " · cena ni znana, ocenjena po ceniku Marproma"}</div><ul>${m.koraki.map((k) => `<li>${esc(k)}</li>`).join("")}</ul>`;
    const b = document.createElement("button");
    b.className = "mali drugotni"; b.textContent = "Parkiram tukaj";
    b.onclick = (e) => { e.stopPropagation(); izberiZaParkiranje(m.parkirisce_id); };
    li.append(b);
    li.onclick = () => { ol.querySelectorAll("li").forEach((x) => x.classList.remove("izbrana")); li.classList.add("izbrana"); varno(pokaziPot)(m); };
    return li;
  }));
  if (ol.firstChild) ol.firstChild.click();
}

function prikaziVreme(r, el) {
  el.textContent = r.vreme ? `Vreme ob prihodu: ${Math.round(r.vreme.temperatura)} °C, ${VREME[r.vreme.koda] || ""}, padavine ${r.vreme.verjetnost_padavin} %${r.dez ? " – kolo je zato manj priporočljivo" : ""}.` : "Vremenske napovedi za ta termin ni.";
}

async function nacrtuj() {
  if (!stanje.cilj) return;
  $("nacrtuj").disabled = true;
  try {
    const telo = { lat: stanje.cilj.lat, lon: stanje.cilj.lon, datum: $("datum").value, ura: $("ura").value, trajanje_ur: Number($("trajanje").value), max_hoje_min: Number($("hoja").value), elektricni: $("ev").checked, mbajk: $("z-mbajk").checked };
    const r = await api("/api/nacrt", { method: "POST", body: JSON.stringify(telo) });
    prikaziVreme(r, $("nacrt-vreme"));
    $("nacrt-racun").textContent = `${RACUNAL(r.racunal)} Peš pot: ${r.pes_pot}.`;
    const q = new URLSearchParams({ lat: telo.lat, lon: telo.lon, arrival: `${telo.datum}T${telo.ura}`, duration: telo.trajanje_ur, ev: telo.elektricni, radius: Math.min(5000, Math.max(100, telo.max_hoje_min * 60)) });
    $("nacrt-izvoz").hidden = false;
    $("nacrt-izvoz").innerHTML = `Isti načrt prek javnega API: <a href="/parking?${q}" target="_blank">JSON</a> · <a href="/parking?${q}&format=xml" target="_blank">XML</a> (<a href="/sheme/parkiranje.xsd" target="_blank">shema XSD</a>)`;
    if (!r.moznosti.length) { $("moznosti").innerHTML = "<li>Nobena možnost ne ustreza; povečaj največ hoje ali dodaj lastno parkirišče.</li>"; sloji.pot.clearLayers(); return; }
    narisiMoznosti(r.moznosti, $("moznosti"));
  } finally {
    $("nacrtuj").disabled = false;
  }
}

async function pokaziPot(m) {
  sloji.pot.clearLayers();
  const cilj = stanje.cilj;
  const tocke = [[m.lat, m.lon], [cilj.lat, cilj.lon]];
  if (m.nacin === "MBajk") {
    const a = stanje.postaje.find((s) => s.id === m.postaja_od), b = stanje.postaje.find((s) => s.id === m.postaja_do);
    if (a && b) {
      L.polyline([[m.lat, m.lon], [a.lat, a.lon]], { color: "#5b6675", dashArray: "4 6" }).addTo(sloji.pot);
      L.polyline([[a.lat, a.lon], [b.lat, b.lon]], { color: "#8a5cc2", weight: 5 }).addTo(sloji.pot);
      L.polyline([[b.lat, b.lon], [cilj.lat, cilj.lon]], { color: "#5b6675", dashArray: "4 6" }).addTo(sloji.pot);
      tocke.push([a.lat, a.lon], [b.lat, b.lon]);
    }
  } else {
    const p = await api(`/api/pot?od_lat=${m.lat}&od_lon=${m.lon}&do_lat=${cilj.lat}&do_lon=${cilj.lon}`);
    L.polyline(p.tocke, p.ocena ? { color: "#5b6675", dashArray: "4 6" } : { color: "#c2410c", weight: 4 }).addTo(sloji.pot);
    tocke.push(...p.tocke);
  }
  zemljevid.fitBounds(tocke, { padding: [60, 60], maxZoom: 17 });
}

// ---------------------------------------------------------------- pomočnik (LLM)
async function vprasaj() {
  const besedilo = $("vprasanje").value.trim();
  if (besedilo.length < 3) return;
  $("vprasaj").disabled = true;
  $("pomocnik-izid").innerHTML = '<p class="opomba">Model razbira besedilo in aplikacija računa načrt ...</p>';
  try {
    const r = await api("/api/asistent", { method: "POST", body: JSON.stringify({ besedilo }) });
    const u = r.razumel;
    nastaviCilj(r.cilj.lat, r.cilj.lon, r.cilj.ime.split(",")[0]);
    $("datum").value = u.datum; $("ura").value = u.ura; $("trajanje").value = u.trajanje_ur; $("hoja").value = u.max_hoje_min; $("ev").checked = u.elektricni; $("z-mbajk").checked = u.mbajk;
    const izbrani = new Set((r.razlaga?.izbira || []).map((i) => i.parkirisce_id));
    const div = $("pomocnik-izid");
    div.innerHTML = `<h2>Razumel sem</h2><div class="cipi">${[`cilj: ${r.cilj.ime.split(",")[0]} (${r.cilj.vir})`, `${u.datum} ob ${u.ura}`, `${u.trajanje_ur} h`, `največ ${u.max_hoje_min} min hoje`, u.elektricni ? "električni avto" : "", u.mbajk ? "" : "brez kolesa"].filter(Boolean).map((x) => `<span class="znacka">${esc(x)}</span>`).join(" ")}</div>`
      + (r.razlaga ? `<div class="razlaga"><p>${esc(r.razlaga.povzetek)}</p><ul>${r.razlaga.izbira.map((i) => `<li><b>${esc(r.moznosti.find((m) => m.parkirisce_id === i.parkirisce_id)?.parkirisce || i.parkirisce_id)}</b>: ${esc(i.razlog)}</li>`).join("")}</ul>${r.razlaga.opozorilo ? `<p class="opomba">${esc(r.razlaga.opozorilo)}</p>` : ""}</div>` : "")
      + `<p class="opomba">${RACUNAL(r.racunal)} Cene in časi so iz izračuna, ne iz modela.</p><ol class="moznosti" id="pomocnik-moznosti"></ol>`;
    prikaziVreme(r, $("nacrt-vreme"));
    if (r.moznosti.length) narisiMoznosti(r.moznosti, $("pomocnik-moznosti"), izbrani);
  } catch (e) {
    $("pomocnik-izid").innerHTML = `<p class="napaka-b">${esc(e.message)}</p>`;
  } finally {
    $("vprasaj").disabled = false;
  }
}

// ---------------------------------------------------------------- parkiranje (seje prek RabbitMQ)
function izberiZaParkiranje(id) {
  preklopi("z-parkiram");
  $("seja-parkirisce").value = id;
  if (!$("registrska").value) $("registrska").focus();
}

function napolniIzbiroParkirisc() {
  const prej = $("seja-parkirisce").value;
  const vrstni = [...stanje.parkirisca].sort((a, b) => (a.vir === "marprom" ? 0 : 1) - (b.vir === "marprom" ? 0 : 1) || a.ime.localeCompare(b.ime, "sl"));
  $("seja-parkirisce").replaceChildren(...vrstni.map((p) => new Option(`${p.ime} (${eur(p.cena_na_uro)}/h)`, p.id)));
  if (prej) $("seja-parkirisce").value = prej;
}

async function zacniSejo() {
  const registrska = $("registrska").value.trim();
  if (registrska.length < 3) throw new Error("Vpiši registrsko številko.");
  try { localStorage.setItem("registrska", registrska); } catch {}
  await api("/api/seje", { method: "POST", body: JSON.stringify({ parkirisce_id: $("seja-parkirisce").value, registrska }) });
  obvestilo("Začetek parkiranja je poslan na vodilo; potrdi ga storitev sej.", "info");
}

async function naloziSeje() {
  stanje.seje = await api("/api/seje");
  const z = await api("/api/zasedenost");
  stanje.zasedenost = Object.fromEntries(z.parkirisca.map((x) => [x.parkirisce_id, x.n]));
  const vrstica = (s, gumbi) => {
    const li = document.createElement("li");
    const cena = s.stanje === "obracunana" ? `<b>${s.cena_znana === 0 ? "cena ni znana, ocena " : ""}${eur(s.cena_eur)}</b> · ${Math.floor(s.trajanje_min / 60)} h ${s.trajanje_min % 60} min · obračunal ${esc(s.obracunal)}` : s.stanje === "zakljucena" ? "čaka na obračun ..." : `od ${esc(s.zacetek.replace("T", " "))}`;
    li.innerHTML = `<div><div>${esc(s.registrska)} · ${esc(s.parkirisce)}</div><div class="meta">${cena}</div></div><div class="gumbi"></div>`;
    gumbi(li.querySelector(".gumbi"));
    return li;
  };
  const aktivne = stanje.seje.filter((s) => s.stanje === "aktivna");
  $("seje-aktivne").replaceChildren(...(aktivne.length ? aktivne.map((s) => vrstica(s, (g) => {
    const b = document.createElement("button"); b.className = "mali"; b.textContent = "Končaj";
    b.onclick = varno(async () => { b.disabled = true; await api(`/api/seje/${s.id}/konec`, { method: "POST", body: "{}" }); });
    g.append(b);
  })) : [Object.assign(document.createElement("li"), { textContent: "Trenutno ne parkiraš nikjer.", className: "prazno" })]));
  $("seje-zgodovina").replaceChildren(...stanje.seje.filter((s) => s.stanje !== "aktivna").map((s) => vrstica(s, (g) => {
    if (s.stanje !== "obracunana") return;
    g.innerHTML = `<a class="gumb-povezava" href="/api/seje/${s.id}/potrdilo" target="_blank">Potrdilo</a><a class="gumb-povezava" href="/api/seje/${s.id}/potrdilo.xml" target="_blank">XML</a>`;
  })));
  $("zasedenost").replaceChildren(...(z.parkirisca.length ? z.parkirisca.map((x) => Object.assign(document.createElement("li"), { textContent: `${x.parkirisce}: ${x.n}` })) : [Object.assign(document.createElement("li"), { textContent: "Nihče.", className: "prazno" })]));
  narisiParkirisca();
}

// ---------------------------------------------------------------- sistem
const VAJA = { app: "Naloga 6", baza: "Naloga 6", marprom: "Naloga 2", surs: "Naloga 3", vreme: "REST", osm: "REST", polnilnice: "REST", mbajk: "Naloga 5", cev: "Naloga 7", vodilo: "Naloga 8", llm: "Naloga 4", ors: "obrazec projekta", xml: "Naloga 1 · kolokvij" };

async function naloziSistem() {
  const s = await api("/api/sistem");
  const k = (ime, opis, tehnologija, ok, podrobno, vaja) => `<li><span class="pika ${ok === null ? "" : ok ? "ok" : "ne"}"></span><div><b>${esc(ime)}</b> <span class="znacka">${esc(vaja)}</span><div class="meta">${esc(tehnologija)} · ${esc(opis)}</div>${podrobno ? `<div class="meta">${podrobno}</div>` : ""}</div></li>`;
  const viri = s.viri.map((v) => k(`Vir: ${v.ime}`, v.opis, v.tehnologija, v.stanje === "ok" ? true : v.stanje === "napaka" ? false : null,
    esc(v.stanje === "napaka" ? v.napaka : `osveženo ${(v.uspesna_osvezitev || "še ne").replace("T", " ")} · ${v.zapisov} zapisov`), VAJA[v.ime] || "REST"));
  const storitve = s.vodilo.storitve.map((x) => `${esc(x.ime)} ${x.ziva ? "✓" : "✗"} (pred ${x.nazadnje_pred_s} s)`).join(", ") || "še ni srčnih utripov storitev";
  const rp = s.racunski_proces;
  $("sistem").innerHTML = [
    k("Spletna aplikacija", "zaledje in javni API /parking, /docs", "FastAPI · REST/JSON · SSE", true, `<a href="/docs" target="_blank">dokumentacija OpenAPI</a>`, VAJA.app),
    k("Podatkovna baza", Object.entries(s.baza).map(([t, n]) => `${t} ${n}`).join(" · "), "SQLite", true, "", VAJA.baza),
    ...viri,
    k("Tok sprememb MBajk", "spremembe koles sproti", "gRPC pretakanje na strani strežnika", s.mbajk_tok.povezan, esc(s.mbajk_tok.povezan ? `${s.mbajk_tok.sprememb} sprememb, zadnja ${(s.mbajk_tok.zadnja || "še ni").replace("T", " ")}` : s.mbajk_tok.napaka || ""), VAJA.mbajk),
    k("Računski proces", "izračun načrta parkiranja", "poimenovana cev", rp.nastavljen ? rp.deluje : null, esc(rp.deluje ? `PID ${rp.pid}, ping ${rp.ms} ms · ${rp.naslov}` : rp.napaka || "ni nastavljen"), VAJA.cev),
    k("Dogodkovno vodilo", "seje parkiranja, obračun, sprotna obvestila", "RabbitMQ · AMQP (topic, direct, fanout, DLQ)", s.vodilo.nastavljeno ? s.vodilo.povezano : null, `${s.vodilo.povezano ? "povezano" : "ni povezave"} · storitve: ${storitve} · <a href="http://localhost:15672" target="_blank">upravljanje RabbitMQ</a>`, VAJA.vodilo),
    k("Pomočnik", "vnos v naravnem jeziku in razlaga izbire", "LLM (Groq) · JSON + Pydantic", s.llm.nastavljen, s.llm.nastavljen ? `model: ${esc(s.llm.model)}` : "v .env manjka GROQ_API_KEY", VAJA.llm),
    k("Peš pot", "čas hoje in pot na zemljevidu", "OpenRouteService · REST (GeoJSON)", s.ors.omogocen ? !s.ors.zadnja_napaka : null, esc(s.ors.omogocen ? (s.ors.zadnja_napaka || `zadnji uspeh ${(s.ors.zadnji_uspeh || "še ne").replace("T", " ")}`) : "v .env manjka ORS_API_KEY; hoja je ocenjena"), VAJA.ors),
    k("Izvoz XML", "priporočila in potrdilo o parkiranju", "XML · XSD · XSLT · XPath", s.xml.shema, `<a href="${s.xml.xsd}" target="_blank">shema</a> · <a href="${s.xml.xslt}" target="_blank">XSLT</a> · <a href="${s.xml.primer}" target="_blank">primer</a>`, VAJA.xml),
  ].join("");
}

function vDnevnik(s) {
  if (["storitev.ziva", "vodilo"].includes(s.tip)) return;
  const tb = $("dnevnik").tBodies[0];
  const tr = document.createElement("tr");
  const opis = s.tip === "mbajk.sprememba" ? `${s.podatki.ime}: ${s.podatki.prej_kolesa} → ${s.podatki.kolesa} koles`
    : s.tip === "vir.osvezen" ? `vir ${s.podatki.vir}: ${s.podatki.ok ? "osvežen" : "napaka"}`
    : s.tip === "seja" ? s.podatki.zasebna ? `seja iz mobilne aplikacije · ${s.podatki.stanje}` : `${s.podatki.registrska} · ${s.podatki.parkirisce} · ${s.podatki.stanje}${s.podatki.cena_eur != null ? " · " + eur(s.podatki.cena_eur) : ""}`
    : s.tip === "seja.zavrnjena" ? `zavrnjeno: ${s.podatki.razlog}` : s.tip === "zasedenost" ? `aktivnih parkiranj: ${s.podatki.skupaj}` : "";
  tr.innerHTML = `<td>${esc((s.cas || "").slice(11, 19))}</td><td><b>${esc(s.tip)}</b><br><span class="opomba">${esc(opis)}</span></td><td>${esc(s.vir || "")}</td>`;
  tb.prepend(tr);
  while (tb.rows.length > 40) tb.deleteRow(-1);
}

// ---------------------------------------------------------------- sprotna obvestila (SSE iz vodila)
let sistemCakanje = null;
function obdelajDogodek(s) {
  vDnevnik(s);
  switch (s.tip) {
    case "vodilo":
      $("vodilo-znak").className = `vir-znak ${s.podatki.povezano ? "ok" : "napaka"}`;
      $("vodilo-znak").textContent = s.podatki.povezano ? "vodilo RabbitMQ" : "vodilo ni povezano";
      break;
    case "vir.osvezen":
      varno(naloziVire)();
      if (s.podatki.vir === "polnilnice") varno(naloziPolnilnice)();
      break;
    case "mbajk.sprememba": {
      const p = stanje.postaje.find((x) => x.id === s.podatki.id);
      if (p) { Object.assign(p, { kolesa: s.podatki.kolesa, prosta_mesta: s.podatki.prosta_mesta, deluje: s.podatki.deluje }); narisiPostaje(); }
      break;
    }
    case "seja":
      if (s.podatki.stanje === "obracunana" && !s.podatki.zasebna) obvestilo(`${s.podatki.registrska}: parkiranje obračunano, ${eur(s.podatki.cena_eur)} (${s.podatki.obracunal}).`, "info");
      varno(naloziSeje)();
      break;
    case "zasedenost":
      varno(naloziSeje)();
      break;
    case "seja.zavrnjena":
      obvestilo(`Parkiranje zavrnjeno: ${s.podatki.razlog}`);
      varno(naloziSeje)();
      break;
  }
  if (!$("z-sistem").hidden && !sistemCakanje) sistemCakanje = setTimeout(() => { sistemCakanje = null; varno(naloziSistem)(); }, 1500);
}

function poslusajDogodke() {
  const es = new EventSource("/api/dogodki");
  es.onmessage = (e) => obdelajDogodek(JSON.parse(e.data));
  es.onerror = () => { $("vodilo-znak").className = "vir-znak napaka"; $("vodilo-znak").textContent = "aplikacija ni dosegljiva"; };
}

async function naloziPolnilnice() {
  stanje.polnilnice = await api("/api/polnilnice");
  sloji.polnilnice.clearLayers();
  for (const p of stanje.polnilnice) {
    L.marker([p.lat, p.lon], { icon: ikona("e", "⚡", 20) }).bindPopup(`<b>${esc(p.ime)}</b><br>polnilnica za električna vozila${p.operater ? `<br>${esc(p.operater)}` : ""}${p.prikljuckov ? ` · ${p.prikljuckov} priključkov` : ""}${p.placljivo ? ` · ${esc(p.placljivo)}` : ""}`).addTo(sloji.polnilnice);
  }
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
  if (id === "z-sistem") varno(naloziSistem)();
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
$("vprasaj").onclick = vprasaj;
$("vprasanje").addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); vprasaj(); } });
$("zacni-sejo").onclick = varno(zacniSejo);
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
  try { $("registrska").value = localStorage.getItem("registrska") || ""; } catch {}
  poslusajDogodke();                                  // sprotna obvestila (vodilo RabbitMQ -> SSE)
  await varno(() => api("/api/obisk"))();            // ob obisku: osveži zastarele vire
  await Promise.all([naloziVire, naloziParkirisca, naloziPostaje, naloziCilje, naloziVreme, naloziSurs, naloziPolnilnice, naloziSeje].map((f) => varno(f)()));
  (await api("/api/dnevnik").catch(() => [])).reverse().forEach(vDnevnik);
  setInterval(varno(naloziVire), 60000);             // rezerva, če obvestila ne pridejo
  setInterval(() => { if (!$("z-sistem").hidden) varno(naloziSistem)(); }, 10000);
})();
