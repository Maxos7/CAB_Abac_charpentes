"""Sorties du regen : CSV (stock enrichi, filtres), rapports et garde-fous.

Écriture — les colonnes et leur ordre viennent du TOML (profil ou [sortie]) :
    ecrire_stock_enrichi, ecrire_csv_filtre
Rapports d'exécution, un jeu par profil (`<nom>` = nom du profil), à côté du stock enrichi :
    bilan_regen_<nom>.csv, rejets_regen_<nom>.csv, categories_candidates_<nom>.csv,
    diff_regen_<nom>.csv, et regen_meta.json (un par exécution)
Garde-fous d'exécution ([controles]) : produits chargés minimum, % de rejets maximum (total et par
cause), mode strict, retenus minimum par filtre. Violation : aucun stock n'est écrasé (code 3).
"""

from __future__ import annotations

import hashlib
import json
import os
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from loguru import logger

from sapeg_regen_stock.filtres import ConfigFiltre, ProduitExclu
from sapeg_regen_stock.reglages import CAUSES_REJET, EXCLUSIONS_CONFIG, Profil


# ──── sortie ────────────────────────────────────────────────────────────────────────────────

def ligne_produit(produit: dict, profil: Profil, srt, empreinte: str) -> dict:
    """Toutes les valeurs disponibles pour un produit retenu (le TOML choisit les colonnes)."""
    ligne = dict(produit)
    if all(k in produit for k in ("b_mm", "h_mm", "classe_resistance", "L_max_m")):
        ligne["libelle_config_materiau"] = srt.format_libelle_config.format(
            b=produit["b_mm"], h=produit["h_mm"], classe=produit["classe_resistance"], L=produit["L_max_m"]
        )
    ligne.update(statut_ingestion="valide", raison_exclusion="", config_hash=empreinte,
                 statut_filtre="retenu", regle_violee="")
    return ligne


# Écritures différées : chaque CSV est d'abord écrit en « .tmp » ; `valider_ecritures` les renomme
# tous ensemble. Une panne d'écriture laisse donc les stocks précédents intacts et cohérents.
Etape = list  # liste de (fichier temporaire, fichier définitif)


def _ecrire(lignes: list[dict], colonnes: list[str], chemin: Path, srt, etape: Etape) -> None:
    df = pd.DataFrame(lignes, columns=colonnes)
    tmp = chemin.with_name(chemin.name + ".tmp")
    try:
        chemin.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(tmp, sep=srt.separateur, encoding=srt.encodage, index=False)
    except Exception as e:
        logger.error(f"Impossible d'écrire {chemin} : {e}")
        abandonner_ecritures(etape + [(tmp, chemin)])
        sys.exit(4)
    etape.append((tmp, chemin))


def abandonner_ecritures(etape: Etape) -> None:
    for tmp, _ in etape:
        tmp.unlink(missing_ok=True)


def valider_ecritures(etape: Etape) -> None:
    """Remplace les fichiers définitifs par les fichiers temporaires (code 4 si le remplacement échoue)."""
    try:
        for tmp, chemin in etape:
            os.replace(tmp, chemin)
    except OSError as e:
        logger.error(f"Impossible de remplacer {chemin} : {e}")
        abandonner_ecritures(etape)
        sys.exit(4)


def ecrire_stock_enrichi(produits: list[dict], profil: Profil, srt, empreinte: str, etape: Etape) -> None:
    """Prépare l'écriture du stock enrichi du profil (effective à `valider_ecritures`)."""
    lignes = [ligne_produit(p, profil, srt, empreinte) for p in produits]
    _ecrire(lignes, profil.colonnes, profil.sortie, srt, etape)
    logger.info(f"[{profil.nom}] stock enrichi préparé : {len(produits)} produits -> {profil.sortie}")


