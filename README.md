# CAB_Abac_Charpentes

## `sapeg-regen-stock` — Régénération du stock SAPEG

Lit le fichier d'export SAPEG (`ALL_PRODUIT_*.csv`), enrichit chaque ligne (propriétés mécaniques EC5) et produit des CSV filtrés prêts pour le pipeline de calcul.

## `abac-vect` — Pipeline EC5 vectorisé

Génère des abaques de portées admissibles pour les pièces de charpente (pannes, solives, chevrons) selon l'Eurocode 5. Toutes les portées, combinaisons EC0 et sections sont traitées en une seule passe NumPy ; le calcul porte sur les **sections distinctes** (pas sur chaque article du stock).

Vérifications : flexion et double flexion (§6.1.6), effort tranchant (§6.1.7), appui (§6.1.5), déversement (§6.3.3, intégré à la flexion), flambement (§6.3.2), effort normal et flexion composée (chevron), compression oblique (chevron), ELS flèches (instantanée, finale, second œuvre).

Résultat : une base DuckDB `resultats/abaque.duckdb` (vue `abaque`) et des CSV de sortie configurables. Les résultats sont un outil de **prédimensionnement** : voir [docs/Reserve.md](docs/Reserve.md) pour le périmètre et les limites connues.

---

# Installation

