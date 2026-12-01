"""
sortie.vues
===========
Vues de sortie : des requêtes SQL sur la vue ``abaque`` de la base DuckDB (voir ``base_duck``), enregistrées
**dans la base** sous le nom ``vue_<nom>`` (vues persistantes : elles se lisent sans relancer le calcul).

Chaque vue est définie dans un fichier TOML externe (``configs_sortie_vect.toml``). Un CSV n'est écrit que si
la vue porte ``csv = true`` (séparateur ``;``, UTF-8 avec BOM pour Excel, booléens ``True``/``False``).
Deux types :

- ``agregation`` : longueur maximale admissible par groupe (table ``vue_<nom>``, calculée à la création).
  Les champs ``groupby`` et ``colonnes`` sont déclarés dans le TOML.
  La vérification déterminante et le taux déterminant sont calculés automatiquement.
- ``filtre``     : sélection de lignes + colonnes sans agrégation (vue SQL ``vue_<nom>``).
  Options : ``colonnes``, ``exclure_colonnes``, ``deduplicer``, ``trier_par``,
  ``cles_groupe`` + ``limite_par_groupe``.

Les filtres (``[[vue.filtres]]``) s'appliquent avant l'agrégation ou la sélection (ET logique).
Opérateurs : egal, different, inferieur, superieur, inferieur_egal, superieur_egal, contient, in.
Un filtre sur une colonne absente est ignoré.

Vues paramétrées : une vue SQL n'a pas de paramètre, mais DuckDB accepte les « macros de table », par exemple

    CREATE MACRO portees(pente, ent) AS TABLE
        SELECT * FROM abaque WHERE pente_deg = pente AND entraxe_m = ent AND verifie;
    SELECT * FROM portees(30, 1.2);

Usage standalone (après un calcul) :
    import duckdb
    from pathlib import Path
    from abac_charpente_vectoriser.sortie.vues import appliquer_vues_depuis_toml

    con = duckdb.connect("resultats/abaque.duckdb")
    appliquer_vues_depuis_toml(con, Path("configs_sortie_vect.toml"), Path("resultats"))
"""

from __future__ import annotations

import re
import shutil
import sys
from pathlib import Path

import duckdb
import pandas as pd

from .abaque_complet import renommer_cols_elu_els

_BOM = b"\xef\xbb\xbf"


def _lire_toml(chemin: Path) -> dict:
    """Lit un fichier TOML. Compatible Python 3.11+ (tomllib stdlib) et 3.10 (tomli)."""
    if sys.version_info >= (3, 11):
        import tomllib
    else:
        try:
            import tomllib
        except ImportError:
            import tomli as tomllib  # type: ignore[no-redef]
    with open(chemin, "rb") as f:
        return tomllib.load(f)


