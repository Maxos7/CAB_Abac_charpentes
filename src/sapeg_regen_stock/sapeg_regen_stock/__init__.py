"""API publique du paquet sapeg_regen_stock.

Exports principaux :
    run()                  : pipeline complet (écrit dans la base DuckDB)
    lire_table()           : lit une table du regen (ex. le stock filtré) dans la base
    charger_reglages()     : lecture + validation stricte des TOML (réglages par défaut + configs)
    Reglages / ConfigError : réglages validés / erreur de configuration
    detecter_fichier_stock : détection auto du CSV stock le plus récent
    Profil                 : profil d'article (famille d'articles)
    ProduitExclu           : produit écarté par un filtre
    ConfigFiltre, Regle*   : filtres de sortie

IMPORTANT : ce paquet n'importe PAS abac_charpente_vectoriser (Constitution IV — couplage faible).
"""

__version__ = "0.1.0"

from sapeg_regen_stock.chargeur import detecter_fichier_stock
from sapeg_regen_stock.depot import BaseVerrouillee, Depot, lire_table, table_article, vue_filtre, vue_filtre_exclus
from sapeg_regen_stock.filtres import (
    ConfigFiltre,
    ProduitExclu,
    RegleEgal,
    RegleFiltre,
    RegleListe,
    RegleNonNul,
    ReglePlage,
)
from sapeg_regen_stock.pipeline import run
from sapeg_regen_stock.reglages import ConfigError, Profil, Reglages, charger_reglages

__all__ = [
    "run",
    "lire_table",
    "Depot",
    "BaseVerrouillee",
    "table_article",
    "vue_filtre",
    "vue_filtre_exclus",
    "charger_reglages",
    "Reglages",
    "ConfigError",
    "detecter_fichier_stock",
    "ProduitExclu",
    "RegleFiltre",
    "RegleEgal",
    "ReglePlage",
    "RegleListe",
    "RegleNonNul",
    "ConfigFiltre",
    "Profil",
]
