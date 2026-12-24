"""Faire entrer un fichier en base, et reconstruire la base depuis les archives seules.

Un import archive le fichier puis enregistre son lot ; une reconstruction relit toutes les archives dans leur ordre
d'entrée avec le même code. Les deux chemins produisent donc la même base, ligne pour ligne.
Seul ce qui n'a pas laissé d'archive (un import refusé avant archivage) disparaît du journal à la reconstruction.
"""

import sqlite3
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from metabank.base.archives import (
    DOSSIER,
    Archive,
    calculer_empreinte,
    choisir_chemin,
    ecrire_archive,
    lister_archives,
)
from metabank.base.ecriture import enregistrer_lot
from metabank.base.lot import Lot
from metabank.base.schema import ouvrir
from metabank.base.verrou import VERROU_DONNEES

FICHIER_BASE = "metabank.db"
# À augmenter quand un lecteur (connecteur) comprend mieux un document déjà archivé : à l'ouverture suivante, la base
# se refait depuis les archives, sans rien demander. 3 : flux de l'année lus dans l'historique des situations (MODELE § 2.4).
VERSION_DES_LECTEURS = "6"

# (provenance, nom du fichier archivé, contenu) -> lot, ou None si aucun connecteur ne reconnaît le fichier.
# Lève LectureImpossible quand le fichier est reconnu mais illisible.
Lecteur = Callable[[str, str, bytes], Lot | None]


class FichierNonReconnu(ValueError):
    """Aucun connecteur ne reconnaît ce fichier : il n'est pas archivé."""


@dataclass(frozen=True)
class Resultat:
    """Ce qu'est devenu un fichier déposé.

    Attributes:
        chemin: de l'archive, relatif à data/archives/ (celle qui existait déjà si deja_present).
        elements: opérations ajoutées et soldes enregistrés ; 0 si deja_present.
    """

    chemin: str
    connecteur: str
    deja_present: bool
    elements: int = 0


def ouvrir_base(dossier_data: Path, lire: Lecteur) -> sqlite3.Connection:
    """Rendre une connexion à data/metabank.db, reconstruite depuis les archives si le fichier a disparu."""
    with VERROU_DONNEES:
        chemin = dossier_data / FICHIER_BASE
        if not chemin.exists() and lister_archives(dossier_data):
            reconstruire(dossier_data, lire)
        connexion = ouvrir(chemin)
        version = connexion.execute("SELECT valeur FROM meta WHERE cle = 'version_des_lecteurs'").fetchone()
        if version is None and not connexion.execute("SELECT 1 FROM archives LIMIT 1").fetchone():
            _noter_version(connexion)
        elif version is None or version[0] != VERSION_DES_LECTEURS:
            connexion.close()
            reconstruire(dossier_data, lire)
            connexion = ouvrir(chemin)
        return connexion


def _noter_version(connexion: sqlite3.Connection) -> None:
    with connexion:
        connexion.execute(
            "INSERT OR REPLACE INTO meta (cle, valeur) VALUES ('version_des_lecteurs', ?)", (VERSION_DES_LECTEURS,)
        )


def importer_fichier(dossier_data: Path, provenance: str, nom: str, contenu: bytes, lire: Lecteur) -> Resultat:
    """Rendre le résultat de l'import : fichier reconnu, archivé une seule fois, lot enregistré en base.

    Raises:
        FichierNonReconnu: aucun connecteur ne le reconnaît (rien n'est archivé).
        ValueError: reconnu mais illisible (LectureImpossible), ou lot invalide (rien n'est archivé).
        CheminRefuse: provenance ou nom de fichier dangereux.
    """
    with VERROU_DONNEES:
        connexion = ouvrir_base(dossier_data, lire)
        try:
            deja = connexion.execute(
                "SELECT chemin FROM archives WHERE empreinte = ?", (calculer_empreinte(contenu),)
            ).fetchone()
            if deja:
                connecteur = connexion.execute(
                    "SELECT connecteur FROM imports JOIN archives a ON a.id = archive_id WHERE a.chemin = ?", deja
                ).fetchone()
                return Resultat(chemin=deja[0], connecteur=connecteur[0] if connecteur else "", deja_present=True)
            chemin = choisir_chemin(dossier_data, provenance, nom)
            lot = lire(provenance, chemin.name, contenu)
            if lot is None:
                raise FichierNonReconnu(f"{nom} : aucun connecteur ne reconnaît ce fichier")
            archive = ecrire_archive(dossier_data, chemin, contenu)
            try:
                with connexion:
                    elements = _integrer(connexion, archive, lot)
            except BaseException:
                # Une archive sans ligne en base serait réintégrée à la prochaine reconstruction : on la retire.
                chemin.unlink()
                raise
            return Resultat(chemin=archive.chemin, connecteur=lot.connecteur, deja_present=False, elements=elements)
        finally:
            connexion.close()


