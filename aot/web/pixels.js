"use strict";
/* Everything the machine works out is made of squares: the figures, the thousand futures, and Ronron.
   Everything people say is on paper. */

const GLYPHS = {
  0: ".####. ###### ##..## ##..## ##..## ##..## ##..## ###### .####.",
  1: "..##.. .###.. ####.. ..##.. ..##.. ..##.. ..##.. ###### ######",
  2: ".####. ###### ##..## ....## ..#### .####. ###... ###### ######",
  3: ".####. ###### ##..## ....## ..###. ....## ##..## ###### .####.",
  4: "...### ..#### .##.## ##..## ##..## ###### ###### ....## ....##",
  5: "###### ###### ##.... #####. ###### ....## ##..## ###### .####.",
  6: ".####. ###### ##.... #####. ###### ##..## ##..## ###### .####.",
  7: "###### ###### ....## ...##. ...##. ..##.. ..##.. ..##.. ..##..",
  8: ".####. ###### ##..## .####. ###### ##..## ##..## ###### .####.",
  9: ".####. ###### ##..## ##..## ###### .##### ....## ###### .####.",
  h: "##.... ##.... ##.... #####. ###### ##..## ##..## ##..## ##..##",
  "à": ".##... ..##.. ...... .####. ....## .##### ##..## ##..## .#####",
  "%": "##...## ##..##. ....##. ...##.. ...##.. ..##... ..##... .##..## ##...##",
  " ": ". . . . . . . . .",
};
const ROWS = 9;

/* Writes a figure with squares; words keep the page's typeface. The text itself stays readable by a screen reader. */
function squares(el, s) {
  el.dataset.text = s;
  const marks = [...s.replace(/[  ]/g, " ")].map((c) => GLYPHS[c]?.split(" "));
  if (document.body.dataset.style === "sobre" || s === "" || !s.match(/\d/) || marks.some((m) => !m)) { el.textContent = s; el.dataset.cols = ""; return; }
  let x = 0, d = "";
  for (const m of marks) {
    m.forEach((row, y) => { for (const run of row.matchAll(/#+/g)) d += `M${x + run.index} ${y}h${run[0].length}v1h-${run[0].length}z`; });
    x += m[0].length + 1;
  }
  const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg"), path = document.createElementNS(svg.namespaceURI, "path");
  svg.setAttribute("viewBox", `0 0 ${x - 1} ${ROWS}`); svg.setAttribute("role", "img"); svg.setAttribute("aria-label", s);
  path.setAttribute("d", d); svg.append(path);
  el.replaceChildren(svg); el.dataset.cols = x - 1;
}
