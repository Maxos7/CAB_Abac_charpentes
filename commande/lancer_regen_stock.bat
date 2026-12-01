@echo off
cd /d "%~dp0"
if not exist "configs_regen.toml" cd /d "%~dp0.."
uv run sapeg-regen-stock regenerer --source "." --filtres "configs_filtre_regen.toml" --base "resultats\stock.duckdb" --config "configs_regen.toml"
