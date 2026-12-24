"""Situation de contrat Suravenir (MODELE § 2.3) : lecture, contrôles, place dans le bilan, frais des fonds gardés."""

from dataclasses import replace
from datetime import date
from decimal import Decimal

import pytest

from metabank.allocation import coupon_attendu, positions
from metabank.bilan import faire_bilans
from metabank.connecteurs.registre import lister_connecteurs, reconnaitre
from metabank.releves import ReleveRange, lire_releve
from metabank.releves.frais_supports import FraisSupport
from metabank.releves.modele import Mouvements
from metabank.releves.suravenir_situation import est_situation_suravenir, lire_situation_suravenir
from metabank.releves.texte import ErreurLecture
from metabank.synthese import synthetiser
from tests.conftest import ENTETE_PDF, EXEMPLES

SITUATION = (EXEMPLES / "suravenir_situation.txt").read_text(encoding="utf-8") + "\nVIE PLUS - Filière de SURAVENIR\n"


def test_la_situation_donne_date_numero_fonds_et_cumuls():
    r = lire_situation_suravenir(SITUATION, "s.pdf")
    assert (r.assureur, r.produit, r.numero, r.date_arrete) == (
        "Suravenir",
        "Patrimoine Vie Plus",
        "U2 123456789",
        date(2026, 11, 18),
    )
    assert (r.valeur, r.versements_bruts_depuis_origine, r.rachats_depuis_origine) == (
        Decimal(21000),
        Decimal(20000),
        Decimal(0),
    )
    assert [s.isin for s in r.supports] == ["FR0000000001", "LU0000000002", "FR00000000H3"]
    assert r.supports[0].parts == Decimal(10) and r.supports[0].valeur_part == Decimal(1000)
    assert not r.est_annuel and r.type_contrat == "assurance_vie" and r.anomalies == ()


def test_un_gain_qui_ne_recoupe_pas_la_performance_annoncee_est_signale():
    r = lire_situation_suravenir(SITUATION.replace("1 000,00 €\n", "900,00 €\n", 1), "s.pdf")
    assert any("performance annoncée" in a for a in r.anomalies)


def test_une_situation_sans_fonds_est_refusee():
    with pytest.raises(ErreurLecture, match="aucun fonds"):
        lire_situation_suravenir(SITUATION.split("Supports financiers")[0] + "Supports financiers\n", "s.pdf")


@pytest.mark.usefixtures("pdf_simules")
def test_situation_et_releve_annuel_sont_reconnus_par_des_connecteurs_differents():
    connecteurs = lister_connecteurs()
    assert est_situation_suravenir(SITUATION) and lire_releve(SITUATION).date_arrete == date(2026, 11, 18)
    assert reconnaitre(connecteurs, "s.pdf", ENTETE_PDF + SITUATION.encode()).etablissement == "Suravenir"
    annuel = (EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8")
    assert not est_situation_suravenir(annuel)


def test_une_situation_apres_les_releves_annuels_donne_la_valeur_et_le_gain_du_jour():
    annuel = lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie")
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero)
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    assert (bilan.valeur, bilan.date_valeur) == (Decimal(21000), date(2026, 11, 18))
    assert bilan.apports_cumules == Decimal(20000) and bilan.gain_cumule == Decimal(1000)
    assert [a.annee for a in bilan.annees] == [2025, 2026]


def test_les_frais_des_fonds_viennent_du_dernier_releve_qui_les_donne():
    frais = FraisSupport(
        "FR0000000001", *(Decimal(1),) * 2, Decimal("0.5"), Decimal(5), Decimal("1.5"), *(Decimal(0),) * 3
    )
    annuel = replace(
        lire_situation_suravenir(SITUATION, "a.pdf"), date_arrete=date(2025, 12, 31), frais_supports=(frais,)
    )
    situation = lire_situation_suravenir(SITUATION, "s.pdf")
    [p, *_] = positions([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)], {})
    assert p.frais_totaux == Decimal("1.5")


