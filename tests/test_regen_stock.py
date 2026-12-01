"""Tests du regen stock SAPEG sur un petit CSV synthétique (une ligne par cas métier).

Lancer : ``uv run pytest tests/test_regen_stock.py``
"""

from __future__ import annotations

from collections import Counter

import pandas as pd
import pytest
from click.testing import CliRunner

from sapeg_regen_stock.cli import cli
from sapeg_regen_stock.depot import lire_table
from sapeg_regen_stock.reglages import Section, charger_reglages
from sapeg_regen_stock.sortie import verifier_garde_fous

COLONNES = [
    "produit_code_article", "produit_libelle", "produit_categories", "produit_epaisseur",
    "produit_largeur", "produit_longueur", "produit_nom_fournisseur", "produit_unite_vente",
    "produit_commandable", "produit_logotype", "produit_statut",
]
# (id, libellé, catégories, b cm, h cm, L cm, fournisseur)
LIGNES = [
    ("A1", "Bois de charpente C24 épicéa sec 75x200 mm L.4,50 m", "CB50014", 7.5, 20, 450, "F"),
    ("A2", "Bois d'ossature épicéa traité CL2 45x145 mm L.3,00 m", "CB40013", 4.5, 14.5, 300, ""),
    ("A3", "Contrecollé douglas 80x200 mm L.6,00 m", "CB40003", 8, 20, 600, "F"),
    ("A4", "Poteau chêne QP1 150X150 mm L.3,00 m", "CB50179", 15, 15, 300, "F"),
    ("A5", "CHARP. RESINEUX JAUNE 75X200 LG 3,90M TRAITE CL2", "CB50013", 7.5, 20, 390, "F"),
    ("A6", "Bois de charpente C24 épicéa 75x200 mm", "CB50014", 7.5, 20, 0, "F"),
    ("A7", "Bois de charpente C24 épicéa 100x240 mm L.4,00 m", "CB50014", 12, 24, 400, "F"),
    ("A2", "Doublon de A2 épicéa 45x145 mm L.3,00 m", "CB40013", 4.5, 14.5, 300, "F"),
    ("A9", "Liteau épicéa 27x45 mm L.3,00 m", "CB40011", 2.7, 4.5, 300, "F"),
    ("A10", "Vis inox 5x50", "CB10005", 0, 0, 0, "F"),
]

CONFIG = """
[mappage_colonnes]
code_article  = "produit_code_article"
designation   = "produit_libelle"
famille       = "produit_categories"
disponibilite = "produit_commandable"
longueur      = "produit_longueur"
largeur       = "produit_epaisseur"
hauteur       = "produit_largeur"
fournisseur   = "produit_nom_fournisseur"

[essences]
couvertes = ["Épicéa", "Douglas", "Chêne", "Pin"]

[controles]
{controles}

[sortie]
base = "{base}"
export_csv = {export_csv}

[[profil]]
nom = "bois"
sortie = "{sortie}"
branches_incluses = ["CB30001", "CB30002", "CB50179"]
branches_exclues = ["CB40011"]
unites_vente_acceptees = ["u"]
identifiant = ["b_mm", "h_mm", "classe_resistance", "L_max_m"]

  [[profil.attribut]]
  source = "dimensions"

  [[profil.attribut]]
  source = "classe_resistance"
  inclure_estimee = true
  classe_defaut = "C18"
    [profil.attribut.classes_par_categorie]
    CB40003 = "GT24"
    [profil.attribut.classes_essence_qualite]
    "chene|QP1" = "D24"

  [[profil.attribut]]
  source = "controle_libelle"

  [[profil.attribut]]
  source = "essence"
"""


