"use strict";
/* Why this result: every step of the agent, as it happens, and afterwards. One line each, with the figure it found;
   on the right, the proof: the query and its rows, the days compared, the words sent to the model and its answer. */

const seconds = (ms) => (ms === undefined ? "" : `${nf.format(Math.max(0.01, ms / 1000)).replace(/^0$/, "") || (ms / 1000).toFixed(2).replace(".", ",")} s`);
const sum = (a) => a.reduce((t, v) => t + v, 0);
const parsed = (s) => { try { return JSON.parse(s); } catch { return {}; } };
const pre = (s) => make("pre", "", s);
const bars = (rows, kind = "") => { // [name, value, shown]
  const top = Math.max(...rows.map((r) => r[1]), 1e-9);
  return make("ul", `barres ${kind}`, ...rows.map(([n, v, t]) => { const li = make("li", "", make("span", "", n), make("i"), make("b", "", t)); li.style.setProperty("--v", v / top); return li; }));
};

/* name of the step: who works, what is said during, then what was found. Returns [sentence, figure, proof, what it was looking for, what it means]. */
const WORK = {
  "mistral.sort": ["Mistral Medium", "Il lit ta phrase.", (s) => {
    const a = parsed(s.output);
    return [a.do === "note" ? "Il comprend que l'équipe sait quelque chose." : a.do === "decide" ? "Il comprend qu'il faut une nouvelle décision." : "Il cherche la réponse dans les chiffres calculés.", "", [["Sa réponse", pre(s.output)]], "Que veut la personne ?", a.do === "note" ? "Elle sait quelque chose que les chiffres ignorent." : a.do === "decide" ? "Il faut une nouvelle décision." : "Elle pose une question."];
  }],
  "clickhouse.condense": ["ClickHouse", "Il additionne toutes les lignes.", (s) => {
    const o = s.output, sql = o.sql.replace(/file\('[^']*'\)/, "ton_fichier").replace(/ (FROM|WHERE|GROUP BY|ORDER BY|AND) /g, "\n$1 ");
    return [`Il résume ${num(o.rows)} lignes.`, num(o.rows), [["Sa requête", pre(sql)]], `Que disent ces ${num(o.rows)} lignes ?`, `Résumées en ${nf.format(Math.round(o.query_ms / 100) / 10)} s.`.replace("en 0 s", "en moins d'une seconde")];
  }],
  "data.read": ["Tes données", "Je les lis.", (s) => {
    const o = s.output, table = make("table", "apercu", make("tr", "", ...o.head.columns.map((c, i) => make("th", i < 2 ? "ici" : "", c))), ...o.head.data.map((r) => make("tr", "", ...r.map((v, i) => make("td", i < 2 ? "ici" : "", i === 0 ? String(v).slice(0, 16).replace("T00:00", "").replace("T", " ") : String(v ?? "").slice(0, 18))))));
    return [`${sentence(o.about)}.`, num(o.rows), [[`${num(o.rows)} lignes. Les colonnes que je garde sont en jaune.`, table]], "De quoi parle ce fichier ?", `${sentence(o.unit)}, ${{ hour: "heure par heure", day: "jour par jour", week: "semaine par semaine" }[o.step]}.`];
  }],
  "data.explore": ["Les sujets possibles", "J'essaie ce qui peut se prévoir dans tes données.", (s) => {
    const t = s.output, list = make("div", "sujets", ...t.map((r) => { const b = make("button", "", make("strong", "", r.column.replaceAll("_", " ")), make("span", "", `${Math.abs(Math.round(r.gain * 100))} % ${r.gain >= 0 ? "d'erreur en moins" : "d'erreur en plus"}`)); b.type = "button"; b.onclick = () => say(another(r.column.replaceAll("_", " "))); return b; }));
    return [t.length ? "Le mieux prévu, comparé à recopier la semaine d'avant." : "Pas assez d'historique pour comparer.", t.length ? `${t[0].gain >= 0 ? "−" : "+"}${Math.abs(Math.round(t[0].gain * 100))} %` : "", t.length ? [["Touche un sujet pour l'essayer.", list]] : [], "Que peut-on prévoir avec ces données ?", t.length ? `Le plus sûr : ${t[0].column.replaceAll("_", " ")}.` : ""];
  }],
  "clickhouse.series": ["ClickHouse", "Il cherche les données.", (s, p) => {
    const o = s.output, day = new Date(o.sample[1][0]) - new Date(o.sample[0][0]), d = (t) => new Intl.DateTimeFormat("fr-FR", { day: "numeric", month: "long", year: "numeric" }).format(new Date(t));
    const last = bars(o.sample.map(([t, v]) => [new Date(t).toLocaleString("fr-FR", day < 864e5 ? { hour: "numeric" } : { weekday: "short", day: "numeric", month: "short" }), v, num(v)]));
    return [`Il lit ${num(o.points)} ${day < 864e5 ? "heures" : day < 6e8 ? "jours" : "semaines"}, jusqu'au ${d(o.last)}.`, num(o.points),
      o.sql ? [["Sa requête", pre(o.sql.replace(/ (FROM|WHERE|GROUP BY|ORDER BY|AND) /g, "\n$1 "))], [`${num(o.rows)} lignes, trouvées en ${o.query_ms} millièmes de seconde. Les dernières :`, last]] : [["Les dernières valeurs", last]],
      `Combien ${p ? `${/^[aeiouyhéèêâîô]/i.test(p.spec.unit) ? "d'" : "de "}${p.spec.unit}, ` : ""}${day < 864e5 ? "heure par heure" : day < 6e8 ? "jour par jour" : "semaine par semaine"} ?`, `${num(Math.round((o.points * day) / 864e5))} jours d'habitudes pour prévoir la suite.`];
  }],
  "timestral.forecast": ["Timestral", "Il dessine mille futurs.", (s, p) => {
    const t = s.output, mid = t.map((r) => r.q50), all = p?.kind !== "window" && p?.kind !== "threshold" && p?.spec?.aggregate !== "max";
    const total = num(all ? sum(mid) : Math.max(...mid));
    return [all ? "Il dessine mille futurs. Voici celui du milieu." : "Il dessine mille futurs. Voici la pointe du milieu.", total, [["Ce qu'il prévoit, moment par moment", bars(t.map((r) => { const d = new Date(r.time_utc.replace("Z", ":00Z")); return [t.length > 8 && t.length <= 48 ? `${d.getHours()} h` : d.toLocaleDateString("fr-FR", { weekday: "short", day: "numeric" }), r.q50, num(r.q50)]; }), "fines")]],
      "À quoi ressemblera la suite ?", `Environ ${total}${p ? ` ${p.spec.unit}` : ""}, si on vise le milieu.`];
  }],
  backtest: ["Le test", "Il cache des jours à Timestral, puis compare.", (s) => {
    const t = s.output; if (!t) return ["Pas assez d'historique pour tester.", "", [], "Cette prévision est-elle fiable ?", "On ne peut pas encore le dire."];
    const g = t.cost_gain ?? t.gain;
    return [`${t.cost_gain === undefined ? "L'erreur" : "Le coût"}, comparé à recopier la semaine d'avant.`, `${g >= 0 ? "−" : "+"}${Math.abs(Math.round(g * 100))} %`, [
      [`On a caché ${t.periods} périodes à Timestral. Son erreur moyenne :`, bars([["Timestral", t.error, num(t.error)], ["Recopier", t.copy_last_week_error, num(t.copy_last_week_error)]])], [`${Math.round(t.inside_80 * 100)} % des vraies valeurs étaient dans la zone prévue (80 % attendus).`]],
      "Cette prévision est-elle fiable ?", g >= 0 ? `Sur ${t.periods} périodes cachées, ${t.cost_gain === undefined ? "elle se trompe" : "elle aurait coûté"} ${Math.abs(Math.round(g * 100))} % de moins que l'habitude.` : "Pas encore : recopier la semaine d'avant fait mieux."];
  }],
  "team.note": ["L'équipe", "Je cherche des jours comparables.", (s) => {
    const o = s.output; if (o.unchanged) return [o.unchanged, "", [], "Ce que dit l'équipe change-t-il le chiffre ?", "Je ne change rien sans preuve."];
    return [`${o.past.length} jours comparables : ${Math.abs(Math.round((o.factor - 1) * 100))} % de ${o.factor < 1 ? "moins" : "plus"} que prévu.`, `× ${String(o.factor.toFixed(2)).replace(".", ",")}`, [["Ce que l'équipe a écrit", make("p", "", make("mark", "", o.quote))], ["Ce qui a été compté, par rapport à la prévision", bars(o.past.map((d) => [d.label, d.ratio, `${Math.round(d.ratio * 100)} %`]))]],
      "Ce que dit l'équipe change-t-il le chiffre ?", `Oui : on ${o.factor < 1 ? "retire" : "ajoute"} ${Math.abs(Math.round((o.factor - 1) * 100))} %, comme les fois d'avant.`];
  }],
  "cost.level": ["Le coût", "", (s) => {
    const { cost_under: u, cost_over: o } = s.input, k = Math.round(s.output.level * 100), r = Math.max(u, o) / Math.min(u, o);
    return [r === 1 ? "En manquer ou en avoir trop, c'est pareil : on vise le milieu." : `En ${u > o ? "manquer" : "avoir trop"} coûte ${num(r)} fois plus : on prévoit plus ${u > o ? "large" : "juste"}.`, s.output.value ? num(s.output.value) : `${k} %`, [["Si on se trompe, ça coûte", bars([["En manquer", u, String(u)], ["En avoir trop", o, String(o)]])], ["Alors on vise cette chance que ça suffise :", make("p", "grand", `${u} ÷ (${u} + ${o}) = ${k} %`)]],
      "Qu'est-ce qui coûte le plus cher ?", `${r === 1 ? "C'est pareil" : u > o ? "En manquer" : "En avoir trop"}${s.output.value ? `. Alors on prévoit ${num(s.output.value)}` : ""}.`];
  }],
  "mistral.chat": ["Mistral Large 4", "Il pèse tout ça, et choisit.", (s, p) => {
    const a = parsed(s.output), v = a.value !== undefined ? num(a.value) : a.act === undefined ? (a.start_utc || "") : a.act ? "Agir" : "Ne pas agir";
    return ["Il propose un chiffre, et dit pourquoi.", a.value !== undefined ? v : "", [["Sa raison", make("p", "", a.rationale || String(s.output))], ["", make("details", "", make("summary", "", "Voir ce qu'il a reçu"), pre((s.input || []).map((m) => m.content).join("\n\n")))]],
      "Quelle décision proposer ?", v ? `${v}${p && a.value !== undefined ? ` ${p.spec.unit}` : ""}.` : ""];
  }],
  "check-proposal": ["Le code", "Il refait le calcul.", (s, p) => {
    const o = s.output || {}; if (o.rejected) return ["Il refuse cette proposition.", "Non", [["", pre(o.rejected)]]];
    const v = o.reference?.value;
    return [v === undefined ? "Il vérifie que la proposition est possible." : "Il refait le calcul sans le modèle.", v === undefined ? "Oui" : num(v), [["Proposé, puis recalculé", bars([["Mistral", v ? v + (o.gap_vs_reference || 0) : 1, v ? num(v + (o.gap_vs_reference || 0)) : "Oui"], ["Le code", v || 1, v ? num(v) : "Oui"]])], ["Une proposition hors de la prévision est refusée."]],
      "Ce calcul est-il juste ?", v === undefined || Math.abs(o.gap_vs_reference || 0) <= Math.abs(v) * 0.005 ? "Oui, le code trouve la même chose." : `Presque : ${num(Math.abs(o.gap_vs_reference))} d'écart. La personne le voit avant de décider.`];
  }],
};

let live = null, chosenStep = null;
function person(p) {
  const d = p.decided;
  return ["Toi", d ? `${d.by} a dit ${p.status === "rejected" ? "non" : "oui"}.` : "Rien ne se passe sans toi.", d ? (p.status === "rejected" ? "Non" : "Oui") : "?", [["Ce que ClickHouse garde", bars([["Proposé", 1, new Date(p.proposed_at).toLocaleTimeString("fr-FR", { hour: "numeric", minute: "2-digit" })], ...(d ? [[p.status === "rejected" ? "Refusé" : "Accepté", 1, new Date(d.at).toLocaleTimeString("fr-FR", { hour: "numeric", minute: "2-digit" })]] : [])], "heures")],
    ...(p.trace_url ? [["", Object.assign(make("a", "lien", "La même trace dans Langfuse (avec ton compte)"), { href: p.trace_url, target: "_blank", rel: "noopener" })]] : [])],
    "Qui décide ?", d ? `${d.by}, et personne d'autre.` : "Toi. L'agent attend."];
}

function why() {
  const p = live ? null : current(), steps = live || p?.steps || [];
  text("quoi", live ? "Regarde-moi chercher." : p ? `Pourquoi ${brief(p)[0].replace(/^./, (c) => (p.kind === "quantity" ? c : c.toLowerCase()))} ?` : "");
  $("langfuse").hidden = !p?.trace_url; if (p?.trace_url) $("langfuse").href = p.trace_url;
  const rows = steps.filter((s) => WORK[s.name] && (live || s.name !== "mistral.sort")).map((s) => {
    const [who, during, found] = WORK[s.name], over = s.ms !== undefined;
    let r = [during, "", []]; if (over) try { r = found(s, p); } catch { r = ["C'est fait.", "", []]; }
    return { who, over, time: s.name === "clickhouse.series" ? s.output?.query_ms ?? s.ms : s.ms, say: r[0], big: r[1], proof: r[2], asks: r[3], so: r[4], name: s.name };
  });
  if (p) { const [who, say, big, proof, asks, so] = person(p); rows.push({ who, say, big, proof, asks, so, over: !!p.decided, name: "toi" }); }
  if (p && !steps.length) rows.unshift({ who: "L'agent", say: "Cette décision date d'avant : ses étapes n'ont pas été gardées ici.", big: "", proof: [], over: true, name: "vieux" });
  const now = live ? rows.findLastIndex((r) => r.proof.length) : rows.findIndex((r) => r.name === chosenStep), at = now < 0 ? Math.max(0, rows.findIndex((r) => r.name === "timestral.forecast")) : now;
  $("etapes").replaceChildren(...rows.map((r, i) => {
    const b = make("button", "", make("i"), make("strong", "", r.who), make("em", "", r.over && r.time > 4 ? seconds(r.time) : ""), make("span", "", r.say), make("b", "", r.big));
    b.type = "button"; b.setAttribute("aria-pressed", String(i === at)); b.onclick = () => { chosenStep = r.name; if (!live) why(); };
    return make("li", `${r.over ? "fini" : live ? "encours" : "attend"}${r.name === "team.note" ? " equipe" : ""}`, b);
  }));
  const r = rows[at];
  $("preuve").replaceChildren(...(r ? [make("h3", "qui", r.who), make("h2", "", r.asks || r.say), ...r.proof.flatMap(([t, e]) => [t ? make("h3", "", t) : null, e || null]).filter(Boolean), ...(r.so ? [make("p", "donc", r.so)] : [])] : []));
}

/* Live: the page follows the agent. */
function follow(s) {
  if (!live) { live = []; }
  live = [...live.filter((x) => x.n !== s.n), s].sort((a, b) => a.n - b.n);
  if (["clickhouse.series", "data.explore", "data.read", "clickhouse.condense"].includes(s.name) && document.body.dataset.vue !== "pourquoi") tab("pourquoi"); else if (document.body.dataset.vue === "pourquoi") why();
}
$("trace").addEventListener("click", () => tab("pourquoi"));
