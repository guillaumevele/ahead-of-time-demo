"use strict";
/* One thousand possible futures, one limit, one person.

   Each future keeps the same level of luck from start to end (the assumption behind the reference
   rule, which adds up per-step quantiles). Together they draw a field of squares, and each lands as a grain on the axis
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
  const f = (o) => { const i = new Intl.DateTimeFormat("fr-FR", { timeZone: zone, ...o }); return { format: (t) => i.format(t).replace(/\b1 (?=[a-zéû])/, "1er ") }; };
  const times = p.chart.future.time.map((t) => new Date(t));
  const end = new Date(times.at(-1).getTime() + (step >= DAY ? 0 : step * 1000 - 1000));
  const day = f({ weekday: "long", day: "numeric", month: "long" });
  const a = day.format(times[0]), b = day.format(end);
  let hours;
  const hour = (d) => {
    hours ??= f({ hour: "numeric", hourCycle: "h23" });
    return `${+hours.format(d).replace(/\D/g, "")} h`;
  };
  const short = f({ day: "numeric", month: "long" }), [x, y] = [short.format(times[0]), short.format(end)];
  const span = a === b ? a : x.split(" ")[1] === y.split(" ")[1] ? `du ${x.split(" ")[0]} au ${y}` : `du ${x} au ${y}`;
  return { times, end, hour, span, day: (d) => day.format(d),
           tick: step >= DAY ? f({ weekday: "long" }) : null };
}

const sentence = (s) => s.charAt(0).toUpperCase() + s.slice(1);
const clean = (s) => s.replace(/\s+(de|du|entre|from)\s+\d{4}-\d\d-\d\dT\S+\s+(à|au|et|to)\s+\d{4}-\d\d-\d\dT\S+/g, "").replace(/\s*\d{4}-\d\d-\d\dT\S+/g, "").trim();

/* "les 7 prochains jours" is only true while they are still to come. */
function question(p, d) {
  const part = p.spec.part;
  if (part) return `${part}\u00a0: ${question({ ...p, spec: {}, subject: p.subject[0].toLowerCase() + p.subject.slice(1) }, d)}`;
  if (d.times[0].getTime() + p.chart.step_seconds * 1000 > Date.now()) return p.subject;
  const when = d.span;
  return p.subject.replace(/(for|over|in|during)? ?the next \d+ (hours|days|weeks)/i, when).replace(/\s*(pour|sur|dans|des|pendant)?\s*(les)?\s*(\d+\s+prochaine?s|prochaine?s(\s+\d+)?)\s+(jours|heures|semaines)/i, ` ${when}`);
}

/* ---------- the thousand futures ---------- */

function quantile(row, levels, u) {
  const last = levels.length - 1, beyond = (i, j, d) => row[i] + ((row[i] - row[j]) * d) / Math.abs(levels[i] - levels[j]);
  if (u < levels[0]) return Math.max(Math.min(0, row[0]), beyond(0, 1, levels[0] - u)); // past the last known level: the same slope, never below zero for a count
  if (u > levels[last]) return beyond(last, last - 1, u - levels[last]);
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
  grains(m);
  weave();
}

const along = (pts, x) => { let k = 1; while (k < pts.length - 1 && pts[k][0] < x) k++; const [a, b] = [pts[k - 1], pts[k]]; return a[1] + ((b[1] - a[1]) * (x - a[0])) / (b[0] - a[0] || 1); };

/* The futures over time, in squares: at most one thousand, on one grid. Where few futures pass, the square is smaller. */
function weave() {
  let area = 0; for (let x = 8; x < G.x1; x += 16) area += 16 * (along(G.pts[0], x) - along(G.pts[N - 1], x));
  for (let c = Math.max(4, Math.floor(G.g), Math.floor(Math.sqrt(area / N))); ; c++) {
    const cells = [];
    for (let x = G.x1 - c; x >= 0; x -= c) {
      const ys = G.pts.map((p) => along(p, Math.max(0, x + c / 2))), row = (y) => Math.floor((y - G.line) / c), n = new Map();
      ys.forEach((y, i) => { const r = row(y), t = n.get(r) || [0, 0]; t[0]++; t[1] += i; n.set(r, t); });
      const top = row(ys[N - 1]), end = row(ys[0]), most = Math.max(...[...n.values()].map((t) => t[0]));
      for (let r = top; r <= end; r++) {
        const t = n.get(r); if (!t) continue;
        const side = Math.max(2, Math.round((c - 1) * Math.min(1, 0.4 + 1.1 * Math.sqrt(t[0] / most))));
        cells.push([x + (c - side) / 2, G.line + r * c + (c - side) / 2, side, Math.round(t[1] / t[0])]);
      }
    }
    if (cells.length <= N) { G.c = c; G.cells = cells; return; }
  }
}

