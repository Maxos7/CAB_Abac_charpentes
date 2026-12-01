"""Pipeline complet sapeg_regen_stock (EF-021).

Le CSV SAPEG est lu une fois, puis chaque profil d'article (voir profils.py) est traité :

    1. Chargement et attribution des valeurs (chargeur) → produits, bilan, rejets, candidats
    2. Rapports (bilan, rejets, catégories candidates) — toujours écrits dans la base
    3. Filtrage (calculé avant toute écriture)
    4. Garde-fous : violation dans un profil → AUCUN stock écrasé, code de sortie 3
    5. Écriture des tables d'articles, du verdict des filtres et des vues DANS UNE TRANSACTION
       (tout ou rien), puis écart avec l'exécution précédente
    6. Historique : une ligne ajoutée à ``execution`` à chaque exécution (y compris bloquée)

La sortie est la base DuckDB (``[sortie].base``) ; les CSV ne sont écrits que si ``export_csv`` est actif.
Organisation de la base : voir ``depot``.

IMPORTANT : aucun import depuis abac_charpente_vectoriser (Constitution IV — couplage faible).
"""

from __future__ import annotations

import sys
from collections import Counter
from pathlib import Path

import pandas as pd
from loguru import logger

from sapeg_regen_stock.chargeur import charger_profil, detecter_fichier_stock, lire_stock
from sapeg_regen_stock.depot import (
    BaseVerrouillee,
    Depot,
    table_article,
    vue_filtre,
    vue_filtre_exclus,
)
from sapeg_regen_stock.extraction import Arbre
from sapeg_regen_stock.filtres import filtrer_stock
from sapeg_regen_stock.reglages import Reglages
from sapeg_regen_stock.sortie import (
    comparer,
    df_article,
    df_filtre_resultat,
    df_rapport_bilan,
    df_rapport_candidates,
    df_rapport_rejets,
    ligne_execution,
    lire_etat_precedent,
    sql_vue_filtre,
    sql_vue_filtre_exclus,
    verifier_garde_fous,
    verifier_strict,
)


