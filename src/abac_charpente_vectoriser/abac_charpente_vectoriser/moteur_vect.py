"""
moteur_vect
===========
Point d'entrée du pipeline de calcul EC5 vectorisé (``abac-vect``).

Déroulement de ``run`` :
1. Stock : régénéré par ``sapeg_regen_stock`` dans sa base ``<sortie>/stock.duckdb`` puis lu par la vue
   du filtre demandé (``--filtre``), ou fourni directement en CSV (``--stock``, sans régénération)
2. Chargement des matériaux ; regroupement en **sections distinctes** (le calcul ne dépend que de la section)
3. Pour chaque ``[[config_calcul]]`` du TOML, puis chaque combinaison du produit cartésien des paramètres
   multi-valués : combinaisons EC0 → charges (p1) → espace tenseur (p2) → vérifications ELU (p3) et ELS (p4)
4. Résultats écrits par blocs dans ``<sortie>/abaque.duckdb`` ; vue ``abaque`` (longueur max des articles,
   indice de classement) puis vues de sortie du TOML (CSV seulement pour celles qui portent ``csv = true``)

Le fichier TOML est **externe** au package ; il peut contenir plusieurs sections ``[[config_calcul]]``,
chacune indépendante avec ses propres filtres et paramètres.

Usage CLI :
    abac-vect --toml-calcul configs_calcul_vect.toml                     # stock régénéré depuis le répertoire courant
    abac-vect --toml-calcul configs_calcul_vect.toml --source /dossier   # export SAPEG ailleurs
    abac-vect --toml-calcul configs_calcul_vect.toml --stock stock.csv   # CSV direct, sans régénération
    abac-vect --vues-seulement                                          # régénère les vues sans recalcul

Usage Python :
    from abac_charpente_vectoriser.moteur_vect import run
    run(chemin_toml=Path("configs_calcul_vect.toml"))
"""

from __future__ import annotations

import dataclasses
import itertools
import sys
from pathlib import Path

import numpy as np
import pandas as pd

from .chargeur.depuis_csv import charger_depuis_dataframe
from .chargeur.filtre import appliquer_filtres
from .ec0.combinaisons import generer_combinaisons
from .modeles.config_calcul import ConfigCalculVect
from .modeles.config_materiau import ConfigMatériauVect
from .outils import lire_toml, scalaire
from .pipeline.p1_charges import calculer_charges_caracteristiques
from .pipeline.p2_combinaison import construire_espace
from .pipeline.p3_elu import verifier_elu
from .pipeline.p4_els import verifier_els
from .sortie.abaque_complet import construire_resultats, ligne_config
from .sortie.base_duck import BaseAbaque, BaseVerrouillee, creer_vue_abaque
from .sortie.vues import appliquer_vues_depuis_toml, exporter_abaque_csv
from .types_poutre import TYPES_POUTRE


def _configurer_loguru(verbose: bool) -> None:
    """Configure loguru : INFO par défaut, DEBUG si verbose.

    Supprime le handler par défaut de loguru et en installe un nouveau avec
    un format adapté au niveau demandé.

    Parameters
    ----------
    verbose:
        Si True, active le niveau DEBUG (détail des calculs par combo).
        Si False, niveau INFO (progression générale du pipeline).
    """
    from loguru import logger

    logger.remove()
    if verbose:
        logger.add(
            sys.stderr,
            level="DEBUG",
            colorize=None,
            format=(
                "<green>{time:HH:mm:ss}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan> | "
                "<level>{message}</level>"
            ),
        )
    else:
        logger.add(
            sys.stderr,
            level="INFO",
            colorize=None,
            format=(
                "<green>{time:YYYY-MM-DD HH:mm:ss.SSS}</green> | "
                "<level>{level: <8}</level> | "
                "<cyan>{name}</cyan>:<cyan>{function}</cyan>:<cyan>{line}</cyan> | "
                "<level>{message}</level>"
            ),
        )


# Abréviations pour construire les IDs de combinaisons uniques : TOUS les champs multi-valués
# (ceux développés par ``_developper_produit_cartesien``) y figurent, sinon deux combinaisons
# différentes porteraient le même ``id_config_calcul``.
_ABBREV_COMBO: dict[str, str] = {
    "L_min_m": "Lmin",
    "L_max_m": "Lmax",
    "pente_deg": "P",
    "entraxe_m": "E",
    "classe_service": "CS",
    "g_k_kNm2": "G",
    "g2_k_kNm2": "G2",
    "q_k_kNm2": "Q",
    "s_k_kNm2": "S",
    "w_k_kNm2": "W",
    "longueur_appui_mm": "La",
    "k_c90": "kc90",
    "altitude_m": "Alt",
}


