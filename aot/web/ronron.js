"use strict";
/* Ronron, the cat you talk to. A nod to Mistral's cat, as a younger brother: few big squares, three oranges, a face of
   three dark squares. His own drawing, his own collar. What he does on screen is what the agent is doing. */

const Ronron = (() => {
  const HEAD = ["..l.....d..", "..ll...ld..", "..looooood.", ".lloooooold", ".looooooood"];
  const BODY = ["..bbbbbbb...", ".loooyoood..", ".loooooolld.", "dlloooooood.", "looooollloodd", "dollooooooood"];
  const TAILS = [
    [[13, 9], [13, 8], [13, 7], [14, 6], [14, 5], [13, 4]], // at rest
    [[13, 9], [13, 8], [14, 7], [14, 6], [13, 5], [12, 4]], // beating
    [[13, 9], [13, 8], [13, 7], [13, 6], [13, 5], [14, 4], [14, 3]], // up, pleased
  ];
  const FUR = { o: "#ff8005", l: "#ff6d20", d: "#fa5314", k: "#16161f", y: "#fac83c", // the cat
    g: "#f1f1ea", h: "#cfcfc4", p: "#ffe066", q: "#c9a300", s: "#ffffff", r: "#e4590c", v: "#2338d9", a: "#bcd4ff" }; // what he holds
  const WIDE = 15, TALL = 15, still = matchMedia("(prefers-reduced-motion: reduce)");
  const c = document.getElementById("ronron"), g = c.getContext("2d");
  const at = { eyes: 1, x: 0, y: 0, tail: 0, head: 0, jump: 0, squash: 0, task: "", f: 0 };
  let last = "", beat = null, scene = null, idle = null;

  /* Each task is a small drawing in front of him; f is the frame. Rows are counted from the top of his head. */
  const block = (rows, x0, y0) => rows.flatMap((row, y) => [...row].map((q, x) => [x0 + x, y0 + y, q]));
  const TASKS = {
    // he thinks: three squares come up
    think: (f) => [[10, -1, "k"], [12, -2, "k"], [14, -3, "k"]].slice(0, 1 + (f % 3)),
    // he reads the team's note, line after line
    read: (f) => [...block(["ppppp", "pqqqp", "ppppp", "pqqpp", "ppppp"], 3, 6), [3 + (f % 5), 7 + 2 * (Math.floor(f / 5) % 2), "r"], [2, 8, "l"], [8, 8, "d"]],
    // he looks for days like this one: the calendar turns
    compare: (f) => [...block(["rrrrr", "sssss", "sssss", "sssss", "sssss"], 3, 6), ...[[4, 8], [6, 8], [4, 9], [6, 9]].map(([x, y], i) => [x + (i === f % 4 ? 0 : 0), y, i === f % 4 ? "v" : "h"]), ...(f % 4 === 3 ? block(["sssss"], 3, 5) : [])],
    // he looks ahead: the futures move in the ball
    forecast: (f) => [...block([".aaa.", "aaaaa", "aaaaa", "aaaaa", ".aaa."], 3, 5), ...[0, 1, 2, 3].map((i) => [3 + i + (f % 2), 7 + [0, 1, -1, 0][(i + f) % 4], i % 2 ? "v" : "r"]), ...block(["kkk"], 4, 10), [2, 8 - (f % 2), "l"], [8, 7 + (f % 2), "d"]],
    // he writes the proposal: the paws take turns
    decide: (f) => [...block(["ggggggg", "ggggggg", "gggyggg", "ggggggg", "hhhhhhh"], 2, 6), [1, 9 - (f % 2), "l"], [9, 8 + (f % 2), "d"], [1, 10, "h"], [9, 10, "h"]],
    sleep: (f) => [[10, -1, "s"], [12, -2, "s"], [13, -3, "s"]].slice(0, f % 4),
  };

  function draw() {
    const k = Math.floor(c.clientWidth / WIDE), dpr = Math.min(devicePixelRatio || 1, 3), style = getComputedStyle(c), collar = style.getPropertyValue("--collier").trim();
    const key = JSON.stringify([at, k, dpr, collar]);
    if (!k || key === last) return;
    last = key;
    c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const color = { ...FUR, b: collar };
    if (at.task === "think" || at.task === "sleep") color.k = color.s = style.color; // seen on any ground
    const square = (x, y, q, set = color) => { if (set[q]) { g.fillStyle = set[q]; g.fillRect(x * k, y * k, k, k); } };
    const put = (rows, y0) => rows.forEach((row, y) => [...row].forEach((q, x) => square(x, y0 + y, q)));
    const top = TALL - 11 - at.jump, head = top + at.head + at.squash;
    for (const [x, y] of TAILS[at.tail]) square(x, top + y, "d");
    const trunk = BODY.slice(1 + at.squash).map((row) => row.replace("y", "o"));
    put(trunk, top + 6 + at.squash);
    put(HEAD, head);
    put([BODY[0], ".....y....."], head + 5); // the collar and its bell follow the head
    const x = 5 + at.x, y = head + 3 + at.y, face = { k: FUR.k };
    if (at.eyes) { square(x - 1, y, "k", face); square(x + 1, y, "k", face); } else { // shut: two thin lines
      g.fillStyle = FUR.k;
      for (const e of [x - 1, x + 1]) g.fillRect(e * k, (y + 0.62) * k, k, Math.max(2, k * 0.3));
    }
    square(x, y + 1, "k", face);
    if (at.task) for (const [px, py, q] of TASKS[at.task](at.f)) square(px, top + py, q, at.task === "forecast" ? FUR : color);
  }
  const coat = ([o, l, d]) => { Object.assign(FUR, { o, l, d }); last = ""; draw(); };
  const pose = (change) => { Object.assign(at, change); draw(); };
  const rest = () => { if (!beat) pose({ eyes: 1, y: 0, head: 0, jump: 0, tail: 0, squash: 0, task: "", f: 0 }); };

  /* A short scene: one pose after another, then back to rest. */
  function play(poses, pace) {
    clearInterval(scene); scene = null;
    if (still.matches) return;
    let i = 0;
    const step = () => { if (i < poses.length) pose(poses[i++]); else { clearInterval(scene); scene = null; rest(); } };
    step(); scene = setInterval(step, pace);
  }

  function wake() {
    clearTimeout(idle);
    if (at.task === "sleep") { clearInterval(scene); scene = null; rest(); }
    idle = setTimeout(() => { // nobody moves: he sleeps
      if (beat || scene || still.matches) return;
      let f = 0;
      pose({ eyes: 0, task: "sleep", head: 1, tail: 0, x: 0 });
      scene = setInterval(() => pose({ f: ++f, head: f % 4 < 2 ? 1 : 0 }), 800);
    }, 50000);
  }

  return { coat,
    draw, wake,
    get busy() { return !!beat; },
    /* While he works, he shows what he is doing; `step` is the agent's own step. */
    work(on) {
      clearInterval(beat); clearInterval(scene); beat = scene = null;
      if (!on) { at.x = 0; rest(); return wake(); }
      let f = 0;
      pose({ task: "think", f: 0, eyes: 1, head: 0, jump: 0, squash: 0 });
      beat = setInterval(() => {
        f++;
        const low = at.task !== "think";
        if (!still.matches) pose({ f, x: at.task === "decide" ? 0 : [-1, 0, 1, 0][Math.floor(f / 2) % 4], y: low && f % 12 < 10 ? 0 : 0, eyes: f % 14 ? 1 : 0, tail: Math.floor(f / 2) % 2 });
      }, 170);
    },
    step(name) { if (beat && TASKS[name]) pose({ task: name }); },
    happy() { if (!beat) play([{ task: "", squash: 1, eyes: 0 }, { squash: 0, jump: 1, tail: 2 }, { jump: 2 }, { jump: 1 }, { jump: 0, squash: 1 }, { squash: 0, jump: 1, tail: 1 }, { jump: 0, tail: 2 }, { tail: 1 }, { tail: 2 }, { tail: 1 }], 90); },
    blink() { if (!beat && !scene) play([{ eyes: 0 }], 130); },
    notice() { if (!beat && !scene) play([{ tail: 2 }, { tail: 1 }, { tail: 2 }, { tail: 1 }, { tail: 2 }], 120); },
    /* His face turns to the pointer, wherever it is. */
    look(px) {
      wake();
      if (beat || scene || still.matches) return;
      const r = c.getBoundingClientRect(), dx = px - (r.left + r.width * 0.36);
      pose({ x: Math.abs(dx) < 40 ? 0 : Math.sign(dx) });
    },
    /* All his squares, for the opening: [column, row, colour, is an eye]. */
    squares() {
      const color = { ...FUR, b: getComputedStyle(c).getPropertyValue("--collier").trim() === "#ffffff" ? "#ffffff" : "#2338d9" }, out = new Map();
      const put = (x, y, q, eye = false) => { if (color[q]) out.set(`${x},${y}`, [x, y, color[q], eye]); };
      for (const [x, y] of TAILS[2]) put(x, y, "d");
      BODY.forEach((row, y) => [...row].forEach((q, x) => put(x, y + 5, q)));
      HEAD.forEach((row, y) => [...row].forEach((q, x) => put(x, y, q)));
      put(4, 3, "k", true); put(6, 3, "k", true); put(5, 4, "k");
      return [...out.values()];
    },
  };
})();

addEventListener("pointermove", (e) => Ronron.look(e.clientX), { passive: true });
addEventListener("keydown", () => Ronron.wake());
document.getElementById("chat").addEventListener("pointerenter", () => Ronron.notice());
document.getElementById("chat").addEventListener("click", () => { Ronron.happy(); document.getElementById("phrase").focus(); });
setInterval(() => { if (!document.hidden) Ronron.blink(); }, 5200);
new ResizeObserver(() => Ronron.draw()).observe(document.getElementById("ronron"));
Ronron.wake();
