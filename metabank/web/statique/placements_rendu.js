// Affichage partagé par l'application et le rapport PDF : historique du patrimoine, échéances, bien locatif,
// placements (valeur en fin d'année, tableaux année par année et leurs graphiques, fiche de chaque contrat).
// Mêmes chiffres, même présentation : le PDF ne peut plus prendre de retard sur l'application.
import { barresEmpilees, barresGroupees, courbes, echapper, eurosCourts } from "./graphiques.js";
import { euros, eurosSignes, pct } from "./rendu.js";

const MOIS_COURTS = ["janv.", "févr.", "mars", "avr.", "mai", "juin", "juil.", "août", "sept.", "oct.", "nov.", "déc."];
export const moisDe = (iso) => `${MOIS_COURTS[Number(iso.slice(5, 7)) - 1]} ${iso.slice(2, 4)}`;
// « ****1234 » d'un compte, « …6789 » d'un contrat : retirés d'un PDF, qui ne montre aucun numéro.
export const sansNumero = (texte) => String(texte ?? "").replace(/\s*(?:\*+|…)\d+/g, "");

// Courbe du patrimoine sur 13 mois (MODELE § 8.1) ; le net n'est tracé que là où le tableau l'affiche.
export function tracerHistorique(figure, { points }, patrimoine, survol = () => {}) {
  if (points.length < 2) return false;
  const avecCredits = points.some((p) => p.credits > 0);
  const series = [{ classe: "serie-1", nom: "Actifs", valeurs: points.map((p) => p.actifs) }];
  if (avecCredits) series.push({ classe: "serie-2", nom: "Crédits", valeurs: points.map((p) => p.credits) });
  if (!patrimoine.credits_sans_bien) series.push({ classe: "serie-3", nom: "Patrimoine net", valeurs: points.map((p) => p.net) });
  courbes(figure, {
    titre: "Patrimoine en fin de mois", abscisses: points.map((p) => p.jour), legendeX: moisDe, series, formater: euros,
    survol: (rang) => survol(rang === null ? "" : `${moisDe(points[rang].jour)} : actifs ${euros(points[rang].actifs)}`
      + (avecCredits ? `, crédits ${euros(points[rang].credits)}` : "") + (patrimoine.credits_sans_bien ? "" : `, net ${euros(points[rang].net)}`)),
  });
  return true;
}

// Échéances (MODELE § 11) : toutes au foyer, celles de la personne (et du foyer) sinon.
export function echeancesDeVue(etat, vue) {
  const titulaire = vue.niveau === "foyer" ? null : vue.niveau === "personne" ? vue.nom : vue.parent?.slice(2);
  return (etat.echeances ?? []).filter((e) => !titulaire || e.titulaire === titulaire || e.titulaire === "Foyer");
}

export function echeancesHtml(liste) {
  const aujourdhui = new Date().toISOString().slice(0, 10);
  return liste.map((e) => {
    const quand = e.jour === null ? "date à saisir" : `${e.jour <= aujourdhui ? "atteint le" : "le"} ${new Date(e.jour).toLocaleDateString("fr-FR")}`;
    return `<li><strong>${echapper(e.quoi)}</strong>, ${quand} : ${echapper(e.titulaire)} · ${echapper(e.contrat)}<br><span class="note">${echapper(e.detail)}</span></li>`;
  }).join("");
}

// Bien locatif (MODELE § 7.12) : au foyer et à la personne qui en tient le compte.
export const locatifDeVue = (etat, vue) => {
  const b = etat.locatif;
  return b && (vue.niveau === "foyer" || (vue.niveau === "personne" && b.titulaires.includes(vue.nom))) ? b : null;
};