def run(
    source: Path | str,
    reglages: Reglages,
    base: Path | str | None = None,
    export_csv: bool | None = None,
) -> dict[str, str]:
    """Pipeline complet : détection → chargement → filtrage → écriture dans la base, pour chaque profil.

    Paramètres :
        source     : répertoire (auto-détection) ou chemin direct du CSV stock
        reglages   : réglages validés (charger_reglages) ; contiennent profils et filtres
        base       : fichier DuckDB de sortie ; défaut : ``[sortie].base`` des réglages
        export_csv : écrit aussi les CSV (chemins ``sortie`` des profils et filtres) ;
                     défaut : ``[sortie].export_csv`` des réglages

    Retourne : {filtre.nom: nom de la vue des articles retenus} pour chaque filtre traité.
    Lève SystemExit(3) si un garde-fou est violé (aucun stock écrasé), SystemExit(4) si la base est verrouillée.
    """
    cfg = reglages.cfg
    srt = cfg.sortie
    profils = list(reglages.profils)
    depot = Depot(base if base is not None else srt.base, srt, srt.export_csv if export_csv is None else export_csv)

    try:
        depot.con  # ouvre la base TOUT DE SUITE : échec immédiat si elle est verrouillée
    except BaseVerrouillee as e:
        logger.error(str(e))
        sys.exit(4)

    source = Path(source)
    fichier_stock = (
        source if source.is_file() else detecter_fichier_stock(source, pattern=cfg.ingestion.pattern_fichier)
    )
    df, cols, bilan_lecture = lire_stock(fichier_stock, reglages)
    arbre = Arbre.charger(cfg.ingestion.fichier_categories)
    dossier = profils[0].dossier  # dossier des exports CSV des rapports

    try:
        # 1-3. Chargement et filtrage de chaque profil (rien d'écrit pour l'instant)
        traites = []
        violations: list[str] = []
        bilans_df, rejets_df, candidats_df = [], [], []
        for profil in profils:
            bilan: Counter = Counter(bilan_lecture)
            rejets: list[dict] = []
            candidats: dict[str, dict] = {}
            produits = charger_profil(df, cols, reglages, profil, bilan, rejets, candidats)
            if not produits:
                logger.warning(f"[{profil.nom}] aucun produit chargé depuis le fichier stock.")

            ancien = lire_etat_precedent(depot, profil.nom)
            bilans_df.append(df_rapport_bilan(profil.nom, bilan))
            rejets_df.append(df_rapport_rejets(profil.nom, rejets))
            if profil.candidats_possibles:  # la détection de catégories candidates repose sur des indices « bois »
                candidats_df.append(
                    df_rapport_candidates(profil.nom, candidats, lambda code: arbre.chemin(code) or code)
                )

            filtrages = [
                (f, *filtrer_stock(produits, f)) for f in reglages.filtres if f.profil == profil.nom
            ]
            ctl = profil.controles
            v = verifier_garde_fous(bilan, ctl) + verifier_strict(bilan, ctl)
            v += [
                f"filtre '{f.nom}' : {len(retenus)} produit(s) retenu(s) "
                f"< minimum {ctl['filtre_retenus_min']} (filtre_retenus_min)"
                for f, retenus, _ in filtrages
                if len(retenus) < ctl["filtre_retenus_min"]
            ]
            violations += [f"[{profil.nom}] {m}" for m in v]
            traites.append((profil, produits, filtrages, bilan, ancien))
        bilans: dict[str, Counter] = {profil.nom: bilan for profil, _, _, bilan, _ in traites}

        # 2. Rapports : toujours écrits, même si un garde-fou bloque le stock
        depot.ecrire("rapport_bilan", pd.concat(bilans_df, ignore_index=True), dossier / "rapport_bilan.csv")
        depot.ecrire("rapport_rejets", pd.concat(rejets_df, ignore_index=True), dossier / "rapport_rejets.csv")
        if candidats_df:
            depot.ecrire("rapport_candidates", pd.concat(candidats_df, ignore_index=True), dossier / "rapport_candidates.csv")

        # 4. Garde-fous : en cas de violation, aucun stock n'est écrasé (code 3)
        if violations:
            logger.error("GARDE-FOU(S) VIOLÉ(S) — stocks NON régénérés (tables précédentes conservées) :")
            for m in violations:
                logger.error(f"  - {m}")
            logger.error(f"Voir les tables rapport_bilan et rapport_rejets de {depot.chemin}")
            depot.ajouter("execution", ligne_execution(fichier_stock, reglages.empreinte, "bloque", bilans, {}, violations))
            sys.exit(3)

        # 5. Écriture : articles, verdict des filtres et vues en une seule transaction (tout ou rien)
        resultats: dict[str, str] = {}
        with depot.transaction():
            depot.supprimer_anciennes_tables([f.nom for f in reglages.filtres])
            verdicts: list[pd.DataFrame] = []
            for profil, produits, filtrages, bilan, ancien in traites:
                depot.ecrire(
                    table_article(profil.nom),
                    df_article(produits, profil, srt, reglages.empreinte),
                    profil.sortie,
                )
                logger.info(f"[{profil.nom}] {len(produits)} articles -> table {table_article(profil.nom)}")
                for filtre, retenus, exclus in filtrages:
                    verdicts.append(df_filtre_resultat(filtre.nom, retenus, exclus))
            depot.ecrire(
                "filtre_resultat",
                pd.concat(verdicts, ignore_index=True) if verdicts else df_filtre_resultat("", [], []),
            )
            for profil, produits, filtrages, bilan, ancien in traites:
                for filtre, retenus, exclus in filtrages:
                    depot.creer_vue(vue_filtre(filtre.nom), sql_vue_filtre(filtre.nom, profil), Path(filtre.sortie))
                    depot.creer_vue(vue_filtre_exclus(filtre.nom), sql_vue_filtre_exclus(filtre.nom, profil))
                    resultats[filtre.nom] = vue_filtre(filtre.nom)
                    logger.info(
                        f"Filtre '{filtre.nom}' : {len(retenus)} retenus, {len(exclus)} exclus "
                        f"-> vues {vue_filtre(filtre.nom)} et {vue_filtre_exclus(filtre.nom)}"
                    )

        # Écart avec l'exécution précédente, historique, puis export CSV éventuel
        diffs: dict[str, dict[str, int]] = {}
        lignes_diff: list[pd.DataFrame] = []
        for profil, produits, filtrages, bilan, ancien in traites:
            diff, diffs[profil.nom] = comparer(ancien, depot.lire(table_article(profil.nom)), profil.nom, srt.diff_ignorer)
            lignes_diff.append(diff)
        depot.ecrire("rapport_diff", pd.concat(lignes_diff, ignore_index=True), dossier / "rapport_diff.csv")
        depot.ajouter("execution", ligne_execution(fichier_stock, reglages.empreinte, "ok", bilans, diffs, []))
        depot.exporter_en_attente()
    finally:
        depot.fermer()
    return resultats
