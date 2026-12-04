"use strict";
/* Ronron, the cat you talk to. A nod to Mistral's cat, as a younger brother: few big squares, three oranges, a face of
   three dark squares. His own drawing, his own collar. */

const Ronron = (() => {
  const HEAD = ["..l.....d..", "..ll...ld..", "..looooood.", ".lloooooold", ".loooooooo d".replace(" ", "")];
  const BODY = ["..bbbbbbb...", ".loooyoood..", ".loooooolld.", "dlloooooood.", "looooollloodd", "dollooooooood"];
  const TAILS = [
    [[13, 9], [13, 8], [13, 7], [14, 6], [14, 5], [13, 4]], // at rest
    [[13, 9], [13, 8], [14, 7], [14, 6], [13, 5], [12, 4]], // beating
    [[13, 9], [13, 8], [13, 7], [13, 6], [13, 5], [14, 4], [14, 3]], // up, pleased
  ];
  const FUR = { o: "#ff8005", l: "#ff6d20", d: "#fa5314", k: "#16161f", y: "#fac83c" };
  const WIDE = 15, TALL = 13, still = matchMedia("(prefers-reduced-motion: reduce)");
  const c = document.getElementById("ronron"), g = c.getContext("2d");
  const at = { eyes: 1, x: 0, y: 0, tail: 0, head: 0, jump: 0, squash: 0 };
  let last = "", beat = null, scene = null;

  function draw() {
    const k = Math.floor(c.clientWidth / WIDE), dpr = Math.min(devicePixelRatio || 1, 3), collar = getComputedStyle(c).getPropertyValue("--collier").trim();
    const key = JSON.stringify([at, k, dpr, collar]);
    if (!k || key === last) return;
    last = key;
    c.width = c.clientWidth * dpr; c.height = c.clientHeight * dpr; g.setTransform(dpr, 0, 0, dpr, 0, 0);
    const color = { ...FUR, b: collar }, square = (x, y, q) => { if (color[q]) { g.fillStyle = color[q]; g.fillRect(x * k, y * k, k, k); } };
    const put = (rows, y0) => rows.forEach((row, y) => [...row].forEach((q, x) => square(x, y0 + y, q)));
    const top = TALL - 11 - at.jump, head = top + at.head + at.squash;
    for (const [x, y] of TAILS[at.tail]) square(x, top + y, "d");
    put(at.squash ? [BODY[0], ...BODY.slice(2)] : BODY, top + 5 + at.squash);
    put(HEAD, head);
    const x = 5 + at.x, y = head + 3;
    if (at.eyes) { square(x - 1, y, "k"); square(x + 1, y, "k"); } else { // shut: two thin lines
      g.fillStyle = FUR.k;
      for (const e of [x - 1, x + 1]) g.fillRect(e * k, (y + 0.62) * k, k, Math.max(2, k * 0.3));
    }
    square(x, y + 1, "k");
  }
  const pose = (change) => { Object.assign(at, change); draw(); };
  const rest = () => { if (!beat) pose({ eyes: 1, head: 0, jump: 0, tail: 0, squash: 0 }); };

  /* A short scene: one pose after another, then back to rest. */
  function play(poses, pace) {
    clearInterval(scene); scene = null;
    if (still.matches) return;
    let i = 0;
    const step = () => { if (i < poses.length) pose(poses[i++]); else { clearInterval(scene); scene = null; rest(); } };
    step(); scene = setInterval(step, pace);
  }

  return {
    draw,
    get busy() { return !!beat; },
    /* While he works, he reads from left to right and his tail beats. */
    work(on) {
      clearInterval(beat); clearInterval(scene); beat = scene = null;
      if (!on) { at.x = 0; return rest(); }
      let i = 0;
      beat = setInterval(() => { i++; if (!still.matches) pose({ eyes: 1, x: [-1, 0, 1, 0][i % 4], head: 0, jump: 0, squash: 0, tail: i % 2 }); }, 240);
    },
    happy() { if (!beat) play([{ squash: 1, eyes: 0 }, { squash: 0, jump: 1, tail: 2 }, { jump: 2 }, { jump: 1 }, { jump: 0, squash: 1 }, { squash: 0, tail: 1 }, { tail: 2 }, { tail: 1 }, { tail: 2 }, { tail: 1 }], 90); },
    blink() { if (!beat && !scene) play([{ eyes: 0 }], 130); },
    notice() { if (!beat && !scene) play([{ tail: 2 }, { tail: 1 }, { tail: 2 }, { tail: 1 }, { tail: 2 }], 120); },
    /* His face turns to the pointer, wherever it is. */
    look(px) {
      if (beat || still.matches) return;
      const r = c.getBoundingClientRect(), dx = px - (r.left + r.width * 0.36);
      pose({ x: Math.abs(dx) < 40 ? 0 : Math.sign(dx) });
    },
  };
})();

addEventListener("pointermove", (e) => Ronron.look(e.clientX), { passive: true });
document.getElementById("chat").addEventListener("pointerenter", () => Ronron.notice());
document.getElementById("chat").addEventListener("click", () => { Ronron.happy(); document.getElementById("phrase").focus(); });
setInterval(() => { if (!document.hidden) Ronron.blink(); }, 5200);
new ResizeObserver(() => Ronron.draw()).observe(document.getElementById("ronron"));
