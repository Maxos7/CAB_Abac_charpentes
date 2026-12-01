# Régénération du stock (`sapeg-regen-stock`)

Transforme l'export SAPEG `ALL_PRODUIT_*.csv` en stocks utilisables par le calcul, **un par famille d'articles** (profil) :

| Objet de `resultats/stock.duckdb` | Contenu |
|--------|---------|
| table `article_<profil>` (ex. `article_bois_structure`) | **Une seule copie** des articles du profil, typés : `categories` en liste (`VARCHAR[]`), `disponible` et `classe_estimee` booléens, dimensions en `DOUBLE` |
| table `filtre_resultat` | Verdict de chaque filtre (`filtre`, `id_produit`, `statut` = retenu / exclu, `regle_violee`) |
| vue `vue_<filtre>` (ex. `vue_charpente`) | Les articles **retenus** par le filtre : c'est ce que lit le calcul |
| vue `vue_<filtre>_exclus` | Les articles exclus, avec la règle violée |
| tables `rapport_bilan`, `rapport_rejets`, `rapport_candidates`, `rapport_diff` | Rapports, une table par type, colonne `profil` |
| table `execution` | **Historique** : une ligne ajoutée à chaque exécution (date, statut `ok` / `bloque`, fichier source, empreintes, violations, bilans) |

Le regen écrit **dans sa propre base DuckDB** (`[sortie].base`, défaut `resultats/stock.duckdb`), dont il est le seul auteur. Les articles, le verdict des filtres et les vues sont écrits **dans une transaction** (tout ou rien) ; un filtre est une **vue** sur l'article (aucune copie des données). Aucun CSV par défaut : `export_csv = true` dans `[sortie]`, ou `sapeg-regen-stock exporter` (tables et vues), les écrit à la demande ; les listes sont alors jointes par « @ ». `abac-vect` attache cette base en lecture seule et lit la vue du filtre demandé. Les tables de l'ancienne organisation (`stock_enrichi_*`, `stock_<filtre>`, `regen_*`) sont supprimées au premier regen.

Lancement : `uv run sapeg-regen-stock regenerer --source "." --filtres configs_filtre_regen.toml --config configs_regen.toml`
Réglages : [modeles_config.md](../modeles_config.md).

## Architecture