@pytest.fixture
def espace(tmp_path):
    lignes = [
        [i, lib, cat, b, h, L, f, "u", 1, "ok_stocke", 1] for i, lib, cat, b, h, L, f in LIGNES
    ]
    csv = tmp_path / "ALL_PRODUIT_test.csv"
    pd.DataFrame(lignes, columns=COLONNES).to_csv(csv, sep="|", encoding="latin-1", index=False)
    sortie = tmp_path / "res" / "stock.csv"  # chemin d'EXPORT CSV (utilisé seulement si export_csv)
    base = tmp_path / "res" / "stock.duckdb"
    return tmp_path, csv, sortie, base


def _config(espace, controles: str = "", export_csv: bool = False) -> object:
    tmp, _, sortie, base = espace
    cfg = tmp / "configs_regen.toml"
    cfg.write_text(
        CONFIG.format(
            controles=controles,
            sortie=sortie.as_posix(),
            base=base.as_posix(),
            export_csv=str(export_csv).lower(),
        ),
        encoding="utf-8",
    )
    return cfg


def _lancer(espace, *args, controles: str = "", export_csv: bool = False):
    _, csv, _, _ = espace
    cfg = _config(espace, controles, export_csv)
    return CliRunner().invoke(cli, ["regenerer", "-s", str(csv), "-c", str(cfg), *args])


def _table(espace, nom: str) -> pd.DataFrame | None:
    """Table de la base du regen (None si la base ou la table n'existe pas)."""
    try:
        return lire_table(espace[3], nom)
    except (FileNotFoundError, ValueError):
        return None


def _stock(espace) -> pd.DataFrame:
    return _table(espace, "article_bois").astype(str).set_index("id_produit")


def test_regles_metier(espace):
    r = _lancer(espace)
    assert r.exit_code == 0, r.output
    s = _stock(espace)
    assert set(s.index) == {"A1", "A2", "A3", "A4", "A5"}
    assert (s.loc["A1", "classe_resistance"], s.loc["A1", "classe_estimee"]) == ("C24", "False")
    assert (s.loc["A2", "classe_resistance"], s.loc["A2", "classe_estimee"]) == ("C18", "True")
    assert s.loc["A3", "classe_resistance"] == "GT24" and s.loc["A3", "essence"] == "Douglas"
    assert s.loc["A4", "classe_resistance"] == "D24" and s.loc["A4", "essence"] == "Chêne"
    assert float(s.loc["A1", "b_mm"]) == 75 and float(s.loc["A1", "L_max_m"]) == 4.5


def test_ecriture_dans_la_base_sans_csv_par_defaut(espace):
    """Le regen écrit dans SA base ; aucun CSV sans export_csv."""
    assert _lancer(espace).exit_code == 0
    assert espace[3].exists()
    assert not espace[2].exists()
    assert not list(espace[2].parent.glob("*.csv"))
    meta = _table(espace, "execution")
    assert len(meta) == 1 and meta.loc[0, "fichier_source"] == "ALL_PRODUIT_test.csv" and meta.loc[0, "statut"] == "ok"


def test_rejets_comptes_par_cause(espace):
    _lancer(espace)
    rejets = _table(espace, "rapport_rejets")
    rejets = rejets[rejets.profil == "bois"]
    causes = dict(zip(rejets.id_produit, rejets.cause))
    assert causes["A6"] == "dimensions_nulles"
    assert causes["A7"] == "dimensions_incoherentes_libelle"
    assert causes["A9"] == "branche_exclue"
    assert list(rejets.cause).count("id_produit_en_double") == 1


def test_cellule_vide_pas_de_nan(espace):
    _lancer(espace)
    assert _stock(espace).loc["A2", "fournisseur"] == ""
    assert "nan" not in _stock(espace).fournisseur.tolist()


def test_essence_lue_dans_la_categorie(espace):
    """« RESINEUX JAUNE » ne dit pas l'essence : la catégorie « Epicéa non Sec » la donne."""
    _lancer(espace)
    assert _stock(espace).loc["A5", "essence"] == "Épicéa"