def _formater_valeur_id(val: object) -> str:
    """Valeur numérique compacte pour un identifiant (``4.0`` → ``4``, ``0.218`` → ``0.218``)."""
    return f"{val:g}" if isinstance(val, (int, float)) else str(val)


def _dedupliquer_sections(
    materiaux: list[ConfigMatériauVect],
) -> tuple[list[ConfigMatériauVect], list[int]]:
    """Regroupe les articles de même section/classe : le calcul ne dépend pas de l'article.

    Deux articles qui ne diffèrent que par ``id_produit``, ``libelle``, ``essence`` ou
    ``classe_estimee`` donnent exactement les mêmes taux. On ne calcule que les sections distinctes.

    Returns
    -------
    tuple
        ``(uniques, idx_unique)`` : ``idx_unique[i]`` est l'indice dans ``uniques`` de l'article ``i``.
    """
    index: dict[ConfigMatériauVect, int] = {}
    uniques: list[ConfigMatériauVect] = []
    idx_unique: list[int] = []
    for m in materiaux:
        cle = dataclasses.replace(m, id_produit="", libelle="", essence="", classe_estimee=False)
        if cle not in index:
            index[cle] = len(uniques)
            uniques.append(cle)
        idx_unique.append(index[cle])
    return uniques, idx_unique


def _longueurs_max_articles(
    stock: pd.DataFrame,
    mappage_colonnes: dict[str, str],
    materiaux: list[ConfigMatériauVect],
) -> list[float | None]:
    """Longueur commerciale max de chaque article, lue dans le stock (jointure en sortie uniquement).

    La valeur ``L_max_m`` du stock n'entre jamais dans le calcul. Jointure sur ``id_produit`` (article
    exact) ; à défaut, repli sur l'identifiant ``classe_b×h`` (maximum par section). ``None`` si inconnue.
    Pas de repli silencieux : une erreur de lecture arrête le calcul (sinon ``longueur_dépassée``
    ne serait pas appliqué).
    """
    from loguru import logger

    df: pd.DataFrame = stock.copy()
    if mappage_colonnes:
        df = df.rename(columns={v: k for k, v in mappage_colonnes.items() if v != k})
    if "L_max_m" not in df.columns:
        return [None] * len(materiaux)

    if "id_produit" in df.columns:
        df["id_produit"] = df["id_produit"].fillna("").astype(str)  # même cast que le chargeur
        table: dict[str, float] = (
            df[["id_produit", "L_max_m"]].dropna(subset=["L_max_m"])
            .drop_duplicates("id_produit").set_index("id_produit")["L_max_m"].astype(float).to_dict()
        )
        logger.info("longueur_max_article_m lue depuis le stock (jointure id_produit)")
        return [table.get(m.id_produit) for m in materiaux]

    if {"classe_resistance", "b_mm", "h_mm"}.issubset(df.columns):
        d = df.dropna(subset=["b_mm", "h_mm", "L_max_m"]).copy()
        d["_id"] = (
            d["classe_resistance"].astype(str) + "_" + d["b_mm"].astype(float).astype(int).astype(str)
            + "x" + d["h_mm"].astype(float).astype(int).astype(str)
        )  # même convention que ConfigMatériauVect.__post_init__
        table = d.groupby("_id")["L_max_m"].max().astype(float).to_dict()
        logger.info("longueur_max_article_m lue depuis le stock (jointure id_config_materiau reconstruit)")
        return [table.get(m.id_config_materiau) for m in materiaux]

    logger.warning(
        "Enrichissement L_max_m ignoré : colonnes id_produit / b_mm / h_mm / classe_resistance "
        "absentes du stock"
    )
    return [None] * len(materiaux)


