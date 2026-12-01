"""
sortie.abaque_complet
=====================
Résultats d'une combinaison de paramètres, prêts à être écrits dans la base (``base_duck``).

- ``construire_resultats`` : une ligne par couple (section × longueur) — taux ELU/ELS, combinaisons
  déterminantes, valeurs intermédiaires (MPa / mm), ``taux_global``, ``verifie``, ``verifie_raison``.
- ``ligne_config`` : les paramètres de la combinaison (une seule ligne, table ``configs``).
- ``renommer_cols_elu_els`` : noms de colonnes des CSV de sortie (``<id>_[elu]`` / ``<id>_[els]``).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..modeles.config_calcul import ConfigCalculVect
from ..outils import scalaire

# Paramètres d'une combinaison, dans l'ordre des colonnes de la vue ``abaque`` (table ``configs``)
COLS_CONFIG: tuple[str, ...] = (
    "id_config_calcul", "type_poutre", "usage", "pente_deg", "entraxe_m", "classe_service",
    "g_k_kNm2", "g2_k_kNm2", "q_k_kNm2", "categorie_q", "s_k_kNm2", "w_k_kNm2",
    "type_toiture_vent", "double_flexion", "fleches_double", "contre_fleche_mm", "second_oeuvre",
    "entraxe_antideversement_mm", "longueur_appui_mm", "marge_longueur_article_m", "limite_fleche_inst",
    "limite_fleche_fin_brut", "limite_fleche_fin", "limite_fleche_2",
)

# Vérifications adimensionnelles : valeur intermédiaire en colonne ``_val_adim`` (sinon ``_val_MPa``)
_ELU_ADIM: frozenset[str] = frozenset({"k_crit", "k_c_y", "k_c_z"})


def ligne_config(config: ConfigCalculVect, espace) -> dict:
    """Paramètres de la combinaison (clés = ``COLS_CONFIG``) ; limites de flèche effectivement appliquées.

    La marge de longueur d'article vaut ``marge_longueur_article_mm`` ou, par défaut, 2 appuis
    (``2 × longueur_appui_mm``) : l'article doit couvrir la portée ET les appuis.
    """
    marge_mm = (
        config.marge_longueur_article_mm
        if config.marge_longueur_article_mm is not None
        else 2.0 * scalaire(config.longueur_appui_mm)
    )
    valeurs = {
        **{c: getattr(config, c) for c in COLS_CONFIG if hasattr(config, c)},
        "marge_longueur_article_m": marge_mm / 1000.0,
        "limite_fleche_inst": espace.limite_fleche_inst,
        "limite_fleche_fin_brut": espace.limite_fleche_fin_brut,
        "limite_fleche_fin": espace.limite_fleche_fin,
        "limite_fleche_2": espace.limite_fleche_2,
    }
    return {c: valeurs[c] for c in COLS_CONFIG}


def construire_resultats(
    longueurs_m: np.ndarray,
    ids_section: np.ndarray,
    taux_elu: dict[str, np.ndarray],
    taux_els: dict[str, np.ndarray],
    combo_elu: dict[str, np.ndarray],
    combo_els: dict[str, np.ndarray],
    valeur_elu: dict[str, np.ndarray],
    valeur_els: dict[str, np.ndarray],
) -> pd.DataFrame:
    """DataFrame des résultats d'une combinaison : une ligne par couple (section × longueur).

    Parameters
    ----------
    longueurs_m:
        Vecteur de portées ``(n_L,)``.
    ids_section:
        Identifiant de section de chaque matériau calculé ``(n_M,)``.
    taux_elu, taux_els:
        Taux maximaux ``{id_verif: (n_L, n_M)}``.
    combo_elu, combo_els:
        Combinaison déterminante ``{id_verif: (n_L, n_M)}`` (identifiants EC0).
    valeur_elu, valeur_els:
        Valeurs intermédiaires ``{id_verif: (n_L, n_M)}`` (MPa, adimensionnel ou mm).

    Returns
    -------
    pd.DataFrame
        Ordre des lignes : section (axe lent) puis longueur (axe rapide). Colonnes : ``id_section``,
        ``longueur_m``, taux (``elu_<id>`` / ``els_<id>``) avec leurs ``_combi`` et ``_val_*``,
        ``taux_global``, ``verifie``, ``verifie_raison``.
    """
    n_L: int = len(longueurs_m)
    n_M: int = len(ids_section)
    n: int = n_L * n_M

    def aplatir(arr: np.ndarray) -> np.ndarray:
        """``(n_L, n_M)`` → vecteur ``(n,)`` dans l'ordre section puis longueur."""
        return np.asarray(arr).T.ravel()

    def arrondi(arr: np.ndarray) -> np.ndarray:
        return np.round(aplatir(arr).astype(float), 4)

    cols: dict[str, np.ndarray] = {
        "id_section": np.repeat(np.asarray(ids_section), n_L),
        "longueur_m": np.tile(np.round(np.asarray(longueurs_m, dtype=float), 3), n_M),
    }
    for prefixe, taux, combo, valeur, suffixe in (
        ("elu", taux_elu, combo_elu, valeur_elu, lambda i: "adim" if i in _ELU_ADIM else "MPa"),
        ("els", taux_els, combo_els, valeur_els, lambda i: "mm"),
    ):
        for id_v, t in taux.items():
            cols[f"{prefixe}_{id_v}"] = arrondi(t)
            cols[f"{prefixe}_{id_v}_combi"] = aplatir(combo[id_v]).astype(str)
            if id_v in valeur:
                cols[f"{prefixe}_{id_v}_val_{suffixe(id_v)}"] = arrondi(valeur[id_v])

    # taux_global = max des taux uniquement (exclut les colonnes _val)
    tous: dict[str, np.ndarray] = {**taux_elu, **taux_els}
    pile: np.ndarray = np.stack([aplatir(t).astype(float) for t in tous.values()])  # (n_verif, n)
    idx_max: np.ndarray = np.argmax(pile, axis=0)
    taux_max: np.ndarray = pile[idx_max, np.arange(n)]
    cols["taux_global"] = np.round(taux_max, 4)
    cols["verifie"] = taux_max <= 1.0
    cols["verifie_raison"] = np.asarray(list(tous), dtype=object)[idx_max]
    return pd.DataFrame(cols, index=pd.RangeIndex(n))


def renommer_cols_elu_els(df: pd.DataFrame) -> pd.DataFrame:
    """Renomme les colonnes ``elu_*``/``els_*`` → ``*_[elu]``/``*_[els]`` pour l'export CSV.

    Exemple : ``elu_sigma_m_y_val_MPa`` → ``sigma_m_y_val_MPa_[elu]``.
    Les colonnes sans préfixe ``elu_``/``els_`` ne sont pas modifiées.
    """
    renaming: dict[str, str] = {}
    for col in df.columns:
        if col.startswith("elu_"):
            renaming[col] = col[4:] + "_[elu]"
        elif col.startswith("els_"):
            renaming[col] = col[4:] + "_[els]"
    return df.rename(columns=renaming) if renaming else df
