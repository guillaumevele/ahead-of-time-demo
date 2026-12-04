"use strict";
/* One thousand possible futures, one limit, one person.

   Each future keeps the same level of luck from start to end (the assumption behind the reference
   rule, which adds up per-step quantiles). It is drawn as a thread and lands as a grain on the axis
   of the decision: a total, a peak, or a best moment. The person can grab the limit and feel what
   changes; only the agent's proposal can be accepted. */

const N = 1000;
const $ = (id) => document.getElementById(id);
const body = document.body, canvas = $("champ"), ctx = canvas.getContext("2d");
const still = matchMedia("(prefers-reduced-motion: reduce)");
const narrow = matchMedia("(max-width: 760px)");

const state = { list: [], id: null, seen: new Set(), model: null, limit: null, verdict: null, locked: false, anim: null };

/* ---------- words ---------- */

const nf = new Intl.NumberFormat("fr-FR", { maximumFractionDigits: 0 });
const num = (v) => nf.format(Math.round(v)).replace(/ /g, " ");
const DAY = 86400;

function dates(p) {
  const step = p.chart.step_seconds, zone = step >= DAY ? "UTC" : "Europe/Paris"; // daily labels are local dates
  const f = (o) => new Intl.DateTimeFormat("fr-FR", { timeZone: zone, ...o });
  const times = p.chart.future.time.map((t) => new Date(t));
  const end = new Date(times.at(-1).getTime() + (step >= DAY ? 0 : step * 1000 - 1000));
  const day = f({ weekday: "long", day: "numeric", month: "long" });
  const a = day.format(times[0]), b = day.format(end);
  const hour = (d) => `${+f({ hour: "numeric", hourCycle: "h23" }).format(d).replace(/\D/g, "")} h`;
  const short = f({ day: "numeric", month: "long" }), [x, y] = [short.format(times[0]), short.format(end)];
  const span = a === b ? a : x.split(" ")[1] === y.split(" ")[1] ? `du ${x.split(" ")[0]} au ${y}` : `du ${x} au ${y}`;
  return { times, end, hour, span, day: (d) => day.format(d),
           tick: step >= DAY ? f({ weekday: "long" }) : null };
}

const sentence = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const clean = (s) => s.replace(/\s+(de|du)\s+\d{4}-\d\d-\d\dT\S+\s+(à|au)\s+\d{4}-\d\d-\d\dT\S+/g, "").trim();

/* "les 7 prochains jours" is only true while they are still to come. */
function question(p, d) {
  if (d.times[0].getTime() + p.chart.step_seconds * 1000 > Date.now()) return p.subject;
  const when = d.span.startsWith("du ") ? d.span : `le ${d.span}`;
  return p.subject.replace(/\s*(pour|sur|dans|des|pendant)?\s*(les)?\s*(\d+\s+prochaine?s|prochaine?s(\s+\d+)?)\s+(jours|heures|semaines)/i, ` ${when}`);
}

/* ---------- the thousand futures ---------- */

function quantile(row, levels, u) {
  if (u <= levels[0]) return row[0];
  for (let i = 1; i < levels.length; i++)
    if (u <= levels[i]) return row[i - 1] + ((row[i] - row[i - 1]) * (u - levels[i - 1])) / (levels[i] - levels[i - 1]);
  return row.at(-1);
}

function build(p) {
  const { levels, quantiles } = p.chart.future, H = quantiles.length, d = dates(p), spec = p.spec;
  const path = (u) => quantiles.map((row) => quantile(row, levels, u));
  const futures = Array.from({ length: N }, (_, i) => path((i + 0.5) / N));
  const m = { p, d, H, futures, unit: spec.unit, mode: "level" };

  if (p.kind === "window") {
    const len = spec.duration, sign = spec.objective === "max" ? -1 : 1;
    const mean = (f, s) => { let t = 0; for (let k = s; k < s + len; k++) t += f[k]; return t / len; };
    m.mode = "slot"; m.len = len; m.mean = mean; m.slots = H - len + 1; m.sign = sign;
    m.best = futures.map((f) => { let b = 0; for (let s = 1; s < m.slots; s++) if (sign * mean(f, s) < sign * mean(f, b)) b = s; return b; });
    m.value = d.times.findIndex((t) => t.getTime() === Date.parse(p.start_utc.replace("Z", ":00Z")));
    Object.assign(m, { min: 0, max: m.slots - 1, step: 1 });
    return m;
  }
  if (p.kind === "quantity" && spec.aggregate !== "max") {
    m.mode = "pace";
    const run = (f) => { const c = [0]; for (const v of f) c.push(c.at(-1) + v); return c; };
    m.cum = futures.map(run); m.end = m.cum.map((c) => c[H]);
    const mid = run(path(0.5)); m.share = mid.map((c) => c / mid[H]);
  } else {
    const over = p.kind === "quantity" || spec.above !== false;
    m.over = over; m.end = futures.map((f) => (over ? Math.max(...f) : Math.min(...f)));
  }
  m.value = p.kind === "quantity" ? p.value : spec.threshold;
  const lo = Math.min(...m.end, m.value), hi = Math.max(...m.end, m.value), rough = (hi - lo) / 160;
  const unit = 10 ** Math.floor(Math.log10(rough || 1));
  m.step = Math.max(1, [1, 2, 5, 10].map((k) => k * unit).find((s) => s >= rough));
  m.min = m.value - Math.ceil((m.value - lo) / m.step) * m.step; m.max = m.value + Math.ceil((hi - m.value) / m.step) * m.step;
  return m;
}

