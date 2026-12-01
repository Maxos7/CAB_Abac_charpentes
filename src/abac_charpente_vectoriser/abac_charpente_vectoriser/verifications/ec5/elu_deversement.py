"""
verifications.ec5.elu_deversement
===================================
Vérification ELU au déversement — EC5 §6.3.3.

Le taux de déversement est directement k_crit (pré-calculé dans l'espace).
Le taux d'utilisation combine flexion et déversement :

    σ_m,d / f_m,d est déjà réduit par k_crit dans FlexionAxeFort.
    Cette vérification reporte k_crit comme indicateur de risque de déversement.

    Taux = σ_m,d / (k_crit × f_m,d)   (identique à FlexionAxeFort)

Note : en EC5, la vérification de déversement est intégrée dans la vérification
de flexion via la réduction k_crit. Cette classe est conservée comme vérification
distincte pour la traçabilité dans l'abaque (colonne dédiée k_crit + taux).
"""

from __future__ import annotations

import numpy as np

from ...protocoles.verification import ResultatVerification, VerificationELU


class Deversement(VerificationELU):
    """Indicateur de déversement — EC5 §6.3.3 (information, pas un critère).

    Le déversement est déjà vérifié dans la flexion (``sigma_m_y`` divise par k_crit·f_m,d).
    Le taux renvoyé ici est donc nul : il ne doit ni faire échouer un cas, ni apparaître comme
    vérification déterminante. La valeur de k_crit reste disponible (colonne ``*_val_adim``).
    """

    @property
    def id_verification(self) -> str:
        return "k_crit"

    @property
    def article_ec5(self) -> str:
        return "EC5 §6.3.3"

    def calculer(self, espace) -> ResultatVerification:
        """Taux nul ; ``valeur_intermediaire`` = k_crit (réduction par déversement).

        Shapes :
            k_crit_LM : (n_L, n_M) → (n_L, 1, n_M) broadcasté sur n_C
        """
        n_L, n_C, n_M = espace.M_d_kNm.shape
        k_crit: np.ndarray = espace.k_crit_LM[:, np.newaxis, :]  # (n_L, 1, n_M)

        # Taux nul : k_crit est une information, la vérification est dans sigma_m_y.
        taux: np.ndarray = np.zeros((n_L, n_C, n_M))
        active: np.ndarray = np.ones((n_L, n_C, n_M), dtype=bool)
        k_crit_LCM: np.ndarray = np.broadcast_to(k_crit, (n_L, n_C, n_M)).copy()

        return ResultatVerification(
            self.id_verification, taux, active,
            valeur_intermediaire=k_crit_LCM, unite_intermediaire="—",
        )
