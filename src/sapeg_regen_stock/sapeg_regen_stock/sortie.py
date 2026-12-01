"""Sorties du regen : DataFrames des tables, rapports et garde-fous.

Écriture : voir ``depot`` (base DuckDB, organisation décrite en tête de ce module). Ici on construit :
    df_article            table ``article_<profil>``
    df_filtre_resultat    lignes de ``filtre_resultat`` d'un filtre
    sql_vue_filtre*       SQL des vues ``vue_<filtre>`` et ``vue_<filtre>_exclus``
    df_rapport_*          tables ``rapport_*`` (une ligne porte son ``profil``)
    ligne_execution       ligne de l'historique ``execution``
Garde-fous d'exécution ([controles]) : produits chargés minimum, % de rejets maximum (total et par
cause), mode strict, retenus minimum par filtre. Violation : aucun stock n'est écrasé (code 3).
"""

from __future__ import annotations

import hashlib
import json
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
from loguru import logger

from sapeg_regen_stock.depot import _q, table_article
from sapeg_regen_stock.filtres import ProduitExclu
from sapeg_regen_stock.reglages import CAUSES_REJET, EXCLUSIONS_CONFIG, Profil


# ──── articles ──────────────────────────────────────────────────────────────────────────────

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


def df_article(produits: list[dict], profil: Profil, srt, empreinte: str) -> pd.DataFrame:
    """Table ``article_<profil>`` : un article par ligne ; ``categories`` en liste de codes."""
    df = pd.DataFrame([ligne_produit(p, profil, srt, empreinte) for p in produits], columns=profil.colonnes)
    if "categories" in df.columns:
        df["categories"] = df["categories"].map(
            lambda s: [c.strip() for c in s.split("@") if c.strip()] if isinstance(s, str) else []
        )
    return df


# ──── filtres ───────────────────────────────────────────────────────────────────────────────

def df_filtre_resultat(
    filtre: str, retenus: list[dict], exclus: list[ProduitExclu]
) -> pd.DataFrame:
    """Verdict d'un filtre : une ligne par produit (retenu, ou exclu avec la règle violée)."""
    lignes = [{"filtre": filtre, "id_produit": p["id_produit"], "statut": "retenu", "regle_violee": ""} for p in retenus]
    lignes += [
        {"filtre": filtre, "id_produit": ex.id_produit, "statut": "exclu", "regle_violee": ex.regle_violee}
        for ex in exclus
    ]
    return pd.DataFrame(lignes, columns=["filtre", "id_produit", "statut", "regle_violee"])


def sql_vue_filtre(filtre: str, profil: Profil) -> str:
    """Vue des articles retenus par ``filtre`` : colonnes ``colonnes_filtre`` du profil (hors verdict)."""
    cols = [c for c in profil.colonnes_filtre if c in profil.colonnes]
    liste = ", ".join(f"a.{_q(c)}" for c in cols)
    return (
        f"SELECT {liste} FROM {_q(table_article(profil.nom))} a "
        f"JOIN filtre_resultat f ON f.id_produit = a.id_produit "
        f"WHERE f.filtre = '{filtre.replace(chr(39), chr(39) * 2)}' AND f.statut = 'retenu'"
    )


def sql_vue_filtre_exclus(filtre: str, profil: Profil) -> str:
    """Vue des articles exclus par ``filtre``, avec la règle violée."""
    cols = [c for c in ("id_produit", "libelle", "essence", "b_mm", "h_mm", "L_max_m", "classe_resistance")
            if c in profil.colonnes]
    liste = ", ".join(f"a.{_q(c)}" for c in cols)
    return (
        f"SELECT {liste}, f.regle_violee FROM {_q(table_article(profil.nom))} a "
        f"JOIN filtre_resultat f ON f.id_produit = a.id_produit "
        f"WHERE f.filtre = '{filtre.replace(chr(39), chr(39) * 2)}' AND f.statut = 'exclu'"
    )


# ──── rapports ──────────────────────────────────────────────────────────────────────────────

# Compteurs qui ne sont pas des rejets : pas de pourcentage du périmètre.
_SANS_POURCENTAGE = ("lignes_lues", "dans_perimetre", "hors_categorie_structure", "produits_charges")


def df_rapport_bilan(profil: str, bilan: Counter) -> pd.DataFrame:
    perimetre = bilan.get("dans_perimetre", 0)
    lignes = [
        {
            "profil": profil,
            "cause": k,
            "nombre": v,
            "pct_perimetre": round(100.0 * v / perimetre, 2) if perimetre and k not in _SANS_POURCENTAGE else None,
        }
        for k, v in bilan.items()
    ]
    return pd.DataFrame(lignes, columns=["profil", "cause", "nombre", "pct_perimetre"])


