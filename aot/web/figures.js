"use strict";
/* The figures to keep: three possible futures and what the decision would give in each, the detail, the decisions taken.
   Everything comes from the proposal on the page; the file to download holds the same rows. */

function moments(p) {
  const s = p.chart.step_seconds, f = (o) => new Intl.DateTimeFormat("fr-FR", { timeZone: s >= DAY ? "UTC" : "Europe/Paris", ...o });
  const name = s < DAY ? f({ weekday: "short", hour: "numeric" }) : f({ weekday: "long", day: "numeric", month: s > DAY ? "short" : undefined });
  const { levels, quantiles, time } = p.chart.future, k = (l) => levels.reduce((b, v, i) => (Math.abs(v - l) < Math.abs(levels[b] - l) ? i : b), 0), [a, b, c] = [k(0.1), k(0.5), k(0.9)];
  return time.map((t, i) => ({ t, name: name.format(new Date(t)).replace(/\b0(?=\d\s*h)/, ""), before: p.chart.same_time_last_week?.[i], low: quantiles[i][a], mid: quantiles[i][b], high: quantiles[i][c] }));
}

function figures() {
  const p = current(), m = state.model; $("chiffres").hidden = !p || !m;
  if (!p || !m) return;
  const ends = m.mode === "slot" ? m.futures.map((f) => m.mean(f, m.value)) : m.end, sorted = [...ends].sort((x, y) => x - y), unit = p.spec.unit, total = p.kind === "quantity";
  const cards = [["Calme", 0.1, "une fois sur dix, ce sera moins"], ["Probable", 0.5, "autant de chances au-dessus qu'en dessous"], ["Fort", 0.9, "une fois sur dix, ce sera plus"]].map(([title, u, what]) => {
    const v = at(sorted, u), gap = Math.round(p.value - v);
    return make("article", title.toLowerCase(), make("h2", "", title), make("strong", "", num(v)), make("p", "", what), total ? make("p", "effet", gap === 0 ? "Notre décision tombe juste." : `Avec ${num(p.value)}, il en ${gap > 0 ? "resterait" : "manquerait"} ${num(Math.abs(gap))}.`) : "");
  });
  text("trois-titre", `Trois futurs possibles, en ${unit}`); $("trois").replaceChildren(...cards);
  const rows = moments(p), top = Math.max(...rows.map((r) => r.high)), cell = (v) => make("td", "", v == null ? "" : num(v));
  const head = make("tr", "", ...["Quand", "Semaine d'avant", "Calme", "Probable", "Fort", ""].map((h) => make("th", "", h)));
  $("lignes").replaceChildren(make("thead", "", head), make("tbody", "", ...rows.map((r) => { const b = make("i"); b.style.setProperty("--v", r.mid / top); return make("tr", "", make("th", "", r.name), cell(r.before), cell(r.low), cell(r.mid), cell(r.high), make("td", "", b)); })));
  $("decidees").replaceChildren(...state.list.map((q) => { const [what, when] = brief(q), d = q.decided; return make("li", "", make("strong", "", what), make("span", "", when), make("em", "", d ? `${q.status === "rejected" ? "Refusé" : "Accepté"} par ${d.by}` : "À décider")); }));
}

/* One file a spreadsheet opens: the forecast of the decision on the page, then every decision. */
$("telecharge").addEventListener("click", () => {
  const p = current(), n = (v) => (v == null ? "" : String(Math.round(v * 100) / 100).replace(".", ",")), q = (s) => `"${String(s).replaceAll('"', '""')}"`;
  const lines = [["moment", "semaine d'avant", "calme", "probable", "fort"], ...moments(p).map((r) => [r.t, n(r.before), n(r.low), n(r.mid), n(r.high)]), [], ["decision", "periode", "etat", "par", "raison"],
    ...state.list.map((x) => { const [what, when] = brief(x); return [what, when, x.status === "proposed" ? "a decider" : x.status === "rejected" ? "refuse" : "accepte", x.decided?.by || "", x.decided?.reason || ""].map(q); })];
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob(["﻿" + lines.map((l) => l.join(";")).join("\r\n")], { type: "text/csv;charset=utf-8" })); a.download = `chiffres-${p.chart.future.time[0].slice(0, 10)}.csv`; a.click(); setTimeout(() => URL.revokeObjectURL(a.href), 4000);
});