/* Is this future on the wrong side of the limit? */
const beyond = (m, i, limit) =>
  m.mode === "slot" ? m.best[i] !== limit : m.mode === "level" && !m.over ? m.end[i] < limit : m.end[i] > limit;
const count = (m, limit) => { let n = 0; for (let i = 0; i < N; i++) n += beyond(m, i, limit); return n; };
const at = (sorted, u) => sorted[Math.min(N - 1, Math.max(0, Math.round(u * N - 0.5)))];

/* ---------- geometry ---------- */

let G = null;

function layout() {
  const dpr = Math.min(devicePixelRatio || 1, 2), W = canvas.clientWidth, Hc = canvas.clientHeight;
  if (canvas.width !== Math.round(W * dpr) || canvas.height !== Math.round(Hc * dpr)) {
    canvas.width = Math.round(W * dpr); canvas.height = Math.round(Hc * dpr);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  // offsets, not rectangles: the number may still be settling on the line
  const under = (el) => el.offsetTop + el.offsetHeight;
  const line = Math.round(under($("decision"))) + 0.5, floor = $("temps").offsetTop - 6;
  G = { W, Hc, line, floor, top: under($("question")) + 12 };
  const m = state.model;
  if (!m) return;
  const x1 = (G.x1 = Math.round(W * (m.mode === "slot" ? 1 : narrow.matches ? 0.68 : 0.7)));
  const room = { up: line - G.top, down: floor - line };

  if (m.mode === "pace") {
    const up = Math.max(1, m.max - m.value), down = Math.max(1, m.value - m.min);
    const k = Math.min(room.up / up, room.down / down) * 0.97;
    G.y = (e) => line - (e - m.value) * k; G.inv = (y) => m.value + (line - y) / k;
    G.pts = m.cum.map((c) => c.map((v, t) => [(t / m.H) * x1, line - (v - m.value * m.share[t]) * k]));
    G.lever = (limit) => m.share.map((s, t) => [(t / m.H) * x1, line - (limit - m.value) * s * k]);
  } else {
    const all = m.futures[0].concat(m.futures[N - 1], m.p.chart.past.value.at(-1));
    const lo = Math.min(...all), hi = Math.max(...all);
    if (m.mode === "level") {
      const up = Math.max(0, hi - m.value), down = Math.max(1, m.value - lo);
      const k = Math.min(up ? room.up / up : Infinity, room.down / down) * 0.97;
      G.y = (v) => line - (v - m.value) * k; G.inv = (y) => m.value + (line - y) / k;
    } else {
      const a = line + 18, b = floor - (G.heap = (floor - line) * 0.42) - 14;
      G.y = (v) => b - ((v - lo) / (hi - lo)) * (b - a);
    }
    const x = (h) => ((h + 0.5) / m.H) * x1, start = G.y(m.p.chart.past.value.at(-1));
    G.pts = m.futures.map((f) => [[0, start], ...f.map((v, h) => [x(h), G.y(v)]), [x1, G.y(f.at(-1))]]);
  }
  G.paths = G.pts.map(smooth);
  grains(m);
}

/* Monotone cubic through the points: no overshoot, so a thread never invents a peak. */
function smooth(p) {
  const n = p.length, path = new Path2D(), s = [], t = [];
  for (let i = 0; i < n - 1; i++) s.push((p[i + 1][1] - p[i][1]) / (p[i + 1][0] - p[i][0] || 1));
  t.push(s[0]);
  for (let i = 1; i < n - 1; i++) t.push(s[i - 1] * s[i] <= 0 ? 0 : (2 * s[i - 1] * s[i]) / (s[i - 1] + s[i]));
  t.push(s[n - 2]);
  path.moveTo(p[0][0], p[0][1]);
  for (let i = 0; i < n - 1; i++) {
    const h = (p[i + 1][0] - p[i][0]) / 3;
    path.bezierCurveTo(p[i][0] + h, p[i][1] + t[i] * h, p[i + 1][0] - h, p[i + 1][1] - t[i + 1] * h, p[i + 1][0], p[i + 1][1]);
  }
  return path;
}

/* Where each grain lands: one grain per future, none hidden. */
function grains(m) {
  if (m.mode === "slot") {
    const byHour = new Map();
    m.best.forEach((b, i) => byHour.has(b) ? byHour.get(b).push(i) : byHour.set(b, [i]));
    const width = (m.len / m.H) * G.x1 * 0.94, g = Math.min(7, Math.sqrt((width * G.heap * 0.96) / N)), rows = Math.floor(G.heap / g);
    G.g = g; G.land = new Array(N);
    for (const [b, ids] of byHour) {
      const cols = Math.max(1, Math.ceil(ids.length / rows)), cx = ((b + m.len / 2) / m.H) * G.x1;
      ids.forEach((i, k) => (G.land[i] = [cx + ((k % cols) - (cols - 1) / 2) * g, G.floor - (Math.floor(k / cols) + 0.5) * g]));
    }
    G.from = m.best.map((b, i) => [((b + m.len / 2) / m.H) * G.x1, G.y(m.futures[i][b + (m.len >> 1)])]);
    return;
  }
  const room = G.W - G.x1 - 10 - parseFloat(getComputedStyle(document.querySelector("main")).paddingRight), ys = m.end.map(G.y);
  for (let g = 8; g >= 2; g -= 0.25) {
    const rows = new Map(); let widest = 0;
    const land = ys.map((y) => { const r = Math.round((y - G.line) / g - 0.5), k = rows.get(r) || 0; rows.set(r, k + 1); widest = Math.max(widest, k + 1); return [k, r]; });
    if (widest * g > room && g > 2) continue;
    G.g = g; G.land = land.map(([k, r]) => [G.x1 + 10 + (k + 0.5) * g, G.line + (r + 0.5) * g]); break;
  }
  G.from = m.mode === "pace" ? G.pts.map((p) => p.at(-1))
    : m.futures.map((f, i) => [((f.indexOf(m.end[i]) + 0.5) / m.H) * G.x1, ys[i]]);
}

/* ---------- drawing ---------- */

const css = (name) => getComputedStyle(body).getPropertyValue(name).trim();
const ease = (t) => (t <= 0 ? 0 : t >= 1 ? 1 : 1 - (1 - t) ** 4);

/* Colour says how far a future ends from the limit: blue when it holds, red to amber when it does not. */
const SHADES = 32;
const ramp = (from, to) => Array.from({ length: SHADES }, (_, k) =>
  `rgb(${from.map((c, j) => Math.round(c + ((to[j] - c) * k) / (SHADES - 1))).join(" ")})`);
const HOLDS = ramp([0, 74, 214], [90, 200, 250]), FAILS = ramp([255, 45, 48], [255, 179, 64]);

let queued = false;
const paint = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); } };

