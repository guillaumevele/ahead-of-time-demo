"use strict";
/* Data without code: a file, a table copied from a spreadsheet, or a file sent from someone else's phone. */

let seenFiles = null; // what the team had already sent when the page opened
const away = async (path) => { const r = await fetch(`/cahier/${path}`); if (!r.ok) throw new Error(r.status); return r; };

/* The same doors, in the sheet or, when a project is new, in the middle of the page. */
function empty(yes) {
  document.body.classList.toggle("vide", yes);
  if (yes && !$("donnees").open) { $("vide").append($("portes"), $("arrives")); phone(); }
}
$("ajouter").addEventListener("click", () => { $("d-titre").after($("portes"), $("arrives")); $("donnees").showModal(); phone(); });
$("donnees").addEventListener("close", () => empty(document.body.classList.contains("vide")));
$("d-ferme").addEventListener("click", () => $("donnees").close());
$("choisir").addEventListener("click", () => $("fichier").click());
$("fichier").addEventListener("change", () => $("donnees").close());
$("colle").addEventListener("paste", (e) => {
  const t = (e.clipboardData.getData("text/plain") || "").trim(); if (!t) return;
  e.preventDefault(); $("donnees").close();
  if (/^(select|with)\s/i.test(t)) return say(t);
  const sep = t.includes("\t") ? "tsv" : "csv"; take(new File([t], `tableau.${sep}`, { type: "text/plain" }));
});

/* Only on the private link: a square to scan, and what arrives. */
async function phone() {
  if ($("d-qr").firstChild) return;
  try {
    const { lien, qr } = await (await away("depot-lien")).json(), rows = qr.split("\n").filter(Boolean), n = rows.length + 4;
    $("d-qr").innerHTML = `<svg viewBox="0 0 ${n} ${n}" role="img" aria-label="QR code"><rect width="${n}" height="${n}" fill="#fff"/><path d="${rows.map((r, y) => [...r].map((c, x) => (c === "1" ? `M${x + 2} ${y + 2}h1v1h-1z` : "")).join("")).join("")}"/></svg>`;
    $("d-qr").title = lien; $("telephone").hidden = false;
  } catch { /* on this computer only */ }
}
async function arrived() {
  if (document.hidden) return;
  let list; try { list = await (await away("depots")).json(); } catch { return; }
  if (!Array.isArray(list)) return;
  const fresh = seenFiles === null ? [] : list.filter((f) => !seenFiles.has(f.id)); seenFiles = new Set(list.map((f) => f.id));
  $("arrives").replaceChildren(...list.slice(0, 4).map((f) => { const b = make("button", "", make("strong", "", f.nom), make("span", "", [f.de && `de ${f.de}`, f.note].filter(Boolean).join(", "))); b.type = "button"; b.onclick = () => bring(f); return make("li", "", b); }));
  if (fresh.length && !Ronron.busy) { const f = fresh[0], b = make("button", "", `Regarder ${f.nom}`); b.type = "button"; b.onclick = () => bring(f); parole(`${f.de || "Quelqu'un"} m'a envoyé un fichier.`, f.note); $("idees").replaceChildren(b); Ronron.notice(); }
}
async function bring(f) {
  $("donnees").close(); parole("Je vais chercher le fichier.", f.nom);
  try { take(new File([await (await away(`depots/${f.id}`)).blob()], f.nom)); } catch { parole("Je n'ai pas pu prendre ce fichier. Réessaie.", f.nom); }
}
arrived(); setInterval(arrived, 8000);
