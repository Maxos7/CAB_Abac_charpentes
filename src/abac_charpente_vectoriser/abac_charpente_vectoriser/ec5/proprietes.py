"""
ec5.proprietes
==============
Calcul vectorisé des propriétés de calcul EC5 sur l'espace combinaison-matériau.

Toutes les tables normatives (kmod, kdef, gamma_M) sont lues depuis ``donnees/*.csv``.
Les résultats sont des tableaux numpy de forme ``(n_C, n_M)`` ou ``(n_M,)``
compatibles avec le broadcast tenseur ``(n_L, n_C, n_M)``.

Référence : EN 1995-1-1 §2.4.
"""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

import numpy as np
import pandas as pd

from ..modeles.combinaison import CombinaisonEC0Vect
from ..modeles.config_materiau import ConfigMatériauVect
from ..modeles.type_section import TypeSection


@lru_cache(maxsize=1)
def _charger_kmod() -> pd.DataFrame:
    """Charge la table k_mod depuis le CSV normatif (EC5 Table 3.1)."""
    chemin: str = str(files("abac_charpente_vectoriser.donnees").joinpath("kmod.csv"))
    return pd.read_csv(chemin, sep=";", comment="#")


@lru_cache(maxsize=1)
def _charger_kdef() -> pd.DataFrame:
    """Charge la table k_def depuis le CSV normatif (EC5 Table 3.2)."""
    chemin: str = str(files("abac_charpente_vectoriser.donnees").joinpath("kdef.csv"))
    return pd.read_csv(chemin, sep=";", comment="#")


@lru_cache(maxsize=1)
def _charger_gamma_m() -> pd.DataFrame:
    """Charge la table γ_M depuis le CSV normatif (AN France)."""
    chemin: str = str(
        files("abac_charpente_vectoriser.donnees").joinpath("gamma_m.csv")
    )
    return pd.read_csv(chemin, sep=";", comment="#")


@lru_cache(maxsize=1)
def _charger_params_ec5() -> dict[str, float]:
    """Charge les paramètres EC5 (k_cr, k_m, seuils k_crit) depuis le CSV normatif."""
    chemin: str = str(
        files("abac_charpente_vectoriser.donnees").joinpath("params_ec5.csv")
    )
    df: pd.DataFrame = pd.read_csv(chemin, sep=";", comment="#")
    return dict(zip(df["parametre"], df["valeur"].astype(float)))


def rapport_rho_moyen_sur_k(materiaux: list[ConfigMatériauVect]) -> np.ndarray:
    """Rapport ρ_mean / ρ_k par matériau ``(n_M,)`` (params_ec5.csv, par famille)."""
    params: dict[str, float] = _charger_params_ec5()
    return np.array(
        [
            params["rapport_rho_moyen_lamelle"]
            if m.famille == "bois_lamelle_colle"
            else params["rapport_rho_moyen_massif"]
            for m in materiaux
        ],
        dtype=float,
    )


def calculer_kmod_CM(
    combinaisons: list[CombinaisonEC0Vect],
    materiaux: list[ConfigMatériauVect],
    classe_service: int,
) -> np.ndarray:
    """Calcule la matrice k_mod de forme ``(n_C, n_M)`` — EC5 §2.4.3, Table 3.1.

    Parameters
    ----------
    combinaisons:
        Liste des combinaisons EC0 (axe n_C).
    materiaux:
        Liste des configurations matériau (axe n_M).
    classe_service:
        Classe de service (1, 2 ou 3).

    Returns
    -------
    np.ndarray
        Tableau ``(n_C, n_M)`` des facteurs k_mod.
    """
    df_kmod: pd.DataFrame = _charger_kmod()
    n_C: int = len(combinaisons)
    n_M: int = len(materiaux)
    k_mod_CM: np.ndarray = np.empty((n_C, n_M), dtype=float)

    for j, mat in enumerate(materiaux):
        famille: str = mat.famille
        for i, comb in enumerate(combinaisons):
            masque: pd.Series = (
                (df_kmod["famille"] == famille)
                & (df_kmod["classe_service"] == classe_service)
                & (df_kmod["duree_charge"] == comb.duree_charge)
            )
            lignes: pd.DataFrame = df_kmod[masque]
            if lignes.empty:
                raise ValueError(
                    f"k_mod non trouvé : famille={famille}, "
                    f"classe_service={classe_service}, "
                    f"duree_charge={comb.duree_charge}"
                )
            k_mod_CM[i, j] = float(lignes["k_mod"].iloc[0])

    return k_mod_CM


