# Régénération du stock (`sapeg-regen-stock`)

Transforme l'export SAPEG `ALL_PRODUIT_*.csv` en stocks utilisables par le calcul, **un par famille d'articles** (profil) :

| Sortie | Contenu |
|--------|---------|
| `resultats/stock_enrichi.csv` | Profil `bois_structure` : produits de bois de structure retenus, avec essence, classe, annotations |
| `resultats/stock_charpente.csv` | Résultat du filtre (`configs_filtre_regen.toml`) : produits retenus et exclus avec la règle violée |
| un CSV par profil ajouté | ex. `resultats/stock_visserie.csv` |

Lancement : `uv run sapeg-regen-stock regenerer --source "." --filtres configs_filtre_regen.toml --config configs_regen.toml`
Réglages : [modeles_config.md](../modeles_config.md).

## Architecture

```
reglages_defaut.toml ─┐                       ┌─ profil « bois_structure » ─► stock_enrichi.csv ─► filtres
configs_regen.toml  ──┼─► Reglages (validés) ─┤
configs_filtre…toml ──┘                       └─ profil « visserie »        ─► stock_visserie.csv
                                    CSV SAPEG lu UNE fois, parcouru par chaque profil
```

| Module | Rôle |
|--------|------|
| `reglages.py` + `donnees/reglages_defaut.toml` | Profils d'article ; défauts, fusion avec `configs_regen.toml`, validation stricte |
| `chargeur.py` | Détection et lecture du CSV, périmètre, doublons, disponibilité, famille, identifiant ; `Extracteur` : calcule les attributs d'un profil selon ses `[[profil.attribut]]` |
| `extraction.py` | Briques : arbre des catégories (`donnees/categories_sapeg.csv`), texte, unités, classe, essence, hash |
| `filtres.py` | Règles de filtre, configuration d'un filtre, application |
| `sortie.py` | Écriture des CSV, rapports (bilan, rejets, diff, candidates, meta) et garde-fous |
| `pipeline.py`, `cli.py` | Orchestration, ligne de commande |

**Aucune valeur de réglage n'est écrite dans le code** : colonnes, unités, expressions régulières, essences, tolérances, valeurs de disponibilité, format d'identifiant et colonnes de sortie sont dans les TOML.

## Ajouter une famille d'articles (quincaillerie, panneaux…)

1. Ajouter un `[[profil]]` à `configs_regen.toml` (exemple commenté en fin de fichier) : `nom`, `sortie`, périmètre par `branches_incluses` (codes de `donnees/categories_sapeg.csv`).
2. Déclarer ses attributs avec des `[[profil.attribut]]` : une colonne du CSV, un motif cherché dans le libellé, une table de motifs ou une constante ; `requis`, `valeurs_acceptees` et `identifiant` pour les contrôles.
3. Lancer : le profil a ses propres rapports (`bilan_regen_<nom>.csv`…) et son stock. Aucun code à modifier.

Il n'y a **qu'un seul type de profil**. Le profil bois utilise les mêmes attributs, avec des **sources composites** qui encapsulent la logique propre au bois : `dimensions` (b, h, L), `classe_resistance` (lecture, estimation), `controle_libelle` et `essence`. Un profil peut les reprendre, ou les mélanger avec des attributs libres (ex. un attribut « traitement » ajouté au bois). Une logique qui ne se décrit avec aucune source demande une nouvelle source dans `chargeur.py` (classe `Extracteur`).

## Ce que contient l'export SAPEG

