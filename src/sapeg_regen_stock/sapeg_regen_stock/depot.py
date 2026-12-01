"""Dépôt DuckDB du regen : le stock et les rapports sont écrits directement dans la base ``stock.duckdb``.

Organisation (``<profil>`` / ``<filtre>`` = noms du TOML, ramenés à des caractères sûrs) :

    Données — une seule copie
        article_<profil>          un article par ligne, typé (``categories`` en liste, ``disponible`` booléen…)
    Filtres — des vues, pas des copies
        filtre_resultat           (filtre, id_produit, statut, regle_violee) : le verdict de chaque filtre
        vue_<filtre>              les articles retenus par le filtre (c'est ce que lit le calcul)
        vue_<filtre>_exclus       les articles exclus, avec la règle violée
    Rapports — une table par type, colonne ``profil``
        rapport_bilan, rapport_rejets, rapport_candidates, rapport_diff
    Historique
        execution                 une ligne par exécution (ajout) : date, source, empreintes, statut, bilans

Les CSV ne sont plus la sortie principale : ``export_csv = true`` dans ``[sortie]`` (ou la commande
``sapeg-regen-stock exporter``) les écrit à la demande.

La base est PROPRE au regen (lui seul y écrit) ; ``abac-vect`` l'attache en lecture seule.
"""

from __future__ import annotations

import re
from contextlib import contextmanager
from pathlib import Path

import duckdb
import pandas as pd
from loguru import logger


def _sur(nom: str) -> str:
    """Nom sûr : minuscules, caractères non alphanumériques remplacés par « _ »."""
    return re.sub(r"[^0-9a-z]+", "_", nom.lower()).strip("_") or "sans_nom"


def table_article(profil: str) -> str:
    return f"article_{_sur(profil)}"


def vue_filtre(filtre: str) -> str:
    return f"vue_{_sur(filtre)}"


def vue_filtre_exclus(filtre: str) -> str:
    return f"vue_{_sur(filtre)}_exclus"


def _q(nom: str) -> str:
    return '"' + nom.replace('"', '""') + '"'


class BaseVerrouillee(RuntimeError):
    """La base est ouverte par un autre processus (éditeur SQL, autre calcul…)."""


_MOTS_VERROU = ("autre processus", "already open", "another process", "Conflicting lock", "lock on file")


