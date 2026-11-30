"""Filtres de sortie : règles (modèles pydantic), configuration d'un filtre et application.

Fonction exportée :
    filtrer_stock(produits, filtre) -> tuple[list[dict], list[ProduitExclu]]

Un produit du stock est un simple dict « champ -> valeur » (voir reglages.Profil).
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Literal

from loguru import logger
from pydantic import BaseModel, Field, field_validator, model_validator


# ──── modeles ───────────────────────────────────────────────────────────────────────────────

# ---------------------------------------------------------------------------
# Produit exclu par un filtre
# (un produit du stock est un simple dict « champ -> valeur » : voir profils.py)
# ---------------------------------------------------------------------------


@dataclass
class ProduitExclu:
    """Produit rejeté lors du filtrage ou de la dérivation."""

    id_produit: str
    ligne_csv: int
    raison: str
    regle_violee: str = ""


# ---------------------------------------------------------------------------
# Règles de filtrage (union discriminée)
# ---------------------------------------------------------------------------


class RegleEgal(BaseModel):
    """Règle d'égalité (insensible à la casse pour les chaînes)."""

    type: Literal["egal"] = "egal"
    champ: str
    valeur: str | float | int


class ReglePlage(BaseModel):
    """Règle de plage numérique [min, max] (bornes inclusives, min ou max seul autorisé)."""

    type: Literal["plage"] = "plage"
    champ: str
    min: float | None = None
    max: float | None = None

    @model_validator(mode="after")
    def _au_moins_une_borne(self) -> "ReglePlage":
        if self.min is None and self.max is None:
            raise ValueError("ReglePlage doit avoir au moins une borne (min ou max)")
        return self


class RegleListe(BaseModel):
    """Règle d'appartenance à une liste de valeurs."""

    type: Literal["liste"] = "liste"
    champ: str
    valeurs: list[str | float | int]


class RegleNonNul(BaseModel):
    """Règle de non-nullité (rejette None, '', NaN)."""

    type: Literal["non_nul"] = "non_nul"
    champ: str


RegleFiltre = RegleEgal | ReglePlage | RegleListe | RegleNonNul


# ---------------------------------------------------------------------------
# Configuration filtre (un [[filtre]] TOML)
# ---------------------------------------------------------------------------


class ConfigFiltre(BaseModel):
    """Représente un [[filtre]] nommé du fichier configs_filtre_regen.toml."""

    nom: str
    sortie: str
    description: str = ""
    profil: str = ""  # nom du profil filtré ; vide = premier profil
    regles: list[RegleEgal | ReglePlage | RegleListe | RegleNonNul] = Field(
        default_factory=list
    )

    model_config = {"arbitrary_types_allowed": True}

    @field_validator("nom")
    @classmethod
    def _nom_non_vide(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Le nom du filtre ne peut pas être vide")
        return v

    @field_validator("sortie")
    @classmethod
    def _sortie_non_vide(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("Le champ 'sortie' du filtre ne peut pas être vide")
        return v


# ──── filtre ────────────────────────────────────────────────────────────────────────────────

def filtrer_stock(
    produits: list[dict],
    filtre: ConfigFiltre,
) -> tuple[list[dict], list[ProduitExclu]]:
    """Applique les règles du filtre (logique ET) sur la liste de produits.

    Émet un AVERTISSEMENT sur stderr pour chaque produit exclu.
    Retourne (produits_retenus, produits_exclus).
    """
    retenus: list[dict] = []
    exclus: list[ProduitExclu] = []

    for produit in produits:
        regle_violee = _verifier_regles(produit, filtre)
        if regle_violee is None:
            retenus.append(produit)
        else:
            logger.warning(
                f"AVERTISSEMENT [filtre:{filtre.nom}] [{produit['id_produit']}] : "
                f"règle {regle_violee} violée"
            )
            exclus.append(
                ProduitExclu(
                    id_produit=produit["id_produit"],
                    ligne_csv=produit.get("ligne_csv_source", 0),
                    raison=f"filtre '{filtre.nom}' : règle {regle_violee}",
                    regle_violee=regle_violee,
                )
            )

    if not retenus:
        logger.warning(f"Filtre '{filtre.nom}' : aucun produit retenu.")

    return retenus, exclus


def _valeur_champ(produit: dict, champ: str):
    """Retourne la valeur d'un champ du produit, ou None si inexistant."""
    return produit.get(champ)


def _verifier_regles(produit: dict, filtre: ConfigFiltre) -> str | None:
    """Vérifie toutes les règles (ET logique).

    Retourne la description de la première règle violée, ou None si tout passe.
    """
    for regle in filtre.regles:
        violation = _verifier_regle(produit, regle)
        if violation:
            return violation
    return None


def _verifier_regle(produit: dict, regle) -> str | None:
    """Retourne une description de la violation ou None si la règle est respectée."""
    val = _valeur_champ(produit, regle.champ)

    if isinstance(regle, RegleNonNul):
        if val is None or val == "" or (isinstance(val, float) and math.isnan(val)):
            return f"non_nul({regle.champ})"
        return None

    if isinstance(regle, RegleEgal):
        cible = regle.valeur
        if isinstance(val, str) and isinstance(cible, str):
            if val.strip().lower() != cible.strip().lower():
                return f"egal({regle.champ}={cible})"
        else:
            # Le CSV source est lu en texte : "1" doit égaler 1
            if isinstance(val, str):
                val = val.strip()
                cible = str(cible)
            if val != cible:
                return f"egal({regle.champ}={cible})"
        return None

    if isinstance(regle, ReglePlage):
        if val is None:
            return f"plage({regle.champ}: valeur absente)"
        try:
            v = float(val)
        except (TypeError, ValueError):
            return f"plage({regle.champ}: non numérique)"
        if regle.min is not None and v < regle.min:
            return f"plage({regle.champ}>={regle.min})"
        if regle.max is not None and v > regle.max:
            return f"plage({regle.champ}<={regle.max})"
        return None

    if isinstance(regle, RegleListe):
        valeurs_norm = [
            str(v).strip().lower() if isinstance(v, str) else v for v in regle.valeurs
        ]
        val_norm = str(val).strip().lower() if isinstance(val, str) else val
        if val_norm not in valeurs_norm:
            return f"liste({regle.champ} ∈ {regle.valeurs})"
        return None

    return None  # type inconnu → laisser passer (sécurité permissive)