def _developper_produit_cartesien(config_dict: dict) -> list[dict]:
    """Développe les champs multi-valués en produit cartésien de configs scalaires.

    Les champs de type ``list`` sont développés. Les scalaires sont conservés.

    Parameters
    ----------
    config_dict:
        Dictionnaire d'une ``ConfigCalculVect`` brut depuis le TOML.

    Returns
    -------
    list[dict]
        Liste de dictionnaires avec uniquement des valeurs scalaires.
    """
    # Champs multi-valués (scalar ou list) — exclure les champs non-numériques
    champs_multi: list[str] = [
        "L_min_m",
        "L_max_m",
        "pente_deg",
        "entraxe_m",
        "classe_service",
        "g_k_kNm2",
        "g2_k_kNm2",
        "q_k_kNm2",
        "s_k_kNm2",
        "w_k_kNm2",
        "longueur_appui_mm",
        "k_c90",
        "altitude_m",
    ]

    listes: dict[str, list] = {}
    scalaires: dict[str, object] = {}
    for k, v in config_dict.items():
        if k in champs_multi and isinstance(v, list):
            listes[k] = list(dict.fromkeys(v))  # doublons retirés (ordre conservé)
        else:
            scalaires[k] = v

    if not listes:
        return [config_dict]

    combinaisons: list[tuple] = list(itertools.product(*listes.values()))
    cles: list[str] = list(listes.keys())

    resultats: list[dict] = []
    for combo in combinaisons:
        d: dict = dict(scalaires)
        for cle, val in zip(cles, combo):
            d[cle] = val
        resultats.append(d)

    return resultats


def _regenerer_stock(
    chemin_source: Path,
    chemin_sortie: Path,
    chemin_filtres: Path = Path("configs_filtre_regen.toml"),
    nom_filtre: str = "charpente",
    chemin_regen: Path = Path("configs_regen.toml"),
) -> tuple[pd.DataFrame, dict]:
    """Appelle ``sapeg_regen_stock`` : le stock est écrit dans la base PROPRE au regen, puis lu pour le calcul.

    Utilise les MÊMES réglages que la commande ``sapeg-regen-stock`` (``configs_regen.toml`` et
    ``configs_filtre_regen.toml``) : le stock est identique quel que soit le point d'entrée. La base du regen
    est ``<chemin_sortie>/stock.duckdb`` ; le calcul la lit en lecture seule, par le filtre ``nom_filtre``
    (vue ``vue_<filtre>`` : articles retenus), puis en copie le contenu dans sa propre base.

    Parameters
    ----------
    chemin_source:
        Répertoire contenant ``ALL_PRODUIT_*.csv`` (ou chemin direct du fichier).
    chemin_sortie:
        Répertoire de sortie — ``stock.duckdb`` y sera écrit.
    chemin_filtres:
        Chemin vers ``configs_filtre_regen.toml``. Défaut : ``./configs_filtre_regen.toml``.
    nom_filtre:
        Nom du filtre à utiliser comme stock de calcul. Défaut : ``"charpente"``.
        Si aucun filtre n'est défini dans le TOML, le stock enrichi du premier profil est utilisé.
    chemin_regen:
        Chemin vers ``configs_regen.toml`` (réglages et profils). Défaut : ``./configs_regen.toml``.

    Returns
    -------
    tuple[pd.DataFrame, dict]
        Le stock (lignes retenues et exclues du filtre) et son origine (base, table, empreintes, date).

    Raises
    ------
    sapeg_regen_stock.ConfigError
        Si les TOML de regen sont invalides (toutes les erreurs sont listées).
    """
    from loguru import logger
    import sapeg_regen_stock

    base: Path = chemin_sortie / "stock.duckdb"
    reglages = sapeg_regen_stock.charger_reglages(chemin_regen, chemin_filtres)

    logger.info(f"Régénération stock depuis : {chemin_source} -> {base}")
    tables: dict[str, str] = sapeg_regen_stock.run(chemin_source, reglages, base=base)

    if nom_filtre in tables:
        table: str = tables[nom_filtre]
        logger.info(f"Stock filtré '{nom_filtre}' : vue {table}")
    else:
        if reglages.filtres:
            raise ValueError(
                f"Filtre '{nom_filtre}' introuvable dans configs_filtre_regen.toml "
                f"(filtres disponibles : {list(tables)})"
            )
        table = sapeg_regen_stock.table_article(reglages.profils[0].nom)
        logger.info(f"Stock enrichi : table {table}")

    try:
        stock: pd.DataFrame = sapeg_regen_stock.lire_table(base, table)
        historique: pd.DataFrame = sapeg_regen_stock.lire_table(base, "execution")
    except sapeg_regen_stock.BaseVerrouillee as e:
        raise BaseVerrouillee(str(e)) from e
    meta = historique[historique["statut"] == "ok"].sort_values("date_utc").iloc[-1]  # dernière exécution réussie
    origine: dict = {
        "source": "regen",
        "base_stock": str(base),
        "table": table,
        "filtre": nom_filtre if nom_filtre in tables else "",
        **{k: meta[k] for k in ("date_utc", "fichier_source", "empreinte_source", "empreinte_config")},
    }
    return stock, origine


