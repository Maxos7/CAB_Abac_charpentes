"""
sortie.sql
==========
Petits helpers SQL (DuckDB) partagés par ``base_duck`` et ``vues``.
"""

from __future__ import annotations

from pathlib import Path


def q(nom: str) -> str:
    """Identifiant SQL entre guillemets."""
    return '"' + nom.replace('"', '""') + '"'


def litteral(valeur) -> str:
    """Littéral SQL d'une valeur Python (booléen, nombre, texte)."""
    if isinstance(valeur, bool):
        return "TRUE" if valeur else "FALSE"
    if isinstance(valeur, (int, float)):
        return repr(valeur)
    return "'" + str(valeur).replace("'", "''") + "'"


def chemin(p: Path) -> str:
    """Chemin de fichier en littéral SQL (barres obliques normales)."""
    return litteral(str(p).replace("\\", "/"))