export function locatifHtml(b) {
  const tuile = (etiquette, valeur, taux, note) => `<div class="tuile"><div class="etiquette">${etiquette}</div>
    <div class="valeur">${valeur}</div>${taux === null || taux === undefined ? "" : `<div class="pct">${pct(taux, true)}</div>`}<div class="note">${note}</div></div>`;
  const sansValeur = "saisissez la valeur du bien dans Corrections";
  return `<div class="tuiles">${[
    tuile("Loyers par an", euros(b.loyers), b.rendement_brut, b.valeur ? "rendement brut, de la valeur du bien" : sansValeur),
    tuile("Charges par an", euros(b.charges), b.rendement_net, b.valeur ? "rendement net de charges" : "hors mensualités du prêt"),
    tuile("Intérêts d'emprunt, 12 mois", b.interets === null ? "—" : euros(b.interets), b.rendement_apres_interets,
      b.interets === null ? "crédit du bien non retrouvé" : "rendement après intérêts"),
    tuile("Trésorerie par mois", eurosSignes(b.tresorerie_mensuelle), null,
      `loyers − charges − mensualités (${euros(b.echeances)} par an) ; sur ${b.mois_couverts} mois d'exports`),
  ].join("")}</div>`;
}

// Valeur des placements fin d'année par fin d'année, versé net et gagné cumulés (MODELE § 6.4) ; rend la note.
export function tracerProgression(figure, vue, survol = () => {}) {
  const p = vue.progression ?? [];
  if (!p.length) return "";
  const fin = (x) => (x.en_cours_au ? `${x.annee} (au ${x.en_cours_au.slice(8, 10)}/${x.en_cours_au.slice(5, 7)})` : `fin ${x.annee}`);
  // Dernière colonne : les tuiles, tous contrats (situations seules comprises) ; mêmes chiffres que « Versé » et « Valeur ».
  const tous = { valeur: vue.valeur, verse: vue.verse_et_depart, gain: vue.gain };
  barresEmpilees(figure, {
    titre: "Valeur des placements en fin d'année, et variation de l'année",
    abscisses: [...p.map(fin), "Tous contrats"],
    parts: [
      { classe: "serie-1", nom: "Versé net cumulé", valeurs: [...p.map((x) => x.verse_cumule), tous.verse] },
      { classe: "serie-3", classeNegative: "serie-2", nom: "Gagné cumulé", nomNegatif: "Perdu cumulé", valeurs: [...p.map((x) => x.gain_cumule), tous.gain] },
    ],
    totaux: [...p.map((x) => x.valeur), tous.valeur],
    sous: [...p.map((x) => `${eurosSignes(x.variation)} sur l'année`), "aujourd'hui"],
    formater: euros,
    survol: (rang) => {
      const x = rang === null ? null : p[rang];
      survol(x
        ? `${fin(x)} : valeur ${euros(x.valeur)} · variation ${eurosSignes(x.variation)} = versé net ${eurosSignes(x.verse_net_annee)} + gagné ${eurosSignes(x.gain_annee)} · depuis le début : versé net ${euros(x.verse_cumule)}, gagné ${eurosSignes(x.gain_cumule)}`
        : rang === p.length ? `Aujourd'hui, tous contrats : valeur ${euros(tous.valeur)} · versé ${euros(vue.verse)} (lu sur les documents) · gagné ${eurosSignes(tous.gain)}` : "");
    },
  });
  const notes = [`Dernière colonne : tous les contrats aujourd'hui, comme les tuiles (valeur ${euros(vue.valeur)}).`];
  if (vue.sans_historique.length) notes.push(`Fins d'année : contrats à relevés annuels seulement ; sans historique annuel, ${vue.sans_historique.join(", ")} (${euros(vue.valeur_sans_historique)}) n'apparaissent que dans la dernière colonne.`);
  if (Math.abs(vue.verse_et_depart - vue.verse) >= 1) notes.push("En bleu dans cette colonne : le versé et la valeur de départ des contrats suivis depuis un relevé intermédiaire.");
  if (vue.ecart_verse !== null && vue.ecart_verse !== undefined) notes.push(`Les fins d'année suivent les mouvements de chaque année ; le versé lu sur les documents en diffère de ${eurosSignes(vue.ecart_verse)} (voir « Versé »).`);
  return notes.join(" ");
}

