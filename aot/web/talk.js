"use strict";
/* The menu, the memory, and Ronron: one field to ask, to decide something new, or to say what the team knows.
   Loaded after app.js, whose functions it uses. */

/* ---------- Ronron: a cat made of squares ---------- */

const CAT = [
  "...oo........oo.........", "...oro......oro.........", "...orrooddoorro.........", "..ooooooddoooooo........", "..oooooooooooooo........",
  "..ookkooooookkoo........", "..ookkooooookkoo........", "..oollllrrlllloo........", "..ooolllkklllooo........", "...oooollllooooo........",
  "..bbbbbbbbbbbbbb......oo", ".oobbbbbbbbbbbboo.....oo", ".oooooobbbboooooo.....do", "ooddoooobboooooddo....oo", "oooooollllllooooooo...do",
  "ooddolllllllloodddo..ooo", "oooollllllllllooooooooo.", "ooddllllllllllooddoooo..", "oooollllllllllooooooo...", ".ooolllooooolllooooo....", "..lllloo..oollll........",
];
const FUR = { o: "#ff9a2e", d: "#f2661a", l: "#ffd9a0", k: "#1d1d1f", b: "#ffffff", r: "#ff6b6b" };

/* look: "open", "shut", "left" or "right"; tail: one square higher every other step. */
function drawCat(look = "open", tail = 0) {
  const c = $("ronron"), g = c.getContext("2d"), dpr = Math.min(devicePixelRatio || 1, 2), s = Math.floor(c.clientWidth / CAT[0].length);
  if (!s) return;
  c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0);
  CAT.forEach((row, y) => [...row].forEach((k, x) => {
    let color = k;
    if ((y === 5 || y === 6) && x > 2 && x < 15) { // the eyes move, the rest of the face does not
      const eye = CAT[y][x - (look === "right") + (look === "left")] === "k";
      color = look === "shut" ? (y === 6 && CAT[6][x] === "k" ? "k" : "o") : eye ? "k" : "o";
    }
    if (!FUR[color]) return;
    g.fillStyle = FUR[color];
    g.fillRect(x * s, (y + 1 - (tail && x > 19 ? 1 : 0)) * s, s, s);
  }));
}

let walk = null;
function busy(on) {
  clearInterval(walk); walk = null;
  if (on && !still.matches) { let i = 0; walk = setInterval(() => { i++; drawCat(["left", "open", "right", "open"][i % 4], i % 2); }, 260); }
  drawCat(on ? "right" : "open");
  document.body.classList.toggle("cherche", on);
}
function blink() { if (!walk) { drawCat("shut"); setTimeout(() => { if (!walk) drawCat(); }, 160); } }

/* ---------- the menu ---------- */

const STATUS = { proposed: "À décider", rejected: "Refusé" };
function brief(p) {
  const d = dates(p);
  if (p.kind === "quantity") return [`${num(p.value)} ${p.spec.unit}`, d.span];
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
    b.onclick = () => { tab("decider"); show(state.list.find((q) => q.id === p.id), true); };
    li.replaceChildren(b);
    return li;
  }));
}

function tab(name) {
  document.body.dataset.vue = name;
  for (const b of document.querySelectorAll("#onglets button")) b.setAttribute("aria-selected", String(b.dataset.vue === name));
  $("scene").hidden = name !== "decider"; $("memo").hidden = name !== "memo";
  if (name === "memo") remember();
}
for (const b of document.querySelectorAll("#onglets button")) b.addEventListener("click", () => tab(b.dataset.vue));

/* ---------- one line at a time from the agent ---------- */

async function* lines(path, body) {
  const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  if (!r.ok) throw new Error(r.status === 409 ? "Je finis d'abord ma réponse." : "");
  const reader = r.body.pipeThrough(new TextDecoderStream()).getReader();
  let rest = "";
  for (let m; !(m = await reader.read()).done;) {
    const parts = (rest + m.value).split("\n");
    rest = parts.pop();
    for (const p of parts) if (p) yield JSON.parse(p);
  }
}

/* ---------- talking ---------- */

const STEPS = { think: "Je réfléchis.", forecast: "Je regarde les mille futurs.", read: "Je lis le message de l'équipe.",
  compare: "Je cherche des jours comparables.", decide: "Je prépare une proposition." };
const parole = (said, asked = "") => { text("dit", said); text("demande", asked); };
const grow = () => { const t = $("phrase"); t.rows = Math.min(5, t.value.split("\n").length); };

/* What can be said now, from what is on the page. */
function ideas() {
  const p = current(), box = $("idees"), out = [];
  if (p?.kind === "quantity" && p.status === "proposed") {
    if (!p.context) out.push("Demain c'est férié.");
    out.push(`Pourquoi ${num(p.value)} ?`);
  }
  if (out.length < 2) out.push("Combien de vélos dans les 7 prochains jours ?");
  box.replaceChildren(...out.map((t) => {
    const b = document.createElement("button");
    b.type = "button"; b.textContent = t; b.onclick = () => say(t);
    return b;
  }));
}

async function say(words) {
  words = words.trim();
  if (!words || walk || $("envoi-phrase").disabled) return;
  const send = $("envoi-phrase");
  send.disabled = true; $("phrase").value = ""; grow(); $("idees").replaceChildren();
  parole(STEPS.think, words); busy(true);
  try {
    let end = null;
    for await (const x of lines("/api/ask", { id: state.id || "", text: words })) {
      if (x.step) parole(STEPS[x.step] || STEPS.think, words);
      if (x.end) end = x.end;
    }
    if (!end) throw new Error("");
    if (end.do === "proposed") {
      await load(); state.list.forEach((p) => state.seen.add(p.id));
      const p = state.list.find((q) => q.id === end.id), before = p.context?.before?.value;
      tab("decider"); show(p, true);
      parole(before === undefined ? "Voici ma proposition. C'est toi qui décides." : `Je passe de ${num(before)} à ${num(p.value)}. C'est toi qui décides.`, words);
    } else parole(end.text, words);
  } catch (e) { parole(e.message || "Je n'ai pas pu répondre. Rien n'a changé.", words); }
  finally { send.disabled = false; busy(false); ideas(); }
}
$("parler").addEventListener("submit", (e) => { e.preventDefault(); say($("phrase").value); });
$("phrase").addEventListener("input", grow);
$("phrase").addEventListener("keydown", (e) => {
  if (e.key !== "Enter" || e.shiftKey) return;
  e.preventDefault();
  if (!e.isComposing && e.keyCode !== 229) $("parler").requestSubmit();
});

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
  if (key === remembered || walk) return;
  if (!remembered) $("lecons").replaceChildren(make("li", "attente", "Je relis nos décisions."));
  busy(true);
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
}

/* ---------- start ---------- */

$("ronron").addEventListener("pointerenter", blink);
new ResizeObserver(() => drawCat(walk ? "right" : "open")).observe($("ronron"));
parole("Dis-moi ce que l'équipe sait, ou pose une question.");