def _lire_entree(chemin_toml_entree: Path) -> dict:
    """Options d'ingestion du stock (``configs_entree_vect.toml``), prêtes pour ``charger_depuis_dataframe``.

    Fichier absent : colonnes utilisées telles quelles, filtrage sur ``classe_resistance`` non nulle.
    """
    from loguru import logger

    if not chemin_toml_entree.exists():
        logger.debug(
            f"configs_entree_vect.toml introuvable ({chemin_toml_entree}) "
            f"— colonnes CSV utilisées telles quelles, filtrage sur classe_resistance"
        )
        return {}
    toml_entree: dict = lire_toml(chemin_toml_entree)
    mappage: dict[str, str] = toml_entree.get("mappage_colonnes", {})
    filtrage: dict = toml_entree.get("filtrage", {})
    section: dict = toml_entree.get("section", {})
    if mappage:
        logger.info(f"Mappage colonnes : {len(mappage)} entrée(s) ({chemin_toml_entree})")
    if filtrage.get("colonne"):
        logger.info(f"Filtrage CSV : {filtrage['colonne']!r} == {filtrage.get('valeur')!r}")
    return {
        "mappage_colonnes": mappage or None,
        "filtrage_colonne": filtrage.get("colonne") or None,
        "filtrage_valeur": filtrage.get("valeur") or None,
        "section_colonne_forme": section.get("colonne_forme") or None,
        "section_colonne_diametre": section.get("colonne_diametre") or None,
    }


def _charger_stock(
    chemin_stock: Path | None,
    chemin_source: Path,
    chemin_sortie: Path,
    chemin_filtres: Path,
    nom_filtre: str,
    chemin_toml_regen: Path,
) -> tuple[pd.DataFrame, dict]:
    """Stock du calcul et son origine : CSV direct, ou regen (base ``stock.duckdb``) puis lecture de la vue du filtre."""
    from loguru import logger

    if chemin_stock is not None:
        logger.info(f"Stock direct : {chemin_stock}")
        return (
            pd.read_csv(chemin_stock, sep=";", comment="#", low_memory=False),
            {"source": "csv", "chemin": str(chemin_stock)},
        )
    return _regenerer_stock(chemin_source, chemin_sortie, chemin_filtres, nom_filtre, chemin_toml_regen)


def _id_combinaison(id_base: str, cfg_brut: dict, combo: dict) -> str:
    """Identifiant d'une combinaison : id de la config + valeur de TOUS les champs multi-valués."""
    suffixes: list[str] = [
        f"{abrev}{_formater_valeur_id(combo[champ])}"
        for champ, abrev in _ABBREV_COMBO.items()
        if isinstance(cfg_brut.get(champ), list) and combo.get(champ) is not None
    ]
    return f"{id_base}_{'_'.join(suffixes)}" if suffixes else id_base


def _journaliser_detail(
    id_unique: str,
    charges_k: dict,
    longueurs_m: np.ndarray,
    materiaux: list[ConfigMatériauVect],
    taux_elu: dict[str, np.ndarray],
    taux_els: dict[str, np.ndarray],
) -> None:
    """Détail DEBUG (``--verbose``) : charges et taux maximaux par vérification."""
    from loguru import logger

    logger.debug(f"    ── {id_unique} ──")
    logger.debug(
        f"    Charges (kN/m) : "
        f"G_pp={float(np.mean(charges_k['g_pp_kNm'])):.3f}  G={charges_k['g_kNm']:.3f}  "
        f"G2={charges_k['g2_kNm']:.3f}  Q={charges_k['q_kNm']:.3f}  "
        f"S={charges_k['s_kNm']:.3f}  W={charges_k['w_kNm']:.3f}"
    )
    logger.debug(
        f"    Longueurs : {longueurs_m[0]:.2f}→{longueurs_m[-1]:.2f} m  "
        f"({len(longueurs_m)} pts)  |  {len(materiaux)} matériaux"
    )
    for titre, taux in (("ELU", taux_elu), ("ELS", taux_els)):
        logger.debug(f"    {titre} — taux max (toutes L, tous matériaux) :")
        for id_v, taux_arr in sorted(taux.items(), key=lambda x: -float(x[1].max())):
            idx = np.unravel_index(int(np.argmax(taux_arr)), taux_arr.shape)
            logger.debug(
                f"      {id_v:<28} max={float(taux_arr.max()):.3f}"
                f"  @ L={longueurs_m[idx[0]]:.2f}m  mat={materiaux[idx[1]].id_config_materiau}"
            )