// Frais : combien, et pour qui (MODELE § 5.3) ; total, puis contrat par contrat. Vide sans relevé annuel.
export function fraisHtml(etat, vue) {
  const total = vue.annees_cumulees?.at(-1);
  if (!total?.frais_cumule) return "";
  const contrats = contratsDeVue(etat, vue);
  const suivis = contrats.filter((c) => c.fiche.annees.length);
  const inconnus = contrats.filter((c) => !c.fiche.annees.length);
  const tuile = (etiquette, valeur, part, note) => `<div class="tuile"><div class="etiquette">${etiquette}</div><div class="valeur">${valeur}</div>
    <div class="pct">${part}</div><div class="note">${note}</div></div>`;
  const ligne = (nom, a, classe = "") => `<tr class="${classe}"><td>${echapper(nom)}</td><td class="n">${euros(a.frais_cumule)}</td>
    <td class="n intermediaires">${euros(a.intermediaires_cumule)}</td><td class="n">${pct(a.part_intermediaires_cumule)}</td></tr>`;
  return `<div class="tuiles deux">
      ${tuile(`Frais payés depuis ${vue.annees_cumulees[0].annee}`, euros(total.frais_cumule), pct(total.frais_cumule_pct), "du versé ; contrat et fonds")}
      ${tuile("dont intermédiaires, au moins", euros(total.intermediaires_cumule), pct(total.part_intermediaires_cumule), "des frais ; assureur et conseiller")}
    </div>
    <figure data-graphe="frais"></figure>
    <table class="partage-frais"><thead><tr><th>Contrat</th><th class="n">Frais payés</th><th class="n">dont intermédiaires</th><th class="n">Part</th></tr></thead>
      <tbody>${suivis.map((c) => ligne(c.nom, c.fiche.annees.at(-1))).join("")}${suivis.length > 1 ? ligne("Total", total, "total") : ""}</tbody></table>
    <p class="note">Intermédiaires : frais sur versements et rétrocessions des fonds. C'est un minimum : le relevé ne dit ni ce que le
      conseiller touche sur les frais du contrat, ni comment l'assureur et lui se partagent les rétrocessions. Frais des fonds et
      rétrocessions estimés sur l'encours moyen.${inconnus.length ? ` Frais inconnus : ${inconnus.map((c) => echapper(c.nom)).join(", ")}.` : ""}</p>`;
}

export function tracerFrais(conteneur, vue) {
  const figure = conteneur.querySelector('figure[data-graphe="frais"]');
  if (!figure) return;
  const annees = vue.annees_cumulees;
  barresEmpilees(figure, {
    titre: "Frais payés chaque année, et part des intermédiaires", abscisses: annees.map(libelleAnnee),
    parts: [
      { classe: "serie-4", nom: "Intermédiaires (au moins)", valeurs: annees.map((a) => a.intermediaires) },
      { classe: "serie-2", nom: "Autres frais (contrat, gérants des fonds)", valeurs: annees.map((a) => a.frais_autres) },
    ],
    totaux: annees.map((a) => a.frais), sous: annees.map((a) => `dont ${euros(a.intermediaires)} (${pct(a.part_intermediaires)})`), formater: euros,
  });
}

export const contratsDeVue = (etat, vue) => {
  const titulaire = vue.niveau === "personne" ? vue.nom : null;
  return etat.contrats.filter((c) => vue.niveau === "foyer" || (titulaire ? c.titulaire === titulaire : `c:${c.cle}` === vue.id));
};

// Une carte par contrat (MODELE § 0, § 2.3) : la synthèse telle que la fiche CSV la donne, le contrôle seulement s'il
// trouve un écart, les remarques du lecteur, puis les années.
// Année par année, et depuis le début (MODELE § 6.6) : un tableau par contrat et un pour l'ensemble de la vue.
// Montant suivi de son pourcentage entre parenthèses (MODELE § 6.6) ; signe pour un gagné ou une évolution.
export function montantPct(montant, part, signe = false, signePct = signe) {
  const texte = signe ? eurosSignes(montant) : euros(montant);
  return part === null || part === undefined ? texte : `${texte} <span class="pct-cellule">(${pct(part, signePct)})</span>`;
}

const anneesDesGraphes = new Map();
export const libelleAnnee = (a) => (a.en_cours_au ? `${a.annee} (au ${a.en_cours_au.slice(8, 10)}/${a.en_cours_au.slice(5, 7)})` : String(a.annee));

export function anneesCumuleesHtml(annees, id) {
  anneesDesGraphes.set(id, annees);
  const cellules = (a, s) => `<td class="n">${montantPct(a[`verse${s}`], a[`verse${s}_pct`])}</td>
      <td class="n">${montantPct(a[`frais${s}`], a[`frais${s}_pct`])}</td>
      <td class="n discret">${montantPct(a[`intermediaires${s}`], a[`intermediaires${s}_pct`])}</td>
      <td class="n">${montantPct(a[`gain${s}`], a[`gain${s}_pct`], true)}</td>`;
  return `<div class="defile"><table class="annees-cumulees"><thead>
    <tr><th rowspan="2">Année</th><th colspan="4" class="n groupe">Dans l'année</th><th colspan="4" class="n groupe">Depuis le début</th>
      <th rowspan="2" class="n">Valeur fin</th></tr>
    <tr>${[1, 2].map(() => `<th class="n">Versé</th><th class="n">Frais</th><th class="n">dont intermédiaires</th><th class="n">Gagné</th>`).join("")}</tr>
    </thead><tbody>${annees.map((a) => `<tr><td>${libelleAnnee(a)}</td>${cellules(a, "")}${cellules(a, "_cumule")}
      <td class="n">${montantPct(a.valeur, a.valeur_pct, false, true)}</td></tr>`).join("")}</tbody></table></div>
    <div class="graphes-annees"><figure data-graphe="annee" data-id="${echapper(id)}"></figure>
      <figure data-graphe="cumul" data-id="${echapper(id)}"></figure></div>`;
}

