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
    g_pp = 420 * 9.81e-3 * (63 * 225 / 1e6)  # ρ_mean = 1,2 ρ_k [kg/m³] × g × A [m²] → kN/m
    assert float(ch["g_pp_kNm"][0]) == pytest.approx(g_pp, rel=1e-3)
    # ELU G+Q : q_d = 1,35 (G1+pp+G2) + 1,5 Q ; kmod moyen terme 0,8 ; γM 1,3
    G = (0.67 - 0.17) * 0.6 + g_pp + 0.17 * 0.6
    qd = 1.35 * G + 1.5 * 1.5 * 0.6
    sigma = qd * 4.0**2 / 8 / (63 * 225**2 / 6 / 1e3) * 1e3
    assert float(val["sigma_m_y"][0, 0]) == pytest.approx(sigma, rel=1e-6)
    fmd = 0.8 * 24 / 1.3
    # déversement : l_ef = 0,9 L + 2 h (EC5 Tab. 6.1) ; λ_rel,m = √(f_m,k / σ_m,crit)
    l_ef = 0.9 * 4000 + 2 * 225
    lam = math.sqrt(24 / (0.78 * 63**2 * 7400 / (225 * l_ef)))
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


def test_k_crit_longueur_efficace_rive_comprimee():
    """l_ef = 0,9 l + 2 h quand la charge est sur la rive comprimée."""
    from abac_charpente_vectoriser.ec5.proprietes import calculer_k_crit_LM

    mat = _c24(50, 300)
    L = np.array([6.0])
    k = calculer_k_crit_LM(L, [mat], L, charge_rive_comprimee=True)
    lam = math.sqrt(24 / (0.78 * 50**2 * 7400 / (300 * (0.9 * 6000 + 600))))
    assert k[0, 0] == pytest.approx(1 / lam**2, rel=1e-9)


# ── Combinaisons EC0 ──────────────────────────────────────────────────────────
def _combos(**kw):
    cfg = ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive", **kw)
    return {c.id_combinaison: c for c in generer_combinaisons(cfg)}


def test_els_caracteristique_accompagnement_psi0():
    c = _combos(q_k_kNm2=1.5, categorie_q="A", s_k_kNm2=0.45)
    assert c["ELS_CAR_G+Q"].psi_accomp == {"S": 0.5}
    assert c["ELS_CAR_G+S"].psi_accomp == {"Q": 0.7}  # ψ0 (et non ψ1 = 0,5)
    assert c["ELU_STR_G+Q"].gamma_Q_accomp == 1.5


