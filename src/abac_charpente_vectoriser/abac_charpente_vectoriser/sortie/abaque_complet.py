"""
sortie.abaque_complet
=====================
Export CSV complet — une ligne par couple (matériau, longueur).

Colonnes : identifiants + longueur + tous les taux ELU + tous les taux ELS.
Usage : analyse détaillée par vérification, tracé de courbes taux = f(L).

Le fichier global est écrit une seule fois en fin de pipeline (toutes configs
confondues) dans ``abaque_complet_global.csv``.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pandas as pd

from ..modeles.config_calcul import ConfigCalculVect
from ..modeles.config_materiau import ConfigMatériauVect


# Colonnes de ``construire_df_complet`` stockées une seule fois par combinaison (table ``configs``)
COLS_CONFIG: tuple[str, ...] = (
    "id_config_calcul", "type_poutre", "usage", "pente_deg", "entraxe_m", "classe_service",
    "g_k_kNm2", "g2_k_kNm2", "q_k_kNm2", "categorie_q", "s_k_kNm2", "w_k_kNm2",
    "type_toiture_vent", "double_flexion", "fleches_double", "contre_fleche_mm", "second_oeuvre",
    "entraxe_antideversement_mm", "longueur_appui_mm", "marge_longueur_article_m", "limite_fleche_inst",
    "limite_fleche_fin_brut", "limite_fleche_fin", "limite_fleche_2",
)
# Colonnes décrivant l'article / la section : portées par les tables ``articles`` et ``sections``
COLS_MATERIAU: tuple[str, ...] = (
    "id_produit", "libelle", "essence", "id_config_materiau", "classe_resistance",
    "classe_estimee", "b_mm", "h_mm",
)


def construire_df_complet(
    longueurs_m: np.ndarray,
    taux_elu: dict[str, np.ndarray],
    taux_els: dict[str, np.ndarray],
    materiaux: list[ConfigMatériauVect],
    config: ConfigCalculVect,
    combo_elu: dict[str, np.ndarray] | None = None,
    combo_els: dict[str, np.ndarray] | None = None,
    valeur_elu: dict[str, np.ndarray] | None = None,
    valeur_els: dict[str, np.ndarray] | None = None,
    limite_fleche_inst_eff: float | None = None,
    limite_fleche_fin_brut_eff: float | None = None,
    limite_fleche_fin_eff: float | None = None,
    limite_fleche_2_eff: float | None = None,
) -> pd.DataFrame:
    """Construit le DataFrame de l'abaque complet sans l'écrire.

    Une ligne par couple (matériau × longueur). Contient tous les taux ELU et ELS,
    les combinaisons déterminantes, et les valeurs intermédiaires physiques (MPa / mm).

    Parameters
    ----------
    longueurs_m:
        Vecteur de portées ``(n_L,)``.
    taux_elu:
        Résultats ELU ``{id_verif: (n_L, n_M)}``.
    taux_els:
        Résultats ELS ``{id_verif: (n_L, n_M)}``.
    materiaux:
        Liste des configurations matériau ``(n_M,)``.
    config:
        Configuration de calcul.
    combo_elu:
        Combinaisons ELU déterminantes ``{id_verif: (n_L, n_M)}``.
        Colonne ``elu_<verif>_combo`` si fourni.
    combo_els:
        Combinaisons ELS déterminantes ``{id_verif: (n_L, n_M)}``.
        Colonne ``els_<verif>_combo`` si fourni.
    valeur_elu:
        Valeurs intermédiaires ELU ``{id_verif: (n_L, n_M)}`` (MPa ou —).
        Colonne ``elu_<verif>_val`` si fourni. Exclues de ``taux_global``.
    valeur_els:
        Valeurs intermédiaires ELS ``{id_verif: (n_L, n_M)}`` (mm).
        Colonne ``els_<verif>_val`` si fourni. Exclues de ``taux_global``.

    Returns
    -------
    pd.DataFrame
        DataFrame prêt pour concaténation ou export.
    """
    n_L: int = len(longueurs_m)
    n_M: int = len(materiaux)
    n: int = n_L * n_M

    # Ordre des lignes : matériau (axe lent) puis longueur (axe rapide).
    def par_mat(valeurs: list) -> np.ndarray:
        """Une valeur par matériau répétée sur toutes les longueurs."""
        return np.repeat(np.asarray(valeurs, dtype=object), n_L)

    def aplatir(arr: np.ndarray) -> np.ndarray:
        """``(n_L, n_M)`` → vecteur ``(n,)`` dans l'ordre matériau puis longueur."""
        return np.asarray(arr).T.ravel()

    cols: dict[str, object] = {
        "id_config_calcul": config.id_config_calcul,
        # ── Composantes de la configuration de calcul ──────────────────────────
        "type_poutre": config.type_poutre,
        "usage": config.usage,
        "pente_deg": config.pente_deg,
        "entraxe_m": config.entraxe_m,
        "classe_service": config.classe_service,
        # Charges brutes surfaciques (kN/m²)
        "g_k_kNm2": config.g_k_kNm2,
        "g2_k_kNm2": config.g2_k_kNm2,
        "q_k_kNm2": config.q_k_kNm2,
        "categorie_q": config.categorie_q,
        "s_k_kNm2": config.s_k_kNm2,
        "w_k_kNm2": config.w_k_kNm2,
        "type_toiture_vent": config.type_toiture_vent,
        # Options de vérification
        "double_flexion": config.double_flexion,
        "fleches_double": config.fleches_double,
        "contre_fleche_mm": config.contre_fleche_mm,
        "second_oeuvre": config.second_oeuvre,
        "entraxe_antideversement_mm": config.entraxe_antideversement_mm,
        "longueur_appui_mm": config.longueur_appui_mm,
        # Longueur à ajouter à la portée pour qu'un article soit jugé assez long (2 appuis par défaut)
        "marge_longueur_article_m": (
            config.marge_longueur_article_mm
            if config.marge_longueur_article_mm is not None
            else 2.0 * (config.longueur_appui_mm[0] if isinstance(config.longueur_appui_mm, list) else config.longueur_appui_mm)
        ) / 1000.0,
        "limite_fleche_inst": limite_fleche_inst_eff,
        "limite_fleche_fin_brut": limite_fleche_fin_brut_eff,
        "limite_fleche_fin": limite_fleche_fin_eff,
        "limite_fleche_2": limite_fleche_2_eff,
        # ── Article ────────────────────────────────────────────────────────────
        "id_produit": par_mat([m.id_produit for m in materiaux]),
        "libelle": par_mat([m.libelle for m in materiaux]),
        "essence": par_mat([m.essence for m in materiaux]),
        "id_config_materiau": par_mat([m.id_config_materiau for m in materiaux]),
        "classe_resistance": par_mat([m.classe_resistance for m in materiaux]),
        "classe_estimee": np.repeat(np.array([m.classe_estimee for m in materiaux], dtype=bool), n_L),
        "b_mm": np.repeat(np.array([np.nan if m.b_mm is None else m.b_mm for m in materiaux], dtype=float), n_L),
        "h_mm": np.repeat(np.array([np.nan if m.h_mm is None else m.h_mm for m in materiaux], dtype=float), n_L),
        "longueur_m": np.tile(np.round(np.asarray(longueurs_m, dtype=float), 3), n_M),
    }

    # Vérifications adimensionnelles (k_crit, k_c_y, k_c_z)
    _ELU_ADIM: frozenset[str] = frozenset({"k_crit", "k_c_y", "k_c_z"})

    # Taux ELU + combis + valeurs intermédiaires
    for id_v, taux in taux_elu.items():
        cols[f"elu_{id_v}"] = np.round(aplatir(taux).astype(float), 4)
        if combo_elu is not None:
            cols[f"elu_{id_v}_combi"] = aplatir(combo_elu[id_v]).astype(str)
        if valeur_elu is not None and id_v in valeur_elu:
            unite = "adim" if id_v in _ELU_ADIM else "MPa"
            cols[f"elu_{id_v}_val_{unite}"] = np.round(aplatir(valeur_elu[id_v]).astype(float), 4)

    # Taux ELS + combis + valeurs intermédiaires
    for id_v, taux in taux_els.items():
        cols[f"els_{id_v}"] = np.round(aplatir(taux).astype(float), 4)
        if combo_els is not None and id_v in combo_els:
            cols[f"els_{id_v}_combi"] = aplatir(combo_els[id_v]).astype(str)
        if valeur_els is not None and id_v in valeur_els:
            cols[f"els_{id_v}_val_mm"] = np.round(aplatir(valeur_els[id_v]).astype(float), 4)

    # taux_global = max des taux uniquement (exclut les colonnes _val)
    tous: dict[str, np.ndarray] = {**taux_elu, **taux_els}
    tous_ids: list[str] = list(tous.keys())
    pile: np.ndarray = np.stack([aplatir(t).astype(float) for t in tous.values()])  # (n_verif, n)
    idx_max: np.ndarray = np.argmax(pile, axis=0)
    taux_max: np.ndarray = pile[idx_max, np.arange(n)]
    cols["taux_global"] = np.round(taux_max, 4)
    cols["verifie"] = taux_max <= 1.0
    cols["verifie_raison"] = np.asarray(tous_ids, dtype=object)[idx_max]

    # Indice du matériau dans la liste fournie (clé de jointure vers les articles, retirée en sortie)
    cols["_idx_mat"] = np.repeat(np.arange(n_M), n_L)

    return pd.DataFrame(cols, index=pd.RangeIndex(n))


