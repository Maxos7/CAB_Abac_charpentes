"""Pipeline complet sapeg_regen_stock (EF-021).

Le CSV SAPEG est lu une fois, puis chaque profil d'article (voir profils.py) est traité :

    1. Chargement et attribution des valeurs (chargeur) → produits, bilan, rejets, candidats
    2. Rapports du profil (bilan, rejets, catégories candidates) — toujours écrits
    3. Filtrage (calculé avant toute écriture)
    4. Garde-fous : violation dans un profil → AUCUN stock écrasé, code de sortie 3
    5. Écriture du stock enrichi et des CSV de filtre de chaque profil, écart avec l'exécution précédente

IMPORTANT : aucun import depuis abac_charpente_vectoriser (Constitution IV — couplage faible).
"""

from __future__ import annotations

import dataclasses
import sys
from collections import Counter
from pathlib import Path

import pandas as pd
from loguru import logger

from sapeg_regen_stock.chargeur import charger_profil, detecter_fichier_stock, lire_stock
from sapeg_regen_stock.extraction import Arbre
from sapeg_regen_stock.filtres import filtrer_stock
from sapeg_regen_stock.reglages import Reglages
from sapeg_regen_stock.sortie import (
    comparer,
    ecrire_bilan,
    ecrire_candidates,
    ecrire_csv_filtre,
    ecrire_meta,
    ecrire_stock_enrichi,
    lire_etat_precedent,
    valider_ecritures,
    verifier_garde_fous,
    verifier_strict,
)


def run(
    source: Path | str,
    reglages: Reglages,
    stock_enrichi_path: Path | None = None,
) -> dict[str, Path]:
    """Pipeline complet : détection → chargement → filtrage → écriture, pour chaque profil.

    Paramètres :
        source             : répertoire (auto-détection) ou chemin direct du CSV stock
        reglages           : réglages validés (charger_reglages) ; contiennent profils et filtres
        stock_enrichi_path : remplace la sortie du profil, s'il n'y en a qu'un

    Retourne : {filtre.nom: Path(filtre.sortie)} pour chaque filtre traité.
    Lève SystemExit(3) si un garde-fou est violé (aucun stock écrasé).
    """
    cfg = reglages.cfg
    profils = list(reglages.profils)
    if stock_enrichi_path is not None:
        if len(profils) == 1:
            profils[0] = dataclasses.replace(profils[0], sortie=Path(stock_enrichi_path))
        else:
            logger.warning("--stock-enrichi ignoré : plusieurs profils (chaque profil a sa propre sortie)")

    source = Path(source)
    fichier_stock = (
        source if source.is_file() else detecter_fichier_stock(source, pattern=cfg.ingestion.pattern_fichier)
    )
    df, cols, bilan_lecture = lire_stock(fichier_stock, reglages)
    arbre = Arbre.charger(cfg.ingestion.fichier_categories)
    srt = cfg.sortie

    # 1-3. Chargement, rapports et filtrage de chaque profil (rien d'écrit sauf les rapports)
    traites = []
    violations: list[str] = []
    for profil in profils:
        bilan: Counter = Counter(bilan_lecture)
        rejets: list[dict] = []
        candidats: dict[str, dict] = {}
        produits = charger_profil(df, cols, reglages, profil, bilan, rejets, candidats)
        if not produits:
            logger.warning(f"[{profil.nom}] aucun produit chargé depuis le fichier stock.")

        ancien = lire_etat_precedent(profil.sortie, srt)
        ecrire_bilan(profil.dossier, profil.nom, bilan, rejets, srt)
        if profil.candidats_possibles:  # la détection de catégories candidates repose sur des indices « bois »
            ecrire_candidates(
                profil.dossier, profil.nom, candidats, lambda code: arbre.chemin(code) or code, srt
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

    # 4. Garde-fous : en cas de violation, aucun stock n'est écrasé (code 3)
    if violations:
        logger.error("GARDE-FOU(S) VIOLÉ(S) — stocks NON régénérés (fichiers précédents conservés) :")
        for m in violations:
            logger.error(f"  - {m}")
        logger.error(f"Voir bilan_regen_<profil>.csv et rejets_regen_<profil>.csv dans {profils[0].dossier}")
        sys.exit(3)

    # 5. Écriture, puis écart avec l'exécution précédente
    resultats: dict[str, Path] = {}
    bilans: dict[str, Counter] = {}
    diffs: dict[str, dict[str, int]] = {}
    etape: list = []  # tout est écrit en fichiers temporaires, puis remplacé d'un bloc
    for profil, produits, filtrages, bilan, ancien in traites:
        ecrire_stock_enrichi(produits, profil, srt, reglages.empreinte, etape)
        for filtre, retenus, exclus in filtrages:
            ecrire_csv_filtre(retenus, exclus, filtre, profil, srt, reglages.empreinte, etape)
            resultats[filtre.nom] = Path(filtre.sortie)
    valider_ecritures(etape)
    for profil, produits, filtrages, bilan, ancien in traites:
        nouveau = pd.read_csv(
            profil.sortie, sep=srt.separateur, encoding=srt.encodage, dtype=str, keep_default_na=False
        )
        diffs[profil.nom] = comparer(
            ancien, nouveau, profil.dossier, profil.nom, srt.diff_ignorer, srt
        )
        bilans[profil.nom] = bilan
    ecrire_meta(profils[0].dossier, fichier_stock, reglages.empreinte, bilans, diffs)
    return resultats