def df_rapport_rejets(profil: str, rejets: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(rejets, columns=["id_produit", "ligne_csv", "cause", "detail", "libelle"])
    df.insert(0, "profil", profil)
    return df


def df_rapport_candidates(profil: str, candidats: dict[str, dict], arbre_chemin) -> pd.DataFrame:
    """Catégories hors périmètre dont les libellés ressemblent aux articles du profil."""
    lignes = [
        {"profil": profil, "code": code, "chemin": arbre_chemin(code),
         "nb_produits_ressemblants": v["n"], "exemple": v["exemple"]}
        for code, v in sorted(candidats.items(), key=lambda kv: -kv[1]["n"])
    ]
    if lignes:
        logger.warning(
            f"[{profil}] {len(lignes)} catégorie(s) HORS périmètre contiennent des libellés ressemblant au profil "
            f"(voir la table rapport_candidates) — à ajouter à branches_incluses si besoin : "
            f"{[l['code'] for l in lignes[:8]]}"
        )
    return pd.DataFrame(
        lignes, columns=["profil", "code", "chemin", "nb_produits_ressemblants", "exemple"]
    )


def lire_etat_precedent(depot, profil: str) -> pd.DataFrame | None:
    """Articles de l'exécution précédente (None si absent). Lit aussi l'ancienne organisation (stock_enrichi_*)."""
    for nom in (table_article(profil), f"stock_enrichi_{profil}"):
        try:
            df = depot.lire(nom)
        except Exception as e:  # table illisible : on n'empêche pas la régénération
            logger.warning(f"État précédent illisible ({nom}) : {e} — pas de comparaison")
            return None
        if df is not None and "id_produit" in df.columns:
            return df
    return None


def comparer(
    ancien: pd.DataFrame | None, nouveau: pd.DataFrame, profil: str, ignorer: list[str]
) -> tuple[pd.DataFrame, dict[str, int]]:
    """Écart avec l'exécution précédente : (lignes du rapport, {ajoutes, retires, modifies})."""
    colonnes = ["profil", "id_produit", "type", "champ", "avant", "apres"]
    if ancien is None:
        logger.info(f"[{profil}] aucune exécution précédente : pas de comparaison")
        return pd.DataFrame(columns=colonnes), {}
    def texte(df: pd.DataFrame) -> pd.DataFrame:
        """Tout en texte ; les listes (``categories``) sont jointes par « @ » (comparables à l'ancien format)."""
        df = df.copy()
        for c in df.columns:
            df[c] = df[c].map(lambda v: "@".join(map(str, v)) if hasattr(v, "tolist") and not isinstance(v, str) else v)
        return df.astype(str)

    a = texte(ancien).set_index("id_produit")
    n = texte(nouveau).set_index("id_produit")
    champs = [c for c in n.columns if c in a.columns and c not in ignorer]
    lignes: list[dict] = []
    for pid in sorted(set(n.index) - set(a.index)):
        lignes.append({"profil": profil, "id_produit": pid, "type": "ajoute", "champ": "", "avant": "", "apres": n.loc[pid].get("libelle", "")})
    for pid in sorted(set(a.index) - set(n.index)):
        lignes.append({"profil": profil, "id_produit": pid, "type": "retire", "champ": "", "avant": a.loc[pid].get("libelle", ""), "apres": ""})
    for pid in sorted(set(a.index) & set(n.index)):
        for champ in champs:
            av, ap = str(a.loc[pid, champ]), str(n.loc[pid, champ])
            if av != ap:
                lignes.append({"profil": profil, "id_produit": pid, "type": "modifie", "champ": champ, "avant": av, "apres": ap})
    resume = {
        "ajoutes": sum(1 for l in lignes if l["type"] == "ajoute"),
        "retires": sum(1 for l in lignes if l["type"] == "retire"),
        "modifies": len({l["id_produit"] for l in lignes if l["type"] == "modifie"}),
    }
    logger.info(f"[{profil}] écart avec l'exécution précédente : {resume} (table rapport_diff)")
    return pd.DataFrame(lignes, columns=colonnes), resume


def ligne_execution(
    fichier_source: Path,
    empreinte_config: str,
    statut: str,
    bilans: dict[str, Counter],
    diffs: dict[str, dict[str, int]],
    violations: list[str],
) -> pd.DataFrame:
    """Une ligne de l'historique ``execution`` (ajoutée à chaque exécution, y compris bloquée)."""
    sha = hashlib.sha256(fichier_source.read_bytes()).hexdigest()[:12]
    profils = {nom: {"bilan": dict(b), "ecart_precedent": diffs.get(nom, {})} for nom, b in bilans.items()}
    return pd.DataFrame(
        [
            {
                "date_utc": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                "statut": statut,
                "fichier_source": fichier_source.name,
                "empreinte_source": sha,
                "empreinte_config": empreinte_config,
                "violations": " | ".join(violations),
                "profils": json.dumps(profils, ensure_ascii=False),
            }
        ]
    )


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