def _calculer_combinaison(
    config: ConfigCalculVect,
    materiaux: list[ConfigMatériauVect],
    ids_section: np.ndarray,
) -> tuple[pd.DataFrame, dict]:
    """Calcule une combinaison de paramètres scalaires : (résultats, ligne de config) prêts pour la base."""
    if config.type_poutre not in TYPES_POUTRE:
        raise ValueError(
            f"Type de poutre inconnu : '{config.type_poutre}'. "
            f"Types disponibles : {list(TYPES_POUTRE.keys())}"
        )
    type_poutre = TYPES_POUTRE[config.type_poutre](config)

    pas: float = float(config.pas_longueur_m)
    longueurs_m: np.ndarray = np.arange(
        scalaire(config.L_min_m), scalaire(config.L_max_m) + pas / 2, pas
    )
    combinaisons = generer_combinaisons(config)
    charges_k = calculer_charges_caracteristiques(config, materiaux, type_poutre)
    espace = construire_espace(longueurs_m, combinaisons, materiaux, config, type_poutre, charges_k)

    taux_elu, combo_elu, valeur_elu = verifier_elu(espace)
    taux_els, combo_els, valeur_els = verifier_els(espace)
    _journaliser_detail(config.id_config_calcul, charges_k, longueurs_m, materiaux, taux_elu, taux_els)

    resultats = construire_resultats(
        longueurs_m, ids_section, taux_elu, taux_els, combo_elu, combo_els, valeur_elu, valeur_els
    )
    return resultats, ligne_config(config, espace)


def _calculer_configs(
    base: BaseAbaque,
    configs_brutes: list[dict],
    tous_materiaux: list[ConfigMatériauVect],
    sections: list[ConfigMatériauVect],
    section_de_article: list[int],
) -> dict[str, list[int]]:
    """Calcule toutes les ``[[config_calcul]]`` et écrit les résultats dans la base.

    Le calcul ne dépend que de la section : chaque configuration calcule les sections distinctes de ses
    articles ; chaque article y renvoie par ``section_de_article``. Retourne le périmètre de chaque
    configuration : ``{id_config_calcul: [indices d'articles retenus]}``.
    """
    from loguru import logger

    pos_article: dict[int, int] = {id(m): i for i, m in enumerate(tous_materiaux)}
    perimetres: dict[str, list[int]] = {}
    ids_vus: set[str] = set()  # unicité des id_config_calcul développés

    for cfg_brut in configs_brutes:
        config_base: ConfigCalculVect = ConfigCalculVect(**cfg_brut)
        id_base: str = config_base.id_config_calcul
        logger.info(f"Config : {id_base} — type {config_base.type_poutre}")

        retenus = appliquer_filtres(tous_materiaux, config_base.filtres)
        if not retenus:
            logger.warning(f"  Aucun matériau après filtrage pour {id_base}")
            continue
        logger.info(f"  {len(retenus)} matériaux retenus après filtrage")
        if id_base in perimetres:
            raise ValueError(f"id_config_calcul en double dans le TOML : '{id_base}'")
        ids_articles: list[int] = [pos_article[id(m)] for m in retenus]
        perimetres[id_base] = ids_articles
        ids_sec: list[int] = list(dict.fromkeys(section_de_article[i] for i in ids_articles))
        materiaux_calcul = [sections[i] for i in ids_sec]
        logger.info(f"  {len(materiaux_calcul)} sections distinctes à calculer")

        # Développement produit cartésien (hors filtres)
        combos_scalaires: list[dict] = _developper_produit_cartesien(
            {k: v for k, v in cfg_brut.items() if k != "filtres"}
        )
        logger.info(f"  {len(combos_scalaires)} combinaisons de paramètres")

        for combo in combos_scalaires:
            config: ConfigCalculVect = ConfigCalculVect(**{**combo, "filtres": []})
            id_unique: str = _id_combinaison(id_base, cfg_brut, combo)
            if id_unique in ids_vus:
                raise ValueError(
                    f"Identifiant de combinaison en double : '{id_unique}' "
                    f"(deux [[config_calcul]] de même id_config_calcul ?)"
                )
            ids_vus.add(id_unique)
            config.id_config_calcul = id_unique  # propagé dans la base

            resultats, ligne = _calculer_combinaison(config, materiaux_calcul, np.array(ids_sec))
            base.ajouter_combinaison(resultats, ligne, id_base)
            logger.info(f"    {id_unique} → {len(resultats)} lignes")
    return perimetres


