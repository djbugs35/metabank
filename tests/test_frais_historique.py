from dataclasses import replace
from datetime import date
from decimal import Decimal

from metabank.frais_historique import historiques_frais
from metabank.releves import ReleveRange
from metabank.releves.frais_supports import FraisSupport
from metabank.releves.modele import Frais, Mouvements, Releve, Support


def _frais(isin: str, taux: str) -> FraisSupport:
    d = Decimal(taux)
    return FraisSupport(isin, d, d / 2, Decimal(1), Decimal(0), d + 1, Decimal(5), Decimal(3), Decimal(3))


def _releve(annee: int, supports: dict[str, int], frais_releve: int, taux: dict[str, str]) -> Releve:
    return Releve(
        assureur="Test",
        produit="Contrat",
        numero="1",
        type_contrat="assurance_vie",
        date_arrete=date(annee, 12, 31),
        valeur=Decimal(sum(supports.values())),
        supports=tuple(Support(isin, Decimal(v), isin) for isin, v in supports.items()),
        mouvements=Mouvements(),
        frais=Frais(total=Decimal(frais_releve)),
        frais_supports=tuple(_frais(i, t) for i, t in taux.items()),
    )


def test_frais_des_fonds_sur_l_encours_moyen_de_chaque_annee():
    """2023 : 10 000 € en fin d'année, moyenne 5 000 € à 2 % = 100 €. 2024 : moyenne 12 000 € à 2 % = 240 €."""
    releves = [
        ReleveRange("A", _releve(2023, {"FR0000000001": 10000}, 50, {})),
        ReleveRange("A", _releve(2024, {"FR0000000001": 14000}, 120, {"FR0000000001": "2.00"})),
    ]
    historique = historiques_frais(releves)[0]
    assert [a.frais_fonds for a in historique.annees] == [Decimal(100), Decimal(240)]
    assert historique.cumul_releve == Decimal(170)
    assert historique.cumul == Decimal(510)


def test_fonds_vendu_avant_le_dernier_tableau_au_taux_moyen_du_contrat():
    """FR…2 n'est plus détenu en 2024 : son taux est inconnu, on lui applique la moyenne des fonds connus (1 %)."""
    releves = [
        ReleveRange("A", _releve(2023, {"FR0000000002": 4000}, 0, {})),
        ReleveRange("A", _releve(2024, {"FR0000000001": 4000}, 0, {"FR0000000001": "1.00"})),
    ]
    annee_2024 = historiques_frais(releves)[0].annees[1]
    assert annee_2024.supports_taux_estime == 1
    assert annee_2024.frais_fonds == Decimal(40)


def test_annee_sans_aucun_fonds_connu_au_taux_moyen_du_dernier_releve():
    """Cas réel (2023) : tous les fonds de l'ouverture ont été vendus depuis ; avant, leurs frais valaient zéro."""
    releves = [
        ReleveRange("A", _releve(2023, {"FR0000000002": 4000}, 0, {})),
        ReleveRange("A", _releve(2024, {"FR0000000001": 4000}, 0, {"FR0000000001": "1.50"})),
    ]
    assert historiques_frais(releves)[0].annees[0].frais_fonds == Decimal(30)


def test_la_part_des_intermediaires_compte_frais_sur_versements_et_retrocessions():
    """2024 : encours moyen 12 000 € ; rétrocessions à 1 % (moitié des 2 % du fonds) = 120 € ; 30 € à l'entrée."""
    avec_versement = replace(_releve(2024, {"FR0000000001": 14000}, 120, {"FR0000000001": "2.00"}),
                             mouvements=Mouvements(versements_nets=Decimal(2970), frais_versements=Decimal(30)))  # fmt: skip
    releves = [ReleveRange("A", _releve(2023, {"FR0000000001": 10000}, 50, {})), ReleveRange("A", avec_versement)]
    annee = historiques_frais(releves)[0].annees[-1]
    assert (annee.frais_versements, annee.retrocessions, annee.part_intermediaires) == (
        Decimal(30), Decimal(120), Decimal(150),
    )  # fmt: skip


def test_une_situation_ajoute_l_annee_en_cours_au_prorata_des_jours():
    """Situation au 2 juillet 2025 (183e jour) : encours moyen 12 000 € fois 183/365, fonds à 2 % ; frais de l'historique."""
    annuel = _releve(2024, {"FR0000000001": 10000}, 50, {"FR0000000001": "2.00"})
    situation = replace(_releve(2025, {"FR0000000001": 14000}, 0, {}), date_arrete=date(2025, 7, 2), mouvements=None,
                        frais=None, frais_annee_en_cours=Decimal(40))  # fmt: skip
    annee = historiques_frais([ReleveRange("A", annuel), ReleveRange("A", situation)])[0].annees[-1]
    assert (annee.annee, annee.frais_releve) == (2025, Decimal(40))
    assert annee.frais_fonds == Decimal(12000) * Decimal(183) / Decimal(365) * Decimal(2) / Decimal(100)
