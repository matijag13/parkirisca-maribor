// Stran ne sprašuje strežnika po stanju: dejanja pošlje z POST (aplikacija jih objavi na vodilo),
// vse spremembe pa prejme prek EventSource (/api/dogodki), ko jih storitve objavijo.

const $ = (id) => document.getElementById(id);
const eur = (x) => Number(x).toLocaleString("sl-SI", { style: "currency", currency: "EUR" });
const ura = (iso) => (iso || "").slice(11, 16);
const datumUra = (iso) => `${Number(iso.slice(8, 10))}. ${Number(iso.slice(5, 7))}. ${ura(iso)}`;
let prejsnja = new Set();      // vozila iz prejšnjega stanja, da novo vozilo za hip označimo
let zadnjeStanje = null;

function toast(besedilo, vrsta = "") {
  const d = document.createElement("div");
  d.className = `toast ${vrsta}`;
  d.textContent = besedilo;
  $("obvestila").prepend(d);
  setTimeout(() => d.remove(), 6000);
}

function element(oznaka, besedilo, razred) {
  const e = document.createElement(oznaka);
  if (besedilo !== undefined) e.textContent = besedilo;
  if (razred) e.className = razred;
  return e;
}

function nastaviVodilo(povezano) {
  $("stanje").className = `stanje ${povezano ? "ok" : "slabo"}`;
  $("stanje-besedilo").textContent = povezano ? "vodilo RabbitMQ povezano" : "vodilo RabbitMQ ni dosegljivo";
}

function prikaziStanje(s) {
  zadnjeStanje = s;
  const zdaj = new Set();
  $("parkirisca").replaceChildren(...s.parkirisca.map((p) => {
    const d = element("div", undefined, "park");
    const h = element("h3", p.ime);
    h.append(element("span", `${p.zasedeno} / ${p.mest}`));
    const trak = element("div", undefined, `zasedenost ${p.zasedeno >= p.mest * 0.9 ? "polno" : ""}`);
    const t = element("div");
    t.style.width = `${(100 * p.zasedeno) / p.mest}%`;
    trak.append(t);
    const ul = element("ul", undefined, "vozila");
    p.vozila.forEach((v) => {
      zdaj.add(v.registrska);
      const li = element("li", undefined, prejsnja.size && !prejsnja.has(v.registrska) ? "novo" : "");
      const levo = element("span", v.registrska);
      levo.append(" ", element("span", `od ${datumUra(v.prihod)}`, "tiho"));
      const gumb = element("button", "Odhod", "mali");
      gumb.type = "button";
      gumb.addEventListener("click", () => poslji("/api/odhod", { parkirisce: p.id, registrska: v.registrska }, gumb));
      li.append(levo, gumb);
      ul.append(li);
    });
    if (!p.vozila.length) ul.append(element("li", "prosto", "prazno"));
    d.append(h, trak, ul);
    return d;
  }));
  prejsnja = zdaj;
}

function dodajObracun(o) {
  const p = o.podatki;
  const tb = $("obracuni").tBodies[0];
  if (tb.querySelector(".prazno")) tb.replaceChildren();
  const tr = element("tr");
  const min = p.trajanje_min;
  [datumUra(p.odhod), p.registrska, p.ime, `${Math.floor(min / 60)} h ${min % 60} min`, eur(p.cena_eur), o.vir].forEach((x, i) => {
    tr.append(element("td", x, i === 3 || i === 4 ? "st" : ""));
  });
  tr.title = `plačljivih ur: ${p.placljivih_ur}, zaračunanih: ${p.zaracunanih_ur}`;
  tb.prepend(tr);
}

function opis(s) {
  const p = s.podatki || {};
  switch (s.tip) {
    case "prihod": return `${p.registrska} → ${p.ime}`;
    case "odhod": return `${p.registrska} ← ${p.ime}`;
    case "obracun": return `${p.registrska}: ${eur(p.cena_eur)}`;
    case "zavrnjeno": return `${p.registrska}: ${p.razlog}`;
    case "opozorilo": return `${p.ime}: še ${p.prostih} prostih mest`;
    case "stanje": return p.parkirisca.map((x) => `${x.ime} ${x.zasedeno}/${x.mest}`).join(", ");
    default: return s.kljuc ? `${s.kljuc}: ${p.registrska || ""}` : "";
  }
}

