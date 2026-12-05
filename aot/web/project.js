"use strict";
/* The envelope: a name, a colour, a cat. Any subject gets its own identity in one gesture, kept on the Mac and seen on every screen. */

const COLOURS = ["#2338d9", "#0b6b4f", "#b3195b", "#6a1fc7", "#8a3b00", "#10173a"];
const COATS = { roux: ["#ff8005", "#ff6d20", "#fa5314"], noir: ["#3a3f5c", "#2c3049", "#1c1f33"], gris: ["#a9b0c4", "#949cb4", "#7a839e"], creme: ["#f7c98b", "#efb56b", "#d99a4e"] };
const DEFAULT = { name: "", colour: COLOURS[0], coat: "roux" };
let project = { ...DEFAULT };

const parts = (hex) => [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16));
const hex = (c) => `#${c.map((v) => Math.round(v).toString(16).padStart(2, "0")).join("")}`;
const mix = (a, b, t) => hex(parts(a).map((v, i) => v + (parts(b)[i] - v) * t));
const light = (h) => parts(h).map((v) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; }).reduce((t, v, i) => t + v * [0.2126, 0.7152, 0.0722][i], 0);
const readable = (h) => { let c = h; while (1.05 / (light(c) + 0.05) < 4.6) c = mix(c, "#000000", 0.08); return c; }; // white words stay readable on it

function wear(p) {
  project = { ...DEFAULT, ...p };
  const c = readable(project.colour), s = document.documentElement.style;
  for (const [k, v] of Object.entries({ "--marque": c, "--marque-fort": mix(c, "#000000", 0.2), "--marque-loin": mix(c, "#ffffff", 0.66) })) s.setProperty(k, v);
  Ronron.coat(COATS[project.coat] || COATS.roux);
  text("p-nom", project.name); $("p-nom").hidden = !project.name; document.title = project.name || document.title;
  if (state.model) { G = null; paint(); }
}

$("habiller").addEventListener("click", () => {
  const before = { ...project }, set = (k, v) => { wear({ ...project, [k]: v }); choices(); };
  const choices = () => {
    $("p-couleurs").replaceChildren(...COLOURS.map((c) => { const b = make("button"); b.type = "button"; b.style.background = c; b.setAttribute("aria-label", c); b.setAttribute("aria-pressed", String(c === project.colour)); b.onclick = () => set("colour", c); return b; }));
    $("p-chats").replaceChildren(...Object.entries(COATS).map(([k, c]) => { const b = make("button", "", ...c.map((v) => { const i = make("i"); i.style.background = v; return i; })); b.type = "button"; b.setAttribute("aria-label", k); b.setAttribute("aria-pressed", String(k === project.coat)); b.onclick = () => set("coat", k); return b; }));
    $("p-libre").value = project.colour;
  };
  $("p-titre").value = project.name; choices(); $("projet").showModal();
  $("p-titre").oninput = () => wear({ ...project, name: $("p-titre").value.trim() });
  $("p-libre").oninput = () => set("colour", $("p-libre").value);
  $("p-annule").onclick = () => { wear(before); $("projet").close(); };
  $("p-garde").onclick = async () => { $("projet").close(); try { const [r] = await api("/api/project", project); if (!r.ok) throw new Error(); } catch { parole("Je garde ces couleurs ici seulement. Ouvre la page depuis le Mac pour les garder partout."); } };
});
