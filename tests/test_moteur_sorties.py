"""Sorties du moteur : base DuckDB, ids uniques, dédoublonnage par section, classe estimée, vues CSV."""

from __future__ import annotations

from pathlib import Path

import io
import subprocess
import sys

import duckdb
import pandas as pd
import pytest

from abac_charpente_vectoriser.moteur_vect import regenerer_vues, run
from abac_charpente_vectoriser.sortie.base_duck import BaseVerrouillee

STOCK = """id_produit;libelle;essence;b_mm;h_mm;L_max_m;classe_resistance;classe_estimee
A1;Chevron C24 63x175;Épicéa;63;175;3.0;C24;False
A2;Chevron C24 63x175 bis;Douglas;63;175;6.0;C24;True
A3;Chevron C24 75x200;Épicéa;75;200;5.0;C24;False
"""

TOML = """[[config_calcul]]
id_config_calcul = "T"
type_poutre = "Solive"
usage = "plancher_courant"
L_min_m = 2.0
L_max_m = 4.0
pas_longueur_m = 1.0
entraxe_m = 0.5
g_k_kNm2 = [0.4, 0.5]
g2_k_kNm2 = [0.17]
categorie_q = "A"
q_k_kNm2 = 1.5
"""

SORTIE = """[indice_de_classement]
actif = true
[indice_de_classement.coefficient_classe]
C18 = 1.0
C24 = 1.0

[[vue]]
nom = "questionnaire"
csv = true
fichier_sortie = "q.csv"
type = "filtre"
colonnes = ["id_produit", "g_k_kNm2", "longueur_m", "classe_estimee", "verifie", "indice_de_classement"]
trier_par = ["indice_de_classement", "id_produit", "g_k_kNm2", "longueur_m"]
  [[vue.filtres]]
  champ = "verifie"
  operateur = "egal"
  valeur = "True"

[[vue]]
nom = "agregat"
csv = true
fichier_sortie = "a.csv"
type = "agregation"
groupby = ["id_produit", "g_k_kNm2"]
colonnes = ["id_produit", "g_k_kNm2", "longueur_max_admissible_m", "csl_valide"]
trier_par = ["id_produit", "g_k_kNm2"]

[[vue]]
nom = "top2"
type = "filtre"
colonnes = ["id_produit", "g_k_kNm2", "longueur_m", "indice_de_classement"]
cles_groupe = ["g_k_kNm2", "longueur_m"]
limite_par_groupe = 2
trier_par = ["g_k_kNm2", "longueur_m", "indice_de_classement", "id_produit"]
  [[vue.filtres]]
  champ = "verifie"
  operateur = "egal"
  valeur = "True"

[[vue]]
nom = "sans csv"
fichier_sortie = "interdit.csv"
type = "filtre"
colonnes = ["id_produit", "longueur_m", "verifie"]
trier_par = ["id_produit", "longueur_m"]
"""


@pytest.fixture(scope="module")
def sortie(tmp_path_factory) -> Path:
    d: Path = tmp_path_factory.mktemp("run")
    (d / "stock.csv").write_text(STOCK, encoding="utf-8")
    (d / "calc.toml").write_text(TOML, encoding="utf-8")
    (d / "sortie.toml").write_text(SORTIE, encoding="utf-8")
    run(
        chemin_toml=d / "calc.toml",
        chemin_stock=d / "stock.csv",
        chemin_sortie=d / "out",
        chemin_toml_sortie=d / "sortie.toml",
        chemin_toml_entree=d / "absent_entree.toml",
    )
    return d


@pytest.fixture(scope="module")
def df(sortie) -> pd.DataFrame:
    con = duckdb.connect(str(sortie / "out" / "abaque.duckdb"), read_only=True)
    try:
        return con.execute("SELECT * FROM abaque").df()
    finally:
        con.close()


def test_pas_de_csv_complet_par_defaut(sortie):
    assert not (sortie / "out" / "abaque_complet_global.csv").exists()


