"""
verifications.ec5.elu_compression_oblique
==========================================
Vérification ELU de compression oblique (formule de Hankinson) — EC5 §6.2.2.

La résistance à la compression sous un angle θ par rapport au fil est donnée
par la formule de Hankinson (EC5 6.16) :

    f_c,θ,d = f_c,0,d / ( f_c,0,d / (k_c,90 × f_c,90,d) × sin²θ + cos²θ )

Cas d'application typique : pied de chevron ou d'arbalétrier posé sur une
sablière ou une panne faîtière. Le fil suit le rampant (pente α par rapport à l'horizontale)
et la réaction d'appui est verticale : l'angle θ entre la force et le fil vaut donc
**θ = 90° − α** (θ = 90° à pente nulle : compression perpendiculaire, f_c,90 ; θ → 0 quand
la pente tend vers la verticale : compression parallèle, f_c,0).

Active uniquement si pente_rad est défini et non nul (élément incliné).
La contrainte de compression oblique est calculée depuis la réaction d'appui V_d,
identiquement à la vérification ``Appui`` (EC5 §6.1.5), mais la résistance
admissible est la résistance Hankinson plutôt que f_c,90,d seule.
"""

from __future__ import annotations

import math

import numpy as np

from ...protocoles.verification import ResultatVerification, VerificationELU


class CompressionOblique(VerificationELU):
    """Compression oblique à l'appui — formule de Hankinson — EC5 §6.2.2.

    σ_c,θ,d = V_d / A_appui ≤ f_c,θ,d, avec θ = 90° − α (sin²θ = cos²α, cos²θ = sin²α)

    Active uniquement si le fil suit le rampant (``espace.compression_oblique``, chevron) et si
    pente_rad est défini et non nul (α > 0). Pour une panne, le fil est horizontal : la réaction
    est perpendiculaire au fil et ``Appui`` (§6.1.5) suffit.
    Si α = 0 : θ = 90°, dégénère en compression transversale (vérif. Appui §6.1.5).
    f_c,θ,d ≥ k_c,90 × f_c,90,d pour tout θ : ``Appui`` reste donc au moins aussi sévère ;
    cette vérification ne devient jamais déterminante, elle documente l'angle réel.
    """

    @property
    def id_verification(self) -> str:
        return "sigma_c_alpha"

    @property
    def article_ec5(self) -> str:
        return "EC5 §6.2.2 — Hankinson"

    def calculer(self, espace) -> ResultatVerification:
        """Active uniquement si pente_rad est défini et non nul.

        R_d = V_d [kN]. A_appui = b_mm × longueur_appui_mm [mm²].
        σ_c,α = R_d × 1000 / A_appui [MPa].
        f_c,α,d calculé par la formule de Hankinson.

        Shapes :
            V_d_kN       : (n_L, n_C, n_M)
            f_c0_d_CM    : (n_C, n_M) → (1, n_C, n_M)
            f_c90_d_CM   : (n_C, n_M) → (1, n_C, n_M)
        """
        n_L, n_C, n_M = espace.M_d_kNm.shape
        zeros: np.ndarray = np.zeros((n_L, n_C, n_M))
        false_mask: np.ndarray = np.zeros((n_L, n_C, n_M), dtype=bool)

        if not espace.compression_oblique or espace.pente_rad is None or math.isclose(
            espace.pente_rad, 0.0, abs_tol=1e-6
        ):
            return ResultatVerification(self.id_verification, zeros, false_mask)

        alpha: float = espace.pente_rad
        # θ = 90° − α : angle entre la réaction verticale et le fil (qui suit le rampant)
        sin2: float = math.cos(alpha) ** 2  # sin²θ
        cos2: float = math.sin(alpha) ** 2  # cos²θ

        # Largeur de section [mm] par matériau
        b_arr: np.ndarray = np.array(
            [
                m.b_mm
                if m.b_mm is not None
                else (m.A_cm2 * 100.0 / (m.h_mm if m.h_mm else 100.0))
                for m in espace.materiaux
            ],
            dtype=float,
        )  # (n_M,)

        l_appui_mm: float = espace.longueur_appui_mm
        A_appui_mm2: np.ndarray = b_arr * l_appui_mm  # (n_M,) [mm²]
        A_appui_11M: np.ndarray = A_appui_mm2[np.newaxis, np.newaxis, :]  # (1, 1, n_M)

        # Contrainte de compression oblique à l'appui [MPa]
        sigma_c_alpha: np.ndarray = (
            espace.V_d_kN * 1000.0 / A_appui_11M
        )  # (n_L, n_C, n_M)

        # Résistance Hankinson [MPa]
        f_c0_d: np.ndarray = espace.f_c0_d_CM[np.newaxis, :, :]  # (1, n_C, n_M)
        f_c90_d: np.ndarray = espace.f_c90_d_CM[np.newaxis, :, :]  # (1, n_C, n_M)
        # EC5 (6.16) : k_c,90 est dans la formule de f_c,α,d, pas en facteur de la résistance finale
        f_c_alpha_d: np.ndarray = f_c0_d / (
            (f_c0_d / (espace.k_c90 * f_c90_d)) * sin2 + cos2
        )

        taux: np.ndarray = sigma_c_alpha / f_c_alpha_d
        active: np.ndarray = np.ones((n_L, n_C, n_M), dtype=bool)

        return ResultatVerification(
            self.id_verification, taux, active,
            valeur_intermediaire=sigma_c_alpha, unite_intermediaire="MPa",
        )
