"use strict";
/* The menu, the memory, and Ronron: one field to ask, to decide something new, or to say what the team knows.
   Loaded after app.js, whose functions it uses. */

/* ---------- two styles, one house ---------- */

function dress(name) {
  document.body.dataset.style = name;
  text("style", name === "sobre" ? "Style graphique" : "Style sobre");
  try { localStorage.setItem("style", name); } catch { /* private mode */ }
  Ronron.draw();
  if (state.id) show(current()); else if (state.list.length === 0) show(null);
}
$("style").addEventListener("click", () => dress(document.body.dataset.style === "sobre" ? "graphique" : "sobre"));

function busy(on) { Ronron.work(on); document.body.classList.toggle("cherche", on); }

/* ---------- the menu ---------- */

const STATUS = { proposed: "À décider", rejected: "Refusé" };
function brief(p) {
  const d = dates(p);
  if (p.kind === "quantity") return [`${num(p.value)} ${p.spec.unit}`, p.spec.part ? `${p.spec.part}, ${d.span}` : d.span];
  if (p.kind === "window") {
    const s = new Date(p.start_utc.replace("Z", ":00Z")), e = new Date(p.end_utc.replace("Z", ":00Z"));
    return [`${d.hour(s)} à ${d.hour(e)}`, d.day(s)];
  }
  return [p.act ? "Agir" : "Ne pas agir", d.span];
}

function menu() {
  const list = $("liste"), old = new Map([...list.children].map((li) => [li.dataset.id, li]));
  list.replaceChildren(...state.list.map((p) => {
    const li = old.get(p.id) || document.createElement("li"), [what, when] = brief(p);
    const b = document.createElement("button"), strong = document.createElement("strong"), day = document.createElement("span"), where = document.createElement("em");
    li.dataset.id = p.id; li.dataset.status = p.status === "proposed" ? "attend" : p.status === "rejected" ? "refus" : "fait";
    b.type = "button"; strong.textContent = what; day.textContent = when; where.textContent = (STATUS[p.status] || "Accepté") + (p.context ? ", corrigé par l'équipe" : "");
    b.append(strong, day, where);
    if (p.id === state.id) b.setAttribute("aria-current", "true");
    b.onclick = () => { show(state.list.find((q) => q.id === p.id), true); };
    li.replaceChildren(b);
    return li;
  }));
}

function tab(name) {
  document.body.dataset.vue = name;
  for (const b of document.querySelectorAll("#onglets button")) b.setAttribute("aria-selected", String(b.dataset.vue === name));
  $("scene").hidden = name !== "decider"; $("memo").hidden = name !== "memo"; $("raisons").hidden = name !== "pourquoi";
  if (name === "pourquoi") why();
  ideas();
  if (name === "memo") { figures(); share(current()); }
  const bikes = !!current()?.spec.series_sql.includes("paris_bike"); for (const id of ["lecons", "histoires", "rejoues"]) $(id).hidden = !bikes; // these lessons are about the bikes of the example
  if (name === "memo" && bikes) remember();
}
for (const b of document.querySelectorAll("#onglets button")) b.addEventListener("click", () => tab(b.dataset.vue));

/* ---------- one line at a time from the agent ---------- */

async function* lines(path, body) {
  const file = body instanceof Blob;
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": file ? "application/octet-stream" : "application/json" }, body: file ? body : JSON.stringify(body) });
  if (!r.ok) throw new Error(r.status === 409 ? "Je finis d'abord ma réponse." : file ? (await r.json()).error : "");
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (let m; !(m = await reader.read()).done;) {
    const parts = (rest + m.value).split("\n");
    rest = parts.pop();
    for (const p of parts) if (p) yield JSON.parse(p);
  }
}

/* ---------- talking ---------- */

const STEPS = { data: "Je lis tes données.", think: "Je réfléchis.", forecast: "Je regarde les mille futurs.", read: "Je lis le message de l'équipe.",
  compare: "Je cherche des jours comparables.", decide: "Je prépare une proposition." };
const parole = (said, asked = "") => { text("dit", said); text("demande", asked); };
const grow = () => { const t = $("phrase"); t.rows = Math.min(5, t.value.split("\n").length); };