def test_id_config_distinct_par_charge(df):
    """Deux g_k différents ne partagent jamais le même id_config_calcul."""
    assert df.groupby("id_config_calcul")["g_k_kNm2"].nunique().max() == 1
    assert df["id_config_calcul"].nunique() == 2


def test_tous_les_articles_restent_dans_la_vue(df):
    """Le calcul est fait par section, mais chaque article garde ses lignes (3 articles × 3 L × 2 g_k)."""
    assert len(df) == 3 * 3 * 2
    assert set(df["id_produit"].astype(str)) == {"A1", "A2", "A3"}


def test_articles_meme_section_memes_taux(df):
    a1 = df[df.id_produit.astype(str) == "A1"].sort_values(["id_config_calcul", "longueur_m"]).reset_index(drop=True)
    a2 = df[df.id_produit.astype(str) == "A2"].sort_values(["id_config_calcul", "longueur_m"]).reset_index(drop=True)
    cols = [c for c in df.columns if c.startswith(("elu_", "els_"))]
    pd.testing.assert_frame_equal(a1[cols], a2[cols])
    assert set(a1["essence"]) == {"Épicéa"} and set(a2["essence"]) == {"Douglas"}


def test_classe_estimee_propagee(df):
    par_article = df.groupby(df["id_produit"].astype(str))["classe_estimee"].all().to_dict()
    assert par_article == {"A1": False, "A2": True, "A3": False}


def test_longueur_depassee_par_article(df):
    """La longueur commerciale se juge par article, même si deux articles ont la même section."""
    a1 = df[(df.id_produit.astype(str) == "A1") & (df.longueur_m == 4.0)]
    a2 = df[(df.id_produit.astype(str) == "A2") & (df.longueur_m == 4.0)]
    assert (a1["verifie_raison"] == "longueur_dépassée").all() and not a1["verifie"].any()
    assert (a2["verifie_raison"] != "longueur_dépassée").all()


def test_indice_de_classement_cout(df):
    assert (df["indice_de_classement"] > 0).all()
    # section la plus fine (63x175) moins chère que la plus grosse (75x200), à longueur égale
    a2 = df[(df.id_produit.astype(str) == "A2") & (df.longueur_m == 2.0)]["indice_de_classement"].min()
    a3 = df[(df.id_produit.astype(str) == "A3") & (df.longueur_m == 2.0)]["indice_de_classement"].min()
    assert a2 < a3


def test_vue_limite_par_groupe_meilleurs_scores(sortie, df):
    con = duckdb.connect(str(sortie / "out" / "abaque.duckdb"), read_only=True)
    try:
        top = con.execute("SELECT * FROM vue_top2").df()
    finally:
        con.close()
    assert top.groupby(["g_k_kNm2", "longueur_m"]).size().max() <= 2
    # les 2 retenus par groupe sont bien les 2 scores les plus bas parmi les articles vérifiés
    ok = df[df["verifie"]]
    for (g, longueur), grp in ok.groupby(["g_k_kNm2", "longueur_m"]):
        attendu = sorted(grp["indice_de_classement"])[:2]
        recu = sorted(top[(top.g_k_kNm2 == g) & (top.longueur_m == longueur)]["indice_de_classement"])
        assert recu == attendu


def test_vue_filtre_csv(sortie):
    q = pd.read_csv(sortie / "out" / "q.csv", sep=";", encoding="utf-8-sig")
    assert set(q["verifie"]) == {True}  # booléens écrits True/False
    assert "A1" in set(q["id_produit"].astype(str))
    assert not ((q["id_produit"].astype(str) == "A1") & (q["longueur_m"] > 3.0)).any()
    assert q["indice_de_classement"].is_monotonic_increasing


def test_vue_agregation_csv(sortie):
    a = pd.read_csv(sortie / "out" / "a.csv", sep=";", encoding="utf-8-sig")
    assert len(a) == 3 * 2  # 3 articles × 2 charges
    a1 = a[a["id_produit"].astype(str) == "A1"]
    assert (a1["longueur_max_admissible_m"] <= 3.0).all()


