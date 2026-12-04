"use strict";
/* The page in English (AOT_LANG=en): every sentence is translated as it appears. The French page is untouched. */

if (document.documentElement.lang === "en") {
  const WORD = { lundi: "Monday", mardi: "Tuesday", mercredi: "Wednesday", jeudi: "Thursday", vendredi: "Friday", samedi: "Saturday", dimanche: "Sunday",
    janvier: "January", "février": "February", mars: "March", avril: "April", mai: "May", juin: "June", juillet: "July", "août": "August",
    septembre: "September", octobre: "October", novembre: "November", "décembre": "December", passages: "bikes" };
  const n = "([\\d ,.]+)";
  const SAID = [
    ["Décider", "Decide"], ["Mémo", "Memory"], ["Ajouter des données", "Add data"], ["Style graphique", "Graphic style"], ["Style sobre", "Plain style"], ["Dépose ton fichier ici", "Drop your file here"],
    ["Refuser", "Refuse"], ["Accepter", "Accept"], ["À regarder avant", "Worth a look first"], ["Rien d'inhabituel\\.", "Nothing unusual."], ["L'équipe a corrigé la prévision : (.+)", "The team corrected the forecast: $1"], ["(\\d+) % de risque d'en manquer\\.", "$1% risk of running out."],
    ["(\\d+) % de (plus|moins) que la semaine d'avant\\.", (_, a, b) => `${a}% ${b === "plus" ? "more" : "less"} than the week before.`], ["Pas assez d'historique pour tester la prévision\\.", "Not enough history to test the forecast."], ["Sur le passé, recopier la semaine d'avant coûtait moins cher\\.", "In the past, copying the week before cost less."],
    ["Façon d'accepter", "How to accept"], ["Rester appuyé", "Press and hold"], ["Face ID ou Touch ID", "Face ID or Touch ID"], ["Utiliser Face ID ou Touch ID", "Use Face ID or Touch ID"], ["Code du terminal", "Code of the terminal"], ["Oui", "Yes"],
    ["Garde le doigt sur le bouton : .+", "Keep your finger on the button: the 999 other futures go out. Let go, and they come back."], ["L'agent n'a pas ton visage, ni ton doigt\\.", "The agent has neither your face nor your finger."],
    ["Entre les 6 chiffres de ton application\\.", "Type the 6 digits of your app."], ["Entre les 6 chiffres affichés dans ton terminal\\.", "Type the 6 digits shown in your terminal."], ["Une seule fois : scanne .+", "Only once: scan this square with the app, or tap it on your phone. Then type the 6 digits."],
    ["Ce n'est pas le bon code\\.", "This is not the right code."], ["Je ne t'ai pas reconnu\\. .+", "I did not recognise you. Try again, or another way."], ["Annulé\\. .+", "Cancelled. Try again, or another way."], ["L'agent ne peut pas valider à ta place\\.", "The agent cannot decide for you."], ["Décision suivante", "Next decision"],
    ["Revenir à la proposition", "Back to the proposal"], ["Envoyer", "Send"], ["Annuler", "Cancel"], ["Ton nom ?", "Your name "], ["Pourquoi \\?", "Why?"], ["J'enregistre", "Saving"],
    ["Entre les 6 chiffres affichés dans ton terminal\\. L'agent ne peut pas valider à ta place\\.", "Type the 6 digits shown in your terminal. The agent cannot decide for you."],
    ["(Refuser|Accepter) (.+)", (_, a, b) => `${a === "Refuser" ? "Refuse" : "Accept"} ${b}`],
    ["À décider(, corrigé par l'équipe)?", (_, a) => "To decide" + (a ? ", corrected by the team" : "")], ["Refusé(, corrigé par l'équipe)?", "Refused"], ["Accepté(, corrigé par l'équipe)?", (_, a) => "Accepted" + (a ? ", corrected by the team" : "")],
    ["Dis-moi ce que l'équipe sait, ou pose une question\\.", "Tell me what the team knows, or ask a question."], ["Dis ce que l'équipe sait, ou pose une question", "Say what the team knows, or ask a question"],
    ["Demain c'est férié\\.", "Tomorrow is a public holiday."], ["En manquer coûte 5 fois plus\\.", "Running out costs 5 times more."], [`Pourquoi ${n} \\?`, "Why $1?"], ["Que faut-il retenir \\?", "What should we remember?"],
    ["Combien (?:de |d')(.+) dans les 7 prochains jours \\?", "How many $1 in the next 7 days?"],
    ["Je lis tes données\\.", "Reading your data."], ["Je réfléchis\\.", "Thinking."], ["Je regarde les mille futurs\\.", "Looking at the thousand futures."], ["Je lis le message de l'équipe\\.", "Reading the team's message."],
    ["Je cherche des jours comparables\\.", "Looking for similar days."], ["Je prépare une proposition\\.", "Preparing a proposal."], ["Je finis d'abord ma réponse\\.", "Let me finish my answer first."],
    ["J'ai compris : (.+)\\. Pour l'instant, trop ou pas assez coûte pareil\\. Qu'est-ce qui est pire \\?", "Understood: $1. For now, too many and too few cost the same. Which is worse?"], ["Voir ses étapes", "See its steps"], ["Voici ma proposition\\. C'est toi qui décides\\.", "Here is my proposal. You decide."],
    [`Je passe de ${n} à ${n}\\. C'est toi qui décides\\.`, "From $1 to $2. You decide."], ["Je n'ai pas pu répondre\\. Rien n'a changé\\.", "I could not answer. Nothing changed."],
    ["Je ne trouve pas de colonne de dates dans ces données\\.", "I find no column of dates in these data."], ["Je ne trouve pas de nombre à prévoir dans ces données\\.", "I find no number to forecast in these data."], ["Je lis les fichiers csv, tsv, parquet et json\\.", "I read csv, tsv, parquet and json files."],
    ["Je n'ai pas de réponse prouvée à ça\\. Essaie de le dire autrement\\.", "I have no proven answer to that. Try other words."], ["Ce message n'annonce rien que je sache mesurer\\. Je connais : .+", "This message announces nothing I can measure. I know public holidays."],
    ["Ce message ne parle pas des jours prévus\\.", "This message is not about the forecast days."], [`Seulement (\\d+) jour\\(s\\) comparable\\(s\\).*`, "Only $1 similar day(s) in the data, 3 are needed: the forecast is not corrected."],
    ["de risque d'en manquer", "risk of running out"], ["de chances que ça suffise", "chance that it is enough"], ["de chances que ce soit le meilleur moment", "chance that this is the best time"], ["1 carré = 1 futur possible sur 1 000", "1 square = 1 possible future in 1,000"],
    [`de risque de passer (au-dessus|en dessous) de ${n}`, (_, a, b) => `risk of going ${a === "au-dessus" ? "above" : "below"} ${b}`], ["de chances de rester (au-dessus|en dessous)", (_, a) => `chance of staying ${a === "au-dessus" ? "above" : "below"}`], ["Et pour (.+) \\?", "And for $1?"],
    [`Neuf fois sur dix, il en faudra entre ${n} et ${n}\\.`, "Nine times out of ten, you will need between $1 and $2."], [`Neuf fois sur dix, ce créneau sera entre ${n} et ${n} (.+)\\.`, "Nine times out of ten, this slot will be between $1 and $2 $3."],
    [`Neuf fois sur dix, (la pointe|le creux) sera entre ${n} et ${n} (.+)\\.`, (_, a, b, c, d) => `Nine times out of ten, the ${a === "la pointe" ? "peak" : "low"} will be between ${b} and ${c} ${d}.`],
    ["Le code a recalculé le même chiffre\\.(.*)", (_, a) => "Code computed the same figure." + cost(a)], [`Le code, lui, calcule ${n}\\.(.*)`, (_, a, b) => `Code computes ${a}.` + cost(b)],
    ["La règle simple (choisit le même créneau|dit la même chose)\\.", "The simple rule agrees."], ["La règle simple (choisit un autre créneau|dit le contraire)\\.", "The simple rule disagrees."],
    ["Mille futurs possibles, en carrés\\. .+", "A thousand possible futures, in squares."],
    ["Testé sur (\\d+) (jours|semaines|périodes) (jamais vue?s par le modèle|du passé, cachée?s au modèle) : (.+)\\.", (_, a, b, c, d) =>
      `Tested on ${a} ${{ jours: "days", semaines: "weeks" }[b] || "periods"} ${c.startsWith("jamais") ? "the model had never seen" : "hidden from the model"}: ${d.startsWith("décider") ? `deciding this way would have cost ${d.includes("autant") ? "the same as" : `${d.match(/\d+/)} % ${d.includes("de moins") ? "less" : "more"} than`} copying the week before` : d.startsWith("aussi") ? "as good as copying the week before" : d.startsWith("recopier") ? `copying the week before does better, by ${d.match(/\d+/)} %` : `${d.match(/\d+/)} % less error than copying the week before`}.`],
    [`Et avec ${n} \\? Se tromper coûterait (.+), en moyenne\\.`, (_, a, b) => `And with ${a}? Being wrong would cost ${b.replace("autant", "the same").replace("de plus", "more").replace("de moins", "less")}, on average.`],
    ["Accepter porte toujours sur la proposition de l'agent : (.+)\\.", "Accepting is still about the agent's proposal: $1."],
    ["(\\d+) jours comparables : (\\d+) % de (moins|plus) que prévu\\.(?: La proposition passe à ([\\d ]+)\\.)?", (_, a, b, c, d) => `${a} similar days: ${b} % ${c === "moins" ? "less" : "more"} than forecast.` + (d ? ` The proposal becomes ${d}.` : "")],
    ["(\\d+) jours : (\\d+) % de (moins|plus) que prévu\\. La proposition passe à ([\\d ]+)\\.", (_, a, b, c, d) => `${a} days: ${b} % ${c === "moins" ? "less" : "more"} than forecast. The proposal becomes ${d}.`],
    [`Un futur tiré au hasard parmi les ${n}: il en faut ${n}\\. Il en (manque|reste) ${n}\\.`, (_, a, b, c, d) => `One future drawn from the ${a.trim()}: ${b} needed. ${d} ${c === "manque" ? "missing" : "left"}.`],
    ["Accepté par (.+)\\. C'est une simulation : rien n'a été envoyé\\.", "Accepted by $1. This is a simulation: nothing was sent."], ["Refusé par (.+)\\.", "Refused by $1."], ["Rien n'a été lancé\\.", "Nothing was started."],
    ["Pas de nouvelle proposition pour l'instant", "No new proposal for now"], ["Rien à décider", "Nothing to decide"], ["La prochaine proposition apparaîtra ici toute seule\\.", "The next proposal will appear here by itself."],
    ["Ce n'est pas le code du terminal\\.", "This is not the code of the terminal."], ["Il faut un nom : c'est toi qui décides\\.", "A name is needed: you decide."], ["Il manque des chiffres\\.", "Some digits are missing."],
    ["Trop de codes faux\\. .+", "Too many wrong codes. Start the screen again from the terminal."], ["L'écran ne répond plus\\. .+", "The screen does not answer. Is it still running in the terminal?"],
    ["Combien de passages de vélos prévoir (.+) au compteur Sébastopol \\?", "How many bikes to expect $1 at the Sébastopol counter in Paris?"],
    // the memory
    ["Je relis nos décisions\\.", "Reading our decisions again."], ["La prévision", "The forecast"], ["L'équipe a écrit", "The team wrote"], ["Les jours comparables", "Similar days"], ["La personne", "The person"], ["Ce qui s'est passé", "What happened"],
    [`Les chiffres seuls donnaient ${n} (.+)\\.`, "The figures alone gave $1 $2."], ["Pas encore de réponse\\.", "No answer yet."], ["(.+) a dit oui\\.", "$1 said yes."], ["(.+) a refusé\\.(.*)", "$1 refused."],
    [`${n} (.+)\\. Il en (restait|manquait) ${n}\\.`, (_, a, b, c, d) => `${a} ${b}. ${d} ${c === "restait" ? "left" : "missing"}.`], ["Le message de l'équipe a compté", "The team's message mattered"],
    [`Sans lui, on prévoyait ${n} (.+)\\. Il y en a eu ${n}\\.`, "Without it, the forecast was $1 $2. There were $3."], ["Les jours fériés ne se ressemblent pas", "Holidays are not all alike"],
    ["(.+) : (\\d+) % de moins que prévu\\. (.+) : (\\d+) %\\.", "$1: $2 % less than forecast. $3: $4 %."], ["À demander à l'équipe", "Ask the team"], ["Quel temps fera-t-il \\? (.+) : ([\\d.]+) heures de pluie\\.", "What will the weather be? $1: $2 hours of rain."],
    [`prévu ${n}, compté ${n}`, "forecast $1, counted $2"],
  ].map(([a, b]) => [new RegExp(`^${a}$`), b]);
  const cost = (s) => { const k = s.match(/(En manquer|En avoir trop) coûte (.+) fois plus/); return k ? ` ${k[1] === "En manquer" ? "Too few" : "Too many"} costs ${k[2]} times more.` : ""; };

  const english = (fr) => {
    const s = fr.replace(/[  ]/g, " ").trim();
    if (!s) return fr;
    let out = s;
    for (const [from, to] of SAID) if (from.test(s)) { out = s.replace(from, to).replace(/ ?undefined/g, ""); break; }
    out = out.replace(/\p{L}+/gu, (w) => WORD[w] || w).replace(/\b1er\b/g, "1").replace(/\bdu (\d+)(.*?) au (\d+)/, "$1$2 to $3").replace(/\ble (?=[A-Z]\w+day)/, "on ")
      .replace(/(\d+) h à (\d+) h/, "$1:00 to $2:00").replace(/^(\d+) h$/, "$1:00").replace(/(\d) (?=\d{3})/g, "$1\u00a0").replace(/ %/g, "%");
    return out === s ? fr : fr.match(/^\s*/)[0] + out + fr.match(/\s*$/)[0];
  };
  const change = (node) => {
    if (node.nodeType === 3) { if (node.parentElement?.closest("mark, textarea, #demande")) return; const t = english(node.data); if (t !== node.data) node.data = t; return; }
    if (node.placeholder) node.placeholder = english(node.placeholder);
    for (const c of node.childNodes) change(c);
  };
  new MutationObserver((list) => { for (const m of list) if (m.type === "characterData") change(m.target); else m.addedNodes.forEach(change); })
    .observe(document.body, { subtree: true, childList: true, characterData: true });
  document.title = "Ahead of Time"; change(document.body);
}