def calculer_kdef_arr(
    materiaux: list[ConfigMatériauVect],
    classe_service: int,
) -> np.ndarray:
    """Calcule le vecteur k_def de forme ``(n_M,)`` — EC5 Table 3.2.

    Parameters
    ----------
    materiaux:
        Liste des configurations matériau (axe n_M).
    classe_service:
        Classe de service (1, 2 ou 3).

    Returns
    -------
    np.ndarray
        Vecteur ``(n_M,)`` des facteurs k_def.
    """
    df_kdef: pd.DataFrame = _charger_kdef()
    n_M: int = len(materiaux)
    k_def_arr: np.ndarray = np.empty(n_M, dtype=float)

    for j, mat in enumerate(materiaux):
        masque: pd.Series = (df_kdef["famille"] == mat.famille) & (
            df_kdef["classe_service"] == classe_service
        )
        lignes: pd.DataFrame = df_kdef[masque]
        if lignes.empty:
            raise ValueError(
                f"k_def non trouvé : famille={mat.famille}, classe_service={classe_service}"
            )
        k_def_arr[j] = float(lignes["k_def"].iloc[0])

    return k_def_arr


def calculer_gamma_m_arr(materiaux: list[ConfigMatériauVect]) -> np.ndarray:
    """Calcule le vecteur γ_M de forme ``(n_M,)`` — AN France.

    Parameters
    ----------
    materiaux:
        Liste des configurations matériau (axe n_M).

    Returns
    -------
    np.ndarray
        Vecteur ``(n_M,)`` des coefficients partiels γ_M.
    """
    df_gm: pd.DataFrame = _charger_gamma_m()
    table: dict[str, float] = dict(
        zip(df_gm["famille"], df_gm["gamma_M"].astype(float))
    )
    return np.array([table[mat.famille] for mat in materiaux], dtype=float)


def calculer_resistances_CM(
    combinaisons: list[CombinaisonEC0Vect],
    materiaux: list[ConfigMatériauVect],
    classe_service: int,
) -> dict[str, np.ndarray]:
    """Calcule les résistances de calcul pour toutes les combinaisons et matériaux.

    Formule EC5 §2.4.3 : ``f_d = k_mod × f_k / γ_M``

    Parameters
    ----------
    combinaisons:
        Liste des combinaisons EC0 (axe n_C).
    materiaux:
        Liste des configurations matériau (axe n_M).
    classe_service:
        Classe de service (1, 2 ou 3).

    Returns
    -------
    dict[str, np.ndarray]
        Dictionnaire de tableaux ``(n_C, n_M)`` :
        - ``"f_m_d_CM"``    : résistance en flexion
        - ``"f_v_d_CM"``    : résistance en cisaillement
        - ``"f_c90_d_CM"``  : résistance en compression ⊥ au fil
        - ``"f_t0_d_CM"``   : résistance en traction // au fil
        - ``"f_c0_d_CM"``   : résistance en compression // au fil
    """
    k_mod_CM: np.ndarray = calculer_kmod_CM(combinaisons, materiaux, classe_service)
    gamma_m_arr: np.ndarray = calculer_gamma_m_arr(materiaux)

    f_m_k: np.ndarray = np.array([m.f_m_k_MPa for m in materiaux], dtype=float)
    f_v_k: np.ndarray = np.array([m.f_v_k_MPa for m in materiaux], dtype=float)
    f_c90_k: np.ndarray = np.array([m.f_c90_k_MPa for m in materiaux], dtype=float)
    f_t0_k: np.ndarray = np.array([m.f_t0_k_MPa for m in materiaux], dtype=float)
    f_c0_k: np.ndarray = np.array([m.f_c0_k_MPa for m in materiaux], dtype=float)

    facteur_CM: np.ndarray = k_mod_CM / gamma_m_arr[np.newaxis, :]

    f_t90_k: np.ndarray = np.array([m.f_t90_k_MPa for m in materiaux], dtype=float)

    return {
        "f_m_d_CM": facteur_CM * f_m_k,
        "f_v_d_CM": facteur_CM * f_v_k,
        "f_c90_d_CM": facteur_CM * f_c90_k,
        "f_t0_d_CM": facteur_CM * f_t0_k,
        "f_c0_d_CM": facteur_CM * f_c0_k,
        "f_t90_d_CM": facteur_CM * f_t90_k,
    }


