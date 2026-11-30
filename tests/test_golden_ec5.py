"""Cas « golden » : résultats recalculés à la main (indépendamment du pipeline).

Lancer : ``uv run pytest`` depuis la racine du dépôt.
Si un de ces tests casse, une formule EC5 / EC0 / EC1 du moteur a changé.
"""

from __future__ import annotations

import math

import numpy as np
import pandas as pd
import pytest

from abac_charpente_vectoriser.ec0.combinaisons import generer_combinaisons
from abac_charpente_vectoriser.ec1.neige import charge_neige_kNm, mu1
from abac_charpente_vectoriser.modeles.config_calcul import ConfigCalculVect
from abac_charpente_vectoriser.modeles.config_materiau import ConfigMatériauVect
from abac_charpente_vectoriser.pipeline.p1_charges import (
    calculer_charges_caracteristiques,
)
from abac_charpente_vectoriser.pipeline.p2_combinaison import construire_espace
from abac_charpente_vectoriser.pipeline.p3_elu import verifier_elu
from abac_charpente_vectoriser.pipeline.p4_els import verifier_els
from abac_charpente_vectoriser.pipeline.p5_synthese import synthetiser
from abac_charpente_vectoriser.types_poutre import TYPES_POUTRE


def _c24(b: float, h: float) -> ConfigMatériauVect:
    """Section rectangulaire C24 (EN 338), massif."""
    return ConfigMatériauVect(
        "C24", "bois_massif", b, h,
        A_cm2=b * h / 100, I_y_cm4=b * h**3 / 12 / 1e4, I_z_cm4=h * b**3 / 12 / 1e4,
        W_y_cm3=b * h**2 / 6 / 1e3, W_z_cm3=h * b**2 / 6 / 1e3,
        A_eff_cisaillement_cm2=b * h / 100 * 0.67,
        f_m_k_MPa=24, f_v_k_MPa=2.5, f_c90_k_MPa=2.5, f_t0_k_MPa=14,
        f_c0_k_MPa=21, f_t90_k_MPa=0.4, E_0_mean_MPa=11000, E_0_05_MPa=7400,
        rho_k_kgm3=350,
    )


def _calcul(typ: str, mat: ConfigMatériauVect, L: float, **cfg_kw):
    cfg = ConfigCalculVect(id_config_calcul="t", type_poutre=typ, **cfg_kw)
    tp = TYPES_POUTRE[typ](cfg)
    longueurs = np.array([L])
    charges = calculer_charges_caracteristiques(cfg, [mat], tp)
    combos = generer_combinaisons(cfg)
    espace = construire_espace(longueurs, combos, [mat], cfg, tp, charges)
    return cfg, charges, espace, verifier_elu(espace), verifier_els(espace)


def _w(q_kNm: float, L_m: float, E: float, I_cm4: float) -> float:
    """Flèche bi-appui 5qL⁴/384EI [mm] (q kN/m = N/mm)."""
    return 5 * q_kNm * (L_m * 1000) ** 4 / (384 * E * I_cm4 * 1e4)


# ── Charges ───────────────────────────────────────────────────────────────────
def test_neige_mu1_et_projection():
    assert mu1(np.array([0.0, 30.0, 45.0, 60.0])) == pytest.approx([0.8, 0.8, 0.4, 0.0])
    # s_k au sol 0,45 ; 45° ; entraxe 1,2 → 0,45 × 0,4 × 1,2 × cos45°
    assert charge_neige_kNm(0.45, 45.0, 1.2) == pytest.approx(
        0.45 * 0.4 * 1.2 * math.cos(math.radians(45)), rel=1e-9
    )


# ── ELU flexion (solive, charges permanentes seules) ──────────────────────────
def test_flexion_solive_elu_permanent():
    mat = _c24(63, 225)
    _, ch, e, (taux, _, val), _ = _calcul(
        "Solive", mat, 4.0, usage="plancher_courant", pente_deg=0.0, entraxe_m=0.6,
        g_k_kNm2=0.67, g2_k_kNm2=0.17, q_k_kNm2=1.5, categorie_q="A",
    )
    g_pp = 350 * 9.81e-3 * (63 * 225 / 1e6)  # ρ_k [kg/m³] × g × A [m²] → kN/m
    assert float(ch["g_pp_kNm"][0]) == pytest.approx(g_pp, rel=1e-3)
    # ELU G+Q : q_d = 1,35 (G1+pp+G2) + 1,5 Q ; kmod moyen terme 0,8 ; γM 1,3
    G = (0.67 - 0.17) * 0.6 + g_pp + 0.17 * 0.6
    qd = 1.35 * G + 1.5 * 1.5 * 0.6
    sigma = qd * 4.0**2 / 8 / (63 * 225**2 / 6 / 1e3) * 1e3
    assert float(val["sigma_m_y"][0, 0]) == pytest.approx(sigma, rel=1e-6)
    fmd = 0.8 * 24 / 1.3
    # déversement (l_ef = L = 4 m) : λ_rel,m = √(f_m,k / σ_m,crit), zone 0,75 < λ ≤ 1,4
    lam = math.sqrt(24 / (0.78 * 63**2 * 7400 / (225 * 4000)))
    assert 0.75 < lam <= 1.4
    k_crit = 1.56 - 0.75 * lam
    assert float(taux["sigma_m_y"][0, 0]) == pytest.approx(sigma / (k_crit * fmd), rel=1e-6)