function draw() {
  if (!G) layout();
  tag();
  const { W, Hc, line } = G, m = state.model, ink = css("--ink");
  ctx.clearRect(0, 0, W, Hc);
  const a = state.anim || { grow: 1, fall: 1, out: 0 };
  ctx.lineCap = "butt";
  const horizon = () => { ctx.strokeStyle = ink; ctx.lineWidth = 2.5; ctx.beginPath(); ctx.moveTo(0, line); ctx.lineTo(W, line); ctx.stroke(); };
  if (!m) { horizon(); return; }

  const slot = m.mode === "slot", limit = slot ? state.limit : state.at, done = state.verdict, one = done === "fait" ? chosen(m.p.id) : -1;
  const reach = slot ? N / 2 : Math.max(...[m.end[0], m.end[N - 1]].map((e) => Math.abs(e - limit))) || 1;
  const shade = (i) => {
    if (done === "refus") return "#86868b";
    const far = slot ? Math.abs(i - N / 2) : Math.abs(m.end[i] - limit);
    return (beyond(m, i, limit) && !slot ? FAILS : HOLDS)[Math.min(SHADES - 1, Math.floor((far / reach) * SHADES))];
  };

  ctx.save();
  if (a.grow < 1) { ctx.beginPath(); ctx.rect(0, 0, G.x1 * ease(a.grow), Hc); ctx.clip(); }
  if (slot) {
    ctx.fillStyle = css("--creneau"); ctx.beginPath();
    ctx.roundRect((state.at / m.H) * G.x1, line, (m.len / m.H) * G.x1, G.floor - line, [0, 0, 18, 18]); ctx.fill();
  }
  ctx.lineWidth = narrow.matches ? 0.6 : 0.95;
  for (let i = 0; i < N; i++) {
    if (i === one) continue;
    const off = a.out ? gone(i, one, a.out) : 0;
    if (off >= 1) continue;
    ctx.strokeStyle = shade(i); ctx.globalAlpha = (done === "refus" ? 0.12 : slot ? 0.4 : 0.5) * (1 - off);
    ctx.stroke(G.paths[i]);
  }
  ctx.restore();

  const r = G.g * 0.39;
  for (let i = 0; i < N; i++) {
    const off = a.out ? gone(i, one, a.out) : 0;
    if (i === one || off >= 1) continue;
    const t = ease(a.fall * 1.7 - (((i * 377) % N) / N) * 0.7);
    if (t <= 0) continue;
    const [x0, y0] = G.from[i], [x1, y1] = G.land[i];
    ctx.fillStyle = slot && beyond(m, i, limit) && !done ? "#b0b0b6" : shade(i); ctx.globalAlpha = (done === "refus" ? 0.3 : 1) * (1 - off);
    ctx.beginPath(); ctx.arc(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t * (slot ? t : 1), r, 0, 7); ctx.fill();
  }
  ctx.globalAlpha = 1;
  horizon();

  if (one >= 0) { // the only future left, lit
    const color = beyond(m, one, m.value) && !slot ? "#ff9f0a" : "#64d2ff", [x, y] = G.from[one];
    ctx.save(); ctx.lineJoin = ctx.lineCap = "round"; ctx.strokeStyle = ctx.fillStyle = color;
    ctx.shadowColor = color; ctx.shadowBlur = 34 * a.out; ctx.lineWidth = 1 + 4 * a.out; ctx.stroke(G.paths[one]);
    ctx.beginPath(); ctx.arc(x, y, 12 * a.out, 0, 7); ctx.fill(); ctx.restore();
  }
  if (done) return;

  if (!slot && Math.abs(state.at - m.value) > m.step / 2) {
    const y = G.y(state.at); ctx.strokeStyle = "#0071e3"; ctx.lineWidth = 3.5; ctx.lineCap = "round";
    if (m.mode === "pace") ctx.stroke(smooth(G.lever(state.at)));
    ctx.beginPath(); ctx.moveTo(m.mode === "pace" ? G.x1 : 0, y); ctx.lineTo(W, y); ctx.stroke();
  }
  const [x, y] = grip(m), k = Math.max(1, Hc / 900), size = (state.held ? 25 : 22) * k; // the knob of a slider: white, lifted by its shadow
  if (a.grow < 1) return;
  ctx.save(); ctx.shadowColor = "rgb(0 0 0 / .28)"; ctx.shadowBlur = state.held ? 22 : 12; ctx.shadowOffsetY = 4;
  ctx.fillStyle = "#fff"; ctx.beginPath(); ctx.arc(x, y, size, 0, 7); ctx.fill(); ctx.restore();
  if (document.activeElement === $("limite")) { ctx.strokeStyle = "rgb(0 113 227 / .55)"; ctx.lineWidth = 4; ctx.beginPath(); ctx.arc(x, y, size + 4, 0, 7); ctx.stroke(); }
  ctx.strokeStyle = "#6e6e73"; ctx.lineWidth = 2.6; ctx.lineCap = ctx.lineJoin = "round"; ctx.beginPath();
  for (const s of [-1, 1]) for (const [n, [u, v]] of [[-5 * k, 5 * k], [0, 10 * k], [5 * k, 5 * k]].entries())
    ctx[n ? "lineTo" : "moveTo"](...(slot ? [x + s * v, y + u] : [x + u, y + s * v]));
  ctx.stroke();
}