def ecrire_csv_filtre(
    produits: list[dict],
    exclus: list[ProduitExclu],
    filtre: ConfigFiltre,
    profil: Profil,
    srt,
    empreinte: str,
    etape: Etape,
) -> None:
    """Prépare le CSV d'un filtre : produits retenus, puis produits exclus avec la règle violée."""
    lignes = [ligne_produit(p, profil, srt, empreinte) for p in produits]
    lignes += [
        {
            "id_produit": ex.id_produit,
            "statut_filtre": "exclu",
            "regle_violee": ex.regle_violee,
            "config_hash": empreinte,
        }
        for ex in exclus
    ]
    chemin = Path(filtre.sortie)
    _ecrire(lignes, profil.colonnes_filtre, chemin, srt, etape)
    logger.info(f"Filtre '{filtre.nom}' : {len(produits)} retenus -> {chemin}")


# ──── rapport ───────────────────────────────────────────────────────────────────────────────

# Compteurs qui ne sont pas des rejets : pas de pourcentage du périmètre.
_SANS_POURCENTAGE = ("lignes_lues", "dans_perimetre", "hors_categorie_structure", "produits_charges")


def _csv(df: pd.DataFrame, chemin: Path, srt) -> None:
    chemin.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(chemin, sep=srt.separateur, encoding=srt.encodage, index=False)


def lire_etat_precedent(chemin: Path, srt) -> pd.DataFrame | None:
    """Lit le stock enrichi de l'exécution précédente (None si absent ou illisible)."""
    if not chemin.exists():
        return None
    try:
        df = pd.read_csv(chemin, sep=srt.separateur, encoding=srt.encodage, dtype=str, keep_default_na=False)
    except Exception as e:  # fichier corrompu : on n'empêche pas la régénération
        logger.warning(f"État précédent illisible ({chemin.name}) : {e} — pas de comparaison")
        return None
    return df if "id_produit" in df.columns else None


def ecrire_bilan(dossier: Path, nom: str, bilan: Counter, rejets: list[dict], srt) -> None:
    perimetre = bilan.get("dans_perimetre", 0)
    lignes = [
        {
            "cause": k,
            "nombre": v,
            "pct_perimetre": round(100.0 * v / perimetre, 2) if perimetre and k not in _SANS_POURCENTAGE else "",
        }
        for k, v in bilan.items()
    ]
    _csv(pd.DataFrame(lignes), dossier / f"bilan_regen_{nom}.csv", srt)
    _csv(
        pd.DataFrame(rejets, columns=["id_produit", "ligne_csv", "cause", "detail", "libelle"]),
        dossier / f"rejets_regen_{nom}.csv",
        srt,
    )


def ecrire_candidates(dossier: Path, nom: str, candidats: dict[str, dict], arbre_chemin, srt) -> None:
    """Catégories hors périmètre dont les libellés ressemblent aux articles du profil."""
    lignes = [
        {"code": code, "chemin": arbre_chemin(code), "nb_produits_ressemblants": v["n"], "exemple": v["exemple"]}
        for code, v in sorted(candidats.items(), key=lambda kv: -kv[1]["n"])
    ]
    _csv(
        pd.DataFrame(lignes, columns=["code", "chemin", "nb_produits_ressemblants", "exemple"]),
        dossier / f"categories_candidates_{nom}.csv",
        srt,
    )
    if lignes:
        logger.warning(
            f"[{nom}] {len(lignes)} catégorie(s) HORS périmètre contiennent des libellés ressemblant au profil "
            f"(voir categories_candidates_{nom}.csv) — à ajouter à branches_incluses si besoin : "
            f"{[l['code'] for l in lignes[:8]]}"
        )