def test_strict_en_ligne_de_commande(espace):
    """On force une cause bloquante : aucun stock n'est écrit (les rapports le sont)."""
    r = _lancer(espace, "--strict", controles='causes_bloquantes = ["dimensions_incoherentes_libelle"]')
    assert r.exit_code == 3
    assert _table(espace, "article_bois") is None
    assert _table(espace, "rapport_rejets") is not None  # rapports toujours écrits


def test_garde_fou_ne_ecrase_pas_le_stock(espace):
    assert _lancer(espace).exit_code == 0
    avant = _stock(espace)
    r = _lancer(espace, controles="produits_charges_min = 100")
    assert r.exit_code == 3
    pd.testing.assert_frame_equal(_stock(espace), avant)  # stock précédent intact


def test_export_csv_a_la_demande(espace):
    """export_csv = true écrit le CSV du stock ; son contenu est celui de la table."""
    assert _lancer(espace, export_csv=True).exit_code == 0
    exporte = pd.read_csv(espace[2], sep=";", dtype=str, keep_default_na=False).set_index("id_produit")
    assert set(exporte.index) == {"A1", "A2", "A3", "A4", "A5"}
    assert exporte.loc["A3", "classe_resistance"] == "GT24"


def test_commande_exporter_plus_tard(espace, tmp_path):
    """Sans export au calcul : la commande « exporter » écrit les CSV depuis la base."""
    assert _lancer(espace).exit_code == 0
    dossier = tmp_path / "export"
    r = CliRunner().invoke(
        cli, ["exporter", "-b", str(espace[3]), "-d", str(dossier), "-t", "article_bois"]
    )
    assert r.exit_code == 0, r.output
    exporte = pd.read_csv(dossier / "article_bois.csv", sep=";", dtype=str, keep_default_na=False)
    assert set(exporte.id_produit) == {"A1", "A2", "A3", "A4", "A5"}
    # sans --table : toutes les tables du regen
    r = CliRunner().invoke(cli, ["exporter", "-b", str(espace[3]), "-d", str(dossier)])
    assert r.exit_code == 0 and (dossier / "execution.csv").exists() and (dossier / "rapport_bilan.csv").exists()


def test_deuxieme_regen_ecart_avec_le_precedent(espace):
    """Un second passage compare au stock précédent de la base (table regen_diff_*)."""
    _lancer(espace)
    _lancer(espace)
    diff = _table(espace, "rapport_diff")
    assert diff is not None and len(diff) == 0  # rien n'a changé


def test_exclusions_config_hors_total_des_rejets():
    ctrl = Section(produits_charges_min=0, rejet_total_max_pct=10.0, rejet_max_pct={})
    bilan = Counter(dans_perimetre=10, produits_charges=4, branche_exclue=6)
    assert verifier_garde_fous(bilan, ctrl) == []
    bilan = Counter(dans_perimetre=10, produits_charges=4, dimensions_nulles=2)
    assert len(verifier_garde_fous(bilan, ctrl)) == 1


def test_config_invalide_signalee(espace):
    cfg = _config(espace)
    cfg.write_text(cfg.read_text(encoding="utf-8") + "\n[inconnue]\nx = 1\n", encoding="utf-8")
    with pytest.raises(Exception):
        charger_reglages(cfg, None)


def test_base_verrouillee_message_clair(espace):
    """Une base ouverte ailleurs (ex. ATTACH dans VSCodium) : échec immédiat, code 4, message explicite."""
    import subprocess
    import sys

    from sapeg_regen_stock.depot import BaseVerrouillee, ouvrir

    espace[3].parent.mkdir(parents=True, exist_ok=True)
    code = "import duckdb, sys, time; c = duckdb.connect(sys.argv[1]); print('ok', flush=True); time.sleep(60)"
    proc = subprocess.Popen([sys.executable, "-I", "-c", code, str(espace[3])], stdout=subprocess.PIPE, text=True)
    try:
        assert proc.stdout.readline().strip() == "ok"
        with pytest.raises(BaseVerrouillee, match="(?s)verrouillée.*DETACH"):
            ouvrir(espace[3])
        r = _lancer(espace)
        assert r.exit_code == 4  # arrêt immédiat, avant tout traitement
    finally:
        proc.kill()
        proc.wait()
    assert _table(espace, "article_bois") is None  # rien n'a été écrit