def ouvrir(chemin: Path | str, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    """Ouvre la base ; lève ``BaseVerrouillee`` (message clair) si un autre processus la tient ouverte."""
    try:
        return duckdb.connect(str(chemin), read_only=read_only)
    except duckdb.IOException as e:
        if any(m in str(e) for m in _MOTS_VERROU):
            raise BaseVerrouillee(
                f"Base verrouillée : {chemin}\n"
                "Un autre programme la tient ouverte (souvent l'éditeur SQL de VSCodium : ATTACH). "
                "Détachez-la (DETACH <alias>) ou fermez l'éditeur, puis relancez."
            ) from e
        raise


def _colonnes_liste(df: pd.DataFrame) -> list[str]:
    """Colonnes dont les valeurs sont des listes (écrites en ``VARCHAR[]``)."""
    return [
        c for c in df.columns
        if df[c].dtype == object and df[c].map(lambda v: isinstance(v, (list, tuple))).any()
    ]


class Depot:
    """Connexion paresseuse à la base ; écriture par table (remplacée ou ajoutée) ; export CSV optionnel."""

    def __init__(self, chemin: Path | str, srt, export_csv: bool = False) -> None:
        self.chemin = Path(chemin)
        self.srt = srt
        self.export_csv = export_csv
        self._con: duckdb.DuckDBPyConnection | None = None
        self._exports: list[tuple[str, Path]] = []

    @property
    def con(self) -> duckdb.DuckDBPyConnection:
        if self._con is None:
            self.chemin.parent.mkdir(parents=True, exist_ok=True)
            self._con = ouvrir(self.chemin)
        return self._con

    # ── lecture ─────────────────────────────────────────────────────────────────────────────────
    def existe(self, nom: str) -> bool:
        """Table OU vue ``nom`` présente dans la base."""
        if self._con is None and not self.chemin.exists():
            return False
        return bool(
            self.con.execute(
                "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [nom]
            ).fetchone()[0]
        )

    def _genre(self, nom: str) -> str | None:
        """``BASE TABLE``, ``VIEW`` ou None si l'objet n'existe pas."""
        ligne = self.con.execute(
            "SELECT table_type FROM information_schema.tables WHERE table_name = ?", [nom]
        ).fetchone()
        return ligne[0] if ligne else None

    def lire(self, nom: str) -> pd.DataFrame | None:
        """Table ou vue en DataFrame (None si absente)."""
        return self.con.execute(f"SELECT * FROM {_q(nom)}").df() if self.existe(nom) else None

    # ── écriture ────────────────────────────────────────────────────────────────────────────────
    @contextmanager
    def transaction(self):
        """Toutes les écritures du bloc sont validées ensemble, ou aucune."""
        self.con.execute("BEGIN TRANSACTION")
        try:
            yield
        except BaseException:
            self.con.execute("ROLLBACK")
            raise
        self.con.execute("COMMIT")

    def _select(self, df: pd.DataFrame) -> str:
        listes = set(_colonnes_liste(df))
        cols = ", ".join(
            f"CAST({_q(c)} AS VARCHAR[]) AS {_q(c)}" if c in listes else _q(c) for c in df.columns
        )
        return f"SELECT {cols} FROM _depot_df"

    def ecrire(self, table: str, df: pd.DataFrame, csv: Path | None = None) -> None:
        """Remplace la table par ``df`` ; ``csv`` : chemin d'export (écrit si l'export est actif)."""
        if self._genre(table) == "VIEW":
            self.con.execute(f"DROP VIEW {_q(table)}")
        self.con.register("_depot_df", df)
        try:
            self.con.execute(f"CREATE OR REPLACE TABLE {_q(table)} AS {self._select(df)}")
        finally:
            self.con.unregister("_depot_df")
        if csv is not None:
            self._exports.append((table, Path(csv)))

    def ajouter(self, table: str, df: pd.DataFrame) -> None:
        """Ajoute les lignes de ``df`` à la table (créée si absente) : historique en ajout seul."""
        self.con.register("_depot_df", df)
        try:
            if self.existe(table):
                self.con.execute(f"INSERT INTO {_q(table)} BY NAME {self._select(df)}")
            else:
                self.con.execute(f"CREATE TABLE {_q(table)} AS {self._select(df)}")
        finally:
            self.con.unregister("_depot_df")

    def creer_vue(self, nom: str, sql: str, csv: Path | None = None) -> None:
        """(Re)crée la vue persistante ``nom`` ; ``csv`` : chemin d'export (écrit si l'export est actif)."""
        if self._genre(nom) == "BASE TABLE":
            self.con.execute(f"DROP TABLE {_q(nom)}")
        self.con.execute(f"CREATE OR REPLACE VIEW {_q(nom)} AS {sql}")
        if csv is not None:
            self._exports.append((nom, Path(csv)))

    def supprimer_anciennes_tables(self, filtres: list[str]) -> list[str]:
        """Retire les tables de l'ancienne organisation (stock_enrichi_*, stock_<filtre>, regen_*)."""
        anciennes = set()
        for (nom,) in self.con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_type = 'BASE TABLE'"
        ).fetchall():
            if nom.startswith(("stock_enrichi_", "regen_")) or nom in {f"stock_{_sur(f)}" for f in filtres}:
                anciennes.add(nom)
        for nom in sorted(anciennes):
            self.con.execute(f"DROP TABLE IF EXISTS {_q(nom)}")
        if anciennes:
            logger.info(f"Anciennes tables supprimées (ancienne organisation) : {sorted(anciennes)}")
        return sorted(anciennes)

    # ── export CSV ──────────────────────────────────────────────────────────────────────────────
    def exporter_en_attente(self) -> list[Path]:
        """Écrit les CSV des tables et vues déclarées (seulement si ``export_csv``). Retourne les fichiers."""
        ecrits: list[Path] = []
        if self.export_csv:
            for nom, chemin in self._exports:
                ecrits.append(self.exporter(nom, chemin))
        self._exports = []
        return ecrits

    def exporter(self, nom: str, chemin: Path) -> Path:
        """Exporte une table ou une vue en CSV (séparateur et encodage de ``[sortie]``) ; les listes sont jointes par « @ »."""
        df = self.lire(nom)
        if df is None:
            raise ValueError(f"Table ou vue absente de {self.chemin} : {nom}")
        for c in df.columns:  # colonnes de listes lues par DuckDB (tableaux numpy)
            if df[c].dtype == object and df[c].map(lambda v: hasattr(v, "tolist") and not isinstance(v, str)).any():
                df[c] = df[c].map(lambda v: "@".join(map(str, v)) if hasattr(v, "tolist") else v)
        chemin = Path(chemin)
        chemin.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(chemin, sep=self.srt.separateur, encoding=self.srt.encodage, index=False)
        logger.info(f"Export CSV : {nom} -> {chemin}")
        return chemin

    def objets_regen(self) -> list[str]:
        """Tables et vues du regen présentes dans la base (article_*, filtre_*, rapport_*, execution, vue_*)."""
        if self._con is None and not self.chemin.exists():
            return []
        lignes = self.con.execute(
            "SELECT table_name FROM information_schema.tables "
            "WHERE table_name LIKE 'article\\_%' ESCAPE '\\' OR table_name LIKE 'filtre\\_%' ESCAPE '\\' "
            "OR table_name LIKE 'rapport\\_%' ESCAPE '\\' OR table_name LIKE 'vue\\_%' ESCAPE '\\' "
            "OR table_name = 'execution' ORDER BY 1"
        ).fetchall()
        return [r[0] for r in lignes]

    def fermer(self) -> None:
        if self._con is not None:
            self._con.close()
            self._con = None


def lire_table(base: Path | str, nom: str) -> pd.DataFrame:
    """Lit une table ou une vue de la base (ex. ``vue_charpente``) en lecture seule. ValueError si absente."""
    chemin = Path(base)
    if not chemin.exists():
        raise FileNotFoundError(f"Base introuvable : {chemin}")
    con = ouvrir(chemin, read_only=True)
    try:
        existe = con.execute(
            "SELECT count(*) FROM information_schema.tables WHERE table_name = ?", [nom]
        ).fetchone()[0]
        if not existe:
            raise ValueError(f"Table ou vue absente de {chemin} : {nom}")
        return con.execute(f"SELECT * FROM {_q(nom)}").df()
    finally:
        con.close()
