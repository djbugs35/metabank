"""Fiche CSV d'un contrat (MODELE § 0) : écrite à côté des PDF, jamais réécrite, relue par l'application."""

from decimal import Decimal

import pytest

from metabank.connecteurs.registre import lister_connecteurs
from metabank.donnees import charger
from metabank.fiches import preparer_fiches
from metabank.releves import lire_releve
from metabank.releves.fiche import BOM, ENTETE, ecrire_fiche, lignes_du_releve, lire_fiche
from metabank.releves.suravenir_situation import lire_situation_suravenir
from metabank.web import depot
from metabank.web.serveur import ENVOIS_JSON
from metabank.web.vues import etat
from tests.conftest import ENTETE_PDF, EXEMPLES, pdf, ranger

pytestmark = pytest.mark.usefixtures("pdf_simules")
DOSSIER_AV = "Alice/AV - Suravenir - Vie Plus 270549974/2025"


def _lu(nom: str):
    texte = (EXEMPLES / nom).read_text(encoding="utf-8")
    if nom == "suravenir_situation.txt":
        return lire_situation_suravenir(texte + "\nVIE PLUS - Filière de SURAVENIR\n", "situation.pdf")
    return lire_releve(texte, f"{nom}.pdf", "perp" if "cardif" in nom else None)


@pytest.mark.parametrize("nom", ["suravenir_av_2025.txt", "suravenir_per_2024.txt", "suravenir_situation.txt",
                                 "cardif_situation.txt"])  # fmt: skip
def test_la_fiche_rend_exactement_le_releve_lu_dans_le_pdf(nom):
    releve = _lu(nom)
    assert lire_fiche(ecrire_fiche(lignes_du_releve(releve))) == [releve]


def test_la_fiche_est_au_format_excel_francais():
    texte = ecrire_fiche(lignes_du_releve(_lu("suravenir_av_2025.txt")))
    assert texte.startswith(BOM + ENTETE)
    valeur = next(ligne for ligne in texte.splitlines() if ligne.startswith("synthese;") and ";valeur;" in ligne)
    assert valeur.startswith("synthese;31/12/2025;valeur;") and "," in valeur.split(";")[8]