Nécessite [UV](https://docs.astral.sh/uv/getting-started/installation/) :
```
winget install --id=astral-sh.uv -e
```
Les dépendances Python sont installées automatiquement par UV au premier lancement.

| Paquet | Usage |
|--------|-------|
| `numpy` | Calcul vectorisé |
| `pandas` | Lecture/écriture CSV |
| `pydantic` | Validation des configs TOML |
| `loguru` | Journalisation |
| `duckdb` | Bases du stock (`stock.duckdb`) et des résultats (`abaque.duckdb`) |

---

# Configuration

Référence complète des paramètres : **[modeles_config.md](modeles_config.md)**

| Fichier | Rôle |
|---------|------|
| `configs_regen.toml` | Ingestion du fichier SAPEG (encodage, séparateur, mappage colonnes) |
| `configs_filtre_regen.toml` | Filtres appliqués au stock (classes, plages de dimensions…) |
| `configs_entree_vect.toml` | Mappage CSV stock → noms internes du moteur EC5 |
| `configs_calcul_vect.toml` | Configurations de calcul EC5 (charges, géométrie, type poutre) |
| `configs_sortie_vect.toml` | Vues de sortie, créées dans `resultats/abaque.duckdb` (`vue_<nom>`) ; seules celles portant `csv = true` écrivent un CSV (le questionnaire). `--vues-seulement` les régénère sans recalcul |

---

# Exécution

## `abac-vect`

Stock détecté automatiquement (`ALL_PRODUIT_*.csv` dans le répertoire courant) :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml
```
Avec fichier d'entrée CSV personnalisé :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --toml-entree configs_entree_vect.toml
```
Source dans un autre répertoire :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --source "C:\SAPEG\exports"
```
Stock fourni directement en CSV (sans régénération) :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --stock "mon_stock.csv"
```
Régénérer seulement les CSV de vues depuis la base existante (sans recalcul) :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --vues-seulement
```
Exporter aussi toute la vue en CSV (très volumineux, plusieurs dizaines de Go) :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --export-complet
```
Afficher le détail des calculs :
```
uv run abac-vect --toml-calcul configs_calcul_vect.toml --verbose
```

### Lire les résultats

Deux bases, chacune écrite par un seul programme : `resultats/stock.duckdb` (le stock, par `sapeg-regen-stock`) et `resultats/abaque.duckdb` (les résultats, par `abac-vect`). Elles se lisent en lecture seule (jamais pendant une écriture) :
```sql
ATTACH 'resultats/abaque.duckdb' AS ab (READ_ONLY);
ATTACH 'resultats/stock.duckdb' AS stock (READ_ONLY);
SELECT verifie_raison, count(*) FROM ab.abaque GROUP BY 1 ORDER BY 2 DESC;
SELECT * FROM stock.vue_charpente LIMIT 10;          -- articles retenus par le filtre
SELECT * FROM stock.vue_charpente_exclus LIMIT 10;   -- exclus, avec la règle violée
SELECT * FROM stock.execution;                        -- historique des regens
SELECT * FROM ab.vue_questionnaire LIMIT 10;   -- les vues de sortie sont dans la base
```
Si une base est ouverte dans un éditeur (VSCodium…) pendant un calcul ou un regen, le programme s'arrête avec un message clair (code 2) : fermer la connexion (`DETACH`) puis relancer. Les bases sont écrites dans un fichier `.tmp` puis substituées seulement en cas de succès : un calcul interrompu ne détruit jamais la base précédente. `--verbose` affiche aussi la trace complète des erreurs.

Colonnes : [docs/COLONNES_ABAQUE.md](docs/COLONNES_ABAQUE.md). Dans VSCodium, l'extension « DuckDB » sait attacher le fichier.

### Tests

```
uv run pytest
```

## `sapeg-regen-stock`

```
uv run sapeg-regen-stock regenerer --source "." --filtres "configs_filtre_regen.toml" --base "resultats/stock.duckdb" --config "configs_regen.toml"
```

Le regen écrit dans **sa propre base** `resultats/stock.duckdb` (`article_<profil>` (un article par ligne, typé : `categories` en liste, `disponible` booléen), `filtre_resultat` (verdict de chaque filtre), les vues `vue_<filtre>` (articles retenus) et `vue_<filtre>_exclus`, les rapports `rapport_bilan`, `rapport_rejets`, `rapport_candidates`, `rapport_diff` (colonne `profil`) et l'historique `execution` (une ligne ajoutée à chaque exécution)) ; aucun CSV par défaut. Export à la demande :
```
uv run sapeg-regen-stock exporter --base "resultats/stock.duckdb" --dossier "resultats"
```
(ou `export_csv = true` dans `[sortie]` de `configs_regen.toml`). `abac-vect` attache cette base en lecture seule, lit la vue du filtre demandé (`--filtre charpente` → `vue_charpente`) et en copie le contenu dans `abaque.duckdb` (tables `stock_source` et `stock_source_origine`)

Règles de tri, attribution de l'essence et de la classe, mise à jour de la table des catégories : [docs/REGEN_STOCK.md](docs/REGEN_STOCK.md).

---

# Documentation

| Document | Contenu |
|---|---|
| [modeles_config.md](modeles_config.md) | Tous les paramètres des fichiers `.toml` |
| [docs/processus_calcul_detaille.md](docs/processus_calcul_detaille.md) | Pipeline, formules EC0/EC1/EC5, hypothèses, carte du code |
| [docs/COLONNES_ABAQUE.md](docs/COLONNES_ABAQUE.md) | Colonnes de la vue `abaque` et des CSV |
| [docs/ETAT_FLECHES.md](docs/ETAT_FLECHES.md) | Flèches ELS, cas témoin MD Bat, critères par axe |
| [docs/Reserve.md](docs/Reserve.md) | Périmètre, limites connues, réserves |
| [docs/REGEN_STOCK.md](docs/REGEN_STOCK.md) | Régénération du stock SAPEG |
| [docs/QUESTIONNAIRE.md](docs/QUESTIONNAIRE.md) | Questionnaire adhérents, architecture, format de sortie, e-mails |
| [docs/methodologie_controle_randomise.md](docs/methodologie_controle_randomise.md) | Méthode de contrôle des sorties |

---

# Licence

Distribué sous licence **[EUPL v1.2](LICENSE)**.
Copyright (c) 2024-2026 Josselin SCHULER — CAB Abac Charpentes
