"""
sortie.base_duck
================
Base DuckDB de l'abaque : tout le détail du calcul dans un seul fichier ``.duckdb``.

Remplace le gros ``abaque_complet_global.csv`` (plusieurs dizaines de Go) : le calcul est écrit par
blocs, jamais accumulé en mémoire, et les CSV de sortie sont des requêtes SQL sur la base.

Tables (une ligne par…)
-----------------------
``configs``      combinaison de paramètres : tous les paramètres de config, une seule fois
``sections``     section distincte (classe, b, h) — c'est l'unité de calcul
``articles``     article du stock : id_produit, libellé, essence, classe estimée, longueur max
``perimetres``   (config de base, article) : articles retenus par les filtres d'une ``[[config_calcul]]``
``stock_source``  copie du stock utilisé (table du filtre du regen) ; ``stock_source_origine`` : d'où il vient
``resultats``    (combinaison, section, longueur) : taux, combinaisons déterminantes, valeurs

Vue ``abaque``
--------------
Reconstitue l'ancien tableau « une ligne par article × longueur » (mêmes noms de colonnes), avec :
``longueur_max_article_m``, le marquage ``longueur_dépassée`` (article plus court que portée + marge
d'appui) et ``indice_de_classement``.
Les vues de sortie (``configs_sortie_vect.toml``) interrogent cette vue.

Exemple (lecture seule, après un calcul) :

    import duckdb
    con = duckdb.connect("resultats/abaque.duckdb", read_only=True)
    con.sql("SELECT verifie_raison, count(*) FROM abaque GROUP BY 1 ORDER BY 2 DESC").show()
"""

from __future__ import annotations

import os
from pathlib import Path

import duckdb
import numpy as np
import pandas as pd

from .abaque_complet import COLS_CONFIG
from .sql import litteral as _lit
from .sql import q as _q


class BaseVerrouillee(RuntimeError):
    """La base est ouverte par un autre processus (éditeur SQL, autre calcul…)."""


_MSG_VERROU = (
    "Un autre programme la tient ouverte (souvent l'éditeur SQL de VSCodium : ATTACH). "
    "Détachez-la (DETACH <alias>) ou fermez l'éditeur, puis relancez."
)