// Les deux graphiques sous chaque tableau : l'année (barres, % des sommes placées dessous) et le cumul (courbes).
export function tracerGraphesAnnees(conteneur) {
  conteneur.querySelectorAll("figure[data-id]").forEach((figure) => {
    const annees = anneesDesGraphes.get(figure.dataset.id) ?? [];
    if (!annees.length) return;
    const abscisses = annees.map(libelleAnnee);
    const series = (s) => [
      { classe: "serie-3", nom: "Gagné", valeurs: annees.map((a) => a[`gain${s}`]), sous: annees.map((a) => pct(a[`gain${s}_pct`], true)) },
      { classe: "serie-2", nom: "Frais", valeurs: annees.map((a) => a[`frais${s}`]), sous: annees.map((a) => pct(a[`frais${s}_pct`])) },
      { classe: "serie-4", nom: "dont intermédiaires", valeurs: annees.map((a) => a[`intermediaires${s}`]),
        sous: annees.map((a) => pct(a[`intermediaires${s}_pct`])) },
    ];
    if (figure.dataset.graphe === "annee" || annees.length < 2) {
      const cumul = figure.dataset.graphe === "cumul";
      barresGroupees(figure, { titre: cumul ? "Depuis le début (% du versé cumulé)" : "Dans l'année (% des sommes placées)",
        annees: abscisses, series: series(cumul ? "_cumule" : ""), formater: eurosCourts, largeur: 960 });
    } else {
      courbes(figure, { titre: "Depuis le début : gagné, frais et part des intermédiaires cumulés", abscisses,
        series: series("_cumule"), formater: euros, legendeX: (x) => x, survol: () => {} });
    }
  });
}

// pourPdf : sans le nom du PDF lu ni les remarques du lecteur, qui peuvent porter un numéro de contrat.
export function ficheContratHtml(c, { pourPdf = false } = {}) {
  const f = c.fiche;
  const jour = (iso) => new Date(iso).toLocaleDateString("fr-FR");
  const lignes = f.lignes.map((l) => `<tr><td>${echapper(l.libelle)}${l.origine === "calcul" ? ' <span class="note">calculé</span>' : ""}</td>
    <td class="n">${/^(Gagné|Performance)/.test(l.libelle) ? eurosSignes(l.montant) : euros(l.montant)}</td></tr>`).join("");
  const k = f.controle;
  const ecartVerse = k && Math.abs(k.ecart_verse) >= 1, ecartGain = k && Math.abs(k.ecart_gain) >= 1;
  const ecarts = [
    ecartVerse ? `le versé vaut ${euros(k.verse)} (écart ${eurosSignes(k.ecart_verse)})` : "",
    ecartGain ? `le gagné vaut ${eurosSignes(k.gain)} (écart ${eurosSignes(k.ecart_gain)})` : "",
  ].filter(Boolean);
  const controle = !k ? "" : ecarts.length
    ? `<p class="alerte">Contrôle : refait année par année, ${ecarts.join(" et ")}. Le document fait foi.${ecartVerse
        ? " Un écart de versé vient souvent d'un transfert entrant, compté pour les versements faits sur l'ancien contrat." : ""}</p>`
    : `<p class="ok">Contrôle : les années refont le même versé et le même gagné.</p>`;
  const remarques = !pourPdf && f.remarques.length ? `<details><summary>Remarques du lecteur (${f.remarques.length})</summary><ul>${f.remarques
    .map((r) => `<li class="note">${echapper(r)}</li>`).join("")}</ul></details>` : "";
  const annees = f.annees.length ? anneesCumuleesHtml(f.annees, `c:${c.cle}`)
    : `<p class="note">Pas de relevés annuels : pas de détail par année.</p>`;
  return `<div class="carte fiche-contrat"><h3>${echapper(c.nom)}</h3>
    <p class="note">Au ${jour(f.date)}, d'après ${echapper(f.fichier)}${pourPdf ? "" : ` (lu dans ${echapper(f.document)})`}</p>
    <table class="synthese"><tbody>${lignes}</tbody></table>${controle}${remarques}${annees}</div>`;
}

