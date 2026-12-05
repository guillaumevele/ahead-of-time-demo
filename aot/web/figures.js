"use strict";
/* The figures to keep: three possible futures and what the decision would give in each, the detail, the decisions taken.
   Everything comes from the proposal on the page; the file to download holds the same rows. */

function moments(p) {
  const { levels, quantiles, time } = p.chart.future, s = p.chart.step_seconds, f = (o) => new Intl.DateTimeFormat(document.documentElement.lang === "en" ? "en-GB" : "fr-FR", { timeZone: s >= DAY ? "UTC" : "Europe/Paris", ...o });
  const name = s < DAY ? f({ ...(time.length > 24 && { weekday: "short" }), hour: "numeric" }) : f({ weekday: "long", day: "numeric", month: s > DAY ? "short" : undefined });
  const k = (l) => levels.reduce((b, v, i) => (Math.abs(v - l) < Math.abs(levels[b] - l) ? i : b), 0), [a, b, c] = [k(0.1), k(0.5), k(0.9)];
  return time.map((t, i) => ({ t, name: name.format(new Date(t)).replace(/\b0(?=\d\s*h)/, ""), before: p.chart.same_time_last_week?.[i], low: quantiles[i][a], mid: quantiles[i][b], high: quantiles[i][c] }));
}

/* Three piles on one floor. Blue: enough. Orange: what would be missing. Empty: what would be left. */
function piles(values, ours) {
  const COLS = 26, GAP = 4, most = Math.max(...values, ours || 0), each = [1, 2, 5].flatMap((k) => [1, 10, 100, 1e3, 1e4, 1e5, 1e6].map((t) => k * t)).sort((a, b) => a - b).find((k) => most / k <= COLS * 9) || 1;
  const high = Math.ceil(most / each / COLS), cells = [];
  values.forEach((v, j) => {
    const n = Math.round(v / each), d = ours === null ? n : Math.round(ours / each);
    for (let i = 0; i < Math.max(n, d); i++) cells.push(`<rect x="${j * (COLS + GAP) + (i % COLS) + 0.06}" y="${high - 1 - Math.floor(i / COLS) + 0.06}" width=".88" height=".88" class="${i >= n ? "reste" : i >= d ? "manque" : "va"}"/>`);
  });
  const svg = $("piles"); svg.setAttribute("viewBox", `0 0 ${3 * COLS + 2 * GAP} ${high}`); svg.innerHTML = cells.join("");
  return each;
}

function figures() {
  const p = current(), m = state.model; $("chiffres").hidden = !p || !m;
  if (!p || !m) return;
  const ends = m.mode === "slot" ? m.futures.map((f) => m.mean(f, m.value)) : m.end, sorted = [...ends].sort((x, y) => x - y), unit = p.spec.unit, total = p.kind === "quantity";
  const three = [["calme", 0.1], ["normale", 0.5], ["forte", 0.9]].map(([name, u]) => [name, at(sorted, u)]), ours = total ? p.value : null;
  text("trois-titre", total ? `Si on en prépare ${num(p.value)}` : `Trois futurs possibles, en ${unit}`);
  const each = piles(three.map(([, v]) => v), ours);
  $("trois").replaceChildren(...three.map(([name, v]) => { const gap = total ? Math.round(p.value - v) : 0; return make("article", gap < 0 ? "manque" : "", make("p", "", `Et si c'est une journée ${name} ?`), make("strong", "", total ? (gap ? `Il en ${gap > 0 ? "resterait" : "manquerait"} ${num(Math.abs(gap))}` : "Juste ce qu'il faut") : num(v)), make("small", "", `${num(v)} ${unit}`)); }));
  $("piles").append(Object.assign(document.createElementNS("http://www.w3.org/2000/svg", "title"), { textContent: `1 carré = ${num(each)} ${unit}` })); text("carre-vaut", `1 carré = ${num(each)} ${unit}`);
  const rows = moments(p).filter((r) => r.high >= 0.5 || r.before > 0), top = Math.max(...rows.map((r) => r.high)), cell = (v) => make("td", "", v == null ? "" : num(v));
  const head = make("tr", "", ...["Quand", "Semaine d'avant", "Calme", "Probable", "Fort", ""].map((h) => make("th", "", h)));
  $("lignes").replaceChildren(make("thead", "", head), make("tbody", "", ...rows.map((r) => { const b = make("i"); b.style.setProperty("--v", r.mid / top); return make("tr", "", make("th", "", r.name), cell(r.before), cell(r.low), cell(r.mid), cell(r.high), make("td", "", b)); })));
  $("decidees").replaceChildren(...state.list.map((q) => { const [what, when] = brief(q), d = q.decided; return make("li", "", make("strong", "", what), make("span", "", when), make("em", "", d ? `${q.status === "rejected" ? "Refusé" : "Accepté"} par ${d.by}` : "À décider")); }));
}

/* One file a spreadsheet opens: the forecast of the decision on the page, then every decision. */
$("telecharge").addEventListener("click", () => {
  const p = current(), n = (v) => (v == null ? "" : String(Math.round(v * 100) / 100).replace(".", ",")), q = (s) => `"${String(s).replaceAll('"', '""')}"`;
  const lines = [["moment", ...["semaine d'avant", "calme", "probable", "fort"].map((h) => `${h} (${p.spec.unit})`)], ...moments(p).map((r) => [r.t, n(r.before), n(r.low), n(r.mid), n(r.high)]), [], ["decision", "periode", "etat", "par", "raison"],
    ...state.list.map((x) => { const [what, when] = brief(x); return [what, when, x.status === "proposed" ? "a decider" : x.status === "rejected" ? "refuse" : "accepte", x.decided?.by || "", x.decided?.reason || ""].map(q); })];
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿" + lines.map((l) => l.join(";")).join("\r\n")], { type: "text/csv;charset=utf-8" })); a.download = `chiffres-${p.chart.future.time[0].slice(0, 10)}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
});
