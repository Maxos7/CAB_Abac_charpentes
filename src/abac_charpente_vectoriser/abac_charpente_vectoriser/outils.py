"""
outils
======
Petites fonctions partagées par plusieurs modules (une seule définition chacune).
"""

from __future__ import annotations

import tomllib
from pathlib import Path


def lire_toml(chemin: Path) -> dict:
    """Lit un fichier TOML et retourne son contenu sous forme de dictionnaire."""
    with open(chemin, "rb") as f:
        return tomllib.load(f)


def scalaire(v: float | list[float] | int | list[int]) -> float:
    """Valeur scalaire, ou premier élément d'une liste (champs de config multi-valués)."""
    return float(v[0] if isinstance(v, list) else v)
