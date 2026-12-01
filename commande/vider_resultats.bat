@echo off
cd /d "%~dp0"
echo Vidange des resultats...
if exist "resultats\abaque.duckdb" del /q "resultats\abaque.duckdb"
if exist "resultats\abaque.duckdb.wal" del /q "resultats\abaque.duckdb.wal"
if exist "resultats\abaque_complet_global.csv" del /q "resultats\abaque_complet_global.csv"
if exist "resultats\abaque_questionnaire.csv" del /q "resultats\abaque_questionnaire.csv"
if exist "resultats\verification_calcul.csv" del /q "resultats\verification_calcul.csv"
if exist "resultats\stock_charpente.csv" del /q "resultats\stock_charpente.csv"
if exist "resultats\stock_enrichi.csv" del /q "resultats\stock_enrichi.csv"
echo Resultats vides. stock.duckdb (historique des regens) est conserve : le supprimer a la main si besoin.
pause