def calculer_k_crit_LM(
    longueurs_m: np.ndarray,
    materiaux: list[ConfigMatériauVect],
    longueur_deversement_m: np.ndarray,
    charge_rive_comprimee: bool = False,
) -> np.ndarray:
    """Calcule le facteur de déversement k_crit de forme ``(n_L, n_M)`` — EC5 §6.3.3.

    k_crit prend en compte le flambement latéral (déversement) des poutres fléchies.
    Le calcul est vectorisé sur les longueurs et les matériaux.

    Parameters
    ----------
    longueurs_m:
        Vecteur de longueurs en mètres ``(n_L,)``.
    materiaux:
        Liste des configurations matériau ``(n_M,)``.
    longueur_deversement_m:
        Longueur entre appuis latéraux ``(n_L,)`` (peut différer de la portée).
    charge_rive_comprimee:
        True → l_ef = 0,9·l + 2·h (EC5 Tab. 6.1, charge répartie sur la rive comprimée) ;
        False → l_ef = l.

    Returns
    -------
    np.ndarray
        Tableau ``(n_L, n_M)`` des facteurs k_crit.
    """
    params: dict[str, float] = _charger_params_ec5()
    lam_0: float = params["lambda_rel_m_0"]
    lam_1: float = params["lambda_rel_m_1"]

    E_0_05: np.ndarray = np.array([m.E_0_05_MPa for m in materiaux], dtype=float)
    f_m_k: np.ndarray = np.array([m.f_m_k_MPa for m in materiaux], dtype=float)
    b: np.ndarray = np.array(
        [m.b_mm if m.b_mm is not None else 0.0 for m in materiaux], dtype=float
    )
    h: np.ndarray = np.array(
        [m.h_mm if m.h_mm is not None else 0.0 for m in materiaux], dtype=float
    )

    # G_0_05 ≈ E_0_05 / 16 (approximation EN 338 §3.3)
    # σ_m_crit [MPa] — formule EC5 §6.3.3(3) pour section rectangulaire :
    # σ_m_crit = 0.78 × b² × E_0_05 / (h × l_ef)
    l_ef_mm: np.ndarray = longueur_deversement_m[:, np.newaxis] * 1000.0  # (n_L, 1) [mm]
    if charge_rive_comprimee:
        l_ef_mm = 0.9 * l_ef_mm + 2.0 * h[np.newaxis, :]  # (n_L, n_M)

    sigma_m_crit: np.ndarray = (
        0.78
        * b[np.newaxis, :] ** 2
        * E_0_05[np.newaxis, :]
        / (h[np.newaxis, :] * l_ef_mm)
    )  # (n_L, n_M) [MPa]

    lambda_rel_m: np.ndarray = np.sqrt(
        f_m_k[np.newaxis, :] / sigma_m_crit
    )  # (n_L, n_M)

    k_crit: np.ndarray = np.where(
        lambda_rel_m <= lam_0,
        1.0,
        np.where(
            lambda_rel_m <= lam_1,
            1.56 - 0.75 * lambda_rel_m,
            1.0 / lambda_rel_m**2,
        ),
    )
    k_crit = k_crit.clip(0.0, 1.0)

    # Sections rondes : pas de déversement (section doublement symétrique)
    # EC5 §6.3.3 ne s'applique qu'aux sections rectangulaires — k_crit = 1.0 pour les rondes
    is_ronde: np.ndarray = np.array(
        [m.type_section == TypeSection.RONDE for m in materiaux], dtype=bool
    )  # (n_M,)
    k_crit = np.where(is_ronde[np.newaxis, :], 1.0, k_crit)

    return k_crit