def remplacer_releves(dossier_data: Path, fiches: list[tuple[str, str, bytes]], lire: Lecteur) -> list[str]:
    """Ne garder en base que les relevés des fiches présentes ; rendre les fiches illisibles, avec ce qui a été gardé.

    Les archives gardent toutes les versions d'une fiche : sans ce remplacement, une correction annulée ou un document
    supprimé restait compté. Une fiche illisible garde sa dernière version archivée lisible, plutôt que de faire
    disparaître un contrat du total. MODELE § 0.

    Args:
        fiches: (provenance, nom, contenu) de chaque fiche rangée sous data/<titulaire>/<contrat>/.
    """
    with VERROU_DONNEES:
        connexion = ouvrir_base(dossier_data, lire)
        illisibles, lots = [], []
        try:
            for provenance, nom, contenu in fiches:
                try:
                    lot = lire(provenance, nom, contenu)
                except ValueError:
                    lot = None
                if lot is None:
                    lot = _derniere_version_lisible(connexion, dossier_data, provenance, nom, lire)
                    suite = "dernière version lisible gardée" if lot else "aucune version lisible, contrat non compté"
                    illisibles.append(f"{provenance}/{nom} : fiche illisible, {suite}")
                if lot is not None:
                    lots.append((lot, calculer_empreinte(contenu)))
            with connexion:
                connexion.execute("DELETE FROM releves")
                for lot, empreinte in lots:
                    archive = connexion.execute("SELECT id FROM archives WHERE empreinte = ?", (empreinte,)).fetchone()
                    enregistrer_lot(connexion, lot, archive[0] if archive else None)
        finally:
            connexion.close()
        return illisibles


def _derniere_version_lisible(
    connexion: sqlite3.Connection, dossier_data: Path, provenance: str, nom: str, lire: Lecteur
) -> Lot | None:
    """Rendre le lot de la version archivée la plus récente de cette fiche qui se lit encore, ou None."""
    radical = f"{provenance}/{Path(nom).stem}"
    archives = connexion.execute("SELECT chemin FROM archives ORDER BY archivee_le DESC, id DESC").fetchall()
    for (chemin,) in archives:
        # « metabank-2025.csv », « metabank-2025 (2).csv »… : les versions successives de la même fiche.
        if chemin != f"{radical}.csv" and not chemin.startswith(f"{radical} ("):
            continue
        try:
            lot = lire(provenance, nom, (dossier_data / DOSSIER / chemin).read_bytes())
        except ValueError:
            continue
        if lot is not None:
            return lot
    return None


def reconstruire(dossier_data: Path, lire: Lecteur) -> Path:
    """Rendre le chemin de data/metabank.db, refaite depuis data/archives/ seules.

    La base est construite à côté puis renommée : l'ancienne reste intacte si la reconstruction échoue.
    Une archive illisible ou plus reconnue est notée au journal sans arrêter les autres.
    """
    with VERROU_DONNEES:
        cible = dossier_data / FICHIER_BASE
        temporaire = cible.with_name(FICHIER_BASE + ".tmp")
        temporaire.unlink(missing_ok=True)
        connexion = ouvrir(temporaire)
        try:
            for archive in lister_archives(dossier_data):
                _rejouer(connexion, dossier_data, archive, lire)
            _noter_version(connexion)
        finally:
            connexion.close()
        temporaire.replace(cible)
        return cible


def _rejouer(connexion: sqlite3.Connection, dossier_data: Path, archive: Archive, lire: Lecteur) -> None:
    provenance, _, nom = archive.chemin.rpartition("/")
    contenu = (dossier_data / DOSSIER / archive.chemin).read_bytes()
    try:
        with connexion:
            lot = lire(provenance, nom, contenu)
            if lot is not None:
                _integrer(connexion, archive, lot)
                return
            _noter_echec(connexion, archive, "refus", "aucun connecteur ne reconnaît ce fichier")
    except ValueError as erreur:
        # LectureImpossible, montant à fraction de centime, numéro non masqué : l'archive reste, l'erreur est notée.
        with connexion:
            _noter_echec(connexion, archive, "erreur", str(erreur))


def _integrer(connexion: sqlite3.Connection, archive: Archive, lot: Lot) -> int:
    archive_id = _inserer_archive(connexion, archive)
    elements = enregistrer_lot(connexion, lot, archive_id)
    comptes = ",".join(c.cle for c in lot.comptes)
    _journaliser(connexion, archive, archive_id, (lot.connecteur, comptes, "ok", elements, ""))
    return elements


def _inserer_archive(connexion: sqlite3.Connection, archive: Archive) -> int:
    curseur = connexion.execute(
        "INSERT INTO archives (chemin, empreinte, taille, archivee_le) VALUES (?, ?, ?, ?)",
        (archive.chemin, archive.empreinte, archive.taille, archive.archivee_le),
    )
    return int(curseur.lastrowid or 0)


def _noter_echec(connexion: sqlite3.Connection, archive: Archive, resultat: str, message: str) -> None:
    archive_id = _inserer_archive(connexion, archive)
    _journaliser(connexion, archive, archive_id, ("", "", resultat, 0, message))


def _journaliser(
    connexion: sqlite3.Connection, archive: Archive, archive_id: int, issue: tuple[str, str, str, int, str]
) -> None:
    """Noter au journal issue = (connecteur, clés des comptes séparées par « , », résultat, éléments, message)."""
    # La date d'un import est celle de son archive, pas l'heure de la reconstruction : le journal se refait à l'identique.
    connexion.execute(
        "INSERT INTO imports (le, archive_id, connecteur, compte_cle, resultat, elements, message) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (archive.archivee_le, archive_id, *issue),
    )
