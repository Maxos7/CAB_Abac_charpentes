"""Tests du regen stock SAPEG sur un petit CSV synthétique (une ligne par cas métier).

Lancer : ``uv run pytest tests/test_regen_stock.py``
"""

from __future__ import annotations

from collections import Counter

import pandas as pd
import pytest
from click.testing import CliRunner

from sapeg_regen_stock.cli import cli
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
    sortie = tmp_path / "res" / "stock.csv"
    return tmp_path, csv, sortie


def _config(espace, controles: str = "") -> object:
    tmp, _, sortie = espace
    cfg = tmp / "configs_regen.toml"
    cfg.write_text(CONFIG.format(controles=controles, sortie=sortie.as_posix()), encoding="utf-8")
    return cfg


def _lancer(espace, *args, controles: str = ""):
    _, csv, _ = espace
    cfg = _config(espace, controles)
    return CliRunner().invoke(cli, ["regenerer", "-s", str(csv), "-c", str(cfg), *args])


def _stock(espace) -> pd.DataFrame:
    return pd.read_csv(espace[2], sep=";", dtype=str, keep_default_na=False).set_index("id_produit")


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


def test_rejets_comptes_par_cause(espace):
    _lancer(espace)
    rejets = pd.read_csv(espace[2].parent / "rejets_regen_bois.csv", sep=";", dtype=str)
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
    """A5 passe par la catégorie, mais A7/A6 etc. ne sont pas bloquants ; on force une cause bloquante."""
    r = _lancer(espace, "--strict", controles='causes_bloquantes = ["dimensions_incoherentes_libelle"]')
    assert r.exit_code == 3
    assert not espace[2].exists()  # aucun stock écrit


def test_garde_fou_ne_ecrase_pas_le_stock(espace):
    espace[2].parent.mkdir(parents=True)
    espace[2].write_text("id_produit\nANCIEN\n", encoding="utf-8")
    r = _lancer(espace, controles="produits_charges_min = 100")
    assert r.exit_code == 3
    assert espace[2].read_text(encoding="utf-8") == "id_produit\nANCIEN\n"
    assert not list(espace[2].parent.glob("*.tmp"))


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
