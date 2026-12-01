"""
modeles.config_materiau
=======================
Données matériau + section pour un matériau donné.

Les propriétés de section (A, I, W) peuvent être calculées depuis b/h (section
rectangulaire) ou fournies directement pour les sections non-rectangulaires.
Les unités suivent la convention du package : suffixe _mm, _cm2, _cm4, _MPa, etc.
"""

from __future__ import annotations

from dataclasses import dataclass

from .type_section import TypeSection


@dataclass(frozen=True)
class ConfigMatériauVect:
    """Un article (ou une section) : classe de résistance, section et propriétés mécaniques.

    Les unités figurent dans les noms de champs (``_mm``, ``_cm2``, ``_cm4``, ``_MPa``, ``_kgm3``).
    ``famille`` pilote les tables ``k_mod`` / ``k_def`` / ``γ_M`` : ``bois_massif``, ``bois_lamelle_colle``
    ou ``bois_massif_reconstitue``. ``id_config_materiau`` (« C24_63x175 ») est généré, jamais lu du stock ;
    il n'est pas unique par article (la clé d'un article est ``id_produit``). ``classe_estimee`` vaut True
    si la classe n'est pas écrite sur l'article.
    """

    # ── Champs obligatoires ───────────────────────────────────────────────────
    classe_resistance: str
    famille: str

    # Géométrie brute (None si section personnalisée)
    b_mm: float | None
    h_mm: float | None

    # Propriétés de section calculées — toujours renseignées
    A_cm2: float
    I_y_cm4: float
    I_z_cm4: float
    W_y_cm3: float
    W_z_cm3: float
    A_eff_cisaillement_cm2: float

    # Résistances caractéristiques [MPa]
    f_m_k_MPa: float
    f_v_k_MPa: float
    f_c90_k_MPa: float
    f_t0_k_MPa: float
    f_c0_k_MPa: float
    f_t90_k_MPa: float

    # Rigidité [MPa]
    E_0_mean_MPa: float
    E_0_05_MPa: float

    # Masse volumique [kg/m³]
    rho_k_kgm3: float

    # ── Champs optionnels ─────────────────────────────────────────────────────
    type_section: TypeSection = TypeSection.RECTANGULAIRE

    # id_config_materiau : généré par __post_init__ si non fourni explicitement.
    # Ne jamais l'importer depuis le CSV d'entrée.
    id_config_materiau: str = ""

    # Identifiants SAPEG propagés jusqu'aux CSV de sortie
    id_produit: str = ""
    libelle: str = ""
    essence: str = ""
    # True si la classe de résistance n'est pas écrite sur l'article (estimée par le regen stock)
    classe_estimee: bool = False

    def __post_init__(self) -> None:
        """Génère id_config_materiau si absent, depuis classe + section."""
        if not self.id_config_materiau and self.b_mm is not None and self.h_mm is not None:
            object.__setattr__(
                self,
                "id_config_materiau",
                f"{self.classe_resistance}_{int(self.b_mm)}x{int(self.h_mm)}",
            )