L'export n'a pas de colonnes de tri exploitables (constat sur l'export du 2026-10-23, 21 156 lignes) :

- `produit_mots_cles` : vide à 100 %. La classe, l'essence et les dimensions de contrôle viennent du **libellé**.
- `produit_categories` : codes `CBxxxxx` (plusieurs séparés par `@`), sans libellé. L'arborescence est fournie par la table `categories_sapeg.csv`.
- Dimensions : `produit_epaisseur` (b), `produit_largeur` (h), `produit_longueur`, toutes en cm.
- Longueur 0 : article « mère » à longueur variable ; ses déclinaisons (`code/400`) portent les longueurs réelles.
- `produit_commandable` = 1 fait foi pour la disponibilité ; `produit_logotype` (`ok_stocke`) sert de recoupement.

## Étapes de traitement (par ligne et par profil)

1. **Périmètre** : le produit doit avoir une catégorie sous une branche de `branches_incluses` (ou dans `categories`) et aucune sous `branches_exclues`. Les panneaux (ex. « Agencement > Panneau Massif > Lamellé collé ») sont dans une autre branche : exclus d'office.
2. **Attributs du produit** : `unite_vente` doit être dans `unites_vente_acceptees` ; le premier mot du libellé ne doit pas être dans `types_produit_exclus`.
3. **Doublon** d'`id_produit` : rejeté.
4. **Extraction des attributs**, dans l'ordre des `[[profil.attribut]]`. Pour le profil bois :
   - **Dimensions** : lecture avec unité, b = petite dimension, rejet si b, h ou L ≤ 0.
   - **Classe de résistance** : lue dans le libellé (classes C, GL, GT, avec espace ou tiret toléré : « C 24 », « GL-24h » ; les classes feuillus D ne sont **pas** lues, elles confondaient avec des diamètres comme D60). Un jeton qui ressemble à une classe sans être valide (« GL24 », « C14 », « C24M ») est **rejeté** (`classe_illisible`) ; un alias du TOML permet de l'accepter. Sans aucun jeton : classe **estimée** (voir ci-dessous) si `inclure_classe_estimee = true`, sinon rejet.
   - **Cohérence libellé / colonnes** : section « 63x175 » et longueur « L.5,10 m » comparées aux colonnes ; écart → rejet ou `anomalie` selon `controle_dimensions`.
   - **Essence** : toujours qualifiée.
5. **Disponibilité** et **stock** ; **famille** (chemin complet de la première catégorie reconnue) ; **identifiant** `id_config_materiau` (hash des colonnes du profil).

## Essence (non négociable : toujours renseignée)

Les 5 valeurs du questionnaire : **Épicéa, Douglas, Chêne, Pin, Autre**. Lue dans le libellé par la table `[essences].motifs` ; « Sapin/Épicéa » → Épicéa ; pin sylvestre, maritime, laricio → Pin ; toute essence non reconnue ou absente → **Autre**.

## Classe estimée

Un produit sans classe dans le libellé (KVH, tasseaux, bois d'ossature, contrecollé, pin, chêne QP1…) peut être intégré avec une classe estimée, annotée `classe_estimee = True`. Réglage `inclure_classe_estimee` du profil (valeur par défaut : `false` ; valeur actuelle de `configs_regen.toml` : `true`).

Priorité : 1) essence + qualité (`chene|QP1` → D24) ; 2) catégorie, branche entière (contrecollé `CB40003` → GT24 ; lamellé collé structure `CB40004` → GL24h) ; 3) `classe_defaut` (bois de charpente non spécifié = déclassé C18).

Les valeurs D24, GT24 et C18 sont des règles métier fournies par CAB ; GT24 est à confirmer auprès du fabricant.

## Catégories retenues (profil bois)

Confirmées par l'arborescence SAPEG : Bois collé (BMA, contrecollé, lamellé collé), Charpente (charpente, chevron, ossature, bois traité à cœur) et chêne équarri (`CB50179`). Non retenus : LVL et poutre en I (produits industriels sans classe EN 338 / EN 14080), liteaux, volige, panneaux, bardage, plot et avivé, exotique.

## Mettre à jour la table des catégories

La table est le fichier `src/sapeg_regen_stock/sapeg_regen_stock/donnees/categories_sapeg.csv` (`Code;Parent;Libelle;Niveau;Origine`, séparateur `;`, UTF-8). Pour la mettre à jour : **remplacer ce fichier**, sans toucher au code. Les branches de `configs_regen.toml` suivent la table : une sous-catégorie ajoutée sous une branche retenue est prise en compte sans modification. Un code du TOML absent de la nouvelle table arrête l'exécution avec un message.

