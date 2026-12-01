@echo off
cd /d "%~dp0"
if not exist "configs_regen.toml" cd /d "%~dp0.."
uv run sapeg-regen-stock regenerer --source "." --filtres "configs_filtre_regen.toml" --stock-enrichi "resultats\stock_enrichi.csv" --config "configs_regen.toml"