const grip = (m) => m.mode === "slot"
  ? [((state.at + m.len / 2) / m.H) * G.x1, m.sign > 0 ? G.line + 36 : G.floor - G.heap - 30] : [G.x1, G.y(state.at)];

/* The value of the limit, next to the knob when the big number does not already say it. */
function tag() {
  const m = state.model, el = $("borne");
  el.className = state.verdict === "fait" ? "fin" : "";
  if (m && el.className) { // what happens in the future that is left
    const i = chosen(m.p.id), slot = m.mode === "slot", y = G.from[i][1] + (slot ? 56 : 0), x = G.x1;
    el.hidden = false; el.textContent = num(m.mode === "slot" ? m.mean(m.futures[i], m.value) : m.end[i]);
    el.style.color = beyond(m, i, m.value) && m.mode !== "slot" ? "#ff9f0a" : "#64d2ff";
    const room = G.W - el.offsetWidth - 20;
    if (slot) { el.style.left = `${Math.max(10, G.from[i][0] - el.offsetWidth / 2)}px`; el.style.top = `${y}px`; return; }
    el.style.left = `${Math.min(x + 32, room)}px`; el.style.top = `${x + 32 > room ? y + 48 : y}px`;
    return;
  }
  el.style.color = "";
  el.hidden = !m || !!state.verdict || !(state.limit !== m.value || m.p.kind === "threshold");
  if (el.hidden) return;
  el.textContent = m.mode === "slot" ? m.d.hour(m.d.times[state.limit]) : m.p.kind === "threshold" ? `limite ${num(state.limit)}${narrow.matches ? "" : ` ${m.unit}`}` : num(state.limit);
  const [x, y] = grip(m), right = m.mode === "level" || x < 130; // the left side may be taken by the decision
  const left = right ? x + 34 + el.offsetWidth : x - 34, room = G.W - 10;
  el.style.left = `${Math.min(left, room)}px`; el.style.top = `${left > room ? y - 44 : y}px`;
}

/* At the yes, futures go out from the farthest to the nearest, until one is left. */
const gone = (i, one, t) => { const far = Math.max(one, N - 1 - one); return Math.min(1, Math.max(0, (t * 1.25 - (1 - Math.abs(i - one) / far)) * 4)); };
const chosen = (id) => { let h = 2166136261; for (const c of id) h = Math.imul(h ^ c.charCodeAt(0), 16777619); return (h >>> 0) % N; };

function play(steps) {
  const rest = { grow: 1, fall: 1, out: steps.out ? 1 : 0 };
  if (still.matches) { state.anim = rest; draw(); return; }
  const t0 = performance.now(), run = (state.run = {}), total = Math.max(...Object.values(steps).map(([s, d]) => s + d));
  const tick = (now) => {
    if (state.run !== run) return;
    state.anim = { ...rest };
    for (const [k, [s, d]] of Object.entries(steps)) state.anim[k] = Math.min(1, Math.max(0, (now - t0 - s) / d));
    draw();
    if (now - t0 < total) requestAnimationFrame(tick);
  };
  tick(t0);
}

/* ---------- text around the field ---------- */