# ── ELS : flèche finale EC5 (7.3) — non-régression bug « w_fin » ─────────────
def test_fleche_finale_ec5_solive_habitation():
    """w_fin = (G1+G2)(1+k_def) + Q(1+ψ2·k_def)   (cat. A : ψ2 = 0,3 ; k_def = 0,6)."""
    mat = _c24(63, 225)
    _, ch, _, _, (taux, _, val) = _calcul(
        "Solive", mat, 4.0, usage="plancher_courant", pente_deg=0.0, entraxe_m=0.6,
        g_k_kNm2=0.67, g2_k_kNm2=0.17, q_k_kNm2=1.5, categorie_q="A",
    )
    E, I = 11000.0, mat.I_y_cm4
    G1 = float(ch["g_pp_kNm"][0]) + ch["g_kNm"]
    G2, Q = ch["g2_kNm"], ch["q_kNm"]
    kd, psi2 = 0.6, 0.3
    attendu = (
        _w(G1, 4.0, E, I) * (1 + kd)
        + _w(G2, 4.0, E, I) * (1 + kd)
        + _w(Q, 4.0, E, I) * (1 + psi2 * kd)
    )
    assert float(val["w_fin_brut"][0, 0]) == pytest.approx(attendu, rel=1e-6)


def test_fleche_finale_panne_neige_psi2_nul():
    """Neige ≤ 1000 m : ψ2 = 0 → w_fin = (G1+G2)(1+k_def) + S ; G2 DOIT fluer."""
    mat = _c24(63, 225)
    _, ch, _, _, (_, _, val) = _calcul(
        "Solive", mat, 4.0, usage="plancher_courant", pente_deg=0.0, entraxe_m=0.6,
        g_k_kNm2=0.60, g2_k_kNm2=0.17, s_k_kNm2=0.45, categorie_q="H",
    )
    E, I, kd = 11000.0, mat.I_y_cm4, 0.6
    G = float(ch["g_pp_kNm"][0]) + ch["g_kNm"] + ch["g2_kNm"]
    S = ch["s_kNm"]
    attendu = _w(G, 4.0, E, I) * (1 + kd) + _w(S, 4.0, E, I)
    assert float(val["w_fin_brut"][0, 0]) == pytest.approx(attendu, rel=1e-6)


# ── Synthèse : portée max = avant le premier échec ───────────────────────────
def test_portee_max_avant_premier_echec():
    """Un taux non monotone (OK, échec, OK) ne doit pas valider la portée finale."""
    L = np.array([2.0, 3.0, 4.0, 5.0])
    taux = {"x": np.array([[0.5], [0.8], [1.2], [0.9]])}
    mat = _c24(50, 150)
    cfg = ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive")
    res = synthetiser(L, taux, {}, [mat], cfg)
    assert res[0].longueur_max_admissible_m == 3.0


def test_portee_max_aucune_portee_admissible():
    L = np.array([2.0, 3.0])
    taux = {"x": np.array([[1.5], [2.0]])}
    cfg = ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive")
    assert synthetiser(L, taux, {}, [_c24(50, 150)], cfg)[0].longueur_max_admissible_m is None


# ── Tables normatives ─────────────────────────────────────────────────────────
def test_tables_kmod_kdef_gamma():
    from importlib.resources import files

    base = files("abac_charpente_vectoriser.donnees")
    kmod = pd.read_csv(str(base.joinpath("kmod.csv")), sep=";", comment="#")
    ligne = kmod[(kmod.famille == "bois_massif") & (kmod.classe_service == 1)]
    assert dict(zip(ligne.duree_charge, ligne.k_mod)) == {
        "permanent": 0.6, "long_terme": 0.7, "moyen_terme": 0.8,
        "court_terme": 0.9, "instantane": 1.1,
    }
    kdef = pd.read_csv(str(base.joinpath("kdef.csv")), sep=";", comment="#")
    cl1 = kdef[(kdef.famille == "bois_massif") & (kdef.classe_service == 1)]
    assert float(cl1.k_def.iloc[0]) == 0.6
    gm = pd.read_csv(str(base.joinpath("gamma_m.csv")), sep=";", comment="#")
    assert dict(zip(gm.famille, gm.gamma_M))["bois_lamelle_colle"] == 1.25


def test_k_crit_deversement_ec5_6_3_3():
    """σ_m,crit = 0,78 b² E0,05 /(h l_ef) ; λ_rel,m = √(f_m,k/σ_m,crit) ; k_crit par zones."""
    from abac_charpente_vectoriser.ec5.proprietes import calculer_k_crit_LM

    mat = _c24(50, 300)
    k = calculer_k_crit_LM(np.array([1.0, 6.0]), [mat], np.array([1.0, 6.0]))
    # L = 1 m : σ_crit = 48 MPa·… → λ_rel,m ≤ 0,75 → k_crit = 1
    assert k[0, 0] == 1.0
    # L = 6 m : λ_rel,m = √(24 / (0,78·50²·7400/(300·6000))) ≈ 1,73 > 1,4 → k_crit = 1/λ²
    sigma = 0.78 * 50**2 * 7400 / (300 * 6000)
    lam = math.sqrt(24 / sigma)
    assert lam > 1.4
    assert k[1, 0] == pytest.approx(1 / lam**2, rel=1e-9)
