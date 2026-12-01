"""
ec0.combinaisons
================
Génération des combinaisons EC0 (EN 1990) adaptées au pipeline vectorisé EC5.

Les coefficients ψ et les durées de charge (EC5 Table 3.1) sont lus depuis
``donnees/psi_coefficients.csv`` (aucune valeur normative hardcodée).

Combinaisons générées (une charge variable est active si sa valeur caractéristique > 0) :
  ELU : G seul ; G + variable principale (Q, S ou W) + ψ₀ × autres variables
  ELS : CAR (G + principale + ψ₀ × autres), FREQ (ψ₁ Q + ψ₂ × autres), QPERM (ψ₂ partout)

Chaque combinaison porte ``gamma_Q_accomp`` (1,5 ELU / 1,0 ELS) et ``psi_accomp``
(ψ de chaque charge d'accompagnement) : la charge d'accompagnement est
``gamma_Q_accomp × Σ psi_accomp[k] × charge_k``.

Durée de charge d'une combinaison = la plus courte des charges qu'elle contient
(EC5 §3.1.3(2)). Les réglages ``altitude_m`` (neige > 1000 m) et ``duree_charge_q``
(forçage de la durée de Q) sont exposés dans le TOML.
"""

from __future__ import annotations

from importlib.resources import files

import pandas as pd

from ..modeles.combinaison import CombinaisonEC0Vect
from ..modeles.config_calcul import ConfigCalculVect

_ORDRE_DUREES: list[str] = [
    "permanent", "long_terme", "moyen_terme", "court_terme", "instantane",
]
_CHARGES: tuple[str, ...] = ("Q", "S", "W")


def _charger_psi(config: ConfigCalculVect) -> dict[str, dict]:
    """Charge ψ₀/ψ₁/ψ₂ et la durée de charge de Q, S, W depuis psi_coefficients.csv.

    La neige est lue sur la ligne ``neige`` (altitude ≤ 1000 m) ou
    ``neige_altitude`` (> 1000 m). ``config.duree_charge_q`` force la durée de Q.
    """
    chemin: str = str(
        files("abac_charpente_vectoriser.donnees").joinpath("psi_coefficients.csv")
    )
    df: pd.DataFrame = pd.read_csv(chemin, sep=";", comment="#").set_index("categorie")
    cat_s: str = "neige_altitude" if _scalaire(config.altitude_m) > 1000.0 else "neige"
    lignes: dict[str, str] = {"Q": config.categorie_q, "S": cat_s, "W": "vent"}
    psi: dict[str, dict] = {}
    for charge, cat in lignes.items():
        if cat not in df.index:
            raise ValueError(f"Catégorie '{cat}' absente de psi_coefficients.csv")
        row = df.loc[cat]
        psi[charge] = {
            "psi_0": float(row["psi_0"]),
            "psi_1": float(row["psi_1"]),
            "psi_2": float(row["psi_2"]),
            "duree": str(row["duree_charge"]),
        }
    if config.duree_charge_q is not None:
        psi["Q"]["duree"] = config.duree_charge_q
    return psi


def _duree_combinaison(
    psi: dict[str, dict],
    actives: dict[str, bool],
    principale: str | None,
    poids_accomp: dict[str, float],
) -> str:
    """Durée la plus courte parmi G (permanent) et les variables réellement présentes."""
    presentes: list[str] = ["permanent"]
    if principale is not None and actives[principale]:
        presentes.append(psi[principale]["duree"])
    presentes += [
        psi[k]["duree"] for k, w in poids_accomp.items() if w > 0 and actives[k]
    ]
    return max(presentes, key=_ORDRE_DUREES.index)


def _combinaison(
    id_: str,
    etat: str,
    type_: str,
    gamma_G: float,
    gamma_Q1: float,
    gamma_Q_accomp: float,
    principale: str,
    poids_accomp: dict[str, float],
    psi: dict[str, dict],
    actives: dict[str, bool],
    sens_vent: int = 1,
) -> CombinaisonEC0Vect:
    poids: dict[str, float] = {k: w for k, w in poids_accomp.items() if actives[k]}
    return CombinaisonEC0Vect(
        id_combinaison=id_,
        type_etat_limite=etat,
        type_combinaison=type_,
        gamma_G=gamma_G,
        gamma_G2=gamma_G,
        gamma_Q1=gamma_Q1,
        gamma_Q_accomp=gamma_Q_accomp,
        type_charge_principale=principale,
        duree_charge=_duree_combinaison(
            psi, actives, principale if gamma_Q1 > 0 else None, poids
        ),
        psi_accomp=poids,
        sens_vent=sens_vent,
    )


def generer_combinaisons(config: ConfigCalculVect) -> list[CombinaisonEC0Vect]:
    """Génère les combinaisons EC0 ELU (STR) et ELS (CAR, FREQ, QPERM) d'une config.

    Parameters
    ----------
    config:
        Configuration de calcul à valeurs scalaires (après produit cartésien).

    Returns
    -------
    list[CombinaisonEC0Vect]
        Combinaisons ordonnées ELU puis ELS.
    """
    psi: dict[str, dict] = _charger_psi(config)
    actives: dict[str, bool] = {
        "Q": _scalaire(config.q_k_kNm2) > 0,
        "S": _scalaire(config.s_k_kNm2) > 0,
        "W": _scalaire(config.w_k_kNm2) > 0,
    }
    principales: list[str] = [k for k in _CHARGES if actives[k]]

    def autres(princ: str, cle: str) -> dict[str, float]:
        return {k: psi[k][cle] for k in _CHARGES if k != princ}

    # Combinaison permanente seule : toujours générée (k_mod permanent = 0,60).
    combos: list[CombinaisonEC0Vect] = [
        _combinaison("ELU_STR_G", "ELU", "STR", 1.35, 0.0, 0.0, "Q", {}, psi, actives)
    ]
    for p in principales:
        combos.append(_combinaison(
            f"ELU_STR_G+{p}", "ELU", "STR", 1.35, 1.5, 1.5, p, autres(p, "psi_0"),
            psi, actives,
        ))
    # Vent en soulèvement : G favorable (γ = 1,0), aucune autre variable
    if actives["W"]:
        combos.append(_combinaison(
            "ELU_STR_Gfav+W", "ELU", "STR", 1.0, 1.5, 1.5, "W", {}, psi, actives,
            sens_vent=-1,
        ))
    # ELS caractéristique : accompagnement en ψ₀ (EN 1990 éq. 6.14)
    for p in principales or ["Q"]:
        combos.append(_combinaison(
            f"ELS_CAR_G+{p}", "ELS", "CAR", 1.0, 1.0, 1.0, p, autres(p, "psi_0"),
            psi, actives,
        ))
    # ELS fréquent : ψ₁ sur Q, ψ₂ sur les autres
    if actives["Q"]:
        combos.append(_combinaison(
            "ELS_FREQ_G+Q", "ELS", "FREQ", 1.0, psi["Q"]["psi_1"], 1.0, "Q",
            autres("Q", "psi_2"), psi, actives,
        ))
    # ELS quasi-permanent : ψ₂ partout (sert au fluage k_def)
    combos.append(_combinaison(
        "ELS_QPERM", "ELS", "QPERM", 1.0, psi["Q"]["psi_2"] if actives["Q"] else 0.0,
        1.0, "Q", autres("Q", "psi_2"), psi, actives,
    ))
    return combos


def _scalaire(v: float | list[float]) -> float:
    """Retourne la valeur scalaire ou le premier élément d'une liste."""
    return v[0] if isinstance(v, list) else v