const text = (id, s) => { $(id).textContent = s; };
const precise = (a, b) => { const el = $("precision"); el.children[1].textContent = a; el.children[2].textContent = b; };
const counter = (id, n, s) => { const el = $(id); el.firstElementChild.textContent = n === "" ? "" : num(n); el.lastElementChild.textContent = s; };

function words() {
  const m = state.model, p = m.p, d = m.d, limit = state.limit, out = count(m, limit), here = limit === m.value;
  const sorted = m.mode === "slot" ? null : [...m.end].sort((a, b) => a - b);
  const u = m.unit, luck = p.chart.step_seconds >= DAY ? "une période forte l'est du début à la fin" : "une journée forte l'est du début à la fin";
  text("phrase3", `Chaque fil est un futur possible. On suppose qu'${luck}.`);

  if (m.mode === "slot") {
    const load = m.futures.map((f) => m.mean(f, limit)).sort((a, b) => a - b), gap = m.futures.reduce((t, f) => t + m.mean(f, limit) - m.mean(f, m.value), 0) / N;
    const from = d.hour(d.times[limit]);
    counter("haut", "", ""); counter("bas", N - out, "futurs où c'est le meilleur moment");
    if (here) {
      text("phrase1", `Neuf fois sur dix, ce créneau sera entre ${num(at(load, 0.05))} et ${num(at(load, 0.95))} ${u}.`);
      text("phrase2", p.start_utc === p.reference.start_utc ? "La règle simple choisit le même créneau." : "La règle simple choisit un autre créneau.");
    } else {
      text("phrase1", `Et à partir de ${from} ? ${num(Math.abs(gap))} ${u} de ${gap >= 0 ? "plus" : "moins"} en moyenne.`);
      text("phrase2", `Accepter porte toujours sur la proposition de l'agent : ${$("chiffre").textContent}.`);
    }
    return [`Début du créneau`, `à partir de ${from}`];
  }
  if (p.kind === "quantity") {
    const { cost_under: cu, cost_over: co } = p.spec;
    const cost = (v) => m.end.reduce((t, e) => t + (e > v ? cu * (e - v) : co * (v - e)), 0);
    counter("haut", out, "futurs où il en manque"); counter("bas", N - out, "futurs où ça suffit");
    if (here) {
      const ref = p.reference.value, same = Math.abs(p.value - ref) < Math.max(1, ref * 0.005);
      text("phrase1", `Neuf fois sur dix, il en faudra entre ${num(at(sorted, 0.05))} et ${num(at(sorted, 0.95))}.`);
      if (p.context) known(p); else text("phrase2", (same ? "La règle simple donne le même chiffre." : `La règle simple donne ${num(ref)}.`) + (cu === co ? "" : cu > co ? ` En manquer coûte ${num(cu / co)} fois plus qu'en avoir trop.` : ` En avoir trop coûte ${num(co / cu)} fois plus qu'en manquer.`));
    } else {
      const more = Math.round((cost(limit) / cost(m.value) - 1) * 100);
      text("phrase1", `Et avec ${num(limit)} ? Se tromper coûterait ${more > 0 ? `${more} % de plus` : more < 0 ? `${-more} % de moins` : "autant"}, en moyenne.`);
      text("phrase2", `Accepter porte toujours sur la proposition de l'agent : ${num(p.value)}.`);
    }
    return ["Quantité à essayer", `${num(limit)} ${u}`];
  }
  const side = m.over ? "au-dessus" : "en dessous";
  counter(m.over ? "haut" : "bas", out, `futurs ${side} de ${num(limit)}`); counter(m.over ? "bas" : "haut", N - out, `futurs ${m.over ? "en dessous" : "au-dessus"}`);
  if (here) {
    text("phrase1", `Neuf fois sur dix, ${m.over ? "la pointe" : "le creux"} sera entre ${num(at(sorted, 0.05))} et ${num(at(sorted, 0.95))} ${u}.`);
    text("phrase2", p.agrees_with_reference ? "La règle simple dit la même chose." : "La règle simple dit le contraire.");
  } else {
    text("phrase1", `Et si la limite était à ${num(limit)} ${u} ? ${num(out)} futurs sur 1 000 la passeraient.`);
    text("phrase2", `La vraie limite reste ${num(m.value)} ${u}. Accepter porte toujours sur la proposition de l'agent.`);
  }
  return ["Limite à essayer", `${num(limit)} ${u}`];
}

/* What the team knew, the words that say it, and what such days did before. */
function known(p) {
  const { quote, past, factor } = p.context, gap = Math.round((factor - 1) * 100), mark = document.createElement("mark");
  mark.textContent = quote;
  $("phrase2").replaceChildren(mark, ` ${past.length} jours comparables : ${Math.abs(gap)} % de ${gap < 0 ? "moins" : "plus"} que prévu.`);
}

/* The decision is as large as its place allows. */
function fit() {
  const el = $("chiffre"), box = $("decision"), room = parseFloat(css("--place")) / 100 * innerWidth;
  el.style.fontSize = "100px";
  const w = el.getBoundingClientRect().width, size = Math.min((room / w) * 100, parseFloat(getComputedStyle(box).getPropertyValue("--haut")) / 100 * innerHeight);
  el.style.fontSize = `${Math.floor(size)}px`;
}