/* One future, as a staircase of squares. */
function stairs(pts) {
  const c = G.c, out = []; let last = null;
  for (let x = G.x1 - c; x >= 0; x -= c) {
    const r = Math.floor((along(pts, Math.max(0, x + c / 2)) - G.line) / c);
    const from = last === null ? r : last < r ? last + 1 : last > r ? last - 1 : r;
    for (let k = Math.min(from, r); k <= Math.max(from, r); k++) out.push([x, G.line + k * c]);
    last = r;
  }
  return out;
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
  for (let g = 8; g >= 2; g -= 1) { // whole squares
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
const rgb = (name) => css(name).match(/\w\w/g).map((h) => parseInt(h, 16));
let HOLDS, FAILS;
const square = (x, y, side) => { const l = Math.round(x), t = Math.round(y); ctx.fillRect(l, t, Math.max(1, Math.round(x + side) - l), Math.max(1, Math.round(y + side) - t)); };

let queued = false;
const paint = () => { if (!queued) { queued = true; requestAnimationFrame(() => { queued = false; draw(); }); } };

function draw() {
  if (!canvas.clientWidth) return; // the memory is open
  if (!G) layout();
  tag();
  const { W, Hc, line } = G, m = state.model, ink = css("--ligne");
  ctx.clearRect(0, 0, W, Hc);
  const plain = body.dataset.style === "sobre";
  const accent = css("--accent"), holds = css("--suffit"), fails = css("--manque");
  HOLDS = ramp(rgb("--suffit"), rgb("--suffit-loin")); FAILS = ramp(rgb("--manque"), rgb("--manque-loin"));
  const a = state.anim || { out: 0, cat: 1, knob: 1 };
  ctx.lineCap = "butt";
  const horizon = () => { ctx.fillStyle = ink; const t = body.dataset.style === "sobre" ? 2 : 5; ctx.fillRect(0, line - t / 2, W, t); };
  if (!m) { if (state.ready) horizon(); return; }

  const slot = m.mode === "slot", limit = slot ? state.limit : state.at, done = state.verdict, one = done === "fait" || (a.held && a.out) ? chosen(m.p.id) : -1;
  const muted = done === "refus" || slot ? css("--eteint") : null;
  const reach = slot ? N / 2 : Math.max(...[m.end[0], m.end[N - 1]].map((e) => Math.abs(e - limit))) || 1;
  const shade = (i) => {
    if (done === "refus") return muted;
    const far = slot ? Math.abs(i - N / 2) : Math.abs(m.end[i] - limit);
    return (beyond(m, i, limit) && !slot ? FAILS : HOLDS)[Math.min(SHADES - 1, Math.floor((far / reach) * SHADES))];
  };

  const grain = (i) => (slot && beyond(m, i, limit) && !done ? muted : shade(i));
  const thin = done === "refus" ? 0.35 : slot ? 0.5 : 1;
  const field = () => {
    for (const [x, y, side, i] of G.cells) {
      const k = side * (1 - (a.out ? gone(i, one, a.out) : 0)); if (k < 1) continue;
      ctx.fillStyle = shade(i); ctx.globalAlpha = thin; square(x + (side - k) / 2, y + (side - k) / 2, k);
    }
    ctx.globalAlpha = 1;
    if (one < 0) return;
    ctx.fillStyle = beyond(m, one, m.value) && !slot ? fails : holds; // the only future left, lit
    const k = (G.c - 1) * a.out; for (const [x, y] of stairs(G.pts[one])) square(x + (G.c - k) / 2, y + (G.c - k) / 2, k);
  };
  const band = () => { if (slot) { ctx.fillStyle = css("--creneau"); ctx.fillRect((state.at / m.H) * G.x1, line, (m.len / m.H) * G.x1, G.floor - line); } };
  const g = G;
  if (a.cat < 1) return open(a.cat * OPEN, { thin, band, horizon, places: () => places(g, shade, grain) });
  reveal(); band(); field();

  const side = Math.max(1, Math.floor(G.g) - 1);
  for (let i = 0; i < N; i++) {
    const k = side * (1 - (a.out ? gone(i, one, a.out) : 0));
    if (i === one || k < 1) continue;
    const [x, y] = G.land[i];
    ctx.fillStyle = grain(i); ctx.globalAlpha = done === "refus" ? 0.35 : 1; square(x - k / 2, y - k / 2, k);
  }
  ctx.globalAlpha = 1;
  horizon();
  spots = () => (one < 0 ? places(g, shade, grain) : Array(2 * N).fill([g.from[one][0] - 11, g.from[one][1] - 11, 22, css("--suffit")]));

  if (one >= 0) { // the only future left, lit
    const [x, y] = G.from[one], k = 2 * G.c * a.out;
    ctx.fillStyle = beyond(m, one, m.value) && !slot ? fails : holds; ctx.fillRect(x - k / 2, y - k / 2, k, k);
  }
  if (done) return;

  if (!slot && Math.abs(state.at - m.value) > m.step / 2) {
    const y = G.y(state.at), lever = m.mode === "pace" ? G.lever(state.at) : [[0, y], [G.x1, y]], k = Math.max(3, Math.round(G.c / 3));
    ctx.fillStyle = accent; for (let x = G.x1 - G.c; x > 0; x -= G.c) square(x + (G.c - k) / 2, along(lever, x + G.c / 2) - k / 2, k); // stops at the knob
  }
  const [x, y] = grip(m), k = Math.max(1, Hc / 900), size = (state.held ? 25 : 22) * k * ease(a.knob); // the knob of a slider: white, lifted by its shadow
  if (a.knob <= 0) return;
  const block = (r, color) => { ctx.fillStyle = color; if (plain) { ctx.beginPath(); ctx.roundRect(x - r, y - r, 2 * r, 2 * r, r * 0.42); ctx.fill(); return; } ctx.fillRect(x - r, y - r + 5, 2 * r, 2 * r - 10); ctx.fillRect(x - r + 5, y - r, 2 * r - 10, 2 * r); };
  if (document.activeElement === $("limite")) block(size + 6, css("--ligne"));
  block(size, accent);
  ctx.strokeStyle = css("--sur-accent"); ctx.lineWidth = 4; ctx.beginPath();
  for (const s of [-1, 1]) for (const [n, [u, v]] of [[-5 * k, 5 * k], [0, 10 * k], [5 * k, 5 * k]].entries())
    ctx[n ? "lineTo" : "moveTo"](...(slot ? [x + s * v, y + u] : [x + u, y + s * v]));
  ctx.stroke();
}

/* The opening: the squares draw Ronron, he blinks, and he stretches into the whole picture, in one move.
   Every new decision plays it: the squares on screen come back to Ronron first. */
const OPEN = 3100; // milliseconds
let scene = null, spots = []; // the squares of this opening; where the squares on screen are now
const part = (t) => Math.min(1, Math.max(0, t));
const inOut = (t) => (t < 0.5 ? 4 * t ** 3 : 1 - (2 - 2 * t) ** 3 / 2); // leaves slowly, lands softly

/* Left stays left and top stays top, so the squares never cross. */
function ordered(list) {
  const all = [...list].sort((p, q) => p[0] - q[0] || p[1] - q[1]), out = [];
  for (let k = 0; k < all.length; k += 40) out.push(...all.slice(k, k + 40).sort((p, q) => p[1] - q[1] || p[0] - q[0]));
  return out;
}

/* The picture as squares: one thousand for the futures over time, one thousand for where they end. [x, y, side, colour, is a future over time] */
function places(g, shade, grain) {
  const side = Math.max(1, Math.floor(g.g) - 1);
  return [...Array.from({ length: N }, (_, i) => { const [x, y, s, k] = g.cells[i % g.cells.length]; return [x, y, i < g.cells.length ? s : 0, shade(k), true]; }),
    ...g.land.map(([x, y], i) => [x - side / 2, y - side / 2, side, grain(i), false])];
}

function reveal() { // the words arrive with the picture
  const main = document.querySelector("main");
  if (main.classList.contains("ouverture")) main.classList.replace("ouverture", "entree");
}

function open(now, see) {
  const { W, Hc } = G, o = scene;
  if (o.G !== G) { // first frame, or the window changed size
    const big = Math.floor(Math.min((Hc * 0.72) / 11, (W * 0.6) / 15) / 3) * 3, sub = big / 3, x0 = W * 0.46 - 7.5 * big, y0 = (Hc - 11 * big) / 2;
    const cat = Ronron.squares().flatMap(([x, y, color, eye]) => Array.from({ length: 9 }, (_, k) => [x0 + x * big + (k % 3) * sub, y0 + y * big + Math.floor(k / 3) * sub, sub - (sub > 7 ? 1 : 0), color, eye]));
    o.G = G; o.cat = ordered(Array.from({ length: 2 * N }, (_, k) => cat[k % cat.length])); o.end = ordered(see.places());
  }
  const after = part((now - 2550) / 500), shut = now > 1250 && now < 1400;
  if (after) { ctx.globalAlpha = after; see.band(); ctx.globalAlpha = 1; }
  spots = o.cat.map((c, k) => {
    const late = ((k * 377) % (2 * N)) / (2 * N), u = inOut(part((now - 1650 - late * 150) / 950)), s = o.start[k], e = o.end[k];
    const [from, to, t] = u > 0 ? [c, e, u] : [s || c, c, inOut(part((now - late * 150) / 850))];
    const size = !s && !u ? c[2] * ease((now - late * 520) / 300) : from[2] + (to[2] - from[2]) * t; // the very first time, they appear in place
    return [from[0] + (to[0] - from[0]) * t, from[1] + (to[1] - from[1]) * t, size, u > 0 ? (u > 0.5 ? e[3] : c[3]) : s && t < 0.5 ? s[3] : shut && c[4] ? "#ff8005" : c[3], u > 0 && e[4]];
  });
  for (const [x, y, size, hue, over] of spots) {
    if (size < 0.5) continue;
    ctx.globalAlpha = over ? 1 + (see.thin - 1) * after : 1; ctx.fillStyle = hue; square(x, y, size);
  }
  ctx.globalAlpha = part((now - 2200) / 500); if (ctx.globalAlpha > 0) see.horizon();
  ctx.globalAlpha = 1;
  if (now > 2300) reveal();
}

function opening() {
  const main = document.querySelector("main");
  scene = { start: ordered(typeof spots === "function" ? spots() : spots) }; home();
  main.classList.remove("entree"); main.classList.add("ouverture");
  play({ cat: [0, OPEN], knob: [OPEN, 250], ...(state.verdict === "fait" && { out: [OPEN + 300, 1800] }) });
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
    el.style.color = beyond(m, i, m.value) && m.mode !== "slot" ? css("--manque") : css("--suffit");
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
  const rest = { out: steps.out ? 1 : 0, cat: 1, knob: 1 };
  if (still.matches) { state.anim = rest; draw(); return; }
  const run = (state.run = {}), total = Math.max(...Object.values(steps).map(([s, d]) => s + d));
  let last = performance.now(), t = 0; // a slow or hidden page waits: no part is skipped
  const tick = (now) => {
    if (state.run !== run) return;
    t += Math.min(100, Math.max(0, now - last)); last = now; state.anim = { ...rest };
    for (const [k, [s, d]] of Object.entries(steps)) state.anim[k] = Math.min(1, Math.max(0, (t - s) / d));
    draw();
    if (t < total) requestAnimationFrame(tick);
  };
  tick(last);
}

/* ---------- text around the field ---------- */

const text = (id, s) => { $(id).textContent = s; };
const precise = (a, b) => { const el = $("precision"); el.children[1].textContent = a; el.children[2].textContent = b; };
const counter = (id, n, s) => { const el = $(id), k = n / (N / 100); squares(el.firstElementChild, n === "" ? "" : `${k === 0 || k === 100 ? k : Math.min(99, Math.max(1, Math.round(k)))} %`); el.lastElementChild.textContent = s; };

function words() {
  const m = state.model, p = m.p, d = m.d, limit = state.limit, out = count(m, limit), here = limit === m.value;
  const sorted = m.mode === "slot" ? null : [...m.end].sort((a, b) => a - b);
  const u = m.unit, luck = p.chart.step_seconds >= DAY ? "une période forte l'est du début à la fin" : "une journée forte l'est du début à la fin";
  text("phrase3", p.tested ? proof(p) : `Mille futurs possibles, en carrés. On suppose qu'${luck}.`);

  if (m.mode === "slot") {
    const load = m.futures.map((f) => m.mean(f, limit)).sort((a, b) => a - b), gap = m.futures.reduce((t, f) => t + m.mean(f, limit) - m.mean(f, m.value), 0) / N;
    const from = d.hour(d.times[limit]);
    counter("haut", "", ""); counter("bas", N - out, "de chances que ce soit le meilleur moment");
    if (here) {
      text("phrase1", `Neuf fois sur dix, ce créneau sera entre ${num(at(load, 0.05))} et ${num(at(load, 0.95))} ${u}.`);
      text("phrase2", p.start_utc === p.reference.start_utc ? "La règle simple choisit le même créneau." : "La règle simple choisit un autre créneau.");
    } else {
      text("phrase1", `Et à partir de ${from} ? ${num(Math.abs(gap))} ${u} de ${gap >= 0 ? "plus" : "moins"} en moyenne.`);
      text("phrase2", `Accepter porte toujours sur la proposition de l'agent : ${$("chiffre").dataset.text}.`);
    }
    return [`Début du créneau`, `à partir de ${from}`];
  }
  if (p.kind === "quantity") {
    const { cost_under: cu, cost_over: co } = p.spec;
    const cost = (v) => m.end.reduce((t, e) => t + (e > v ? cu * (e - v) : co * (v - e)), 0);
    counter("haut", out, "de risque d'en manquer"); counter("bas", N - out, "de chances que ça suffise");
    if (here) {
      const ref = p.reference.value, same = Math.abs(p.value - ref) < Math.max(1, ref * 0.005);
      text("phrase1", `Neuf fois sur dix, il en faudra entre ${num(at(sorted, 0.05))} et ${num(at(sorted, 0.95))}.`);
      if (p.context) known(p); else text("phrase2", (same ? "Le code a recalculé le même chiffre." : `Le code, lui, calcule ${num(ref)}.`) + (cu === co ? "" : cu > co ? ` En manquer coûte ${num(cu / co)} fois plus qu'en avoir trop.` : ` En avoir trop coûte ${num(co / cu)} fois plus qu'en manquer.`));
    } else {
      const more = Math.round((cost(limit) / cost(m.value) - 1) * 100);
      text("phrase1", `Et avec ${num(limit)} ? Se tromper coûterait ${more > 0 ? `${more} % de plus` : more < 0 ? `${-more} % de moins` : "autant"}, en moyenne.`);
      text("phrase2", `Accepter porte toujours sur la proposition de l'agent : ${num(p.value)}.`);
    }
    return ["Quantité à essayer", `${num(limit)} ${u}`];
  }
  const side = m.over ? "au-dessus" : "en dessous";
  counter(m.over ? "haut" : "bas", out, `de risque de passer ${side} de ${num(limit)}`); counter(m.over ? "bas" : "haut", N - out, `de chances de rester ${m.over ? "en dessous" : "au-dessus"}`);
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
  const el = $("chiffre"), scene = $("scene"), cols = +el.dataset.cols;
  const room = (parseFloat(css("--place")) / 100) * scene.clientWidth, free = 0.455 * scene.clientHeight - document.querySelector("main header").offsetHeight - 8;
  const tall = Math.min((parseFloat(css("--haut")) / 100) * scene.clientHeight, cols ? free : free * 1.4); // never over the question
  if (cols) { el.style.fontSize = `${Math.max(2, Math.floor(Math.min(room / cols, tall / ROWS))) * ROWS}px`; return; } // whole squares
  el.style.paddingBottom = /[gjpqy]/.test(el.dataset.text) ? ".2em" : ""; // the line passes under the letters
  el.style.fontSize = "100px";
  el.style.fontSize = `${Math.floor(Math.min((room / el.getBoundingClientRect().width) * 100, tall * 0.8))}px`;
}

function ticks(m) {
  const el = $("temps"), step = m.p.chart.step_seconds, x1 = m.mode === "slot" ? 100 : narrow.matches ? 68 : 70, add = (h, words, left) => { const s = document.createElement("span"); s.textContent = words; s.style.left = left || `max(2.5em, ${((h + 0.5) / m.H) * x1}%)`; if (left) s.className = "fil"; el.append(s); };
  el.replaceChildren();
  if (step >= DAY) { const every = Math.ceil(m.H / 7); for (let h = 0; h < m.H; h += every) add(h, m.d.tick.format(m.d.times[h]).slice(0, narrow.matches ? 1 : 20)); return; }
  const every = m.H > 48 ? 24 : 6, marks = m.d.times.map((t, h) => [h, parseInt(m.d.hour(t), 10)]).filter(([, hour]) => hour % every === 0 && Number.isFinite(hour));
  if (canvas.clientWidth > 840 && (marks.find(([h]) => h > 0)?.[0] ?? 9) / m.H > 0.2) add(0, "Au fil de la journée", "0.75em"); // says what the width is
  for (const [h, hour] of marks) if (h > 0 || el.children.length === 0) add(h, hour === 12 ? "midi" : hour === 0 ? "minuit" : m.d.hour(m.d.times[h]));
}

/* ---------- screens ---------- */

function show(p, enter = false) {
  state.ready = true;
  state.id = p?.id ?? null; state.run = null; state.anim = null;
  $("suite").hidden = true; body.classList.remove("essai");
  const pending = state.list.filter((q) => q.status === "proposed");
  menu(); ideas(); empty(!!state.project && !state.list.length);
  if (!p) {
    state.model = null; body.dataset.state = "attente";
    text("question", "Pas de nouvelle proposition pour l'instant"); squares($("chiffre"), "Rien à décider"); precise("", "");
    counter("haut", "", ""); counter("bas", "", ""); $("temps").replaceChildren();
    text("phrase1", "La prochaine proposition apparaîtra ici toute seule."); text("phrase2", ""); text("phrase3", "");
    $("ancien").hidden = true; $("limite").disabled = true; fit(); G = null; layout(); draw(); return;
  }
  const m = (state.model = build(p)), d = m.d;
  state.limit = state.at = m.value; state.spring = null;
  state.verdict = p.status === "proposed" ? null : p.status === "rejected" ? "refus" : "fait";
  body.dataset.state = state.verdict || "question"; body.dataset.mode = m.mode;
  text("question", question(p, d));
  $("exemple").hidden = !/exemple/.test(p.spec.series_sql);
  if (p.context && p.status === "proposed" && typeof prepare_split === "function") setTimeout(() => { if (current()?.id === p.id) prepare_split(p); }, 1500);
  if (document.body.dataset.vue === "pourquoi") why(); if (document.body.dataset.vue === "memo") tab("memo");
  if (m.mode === "slot") {
    const s = d.times[m.value], e = new Date(s.getTime() + m.len * p.chart.step_seconds * 1000);
    squares($("chiffre"), `${d.hour(s)} à ${d.hour(e)}`); precise(clean(p.action_text || ""), d.day(s));
  } else if (p.kind === "threshold") {
    squares($("chiffre"), p.act ? "Agir" : "Ne pas agir"); precise(clean(p.action_text || ""), d.span);
  } else {
    squares($("chiffre"), num(p.value)); precise(m.unit, d.span);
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
  if (state.verdict === "fait") state.anim = { out: 1, cat: 1, knob: 1 };
  const main = document.querySelector("main");
  main.classList.remove("entree", "ouverture");
  if (enter) opening(); else draw();
  if (state.verdict && pending.length) $("suite").hidden = false;
  if (!state.verdict) prepare("approve", p.id);
}

function refresh() {
  const [label, value] = words();
  text("limite-label", label); $("limite").setAttribute("aria-valuetext", value);
  body.classList.toggle("essai", state.limit !== state.model.value);
}

/* How the forecast did on the same data, on periods hidden from it. */
function proof(p) {
  const { periods: n, gain, unseen, cost_gain: cost } = p.tested, days = (p.spec.horizon * p.chart.step_seconds) / DAY, g = Math.round(Math.abs(gain) * 100);
  const what = days === 1 ? `jours ${unseen ? "jamais vus par Timestral" : "du passé, cachés à Timestral"}` : `${days === 7 ? "semaines" : "périodes"} ${unseen ? "jamais vues par Timestral" : "du passé, cachées à Timestral"}`;
  if (cost !== undefined) {
    const c = Math.round(Math.abs(cost) * 100);
    return `Testé sur ${n} ${what}\u00a0: décider ainsi aurait coûté ${c < 1 ? "autant" : `${c} % de ${cost > 0 ? "moins" : "plus"}`} que recopier la semaine d'avant.`.replace("autant que", "autant que de");
  }
  return `Testé sur ${n} ${what}\u00a0: ${g < 1 ? "aussi juste que recopier la semaine d'avant" : gain > 0 ? `${g} % d'erreur en moins qu'en recopiant la semaine d'avant` : `recopier la semaine d'avant fait mieux, de ${g} %`}.`;
}

function ending(p, m) {
  const who = p.decided?.by || "une personne";
  if (state.verdict === "refus") {
    text("phrase1", `Refusé par ${who}.`); text("phrase2", p.decided?.reason ? `Raison : ${p.decided.reason}` : "Rien n'a été lancé."); text("phrase3", "");
    return;
  }
  const i = chosen(p.id), e = m.mode === "slot" ? m.mean(m.futures[i], m.value) : m.end[i];
  const lead = `Un futur tiré au hasard parmi les ${num(N)}\u00a0: `;
  if (m.mode === "slot") text("phrase1", `${lead}${num(e)} ${m.unit} en moyenne pendant ce créneau.`);
  else if (p.kind === "quantity") text("phrase1", `${lead}il en faut ${num(e)}. Il en ${e > p.value ? `manque ${num(e - p.value)}` : `reste ${num(p.value - e)}`}.`);
  else text("phrase1", `${lead}${m.over ? "la pointe monte" : "le creux descend"} à ${num(e)} ${m.unit}.`);
  text("phrase2", `Accepté par ${who}. C'est une simulation : rien n'a été envoyé.`); text("phrase3", "");
  counter("haut", "", ""); counter("bas", "", "");
}

/* ---------- touching the limit ---------- */

const free = () => state.model && !state.verdict && !$("feuille").open;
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
const WAYS = { hold: "Rester appuyé", face: "Face ID ou Touch ID", app: "Google Authenticator", code: "Code du terminal" };
let asked = null, way = "hold";
const keep = (k, v) => { try { if (v === undefined) return localStorage.getItem(k) || ""; localStorage.setItem(k, v); } catch { return ""; } };

/* The key that came with the terminal's address: it says that a person opened this page. */
if (location.hash.startsWith("#cle=")) { keep("cle", location.hash.slice(5)); history.replaceState(null, "", location.pathname); }
const mine = () => ({ "X-Device": keep("cle") });
const api = async (path, data) => { const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json", ...mine() }, body: JSON.stringify(data) }); return [r, await r.json()]; };

/* Face ID or Touch ID: the device signs this answer, and only this one. */
const b64 = (buffer) => btoa(String.fromCharCode(...new Uint8Array(buffer))).replaceAll("+", "-").replaceAll("/", "_").replaceAll("=", "");
const bytes = (s) => Uint8Array.from(atob(s.replaceAll("-", "+").replaceAll("_", "/")), (c) => c.charCodeAt(0));
let query = null; // asked ahead: a face can only be asked right after the click
async function prepare(verdict, id) {
  query = null;
  if (!window.isSecureContext || !window.PublicKeyCredential) return;
  try { const [, q] = await api("/api/key", { verdict, id }); const [, n] = q.ids.length ? [0, q] : await api("/api/key", { add: true }); if (n.origin === location.origin) query = { ...n, id }; } catch { /* another way, then */ }
}
async function face(name) {
  const q = query, options = { challenge: bytes(q.challenge) };
  query = null;
  if (q.ids.length) {
    const c = await navigator.credentials.get({ publicKey: { ...options, rpId: q.rp, userVerification: "required", allowCredentials: q.ids.map((k) => ({ type: "public-key", id: bytes(k) })) } });
    return { key: { id: c.id, client: b64(c.response.clientDataJSON), device: b64(c.response.authenticatorData), signature: b64(c.response.signature) } };
  }
  const c = await navigator.credentials.create({ publicKey: { ...options, rp: { id: q.rp, name: "Ronron" }, user: { id: crypto.getRandomValues(new Uint8Array(16)), name, displayName: name },
    pubKeyCredParams: [{ type: "public-key", alg: -7 }], authenticatorSelection: { residentKey: "preferred", userVerification: "required" } } });
  return { add: { id: c.id, client: b64(c.response.clientDataJSON), device: b64(c.response.getAuthenticatorData()), public: b64(c.response.getPublicKey()) } };
}

/* What deserves a look before the yes. The more there is, the longer the button must be held. */
function watch(p, m) {
  const out = [], week = p.chart.same_time_last_week;
  if (p.context) out.push(`L'équipe a corrigé la prévision : « ${p.context.quote} »`);
  if (p.kind === "quantity") {
    const risk = Math.round(count(m, m.value) / (N / 100)), before = p.spec.aggregate === "max" || week.includes(null) ? 0 : week.reduce((a, b) => a + b, 0), gap = before ? Math.round((p.value / before - 1) * 100) : 0;
    if (risk >= 40) out.push(`${risk} % de risque d'en manquer.`);
    if (Math.abs(gap) >= 20) out.push(`${Math.abs(gap)} % de ${gap > 0 ? "plus" : "moins"} que la semaine d'avant.`);
  }
  if (!p.tested) out.push("Pas assez d'historique pour tester la prévision."); else if ((p.tested.cost_gain ?? p.tested.gain) < 0) out.push("Sur le passé, recopier la semaine d'avant coûtait moins cher.");
  return out;
}

function ask(verdict) {
  const m = state.model, p = m.p, what = $("chiffre").dataset.text, no = verdict === "reject";
  asked = verdict; home();
  text("titre", `${no ? "Refuser" : "Accepter"} ${p.kind === "quantity" ? `${what} ${p.spec.unit}` : `« ${what} »`}`);
  const flags = no ? [] : watch(p, m);
  text("avant-titre", flags.length ? "À regarder avant" : "Rien d'inhabituel."); $("avant-titre").hidden = no;
  $("avant").replaceChildren(...flags.map((f) => { const li = document.createElement("li"); li.textContent = f; return li; }));
  state.hold = { needs: [2, 3.5, 5][Math.min(2, flags.length)] };
  $("pourquoi").hidden = !no; text("erreur", ""); $("code").value = ""; cells();
  $("nom").value ||= keep("nom") || state.operator || ""; $("nom").parentElement.hidden = !!$("nom").value;
  const can = { hold: state.mine, face: !!query, app: state.mine || state.app, code: true };
  $("maniere").replaceChildren(...Object.entries(WAYS).filter(([k]) => can[k]).map(([k, t]) => new Option(t, k)));
  way = can[keep("maniere")] ? keep("maniere") : state.mine ? "hold" : "code"; $("maniere").value = way;
  choice(); $("feuille").showModal();
  if (!$("nom").value) $("nom").focus(); else if (no) $("raison").focus(); else if (way === "hold") finger.focus({ focusVisible: false });
}

/* One way at a time on the sheet. */
async function choice() {
  const no = asked === "reject", free = no && state.mine, f = $("feuille"), digits = !free && (way === "app" || way === "code");
  f.dataset.way = free ? "simple" : way; text("erreur", way === "code" && state.locked ? LOCKED : "");
  $("cases").hidden = !digits; $("appui").hidden = free || way !== "hold"; $("envoyer").hidden = !free && way === "hold"; $("facon").hidden = free; $("qr").hidden = true;
  text("envoyer", way === "face" && !free ? "Utiliser Face ID ou Touch ID" : no ? "Refuser" : "Accepter"); $("envoyer").disabled = digits && way === "code" && state.locked;
  figure(String(Math.ceil(state.hold.needs)));
  text("consigne", free ? "" : { hold: `Garde le doigt sur le bouton ${num(Math.ceil(state.hold?.needs || 5))} secondes : les 999 autres futurs s'éteignent. Si tu lâches, ils reviennent.`, face: "L'agent n'a pas ton visage, ni ton doigt.",
    app: "Entre les 6 chiffres de ton application.", code: "Entre les 6 chiffres affichés dans ton terminal." }[way]);
  if (way === "app" && !free && !state.app) {
    const [r, d] = await api("/api/app", {});
    if (!r.ok) return;
    const n = d.rows.length, svg = `<svg viewBox="-2 -2 ${n + 4} ${n + 4}" role="img" aria-label="QR code"><path d="${d.rows.map((row, y) => [...row.matchAll(/1+/g)].map((x) => `M${x.index} ${y}h${x[0].length}v1h-${x[0].length}z`).join("")).join("")}"/></svg>`;
    $("qr").innerHTML = svg; $("qr").href = d.uri; $("qr").hidden = false;
    text("consigne", "Une seule fois : scanne ce carré avec l'application, ou touche-le sur ton téléphone. Puis entre les 6 chiffres.");
  }
  if (digits && $("nom").value) $("code").focus();
}
$("maniere").addEventListener("change", (e) => { way = e.target.value; keep("maniere", way); choice(); });
$("oui").addEventListener("click", () => ask("approve"));
$("non").addEventListener("click", () => ask("reject"));
$("annuler").addEventListener("click", () => $("feuille").close());
$("feuille").addEventListener("close", () => { if (!state.verdict) { state.anim = null; draw(); prepare("approve", state.id); } });

function cells() {
  const v = $("code").value;
  document.querySelectorAll("#cases i").forEach((c, k) => { c.textContent = v[k] || ""; c.className = k === Math.min(v.length, 5) ? "ici" : ""; });
}
$("code").addEventListener("input", (e) => {
  e.target.value = e.target.value.replace(/\D/g, "").slice(0, 6); cells(); text("erreur", "");
  if (e.target.value.length === 6 && $("nom").value.trim()) $("cle").requestSubmit();
});

function wrong(message, field) {
  text("erreur", message);
  if (field === "operator") $("nom").parentElement.hidden = false;
  if (field === "code") { $("code").value = ""; cells(); $("cases").classList.remove("non"); void $("cases").offsetWidth; $("cases").classList.add("non"); }
  $({ operator: "nom", code: "code" }[field] || "annuler").focus();
}

/* Every way ends here. */
async function answer(proof) {
  const id = state.id, operator = $("nom").value.trim();
  const [r, data] = await api("/api/decide", { id, verdict: asked, operator, how: way, reason: asked === "reject" ? $("raison").value : "", ...proof });
  if (!r.ok) {
    if (r.status === 423) { state.locked = true; state.etag = null; }
    wrong(r.status === 423 ? LOCKED : data.field === "code" ? "Ce n'est pas le bon code." : data.field === "key" ? "Je ne t'ai pas reconnu. Réessaie, ou choisis une autre façon."
      : r.status === 409 ? "Cette proposition a déjà été décidée." : "La décision n'a pas pu être enregistrée.", data.field);
    return false;
  }
  keep("nom", operator); $("raison").value = "";
  await load();
  state.verdict = "fait"; $("feuille").close(); // the futures are already out: they stay out
  body.classList.add("bascule"); show(state.list.find((q) => q.id === id));
  if (asked === "approve") { if (way !== "hold") play({ out: [200, 2600] }); Ronron.happy(); }
  setTimeout(() => { body.classList.remove("bascule"); paint(); }, 3400);
  if (!$("suite").hidden) $("suite").focus({ focusVisible: false });
  return true;
}

$("cle").addEventListener("submit", async (e) => {
  e.preventDefault();
  if (!$("nom").value.trim()) return wrong("Il faut un nom : c'est toi qui décides.", "operator");
  const simple = $("feuille").dataset.way === "simple", send = $("envoyer");
  if (!simple && way === "hold") return;
  if (!$("cases").hidden && $("code").value.length < 6) return wrong("Il manque des chiffres.", "code");
  send.disabled = true;
  try { await answer(simple ? {} : way === "face" ? await face($("nom").value.trim()) : { code: $("code").value }); }
  catch (err) { wrong(err.name === "NotAllowedError" ? "Annulé. Réessaie, ou choisis une autre façon." : "L'écran ne répond plus. Est-il toujours lancé dans le terminal ?"); }
  finally { send.disabled = false; if (way === "face") prepare(asked, state.id); }
});

/* A finger on the button: each square that fills puts futures out; let go, and they come back. */
const finger = $("appui"), bits = Array.from({ length: 110 }, (_, i) => { const b = document.createElement("i"); b.style.order = (i * 37) % 110; return b; });
$("carres").append(...bits);

/* The seconds left, in squares: the same squares move from one figure to the next, and end as a tick. */
GLYPHS["Oui"] = "...... ...... .....# ....## #..##. ##.##. .###.. ..#... ......";
const dots = Array.from({ length: 38 }, () => document.createElement("i"));
$("pixels").append(...dots);
function figure(c) {
  if ($("reste").textContent === c) return;
  text("reste", c);
  const on = GLYPHS[c].split(" ").flatMap((row, y) => [...row].flatMap((q, x) => (q === "#" ? [[x + 2, y + 1]] : [])));
  dots.forEach((d, i) => { const [x, y] = on[Math.floor((i * on.length) / dots.length)]; d.style.transform = `translate(${x * 100}%, ${y * 100}%)`; d.style.transitionDelay = `${(i * 7) % 90}ms`; });
}
let press = null;
function pressing(p) {
  state.anim = { out: p, cat: 1, knob: 1 - p, held: true }; draw();
  bits.forEach((b, i) => b.classList.toggle("on", i < p * 110));
  figure(String(Math.max(0, Math.ceil(state.hold.needs * (1 - p))) || "Oui"));
}
async function down() {
  if (press) return;
  if (!$("nom").value.trim()) return wrong("Il faut un nom : c'est toi qui décides.", "operator");
  const me = (press = { p: 0 }), t0 = performance.now(), token = api("/api/hold", { id: state.id }); text("erreur", "");
  const tick = async (now) => {
    if (press !== me) return;
    me.p = Math.min(1, (now - t0) / 1000 / state.hold.needs); pressing(me.p);
    if (me.p < 1) return requestAnimationFrame(tick);
    const said = $("consigne").textContent; me.done = true; text("consigne", "C'est noté. J'enregistre ta décision."); finger.classList.add("garde");
    try { const [, { hold }] = await token; if (await answer({ hold })) { press = null; return; } } catch { wrong("L'écran ne répond plus. Est-il toujours lancé dans le terminal ?"); }
    finally { finger.classList.remove("garde"); text("consigne", said); }
    press = null; pressing(0);
  };
  requestAnimationFrame(tick);
}
function up() {
  if (!press || press.done) return;
  const from = press.p, t0 = performance.now(); press = null; if (from > 0.15) text("erreur", "Encore un peu : reste appuyé jusqu'au bout.");
  const back = (now) => { if (press || !$("feuille").open) return; const p = from * (1 - ease((now - t0) / 420)); pressing(p < 0.004 ? 0 : p); if (p >= 0.004) requestAnimationFrame(back); };
  requestAnimationFrame(back);
}
finger.addEventListener("pointerdown", (e) => { if (e.button) return; finger.setPointerCapture(e.pointerId); down(); });
for (const ev of ["pointerup", "pointercancel", "lostpointercapture", "blur"]) finger.addEventListener(ev, up);
finger.addEventListener("keydown", (e) => { if (e.key === " " || e.key === "Enter") { e.preventDefault(); if (!e.repeat) down(); } });
finger.addEventListener("keyup", up);
for (const ev of ["contextmenu", "touchstart"]) finger.addEventListener(ev, (e) => e.preventDefault(), { passive: false });

/* ---------- proposals, live ---------- */

async function load(conditional = false) {
  const headers = mine();
  if (conditional && state.etag) headers["If-None-Match"] = state.etag;
  const r = await fetch("/api/proposals", { headers });
  if (r.status === 304) return true;
  if (!r.ok) return false;
  const data = await r.json(), moved = state.project && state.project !== data.project.id; state.list = data.proposals; state.project = data.project.id; state.projects = data.projects; Object.assign(state, { locked: data.locked, mine: data.mine, operator: data.operator, app: data.app });
  if (typeof wear === "function" && !$("projet").open && JSON.stringify(data.project) !== state.look) { state.look = JSON.stringify(data.project); wear(data.project); }
  if (moved) { state.list.forEach((p) => state.seen.add(p.id)); tab("decider"); show(pending() || state.list[0] || null, true); } // another project was opened, here or on another screen
  state.etag = $("projet").open ? null : r.headers.get("ETag");
  return true;
}
const pending = () => state.list.find((p) => p.status === "proposed");
const current = () => state.list.find((p) => p.id === state.id);

async function poll() {
  try {
    const previous = state.list;
    if (!document.hidden && (await load(true))) {
      const fresh = state.list.filter((p) => p.status === "proposed" && !state.seen.has(p.id));
      state.list.forEach((p) => state.seen.add(p.id));
      const p = current();
      if (fresh.length && (!p || (p.status !== "proposed" && !$("feuille").open))) show(fresh[0], true);
      else if (p && !state.verdict && p.status !== "proposed" && !$("feuille").open) show(p); // decided elsewhere
      else if (state.list !== previous) menu();
    }
  } catch { /* the terminal was closed: keep what is on screen */ }
  setTimeout(poll, 3000);
}
$("suite").addEventListener("click", () => show(pending() || null, true));

new ResizeObserver(() => { if (state.model) ticks(state.model); fit(); G = null; layout(); draw(); }).observe(canvas);

addEventListener("DOMContentLoaded", async () => { // talk.js is there by then
  try { await load(); } catch { /* shown as waiting */ }
  state.list.forEach((p) => state.seen.add(p.id));
  show(state.list.find((p) => p.id === location.hash.slice(1)) || pending() || null, true);
  setTimeout(poll, 3000);
});