/* Another number of the same data, asked in full. */
const another = (what) => {
  const s = current().chart.step_seconds, en = document.documentElement.lang === "en";
  return en ? `How many ${what} for the next ${s < DAY ? "24 hours" : s < 6 * DAY ? "7 days" : "4 weeks"}?` : `Combien de ${what} prévoir pour les ${s < DAY ? "24 prochaines heures" : s < 6 * DAY ? "7 prochains jours" : "4 prochaines semaines"} ?`;
};

/* After a refusal, the same proposal can come back. */
async function backAgain(p) {
  try { const [r, d] = await api("/api/again", { id: p.id, operator: state.operator || "" }); if (!r.ok) throw new Error(); await load(); state.list.forEach((q) => state.seen.add(q.id)); show(state.list.find((q) => q.id === d.id), true); parole("Elle est de nouveau à décider."); ideas(); }
  catch { parole("Je n'ai pas pu la remettre. Ouvre la page depuis le Mac."); }
}

/* What can be said now, from what is on the page. */
function ideas() {
  const p = current(), box = $("idees"), out = document.body.dataset.vue === "memo" ? ["Que faut-il retenir ?"] : [];
  if (Ronron.busy) return box.replaceChildren();
  if (!out.length && p?.kind === "quantity" && p.status === "proposed") {
    if (!p.context && /paris_bike|croissants/.test(p.spec.series_sql)) out.push("Demain c'est férié.");
    else if (p.spec.cost_under === p.spec.cost_over) out.push("En manquer, c'est pire.", "En avoir trop, c'est pire.");
    if (p.spec.parts && out.length < 2) out.push(`Et pour ${p.spec.parts[0]} ?`);
    if (p.spec.others && out.length < 2) out.push(`Et ${p.spec.others[0]} ?`);
    if (out.length < 2 && document.body.dataset.vue === "decider") out.push(`Pourquoi ${num(p.value)} ?`);
  }
  if (p?.status === "rejected") out.push("Changer d'avis");
  if (out.length < 2 && p?.kind === "quantity" && p.chart.step_seconds < DAY) out.push(`Combien ${/^[aeiouyhéèêâîô]/i.test(p.spec.unit) ? "d'" : "de "}${p.spec.unit} dans les 7 prochains jours ?`);
  box.replaceChildren(...out.map((t) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = t; b.onclick = () => (t === "Changer d'avis" ? backAgain(p) : /^(Pourquoi|Why) /.test(t) ? tab("pourquoi") : say(p?.spec.others?.some((o) => t === `Et ${o} ?`) ? another(t.slice(3, -2)) : b.textContent)); // its steps are already here
    return b;
  }));
}

async function say(words, file = null) {
  words = words.trim();
  if (!words || Ronron.busy || $("envoi-phrase").disabled) return;
  const send = $("envoi-phrase");
  send.disabled = true; $("phrase").value = ""; grow(); $("idees").replaceChildren();
  parole(file ? STEPS.data : STEPS.think, words); busy(true);
  try {
    let end = null;
    for await (const x of file ? lines(`/api/data?name=${encodeURIComponent(file.name)}`, file) : lines("/api/ask", { id: state.id || "", text: words })) {
      if (x.step) { parole(STEPS[x.step] || STEPS.think, words); Ronron.step(x.step === "data" ? "read" : x.step); }
      if (x.doing || x.done) follow(x.doing || x.done);
      if (x.end) end = x.end;
    }
    if (!end) throw new Error("");
    const seen = live; live = null;
    if (end.do === "proposed") {
      await load(); state.list.forEach((p) => state.seen.add(p.id));
      const p = state.list.find((q) => q.id === end.id), before = p.context?.before?.value;
      tab("decider"); show(p, true);
      parole(end.data ? `J'ai compris : ${end.data}. Qu'est-ce qui est pire : en manquer, ou en avoir trop ?` : before === undefined ? "Voici ma proposition. C'est toi qui décides." : `Je passe de ${num(before)} à ${num(p.value)}. C'est toi qui décides.`, words);
    } else { parole(end.text, words); if (seen && document.body.dataset.vue === "pourquoi") tab("decider"); }
  } catch (e) { live = null; parole(e.message || "Je n'ai pas pu répondre. Rien n'a changé.", words); }
  finally { send.disabled = false; busy(false); ideas(); }
}
$("parler").addEventListener("submit", (e) => { e.preventDefault(); say($("phrase").value); });
$("phrase").addEventListener("input", grow);
$("phrase").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey) return;
  e.preventDefault();
  if (!e.isComposing && e.keyCode !== 229) $("parler").requestSubmit();
});