function ticks(m) {
  const el = $("temps"); el.replaceChildren();
  const daily = m.p.chart.step_seconds >= DAY, every = daily ? Math.ceil(m.H / 7) : Math.ceil(m.H / (narrow.matches ? 4 : 8));
  const x1 = m.mode === "slot" ? 100 : narrow.matches ? 68 : 70;
  for (let h = 0; h < m.H; h += every) {
    const s = document.createElement("span");
    s.textContent = daily ? m.d.tick.format(m.d.times[h]).slice(0, narrow.matches ? 1 : 20) : m.d.hour(m.d.times[h]);
    s.style.left = `max(1.5em, ${((h + 0.5) / m.H) * x1}%)`; el.append(s);
  }
}

/* ---------- screens ---------- */

function show(p, enter = false) {
  state.id = p?.id ?? null; state.run = null; state.anim = null;
  $("suite").hidden = true; body.classList.remove("essai");
  const pending = state.list.filter((q) => q.status === "proposed");
  $("pages").hidden = !state.list.length || (state.list.length === 1 && !!p); $("arrivee").hidden = true;
  if (!p) {
    state.model = null; body.dataset.state = "attente";
    text("question", "Pas de nouvelle proposition pour l'instant"); text("chiffre", "Rien à décider"); precise("", "");
    counter("haut", "", ""); counter("bas", "", ""); $("temps").replaceChildren();
    text("phrase1", "La prochaine proposition apparaîtra ici toute seule."); text("phrase2", ""); text("phrase3", "");
    text("rang", state.list.length ? `${state.list.length} décision${state.list.length > 1 ? "s" : ""} prise${state.list.length > 1 ? "s" : ""}` : "");
    $("ancien").hidden = true; $("limite").disabled = true; fit(); G = null; layout(); draw(); return;
  }
  const m = (state.model = build(p)), d = m.d;
  state.limit = state.at = m.value; state.spring = null;
  state.verdict = p.status === "proposed" ? null : p.status === "rejected" ? "refus" : "fait";
  body.dataset.state = state.verdict || "question"; body.dataset.mode = m.mode;
  text("question", question(p, d));
  text("rang", `${state.list.indexOf(p) + 1} sur ${state.list.length}`);
  if (m.mode === "slot") {
    const s = d.times[m.value], e = new Date(s.getTime() + m.len * p.chart.step_seconds * 1000);
    text("chiffre", `${d.hour(s)} à ${d.hour(e)}`); precise(clean(p.action_text || ""), d.day(s));
  } else if (p.kind === "threshold") {
    text("chiffre", p.act ? "Agir" : "Ne pas agir"); precise(clean(p.action_text || ""), d.span);
  } else {
    text("chiffre", num(p.value)); precise(m.unit, d.span);
  }
  body.classList.toggle("su", !!p.context);
  const before = p.context?.before?.value;
  $("ancien").hidden = before === undefined;
  if (before !== undefined) {
    $("ancien").textContent = num(before); $("ancien").setAttribute("aria-label", `${num(before)} avant le message`);
  }
  const r = $("limite"); r.disabled = !!state.verdict; r.min = m.min; r.max = m.max; r.step = m.step; r.value = m.value;
  ticks(m); refresh(); if (state.verdict) ending(p, m);
  fit(); G = null; layout();
  if (state.verdict === "fait") state.anim = { grow: 1, fall: 1, out: 1 };
  const main = document.querySelector("main");
  main.classList.remove("entree");
  if (enter) { void main.offsetWidth; main.classList.add("entree"); }
  if (enter && !state.verdict) play({ grow: [100, 1700], fall: [1000, 1700] }); else draw();
  if (state.verdict && pending.length) $("suite").hidden = false;
}

function refresh() {
  const [label, value] = words();
  text("limite-label", label); $("limite").setAttribute("aria-valuetext", value);
  body.classList.toggle("essai", state.limit !== state.model.value);
}

function ending(p, m) {
  const who = p.decided?.by || "une personne";
  if (state.verdict === "refus") {
    text("phrase1", `Refusé par ${who}.`); text("phrase2", p.decided?.reason ? `Raison : ${p.decided.reason}` : "Rien n'a été lancé."); text("phrase3", "");
    return;
  }
  const i = chosen(p.id), e = m.mode === "slot" ? m.mean(m.futures[i], m.value) : m.end[i];
  const lead = `Un futur tiré au hasard parmi les ${num(N)} : `;
  if (m.mode === "slot") text("phrase1", `${lead}${num(e)} ${m.unit} en moyenne pendant ce créneau.`);
  else if (p.kind === "quantity") text("phrase1", `${lead}il en faut ${num(e)}. Il en ${e > p.value ? `manque ${num(e - p.value)}` : `reste ${num(p.value - e)}`}.`);
  else text("phrase1", `${lead}${m.over ? "la pointe monte" : "le creux descend"} à ${num(e)} ${m.unit}.`);
  text("phrase2", `Accepté par ${who}. C'est une simulation : rien n'a été envoyé.`); text("phrase3", "");
  counter("haut", "", ""); counter("bas", "", "");
}

/* ---------- touching the limit ---------- */