def test_vues_seulement_sans_recalcul(sortie):
    (sortie / "out" / "q.csv").unlink()
    regenerer_vues(sortie / "out" / "abaque.duckdb", sortie / "sortie.toml", sortie / "out")
    assert (sortie / "out" / "q.csv").exists()


def test_marge_d_appui_sur_la_longueur_de_l_article(df):
    """A1 mesure 3,0 m : portée 3,0 m + 2 appuis de 50 mm = 3,1 m > 3,0 → refusé ; portée 2,0 m → accepté."""
    a1 = df[df.id_produit.astype(str) == "A1"]
    assert (a1[a1.longueur_m == 3.0]["verifie_raison"] == "longueur_dépassée").all()
    assert (a1[a1.longueur_m == 2.0]["verifie_raison"] != "longueur_dépassée").all()
    assert (df["marge_longueur_article_m"] == 0.1).all()


def test_seul_le_csv_demande_est_ecrit(sortie):
    """csv = true : seulement le questionnaire et l'agrégat ; la vue « sans csv » n'écrit rien."""
    csv = sorted(f.name for f in (sortie / "out").glob("*.csv"))
    assert csv == ["a.csv", "q.csv"]
    assert not (sortie / "out" / "interdit.csv").exists()


def test_vues_persistantes_dans_la_base(sortie):
    """Chaque vue du TOML est enregistrée dans la base (vue_<nom>) et se lit sans relancer le calcul."""
    con = duckdb.connect(str(sortie / "out" / "abaque.duckdb"), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM vue_sans_csv").fetchone()[0] == 18
        assert con.execute("SELECT count(*) FROM vue_questionnaire").fetchone()[0] > 0
        assert con.execute("SELECT count(*) FROM vue_agregat").fetchone()[0] == 6
    finally:
        con.close()


def test_stock_et_origine_copies_dans_la_base(sortie):
    """La base d'abaque garde le stock utilisé et son origine (traçabilité, base autonome)."""
    con = duckdb.connect(str(sortie / "out" / "abaque.duckdb"), read_only=True)
    try:
        assert con.execute("SELECT count(*) FROM stock_source").fetchone()[0] == 3
        assert con.execute("SELECT source FROM stock_source_origine").fetchone()[0] == "csv"
    finally:
        con.close()


# ── Vue d'agrégation : portée max = avant le premier échec ───────────────────
def _agregat(tmp_path, verifie: list[bool], where: str = ""):
    """Exécute la vue ``agregation`` sur une table ``abaque`` minimale (une section, longueurs 2, 3, 4, 5…)."""
    from abac_charpente_vectoriser.sortie.vues import _produire_agregation

    con = duckdb.connect()
    n = len(verifie)
    con.execute(
        "CREATE TABLE abaque AS SELECT * FROM (VALUES "
        + ", ".join(f"('c', 'P1', {2.0 + i}, {str(v).lower()}, {0.5 if v else 1.2})" for i, v in enumerate(verifie))
        + ") t(id_config_calcul, id_produit, longueur_m, verifie, elu_x)"
    )
    types = {r[0]: r[1] for r in con.execute("DESCRIBE abaque").fetchall()}
    n_vue = _produire_agregation(
        con, types, where, ["id_produit"], ["id_produit", "longueur_max_admissible_m"], [], "vue_t", None
    )
    lignes = con.execute("SELECT * FROM vue_t").df() if n_vue else None
    con.close()
    return n_vue, lignes


def test_portee_max_avant_premier_echec(tmp_path):
    """Un taux non monotone (OK, OK, échec, OK) ne doit pas valider la portée finale."""
    n, vue = _agregat(tmp_path, [True, True, False, True])
    assert n == 1 and vue.loc[0, "longueur_max_admissible_m"] == 3.0


def test_portee_max_aucune_portee_admissible(tmp_path):
    n, vue = _agregat(tmp_path, [False, False])
    assert n == 0 and vue is None


def test_filtre_verifie_ne_masque_pas_le_premier_echec(tmp_path):
    """Avec un filtre `verifie`, les échecs sont retirés AVANT le calcul : la portée après un échec ne doit pas passer."""
    n, vue = _agregat(tmp_path, [True, True, False, True], where="WHERE verifie")
    assert n == 1 and vue.loc[0, "longueur_max_admissible_m"] == 3.0


# ── Une exécution qui échoue ne détruit pas la dernière base valide ───────────
def _lancer_run(d, toml: str = TOML, stock: str = STOCK):
    (d / "stock.csv").write_text(stock, encoding="utf-8")
    (d / "calc.toml").write_text(toml, encoding="utf-8")
    run(
        chemin_toml=d / "calc.toml",
        chemin_stock=d / "stock.csv",
        chemin_sortie=d / "out",
        chemin_toml_sortie=d / "absent_sortie.toml",
        chemin_toml_entree=d / "absent_entree.toml",
    )
    return d / "out" / "abaque.duckdb"


def test_echec_conserve_la_derniere_base(tmp_path):
    base = _lancer_run(tmp_path)
    avant = base.read_bytes()
    with pytest.raises(ValueError, match="Type de poutre inconnu"):
        _lancer_run(tmp_path, toml=TOML.replace('type_poutre = "Solive"', 'type_poutre = "Inconnu"'))
    assert base.read_bytes() == avant  # base précédente intacte
    assert not base.with_name("abaque.duckdb.tmp").exists()  # pas de fichier temporaire oublié


def test_base_verrouillee_detectee_avant_le_calcul(tmp_path):
    """Une base ouverte ailleurs (ATTACH dans VSCodium) est refusée tout de suite, pas après 15 minutes."""
    base = _lancer_run(tmp_path)
    code = "import duckdb, sys, time; c = duckdb.connect(sys.argv[1], read_only=True); print('ok', flush=True); time.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-I", "-c", code, str(base)], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "ok"
        with pytest.raises(BaseVerrouillee, match="DETACH"):
            _lancer_run(tmp_path)
    finally:
        proc.kill()
        proc.wait()
    assert not base.with_name("abaque.duckdb.tmp").exists()