def test_la_fiche_est_ecrite_a_cote_du_pdf_puis_jamais_reecrite(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    assert preparer_fiches(tmp_path, lister_connecteurs()).ecrites == [f"{DOSSIER_AV}/metabank-2025.csv"]
    fiche = tmp_path / DOSSIER_AV / "metabank-2025.csv"
    corrigee = fiche.read_text(encoding="utf-8") + "anomalie;31/12/2025;;vu à la main;;;;;;releve.pdf\n"
    fiche.write_text(corrigee, encoding="utf-8")
    assert preparer_fiches(tmp_path, lister_connecteurs()).ecrites == []
    assert fiche.read_text(encoding="utf-8") == corrigee


def test_un_pdf_que_la_fiche_ne_cite_pas_y_est_ajoute_sans_toucher_au_reste(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    preparer_fiches(tmp_path, lister_connecteurs())
    fiche = tmp_path / DOSSIER_AV / "metabank-2025.csv"
    fiche.write_text(fiche.read_text(encoding="utf-8").replace("Patrimoine Vie Plus", "Nom corrigé"), encoding="utf-8")
    ranger(tmp_path, f"{DOSSIER_AV}/copie.pdf", pdf("suravenir_av_2025.txt"))
    preparer_fiches(tmp_path, lister_connecteurs())
    releves = lire_fiche(fiche.read_text(encoding="utf-8"))
    assert [(r.fichier, r.produit) for r in releves] == [
        ("releve.pdf", "Nom corrigé"),
        ("copie.pdf", "Patrimoine Vie Plus"),
    ]


def test_relire_les_pdf_reecrit_la_fiche_et_efface_les_corrections(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    preparer_fiches(tmp_path, lister_connecteurs())
    fiche = tmp_path / DOSSIER_AV / "metabank-2025.csv"
    origine = fiche.read_text(encoding="utf-8")
    fiche.write_text(origine.replace("Patrimoine Vie Plus", "Nom corrigé"), encoding="utf-8")
    preparer_fiches(tmp_path, lister_connecteurs(), relire=True)
    assert fiche.read_text(encoding="utf-8") == origine


def test_une_correction_faite_dans_la_fiche_change_les_chiffres_de_l_application(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    [avant] = charger(tmp_path).releves
    fiche = tmp_path / DOSSIER_AV / "metabank-2025.csv"
    lignes = fiche.read_text(encoding="utf-8").splitlines()
    rang = next(i for i, ligne in enumerate(lignes) if ligne.startswith("synthese;31/12/2025;valeur;"))
    colonnes = lignes[rang].split(";")
    colonnes[8] = "12345,67"
    lignes[rang] = ";".join(colonnes)
    fiche.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    [apres] = charger(tmp_path).releves
    assert (avant.releve.valeur != apres.releve.valeur, apres.releve.valeur) == (True, Decimal("12345.67"))


def test_un_montant_illisible_dans_la_fiche_est_signale_avec_sa_ligne(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    preparer_fiches(tmp_path, lister_connecteurs())
    fiche = tmp_path / DOSSIER_AV / "metabank-2025.csv"
    lignes = fiche.read_text(encoding="utf-8").splitlines()
    rang = next(i for i, ligne in enumerate(lignes) if ligne.startswith("synthese;31/12/2025;valeur;"))
    lignes[rang] = lignes[rang].replace(lignes[rang].split(";")[8], "douze")
    fiche.write_text("\n".join(lignes) + "\n", encoding="utf-8")
    assert any(f"ligne {rang + 1} : montant illisible" in e for e in charger(tmp_path).erreurs)


def test_le_bouton_relire_les_pdf_rend_les_fiches_reecrites(tmp_path):
    ranger(tmp_path, f"{DOSSIER_AV}/releve.pdf", pdf("suravenir_av_2025.txt"))
    preparer_fiches(tmp_path, lister_connecteurs())
    reponse = ENVOIS_JSON["/api/fiches/relire"](tmp_path, {})
    assert reponse == {"ecrites": [f"{DOSSIER_AV}/metabank-2025.csv"], "illisibles": []}


def test_chaque_contrat_montre_sa_synthese_en_distinguant_le_document_du_calcul(donnees):
    fiches = {c["produit"]: c["fiche"] for c in etat(donnees)["contrats"]}
    cardif = next(f for nom, f in fiches.items() if "Cardif" in nom or "Essentiel" in nom)
    # Situation Cardif : valeur et versé imprimés ; le gagné n'y figure pas, il est calculé et dit comme tel.
    assert [(ligne["libelle"], ligne["origine"]) for ligne in cardif["lignes"]] == [
        ("Valeur", "document"), ("Cumul des versements", "document"), ("Gagné (valeur moins versé)", "calcul"),
    ]  # fmt: skip
    assert cardif["annees"] == [] and cardif["fichier"].startswith("metabank-")


def test_un_contrat_suivi_depuis_un_releve_intermediaire_montre_sa_valeur_de_depart(donnees):
    """AV d'Alice : premier relevé en 2025, aucun cumul imprimé ; le gagné part de la valeur au 1er janvier, et le dit."""
    contenu = etat(donnees)
    per = next(c["fiche"] for c in contenu["contrats"] if c["titulaire"] == "Alice")
    libelles = [ligne["libelle"] for ligne in per["lignes"]]
    assert "Valeur au 1er janvier 2025" in libelles and "Gagné depuis le 1er janvier 2025" in libelles
    foyer = next(v for v in contenu["vues"] if v["niveau"] == "foyer")
    # Dernière colonne de la progression : versé et valeurs de départ, plus le gagné, font la valeur.
    assert foyer["verse_et_depart"] + foyer["gain"] == pytest.approx(foyer["valeur"])


def test_les_annees_donnent_verse_frais_gagne_et_leurs_cumuls_le_global_somme_les_contrats(donnees):
    contenu = etat(donnees)
    foyer = next(v for v in contenu["vues"] if v["niveau"] == "foyer")["annees_cumulees"]
    contrats = [a for c in contenu["contrats"] for a in c["fiche"]["annees"]]
    for champ in ("verse", "frais", "intermediaires", "gain"):
        assert sum(a[champ] for a in foyer) == pytest.approx(sum(a[champ] for a in contrats))
        assert foyer[-1][f"{champ}_cumule"] == pytest.approx(sum(a[champ] for a in foyer))


def test_chaque_montant_de_l_annee_a_son_pourcentage_sur_la_bonne_base(donnees):
    vue = next(v for v in etat(donnees)["vues"] if v["niveau"] == "foyer")
    for annee, ligne in zip(vue["annees"], vue["annees_cumulees"], strict=True):
        # Gagné de l'année : sur les sommes placées, comme le rendement de l'année.
        assert ligne["gain_pct"] == pytest.approx(annee["gain_taux"], abs=1e-6)
        assert ligne["frais_pct"] == pytest.approx(ligne["frais"] / annee["capital"], abs=1e-6)
        assert ligne["gain_cumule_pct"] == pytest.approx(ligne["gain_cumule"] / ligne["verse_cumule"], abs=1e-6)


def _fiche_av(dossier):
    ranger(dossier, f"{DOSSIER_AV}/Relevé annuel.pdf", pdf("suravenir_av_2025.txt"))
    charger(dossier)
    return dossier / DOSSIER_AV / "metabank-2025.csv"


def _avec_valeur(texte: str, montant: str) -> str:
    lignes = texte.splitlines()
    rang = next(i for i, ligne in enumerate(lignes) if ligne.startswith("synthese;31/12/2025;valeur;"))
    colonnes = lignes[rang].split(";")
    colonnes[8] = montant
    lignes[rang] = ";".join(colonnes)
    return "\n".join(lignes) + "\n"


def _valeurs(dossier) -> list[Decimal]:
    return [r.releve.valeur for r in charger(dossier).releves]


def test_relire_les_pdf_rend_aussi_ses_chiffres_a_l_application(tmp_path):
    fiche = _fiche_av(tmp_path)
    fiche.write_text(_avec_valeur(fiche.read_text(encoding="utf-8"), "12345,67"), encoding="utf-8")
    assert _valeurs(tmp_path) == [Decimal("12345.67")]
    preparer_fiches(tmp_path, lister_connecteurs(), relire=True)
    assert _valeurs(tmp_path) == [Decimal(21100)]


@pytest.mark.parametrize("encodage", ["cp1252", "mac_roman"])
def test_une_fiche_reenregistree_par_un_tableur_hors_utf8_se_relit_avec_sa_correction(tmp_path, encodage):
    fiche = _fiche_av(tmp_path)
    texte = _avec_valeur(fiche.read_text(encoding="utf-8"), "12 345,67").lstrip(BOM).replace("\n", ";;\r\n")
    fiche.write_bytes((texte + ";;;;;;;;;\r\n").encode(encodage))
    resultat = charger(tmp_path)
    assert [(r.releve.valeur, r.releve.fichier) for r in resultat.releves] == [
        (Decimal("12345.67"), "Relevé annuel.pdf")
    ]
    assert resultat.erreurs == []


@pytest.mark.parametrize(
    ("avant", "apres", "message"),
    [
        ("mouvements.rachats", "mouvements.rachat", "rubrique inconnue"),
        ("synthese;31/12/2025;valeur;", "sintese;31/12/2025;valeur;", "type inconnu"),
        ("type;date;", "typ;date;", "aucun connecteur"),
    ],
)
def test_une_faute_dans_la_fiche_est_signalee_et_garde_la_derniere_version_lisible(tmp_path, avant, apres, message):
    fiche = _fiche_av(tmp_path)
    fiche.write_text(fiche.read_text(encoding="utf-8").replace(avant, apres), encoding="utf-8")
    resultat = charger(tmp_path)
    assert [r.releve.valeur for r in resultat.releves] == [Decimal(21100)]
    assert any(message in e for e in resultat.erreurs) and any(
        "dernière version lisible" in e for e in resultat.erreurs
    )


@pytest.mark.parametrize("effacer", ["la ligne", "le montant"])
def test_une_valeur_effacee_n_est_jamais_lue_comme_zero(tmp_path, effacer):
    fiche = _fiche_av(tmp_path)
    texte = fiche.read_text(encoding="utf-8")
    if effacer == "le montant":
        texte = _avec_valeur(texte, "")
    else:
        texte = "\n".join(ligne for ligne in texte.splitlines() if ";valeur;" not in ligne)
    fiche.write_text(texte, encoding="utf-8")
    resultat = charger(tmp_path)
    assert [r.releve.valeur for r in resultat.releves] == [Decimal(21100)] and resultat.erreurs


def test_un_document_supprime_avec_sa_fiche_n_est_plus_compte_puis_revient_si_on_le_redepose(tmp_path, monkeypatch):
    fiche = _fiche_av(tmp_path)
    source = fiche.with_name("Relevé annuel.pdf")
    contenu = source.read_bytes()
    fiche.unlink()
    source.unlink()
    assert _valeurs(tmp_path) == []
    monkeypatch.setattr(depot, "extraire_texte", lambda chemin: chemin.read_bytes().removeprefix(ENTETE_PDF).decode())
    depot.deposer_releve(tmp_path, "Alice", "releve.pdf", contenu)
    assert _valeurs(tmp_path) == [Decimal(21100)]


def test_un_releve_depose_par_la_page_a_sa_fiche_et_ses_chiffres(tmp_path, monkeypatch):
    monkeypatch.setattr(depot, "extraire_texte", lambda chemin: chemin.read_bytes().removeprefix(ENTETE_PDF).decode())
    depot.deposer_releve(tmp_path, "Alice", "releve.pdf", pdf("suravenir_av_2025.txt"))
    assert _valeurs(tmp_path) == [Decimal(21100)]
    # Sans titulaire (dossier surveillé, « Reconnaître le compte ») : même suite, dans le dossier du contrat connu.
    suivant = pdf("suravenir_av_2025.txt").replace(b"21 100,00", b"21 200,00") + b"\n"
    depot.deposer_releve(tmp_path, "", "rectifie.pdf", suivant)
    assert len(list(tmp_path.glob("Alice/*/2025/*.pdf"))) == 2


def test_les_frais_se_partagent_entre_intermediaires_et_autres(donnees):
    vue = next(v for v in etat(donnees)["vues"] if v["niveau"] == "foyer")
    assert any(a["intermediaires"] for a in vue["annees_cumulees"])
    for a in vue["annees_cumulees"]:
        assert a["frais_autres"] + a["intermediaires"] == pytest.approx(a["frais"], abs=0.011)
        assert a["part_intermediaires"] == pytest.approx(a["intermediaires"] / a["frais"], abs=1e-3)
