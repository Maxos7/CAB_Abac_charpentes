# Modèles de configuration

Ce documment regroupe un enssemble de paramétre utilisable pour la configuration des différent fichier de réglage en .toml.
Le .toml et un standard d'écriture texte ou un enssemble de paramétre est déclarée.
- Un groupe de paramétre est ouvet avec  "[~~~]"
- Un paramétre est definie par une Clef = Valeur

Suit ci dessous, pour chaque fichier .toml, les groupement de paramétre, leur paramétre, et leux valeurs possible !

# `configs_regen.toml` — Réglages du regen stock SAPEG

## Principe : un fichier de défauts + un fichier de différences

- **`src/sapeg_regen_stock/sapeg_regen_stock/donnees/reglages_defaut.toml`** (livré avec l'application) contient la valeur par défaut de **tous** les réglages. C'est aussi la liste des réglages autorisés : une clé absente de ce fichier est refusée avec un message (« voulez-vous dire … ? »).
- **`configs_regen.toml`** ne contient que ce qui **diffère** des défauts, plus les `[[profil]]`.
- Les valeurs de `configs_regen.toml` remplacent celles des défauts ; les **listes** sont remplacées en bloc, les **tables** sont fusionnées clé par clé.
- Au démarrage, tout est validé (toutes les erreurs d'un coup, code de sortie 1) : clé ou section inconnue, mauvais type, expression régulière invalide, classe de résistance invalide, essence inconnue, code de catégorie absent de la table, cause inconnue, colonne de sortie inexistante, type de règle ou champ de filtre inexistant.

## Sections communes à tous les articles

| Section | Rôle | Réglages principaux |
|---------|------|---------------------|
| `[ingestion]` | Lecture du CSV SAPEG | `encodage`, `separateur`, `pattern_fichier`, `fichier_categories` (vide = table livrée) |
| `[mappage_colonnes]` | Nom interne = colonne du CSV | `code_article`, `designation`, `famille`, `disponibilite`, `longueur`, `largeur`, `hauteur`, `classe`, `fournisseur`, `categories`, `unite_vente`, `statut`, `stocke`. Vide = détection par `[alias_colonnes]`. Colonne mappée absente du CSV : arrêt (sauf `categories`, `unite_vente`, `statut`, `stocke`, ignorées si absentes) |
| `[alias_colonnes]` | Candidats de détection automatique | une liste de noms par champ |
| `[unites]` | Unités des dimensions | `suffixe_colonne` (`_unite`), `defaut`, tables libres `facteurs_mm` (unité → mm) et `defaut_par_prefixe` (`produit_ = "cm"`) |
| `[extraction]` | Expressions régulières des libellés | `regex_dimensions`, `regex_longueur`, `regex_qualite`, `regex_jeton_classe`, `tolerance_section_mm`, `tolerance_longueur_m` |
| `[classes]` | Classes de résistance | `lisibles` (acceptées dans un libellé), `valides` (acceptées comme réglage) |
| `[essences]` | Essences | `couvertes` (essences du questionnaire), `autre`, `motifs` (liste ordonnée `{ motif, nom }`) |
| `[disponibilite]` | Disponibilité | `valeurs_vraies` (colonne « disponibilite »), `prefixe_stocke` (colonne « stocke ») |
| `[id_materiau]` | Identifiant d'article | `prefixe`, `longueur_hex` |
| `[sortie]` | Base DuckDB du stock (propre au regen) et export CSV | `base` (défaut `resultats/stock.duckdb` : base du stock, **propre au regen**, seul à y écrire), `export_csv` (défaut `false` : écrit aussi les CSV aux chemins `sortie` des profils et filtres ; sinon `sapeg-regen-stock exporter` plus tard), `encodage`, `separateur` (format des CSV exportés), `diff_ignorer`, `format_libelle_config` (colonne `libelle_config_materiau`, pour les profils qui produisent `b_mm`, `h_mm`, `classe_resistance`, `L_max_m`) |
| `[controles]` | Garde-fous communs | voir ci-dessous |

### `[controles]`

Si un garde-fou est violé, **aucun stock n'est écrasé** (code de sortie 3) ; les rapports sont écrits.

| Paramètre | Type | Défaut | Notes |
|-----------|------|--------|-------|
| `mode_strict` | bool | `false` | `true` (ou option `--strict`) : toute cause de `causes_bloquantes` présente arrête l'exécution |
| `causes_bloquantes` | liste | voir défauts | Causes du bilan rendues bloquantes par le mode strict |
| `produits_charges_min` | entier | `0` | Nombre minimum de produits chargés (par profil) |
| `rejet_total_max_pct` | nombre 0–100 | `100` | % maximum de rejets parmi les produits du périmètre |
| `filtre_retenus_min` | entier | `1` | Chaque filtre doit retenir au moins ce nombre de produits |
| `branches_candidates_ignorees` | liste de codes | `[]` | Branches connues comme non concernées, exclues du rapport des catégories candidates |
| `mots_structure` | liste | voir défauts | Mots (sans accent) qui font ressembler un libellé à du bois de structure |

`[controles.rejet_max_pct]` : `cause = pourcentage`, maximum par cause parmi les produits du périmètre. Causes connues : `branche_exclue`, `unite_vente_non_acceptee`, `type_produit_exclu`, `dimensions_non_numeriques`, `dimensions_nulles`, `id_produit_en_double`, `classe_illisible`, `classe_absente_estimable`, `classe_non_detectee`, `dimensions_incoherentes_libelle`, `attribut_manquant`, `attribut_invalide`, `essence_autre`, `anomalie_conservee`.

## `[[profil]]` — une famille d'articles

Un profil = une famille d'articles (bois de structure, quincaillerie…) avec son périmètre, ses attributs et sa sortie. Il n'y a **qu'un seul type de profil** : ses attributs se composent avec des `[[profil.attribut]]`. Ajouter une famille = ajouter un `[[profil]]`, sans toucher au code. Le CSV SAPEG est lu une fois ; chaque profil le parcourt ; chaque profil écrit son propre stock enrichi et ses propres rapports.

| Paramètre | Type | Défaut | Notes |
|-----------|------|--------|-------|
| `nom` | texte | — | **Obligatoire**, unique. Suffixe des rapports et lien des filtres |
| `sortie` | texte | — | **Obligatoire**, unique : CSV du stock enrichi |
| `branches_incluses` | liste de codes | `[]` | Un code désigne la **branche entière** (nœud + descendants dans la table des catégories). Liste vide = pas de restriction |
| `branches_exclues` | liste de codes | `[]` | Branches retirées du périmètre (prioritaire sur `branches_incluses`) |
| `categories` | liste de codes | `[]` | Catégories individuelles (sans descendants) ajoutées au périmètre |
| `unites_vente_acceptees` | liste | `[]` | Valeurs acceptées de la colonne `unite_vente` ; vide = pas de contrôle |
| `types_produit_exclus` | liste | `[]` | Premier mot du libellé, sans accent et en minuscules |
| `mots_exclus_libelle` | liste | `[]` | Sous-chaînes cherchées n'importe où dans le libellé — à éviter, préférer les attributs ci-dessus |
| `identifiant` | liste | `[]` | Champs hachés pour `id_config_materiau` ; vide = pas d'identifiant |
| `colonnes`, `colonnes_filtre` | liste | `[]` | Colonnes de sortie ; vide = colonnes communes + attributs du profil |
| `[profil.controles]` | table | `{}` | Surcharge des garde-fous communs pour ce profil |

Un code absent de la table des catégories arrête l'exécution avec un message.

### `[[profil.attribut]]` : les attributs du profil

Chaque attribut est une table `[[profil.attribut]]`, traitée **dans l'ordre**. Si un attribut rejette le produit, le rejet est compté (cause) et tracé.

**Sources simples** (un attribut = un `nom` + d'où vient sa valeur) :

| `source` | Clés | Valeur |
|----------|------|--------|
| `colonne` | `colonne`, `unite_cible` | Valeur d'une colonne du CSV ; `unite_cible = "mm"` convertit vers cette unité (`[unites]`) |
| `libelle` | `motif` | Expression régulière cherchée dans le libellé ; le groupe 1 (sinon le texte entier) est la valeur |
| `table` | `motifs` | Liste `{ motif = "regex", valeur = "…" }` ; le premier qui correspond gagne |
| `constante` | `valeur` | Valeur fixe |

Clés communes aux sources simples : `nom` (**obligatoire**, unique, différent des champs communs), `type` (`texte` par défaut, `nombre`, `entier`), `requis` (`true` : produit rejeté si absent, cause `attribut_manquant`), `defaut`, `valeurs_acceptees` (liste ; hors liste : rejet `attribut_invalide`).

**Sources composites** : une brique de logique qui produit **plusieurs champs de noms fixes** (pas de `nom`), chacune au plus une fois par profil :

| `source` | Champs produits | Rôle et réglages |
|----------|-----------------|------------------|
| `dimensions` | `b_mm`, `h_mm`, `L_max_m` | Dimensions depuis les colonnes longueur/largeur/hauteur et leurs unités ; b = petite dimension ; rejet si une dimension est nulle |
| `classe_resistance` | `classe_resistance`, `classe_dans_libelle`, `classe_estimee`, `qualite` | Classe lue dans le libellé ; un jeton qui ressemble à une classe sans être valide est **rejeté** (`classe_illisible`). Sans classe écrite : estimée si `inclure_estimee = true`. Réglages : `inclure_estimee` (défaut `false`), `classe_defaut` (défaut `"C18"`), tables `[profil.attribut.classes_par_categorie]` (`CODE = "classe"`, vaut pour toute la branche), `[profil.attribut.classes_essence_qualite]` (`"essence|qualité" = "classe"`, essence sans accent, prioritaire) et `[profil.attribut.alias]` (`"jeton" = "classe"` pour accepter un jeton mal écrit). Priorité d'estimation : essence+qualité, puis catégorie, puis `classe_defaut` |
| `controle_libelle` | `anomalie` | Compare section et longueur du libellé aux colonnes (tolérances de `[extraction]`). `mode = "exclure"` (défaut, rejet) ou `"avertir"` (conserve + colonne `anomalie`). Doit venir **après** `dimensions` |
| `essence` | `essence` | Essences du questionnaire (`[essences]`) ou « Autre » ; jamais vide |

Exemple (profil bois, colonnes de sortie et identifiant à adapter) :

```toml
[[profil]]
nom    = "bois_structure"
sortie = "resultats/stock_enrichi.csv"   # chemin du CSV d'EXPORT (écrit seulement si export_csv) ; table : article_bois_structure
branches_incluses      = ["CB30001", "CB30002", "CB50179"]
branches_exclues       = ["CB40005", "CB40006", "CB40011"]
unites_vente_acceptees = ["u"]
types_produit_exclus   = ["planche", "debit"]
identifiant = ["b_mm", "h_mm", "classe_resistance", "L_max_m"]

[[profil.attribut]]
source = "dimensions"

[[profil.attribut]]
source          = "classe_resistance"
inclure_estimee = true
classe_defaut   = "C18"

  [profil.attribut.classes_par_categorie]
  CB40003 = "GT24"          # contrecollé
  CB40004 = "GL24h"         # lamellé collé structure

  [profil.attribut.classes_essence_qualite]
  "chene|QP1" = "D24"

[[profil.attribut]]
source = "controle_libelle"
mode   = "exclure"

[[profil.attribut]]
source = "essence"

[[profil.attribut]]                 # attribut libre ajouté au même profil
nom    = "traitement"
source = "libelle"
motif  = '\bCL\s?([1-5])\b'
```

Exemple quincaillerie :

```toml
[[profil]]
nom        = "visserie"
sortie     = "resultats/stock_visserie.csv"
branches_incluses = ["CB20224"]
identifiant = ["type_article", "diametre_mm", "longueur_mm"]

  [[profil.attribut]]
  nom = "type_article"
  source = "table"
  requis = true
  motifs = [ { motif = '^vis\b', valeur = "Vis" }, { motif = 'boulon', valeur = "Boulon" } ]

  [[profil.attribut]]
  nom = "diametre_mm"
  source = "libelle"
  motif = '(\d+(?:[.,]\d+)?)\s*[xX*]'
  type = "nombre"
```

# `configs_filtre_regen.toml` — Filtres stock

## `[[filtre]]`

| Paramètre | Type | Obligatoire | Défaut | Notes |
|-----------|------|:-----------:|--------|-------|
| `nom` | str | **Oui** | — | Identifiant unique |
| `sortie` | str | **Oui** | — | Chemin du CSV filtré en sortie |
| `description` | str | Non | `""` | Texte libre |
| `profil` | str | Non | premier profil | Profil dont le filtre s'applique ; les règles portent sur les champs de ce profil |

---

## `[[filtre.regles]]`

Toutes les règles sont combinées en ET logique. Discriminées par `type`.

### `type = "egal"`

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `champ` | str | **Oui** | Nom de colonne CSV |
| `valeur` | str \| float \| int | **Oui** | Comparaison insensible à la casse pour str |

### `type = "plage"`

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `champ` | str | **Oui** | Colonne numérique |
| `min` | float | Non* | Borne inférieure inclusive |
| `max` | float | Non* | Borne supérieure inclusive |

*Au moins `min` ou `max` doit être défini.

### `type = "liste"`

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `champ` | str | **Oui** | Colonne à tester |
| `valeurs` | list[str \| float \| int] | **Oui** | Appartenance à la liste |

### `type = "non_nul"`

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `champ` | str | **Oui** | Rejette : `None`, `""`, `NaN` |

```toml
[[filtre]]
nom         = "charpente"
sortie      = "resultats/stock_charpente.csv"   # CSV d'export des articles retenus (si export_csv) ; vues : vue_charpente et vue_charpente_exclus
description = "Produits charpente bois massif"

  [[filtre.regles]]
  type    = "liste"
  champ   = "classe_resistance"
  valeurs = ["C24", "GL24H"]

  [[filtre.regles]]
  type  = "plage"
  champ = "b_mm"
  min   = 45.0

  [[filtre.regles]]
  type  = "plage"
  champ = "h_mm"
  min   = 100.0
```

# `configs_entree_vect.toml` — Ingestion CSV stock pour le calcul

## `[filtrage]` — entree_vect

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `colonne` | str | Non | Nom de colonne après mappage. Section `[filtrage]` absente : aucun filtre (le stock est déjà filtré par la vue du regen). Colonne indiquée mais absente du stock : erreur |
| `valeur` | str | Non | Valeur qui rend une ligne valide |

---

## `[section]` — entree_vect

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `colonne_forme` | str | Non | Colonne CSV : `"rectangle"` (défaut) \| `"rond"` \| `"custom"` |
| `colonne_diametre` | str | Non | Diamètre [mm] pour forme `"rond"` |

---

## `[mappage_colonnes]` — entree_vect

| Clé interne | Obligatoire dans CSV | Description |
|-------------|:--------------------:|-------------|
| `b_mm` | **Oui** | Largeur de section [mm] |
| `h_mm` | **Oui** | Hauteur de section [mm] |
| `classe_resistance` | **Oui** | Classe EN 338 / EN 14080 |
| `id_produit` | Non | Code article SAPEG — propagé en sortie |
| `libelle` | Non | Désignation commerciale — propagée en sortie |
| `statut_filtre` | Non | Colonne statut (valeur attendue : `"retenu"`) |
| `statut_ingestion` | Non | Alternative statut (valeur attendue : `"valide"`) |
| `L_max_m` | Non | Longueur commerciale max [m] |
| `forme_section` | Non | Forme : `"rectangle"` \| `"rond"` \| `"custom"` |
| `d_mm` | Non | Diamètre [mm] — forme `"rond"` |
| `A_cm2` | Non | Aire [cm²] — forme `"custom"` |
| `I_y_cm4` | Non | Moment quadratique axe fort [cm⁴] — forme `"custom"` |
| `I_z_cm4` | Non | Moment quadratique axe faible [cm⁴] — forme `"custom"` |
| `W_y_cm3` | Non | Module résistant axe fort [cm³] — forme `"custom"` |
| `W_z_cm3` | Non | Module résistant axe faible [cm³] — forme `"custom"` |
| `A_eff_cisaillement_cm2` | Non | Section efficace cisaillement [cm²] — forme `"custom"` |
| *toute autre clé* | Non | Renommage de colonnes parasites (ex: `famille_stock = "famille"`) |

> `id_config_materiau` n'est jamais lu depuis le CSV — généré automatiquement par le moteur.


```toml
[filtrage]
colonne = "statut_filtre"   # ou "statut_ingestion"
valeur  = "retenu"          # ou "valide"

[section]
colonne_forme    = "forme_section"   # "rectangle" | "rond" | "custom"
colonne_diametre = "d_mm"

[mappage_colonnes]
# — Obligatoires —
b_mm              = "b_mm"
h_mm              = "h_mm"
classe_resistance = "classe_resistance"
# — Optionnelles sortie —
id_produit        = "id_produit"
libelle           = "libelle"
# — Optionnelles filtrage —
statut_filtre     = "statut_filtre"
# statut_ingestion = "statut_ingestion"
# — Optionnelle enrichissement —
L_max_m           = "L_max_m"
# — Anti-conflit (colonne "famille" du CSV → renommée) —
famille_stock     = "famille"
```

---

# `configs_calcul_vect.toml` — Configurations de calcul EC5


## `[[config_calcul]]`

Les champs marqués **multi-val.** acceptent un scalaire ou une liste → produit cartésien automatique.

| Paramètre | Type | Oblig. | Défaut | Multi-val. | Valeurs / Notes |
|-----------|------|:------:|--------|:----------:|-----------------|
| `id_config_calcul` | str | **Oui** | — | Non | Identifiant unique |
| `type_poutre` | str | **Oui** | — | Non | `"PanneDeversee"`, `"PanneAplomb"`, `"Solive"`, `"Sommier"`, `"Chevron"` |
| `usage` | str | **Oui** | — | Non | Clé dans `limites_fleche_ec5.csv` (ex: `"panne_standard"`, `"plancher_courant"`) |
| `L_min_m` | float | Non | `1.0` | Oui | Longueur minimale [m] |
| `L_max_m` | float | Non | `8.0` | Oui | Longueur maximale [m] |
| `pas_longueur_m` | float | Non | `0.10` | Non | Pas de discrétisation [m] |
| `pente_deg` | float | Non | `0.0` | Oui | Pente rampant [°] |
| `entraxe_m` | float | Non | `0.60` | Oui | Entraxe entre poutres [m] |
| `classe_service` | int | Non | `1` | Oui | **1**, 2 ou 3 |
| `g_k_kNm2` | float | Non | `0.0` | Oui | Charge permanente **totale** G1 + G2 [kN/m²], hors poids propre de la pièce ; doit être ≥ `g2_k_kNm2` (le moteur en déduit G1 = g_k − g2_k) |
| `g2_k_kNm2` | float | Non | `0.0` | Oui | Part fragile G2 **incluse dans** `g_k_kNm2` [kN/m²] (carrelage, chape, cloisons), toujours défavorable |
| `q_k_kNm2` | float | Non | `0.0` | Oui | Charges variables Q [kN/m²] |
| `categorie_q` | str | Non | `"H"` | Non | `"H"`, `"A"` à `"G"` — lookup ψ EC5 |
| `s_k_kNm2` | float | Non | `0.0` | Oui | Neige **au sol** S [kN/m²] (projection horizontale) ; le moteur applique μ₁(pente) et cos α (ne pas donner la valeur de toiture) |
| `w_k_kNm2` | float | Non | `0.0` | Oui | Pression vent W [kN/m²] |
| `type_toiture_vent` | str | Non | `"1_pan"` | Non | `"1_pan"`, `"2_pans"`, `"terrasse"` |
| `c_pe_pression` | float | Non | CSV (0,8) | Non | Force c_pe en pression (vent ⊥ rampant) |
| `c_pe_depression` | float | Non | CSV (0,6) | Non | Force c_pe en soulèvement : active la combinaison G favorable `ELU_STR_Gfav+W` (valeur par défaut simplifiée, à valider) |
| `altitude_m` | float | Non | `200.0` | Oui | > 1000 m : ψ « neige_altitude » et neige en moyen terme (la valeur de `s_k_kNm2` reste à fournir) |
| `duree_charge_q` | str | Non | selon `categorie_q` | Non | Force la durée de Q : `permanent`, `long_terme`, `moyen_terme`, `court_terme`, `instantane` (cat. E = long terme par défaut) |
| `poids_propre_masse_volumique` | str | Non | `"moyenne"` | Non | `"moyenne"` (ρ_mean, EN 338) ou `"caracteristique"` (ρ_k) |
| `deversement_charge_rive_comprimee` | bool | Non | `true` | Non | `true` : l_ef = 0,9·l + 2·h (EC5 Tab. 6.1) ; `false` : l_ef = l |
| `double_flexion` | bool | Non | `false` | Non | Active vérifications double flexion ELU §6.1.6 (toujours active pour `PanneAplomb`) |
| `fleches_double` | bool | Non | `false` | Non | Active calcul bi-axe ELS flèche (forcé `true` si `double_flexion=true`) |
| `contre_fleche_mm` | float | Non | `0.0` | Non | Pré-cambrure soustraite de w_fin et w_2 [mm] (pas de `w_inst`, EC5 §7.2) |
| `second_oeuvre` | bool | Non | `false` | Non | Active ELS flèche second-œuvre (w_2) |
| `limite_fleche_inst` | float | Non | — | Non | Override limite ELS instantanée [L/x], > 0 |
| `limite_fleche_fin` | float | Non | — | Non | Override limite ELS finale [L/x] |
| `limite_fleche_2` | float | Non | — | Non | Override limite ELS second-œuvre [L/x] |
| `longueur_appui_mm` | float | Non | `50.0` | Oui | Longueur d'appui EC5 §6.1.5 [mm] |
| `marge_longueur_article_mm` | float | Non | `2 × longueur_appui_mm` | Non | Marge ajoutée à la portée : un article doit mesurer au moins portée + marge, sinon il est marqué `longueur_dépassée`. Protège d'une portée saisie sans les appuis |
| `k_c90` | float | Non | `1.0` | Oui | Facteur appui k_c90 EC5 §6.1.5(4) |
| `entraxe_antideversement_mm` | float | Non | `0.0` | Non | 0 = longueur complète [mm] |

---

## `[[config_calcul.filtres]]`

| Paramètre | Type | Obligatoire | Valeurs possibles |
|-----------|------|:-----------:|-------------------|
| `champ` | str | **Oui** | Attribut de `ConfigMatériauVect` : `"classe_resistance"`, `"b_mm"`, `"h_mm"`, `"famille"`… |
| `operateur` | str | **Oui** | `"=="`, `"!="`, `">="`, `"<="`, `">"`, `"<"`, `"in"` |
| `valeur` | str \| float \| int \| list | **Oui** | Liste si `operateur = "in"`, scalaire sinon |

### Modèle Panne déversée

```toml
[[config_calcul]]
id_config_calcul = "PANNE_DEVERSEE"
type_poutre       = "PanneDeversee"
usage             = "panne_standard"

L_min_m           = 2.0
L_max_m           = 12.0
pas_longueur_m    = 0.25

pente_deg         = [40]
entraxe_m         = [1.2]
classe_service    = 1

g_k_kNm2          = [0.40]
g2_k_kNm2         = [0.17]   # second œuvre/fragile (si second_oeuvre = true)
q_k_kNm2          = 0.0
categorie_q       = "H"
s_k_kNm2          = 0.45   # neige au sol (μ1 appliqué par le code)
w_k_kNm2          = 0.0

double_flexion             = true
fleches_double             = true
contre_fleche_mm           = 0.0
second_oeuvre              = true
entraxe_antideversement_mm = 0.0
longueur_appui_mm          = 50.0
```

### Modèle Panne aplomb

```toml
[[config_calcul]]
id_config_calcul = "PANNE_APLOMB"
type_poutre       = "PanneAplomb"
usage             = "panne_standard"

L_min_m           = 2.0
L_max_m           = 8.0
pas_longueur_m    = 0.25

pente_deg         = [30, 45]
entraxe_m         = [1.2]
classe_service    = 1

g_k_kNm2          = 0.40
q_k_kNm2          = 0.0
categorie_q       = "H"
s_k_kNm2          = 0.45   # neige au sol (μ1 appliqué par le code)
w_k_kNm2          = 0.0

entraxe_antideversement_mm = 0.0
longueur_appui_mm          = 60.0
```

### Modèle Solive de plancher

```toml
[[config_calcul]]
id_config_calcul = "SOLIVE_PLANCHER"
type_poutre       = "Solive"
usage             = "plancher_courant"

L_min_m           = 2.0
L_max_m           = 6.0
pas_longueur_m    = 0.25

pente_deg         = 0.0
entraxe_m         = [0.60]
classe_service    = 1

g_k_kNm2          = 0.60
g2_k_kNm2         = 0.17
q_k_kNm2          = 1.50
categorie_q       = "A"
s_k_kNm2          = 0.0
w_k_kNm2          = 0.0

second_oeuvre              = true
longueur_appui_mm          = 50.0
entraxe_antideversement_mm = 0.0
```

### Modèle Chevron

```toml
[[config_calcul]]
id_config_calcul = "CHEVRON"
type_poutre       = "Chevron"
usage             = "chevron"

L_min_m           = 1.0
L_max_m           = 5.0
pas_longueur_m    = 0.25

pente_deg         = [30, 45]
entraxe_m         = [0.5, 0.6, 0.7]
classe_service    = 1

g_k_kNm2          = 0.30
q_k_kNm2          = 0.0
categorie_q       = "H"
s_k_kNm2          = 0.45   # neige au sol (μ1 appliqué par le code)
w_k_kNm2          = 0.0

longueur_appui_mm = 40.0
```

### Filtre sur articles (optionnel dans `[[config_calcul]]`)

```toml
  [[config_calcul.filtres]]
  champ     = "classe_resistance"
  operateur = "in"
  valeur    = ["C24", "GL24h"]

  [[config_calcul.filtres]]
  champ     = "h_mm"
  operateur = ">="
  valeur    = 160
```

---

# `configs_sortie_vect.toml` — Exports CSV

Le calcul écrit toutes ses données dans `resultats/abaque.duckdb`. Chaque `[[vue]]` de ce fichier est une **requête SQL sur la vue `abaque`**, enregistrée dans la base sous le nom `vue_<nom>` (vue persistante, lisible sans relancer le calcul ; une vue de type `agregation` est une table). Un CSV n'est écrit que si la vue porte `csv = true`. Pour une vue **paramétrée**, DuckDB offre les macros de table (`CREATE MACRO portees(pente) AS TABLE SELECT * FROM abaque WHERE pente_deg = pente`). Les vues portent sur la vue `abaque` (colonnes : [docs/COLONNES_ABAQUE.md](docs/COLONNES_ABAQUE.md)). `uv run abac-vect --vues-seulement` régénère ces CSV sans recalculer ; `--export-complet` écrit en plus toute la vue en `abaque_complet_global.csv` (très volumineux). Les CSV sont en UTF-8 avec BOM, séparateur `;`, booléens `True`/`False`, colonnes de taux renommées `<id>_[elu]` / `<id>_[els]`.

### `[indice_de_classement]`

Score économique (colonne `indice_de_classement`, faible = plus économique) : volume de l'article acheté (b × h × longueur commerciale, m³) × coefficient de classe. Estimation relative, pas un prix.

| Paramètre | Type | Obligatoire | Défaut | Notes |
|-----------|------|:-----------:|--------|-------|
| `actif` | bool | Non | `true` | `false` supprime la colonne `indice_de_classement` de la vue et des exports |
| `coefficient_classe` | table | Non | — | `{classe = coef}` ; C24 = 1.0 en référence ; classe absente = 1.0 |

-----------|------|:-----------:|--------|-------|
| `actif` | bool | Non | `true` | `false` supprime la colonne `indice_de_classement` de la vue et des exports |
| `poids_section` | float | Non | `1.0` | Critère section fine (b×h minimal) — `0` désactive |
| `poids_longueur` | float | Non | `1.0` | Critère longueur proche (L_max_article − L_m minimal) — `0` désactive |
| `poids_classe` | float | Non | `1.0` | Critère classe faible — `0` désactive |
| `ordre_classes_resistance` | list[str] | Non | — | Du plus économique au plus résistant ; classes absentes traitées comme pire cas |

---

## `[[vue]]`

| Paramètre | Type | Obligatoire | Défaut | Notes |
|-----------|------|:-----------:|--------|-------|
| `nom` | str | **Oui** | — | Identifiant unique |
| `description` | str | Non | — | Texte libre |
| `fichier_sortie` | str | Non | `"{nom}.csv"` | Chemin relatif au répertoire de sortie |
| `type` | str | **Oui** | — | `"agregation"` \| `"filtre"` |
| `colonnes` | list[str] | Non | `[]` | Colonnes à retenir ; `[]` = toutes |
| `exclure_colonnes` | list[str] | Non | `[]` | `type="filtre"` uniquement — colonnes retirées de la sortie |
| `deduplicer` | bool | Non | `false` | `type="filtre"` uniquement — supprime les lignes identiques (après sélection des colonnes) |
| `trier_par` | list[str] | Non | `[]` | Ordre de tri après filtrage/agrégation |
| `groupby` | list[str] | Si `type="agregation"` | — | Colonnes de regroupement |
| `cles_groupe` | list[str] | Non | — | `type="filtre"` uniquement — colonnes définissant un groupe |
| `limite_par_groupe` | int | Non | — | `type="filtre"` uniquement — nb max articles retenus par groupe (après tri) |
| `csv` | bool | Non | `false` | `true` : écrit aussi un CSV (`fichier_sortie`). Sans `csv`, la vue n'existe que dans la base (`vue_<nom>`) |

**Colonnes auto-générées par `type = "agregation"` :**

| Colonne | Description |
|---------|-------------|
| `longueur_max_admissible_m` | Plus grande portée vérifiée **avant le premier échec**, par groupe |
| `verif_determinante` | Vérification au taux le plus élevé |
| `taux_determinant` | Valeur de ce taux |

---

## `[[vue.filtres]]`

| Paramètre | Type | Obligatoire | Notes |
|-----------|------|:-----------:|-------|
| `champ` | str | **Oui** | Nom de colonne de la vue `abaque` (noms internes, ex. `verifie`, `elu_sigma_m_y`) ; un champ inconnu est ignoré |
| `operateur` | str | **Oui** | `"egal"`, `"different"`, `"inferieur"`, `"superieur"`, `"inferieur_egal"`, `"superieur_egal"`, `"contient"`, `"in"` |
| `valeur` | str \| float \| int \| bool \| list | **Oui** | Liste si `operateur = "in"`, scalaire sinon ; `"contient"` insensible à la casse |

---



### Indice de classement

```toml
[indice_de_classement]
actif = true

[indice_de_classement.coefficient_classe]
C18 = 0.9
C24 = 1.0
GL24h = 1.3
```

### Vue `filtre`

```toml
[[vue]]
nom            = "ma_vue"
description    = "Description"
fichier_sortie = "abaque_ma_vue.csv"
type           = "filtre"
colonnes       = ["col1", "col2"]
trier_par      = ["col1"]
cles_groupe       = ["col1", "col2"]   # groupe = une combinaison de réponses
limite_par_groupe = 10                 # N meilleurs selon trier_par (mettre le score après les clés)

  [[vue.filtres]]
  champ     = "verifie"
  operateur = "egal"
  valeur    = "True"
```

### Vue `agregation`

```toml
[[vue]]
nom            = "ma_vue_agreg"
description    = "Longueur max admissible par groupe"
fichier_sortie = "abaque_agreg.csv"
type           = "agregation"
groupby        = ["id_config_materiau", "id_config_calcul"]
colonnes       = ["classe_resistance", "b_mm", "h_mm",
                  "longueur_max_admissible_m", "verif_determinante", "taux_determinant"]
trier_par      = ["classe_resistance", "b_mm", "h_mm"]

  [[vue.filtres]]
  champ     = "classe_resistance"
  operateur = "contient"
  valeur    = "C"
```

### Vue `verifie` — export brut lignes vérifiées

```toml
[[vue]]
nom            = "verifie"
description    = "Toutes les lignes vérifiées (taux_global ≤ 1.0) — export brut"
fichier_sortie = "abaque_verifie.csv"
type           = "filtre"
colonnes       = ["id_config_calcul", "id_config_materiau", "classe_resistance",
                  "b_mm", "h_mm", "longueur_m", "taux_global"]
trier_par      = ["id_config_calcul", "classe_resistance", "b_mm", "h_mm", "longueur_m"]

  [[vue.filtres]]
  champ     = "verifie"
  operateur = "egal"
  valeur    = true
```

### Vue `massif` — bois massif C, longueur max admissible

```toml
[[vue]]
nom            = "massif"
description    = "Bois massif C uniquement — longueur max admissible"
fichier_sortie = "abaque_massif_global.csv"
type           = "agregation"
groupby        = ["id_config_materiau", "id_config_calcul"]
colonnes       = ["classe_resistance", "b_mm", "h_mm", "id_config_calcul",
                  "longueur_max_admissible_m", "verif_determinante", "taux_determinant"]
trier_par      = ["classe_resistance", "b_mm", "h_mm"]

  [[vue.filtres]]
  champ     = "classe_resistance"
  operateur = "contient"
  valeur    = "C"
```

### Vue `GL` — lamellé-collé, longueur max admissible

```toml
[[vue]]
nom            = "GL"
description    = "Bois lamellé-collé GL uniquement — longueur max admissible"
fichier_sortie = "abaque_GL_global.csv"
type           = "agregation"
groupby        = ["id_config_materiau", "id_config_calcul"]
colonnes       = ["classe_resistance", "b_mm", "h_mm", "id_config_calcul",
                  "longueur_max_admissible_m", "verif_determinante", "taux_determinant"]
trier_par      = ["classe_resistance", "b_mm", "h_mm"]

  [[vue.filtres]]
  champ     = "classe_resistance"
  operateur = "contient"
  valeur    = "GL"
```

### Vue `detail_P30` — détail complet d'une config

```toml
[[vue]]
nom            = "detail_P30"
description    = "Détail complet config pente 30° — tous les taux ELU/ELS"
fichier_sortie = "abaque_detail_P30.csv"
type           = "filtre"
colonnes       = []    # vide = toutes les colonnes
trier_par      = ["id_config_materiau", "longueur_m"]

  [[vue.filtres]]
  champ     = "id_config_calcul"
  operateur = "contient"
  valeur    = "_P30_"
```

### Vue `grandes_sections` — export métreur

```toml
[[vue]]
nom            = "grandes_sections"
description    = "Sections b≥100 et h≥200 — longueur max admissible"
fichier_sortie = "abaque_grandes_sections.csv"
type           = "agregation"
groupby        = ["id_config_materiau", "id_config_calcul"]
colonnes       = ["classe_resistance", "b_mm", "h_mm", "id_config_calcul",
                  "longueur_max_admissible_m", "verif_determinante", "taux_determinant"]
trier_par      = ["b_mm", "h_mm"]

  [[vue.filtres]]
  champ     = "b_mm"
  operateur = "superieur_egal"
  valeur    = 100.0

  [[vue.filtres]]
  champ     = "h_mm"
  operateur = "superieur_egal"
  valeur    = 200.0
```

**Opérateurs disponibles :** `egal`, `different`, `inferieur`, `superieur`, `inferieur_egal`, `superieur_egal`, `contient`, `in`