def _ecrire_sorties(
    base: BaseAbaque,
    df_stock: pd.DataFrame,
    mappage_colonnes: dict[str, str],
    tous_materiaux: list[ConfigMatériauVect],
    sections: list[ConfigMatériauVect],
    section_de_article: list[int],
    perimetres: dict[str, list[int]],
    chemin_toml_sortie: Path,
    chemin_sortie: Path,
    exporter_complet: bool,
) -> int:
    """Référentiels, vue ``abaque`` (longueur max des articles, indice de classement) et vues de sortie.

    Retourne le nombre de lignes de la vue ``abaque`` (0 si aucune combinaison n'a été calculée).
    """
    from loguru import logger

    articles: pd.DataFrame = pd.DataFrame(
        {
            "id_article": range(len(tous_materiaux)),
            "id_produit": [m.id_produit for m in tous_materiaux],
            "libelle": [m.libelle for m in tous_materiaux],
            "essence": [m.essence for m in tous_materiaux],
            "classe_estimee": [m.classe_estimee for m in tous_materiaux],
            "id_section": section_de_article,
            "longueur_max_article_m": pd.array(
                _longueurs_max_articles(df_stock, mappage_colonnes, tous_materiaux), dtype="Float64"
            ),
        }
    )
    base.ecrire_referentiels(sections, articles, perimetres)
    if "resultats" not in base._tables:
        logger.warning("Aucun résultat calculé — aucune vue produite")
        return 0

    sortie_existe: bool = chemin_toml_sortie.exists()
    config_indice: dict | None = (
        lire_toml(chemin_toml_sortie).get("indice_de_classement", {}) if sortie_existe else None
    )
    creer_vue_abaque(base.con, config_indice)
    n_lignes: int = base.con.execute("SELECT count(*) FROM abaque").fetchone()[0]
    logger.info(f"abaque.duckdb → {n_lignes} lignes dans la vue 'abaque'")

    if exporter_complet:
        exporter_abaque_csv(base.con, chemin_sortie / "abaque_complet_global.csv")
    if sortie_existe:
        appliquer_vues_depuis_toml(base.con, chemin_toml_sortie, chemin_sortie)
    else:
        logger.warning(
            f"configs_sortie_vect.toml introuvable ({chemin_toml_sortie}) — aucune vue dérivée produite"
        )
    return n_lignes