# ── Marge d'appui avec un pas de 0,1 m (erreur d'arrondi des flottants) ───────
def test_marge_appui_pas_de_0_1_sans_erreur_d_arrondi(tmp_path):
    """1,1 + 0,1 = 1,2000000000000002 : un article de 1,2 m doit rester valable pour une portée de 1,1 m."""
    stock = "id_produit;libelle;essence;b_mm;h_mm;L_max_m;classe_resistance;classe_estimee\nB1;x;Épicéa;63;175;1.2;C24;False\n"
    toml = TOML.replace("L_min_m = 2.0", "L_min_m = 1.0").replace("L_max_m = 4.0", "L_max_m = 1.3").replace(
        "pas_longueur_m = 1.0", "pas_longueur_m = 0.1"
    )
    base = _lancer_run(tmp_path, toml=toml, stock=stock)
    con = duckdb.connect(str(base), read_only=True)
    try:
        raison = dict(con.execute(
            "SELECT DISTINCT round(longueur_m, 1), verifie_raison = 'longueur_dépassée' FROM abaque WHERE id_produit = 'B1'"
        ).fetchall())
    finally:
        con.close()
    assert raison[1.1] is False  # 1,1 + 0,1 = 1,2000000000000002 ne doit pas dépasser 1,2
    assert raison[1.2] is True   # 1,2 + 0,1 = 1,3 > 1,2


# ── Réglages : pas de repli silencieux ─────────────────────────────────────────
def test_filtre_d_entree_colonne_absente_refuse():
    from abac_charpente_vectoriser.chargeur.depuis_csv import charger_depuis_dataframe

    df = pd.read_csv(io.StringIO(STOCK), sep=";")
    with pytest.raises(ValueError, match="statut_inconnu"):
        charger_depuis_dataframe(df, filtrage_colonne="statut_inconnu", filtrage_valeur="retenu")


def test_limite_de_fleche_nulle_refusee():
    from abac_charpente_vectoriser.modeles.config_calcul import ConfigCalculVect

    with pytest.raises(ValueError):
        ConfigCalculVect(id_config_calcul="t", type_poutre="Solive", usage="solive", limite_fleche_inst=0)
