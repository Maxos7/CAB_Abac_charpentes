"""Interface CLI sapeg_regen_stock — point d'entrée click.

Ce module ne contient que le parsing des arguments (Principe X).
La logique est déléguée à pipeline.run().
"""

from __future__ import annotations

import sys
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
    "--stock-enrichi",
    "-o",
    type=click.Path(exists=False, path_type=Path),
    default=None,
    help="Chemin du CSV stock_enrichi.csv de sortie.",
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
    stock_enrichi: Path | None,
    config: Path | None,
    strict: bool,
    verbose: bool,
) -> None:
    """Filtre et enrichit le fichier stock SAPEG.

    Codes de sortie :
        0 — Succès
        1 — Erreur de configuration
        2 — Colonnes manquantes dans le CSV stock
        3 — Garde-fou violé (stock existant non écrasé)
        4 — Erreur d'écriture fichier de sortie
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

        dict_résultats = run(source, reglages, stock_enrichi)

        click.echo("Enrichissement terminé.")
        for nom, chemin in dict_résultats.items():
            click.echo(f"  Filtre '{nom}' -> {chemin}")
        if not dict_résultats:
            click.echo("  (aucun filtre défini — seul le stock enrichi est généré)")

    except SystemExit:
        raise
    except Exception as e:
        click.echo(f"ERREUR inattendue : {e}", err=True)
        sys.exit(1)
