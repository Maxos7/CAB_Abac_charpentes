"""Interface CLI sapeg_regen_stock — point d'entrée click.

Ce module ne contient que le parsing des arguments (Principe X).
La logique est déléguée à pipeline.run() et à depot.Depot.
"""

from __future__ import annotations

import sys
import traceback
from pathlib import Path

import click

from sapeg_regen_stock import __version__


@click.group()
@click.version_option(version=__version__, prog_name="sapeg-regen-stock")
def cli() -> None:
    """sapeg-regen-stock — Filtre et enrichissement du stock SAPEG pour le calcul EC5."""


@cli.command("regenerer")
@click.option(
    "--source",
    "-s",
    type=click.Path(exists=False, path_type=Path),
    required=True,
    help="Répertoire ou chemin direct du fichier ALL_PRODUIT_*.csv.",
)
@click.option(
    "--filtres",
    "-f",
    type=click.Path(exists=False, path_type=Path),
    default=None,
    help="Chemin vers configs_filtre_regen.toml (optionnel).",
)
@click.option(
    "--base",
    "-b",
    type=click.Path(exists=False, path_type=Path),
    default=None,
    help="Base DuckDB du stock (propre au regen) où écrire le stock et les rapports (défaut : [sortie].base, resultats/stock.duckdb).",
)
@click.option(
    "--export-csv/--sans-export-csv",
    "export_csv",
    default=None,
    help="Écrit aussi les CSV (défaut : [sortie].export_csv de la config, faux par défaut).",
)
@click.option(
    "--config",
    "-c",
    type=click.Path(exists=False, path_type=Path),
    default=None,
    help="Chemin vers configs_regen.toml (réglages ; seules les différences avec les défauts).",
)
@click.option(
    "--strict",
    is_flag=True,
    default=False,
    help="Mode strict : les causes listées dans [controles] causes_bloquantes arrêtent l'exécution.",
)
@click.option(
    "--verbose",
    "-v",
    is_flag=True,
    default=False,
    help="Affiche les détails de progression.",
)
def regenerer(
    source: Path,
    filtres: Path | None,
    base: Path | None,
    export_csv: bool | None,
    config: Path | None,
    strict: bool,
    verbose: bool,
) -> None:
    """Filtre et enrichit le fichier stock SAPEG ; écrit le résultat dans la base DuckDB.

    Codes de sortie :
        0 — Succès
        1 — Erreur de configuration
        2 — Colonnes manquantes dans le CSV stock
        3 — Garde-fou violé (tables de stock existantes non écrasées)
        4 — Erreur d'écriture dans la base ou d'export
    """
    try:
        from sapeg_regen_stock.pipeline import run
        from sapeg_regen_stock.reglages import ConfigError, charger_reglages

        if config is not None and not config.exists():
            click.echo(f"AVERTISSEMENT : {config} introuvable — réglages par défaut utilisés.", err=True)
        if filtres is not None and not filtres.exists():
            click.echo(f"AVERTISSEMENT : {filtres} introuvable — aucun filtre appliqué.", err=True)
        try:
            reglages = charger_reglages(config, filtres)
        except ConfigError as e:
            click.echo(f"ERREUR de configuration ({len(e.erreurs)}) :\n{e}", err=True)
            sys.exit(1)
        if strict:
            reglages.cfg.controles["mode_strict"] = True
            for profil in reglages.profils:  # chaque profil porte sa propre copie des contrôles
                profil.controles["mode_strict"] = True

        dict_resultats = run(source, reglages, base=base, export_csv=export_csv)

        chemin_base = base if base is not None else reglages.cfg.sortie.base
        click.echo(f"Enrichissement terminé -> {chemin_base}")
        for nom, table in dict_resultats.items():
            click.echo(f"  Filtre '{nom}' -> vue {table}")
        if not dict_resultats:
            click.echo("  (aucun filtre défini — seul le stock enrichi est généré)")

    except SystemExit:
        raise
    except Exception as e:
        click.echo(f"ERREUR inattendue : {e}", err=True)
        if verbose:
            click.echo(traceback.format_exc(), err=True)
        sys.exit(1)


@cli.command("exporter")
@click.option(
    "--base",
    "-b",
    type=click.Path(exists=False, path_type=Path),
    default=Path("resultats/stock.duckdb"),
    show_default=True,
    help="Base DuckDB du stock (propre au regen) à exporter.",
)
@click.option(
    "--dossier",
    "-d",
    type=click.Path(path_type=Path),
    default=Path("resultats"),
    show_default=True,
    help="Dossier des CSV exportés (un CSV par table : <table>.csv).",
)
@click.option(
    "--table",
    "-t",
    "tables",
    multiple=True,
    help="Table ou vue à exporter (répétable). Défaut : tout le regen (article_*, filtre_*, rapport_*, execution, vue_*).",
)
@click.option("--separateur", default=";", show_default=True, help="Séparateur de colonnes.")
@click.option("--encodage", default="utf-8", show_default=True, help="Encodage des CSV.")
def exporter(base: Path, dossier: Path, tables: tuple[str, ...], separateur: str, encodage: str) -> None:
    """Exporte des tables de la base en CSV (stock enrichi, filtres, rapports…)."""
    try:
        from types import SimpleNamespace

        from sapeg_regen_stock.depot import Depot

        if not base.exists():
            click.echo(f"ERREUR : base introuvable : {base}", err=True)
            sys.exit(1)
        depot = Depot(base, SimpleNamespace(separateur=separateur, encodage=encodage))
        try:
            a_exporter = list(tables) or depot.objets_regen()
            if not a_exporter:
                click.echo("Aucune table du regen dans la base.")
                return
            for table in a_exporter:
                chemin = depot.exporter(table, dossier / f"{table}.csv")
                click.echo(f"  {table} -> {chemin}")
        finally:
            depot.fermer()
    except SystemExit:
        raise
    except Exception as e:
        click.echo(f"ERREUR : {e}", err=True)
        sys.exit(4)
