@echo off
cd /d "%~dp0"
if not exist "configs_calcul_vect.toml" cd /d "%~dp0.."
uv run abac-vect --toml-calcul "configs_calcul_vect.toml"