FILTRE = """
[[filtre]]
nom = "gros"
sortie = "{sortie}"
profil = "bois"

  [[filtre.regles]]
  type = "plage"
  champ = "b_mm"
  min = 70
"""


def _lancer_avec_filtre(espace):
    tmp = espace[0]
    filtres = tmp / "configs_filtre_regen.toml"
    filtres.write_text(FILTRE.format(sortie=(tmp / "res" / "gros.csv").as_posix()), encoding="utf-8")
    return _lancer(espace, "-f", str(filtres))


def test_filtre_en_vues_pas_en_copies(espace):
    """Un filtre est une vue sur l'article (une seule copie des données) + un verdict dans filtre_resultat."""
    r = _lancer_avec_filtre(espace)
    assert r.exit_code == 0, r.output
    retenus = _table(espace, "vue_gros")
    assert set(retenus.id_produit) == {"A1", "A3", "A4", "A5"}  # b >= 70 mm
    assert "statut_filtre" not in retenus.columns  # la vue ne contient que des retenus
    exclus = _table(espace, "vue_gros_exclus")
    assert list(exclus.id_produit) == ["A2"] and "b_mm>=70" in exclus.regle_violee.iloc[0]
    verdict = _table(espace, "filtre_resultat")
    assert dict(zip(verdict.id_produit, verdict.statut)) == {"A1": "retenu", "A3": "retenu", "A4": "retenu",
                                                              "A5": "retenu", "A2": "exclu"}
    assert _table(espace, "stock_gros") is None  # plus de table copiée


def test_categories_en_liste_et_types(espace):
    """categories est une liste de codes (VARCHAR[]), disponible un booléen ; l'export CSV les rejoint par « @ »."""
    import duckdb

    assert _lancer(espace).exit_code == 0
    con = duckdb.connect(str(espace[3]), read_only=True)
    try:
        types = dict(con.execute("SELECT column_name, data_type FROM information_schema.columns "
                                 "WHERE table_name = 'article_bois'").fetchall())
    finally:
        con.close()
    assert types["categories"] == "VARCHAR[]"
    assert types["disponible"] == "BOOLEAN" and types["classe_estimee"] == "BOOLEAN"
    assert types["b_mm"] == "DOUBLE" and types["id_produit"] == "VARCHAR"
    a1 = _table(espace, "article_bois").set_index("id_produit").loc["A1"]
    assert list(a1["categories"]) == ["CB50014"]


def test_historique_des_executions(espace):
    """Chaque exécution ajoute une ligne à `execution`, y compris une exécution bloquée par un garde-fou."""
    assert _lancer(espace).exit_code == 0
    assert _lancer(espace).exit_code == 0
    assert _lancer(espace, controles="produits_charges_min = 100").exit_code == 3
    histo = _table(espace, "execution")
    assert list(histo.statut) == ["ok", "ok", "bloque"]
    assert "produits chargés" in histo.loc[2, "violations"]


def test_anciennes_tables_supprimees(espace):
    """Les tables de l'ancienne organisation (stock_enrichi_*, regen_*) disparaissent au premier regen."""
    import duckdb

    espace[3].parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(espace[3]))
    con.execute("CREATE TABLE stock_enrichi_bois AS SELECT 'ANCIEN' AS id_produit")
    con.execute("CREATE TABLE regen_meta AS SELECT 1 AS x")
    con.close()
    assert _lancer(espace).exit_code == 0
    assert _table(espace, "stock_enrichi_bois") is None and _table(espace, "regen_meta") is None
    assert _table(espace, "article_bois") is not None