const sheet = () => $("feuille").open || $("mot").open;
const free = () => state.model && !state.verdict && !sheet();
const within = (m, v) => Math.min(m.max, Math.max(m.min, v));

/* The value a position stands for; it settles on the proposal when it comes close. */
function aim(m, v) {
  v = within(m, m.value + Math.round((v - m.value) / m.step) * m.step);
  return Math.abs(v - m.value) < (m.mode === "slot" ? 0.5 : (m.max - m.min) * 0.008) ? m.value : v;
}
function choose(v) { if (v !== state.limit) { state.limit = v; $("limite").value = v; refresh(); } }

/* A critically damped spring from where the knob is now: it can be caught at any time. */
function glide(speed = 0) {
  const to = state.limit, w = (2 * Math.PI) / 0.36, spring = (state.spring = {});
  if (still.matches) { state.at = to; paint(); return; }
  let last = performance.now(), v = speed;
  const tick = (now) => {
    if (state.spring !== spring) return;
    const dt = Math.min(0.032, (now - last) / 1000); last = now;
    for (let k = 0; k < 4; k++) { v += (w * w * (to - state.at) - 2 * w * v) * (dt / 4); state.at += v * (dt / 4); }
    const size = (state.model.max - state.model.min) || 1;
    if (Math.abs(to - state.at) < size * 5e-4 && Math.abs(v) < size * 5e-3) state.at = to; else requestAnimationFrame(tick);
    draw();
  };
  requestAnimationFrame(tick);
}
function home() { if (state.model) { choose(state.model.value); glide(); } }

$("limite").addEventListener("input", (e) => { if (free()) { choose(+e.target.value); glide(); } });
for (const ev of ["focus", "blur"]) $("limite").addEventListener(ev, paint);
$("limite").addEventListener("keydown", (e) => { if (e.key === "Escape" && free()) { e.preventDefault(); home(); } });
$("retour").addEventListener("click", () => { home(); $("limite").focus({ preventScroll: true }); });

const read = (m, e) => (m.mode === "slot" ? (e.offsetX / G.x1) * m.H - m.len / 2 : G.inv(e.offsetY));
const near = (e) => {
  if (!free()) return false;
  const m = state.model, [x, y] = grip(m), dx = e.offsetX - x, dy = e.offsetY - y;
  if (m.mode === "slot" && e.offsetY > G.line && e.offsetY < G.floor && Math.abs(dx) < ((m.len / m.H) * G.x1) / 2) return true;
  return Math.hypot(dx, dy) < 48 || (m.mode !== "slot" && e.offsetX > G.x1 * 0.85 && Math.abs(dy) < 30);
};
let offset = 0, trail = [];
canvas.addEventListener("pointerdown", (e) => {
  if (!near(e)) return;
  canvas.setPointerCapture(e.pointerId); state.held = true; state.spring = null; state.run = null; state.anim = null;
  offset = state.at - read(state.model, e); trail = [[e.timeStamp, state.at]]; // keeps the place where it was caught
  $("limite").focus({ preventScroll: true }); paint();
});
canvas.addEventListener("mousedown", (e) => { if (state.held) e.preventDefault(); }); // keeps the keyboard on the limit
canvas.addEventListener("pointermove", (e) => {
  canvas.style.cursor = state.held ? "grabbing" : near(e) ? "grab" : "";
  if (!state.held) return;
  const m = state.model, v = read(m, e) + offset, in_ = within(m, v), size = m.max - m.min, over = v - in_;
  state.at = in_ + (over * size * 0.3) / (size + 2 * Math.abs(over)); // resists past the ends
  trail = [...trail.slice(-4), [e.timeStamp, state.at]];
  choose(aim(m, v)); paint();
});
for (const ev of ["pointerup", "pointercancel"]) canvas.addEventListener(ev, (e) => {
  if (!state.held) return;
  state.held = false; canvas.style.cursor = "";
  const [t, v] = trail[0], dt = (e.timeStamp - t) / 1000;
  glide(dt > 0.01 && dt < 0.12 ? (state.at - v) / dt : 0); // leaves the hand at its own speed
});

/* ---------- saying yes or no ---------- */

const LOCKED = "Trop de codes faux. Relance l'écran depuis le terminal.";
let asked = null;

function ask(verdict) {
  asked = verdict; home();
  const what = $("chiffre").textContent, p = state.model.p;
  text("titre", `${verdict === "reject" ? "Refuser" : "Accepter"} ${p.kind === "quantity" ? `${what} ${p.spec.unit}` : `« ${what} »`}`);
  text("envoyer", verdict === "reject" ? "Refuser" : "Accepter");
  $("pourquoi").hidden = verdict !== "reject"; text("erreur", state.locked ? LOCKED : "");
  $("code").value = ""; cells(); $("envoyer").disabled = state.locked;
  try { $("nom").value ||= sessionStorage.getItem("nom") || ""; } catch { /* private mode */ }
  $("feuille").showModal(); ($("nom").value ? $("code") : $("nom")).focus();
}
$("oui").addEventListener("click", () => ask("approve"));
$("non").addEventListener("click", () => ask("reject"));
$("annuler").addEventListener("click", () => $("feuille").close());