def test_pas_de_combinaison_dupliquee():
    ids = [c.id_combinaison for c in generer_combinaisons(
        ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive"))]
    assert len(ids) == len(set(ids))


def test_durees_de_charge_et_altitude():
    # neige ≤ 1000 m : court terme ; Q cat. A : moyen terme ; la combinaison prend la plus courte
    c = _combos(q_k_kNm2=1.5, categorie_q="A", s_k_kNm2=0.45)
    assert c["ELU_STR_G+S"].duree_charge == "court_terme"
    assert c["ELU_STR_G+Q"].duree_charge == "court_terme"  # S accompagne (ψ0 > 0)
    # catégorie E : long terme
    assert _combos(q_k_kNm2=5.0, categorie_q="E")["ELU_STR_G+Q"].duree_charge == "long_terme"
    # altitude > 1000 m : neige moyen terme, ψ0 = 0,7
    c = _combos(s_k_kNm2=1.0, altitude_m=1500.0)
    assert c["ELU_STR_G+S"].duree_charge == "moyen_terme"
    # forçage TOML de la durée de Q
    c = _combos(q_k_kNm2=1.5, categorie_q="A", duree_charge_q="long_terme")
    assert c["ELU_STR_G+Q"].duree_charge == "long_terme"


def test_portees_incoherentes_refusees():
    with pytest.raises(ValueError):
        ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive",
                         L_min_m=5.0, L_max_m=2.0)


def test_poids_propre_option_caracteristique():
    mat = _c24(63, 225)
    _, ch, *_ = _calcul("Solive", mat, 4.0, usage="solive", entraxe_m=0.6,
                        poids_propre_masse_volumique="caracteristique")
    assert float(ch["g_pp_kNm"][0]) == pytest.approx(350 * 9.81e-3 * 63 * 225 / 1e6, rel=1e-9)


def test_fleche_second_oeuvre_inclut_fluage_variable():
    """w_2 = w_inst(G2 + Q) + k_def (G1 + G2 + ψ2 Q) ; G1 déjà déformé avant le second œuvre."""
    mat = _c24(63, 225)
    _, ch, _, _, (_, _, val) = _calcul(
        "Solive", mat, 4.0, usage="plancher_courant", pente_deg=0.0, entraxe_m=0.6,
        g_k_kNm2=0.67, g2_k_kNm2=0.17, q_k_kNm2=1.5, categorie_q="A", second_oeuvre=True,
    )
    E, I, kd, psi2 = 11000.0, mat.I_y_cm4, 0.6, 0.3
    G1 = float(ch["g_pp_kNm"][0]) + ch["g_kNm"]
    G2, Q = ch["g2_kNm"], ch["q_kNm"]
    attendu = _w(G2 + Q, 4.0, E, I) + kd * _w(G1 + G2 + psi2 * Q, 4.0, E, I)
    assert float(val["w_2"][0, 0]) == pytest.approx(attendu, rel=1e-6)


# ── Vent ⊥ au rampant, soulèvement, effort normal chevron, aplomb ─────────────
def _idx(espace, id_combinaison: str) -> int:
    return [c.id_combinaison for c in espace.combinaisons].index(id_combinaison)


def _vent_cfg(typ: str, **kw):
    cfg = dict(usage="panne_standard", pente_deg=30.0, entraxe_m=1.2, g_k_kNm2=0.4,
               w_k_kNm2=0.5, double_flexion=True, fleches_double=True)
    cfg.update(kw)
    return _calcul(typ, _c24(100, 300), 4.0, **cfg)


def test_vent_perpendiculaire_panne_deversee():
    """Vent ⊥ rampant : q_y = 1,35·G·cosα + 1,5·W ; q_z = 1,35·G·sinα (pas de cos/sin sur W)."""
    cfg, ch, e, *_ = _vent_cfg("PanneDeversee")
    a = math.radians(30)
    G = ch["g_pp_kNm"][0] + ch["g_kNm"] + ch["g2_kNm"]
    assert ch["w_kNm"] == pytest.approx(0.5 * 0.8 * 1.2)
    i = _idx(e, "ELU_STR_G+W")
    qy = 1.35 * G * math.cos(a) + 1.5 * ch["w_kNm"]
    qz = 1.35 * G * math.sin(a)
    assert float(e.M_y_kNm[0, i, 0]) == pytest.approx(qy * 16 / 8, rel=1e-9)
    assert float(e.M_z_kNm[0, i, 0]) == pytest.approx(qz * 16 / 8, rel=1e-9)
    assert float(e.k_mod_CM[i, 0]) == 1.1  # vent : instantané


def test_vent_soulevement_g_favorable():
    cfg, ch, e, *_ = _vent_cfg("PanneDeversee")
    a = math.radians(30)
    G = ch["g_pp_kNm"][0] + ch["g_kNm"] + ch["g2_kNm"]
    i = _idx(e, "ELU_STR_Gfav+W")
    assert e.combinaisons[i].sens_vent == -1
    w_up = 0.5 * 0.6 * 1.2
    assert ch["w_soulev_kNm"] == pytest.approx(w_up)
    qy = 1.0 * G * math.cos(a) - 1.5 * w_up  # soulèvement net
    assert qy < 0
    assert float(e.M_y_kNm[0, i, 0]) == pytest.approx(abs(qy) * 2.0, rel=1e-9)  # |M| = |q| L²/8


def test_cpe_surcharge_toml():
    _, ch, *_ = _vent_cfg("PanneDeversee", c_pe_pression=1.0, c_pe_depression=0.9)
    assert ch["w_kNm"] == pytest.approx(0.5 * 1.0 * 1.2)
    assert ch["w_soulev_kNm"] == pytest.approx(0.5 * 0.9 * 1.2)


def test_chevron_effort_normal_et_charge_perpendiculaire():
    cfg, ch, e, *_ = _vent_cfg("Chevron", usage="chevron", w_k_kNm2=0.0, s_k_kNm2=0.45,
                               double_flexion=False, fleches_double=False)
    a = math.radians(30)
    i = _idx(e, "ELU_STR_G+S")
    q_vert = (1.35 * (ch["g_pp_kNm"][0] + ch["g_kNm"] + ch["g2_kNm"]) + 1.5 * ch["s_kNm"])
    assert float(e.q_d_kNm[0, i, 0]) == pytest.approx(q_vert * math.cos(a), rel=1e-9)
    assert float(e.N_d_kN[0, i, 0]) == pytest.approx(-q_vert * math.sin(a) * 4.0, rel=1e-9)
    assert float(e.M_d_kNm[0, i, 0]) == pytest.approx(q_vert * math.cos(a) * 2.0, rel=1e-9)


def test_panne_aplomb_vent_et_equilibre():
    """Aplomb : y vertical. Gravité : q_z = q·tanα ; vent ⊥ rampant : y = w cosα, z = w sinα."""
    cfg, ch, e, *_ = _vent_cfg("PanneAplomb")
    a = math.radians(30)
    G = ch["g_pp_kNm"][0] + ch["g_kNm"] + ch["g2_kNm"]
    i = _idx(e, "ELU_STR_G+W")
    w = ch["w_kNm"]
    qy = 1.35 * G + 1.5 * w * math.cos(a)
    qz = 1.35 * G * math.tan(a) + 1.5 * w * math.sin(a)
    assert float(e.M_y_kNm[0, i, 0]) == pytest.approx(qy * 2.0, rel=1e-9)
    assert float(e.M_z_kNm[0, i, 0]) == pytest.approx(qz * 2.0, rel=1e-9)
    assert e.inclinaison_axe_y_rad == 0.0


# ── Corrections d'audit ───────────────────────────────────────────────────────
def test_deversement_n_est_pas_un_taux():
    """k_crit est une information : taux nul, jamais vérification déterminante."""
    *_, (taux, _, val), _ = _calcul("Solive", _c24(45, 300), 8.0, usage="solive", g_k_kNm2=0.3,
                                    q_k_kNm2=0.1, categorie_q="A")
    assert float(taux["k_crit"].max()) == 0.0
    assert float(val["k_crit"][0, 0]) < 1.0  # le déversement réduit bien la résistance
    # la flexion en tient compte : σ / (k_crit · f_md)
    assert float(taux["sigma_m_y"][0, 0]) > 0.0


def test_chevron_flexion_compression_avec_flambement():
    """EC5 §6.3.2 (6.23)/(6.24) aussi en flexion simple : σc/(kc f_c0) + σm,y/f_m (+ k_m σm,y)."""
    cfg, ch, e, (taux, *_), _ = _vent_cfg("Chevron", usage="chevron", w_k_kNm2=0.0, s_k_kNm2=0.45,
                                          double_flexion=False, fleches_double=False)
    i = _idx(e, "ELU_STR_G+S")
    sig_c = abs(float(e.N_d_kN[0, i, 0])) / (100 * 300 / 100) * 10  # A = 300 cm² → MPa
    sig_m = float(e.M_d_kNm[0, i, 0]) / e.W_y_cm3_arr[0] * 1e3
    fc, fm = float(e.f_c0_d_CM[i, 0]), float(e.f_m_d_CM[i, 0])
    kc_y, kc_z = float(e.k_c_y_LM[0, 0]), float(e.k_c_z_LM[0, 0])
    assert float(taux["eta_fdc_y"][0, 0]) >= sig_c / (kc_y * fc) + sig_m / fm - 1e-9
    # elle est active et ne contredit pas la flexion simple : taux combiné ≥ flexion seule
    assert float(taux["eta_fdc_y"][0, 0]) >= float(taux["sigma_m_y"][0, 0]) - 1e-9
    assert float(taux["eta_fdc_z"][0, 0]) >= 0.7 * sig_m / fm + sig_c / (kc_z * fc) - 1e-9


def test_compression_oblique_seulement_pour_le_chevron():
    *_, (taux_ch, *_), _ = _vent_cfg("Chevron", usage="chevron", double_flexion=False, fleches_double=False)
    *_, (taux_pa, *_), _ = _vent_cfg("PanneDeversee")
    assert float(taux_ch["sigma_c_alpha"].max()) > 0.0
    assert float(taux_pa["sigma_c_alpha"].max()) == 0.0


def test_compression_oblique_hankinson_ec5_6_16():
    """θ = 90° − α entre réaction verticale et fil : f_c,θ,d = f_c0 / ( f_c0/(kc90·f_c90) sin²θ + cos²θ )."""
    cfg, ch, e, (taux, _, val), _ = _vent_cfg(
        "Chevron", usage="chevron", double_flexion=False, fleches_double=False, k_c90=1.5
    )
    i = _idx(e, "ELU_STR_G+W")
    a = math.radians(30)
    fc0, fc90 = float(e.f_c0_d_CM[i, 0]), float(e.f_c90_d_CM[i, 0])
    theta = math.pi / 2 - a
    f_alpha = fc0 / (fc0 / (1.5 * fc90) * math.sin(theta) ** 2 + math.cos(theta) ** 2)
    assert f_alpha >= 1.5 * fc90 - 1e-9  # jamais plus sévère que l'appui perpendiculaire (kc90·fc90)
    sigma = float(e.V_d_kN[0, i, 0]) * 1000 / (100 * 50)
    attendu = sigma / f_alpha
    # la combinaison déterminante peut différer : le taux max ELU est au moins celui de ELU_STR_G+W
    assert float(taux["sigma_c_alpha"][0, 0]) >= attendu - 1e-9


def test_g_k_inferieur_a_g2_refuse():
    with pytest.raises(ValueError, match="g_k"):
        ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive",
                         g_k_kNm2=0.1, g2_k_kNm2=0.17)
    # liste : la plus petite charge doit couvrir la plus grande G2
    with pytest.raises(ValueError, match="g_k"):
        ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive",
                         g_k_kNm2=[0.3, 0.1], g2_k_kNm2=[0.17])
    ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive",
                     g_k_kNm2=[0.3, 0.2], g2_k_kNm2=[0.17])


