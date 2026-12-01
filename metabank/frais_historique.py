"""Frais depuis l'ouverture de chaque contrat : ceux du relevé (exacts) et ceux des fonds (estimés). MODELE § 5."""

from dataclasses import dataclass
from decimal import Decimal

from metabank.releves import ReleveRange
from metabank.releves.modele import Releve, cle_du_contrat

ZERO = Decimal(0)
CENT = Decimal(100)


@dataclass(frozen=True)
class AnneeFrais:
    """Frais d'une année civile d'un contrat, en euros."""

    annee: int
    frais_releve: Decimal
    frais_fonds: Decimal
    supports_taux_estime: int
    # Part des frais reversée aux intermédiaires, au minimum (MODELE § 5.3) : frais sur versements (dans frais_releve)
    # et rétrocessions estimées des fonds (dans frais_fonds), reversées à l'assureur et au distributeur.
    frais_versements: Decimal = ZERO
    retrocessions: Decimal = ZERO

    @property
    def part_intermediaires(self) -> Decimal:
        """Rendre frais sur versements + rétrocessions : ce qui part au moins vers l'assureur et le distributeur."""
        return self.frais_versements + self.retrocessions

    @property
    def total(self) -> Decimal:
        """Rendre frais du relevé + frais des fonds."""
        return self.frais_releve + self.frais_fonds


@dataclass(frozen=True)
class HistoriqueFrais:
    """Frais année par année d'un contrat, depuis son premier relevé annuel."""

    titulaire: str
    produit: str
    numero: str
    annees: tuple[AnneeFrais, ...]

    @property
    def cumul_releve(self) -> Decimal:
        """Rendre la somme des frais annoncés par les relevés (exacts)."""
        return sum((a.frais_releve for a in self.annees), ZERO)

    @property
    def cumul_fonds(self) -> Decimal:
        """Rendre la somme des frais des fonds (estimés)."""
        return sum((a.frais_fonds for a in self.annees), ZERO)

    @property
    def cumul(self) -> Decimal:
        """Rendre le total des frais depuis le premier relevé."""
        return self.cumul_releve + self.cumul_fonds


def historiques_frais(releves: list[ReleveRange]) -> list[HistoriqueFrais]:
    """Rendre l'historique des frais de chaque contrat à relevés annuels, trié par titulaire puis produit."""
    par_contrat: dict[tuple[str, str], list[Releve]] = {}
    situations: dict[tuple[str, str], Releve] = {}
    for range_ in releves:
        cle = (range_.titulaire, cle_du_contrat(range_.releve.numero))
        if range_.releve.est_annuel:
            par_contrat.setdefault(cle, []).append(range_.releve)
        elif cle not in situations or range_.releve.date_arrete > situations[cle].date_arrete:
            situations[cle] = range_.releve
    historiques = []
    for (titulaire, numero), liste in sorted(par_contrat.items()):
        liste.sort(key=lambda r: r.date_arrete)
        taux, retro = _taux_fonds_par_isin(liste)
        # Taux de repli d'une année sans aucun fonds au taux connu : la moyenne du dernier relevé.
        repli = _taux_moyen({s.isin: s.valeur for s in liste[-1].supports if s.isin}, taux)
        annees = [
            _annee(precedent, releve, (taux, retro), repli)
            for precedent, releve in zip([None, *liste], liste, strict=False)
        ]
        situation = situations.get((titulaire, numero))
        if situation and situation.date_arrete.year == liste[-1].date_arrete.year + 1:
            annees.append(_annee(liste[-1], situation, (taux, retro), repli))
        historiques.append(HistoriqueFrais(titulaire, liste[-1].produit, numero, tuple(annees)))
    return historiques


def _taux_fonds_par_isin(releves: list[Releve]) -> tuple[dict[str, Decimal], dict[str, Decimal]]:
    """Rendre frais de gestion et rétrocessions de chaque fonds (points), le tableau le plus récent l'emportant. § 5.1."""
    taux: dict[str, Decimal] = {}
    retro: dict[str, Decimal] = {}
    for releve in releves:
        taux.update({frais.isin: frais.frais_support for frais in releve.frais_supports})
        retro.update({frais.isin: frais.retrocessions for frais in releve.frais_supports})
    return taux, retro


def _annee(precedent: Releve | None, releve: Releve, taux_retro: tuple[dict[str, Decimal], dict[str, Decimal]],
           repli: Decimal) -> AnneeFrais:  # fmt: skip
    """Rendre les frais d'une année : encours moyen de chaque fonds fois ses frais de gestion. MODELE § 5.2, § 5.3.

    Une situation (année en cours) compte au prorata des jours écoulés depuis le 1er janvier ; ses frais du relevé
    sont les « FRAIS ANNEE » de son historique (§ 2.4).
    """
    taux, retro = taux_retro
    debut = {s.isin: s.valeur for s in precedent.supports if s.isin} if precedent else {}
    fin = {s.isin: s.valeur for s in releve.supports if s.isin}
    moyenne_connue = _taux_moyen(fin, taux) or repli
    duree = Decimal(1)
    if not releve.est_annuel:
        duree = Decimal(releve.date_arrete.timetuple().tm_yday) / Decimal(365)
    frais = retrocessions = ZERO
    estimes = 0
    for isin in debut.keys() | fin.keys():
        encours_moyen = (debut.get(isin, ZERO) + fin.get(isin, ZERO)) / 2 * duree
        if isin not in taux:
            estimes += 1
        frais += encours_moyen * taux.get(isin, moyenne_connue) / CENT
        retrocessions += encours_moyen * retro.get(isin, ZERO) / CENT
    if releve.est_annuel:
        frais_releve = releve.frais.total if releve.frais else ZERO
    else:
        frais_releve = releve.frais_annee_en_cours or ZERO
    versements = releve.mouvements.frais_versements if releve.mouvements else ZERO
    return AnneeFrais(releve.date_arrete.year, frais_releve, frais, estimes, versements, retrocessions)


def _taux_moyen(valeurs: dict[str, Decimal], taux: dict[str, Decimal]) -> Decimal:
    """Rendre le taux moyen pondéré des fonds au taux connu : il remplace celui d'un fonds vendu avant 2025."""
    connus = {isin: valeur for isin, valeur in valeurs.items() if isin in taux}
    total = sum(connus.values(), ZERO)
    if not total:
        return ZERO
    return sum((valeur * taux[isin] for isin, valeur in connus.items()), ZERO) / total