class BaseAbaque:
    """Écrit les résultats par blocs dans ``<base>.tmp``, qui remplace la base SEULEMENT si le calcul réussit.

    Une exécution qui échoue (config invalide, Ctrl+C, mémoire…) laisse donc la dernière base valide intacte.
    Appeler ``valider()`` en cas de succès, ``abandonner()`` sinon.
    """

    def __init__(self, chemin: Path, taille_bloc: int = 50) -> None:
        self.chemin = Path(chemin)
        self.chemin.parent.mkdir(parents=True, exist_ok=True)
        self._tmp = self.chemin.with_name(self.chemin.name + ".tmp")
        if self.chemin.exists():
            try:  # remplacer une base tenue ouverte échoue toujours : on le sait AVANT le calcul
                open(self.chemin, "r+b").close()
            except PermissionError as e:
                raise BaseVerrouillee(f"Base verrouillée : {self.chemin}\n{_MSG_VERROU}") from e
        self._effacer_tmp()
        self.con = duckdb.connect(str(self._tmp))
        self._taille_bloc = taille_bloc
        self._configs: list[dict] = []
        self._resultats: list[pd.DataFrame] = []
        self._tables: set[str] = set()

    # ── écriture ────────────────────────────────────────────────────────────────────────────────
    def _inserer(self, table: str, df: pd.DataFrame) -> None:
        if df.empty:
            return
        self.con.register("_bloc", df)
        try:
            if table in self._tables:
                self.con.execute(f"INSERT INTO {table} BY NAME SELECT * FROM _bloc")
            else:
                self.con.execute(f"CREATE TABLE {table} AS SELECT * FROM _bloc")
                self._tables.add(table)
        finally:
            self.con.unregister("_bloc")

    def ajouter_combinaison(
        self, resultats: pd.DataFrame, config: dict, id_config_base: str
    ) -> None:
        """Enregistre une combinaison : ses paramètres (``configs``) et ses résultats (``resultats``).

        ``resultats`` vient de ``construire_resultats`` (colonne ``id_section`` comprise), ``config`` de
        ``ligne_config`` (clés = ``COLS_CONFIG``).
        """
        self._configs.append({**config, "id_config_base": id_config_base})
        res = resultats.copy()
        res.insert(0, "id_config_calcul", config["id_config_calcul"])
        self._resultats.append(res)
        if len(self._resultats) >= self._taille_bloc:
            self.vider()

    def vider(self) -> None:
        """Écrit les blocs en attente."""
        if self._resultats:
            self._inserer("resultats", pd.concat(self._resultats, ignore_index=True))
            self._resultats = []
        if self._configs:
            self._inserer("configs", pd.DataFrame(self._configs))
            self._configs = []

    def ecrire_stock_source(self, stock: pd.DataFrame, origine: dict) -> None:
        """Copie du stock utilisé pour ce calcul (tables ``stock_source`` et ``stock_source_origine``).

        La base d'abaque reste ainsi autonome et traçable : elle garde le stock tel qu'il était (même si le
        regen est relancé plus tard) et son origine (base du regen, table du filtre, empreintes, date).
        """
        self.vider()
        self._inserer("stock_source", stock)
        self._inserer("stock_source_origine", pd.DataFrame([{k: str(v) for k, v in origine.items()}]))

    def ecrire_referentiels(
        self,
        sections: list,
        articles: pd.DataFrame,
        perimetres: dict[str, list[int]],
    ) -> None:
        """Tables ``sections`` (par id_section), ``articles`` et ``perimetres``."""
        self.vider()
        self._inserer(
            "sections",
            pd.DataFrame(
                {
                    "id_section": range(len(sections)),
                    "id_config_materiau": [s.id_config_materiau for s in sections],
                    "classe_resistance": [s.classe_resistance for s in sections],
                    "b_mm": [np.nan if s.b_mm is None else s.b_mm for s in sections],
                    "h_mm": [np.nan if s.h_mm is None else s.h_mm for s in sections],
                }
            ),
        )
        self._inserer("articles", articles)
        self._inserer(
            "perimetres",
            pd.DataFrame(
                [(cfg, i) for cfg, ids in perimetres.items() for i in ids],
                columns=["id_config_base", "id_article"],
            ),
        )

    def _effacer_tmp(self) -> None:
        for f in (self._tmp, self._tmp.with_name(self._tmp.name + ".wal")):
            f.unlink(missing_ok=True)

    def valider(self) -> None:
        """Calcul réussi : ferme la base et remplace l'ancienne par la nouvelle."""
        self.vider()
        self.con.close()
        try:
            os.replace(self._tmp, self.chemin)
        except PermissionError as e:  # la base a été ouverte pendant le calcul : on garde le résultat
            raise BaseVerrouillee(
                f"Base verrouillée : {self.chemin}\n{_MSG_VERROU}\n"
                f"Les résultats complets sont conservés dans {self._tmp} : renommez-le une fois la base libérée."
            ) from e
        self.chemin.with_name(self.chemin.name + ".wal").unlink(missing_ok=True)  # reste d'un ancien calcul

    def abandonner(self) -> None:
        """Calcul échoué : supprime la base temporaire ; la dernière base valide n'est pas touchée."""
        try:
            self.con.close()
        finally:
            self._effacer_tmp()


# ── vue « abaque » ──────────────────────────────────────────────────────────────────────────────
def _colonnes(con: duckdb.DuckDBPyConnection, table: str) -> list[str]:
    return [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]