def test_altitude_multi_valuee_developpee():
    from abac_charpente_vectoriser.moteur_vect import _developper_produit_cartesien

    combos = _developper_produit_cartesien(
        {"id_config_calcul": "t", "type_poutre": "Solive", "usage": "solive",
         "altitude_m": [200.0, 1200.0]}
    )
    assert sorted(c["altitude_m"] for c in combos) == [200.0, 1200.0]


def test_gt_bmr_prend_les_valeurs_des_lamelles():
    """GT18/GT24 (BMR, FNB fiche n°7 / NF EN 14080) = propriétés des lamelles C18/C24 ; k_def du bois massif."""
    from importlib.resources import files

    base = files("abac_charpente_vectoriser.donnees")
    mat = pd.read_csv(str(base.joinpath("materiaux_bois.csv")), sep=";", comment="#").set_index("classe")
    cols = ["f_m_k_MPa", "f_v_k_MPa", "f_c90_k_MPa", "f_t0_k_MPa", "f_c0_k_MPa", "f_t90_k_MPa",
            "E_0_mean_MPa", "E_0_05_MPa", "rho_k_kgm3"]
    for gt, c in (("GT18", "C18"), ("GT24", "C24")):
        assert mat.loc[gt, cols].tolist() == mat.loc[c, cols].tolist()
        assert mat.loc[gt, "famille"] == "bois_massif_reconstitue"
    kdef = pd.read_csv(str(base.joinpath("kdef.csv")), sep=";", comment="#")
    bmr = kdef[kdef.famille == "bois_massif_reconstitue"].sort_values("classe_service")
    assert bmr.k_def.tolist() == [0.6, 0.8, 2.0]
    gm = pd.read_csv(str(base.joinpath("gamma_m.csv")), sep=";", comment="#")
    assert dict(zip(gm.famille, gm.gamma_M))["bois_massif_reconstitue"] == 1.30