def comparer(
    ancien: pd.DataFrame | None, nouveau: pd.DataFrame, dossier: Path, nom: str, ignorer: list[str], srt
) -> dict[str, int]:
    """Écrit diff_regen_<nom>.csv et retourne {ajoutes, retires, modifies}."""
    if ancien is None:
        logger.info(f"[{nom}] aucune exécution précédente : pas de comparaison")
        return {}
    a, n = ancien.set_index("id_produit"), nouveau.set_index("id_produit")
    champs = [c for c in n.columns if c in a.columns and c not in ignorer]
    lignes: list[dict] = []
    for pid in sorted(set(n.index) - set(a.index)):
        lignes.append({"id_produit": pid, "type": "ajoute", "champ": "", "avant": "", "apres": n.loc[pid].get("libelle", "")})
    for pid in sorted(set(a.index) - set(n.index)):
        lignes.append({"id_produit": pid, "type": "retire", "champ": "", "avant": a.loc[pid].get("libelle", ""), "apres": ""})
    for pid in sorted(set(a.index) & set(n.index)):
        for champ in champs:
            av, ap = str(a.loc[pid, champ]), str(n.loc[pid, champ])
            if av != ap:
                lignes.append({"id_produit": pid, "type": "modifie", "champ": champ, "avant": av, "apres": ap})
    _csv(pd.DataFrame(lignes, columns=["id_produit", "type", "champ", "avant", "apres"]),
         dossier / f"diff_regen_{nom}.csv", srt)
    resume = {
        "ajoutes": sum(1 for l in lignes if l["type"] == "ajoute"),
        "retires": sum(1 for l in lignes if l["type"] == "retire"),
        "modifies": len({l["id_produit"] for l in lignes if l["type"] == "modifie"}),
    }
    logger.info(f"[{nom}] écart avec l'exécution précédente : {resume} (détail : diff_regen_{nom}.csv)")
    return resume


def ecrire_meta(
    dossier: Path,
    fichier_source: Path,
    empreinte_config: str,
    bilans: dict[str, Counter],
    diffs: dict[str, dict[str, int]],
) -> None:
    sha = hashlib.sha256(fichier_source.read_bytes()).hexdigest()[:12]
    meta = {
        "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "fichier_source": fichier_source.name,
        "empreinte_source": sha,
        "empreinte_config": empreinte_config,
        "profils": {
            nom: {"bilan": dict(bilan), "ecart_precedent": diffs.get(nom, {})} for nom, bilan in bilans.items()
        },
    }
    dossier.mkdir(parents=True, exist_ok=True)
    cible = dossier / "regen_meta.json"
    tmp = cible.with_name(cible.name + ".tmp")
    tmp.write_text(json.dumps(meta, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, cible)


# ──── controles ─────────────────────────────────────────────────────────────────────────────

def verifier_garde_fous(bilan: Counter, ctrl) -> list[str]:
    """Retourne la liste des garde-fous violés (vide si tout va bien). ctrl = section [controles]."""
    violations: list[str] = []
    charges = bilan.get("produits_charges", 0)
    perimetre = bilan.get("dans_perimetre", 0)

    if charges < ctrl.produits_charges_min:
        violations.append(
            f"produits chargés = {charges} < minimum {ctrl.produits_charges_min} (produits_charges_min)"
        )

    if perimetre > 0:
        rejets_total = sum(bilan.get(c, 0) for c in CAUSES_REJET if c not in EXCLUSIONS_CONFIG)
        pct_total = 100.0 * rejets_total / perimetre
        if pct_total > ctrl.rejet_total_max_pct:
            violations.append(
                f"rejets = {pct_total:.1f} % du périmètre ({rejets_total}/{perimetre}) "
                f"> maximum {ctrl.rejet_total_max_pct} % (rejet_total_max_pct)"
            )
        for cause, maxi in ctrl.rejet_max_pct.items():
            n = bilan.get(cause, 0)
            pct = 100.0 * n / perimetre
            if pct > maxi:
                violations.append(
                    f"{cause} = {pct:.1f} % du périmètre ({n}/{perimetre}) > maximum {maxi} % (rejet_max_pct)"
                )
    return violations


def verifier_strict(bilan: Counter, ctrl) -> list[str]:
    """En mode strict : cause bloquante présente = violation."""
    if not ctrl.mode_strict:
        return []
    return [
        f"mode strict : {bilan[c]} cas de '{c}'"
        for c in ctrl.causes_bloquantes
        if bilan.get(c, 0) > 0
    ]
