"""
protocoles.type_poutre
======================
Interface des types de poutres. Aucun ``if`` sur le type dans les vérifications : tout le comportement
propre à un type (décomposition des charges, déversement, effort normal…) est surchargé dans sa sous-classe.
Pour ajouter un type : sous-classe de ``TypePoutreVect`` enregistrée dans ``types_poutre.TYPES_POUTRE``.

Les tableaux ont les axes ``(n_L, n_C, n_M)`` = longueurs, combinaisons EC0, matériaux.
"""

from __future__ import annotations

import math
from abc import ABC

import numpy as np

from ..modeles.config_calcul import ConfigCalculVect
from ..modeles.config_materiau import ConfigMatériauVect
from ..outils import scalaire


class TypePoutreVect(ABC):
    """Type de poutre pour le pipeline tensoriel ; ``config`` est scalaire (après produit cartésien).

    Par défaut : poutre horizontale, toute la charge sur l'axe fort y, pas d'effort normal.
    """

    _DOUBLE_FLEXION: bool | None = None  # imposé par la classe ; None → ``config.double_flexion``

    def __init__(self, config: ConfigCalculVect) -> None:
        self._config = config

    @property
    def config(self) -> ConfigCalculVect:
        return self._config

    @property
    def double_flexion_active(self) -> bool:
        if self._DOUBLE_FLEXION is not None:
            return self._DOUBLE_FLEXION
        return self._config.double_flexion

    def decomposer_charges(self, q_d_kNm: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Charge verticale pondérée → ``(q_y, q_z)`` selon les axes de la section. Les pannes surchargent."""
        return q_d_kNm, np.zeros_like(q_d_kNm)

    def decomposer_vent(self, w_n_kNm: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
        """Vent (⊥ au rampant, signé) → ``(w_y, w_z)``. Par défaut : section ⊥ au rampant, tout sur y."""
        return w_n_kNm, np.zeros_like(w_n_kNm)

    def longueur_deversement_m(self, longueurs_m: np.ndarray) -> np.ndarray:
        """Longueur de déversement (EC5 §6.3.3) : la portée, ou — avec ``entraxe_antideversement_mm`` —
        l'entraxe des contreventements (la moitié de la portée si elle n'en contient qu'un)."""
        e_mm: float = self._config.entraxe_antideversement_mm
        if e_mm <= 0.0:
            return longueurs_m.copy()
        e_m: float = e_mm / 1000.0
        return np.where(longueurs_m <= 2.0 * e_m, longueurs_m / 2.0, e_m)

    def longueur_projetee_m(self, longueurs_m: np.ndarray) -> np.ndarray | None:
        """Portée horizontale projetée, ou None si la portée de calcul est déjà horizontale (chevron seulement)."""
        return None

    @property
    def pente_rad(self) -> float | None:
        """Pente du rampant en radians ; None pour une pièce horizontale."""
        return None

    @property
    def inclinaison_axe_y_rad(self) -> float:
        """Angle de l'axe fort y avec la verticale (α si la section est ⊥ au rampant, sinon 0)."""
        return 0.0

    @property
    def fil_selon_rampant(self) -> bool:
        """True pour le chevron : la réaction d'appui verticale fait l'angle ``90° − α`` avec le fil
        (compression oblique, EC5 §6.2.2). Faux pour une panne, dont le fil est horizontal."""
        return False

    def effort_normal_kN(self, q_vert_kNm: np.ndarray, longueurs_m: np.ndarray) -> np.ndarray | None:
        """Effort normal ``N_d`` en kN (< 0 compression), ou None. ``q_vert_kNm`` : charge verticale
        pondérée, hors vent (le vent est ⊥ au rampant : pas d'axial)."""
        return None

    def poids_propre_kNm(self, materiaux: list[ConfigMatériauVect]) -> np.ndarray:
        """Poids propre ``ρ · g · A`` en kN/m par matériau, par mètre de portée (rampant compris).

        ρ = ρ_mean (EN 338 / EN 14080 : rapport × ρ_k) par défaut, ρ_k avec ``poids_propre_masse_volumique``.
        """
        rho: np.ndarray = np.array([m.rho_k_kgm3 for m in materiaux], dtype=float)
        if self._config.poids_propre_masse_volumique == "moyenne":
            from ..ec5.proprietes import rapport_rho_moyen_sur_k

            rho = rho * rapport_rho_moyen_sur_k(materiaux)
        A_m2: np.ndarray = np.array([m.A_cm2 * 1e-4 for m in materiaux], dtype=float)
        return rho * 9.81e-3 * A_m2  # kN/m


class TypePoutreInclineeVect(TypePoutreVect):
    """Poutre sur rampant (chevron, pannes) : porte l'angle de pente issu de ``config.pente_deg``."""

    def __init__(self, config: ConfigCalculVect) -> None:
        super().__init__(config)
        self._pente_rad: float = math.radians(scalaire(config.pente_deg))

    @property
    def pente_rad(self) -> float | None:
        return self._pente_rad

    @property
    def inclinaison_axe_y_rad(self) -> float:
        return self._pente_rad


class PoutreHorizontaleVect(TypePoutreVect):
    """Poutre horizontale (solive, sommier) : jamais de double flexion."""

    _DOUBLE_FLEXION = False
