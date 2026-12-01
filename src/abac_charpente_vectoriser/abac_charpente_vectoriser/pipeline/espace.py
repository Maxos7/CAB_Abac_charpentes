"""
pipeline.espace
===============
``EspaceCombinaisonTenseur`` : tout ce que consomment les vérifications ELU (``p3_elu``) et ELS (``p4_els``),
construit par ``p2_combinaison``. Les vérifications ne connaissent pas le type de poutre.

Axes des tableaux : 0 = longueurs ``n_L``, 1 = combinaisons EC0 ``n_C``, 2 = matériaux ``n_M``.
Les tableaux ``(n_C, n_M)`` ou ``(n_M,)`` sont broadcastés contre l'axe longueur.
Unités : kN, m, kN·m, MPa, cm (suffixes dans les noms).
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from ..modeles.combinaison import CombinaisonEC0Vect
from ..modeles.config_calcul import ConfigCalculVect
from ..modeles.config_materiau import ConfigMatériauVect


@dataclass
class EspaceCombinaisonTenseur:
    """Sollicitations ``(n_L, n_C, n_M)``, résistances de calcul ``(n_C, n_M)`` et propriétés de section ``(n_M,)``."""

    # Méta-données
    longueurs_m: np.ndarray
    combinaisons: list[CombinaisonEC0Vect]
    materiaux: list[ConfigMatériauVect]
    config: ConfigCalculVect

    # Sollicitations de calcul (n_L, n_C, n_M)
    M_d_kNm: np.ndarray
    V_d_kN: np.ndarray
    q_d_kNm: np.ndarray
    M_y_kNm: np.ndarray | None
    M_z_kNm: np.ndarray | None
    N_d_kN: np.ndarray | None

    # Charges pour fluage ELS
    q_G_kNm: np.ndarray  # (n_L, n_C, n_M) — charge permanente G quasi-permanente
    q_G2_kNm: float  # scalaire — charge G2 non amplifiée (pour k_def)

    # Géométrie inclinée
    longueur_projetee_m: np.ndarray | None
    pente_rad: float | None

    # Propriétés EC5 (n_C, n_M)
    k_mod_CM: np.ndarray
    f_m_d_CM: np.ndarray
    f_v_d_CM: np.ndarray
    f_c90_d_CM: np.ndarray
    f_t0_d_CM: np.ndarray
    f_c0_d_CM: np.ndarray
    f_t90_d_CM: np.ndarray

    # Propriétés EC5 (n_M,)
    k_def_arr: np.ndarray
    k_crit_LM: np.ndarray  # (n_L, n_M)
    k_c_y_LM: np.ndarray  # (n_L, n_M) — facteur de flambement axe fort (EC5 §6.3.2)
    k_c_z_LM: np.ndarray  # (n_L, n_M) — facteur de flambement axe faible (EC5 §6.3.2)
    A_eff_cis_cm2_arr: np.ndarray
    W_y_cm3_arr: np.ndarray
    W_z_cm3_arr: np.ndarray
    I_y_cm4_arr: np.ndarray
    I_z_cm4_arr: np.ndarray
    E_mean_MPa_arr: np.ndarray

    # Limites ELS
    limite_fleche_inst: float | None  # None = Winst,Q désactivée (ex. Chevron)
    limite_fleche_fin_brut: float  # Wfin brut (avant contre-flèche) — toujours actif
    limite_fleche_fin: float  # Wnet,fin (après contre-flèche)
    limite_fleche_2: float | None  # None = W2 désactivée

    # Paramètres vérification appui
    longueur_appui_mm: float
    k_c90: float

    # Paramètres ELS flèche avancés
    fleches_double: bool  # config.fleches_double OR config.double_flexion
    contre_fleche_mm: float  # pré-cambrure à soustraire de w_fin et w_2 [mm]

    # Masque ELS — (n_C,) bool — True pour les combinaisons ELS (γ=1.0), False pour ELU
    # Utilisé dans els_fleche.py pour ne calculer q_Q que sur les combinaisons ELS caractéristiques.
    els_mask: np.ndarray

    # Projection d'une charge verticale unitaire sur les axes de la section
    # (y, z) = type_poutre.decomposer_charges(1) ; angle de l'axe y avec la verticale.
    facteur_y: float = 1.0
    facteur_z: float = 0.0
    inclinaison_axe_y_rad: float = 0.0

    # Le fil suit le rampant (chevron) : compression oblique à l'appui (EC5 §6.2.2) applicable
    compression_oblique: bool = False
