// Stran ostane odzivna tudi, ko strežniškega procesa ni: stanje se preverja v ozadju,
// iskanje pa se ob nedosegljivem strežniku samodejno ponovi (z odštevanjem), namesto da bi se ustavilo.

const $ = (id) => document.getElementById(id);
const eur = (x) => Number(x).toLocaleString("sl-SI", { style: "currency", currency: "EUR" });
let cakajoce = null;      // časovnik za samodejno ponovitev iskanja

function obvestilo(besedilo, vrsta = "") {
  $("obvestilo").textContent = besedilo;
  $("obvestilo").className = `obvestilo ${vrsta}`;
  $("obvestilo").hidden = !besedilo;
}

async function preveriStanje() {
  try {
    const s = await (await fetch("/api/stanje")).json();
    $("stanje").className = `stanje ${s.dosegljiv ? "ok" : "slabo"}`;
    $("stanje-besedilo").textContent = s.dosegljiv ? `strežnik povezan (PID ${s.pid}, ${s.ms} ms)` : "strežnik ni na voljo";
  } catch {
    $("stanje").className = "stanje slabo";
    $("stanje-besedilo").textContent = "aplikacija ni dosegljiva";
  }
}

async function osveziDnevnik() {
  try {
    const d = await (await fetch("/api/dnevnik")).json();
    $("dnevnik").tBodies[0].replaceChildren(...d.map((z) => {
      const tr = document.createElement("tr");
      [z.cas, `${z.tip}${z.id ? " (" + z.id + ")" : ""}`, z.ok ? "odgovor" : z.napaka, `${z.ms} ms`].forEach((t, i) => {
        const td = document.createElement("td"); td.textContent = t;
        if (i === 2) td.className = z.ok ? "ok" : "slabo-b";
        if (i === 3) td.className = "st";
        tr.append(td);
      });
      return tr;
    }));
  } catch { /* dnevnik ni nujen */ }
}

async function koordinate() {
  const v = $("cilj").value;
  if (v !== "moja") return v.split(",").map(Number);
  return new Promise((ok, ne) => navigator.geolocation.getCurrentPosition((p) => ok([p.coords.latitude, p.coords.longitude]), () => ne(new Error("Lokacije ni mogoče pridobiti."))));
}

function prikazi(r, c) {
  $("povzetek").textContent = `Plačljivih ur: ${r.placljivih_ur} (${r.placljivo}). Ocena = cena + čas hoje tja in nazaj (0,10 €/min), pri električnem avtu −1 € za polnilnico. Strežnik je računal ${r.trajanje_ms} ms.`;
  $("priporocila").tBodies[0].replaceChildren(...r.priporocila.map((p, i) => {
    const tr = document.createElement("tr");
    if (i === 0) tr.className = "prvo";
    [i + 1, p.ime + (p.mesta_ev ? ` (${p.mesta_ev} EV)` : ""), eur(p.cena_eur), `${p.pes_minut} min`, p.mesta, p.ocena.toFixed(2)].forEach((t, j) => {
      const td = document.createElement("td"); td.textContent = t; if (j >= 2) td.className = "st"; tr.append(td);
    });
    return tr;
  }));
  if (!r.priporocila.length) $("priporocila").tBodies[0].innerHTML = "<tr><td colspan='6'>Nobeno parkirišče ni dovolj blizu; povečaj največ hoje.</td></tr>";
  $("izlocena").textContent = r.izlocena.length ? "Predaleč: " + r.izlocena.map((p) => `${p.ime} (${p.pes_minut} min)`).join(", ") : "";
  const max = Math.max(...c.vrstice.map((v) => v.cena_eur), 0.01);
  $("cenik").replaceChildren(...c.vrstice.map((v) => {
    const d = document.createElement("div");
    d.className = "vrsta";
    d.innerHTML = "<span></span><div class='trak'></div><span class='st'></span>";
    d.children[0].textContent = `${v.ur} h`;
    d.children[1].style.width = `${(100 * v.cena_eur) / max}%`;
    d.children[2].textContent = eur(v.cena_eur);
    return d;
  }));
  $("rezultat").hidden = false;
}

async function isci(poskus = 1) {
  clearInterval(cakajoce);
  $("gumb").disabled = true;
  try {
    const [lat, lon] = await koordinate();
    const telo = { lat, lon, datum: $("datum").value, ura: $("ura").value, trajanje_ur: Number($("trajanje").value), max_pes_min: Number($("hoja").value), elektricni: $("ev").checked };
    const [o1, o2] = await Promise.all([
      fetch("/api/priporoci", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(telo) }),
      fetch(`/api/cenik-dneva?datum=${telo.datum}&ura=${telo.ura}`),
    ]);
    const [r, c] = [await o1.json(), await o2.json()];
    const napaka = !o1.ok ? r : !o2.ok ? c : null;
    if (napaka) {
      if (napaka.ponovi && poskus < 6) {
        // strežnik ni na voljo: stran deluje naprej, iskanje se ponovi samo
        let sekund = Math.min(2 * poskus, 10);
        obvestilo(`${napaka.napaka} Poskusim znova čez ${sekund} s (poskus ${poskus}/5) ...`, "cakam");
        cakajoce = setInterval(() => {
          sekund -= 1;
          if (sekund <= 0) { clearInterval(cakajoce); isci(poskus + 1); }
          else obvestilo(`${napaka.napaka} Poskusim znova čez ${sekund} s (poskus ${poskus}/5) ...`, "cakam");
        }, 1000);
        return;
      }
      throw new Error(napaka.ponovi ? `${napaka.napaka} Zaženi strežnik (py streznik.py) in poskusi znova.` : napaka.napaka);
    }
    obvestilo("");
    prikazi(r, c);
  } catch (e) {
    obvestilo(e.message, "slabo");
  } finally {
    $("gumb").disabled = false;
    osveziDnevnik();
    preveriStanje();
  }
}

document.addEventListener("DOMContentLoaded", () => {
  const zdaj = new Date();
  const p = (n) => String(n).padStart(2, "0");
  $("datum").value = `${zdaj.getFullYear()}-${p(zdaj.getMonth() + 1)}-${p(zdaj.getDate())}`;
  $("ura").value = `${p(zdaj.getHours())}:${p(zdaj.getMinutes())}`;
  $("obrazec").addEventListener("submit", (e) => { e.preventDefault(); isci(); });
  preveriStanje();
  osveziDnevnik();
  setInterval(preveriStanje, 3000);
});