def test_l_annee_en_cours_prend_versements_et_frais_dans_l_historique_des_operations():
    annuel = lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie")
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero)
    assert (situation.versements_annee_en_cours, situation.frais_annee_en_cours) == (Decimal(1000), Decimal(100))
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    en_cours = bilan.annees[-1]
    # Le versement de septembre 2025 et l'arbitrage de 2026 ne comptent pas comme versés en 2026.
    assert (en_cours.annee, en_cours.en_cours_au, en_cours.apports, en_cours.frais) == (
        2026, date(2026, 11, 18), Decimal(1000), Decimal(100),
    )  # fmt: skip
    assert en_cours.gain == Decimal(21000) - annuel.valeur - Decimal(1000)
    assert en_cours.rendement == en_cours.gain / (annuel.valeur + Decimal(500))


def test_sans_historique_des_operations_pas_d_annee_en_cours():
    sans_historique = "\n".join(l for l in SITUATION.splitlines() if not l.strip()[:2].isdigit() or "/" not in l[:40])
    annuel = lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie")
    situation = replace(lire_situation_suravenir(sans_historique, "s.pdf"), numero=annuel.numero)
    assert situation.versements_annee_en_cours is None
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    assert [a.annee for a in bilan.annees] == [2025]


def test_la_situation_donne_le_prix_de_revient_de_chaque_fonds():
    situation = lire_situation_suravenir(SITUATION, "s.pdf")
    assert [s.prix_de_revient for s in situation.supports] == [Decimal(900), Decimal(210), Decimal(200)]


def test_chaque_coupon_de_l_historique_est_rattache_au_fonds_qu_il_nomme():
    situation = lire_situation_suravenir(SITUATION, "s.pdf")
    assert {d.support for d in situation.distributions} == {"LU0000000002"}
    assert sorted(d.jour for d in situation.distributions) == [date(2025, 9, 25), date(2025, 12, 25), date(2026, 3, 25)]


def test_le_fonds_donne_sa_plus_value_latente_ses_coupons_et_le_coupon_attendu_non_venu():
    situation = lire_situation_suravenir(SITUATION, "s.pdf")
    par_libelle = {p.libelle: p for p in positions([ReleveRange("Alice", situation)], {})}
    obligations, actions = par_libelle["OBLIGATIONS EXEMPLE R"], par_libelle["FONDS ACTIONS EXEMPLE C"]
    # 50 parts achetées 210 € en moyenne, valant 200 € : moins 500 €, soit moins 4,76 % ; trois coupons de 50 €.
    assert (obligations.plus_value, obligations.coupons) == (Decimal(-500), Decimal(150))
    assert round(obligations.plus_value_taux, 4) == Decimal("-0.0476")
    assert obligations.coupon_attendu_le == date(2026, 6, 23)
    assert (actions.plus_value, actions.coupons, actions.coupon_attendu_le) == (Decimal(1000), Decimal(0), None)


@pytest.mark.parametrize(
    ("jours", "au", "attendu"),
    [
        ([date(2026, 1, 1), date(2026, 4, 1), date(2026, 7, 1)], date(2026, 9, 1), None),
        ([date(2026, 1, 1), date(2026, 4, 1), date(2026, 7, 1)], date(2026, 11, 20), date(2026, 9, 29)),
        ([date(2026, 1, 1), date(2026, 4, 1)], date(2027, 1, 1), None),
    ],
)  # fmt: skip
def test_un_coupon_n_est_attendu_qu_apres_une_fois_et_demie_le_rythme_habituel(jours, au, attendu):
    assert coupon_attendu(jours, au) == attendu