def creer_vue_abaque(con: duckdb.DuckDBPyConnection, config_indice: dict | None = None) -> list[str]:
    """(Re)crée la vue ``abaque`` ; ``config_indice`` = bloc ``[indice_de_classement]`` du TOML de sortie.

    ``indice_de_classement`` (composite [0 ; 1], faible = article le plus adapté) combine, normalisés
    min-max sur toutes les lignes de la vue puis pondérés : la finesse de section (b × h), la proximité
    entre portée et longueur commerciale, le rang de la classe de résistance. Absent si ``actif = false``
    ou si la config est ``None``.

    Retourne la liste des colonnes de la vue.
    """
    cfg_cols = [c for c in _colonnes(con, "configs") if c not in ("id_config_base", *COLS_CONFIG)]
    res_cols = [c for c in _colonnes(con, "resultats") if c not in ("id_config_calcul", "id_section")]
    taux_cols = [c for c in res_cols if c not in ("longueur_m", "taux_global", "verifie", "verifie_raison")]

    # Article trop court : il doit couvrir la portée PLUS la marge d'appui (aucune confiance dans la
    # façon dont l'utilisateur lit « portée entre appuis »)
    dep = (
        "(a.longueur_max_article_m IS NOT NULL "
        'AND r.longueur_m + c."marge_longueur_article_m" > a.longueur_max_article_m + 1e-9)'
    )
    sel = [f"c.{_q(c)}" for c in COLS_CONFIG] + [f"c.{_q(c)}" for c in cfg_cols]
    sel += [
        "a.id_produit", "a.libelle", "a.essence", "s.id_config_materiau", "s.classe_resistance",
        "a.classe_estimee", "s.b_mm", "s.h_mm", "r.longueur_m",
    ]
    sel += [f"r.{_q(c)}" for c in taux_cols] + ["r.taux_global"]
    sel += [
        f"(r.verifie AND NOT {dep}) AS verifie",
        f"CASE WHEN {dep} THEN 'longueur_dépassée' ELSE r.verifie_raison END AS verifie_raison",
        "a.longueur_max_article_m",
    ]
    jointures = (
        "FROM resultats r "
        "JOIN configs c ON c.id_config_calcul = r.id_config_calcul "
        "JOIN perimetres p ON p.id_config_base = c.id_config_base "
        "JOIN articles a ON a.id_article = p.id_article AND a.id_section = r.id_section "
        "JOIN sections s ON s.id_section = r.id_section"
    )

    indice = _expression_indice(con, config_indice, jointures)
    if indice:
        sel.append(f"{indice} AS indice_de_classement")
    con.execute(f"CREATE OR REPLACE VIEW abaque AS SELECT {', '.join(sel)} {jointures}")
    return _colonnes(con, "abaque")


def _expression_indice(con, config: dict | None, jointures: str) -> str:
    """Expression SQL de l'indice de classement ('' si désactivé)."""
    if not config or not config.get("actif", True):
        return ""
    p_sec = float(config.get("poids_section", 1.0))
    p_lon = float(config.get("poids_longueur", 1.0))
    p_cla = float(config.get("poids_classe", 1.0))
    ordre: list[str] = list(config.get("ordre_classes_resistance", []))

    rang = "0"
    if ordre:
        quand = " ".join(f"WHEN {_lit(c)} THEN {i}" for i, c in enumerate(ordre))
        rang = f"(CASE s.classe_resistance {quand} ELSE {len(ordre)} END)"
    d0 = "GREATEST(a.longueur_max_article_m - r.longueur_m, 0)"
    b = con.execute(
        f"SELECT min(s.b_mm * s.h_mm), max(s.b_mm * s.h_mm), min({d0}), max({d0}), "
        f"min({rang}), max({rang}) {jointures}"
    ).fetchone()
    if b is None or b[0] is None:
        return ""
    aire_mn, aire_mx, d_mn, d_mx, r_mn, r_mx = b

    def norm(expr: str, mn: float, mx: float) -> str:
        return f"(CASE WHEN {mx} > {mn} THEN ({expr} - {mn}) / ({mx} - {mn}) ELSE 0 END)"

    parts: list[tuple[str, float]] = []
    if p_sec > 0:
        parts.append((norm("(s.b_mm * s.h_mm)", float(aire_mn), float(aire_mx)), p_sec))
    if p_lon > 0 and d_mx is not None:  # au moins une longueur commerciale connue
        delta = f"COALESCE({d0}, {float(d_mx)})"  # longueur inconnue → pire valeur observée
        parts.append((norm(delta, float(d_mn), float(d_mx)), p_lon))
    if p_cla > 0 and ordre:
        parts.append((norm(rang, float(r_mn), float(r_mx)), p_cla))
    if not parts:
        return "0.0"
    total = sum(w for _, w in parts)
    return "ROUND(" + " + ".join(f"{w / total!r} * {e}" for e, w in parts) + ", 4)"