function zapisiVDnevnik(s) {
  if (s.tip === "vodilo") return;
  const poslano = s.tip.startsWith("poslano:") || s.tip.startsWith("neposlano:");
  const tip = poslano ? s.tip.slice(s.tip.indexOf(":") + 1) : s.tip;
  const tr = element("tr", undefined, poslano ? "poslano" : "");
  const smer = s.tip.startsWith("neposlano:") ? "✗ ni poslano" : poslano ? "→ vodilo" : "← obvestilo";
  tr.append(element("td", ura(s.cas) + (s.cas || "").slice(16, 19)), element("td", smer, s.tip.startsWith("neposlano:") ? "smer slabo-b" : "smer"),
    element("td", tip, "tip"), element("td", opis(s)), element("td", s.vir));
  const tb = $("dnevnik").tBodies[0];
  tb.prepend(tr);
  while (tb.rows.length > 30) tb.deleteRow(-1);
}

function obdelaj(s) {
  switch (s.tip) {
    case "vodilo": nastaviVodilo(s.podatki.povezano); return;
    case "stanje": prikaziStanje(s.podatki); break;
    case "obracun": dodajObracun(s); toast(`${s.podatki.registrska}: ${eur(s.podatki.cena_eur)} (${s.vir})`, "ok"); break;
    case "zavrnjeno":
      toast(`Zavrnjeno – ${s.podatki.registrska}: ${s.podatki.razlog}`, "slabo");
      if (zadnjeStanje) prikaziStanje(zadnjeStanje);     // gumbi »Odhod« spet omogočeni
      break;
    case "opozorilo": toast(`${s.podatki.ime} je zasedeno ${s.podatki.zasedenost} % (še ${s.podatki.prostih} mest)`, "opozorilo"); break;
  }
  zapisiVDnevnik(s);
}

async function poslji(pot, telo, gumb) {
  if (gumb) gumb.disabled = true;
  try {
    const o = await fetch(pot, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(telo) });
    if (!o.ok) {
      const r = await o.json();
      throw new Error(r.napaka || (r.detail && r.detail[0] && r.detail[0].msg) || `napaka ${o.status}`);
    }
    return true;   // odgovor 202 pomeni le, da je dogodek na vodilu; rezultat pride kot obvestilo
  } catch (e) {
    toast(e.message, "slabo");
    if (gumb) gumb.disabled = false;
    return false;
  }
}

function zdajLokalno() {
  const z = new Date();
  z.setMinutes(z.getMinutes() - z.getTimezoneOffset());
  return z.toISOString().slice(0, 16);
}

function povezi() {
  const es = new EventSource("/api/dogodki");
  es.onmessage = (e) => obdelaj(JSON.parse(e.data));
  es.onerror = () => { $("stanje").className = "stanje slabo"; $("stanje-besedilo").textContent = "aplikacija ni dosegljiva, povezujem znova ..."; };
}

document.addEventListener("DOMContentLoaded", async () => {
  $("cas").value = zdajLokalno();
  try {
    const parkirisca = await (await fetch("/api/parkirisca")).json();
    $("parkirisce").replaceChildren(...parkirisca.map((p) => { const o = element("option", `${p.ime} (${p.mest} mest)`); o.value = p.id; return o; }));
    (await (await fetch("/api/dnevnik")).json()).reverse().forEach((s) => { zapisiVDnevnik(s); if (s.tip === "obracun") dodajObracun(s); });
  } catch { /* stran deluje tudi brez tega */ }
  $("obrazec").addEventListener("submit", async (e) => {
    e.preventDefault();
    if (await poslji("/api/prihod", { parkirisce: $("parkirisce").value, registrska: $("registrska").value, cas: $("cas").value }, $("gumb"))) {
      $("registrska").value = "";
    }
    $("gumb").disabled = false;
  });
  povezi();
});
