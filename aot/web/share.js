"use strict";
/* One total, several places. Towers of squares: move the total, and the squares go where they are needed most.
   Every place always has the same chance to have enough. */

const splitKey = (p) => `${state.project}:${p?.id}`;
const splits = new Map();
const sharing = new Set();

/* How much for each, when there are `total` to share: the same level of luck for all, found by halving. */
function allot(s, total) {
  const sum = (u) => s.parts.reduce((t, x) => t + quantile(x.totals, s.levels, u), 0);
  let a = 0.001, b = 0.999;
  for (let i = 0; i < 40; i++) { const u = (a + b) / 2; if (sum(u) < total) a = u; else b = u; }
  const u = (a + b) / 2, raw = s.parts.map((x) => quantile(x.totals, s.levels, u)), k = total / raw.reduce((t, v) => t + v, 0), want = raw.map((v) => v * k), out = want.map(Math.floor);
  [...want.keys()].sort((i, j) => want[j] - out[j] - (want[i] - out[i])).slice(0, Math.round(total) - out.reduce((t, v) => t + v, 0)).forEach((i) => out[i]++); // whole things, and nothing lost
  return { chance: u, parts: out };
}

function towers(s, p) {
  const COLS = 8, GAP = 5, n = s.parts.length, start = Math.round(p.value * (s.share || 1)), range = $("total"), most = Math.round(s.parts.reduce((t, x) => t + x.totals.at(-1), 0) * 1.05), tall = Math.max(...allot(s, most).parts);
  const each = [1, 2, 5].flatMap((k) => [1, 10, 100, 1e3, 1e4, 1e5, 1e6].map((t) => k * t)).sort((a, b) => a - b).find((k) => tall / k <= COLS * 13) || 1, rows = Math.ceil(tall / each / COLS);
  const svg = $("tours"); svg.setAttribute("viewBox", `0 0 ${n * COLS + (n - 1) * GAP} ${rows}`); svg.style.maxHeight = `${Math.min(34, rows * 2.4)}vh`;
  svg.innerHTML = s.parts.map((_, j) => Array.from({ length: COLS * rows }, (_, i) => `<rect data-p="${j}" x="${j * (COLS + GAP) + (i % COLS) + 0.06}" y="${rows - 1 - Math.floor(i / COLS) + 0.06}" width=".88" height=".88" style="transition-delay:${(i * 13) % 160}ms"/>`).join("")).join("");
  const cells = s.parts.map((_, j) => [...svg.querySelectorAll(`[data-p="${j}"]`)]);
  $("lieux").style.gridTemplateColumns = `repeat(${n}, ${COLS}fr)`; $("lieux").style.columnGap = `${(GAP / (n * COLS + (n - 1) * GAP)) * 100}%`;
  $("lieux").replaceChildren(...s.parts.map((x) => make("li", "", make("strong", "", ""), make("span", "", x.name), x.effect ? make("em", "", `${x.effect >= 1 ? "+" : "−"}${Math.abs(Math.round((x.effect - 1) * 100))} %`) : "")));
  range.min = 0; range.max = most; range.step = 1; range.value = start;
  const show = () => {
    const total = +range.value, a = allot(s, total);
    a.parts.forEach((v, j) => { const on = Math.round(v / each); cells[j].forEach((c, i) => c.classList.toggle("on", i < on)); $("lieux").children[j].firstChild.textContent = num(v); });
    text("a-partager", num(total)); const sure = Math.round(a.chance * 100); text("chance", sure < 1 ? "Presque aucune chance d'en avoir assez." : sure > 99 ? "Il en restera sûrement, partout." : `${sure} % de chances d'en avoir assez, partout pareil.`); range.style.setProperty("--v", total / most);
    $("comme-propose").hidden = total === start;
  };
  range.oninput = show; $("comme-propose").onclick = () => { range.value = start; show(); }; show();
}

async function prepare_split(p) { // quietly: the person can go on talking
  const key = splitKey(p);
  if (!splittable(p) || splits.has(key) || sharing.has(key)) return;
  sharing.add(key);
  try {
    for await (const x of lines("/api/share", { id: p.id })) {
      if (key !== splitKey(p)) return;
      if (x.end) splits.set(key, x.end.do === "share" ? x.end : null);
    }
  } catch { /* retry when the figures reopen */ }
  finally { sharing.delete(key); }
  if (document.body.dataset.vue !== "memo" || splitKey(current()) !== key) return;
  if (splits.has(key)) share(p);
  else $("partage").hidden = true; // an empty stream must not immediately start another request
}
const splittable = (p) => p?.kind === "quantity" && p.spec.parts?.length && p.spec.aggregate !== "max" && !p.spec.part;

function share(p) {
  const s = splits.get(splitKey(p)), can = splittable(p) && s !== null;
  $("partage").hidden = !can; if (!can) return;
  text("partage-titre", s ? `Combien pour chaque ${s.column.replaceAll("_", " ").toLowerCase()} ?` : "Combien pour chacun ? Je regarde chaque lieu.");
  $("partage-suite").hidden = !s;
  if (s) towers(s, p); else prepare_split(p);
}