def calculer_k_c_LM(
    longueurs_m: np.ndarray,
    materiaux: list[ConfigMatériauVect],
) -> tuple[np.ndarray, np.ndarray]:
    """Calcule les facteurs de flambement k_c,y et k_c,z — EC5 §6.3.2.

    Pour un élément bi-appuyé, la longueur de flambement vaut la portée (L_0 = L).

    Parameters
    ----------
    longueurs_m:
        Vecteur de portées en mètres ``(n_L,)``.
    materiaux:
        Liste des configurations matériau ``(n_M,)``.

    Returns
    -------
    tuple[np.ndarray, np.ndarray]
        ``(k_c_y_LM, k_c_z_LM)`` — tableaux ``(n_L, n_M)``, valeurs dans ]0, 1].
    """
    params: dict[str, float] = _charger_params_ec5()
    beta_c_massif: float = params.get("beta_c_massif", 0.20)
    beta_c_lamelle: float = params.get("beta_c_lamelle", 0.10)

    E_0_05: np.ndarray = np.array(
        [m.E_0_05_MPa for m in materiaux], dtype=float
    )  # (n_M,)
    f_c0_k: np.ndarray = np.array(
        [m.f_c0_k_MPa for m in materiaux], dtype=float
    )  # (n_M,)
    I_y: np.ndarray = np.array([m.I_y_cm4 for m in materiaux], dtype=float)  # (n_M,)
    I_z: np.ndarray = np.array([m.I_z_cm4 for m in materiaux], dtype=float)  # (n_M,)
    A: np.ndarray = np.array([m.A_cm2 for m in materiaux], dtype=float)  # (n_M,)

    beta_c: np.ndarray = np.array(
        [
            beta_c_lamelle if m.famille == "bois_lamelle_colle" else beta_c_massif
            for m in materiaux
        ],
        dtype=float,
    )  # (n_M,)

    # Rayons de giration [cm]
    i_y: np.ndarray = np.sqrt(I_y / A)  # (n_M,)
    i_z: np.ndarray = np.sqrt(I_z / A)  # (n_M,)

    # Longueur de flambement [cm] — bi-appui simple : L_0 = L
    L0_cm: np.ndarray = longueurs_m[:, np.newaxis] * 100.0  # (n_L, 1)

    # Élancements géométriques
    lambda_y: np.ndarray = L0_cm / i_y[np.newaxis, :]  # (n_L, n_M)
    lambda_z: np.ndarray = L0_cm / i_z[np.newaxis, :]  # (n_L, n_M)

    # Élancements relatifs EC5 §6.3.2(1) : λ_rel = (λ/π) × √(f_c0,k / E_0,05)
    ratio: np.ndarray = np.sqrt(f_c0_k / E_0_05)[np.newaxis, :]  # (1, n_M)
    lambda_rel_y: np.ndarray = lambda_y / np.pi * ratio  # (n_L, n_M)
    lambda_rel_z: np.ndarray = lambda_z / np.pi * ratio  # (n_L, n_M)

    def _k_c(lam_rel: np.ndarray) -> np.ndarray:
        """k_c = 1 / (k + √(k²−λ²))  avec k = 0.5(1 + β_c(λ−0.3) + λ²)."""
        beta_11M: np.ndarray = beta_c[np.newaxis, :]
        k: np.ndarray = 0.5 * (1.0 + beta_11M * (lam_rel - 0.3) + lam_rel**2)
        denom: np.ndarray = k + np.sqrt(np.maximum(k**2 - lam_rel**2, 0.0))
        # Si λ_rel ≤ 0.3 → pas d'effet de flambement (EC5 §6.3.2 condition)
        return np.where(lam_rel <= 0.3, 1.0, (1.0 / denom).clip(0.0, 1.0))

    return _k_c(lambda_rel_y), _k_c(lambda_rel_z)