def test_le_verse_est_celui_du_document_et_l_ecart_avec_les_mouvements_est_signale():
    # Relevé annuel d'ouverture (rien au 1er janvier) ; la situation annonce un versé plus grand que les mouvements,
    # comme après un transfert entrant compté pour les versements du contrat d'origine.
    annuel = replace(lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie"),
                     valeur_precedente=Decimal(0))  # fmt: skip
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero,
                        versements_bruts_depuis_origine=Decimal(30000), performance_annoncee=None)  # fmt: skip
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    refait = sum((a.apports for a in bilan.annees), Decimal(0))
    assert (bilan.apports_cumules, bilan.verse_mouvements) == (Decimal(30000), refait)
    # Sans performance imprimée : gagné = valeur moins versé du document.
    assert bilan.gain_cumule == situation.valeur - Decimal(30000)
    assert any(f"écart {Decimal(30000) - refait} €" in a for a in bilan.anomalies)
    synthese = synthetiser("Alice", [bilan], [])
    assert synthese.ecart_verse == Decimal(30000) - refait
    # Le taux annuel part du même versé que le gain : gain négatif, taux négatif.
    assert bilan.gain_cumule < 0 and synthese.rendement_annualise < 0
    sans_ecart = synthetiser("Alice", [replace(bilan, verse_mouvements=None)], [])
    assert sans_ecart.rendement_annualise > 0
    # Contrôle du gagné : refait année par année.
    assert bilan.gain_operations == sum((a.gain for a in bilan.annees), Decimal(0))


def test_la_performance_imprimee_sur_la_situation_fait_foi_pour_le_gagne():
    annuel = replace(lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie"),
                     valeur_precedente=Decimal(0))  # fmt: skip
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero,
                        performance_annoncee=Decimal(980))  # fmt: skip
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    assert bilan.gain_cumule == Decimal(980)
    assert lire_situation_suravenir(SITUATION, "s.pdf").performance_annoncee is not None


def test_sans_les_premiers_releves_le_verse_ne_se_refait_pas():
    annuel = lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie")
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero)
    [bilan] = faire_bilans([ReleveRange("Alice", annuel), ReleveRange("Alice", situation)])
    assert bilan.verse_mouvements is None and synthetiser("Alice", [bilan], []).ecart_verse == 0


def _annuel_puis_situation():
    annuel = replace(lire_releve((EXEMPLES / "suravenir_av_2025.txt").read_text(encoding="utf-8"), "", "assurance_vie"),
                     valeur_precedente=Decimal(0))  # fmt: skip
    situation = replace(lire_situation_suravenir(SITUATION, "s.pdf"), numero=annuel.numero,
                        versements_bruts_depuis_origine=Decimal(30000), performance_annoncee=Decimal(-9000))  # fmt: skip
    suivant = replace(annuel, date_arrete=date(2026, 12, 31), valeur=Decimal(21500), valeur_precedente=annuel.valeur,
                      mouvements=Mouvements(versements_nets=Decimal(1500)))  # fmt: skip
    return annuel, situation, suivant


def test_le_cumul_imprime_sur_le_releve_annuel_fait_foi_apres_une_situation():
    annuel, situation, suivant = _annuel_puis_situation()
    suivant = replace(suivant, versements_bruts_depuis_origine=Decimal(30500))
    [bilan] = faire_bilans([ReleveRange("Alice", r) for r in (annuel, situation, suivant)])
    assert (bilan.apports_cumules, bilan.gain_cumule, bilan.verse_origine) == (
        Decimal(30500),
        Decimal(-9000),
        "document",
    )
    assert any("d'après les mouvements" in a for a in bilan.anomalies)


def test_un_releve_annuel_sans_cumul_prolonge_celui_de_la_derniere_situation():
    annuel, situation, suivant = _annuel_puis_situation()
    [bilan] = faire_bilans([ReleveRange("Alice", r) for r in (annuel, situation, suivant)])
    # Situation : 30 000 dont 1 000 versés en 2026 ; le relevé 2026 en compte 1 500, donc 500 depuis la situation.
    assert (bilan.apports_cumules, bilan.gain_cumule, bilan.verse_origine) == (
        Decimal(30500),
        Decimal(-9000),
        "complete",
    )
