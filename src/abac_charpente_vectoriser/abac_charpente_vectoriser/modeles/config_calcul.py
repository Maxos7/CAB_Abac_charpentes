"""
modeles.config_calcul
=====================
Configuration d'un cas de calcul (une ligne ``[[config_calcul]]`` du fichier TOML).

Les champs multi-valués (``float | list[float]`` etc.) génèrent un produit cartésien
des configurations géo-matériau. Le moteur développe ce produit en interne — le fichier
TOML reste lisible et compact.

Le fichier TOML est **externe** au package (chemin passé en argument à ``moteur_vect.run``).
Il peut contenir plusieurs sections ``[[config_calcul]]``, chacune indépendante avec ses
propres règles de filtrage matériau.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class RegleFiltre(BaseModel):
    """Règle de filtrage sur un champ de ``ConfigMatériauVect``.

    Le moteur applique un ET logique entre toutes les règles d'une config.

    Parameters
    ----------
    champ:
        Nom de l'attribut de ``ConfigMatériauVect`` à filtrer
        (ex: "classe_resistance", "h_mm", "famille").
    operateur:
        Opérateur de comparaison.
        - ``"=="``  : égalité stricte
        - ``"in"``  : appartenance à une liste de valeurs
        - ``">="``  : supérieur ou égal (champs numériques)
        - ``"<="``  : inférieur ou égal (champs numériques)
        - ``">"``   : strictement supérieur (champs numériques)
        - ``"<"``   : strictement inférieur (champs numériques)
        - ``"!="``  : différent de
    valeur:
        Valeur de référence. Pour ``"in"`` : liste de valeurs acceptées.
    """

    champ: str
    operateur: Literal["==", "in", ">=", "<=", ">", "<", "!="]
    valeur: float | int | str | list[float | int | str]


class ConfigCalculVect(BaseModel):
    """Une section ``[[config_calcul]]`` du TOML. Chaque réglage est décrit dans ``modeles_config.md``.

    Un champ ``float | list[float]`` accepte un scalaire ou une liste : le moteur calcule le produit
    cartésien des champs en liste (une combinaison par valeur).

    Deux conventions peu évidentes :
    - ``g_k_kNm2`` est la charge permanente TOTALE (G1 + G2, hors poids propre) ; ``g2_k_kNm2`` en est
      la part fragile, qui y est incluse. D'où l'exigence ``g_k >= g2_k``.
    - Les limites de flèche (``limite_fleche_*``) doivent être > 0 ; absentes, la table
      ``limites_fleche_ec5.csv`` (selon ``usage``) s'applique.
    """

    id_config_calcul: str
    type_poutre: str
    usage: str

    L_min_m: float | list[float] = Field(default=1.0, ge=0.1)
    L_max_m: float | list[float] = Field(default=8.0, ge=0.1)
    pas_longueur_m: float = Field(default=0.10, gt=0.0)

    pente_deg: float | list[float] = 0.0
    entraxe_m: float | list[float] = 0.60

    classe_service: int | list[int] = 1

    g_k_kNm2: float | list[float] = 0.0
    g2_k_kNm2: float | list[float] = 0.0
    q_k_kNm2: float | list[float] = 0.0
    categorie_q: str = "H"
    s_k_kNm2: float | list[float] = 0.0
    w_k_kNm2: float | list[float] = 0.0
    type_toiture_vent: str = "1_pan"
    c_pe_pression: float | None = None
    c_pe_depression: float | None = None

    # Réglages de simulation (tous exposés dans le TOML)
    altitude_m: float | list[float] = 200.0
    duree_charge_q: (
        Literal["permanent", "long_terme", "moyen_terme", "court_terme", "instantane"] | None
    ) = None
    poids_propre_masse_volumique: Literal["moyenne", "caracteristique"] = "moyenne"
    deversement_charge_rive_comprimee: bool = True

    second_oeuvre: bool = False
    limite_fleche_inst: float | None = Field(default=None, gt=0.0)
    limite_fleche_fin: float | None = Field(default=None, gt=0.0)
    limite_fleche_2: float | None = Field(default=None, gt=0.0)

    longueur_appui_mm: float | list[float] = 50.0
    k_c90: float | list[float] = 1.0
    marge_longueur_article_mm: float | None = Field(default=None, ge=0.0)

    double_flexion: bool = False
    fleches_double: bool = False
    contre_fleche_mm: float = 0.0
    entraxe_antideversement_mm: float = 0.0

    filtres: list[RegleFiltre] = Field(default_factory=list)

    @field_validator("classe_service", mode="before")
    @classmethod
    def _valider_classe_service(cls, v: int | list[int]) -> int | list[int]:
        """Vérifie que la classe de service est 1, 2 ou 3."""
        valeurs = v if isinstance(v, list) else [v]
        for cs in valeurs:
            if cs not in (1, 2, 3):
                raise ValueError(f"classe_service doit être 1, 2 ou 3 — reçu : {cs}")
        return v

    @model_validator(mode="after")
    def _valider_charges_permanentes(self) -> "ConfigCalculVect":
        """Refuse g_k < g2_k (G1 = g_k − g2_k deviendrait négatif) pour toute combinaison développée."""
        g = self.g_k_kNm2 if isinstance(self.g_k_kNm2, list) else [self.g_k_kNm2]
        g2 = self.g2_k_kNm2 if isinstance(self.g2_k_kNm2, list) else [self.g2_k_kNm2]
        if g and g2 and min(g) < max(g2):
            raise ValueError(
                f"g_k_kNm2 ({min(g)}) < g2_k_kNm2 ({max(g2)}) pour la config '{self.id_config_calcul}' : "
                f"g_k est la charge permanente TOTALE (G1 + G2), elle doit être >= g2_k"
            )
        return self

    @model_validator(mode="after")
    def _valider_portees(self) -> "ConfigCalculVect":
        """Refuse L_min > L_max (quand les deux sont scalaires)."""
        if (
            not isinstance(self.L_min_m, list)
            and not isinstance(self.L_max_m, list)
            and self.L_min_m > self.L_max_m
        ):
            raise ValueError(
                f"L_min_m ({self.L_min_m}) > L_max_m ({self.L_max_m}) "
                f"pour la config '{self.id_config_calcul}'"
            )
        return self