```
reglages_defaut.toml ─┐                       ┌─ profil « bois_structure » ─► table article_<profil> ─► filtres (vues)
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
3. Lancer : le profil a sa table `article_<nom>` et ses lignes dans les rapports (colonne `profil`). Aucun code à modifier.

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

Les valeurs D24, GT24 et C18 sont des règles métier fournies par CAB. GT18/GT24 désignent le bois massif reconstitué (contrecollé, duo/trio) : classes qui correspondent directement aux classes C18/C24 des lamelles, dont le BMR reprend les propriétés (FNB, fiche produit n°7, mai 2018, NF EN 14080). Il reste à confirmer auprès du fabricant que les lamelles des articles contrecollés en stock sont bien C24 (aucune classe n'est écrite sur l'article).

## Catégories retenues (profil bois)

Confirmées par l'arborescence SAPEG : Bois collé (BMA, contrecollé, lamellé collé), Charpente (charpente, chevron, ossature, bois traité à cœur) et chêne équarri (`CB50179`). Non retenus : LVL et poutre en I (produits industriels sans classe EN 338 / EN 14080), liteaux, volige, panneaux, bardage, plot et avivé, exotique.

## Mettre à jour la table des catégories

La table est le fichier `src/sapeg_regen_stock/sapeg_regen_stock/donnees/categories_sapeg.csv` (`Code;Parent;Libelle;Niveau;Origine`, séparateur `;`, UTF-8). Pour la mettre à jour : **remplacer ce fichier**, sans toucher au code. Les branches de `configs_regen.toml` suivent la table : une sous-catégorie ajoutée sous une branche retenue est prise en compte sans modification. Un code du TOML absent de la nouvelle table arrête l'exécution avec un message.

## Solidité : validation, garde-fous et rapports

Le TOML étant la seule porte de réglage, le regen se protège lui-même (réglages : section `[controles]`, voir [modeles_config.md](../modeles_config.md)).

1. **Validation stricte du TOML** au démarrage : toute faute (clé inconnue, classe invalide, expression régulière invalide, code de catégorie absent de la table, champ de filtre inexistant…) est listée et arrête l'exécution (code 1).
2. **Garde-fous chiffrés** : minimum de produits chargés, % maximum de rejets (total et par cause), minimum de produits retenus par filtre, par profil. Violation dans un profil : **aucun stock n'est écrasé**, code de sortie 3.
3. **Rapports** écrits dans la base du regen, une table par type avec une colonne `profil` ; ils sont toujours écrits, même si un garde-fou bloque le stock :
   - `rapport_bilan` : nombre de lignes par cause et % du périmètre ;
   - `rapport_rejets` : un produit rejeté par ligne (cause, détail, libellé, ligne du CSV) ;
   - `rapport_diff` : écart avec l'exécution précédente (produits ajoutés, retirés, valeurs modifiées) ;
   - `rapport_candidates` (profil bois) : catégories **hors périmètre** dont les libellés ressemblent à du bois de structure (nouvelle catégorie SAPEG ?) ;
   - `execution` (une ligne **ajoutée** à chaque exécution, y compris une exécution bloquée : l'historique se constitue seul) : date, statut, fichier source, empreintes du CSV et de la configuration, compteurs de chaque profil.
4. **Mode strict** (`mode_strict = true` ou `--strict`) : les causes `causes_bloquantes` (classe illisible, incohérence libellé/colonnes, essence « Autre », doublon, attribut manquant…) arrêtent l'exécution.
5. **Empreinte de configuration** : colonne `config_hash` dans les CSV (hash des défauts, des deux TOML et de la table des catégories). Deux stocks avec le même hash ont été produits avec les mêmes réglages.

Codes de sortie : 0 succès, 1 configuration invalide, 2 colonnes manquantes dans le CSV **ou base verrouillée** (ouverte par un autre outil : `DETACH` puis relancer), 3 garde-fou violé, 4 erreur d'écriture. `--verbose` ajoute la trace complète des erreurs.

## Colonnes du stock enrichi (profil bois)

`id_produit`, `libelle`, `essence`, `b_mm`, `h_mm`, `L_max_m`, `classe_resistance`, `famille`, `id_config_materiau` (hash b|h|classe|L), `libelle_config_materiau`, `classe_dans_libelle`, `classe_estimee`, `qualite`, `disponible`, `stocke`, `categories`, `anomalie`, `fournisseur`, `statut_ingestion`, `raison_exclusion`, `ligne_csv_source`, `config_hash`. Colonnes et ordre réglables : `[sortie].colonnes_stock_enrichi` (ou `colonnes` dans le profil).

## Limites connues

- Les catégories de structure et les règles de classe estimée dépendent du contenu du libellé ; un changement de rédaction des libellés SAPEG peut les mettre en défaut. Le bilan d'exécution doit être relu.
- `id_config_materiau` est un hash tronqué à 8 caractères hexadécimaux (pas de détection de collision).
- Tests : `uv run pytest tests/test_regen_stock.py` (CSV synthétique, une ligne par cas métier). Écriture des tables de stock en **une seule transaction** DuckDB : un échec laisse le stock précédent intact. Les exclusions de périmètre (branche, unité, type) ne comptent pas dans `rejet_total_max_pct`.
- `abac-vect` sans `--stock` régénère le stock avec les mêmes réglages que la commande `sapeg-regen-stock` (`configs_regen.toml`, option `--toml-regen`) : le stock est identique quel que soit le point d'entrée.
- Le moteur de calcul (`abac-vect`) ne lit que le stock du profil bois ; il lit `classe_estimee` et `essence` (propagées jusqu'à la vue `abaque`), calcule par section distincte (classe, b, h) et rattache chaque article par `id_produit` ; sa propre clé `classe_b×h` n'est pas le hash `id_config_materiau` du regen.
- La détection de catégories candidates n'existe que pour le profil bois (elle repose sur des indices propres au bois).
- **Longueur récupérable dans le libellé** : au moins 3 produits (dont 103506, 103507 « lot de 4 ») ont la longueur à 0 en colonne mais « L.x m » dans le libellé ; la famille « tasseaux douglas 27x40 » disparaît entièrement (mère à longueur 0 + enfant rejeté pour incohérence).
- **Seuils des garde-fous** (10 %, 5 %, 35 %) : choisis sans historique ; à comparer à un historique d'exports.
- **Produits non couverts** : LVL et poutre en I (sans classe EN 338 / 14080), iroko et essences exotiques.
- **Classe estimée** : C18 (non spécifié), GT24 (contrecollé) et D24 (chêne QP1) sont des règles métier de CAB. GT = bois massif reconstitué, dont les propriétés sont celles des lamelles (FNB, fiche produit n°7) : il reste à confirmer auprès du fabricant que les lamelles sont C24.
- **Numéros de ligne** (`ligne_csv_source`) : décalés si des lignes mal formées ont été ignorées à la lecture.
