"use strict";
/* The envelope: a name, a colour, a cat, and its own data. Another subject is another project, one gesture away.
   Everything is kept on the Mac and seen on every screen. */

const COLOURS = ["#2338d9", "#0b6b4f", "#b3195b", "#6a1fc7", "#8a3b00", "#10173a"];
const COATS = { roux: ["#ff8005", "#ff6d20", "#fa5314"], noir: ["#3a3f5c", "#2c3049", "#1c1f33"], gris: ["#a9b0c4", "#949cb4", "#7a839e"], creme: ["#f7c98b", "#efb56b", "#d99a4e"] };
const DEFAULT = { name: "", colour: COLOURS[0], coat: "roux" };
let project = { ...DEFAULT };

const parts = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const hex = (c) => `#${c.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
const mix = (a, b, t) => hex(parts(a).map((v, i) => v + (parts(b)[i] - v) * t));
const light = (h) => parts(h).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((t, v, i) => t + v * [0.2126, 0.7152, 0.0722][i], 0);
const readable = (h) => { let c = h; while (1.05 / (light(c) + 0.05) < 4.6) c = mix(c, "#000000", 0.08); return c; }; // white words stay readable on it

const called = (p) => p.name || (p.id === "exemple" ? "Croissants" : "Sans nom");

function wear(p) {
  project = { ...DEFAULT, ...p };
  const c = readable(project.colour), s = document.documentElement.style;
  for (const [k, v] of Object.entries({ "--marque": c, "--marque-fort": mix(c, "#000000", 0.2), "--marque-loin": mix(c, "#ffffff", 0.66) })) s.setProperty(k, v);
  Ronron.coat(COATS[project.coat] || COATS.roux);
  text("p-texte", called(project)); if (project.name) document.title = project.name;
  if (state.model) { G = null; paint(); }
}

$("habiller").addEventListener("click", () => {
  const before = { ...project }, worn = document.body.dataset.style, set = (k, v) => { wear({ ...project, [k]: v }); choices(); };
  const choices = () => {
    $("p-couleurs").replaceChildren(...COLOURS.map((c) => { const b = make("button"); b.type = "button"; b.style.background = c; b.setAttribute("aria-label", c); b.setAttribute("aria-pressed", String(c === project.colour)); b.onclick = () => set("colour", c); return b; }));
    $("p-chats").replaceChildren(...Object.entries(COATS).map(([k, c]) => { const b = make("button", "", ...c.map((v) => { const i = make("i"); i.style.background = v; return i; })); b.type = "button"; b.setAttribute("aria-label", k); b.setAttribute("aria-pressed", String(k === project.coat)); b.onclick = () => set("coat", k); return b; }));
    $("p-libre").value = project.colour;
    for (const b of $("p-styles").children) { b.setAttribute("aria-pressed", String(b.value === document.body.dataset.style)); b.onclick = () => { dress(b.value); choices(); }; }
  };
  $("p-titre").value = project.name; choices(); $("projet").showModal();
  $("p-titre").oninput = () => wear({ ...project, name: $("p-titre").value.trim() });
  $("p-libre").oninput = () => set("colour", $("p-libre").value);
  $("p-annule").onclick = () => { wear(before); if (worn !== document.body.dataset.style) dress(worn); $("projet").close(); };
  $("p-garde").onclick = () => { $("projet").close(); keep_look(); };
});
async function keep_look() { try { const [r] = await api("/api/project", project); if (!r.ok) throw new Error(); } catch { parole("Je garde ces couleurs ici seulement. Ouvre la page depuis le Mac pour les garder partout."); } }

/* ---------- several projects ---------- */

/* The cat of each project, on its colour. */
function portrait(p) {
  const [o, l, d] = COATS[p.coat] || COATS.roux, fur = { o, l, d }, rows = Ronron.HEAD;
  const all = [...rows.flatMap((row, y) => [...row].map((q, x) => [x, y, fur[q]])), [4, 3, "#16161f"], [6, 3, "#16161f"], [5, 4, "#16161f"]].filter((c) => c[2]);
  const b = make("i"); b.style.background = readable(p.colour || DEFAULT.colour);
  b.innerHTML = `<svg viewBox="0 0 13 8" aria-hidden="true">${all.map(([x, y, c]) => `<path fill="${c}" d="M${x + 1} ${y + 2}h1v1h-1z"/>`).join("")}</svg>`;
  return b;
}

$("p-nom").addEventListener("click", () => {
  $("ps-liste").replaceChildren(...state.projects.map((p) => {
    const b = make("button", "", portrait(p), make("strong", "", called(p)), make("span", "", p.about ? sentence(p.about) : "Pas encore de données"));
    b.type = "button"; if (p.id === state.project) b.setAttribute("aria-current", "true"); b.onclick = () => { $("projets").close(); if (p.id !== state.project) open_project({ id: p.id }); };
    return make("li", "", b);
  }));
  $("projets").showModal();
});
$("ps-ferme").addEventListener("click", () => $("projets").close());
$("ps-neuf").addEventListener("click", async () => { $("projets").close(); await fresh(); });

async function open_project(order) {
  try {
    const [r] = await api("/api/projects", order); if (!r.ok) throw new Error(r.status === 409 ? "Je finis d'abord ma réponse." : "Ouvre la page depuis le Mac pour changer de projet.");
    await load(); parole(state.list.length ? "Nous y revoilà. Dis-moi ce que l'équipe sait, ou pose une question." : "À toi : un fichier, un tableau copié, ou une requête."); return true;
  } catch (e) { parole(e.message || "Je n'ai pas pu changer de projet."); return false; }
}
/* A new one gets a colour and a cat that nobody has yet; the others stay as they are. */
function fresh() {
  const blank = state.projects.find((p) => p.id !== "exemple" && !p.name && !p.about); // one empty page is enough
  if (blank) return open_project({ id: blank.id });
  const free = (all, key) => all.find((v) => !state.projects.some((p) => (p[key] || DEFAULT[key]) === v)) || all[state.projects.length % all.length];
  return open_project({ name: "", colour: free(COLOURS, "colour"), coat: free(Object.keys(COATS), "coat") });
}
/* Its first data give it a name; the gear changes it. */
function christen(p) {
  if (project.name || !p?.spec.unit) return;
  wear({ ...project, name: sentence(p.spec.unit).slice(0, 24) }); keep_look();
}