def run(
    chemin_toml: Path,
    chemin_source: Path = Path("."),
    chemin_stock: Path | None = None,
    chemin_filtres: Path = Path("configs_filtre_regen.toml"),
    nom_filtre: str = "charpente",
    chemin_sortie: Path = Path("resultats"),
    chemin_toml_sortie: Path = Path("configs_sortie_vect.toml"),
    chemin_toml_entree: Path = Path("configs_entree_vect.toml"),
    chemin_toml_regen: Path = Path("configs_regen.toml"),
    exporter_complet: bool = False,
) -> int:
    """Exécute le pipeline complet de calcul EC5 vectorisé.

    Parameters
    ----------
    chemin_toml:
        Chemin vers le fichier de configuration TOML (externe au package).
    chemin_source:
        Répertoire contenant ``ALL_PRODUIT_*.csv`` — utilisé si ``chemin_stock`` est None.
        ``sapeg_regen_stock`` détecte le fichier le plus récent et écrit le stock dans
        ``<chemin_sortie>/stock.duckdb``. Défaut : répertoire courant ``"."``.
    chemin_stock:
        Chemin direct vers un CSV stock compatible (``b_mm``, ``h_mm``, ``classe_resistance``).
        Si fourni, la régénération via ``sapeg_regen_stock`` est ignorée.
    chemin_filtres:
        Chemin vers ``configs_filtre_regen.toml`` (filtres sapeg_regen_stock).
    nom_filtre:
        Nom du filtre du regen dont la vue ``vue_<filtre>`` donne le stock de calcul. Défaut : ``"charpente"``.
    chemin_sortie:
        Répertoire de sortie : ``stock.duckdb`` (regen), ``abaque.duckdb`` (résultats) et les CSV de vues.
    chemin_toml_sortie:
        Chemin vers ``configs_sortie_vect.toml`` (indice de classement et vues de sortie).
        S'il n'existe pas, seules la base et la vue ``abaque`` sont produites.
    chemin_toml_entree:
        Chemin vers ``configs_entree_vect.toml`` (mappage des colonnes du stock, forme de section).
        S'il n'existe pas, les noms de colonnes sont utilisés tels quels.
    chemin_toml_regen:
        Chemin vers ``configs_regen.toml`` (réglages et profils du regen stock SAPEG).
    exporter_complet:
        Si True, exporte aussi la vue ``abaque`` en ``abaque_complet_global.csv`` (très volumineux :
        une ligne par article × longueur × combinaison). Défaut : non — tout est dans ``abaque.duckdb``.

    Returns
    -------
    int
        Nombre de lignes de la vue ``abaque`` (0 si aucune combinaison n'a été calculée).
    """
    from loguru import logger

    chemin_sortie.mkdir(parents=True, exist_ok=True)
    entree: dict = _lire_entree(chemin_toml_entree)
    df_stock, origine_stock = _charger_stock(
        chemin_stock, chemin_source, chemin_sortie, chemin_filtres, nom_filtre, chemin_toml_regen
    )

    logger.info(f"Lecture TOML : {chemin_toml}")
    configs_brutes: list[dict] = lire_toml(chemin_toml).get("config_calcul", [])
    if not configs_brutes:
        raise ValueError("Aucune [[config_calcul]] trouvée dans le fichier TOML.")

    logger.info(f"Chargement stock : {len(df_stock)} lignes ({origine_stock.get('source')})")
    tous_materiaux = charger_depuis_dataframe(df_stock, **entree)
    logger.info(f"{len(tous_materiaux)} matériaux chargés")
    sections, section_de_article = _dedupliquer_sections(tous_materiaux)

    base: BaseAbaque = BaseAbaque(chemin_sortie / "abaque.duckdb")
    try:  # la base n'est remplacée qu'en cas de succès : un échec laisse la dernière base valide intacte
        base.ecrire_stock_source(df_stock, origine_stock)  # copie du stock + son origine : base autonome
        logger.info(
            f"{len(sections)} sections distinctes pour {len(tous_materiaux)} articles "
            f"→ base {chemin_sortie / 'abaque.duckdb'}"
        )
        perimetres = _calculer_configs(base, configs_brutes, tous_materiaux, sections, section_de_article)
        n_lignes: int = _ecrire_sorties(
            base, df_stock, entree.get("mappage_colonnes") or {}, tous_materiaux, sections,
            section_de_article, perimetres, chemin_toml_sortie, chemin_sortie, exporter_complet,
        )
    except BaseException:
        base.abandonner()
        raise
    base.valider()

    logger.info(f"Pipeline terminé — {n_lignes} lignes dans {chemin_sortie}/")
    return n_lignes


def regenerer_vues(
    chemin_db: Path,
    chemin_toml_sortie: Path = Path("configs_sortie_vect.toml"),
    chemin_sortie: Path = Path("resultats"),
) -> dict[str, Path]:
    """Régénère les CSV de vues (et l'indice de classement) depuis une base existante, sans recalcul.

    Utile pour ajuster ``configs_sortie_vect.toml`` (filtres, colonnes, poids de l'indice).
    """
    import duckdb

    if not chemin_db.exists():
        raise FileNotFoundError(f"Base introuvable : {chemin_db} — lancer d'abord le calcul")
    if not chemin_toml_sortie.exists():
        raise FileNotFoundError(f"TOML de sortie introuvable : {chemin_toml_sortie}")
    con = duckdb.connect(str(chemin_db))
    try:
        creer_vue_abaque(con, lire_toml(chemin_toml_sortie).get("indice_de_classement", {}))
        return appliquer_vues_depuis_toml(con, chemin_toml_sortie, chemin_sortie)
    finally:
        con.close()


