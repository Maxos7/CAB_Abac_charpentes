"""Sorties du moteur : base DuckDB, ids uniques, dédoublonnage par section, classe estimée, vues CSV."""

from __future__ import annotations

from pathlib import Path

import duckdb
import pandas as pd
import pytest

from abac_charpente_vectoriser.moteur_vect import regenerer_vues, run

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
ordre_classes_resistance = ["C18", "C24"]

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


def test_indice_de_classement_borne(df):
    assert df["indice_de_classement"].between(0, 1).all()
    # section la plus fine (63x175) mieux classée que la plus grosse (75x200), à longueur égale
    a2 = df[(df.id_produit.astype(str) == "A2") & (df.longueur_m == 2.0)]["indice_de_classement"].min()
    a3 = df[(df.id_produit.astype(str) == "A3") & (df.longueur_m == 2.0)]["indice_de_classement"].min()
    assert a2 < a3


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