def renommer_cols_elu_els(df: pd.DataFrame) -> pd.DataFrame:
    """Renomme les colonnes ``elu_*``/``els_*`` → ``*_[elu]``/``*_[els]`` pour l'export CSV.

    Exemple : ``elu_FlexionAxeFort_val_MPa`` → ``FlexionAxeFort_val_MPa_[elu]``.
    Les colonnes sans préfixe ``elu_``/``els_`` ne sont pas modifiées.
    """
    renaming: dict[str, str] = {}
    for col in df.columns:
        if col.startswith("elu_"):
            renaming[col] = col[4:] + "_[elu]"
        elif col.startswith("els_"):
            renaming[col] = col[4:] + "_[els]"
    return df.rename(columns=renaming) if renaming else df


def calculer_indice_de_classement(
    df: pd.DataFrame,
    config: dict,
) -> pd.Series:
    """Indice de classement composite [0 ; 1] — faible = article le plus économique/adapté.

    Combine trois critères normalisés (min-max) puis pondérés :

    - **section la plus fine** : ``b_mm × h_mm`` minimal
    - **longueur la plus proche** : ``longueur_max_article_m − longueur_m`` minimal
    - **classe de résistance la plus faible** : rang dans ``ordre_classes_resistance``

    Parameters
    ----------
    df:
        DataFrame complet (``abaque_complet_global``).
    config:
        Dict issu du bloc ``[indice_de_classement]`` du TOML de sortie.

    Returns
    -------
    pd.Series
        Indice arrondi à 4 décimales, indexé comme ``df``.
    """
    poids_section  = float(config.get("poids_section",  1.0))
    poids_longueur = float(config.get("poids_longueur", 1.0))
    poids_classe   = float(config.get("poids_classe",   1.0))
    ordre_classes: list[str] = list(config.get("ordre_classes_resistance", []))

    composantes: list[tuple[pd.Series, float]] = []

    # ── 1. Section finesse (b × h) ────────────────────────────────────────────
    if poids_section > 0 and {"b_mm", "h_mm"}.issubset(df.columns):
        aire = df["b_mm"].astype(float) * df["h_mm"].astype(float)
        composantes.append((aire, poids_section))

    # ── 2. Proximité longueur article ─────────────────────────────────────────
    if (
        poids_longueur > 0
        and "longueur_max_article_m" in df.columns
        and "longueur_m" in df.columns
    ):
        delta = (
            df["longueur_max_article_m"].astype(float) - df["longueur_m"].astype(float)
        ).clip(lower=0.0)
        # Articles sans longueur commerciale connue → pire valeur (maximum observé)
        val_max = delta.max() if delta.notna().any() else 0.0
        delta = delta.fillna(val_max)
        composantes.append((delta, poids_longueur))

    # ── 3. Rang de la classe de résistance ────────────────────────────────────
    if poids_classe > 0 and "classe_resistance" in df.columns and ordre_classes:
        rang_map = {cls: float(i) for i, cls in enumerate(ordre_classes)}
        rang_defaut = float(len(ordre_classes))  # classes inconnues → pire rang
        rang = df["classe_resistance"].map(rang_map).fillna(rang_defaut)
        composantes.append((rang, poids_classe))

    if not composantes:
        return pd.Series(0.0, index=df.index, dtype=float)

    poids_total = sum(p for _, p in composantes)
    indice = pd.Series(0.0, index=df.index, dtype=float)

    for serie, poids in composantes:
        mn, mx = serie.min(), serie.max()
        if mx > mn:
            normalise = (serie - mn) / (mx - mn)
        else:
            normalise = pd.Series(0.0, index=df.index, dtype=float)
        indice += (poids / poids_total) * normalise

    return indice.round(4)


def exporter_abaque_complet(
    df: pd.DataFrame,
    chemin_sortie: Path,
) -> None:
    """Écrit le DataFrame de l'abaque complet en CSV.

    Parameters
    ----------
    df:
        DataFrame issu de ``construire_df_complet`` (une ou plusieurs configs).
    chemin_sortie:
        Chemin du fichier CSV de sortie (écrasé à chaque appel).
    """
    chemin_sortie.parent.mkdir(parents=True, exist_ok=True)
    renommer_cols_elu_els(df).to_csv(chemin_sortie, sep=";", index=False, encoding="utf-8-sig")