def cli() -> None:
    """Point d'entrée CLI : ``abac-vect``."""
    import argparse

    parser = argparse.ArgumentParser(
        prog="abac-vect",
        description="Pipeline EC5 vectorisé — calcul d'abaques paramétriques",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Résolution du stock (priorité décroissante) :\n"
            "  1. --stock <fichier>   → utilisé directement, sans régénération\n"
            "  2. --source <dossier>  → sapeg-regen-stock auto-détecte ALL_PRODUIT_*.csv\n"
            "  3. (défaut)            → --source=. (répertoire courant)\n\n"
            "Exemples :\n"
            "  abac-vect --toml-calcul configs_calcul_vect.toml\n"
            "  abac-vect --toml-calcul configs_calcul_vect.toml --source C:/SAPEG/exports/\n"
            "  abac-vect --toml-calcul configs_calcul_vect.toml --stock mon_stock.csv\n"
        ),
    )
    parser.add_argument(
        "--toml-calcul",
        default=Path("configs_calcul_vect.toml"),
        type=Path,
        dest="toml_calcul",
        metavar="FICHIER",
        help="TOML de configuration du calcul EC5 (défaut : ./configs_calcul_vect.toml)",
    )
    parser.add_argument(
        "--source",
        default=Path("."),
        type=Path,
        metavar="DOSSIER",
        help="Dossier contenant ALL_PRODUIT_*.csv (défaut : répertoire courant)",
    )
    parser.add_argument(
        "--stock",
        default=None,
        type=Path,
        metavar="FICHIER",
        help="CSV stock direct — court-circuite la régénération via sapeg-regen-stock",
    )
    parser.add_argument(
        "--filtres",
        default=Path("configs_filtre_regen.toml"),
        type=Path,
        metavar="FICHIER",
        help="Fichier configs_filtre_regen.toml (défaut : ./configs_filtre_regen.toml)",
    )
    parser.add_argument(
        "--filtre",
        default="charpente",
        metavar="NOM",
        help="Nom du filtre à utiliser comme stock de calcul (défaut : charpente)",
    )
    parser.add_argument(
        "--sortie",
        default=Path("resultats"),
        type=Path,
        help="Répertoire de sortie (défaut : ./resultats)",
    )
    parser.add_argument(
        "--toml-sortie",
        default=Path("configs_sortie_vect.toml"),
        type=Path,
        metavar="FICHIER",
        dest="toml_sortie",
        help="TOML de configuration des vues de sortie (défaut : ./configs_sortie_vect.toml)",
    )
    parser.add_argument(
        "--toml-entree",
        default=Path("configs_entree_vect.toml"),
        type=Path,
        metavar="FICHIER",
        dest="toml_entree",
        help="TOML de configuration de l'ingestion CSV — mappage colonnes (défaut : ./configs_entree_vect.toml)",
    )
    parser.add_argument(
        "--toml-regen",
        default=Path("configs_regen.toml"),
        type=Path,
        metavar="FICHIER",
        dest="toml_regen",
        help="TOML de réglages du regen stock SAPEG (défaut : ./configs_regen.toml)",
    )
    parser.add_argument(
        "--export-complet",
        action="store_true",
        dest="export_complet",
        help="Exporte aussi abaque_complet_global.csv (très volumineux) ; tout est déjà dans abaque.duckdb",
    )
    parser.add_argument(
        "--vues-seulement",
        action="store_true",
        dest="vues_seulement",
        help="Régénère les CSV de vues depuis resultats/abaque.duckdb existant, sans recalculer",
    )
    parser.add_argument(
        "--verbose",
        "-v",
        action="store_true",
        help="Affiche le détail des calculs par combo (charges, taux ELU/ELS)",
    )
    args = parser.parse_args()

    _configurer_loguru(args.verbose)

    if args.vues_seulement:
        regenerer_vues(args.sortie / "abaque.duckdb", args.toml_sortie, args.sortie)
        return

    try:
        run(
            chemin_toml=args.toml_calcul,
            chemin_source=args.source,
            chemin_stock=args.stock,
            chemin_filtres=args.filtres,
            nom_filtre=args.filtre,
            chemin_sortie=args.sortie,
            chemin_toml_sortie=args.toml_sortie,
            chemin_toml_entree=args.toml_entree,
            chemin_toml_regen=args.toml_regen,
            exporter_complet=args.export_complet,
        )
    except BaseVerrouillee as e:  # base ouverte ailleurs : message clair, pas de traceback
        from loguru import logger

        logger.error(str(e))
        sys.exit(2)