def _q(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


# ── Filtrage ──────────────────────────────────────────────────────────────────


def _sql(valeur) -> str:
    """Littéral SQL d'une valeur Python (bool, nombre, texte)."""
    if isinstance(valeur, bool):
        return "TRUE" if valeur else "FALSE"
    if isinstance(valeur, (int, float)):
        return repr(valeur)
    return "'" + str(valeur).replace("'", "''") + "'"


def _clause_where(types: dict[str, str], filtres: list[dict]) -> tuple[str, list]:
    """Construit ``WHERE …`` (ET logique) depuis les filtres du TOML ; valeurs en littéraux SQL.

    ``types`` : ``{colonne: type SQL}`` de la vue ``abaque``. Un filtre sur une colonne absente est ignoré.
    Colonne booléenne + valeur ``"True"``/``"False"`` → booléen ; colonne texte + valeur booléenne → texte.
    """
    morceaux: list[str] = []
    params: list = []
    for f in filtres:
        champ: str = f["champ"]
        op: str = f["operateur"]
        valeur = f["valeur"]
        if champ not in types:
            continue
        col = _q(champ)
        if op in ("egal", "different"):
            if types[champ] == "BOOLEAN" and isinstance(valeur, str):
                valeur = valeur.strip().lower() == "true"
            elif types[champ] == "VARCHAR" and isinstance(valeur, bool):
                valeur = str(valeur)
            morceaux.append(f"{col} = {_sql(valeur)}" if op == "egal" else f"{col} IS DISTINCT FROM {_sql(valeur)}")
        elif op in ("inferieur", "superieur", "inferieur_egal", "superieur_egal"):
            signe = {"inferieur": "<", "superieur": ">", "inferieur_egal": "<=", "superieur_egal": ">="}[op]
            morceaux.append(f"{col} {signe} {_sql(valeur)}")
        elif op == "contient":
            morceaux.append(f"contains(lower(CAST({col} AS VARCHAR)), lower({_sql(str(valeur))}))")
        elif op == "in":
            liste: list = valeur if isinstance(valeur, list) else [valeur]
            if liste:
                morceaux.append(f"{col} IN ({', '.join(_sql(v) for v in liste)})")
            else:
                morceaux.append("FALSE")
        else:
            raise ValueError(
                f"Opérateur de filtre inconnu : '{op}'. "
                f"Disponibles : egal, different, inferieur, superieur, "
                f"inferieur_egal, superieur_egal, contient, in"
            )
    return ("WHERE " + " AND ".join(morceaux)) if morceaux else "", params


# ── Export ────────────────────────────────────────────────────────────────────


def _liste_export(types: dict[str, str], colonnes: list[str]) -> str:
    """Colonnes du SELECT d'export : noms ``*_[elu]``/``*_[els]`` et booléens en ``True``/``False``."""
    noms = renommer_cols_elu_els(pd.DataFrame(columns=colonnes)).columns
    parts = []
    for c, nom in zip(colonnes, noms):
        expr = (
            f"CASE WHEN {_q(c)} THEN 'True' WHEN NOT {_q(c)} THEN 'False' END"
            if types.get(c) == "BOOLEAN"
            else _q(c)
        )
        parts.append(f"{expr} AS {_q(nom)}")
    return ", ".join(parts)


def _ecrire_csv(
    con: duckdb.DuckDBPyConnection, requete: str, params: list, chemin: Path
) -> int:
    """Exécute la requête et écrit le CSV (UTF-8 avec BOM, ``;``). Retourne le nombre de lignes."""
    tmp = chemin.with_name(chemin.name + ".tmp")
    tmp.unlink(missing_ok=True)
    n = con.execute(
        f"COPY ({requete}) TO {_lit(tmp)} (FORMAT CSV, HEADER, DELIMITER ';')", params
    ).fetchone()[0]
    with open(chemin, "wb") as sortie, open(tmp, "rb") as source:
        sortie.write(_BOM)
        shutil.copyfileobj(source, sortie, 1024 * 1024)
    tmp.unlink()
    return int(n)


def _lit(chemin: Path) -> str:
    return "'" + str(chemin).replace("\\", "/").replace("'", "''") + "'"


# ── Vues ──────────────────────────────────────────────────────────────────────


def _nom_vue(nom: str) -> str:
    """Nom SQL de la vue : ``vue_<nom>`` (minuscules, caractères non alphanumériques remplacés par « _»)."""
    return "vue_" + (re.sub(r"[^0-9a-z]+", "_", nom.lower()).strip("_") or "sans_nom")


def _supprimer(con: duckdb.DuckDBPyConnection, nom: str) -> None:
    """Supprime la vue ou la table ``nom`` si elle existe."""
    con.execute(f"DROP VIEW IF EXISTS {_q(nom)}")
    con.execute(f"DROP TABLE IF EXISTS {_q(nom)}")


def _produire_filtre(
    con: duckdb.DuckDBPyConnection,
    types: dict[str, str],
    where: str,
    nom_vue: str,
    colonnes: list[str],
    trier_par: list[str],
    cles_groupe: list[str] | None,
    limite_par_groupe: int | None,
    exclure_colonnes: list[str] | None,
    deduplicer: bool,
    chemin_csv: Path | None,
) -> int:
    """Vue SQL persistante ``nom_vue`` : sélection de colonnes + tri, sans agrégation. CSV si ``chemin_csv``."""
    cols = [c for c in colonnes if c in types] if colonnes else list(types)
    cols = [c for c in cols if c not in (exclure_colonnes or [])]
    tri = [c for c in trier_par if c in cols]
    cles = [c for c in (cles_groupe or []) if c in cols]

    base = f"SELECT {', '.join(map(_q, cols))} FROM abaque {where}"
    if deduplicer:
        base = f"SELECT DISTINCT * FROM ({base})"
    ordre = f" ORDER BY {', '.join(map(_q, tri))}" if tri else ""
    if cles and limite_par_groupe is not None:
        # N premières lignes par groupe selon le tri, puis tri d'ensemble
        part = ", ".join(map(_q, cles))
        over = f"ORDER BY {', '.join(map(_q, tri))}" if tri else ""
        base = (
            f"SELECT * EXCLUDE (_rang) FROM (SELECT *, row_number() OVER (PARTITION BY {part} {over}) "
            f"AS _rang FROM ({base})) WHERE _rang <= {int(limite_par_groupe)}"
        )
    _supprimer(con, nom_vue)
    con.execute(f"CREATE VIEW {_q(nom_vue)} AS SELECT * FROM ({base}){ordre}")
    n = int(con.execute(f"SELECT count(*) FROM {_q(nom_vue)}").fetchone()[0])
    if chemin_csv is not None:
        types_vue = {r[0]: r[1] for r in con.execute(f"DESCRIBE {_q(nom_vue)}").fetchall()}
        requete = f"SELECT {_liste_export(types_vue, cols)} FROM {_q(nom_vue)}{ordre}"
        _ecrire_csv(con, requete, [], chemin_csv)
    return n


def _produire_agregation(
    con: duckdb.DuckDBPyConnection,
    types: dict[str, str],
    where: str,
    params: list,
    groupby: list[str],
    colonnes: list[str],
    trier_par: list[str],
    nom_vue: str,
    chemin: Path | None,
) -> int:
    """Longueur maximale admissible par groupe, avec vérification déterminante (table persistante ``nom_vue``).

    Pour chaque groupe défini par ``groupby``, trouve la ligne avec la plus grande ``longueur_m``
    où ``verifie`` est vrai ET qui précède le premier échec (par config × article) : une portée plus
    longue qui repasse sous 1,0 après un échec n'est pas validée. Calcule automatiquement
    ``verif_determinante``, ``taux_determinant`` et ``csl_valide``. Un groupe sans portée vérifiée
    est exclu.
    """
    taux_cols = [
        c for c in types
        if c.startswith(("elu_", "els_")) and not c.endswith(("_combi", "_combo")) and "_val_" not in c
    ]
    cle_cfg = [c for c in ("id_config_calcul", "id_produit") if c in types]
    echec = (
        f"min(CASE WHEN NOT verifie THEN longueur_m END) OVER (PARTITION BY {', '.join(cle_cfg)})"
        if "verifie" in types and len(cle_cfg) == 2
        else "NULL"
    )
    ok = "verifie" if "verifie" in types else "TRUE"
    part = ", ".join(map(_q, groupby))
    requete = (
        f"SELECT * EXCLUDE (_l_echec, _rang) FROM ("
        f"SELECT *, row_number() OVER (PARTITION BY {part} ORDER BY longueur_m DESC) AS _rang FROM ("
        f"SELECT *, {echec} AS _l_echec FROM abaque {where}"
        f") WHERE {ok} AND (_l_echec IS NULL OR longueur_m < _l_echec)"
        f") WHERE _rang = 1"
    )
    df_max: pd.DataFrame = con.execute(requete, params).df()
    if df_max.empty:
        return 0

    if taux_cols:
        df_max["verif_determinante"] = (
            df_max[taux_cols].idxmax(axis=1).str.replace(r"^(elu_|els_)", "", regex=True)
        )
        df_max["taux_determinant"] = df_max[taux_cols].max(axis=1).round(4)
    df_max = df_max.rename(columns={"longueur_m": "longueur_max_admissible_m"})
    if "longueur_max_article_m" in df_max.columns:
        lma = df_max["longueur_max_article_m"]
        df_max["csl_valide"] = lma.isna() | (df_max["longueur_max_admissible_m"] <= lma)
    tri = [c for c in trier_par if c in df_max.columns]
    if tri:
        df_max = df_max.sort_values(tri)
    if colonnes:
        df_max = df_max[[c for c in colonnes if c in df_max.columns]]
    df_max = df_max.reset_index(drop=True)

    _supprimer(con, nom_vue)
    con.register("_agregat", df_max)
    try:
        con.execute(f"CREATE TABLE {_q(nom_vue)} AS SELECT * FROM _agregat")
    finally:
        con.unregister("_agregat")
    if chemin is not None:
        renommer_cols_elu_els(df_max).to_csv(chemin, sep=";", index=False, encoding="utf-8-sig")
    return len(df_max)


def exporter_abaque_csv(con: duckdb.DuckDBPyConnection, chemin: Path) -> int:
    """Exporte toute la vue ``abaque`` en CSV (colonnes ``*_[elu]``/``*_[els]``). Très volumineux."""
    types = {r[0]: r[1] for r in con.execute("DESCRIBE abaque").fetchall()}
    return _ecrire_csv(con, f"SELECT {_liste_export(types, list(types))} FROM abaque", [], chemin)


# ── Point d'entrée public ─────────────────────────────────────────────────────


def appliquer_vues_depuis_toml(
    con: duckdb.DuckDBPyConnection,
    chemin_toml: Path,
    chemin_sortie: Path,
) -> dict[str, Path | None]:
    """Crée les vues du TOML dans la base (``vue_<nom>``) et écrit les CSV des vues ``csv = true``.

    Les anciennes vues ``vue_*`` de la base sont d'abord supprimées : la base reflète exactement le TOML.

    Parameters
    ----------
    con:
        Connexion DuckDB portant la vue ``abaque`` (voir ``base_duck.creer_vue_abaque``).
    chemin_toml:
        Chemin vers ``configs_sortie_vect.toml``.
    chemin_sortie:
        Répertoire de sortie des CSV produits.

    Returns
    -------
    dict[str, Path | None]
        ``{nom_vue_sql: chemin_csv}`` ; ``None`` si la vue n'a pas de CSV.
    """
    from loguru import logger

    vues: list[dict] = _lire_toml(chemin_toml).get("vue", [])
    chemin_sortie.mkdir(parents=True, exist_ok=True)

    # La base reflète exactement le TOML : on retire les vues vue_* précédentes
    for (nom_ancien,) in con.execute(
        "SELECT view_name FROM duckdb_views() WHERE NOT internal AND view_name LIKE 'vue\\_%' ESCAPE '\\'"
    ).fetchall():
        con.execute(f"DROP VIEW IF EXISTS {_q(nom_ancien)}")
    for (nom_ancien,) in con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE table_name LIKE 'vue\\_%' ESCAPE '\\'"
    ).fetchall():
        con.execute(f"DROP TABLE IF EXISTS {_q(nom_ancien)}")

    types: dict[str, str] = {r[0]: r[1] for r in con.execute("DESCRIBE abaque").fetchall()}

    produits: dict[str, Path | None] = {}
    for vue in vues:
        nom: str = vue.get("nom", "sans_nom")
        type_vue: str = vue.get("type", "filtre")
        nom_vue: str = _nom_vue(nom)
        veut_csv: bool = bool(vue.get("csv", False))
        chemin_csv: Path | None = (
            chemin_sortie / vue.get("fichier_sortie", f"{nom}.csv") if veut_csv else None
        )
        logger.info(f"Vue '{nom}' ({type_vue}) → {nom_vue}" + (f" + {chemin_csv.name}" if chemin_csv else ""))

        where, _ = _clause_where(types, vue.get("filtres", []))
        n_ap = con.execute(f"SELECT count(*) FROM abaque {where}").fetchone()[0]
        if n_ap == 0:
            logger.warning(f"  Vue '{nom}' : aucune ligne après filtres — vue non créée")
            continue

        if type_vue == "agregation":
            groupby: list[str] = vue.get("groupby", [])
            if not groupby:
                raise ValueError(
                    f"Vue '{nom}' de type 'agregation' : le champ 'groupby' est obligatoire dans le TOML."
                )
            n = _produire_agregation(
                con, types, where, [], groupby, vue.get("colonnes", []),
                vue.get("trier_par", []), nom_vue, chemin_csv,
            )
        elif type_vue == "filtre":
            n = _produire_filtre(
                con, types, where, nom_vue, vue.get("colonnes", []), vue.get("trier_par", []),
                vue.get("cles_groupe", []), vue.get("limite_par_groupe"),
                vue.get("exclure_colonnes", []), vue.get("deduplicer", False), chemin_csv,
            )
        else:
            raise ValueError(f"Type de vue inconnu : '{type_vue}'. Disponibles : agregation, filtre")

        logger.info(f"  → {n} lignes" + (f", CSV : {chemin_csv}" if chemin_csv else " (pas de CSV)"))
        produits[nom_vue] = chemin_csv

    return produits