## Solidité : validation, garde-fous et rapports

Le TOML étant la seule porte de réglage, le regen se protège lui-même (réglages : section `[controles]`, voir [modeles_config.md](../modeles_config.md)).

1. **Validation stricte du TOML** au démarrage : toute faute (clé inconnue, classe invalide, expression régulière invalide, code de catégorie absent de la table, champ de filtre inexistant…) est listée et arrête l'exécution (code 1).
2. **Garde-fous chiffrés** : minimum de produits chargés, % maximum de rejets (total et par cause), minimum de produits retenus par filtre, par profil. Violation dans un profil : **aucun stock n'est écrasé**, code de sortie 3.
3. **Rapports** écrits à côté du stock enrichi de chaque profil (`<nom>` = nom du profil) :
   - `bilan_regen_<nom>.csv` : nombre de lignes par cause et % du périmètre ;
   - `rejets_regen_<nom>.csv` : un produit rejeté par ligne (cause, détail, libellé, ligne du CSV) ;
   - `diff_regen_<nom>.csv` : écart avec l'exécution précédente (produits ajoutés, retirés, valeurs modifiées) ;
   - `categories_candidates_<nom>.csv` (profil bois) : catégories **hors périmètre** dont les libellés ressemblent à du bois de structure (nouvelle catégorie SAPEG ?) ;
   - `regen_meta.json` : date, fichier source, empreintes du CSV et de la configuration, compteurs de chaque profil.
4. **Mode strict** (`mode_strict = true` ou `--strict`) : les causes `causes_bloquantes` (classe illisible, incohérence libellé/colonnes, essence « Autre », doublon, attribut manquant…) arrêtent l'exécution.
5. **Empreinte de configuration** : colonne `config_hash` dans les CSV (hash des défauts, des deux TOML et de la table des catégories). Deux stocks avec le même hash ont été produits avec les mêmes réglages.

Codes de sortie : 0 succès, 1 configuration invalide, 2 colonnes manquantes dans le CSV, 3 garde-fou violé, 4 erreur d'écriture.

## Colonnes du stock enrichi (profil bois)

`id_produit`, `libelle`, `essence`, `b_mm`, `h_mm`, `L_max_m`, `classe_resistance`, `famille`, `id_config_materiau` (hash b|h|classe|L), `libelle_config_materiau`, `classe_dans_libelle`, `classe_estimee`, `qualite`, `disponible`, `stocke`, `categories`, `anomalie`, `fournisseur`, `statut_ingestion`, `raison_exclusion`, `ligne_csv_source`, `config_hash`. Colonnes et ordre réglables : `[sortie].colonnes_stock_enrichi` (ou `colonnes` dans le profil).

## Limites connues

- Les catégories de structure et les règles de classe estimée dépendent du contenu du libellé ; un changement de rédaction des libellés SAPEG peut les mettre en défaut. Le bilan d'exécution doit être relu.
- `id_config_materiau` est un hash tronqué à 8 caractères hexadécimaux (pas de détection de collision).
- Tests : `uv run pytest tests/test_regen_stock.py` (CSV synthétique, une ligne par cas métier). Écritures atomiques (fichiers .tmp puis remplacement). Les exclusions de périmètre (branche, unité, type) ne comptent pas dans `rejet_total_max_pct`.
- `abac-vect` sans `--stock` régénère le stock avec les mêmes réglages que la commande `sapeg-regen-stock` (`configs_regen.toml`, option `--toml-regen`) : le stock est identique quel que soit le point d'entrée.
- Le moteur de calcul (`abac-vect`) ne lit que le stock du profil bois ; il recalcule son propre identifiant de matériau (classe + section) et ne lit ni `classe_estimee` ni `essence` du regen : à traiter côté moteur.
- La détection de catégories candidates n'existe que pour le profil bois (elle repose sur des indices propres au bois).
