"""
ec1.vent
========
Calcul de la charge de vent linéique sur une poutre — EN 1991-1-4 (AN France).

Le coefficient de pression extérieure c_pe est lu depuis ``donnees/ec1_cpe_vent.csv``.
Simplification AN France : c_pe global par type de toiture (pression = 0.8).
La pression de référence ``w_k`` est fournie dans la config (en kN/m²).
"""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files

import pandas as pd


@lru_cache(maxsize=1)
def _charger_cpe_table() -> pd.DataFrame:
    """Charge la table c_pe (pression et dépression) indexée par type de toiture."""
    chemin: str = str(
        files("abac_charpente_vectoriser.donnees").joinpath("ec1_cpe_vent.csv")
    )
    return pd.read_csv(chemin, sep=";", comment="#").set_index("type_toiture")


def c_pe(type_toiture: str, depression: bool = False) -> float:
    """Coefficient c_pe (valeur absolue) : pression ou dépression (soulèvement).

    Raises
    ------
    KeyError
        Si ``type_toiture`` n'est pas dans la table.
    """
    table: pd.DataFrame = _charger_cpe_table()
    if type_toiture not in table.index:
        raise KeyError(
            f"type_toiture '{type_toiture}' non trouvé dans ec1_cpe_vent.csv. "
            f"Valeurs disponibles : {list(table.index)}"
        )
    return float(table.loc[type_toiture, "c_pe_depression" if depression else "c_pe"])


def charge_vent_kNm(
    w_k_kNm2: float,
    type_toiture: str,
    entraxe_m: float,
    depression: bool = False,
    c_pe_force: float | None = None,
) -> float:
    """Charge linéique de vent PERPENDICULAIRE au rampant, en kN/m (valeur absolue).

    q_w = w_k × c_pe × entraxe. Le sens (pression / soulèvement) est porté par la
    combinaison EC0 (``sens_vent``). ``c_pe_force`` remplace la valeur du CSV.
    """
    c: float = c_pe_force if c_pe_force is not None else c_pe(type_toiture, depression)
    return abs(w_k_kNm2 * c * entraxe_m)