function cells() {
  const v = $("code").value;
  document.querySelectorAll("#cases i").forEach((c, k) => { c.textContent = v[k] || ""; c.className = k === Math.min(v.length, 5) ? "ici" : ""; });
}
$("code").addEventListener("input", (e) => {
  e.target.value = e.target.value.replace(/\D/g, "").slice(0, 6); cells(); text("erreur", "");
});

function wrong(message, field) {
  text("erreur", message);
  if (field === "code") {
    $("code").value = ""; cells(); $("cases").classList.remove("non"); void $("cases").offsetWidth; $("cases").classList.add("non");
  }
  $({ operator: "nom", code: "code" }[field] || "annuler").focus();
}

$("cle").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$("nom").value.trim()) return wrong("Il faut un nom : c'est toi qui décides.", "operator");
  if ($("code").value.length < 6) return wrong("Il manque des chiffres.", "code");
  const send = $("envoyer"), id = state.id; send.disabled = true; text("erreur", "");
  try {
    const r = await fetch("/api/decide", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ id, verdict: asked, operator: $("nom").value, code: $("code").value, reason: asked === "reject" ? $("raison").value : "" }) });
    const data = await r.json();
    if (!r.ok) {
      state.locked = r.status === 423;
      return wrong(r.status === 423 ? LOCKED : r.status === 401 ? "Ce n'est pas le code du terminal." : r.status === 409 ? "Cette proposition a déjà été décidée."
        : "La décision n'a pas pu être enregistrée.", data.field);
    }
    try { sessionStorage.setItem("nom", $("nom").value.trim()); } catch { /* private mode */ }
    $("raison").value = ""; $("feuille").close();
    await load();
    body.classList.add("bascule"); show(state.list.find((q) => q.id === id));
    if (asked === "approve") play({ out: [200, 2600] });
    setTimeout(() => { body.classList.remove("bascule"); paint(); }, 3400);
    if (!$("suite").hidden) $("suite").focus({ focusVisible: false });
  } catch { wrong("L'écran ne répond plus. Est-il toujours lancé dans le terminal ?"); }
  finally { send.disabled = state.locked; }
});

/* ---------- what the team knows ---------- */

$("savoir").addEventListener("click", () => { text("rien", ""); $("mot").showModal(); $("message").focus(); });
$("fermer").addEventListener("click", () => $("mot").close());
$("ecrire").addEventListener("submit", async (e) => {
  e.preventDefault();
  const words = $("message").value.trim(), send = $("lire");
  if (!words) return text("rien", "Colle d'abord un message.");
  send.disabled = true; text("lire", "Je lis"); text("rien", ""); $("ecrire").classList.add("lit");
  try {
    const r = await fetch("/api/note", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ id: state.id, text: words }) });
    const data = await r.json();
    if (data.status !== "proposed") return text("rien", data.reason || "L'agent n'a pas pu répondre. La proposition n'a pas changé.");
    await load(); state.list.forEach((p) => state.seen.add(p.id));
    $("message").value = ""; $("mot").close(); show(state.list.find((p) => p.id === data.id), true);
  } catch { text("rien", "L'écran ne répond plus. Est-il toujours lancé dans le terminal ?"); }
  finally { send.disabled = false; text("lire", "Recalculer"); $("ecrire").classList.remove("lit"); }
});

/* ---------- proposals, live ---------- */

async function load() {
  const r = await fetch("/api/proposals"); if (!r.ok) return false;
  const data = await r.json(); state.list = data.proposals; state.locked = data.locked; return true;
}
const pending = () => state.list.find((p) => p.status === "proposed");
const current = () => state.list.find((p) => p.id === state.id);

async function poll() {
  try {
    if (!document.hidden && (await load())) {
      const fresh = state.list.filter((p) => p.status === "proposed" && !state.seen.has(p.id));
      state.list.forEach((p) => state.seen.add(p.id));
      const p = current();
      if (fresh.length && (!p || (p.status !== "proposed" && !sheet()))) show(fresh[0], true);
      else if (fresh.length) $("arrivee").hidden = false;
      else if (p && !state.verdict && p.status !== "proposed" && !sheet()) show(p); // decided elsewhere
      if (state.list.length > 1) $("pages").hidden = false;
      if (p) text("rang", `${state.list.indexOf(current()) + 1} sur ${state.list.length}`);
    }
  } catch { /* the terminal was closed: keep what is on screen */ }
  setTimeout(poll, 3000);
}
const turn = (k) => { const n = state.list.length; if (n) show(state.list[(state.list.findIndex((p) => p.id === state.id) + k + n + (state.id ? 0 : 1)) % n], true); };
$("avant").addEventListener("click", () => turn(-1));
$("apres").addEventListener("click", () => turn(1));
$("arrivee").addEventListener("click", () => show(pending(), true));
$("suite").addEventListener("click", () => show(pending() || null, true));

new ResizeObserver(() => { if (state.model) ticks(state.model); fit(); G = null; layout(); draw(); }).observe(canvas);

(async () => {
  try { await load(); } catch { /* shown as waiting */ }
  state.list.forEach((p) => state.seen.add(p.id));
  show(state.list.find((p) => p.id === location.hash.slice(1)) || pending() || null, true);
  setTimeout(poll, 3000);
})();