/* ---------- new data: a file dropped anywhere, or chosen ---------- */

const take = (file) => { if (file) say(file.name, file); };
$("fichier").addEventListener("change", (e) => { take(e.target.files[0]); e.target.value = ""; });
addEventListener("dragover", (e) => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); $("depot").hidden = false; } });
addEventListener("dragleave", (e) => { if (!e.relatedTarget) $("depot").hidden = true; });
addEventListener("drop", (e) => { e.preventDefault(); $("depot").hidden = true; take(e.dataTransfer.files[0]); });

/* ---------- the memory ---------- */

const make = (tag, cls, ...kids) => { const e = document.createElement(tag); if (cls) e.className = cls; e.append(...kids.filter((k) => k != null)); return e; };
let remembered = "";

function sheet(s) {
  const body = make("p");
  const at = s.quote ? s.text.replace(/’/g, "'").indexOf(s.quote) : -1;
  if (at >= 0) body.append(s.text.slice(0, at), make("mark", "", s.text.slice(at, at + s.quote.length)), s.text.slice(at + s.quote.length)); else body.textContent = s.text;
  return make("li", `fiche ${s.kind}`, make("h3", "", s.title), body,
    s.days ? make("ul", "", ...s.days.map((d) => make("li", "", `${d.label} : ${d.share} %`))) : null);
}

async function remember() {
  const key = state.list.map((p) => p.id + p.status).join();
  if (key === remembered || Ronron.busy) return;
  if (!remembered) $("lecons").replaceChildren(make("li", "attente", "Je relis nos décisions."));
  busy(true); Ronron.step("read");
  try {
    for await (const x of lines("/api/memo", {})) {
      if (x.stories) {
        $("histoires").replaceChildren(...x.stories.filter((s) => s.sheets.length > 2).slice(0, 4).map((s) => make("article", "", make("h2", "", s.value == null ? s.decision : `${num(s.value)} ${s.unit}, ${s.day}`), make("ol", "", ...s.sheets.map(sheet)))));
        const top = Math.max(1, ...x.replayed.flatMap((r) => [r.forecast, r.counted]));
        $("rejoues").replaceChildren(...x.replayed.map((r) => {
          const row = make("li", r.helped ? "aide" : "trompe", make("strong", "", r.label), make("i", "barre"), make("span", "", `prévu ${num(r.corrected)}, compté ${num(r.counted)}`));
          row.dataset.id = r.id; row.style.setProperty("--prevu", r.corrected / top); row.style.setProperty("--compte", r.counted / top);
          return row;
        }));
      }
      if (x.lessons) {
        remembered = key;
        $("lecons").replaceChildren(...x.lessons.map((l) => make("li", "", make("h2", "", l.title), make("p", "", l.text))));
        if (!x.lessons.length) $("lecons").replaceChildren(make("li", "attente", "Rien à retenir pour l'instant. Prends une décision, je compare avec ce qui se passe."));
      }
    }
  } catch { $("lecons").replaceChildren(make("li", "attente", "Je n'ai pas pu relire nos décisions. Réessaie.")); }
  finally { busy(false); }
  if ($("lecons").textContent === "Je relis nos décisions.") $("lecons").replaceChildren(make("li", "attente", "Je n'ai pas pu relire nos décisions. Rouvre le mémo."));
}

/* ---------- start ---------- */

$("chat").addEventListener("dblclick", () => { if (current()) { tab("decider"); opening(); } }); // the opening again, for a room

try { document.body.dataset.style = localStorage.getItem("style") || "sobre"; } catch { /* private mode */ }
text("style", document.body.dataset.style === "sobre" ? "Style graphique" : "Style sobre");
parole("Dis-moi ce que l'équipe sait, ou pose une question.");
