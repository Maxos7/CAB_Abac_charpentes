# Document de Réserve — ABAC-Charpente (abac_charpente_vectoriser)

> Ce document définit le périmètre fonctionnel du logiciel, les problèmes inhérents à sa constitution, et distingue explicitement ce pour quoi il est conçu de ce pour quoi il ne l'est pas.
> **Dernière mise à jour** : 2026-12-01

---

## 1. Périmètre — Ce pour quoi le logiciel est fait

`abac_charpente_vectoriser` est un moteur de calcul vectorisé produisant des **abaques de portées admissibles** pour des éléments de charpente bois, conformément à l'Eurocode 5 (EN 1995-1-1) et à l'annexe nationale française.

### 1.1 Fonction principale

Le logiciel calcule, pour un ensemble de configurations matériau et de configurations de calcul, la **portée maximale admissible** d'un élément de charpente en simple appui. Le résultat est une base DuckDB (`resultats/abaque.duckdb`, vue `abaque`) dont sont tirés les CSV d'abaque (`configs_sortie_vect.toml`).

### 1.2 Types d'éléments supportés

| Type | Orientation | Double flexion | Déversement |
|---|---|---|---|
| PanneDeversée | Inclinée, normale au rampant | Optionnelle | Oui (k_crit) |
| PanneAplomb | Inclinée, verticale | Intrinsèque | Oui (k_crit) |
| Chevron | Inclinée, dans l'axe du rampant | Non | Non |
| Solive | Horizontale | Non | Oui (si l_antidéversement renseigné) |
| Sommier | Horizontale | Non | Oui (si l_antidéversement renseigné) |

### 1.3 Matériaux supportés

| Famille | Norme | Classes |
|---|---|---|
| Bois massif résineux | EN 338:2016 | C16, C18, C22, C24, C27, C30, C35, C40 |
| Bois massif feuillus | EN 338:2016 | D18, D24 (D30 à D70 retirées : `f_v` non vérifiées) |
| Lamellé-collé homogène/combiné | EN 14080:2013 | GL24h/c, GL28h/c, GL32h/c, GL36h/c — **seuls GL24h et GL28h sont recoupés** ; les autres reprennent des valeurs EN 1194 anciennes |
| Bois massif reconstitué (BMR, contrecollé, duo/trio) | NF EN 14080 ; FNB fiche produit n°7 | GT18, GT24 = classes C18 / C24 des lamelles (propriétés des lamelles) ; γ_M 1,30 par prudence |

### 1.4 Formes de section

- **RECTANGULAIRE** — section pleine b × h (cas courant, entièrement validée)
- **RONDE** — section pleine circulaire depuis d_mm ; k_crit = 1,0 (section doublement symétrique, pas de déversement)
- **PERSONNALISEE** — propriétés A, I_y, I_z, W_y, W_z lues directement depuis le CSV stock

### 1.5 Vérifications réalisées

**ELU (États Limites Ultimes)**

| Vérification | Référence normative |
|---|---|
| Flexion axe fort / axe faible | EC5 §6.1.6 |
| Double flexion (k_m = 0,7) | EC5 §6.1.6 |
| Cisaillement (k_cr = 0,67) | EC5 §6.1.7 + AN France |
| Déversement (λ_rel,m → k_crit, intégré à la flexion ; indicateur sans taux propre) | EC5 §6.3.3 |
| Flambement (λ_rel,c → k_c, β_c) | EC5 §6.3.2 + AN France |
| Effort normal (traction / compression) — **chevron seulement** | EC5 §6.1.2 à 6.1.4 |
| Flexion + compression, avec et sans flambement (chevron) | EC5 §6.2.4, §6.3.2 |
| Compression oblique (Hankinson, θ = 90° − pente) — **chevron seulement** | EC5 §6.2.2 |
| Appui (σ_c,90) | EC5 §6.1.5 |
| Longueur de l'article ≥ portée + marge d'appui | règle de l'outil |

**ELS (États Limites de Service)**

| Vérification | Référence normative |
|---|---|
| Flèche instantanée (sous Q seul — AN France) | EC5 §7.2 |
| Flèche finale `w_inst(CAR) + k_def·w(QPERM)` | EC5 §7.2(2) éq. (7.3) |
| Flèche second-œuvre (limite L/500 — CODIFAB N°1951) | EC5 §7.2 |
| Composante verticale de flèche pour éléments inclinés | AN France |

### 1.6 Base normative

| Norme | Objet |
|---|---|
| EN 1990:2002 | Combinaisons d'actions (ELU fondamentale, ELS caractéristique, quasi-permanente) |
| EN 1991-1-3 | Charges de neige — coefficient de forme µ₁(α) |
| EN 1991-1-4 | Pression de vent — coefficients c_pe (toitures courantes) |
| EN 1995-1-1:2004/A1:2008 | Dimensionnement des structures en bois |
| EN 338:2016 | Bois massif — classes de résistance |
| EN 14080:2013 | Bois lamellé-collé — propriétés mécaniques |
| AN France (NF EN 1995-1-1/NA) | Valeurs nationales : k_cr, β_c, ψ₂ = 0, limites de flèche, composante verticale |
| CODIFAB N°1951 | Interprétation AN : limite second-œuvre L/500 (cloisons, chapes) |

### 1.7 Paramètres de configuration

Toute la configuration est déclarative via des fichiers TOML :

- `configs_entree_vect.toml` — mappage colonnes du CSV stock, filtrage, forme de section
- `configs_calcul_vect.toml` — types de poutre, portées, charges, classe de service, géométrie
- `configs_sortie_vect.toml` — vues CSV de sortie et indice de classement
- `configs_regen.toml`, `configs_filtre_regen.toml` — regen du stock SAPEG

Un paramètre de type liste génère automatiquement le produit cartésien des configurations (ex. `pente_deg = [30, 40, 50]` × `entraxe_m = [0.6, 1.2]` → 6 variantes).

---

## 2. Ce pour quoi le logiciel n'est pas fait

### 2.1 Types d'éléments hors périmètre

Les types suivants ne sont **pas implémentés** :

- **Arbaletrier** — compression + flexion combinées ; vérifications spécifiques EC5 §6.2.4 non réalisées
- **Entrait** — traction + flexion combinées
- **Faîtière** — chargement symétrique bi-portée
- **Poutre continue** — schéma statique multi-appuis ; le pipeline suppose un **simple appui** dans tous les cas

### 2.2 Sections hors périmètre

- Sections composées, en I, en T, en caisson, ou tout profilé non plein
- Pour la section PERSONNALISEE : si les colonnes A/I/W sont absentes du CSV, le logiciel applique un **fallback silencieux** sur les formules rectangulaires ; aucune erreur n'est levée

### 2.3 Domaines de vérification non couverts

- **Assemblages et connexions** — aucune vérification EC5 §8 (chevilles, boulons, encoches, etc.)
- **Justification incendie** — pas de calcul de vitesse de carbonisation EC5 §4
- **Vibrations et dynamique** — pas d'analyse fréquentielle EC5 §7.3, pas d'amplification dynamique
- **Effets du temps au-delà du fluage** — k_def est appliqué ; k_ser et effets rhéologiques avancés ne le sont pas
- **Concentrations de contraintes locales** — le pipeline suppose des sections prismatiques sans entailles ni perçages

### 2.4 Charges non couvertes

- Charges d'exploitation variable Q de type autre que valeur scalaire uniforme (pas de charges roulantes, pas de charges mobiles)
- Profils de vent personnalisés — la table c_pe est fixe pour des toitures courantes ; les géométries atypiques ne sont pas couvertes
- Neige pour pentes supérieures à 60° — µ₁(α) est défini jusqu'à 60° ; au-delà, le comportement n'est pas garanti

### 2.5 Portée réglementaire

- Le logiciel produit des **taux de vérification** et des **portées admissibles** à titre d'outil de prédimensionnement
- Il **ne constitue pas une note de calcul** au sens réglementaire et ne remplace pas la vérification et la signature d'un ingénieur structure habilité
- Les résultats sont valables dans le cadre réglementaire **français uniquement** (AN France). Une adaptation des coefficients nationaux est nécessaire pour tout autre pays membre

---

## 3. Problèmes sous-jacents à la constitution du logiciel

### 3.1 Tests automatisés : couverture partielle

Une suite `pytest` existe (64 tests : cas « golden » recalculés à la main, regen stock, sorties du moteur). Elle protège les formules principales, mais :

- il n'y a **aucun test de bout en bout** sur le stock réel ni de comparaison automatique avec un logiciel de référence ; le seul cas témoin MD Bat a été rejoué à la main (voir `docs/ETAT_FLECHES.md` §6) ;
- les vérifications du **chevron** (effort normal, compression oblique, flexion + compression) ne sont couvertes que par les tests, aucune config chevron ne figure dans `configs_calcul_vect.toml` ;
- la validation finale reste la revue des sorties par un ingénieur.

### 3.2 Risque de dérive numérique

Les vérifications ELU et ELS sont réalisées sur des tenseurs NumPy de forme (n_L × n_C × n_M). Les opérations broadcast-compatibles accumulent des erreurs d'arrondi flottant (IEEE 754 float64). Aucune borne explicite sur l'erreur numérique n'est définie ni vérifiée.

**Cas sensibles identifiés** : calcul de k_crit lorsque λ_rel,m → 0 (division potentielle par une valeur très faible) ; calcul du taux de cisaillement pour des portées très courtes.

### 3.3 Dépendances à risque de rupture de compatibilité

| Dépendance | Version cible | Risque |
|---|---|---|
| Python | 3.14+ | Rupture de syntaxe lors d'une régression de version |
| NumPy | 2.4 (version figée) | Changements de comportement sur `np.where`, `np.newaxis`, types float |
| Pandas | ≥ 2.2 | Évolution des APIs, lecture CSV |
| DuckDB | ≥ 0.10 (testé en 1.5) | Format de fichier `.duckdb` : un fichier écrit par une version récente n'est pas toujours lisible par une version plus ancienne |
| Pydantic | 2.x | Incompatibilité avec modèles Pydantic v1 si upgrade majeur |

Mitigation en place : `uv.lock` (versionné) fige toutes les versions ; `uv sync` reproduit l'environnement testé. Une montée de version se fait volontairement (`uv lock --upgrade`) puis se valide par `uv run pytest`.

### 3.4 Identifiants et calcul par section

Il n'y a plus de registre de déduplication : tout est recalculé à chaque exécution, et la base `abaque.duckdb` est recréée. Le calcul est fait **par section distincte** (classe, section, propriétés) ; les articles y sont rattachés par `id_section`. Points d'attention :

- `id_config_materiau` a deux sens : un hash `MAT_…` dans le stock enrichi, et `classe_b×h` (troncature entière de b et h) côté moteur, non unique par article. La clé fiable d'un article est `id_produit` ;
- l'`id_config_calcul` de chaque combinaison porte toutes les valeurs variables ; un doublon arrête le calcul.

### 3.5 Corrections — impact rétrospectif

Cinq corrections substantielles ont été apportées au module de calcul des flèches ELS (détaillées dans `docs/ETAT_FLECHES.md`) :

1. Limite second-œuvre corrigée de L/300 à **L/500** (CODIFAB N°1951)
2. Base de la flèche instantanée corrigée de G+Q à **Q seul** (AN France)
3. Double flexion ELS étendue aux composantes G/Q/G2 séparées
4. Direction de la flèche corrigée de la résultante vectorielle à la **composante verticale**
5. Formule de flèche finale corrigée (EC5 éq. 7.3) : `w_fin = w_inst(CAR) + k_def·w(QPERM)` (2026-11-30)

Autres corrections de fond : neige `s_k` au sol avec μ₁ appliqué une fois ; vent perpendiculaire au rampant avec soulèvement ; durées de charge et neige d'altitude ; portée maximale « avant le premier échec » ; longueur commerciale avec marge d'appui ; vérification flexion + compression avec flambement pour le chevron ; angle de la compression oblique (θ = 90° − pente) ; `k_crit` n'est plus un taux ; propriétés GL24h/GL28h/GT18/GT24.

Ces corrections ont un impact direct sur les portées admissibles calculées. Tout abaque produit avant ces corrections est **obsolète et ne doit pas être utilisé**.

### 3.6 Limites connues et décisions ouvertes (décembre 2026)

| Sujet | État |
|---|---|
| **Critères de flèche par axe** (`w_*_y`, `w_*_z`) | Non normatifs ; ajoutés pour se rapprocher de MD Bat (résultante). Ils retirent 0,75 à 1,25 m de portée à 30–45° (panne). Décision à prendre : `docs/ETAT_FLECHES.md` §7 |
| **Écarts avec MD Bat** | Contraintes à 0,3 % ; flèche verticale −30 %, résultante −10 % ; `f_m,d` 9 % plus élevé dans le pipeline (non expliqué) ; cisaillement +48 % (MD Bat sans `k_cr`) |
| **Flèche du chevron** | Divisée par cos α et rapportée à la portée projetée : majoration d'environ 50 % du taux à 35° (convention à confirmer) |
| **Classes de résistance estimées** | 120 articles sur 230 n'ont pas de classe écrite (C18 par défaut, GT24 contrecollé, D24 chêne QP1). Colonne `classe_estimee` à toujours afficher ; à valider auprès du fabricant |
| **γ_M du BMR** | 1,30 (valeur du bois massif) sans source normative pour le BMR ; 1,25 non confirmé |
| **Tables matériau** | GL24h et GL28h seulement recoupées ; autres GL : EN 1194 ancien ; `f_t,0` de C24 (14) à recouper avec l'EN 338:2016 |
| **Vent** | `c_pe` global simplifié (0,8 pression, 0,6 dépression, « à valider ») ; zones locales non traitées ; vent non pris en compte dans les abaques actuels (`w_k = 0`) |
| **Neige** | `s_k` au sol (0,45 kN/m², zone A1 à ≤ 200 m) ; altitude > 1000 m : ψ et durée adaptés, mais `s_k` à fournir par l'utilisateur |
| **Appui** | `l_ef = l` (pas d'allongement de la longueur de contact) : conservateur ; `sigma_c90` est la vérification déterminante pour environ 6 % des lignes |
| **Longueur commerciale** | Article ≥ portée + 2 × `longueur_appui_mm` (par défaut) ; la portée est « entre appuis » mais le questionnaire peut être mal lu : marge ajustable |
| **Déversement** | Charge sur la rive comprimée par défaut (`0,9·l + 2·h`) ; contreventement `entraxe_antideversement_mm = 0` (conservateur) |
| **Second œuvre** | `g2 = 0,17 kN/m²` et `second_oeuvre = true` fixes quel que soit le plafond ; limite solive : 400 (TOML), 350 (CSV), 500 (CODIFAB plafond fragile ≤ 5 m) |

### 3.7 Décisions d'ingénierie reportées (arbitrage du 2026-12-01 : à prendre plus tard)

Ces choix changent les portées publiées. Ils sont **volontairement laissés en l'état** tant qu'ils ne sont pas tranchés ;
les abaques produits aujourd'hui les portent tels quels. Dès qu'un choix est fait : le noter ici, l'écrire dans la TOML ou le
code, et ajouter un test « golden » de la règle retenue.

| N° | Décision | Situation actuelle et enjeu | Options |
|---|---|---|---|
| 1 | **Critères de flèche par axe** (`w_*_y`, `w_*_z`) | Non normatifs. Ils causent 413 110 échecs de panne (6,9 %) et retirent 0,75 à 1,25 m de portée à 30–45°. Ils compensent le fait que MD Bat compare la **résultante** des deux axes (la flèche verticale seule est 30 % sous MD Bat) | Garder avec une option TOML explicite et une mention dans le questionnaire · revenir à la résultante comme MD Bat · ne garder que la composante verticale (moins prudent) |
| 2 | **Flèche du chevron** | Divisée par cos α et rapportée à la portée projetée : taux majoré d'environ 50 % à 35°. Sans effet tant qu'aucune config `Chevron` n'est calculée | Confirmer la convention (MD Bat) ou retirer la division |
| 3 | **Marge d'appui sur la longueur des articles** | 100 mm par défaut (2 × `longueur_appui_mm`). Avec le pas de 250 mm du formulaire, toute marge de 1 à 250 mm retire **un cran** (0,25 m) aux articles dont la longueur est sur le pas (70 % du stock) | Garder 100 mm · fixer un cran de 250 mm (règle simple : « article ≥ portée + 25 cm ») |
| 4 | **Limite de flèche du second œuvre de la solive** | 400 dans la TOML, 350 dans `limites_fleche_ec5.csv`, 500 dans le CODIFAB 1951 (plafond fragile, L ≤ 5 m) | Aligner sur une seule valeur et la documenter |
| 5 | **Second œuvre fixe** | `g2 = 0,17 kN/m²` et `second_oeuvre = true` quel que soit le plafond (BA13 ou lambris) | Un jeu de paramètres par finition, ou deux abaques |
| 6 | **Déversement** | `entraxe_antideversement_mm = 0` (aucun contreventement supposé), alors que le questionnaire parle d'anti-déversement | Choisir une valeur ou un abaque avec / sans |
| 7 | **Classement des classes dans l'`indice_de_classement`** | `ordre_classes_resistance` ne contient ni `GT24` ni `D24` : ces classes sont classées en dernier, comme des classes inconnues. Les 38 articles contrecollés (propriétés de C24) passent donc après les lamellés-collés | Placer GT24 au niveau de C24 et D24 après les C |
| 8 | **γ_M du bois massif reconstitué** | 1,30 (valeur du bois massif) par prudence, sans source normative pour le BMR ; 1,25 non confirmé | Lire le tableau 2.3 de la NF EN 1995-1-1/NA (texte officiel) |
| 9 | **Classes de résistance estimées** | 120 articles sur 230 sans classe écrite : C18 par défaut, GT24 contrecollé, D24 chêne QP1. `inclure_estimee = true` les fait entrer dans le calcul | Confirmer auprès du fabricant, ou les exclure |
| 10 | **Tables matériau** | GL24h et GL28h seulement recoupées ; autres GL en EN 1194 ancien ; `f_t,0` de C24 (14) à recouper avec l'EN 338:2016 | Tableau 5 de l'EN 14080:2013 (texte officiel) |

Écarts non expliqués avec MD Bat (cas témoin, `docs/ETAT_FLECHES.md` §6) : `f_m,d` 9 % plus élevé dans le pipeline ; cisaillement
+48 % (MD Bat n'applique pas `k_cr`).

### 3.8 Responsabilité d'interprétation des sorties

Le fichier de sortie indique un `taux_global` et un indicateur `verifie` (booléen). La décision de retenir une portée, d'en modifier les conditions aux limites, ou d'adapter les charges relève de la **responsabilité exclusive de l'ingénieur** qui utilise les abaques.

Le logiciel ne valide pas la cohérence physique des configurations d'entrée (ex. portée minimale > portée maximale, charge nulle avec classe de service 3) : certaines configurations invalides peuvent produire des résultats sans erreur apparente.

---

## 4. Aspects légaux et licences

### 4.1 Licences des dépendances

| Dépendance | Licence |
|---|---|
| NumPy | BSD 3-Clause |
| Pandas | BSD 3-Clause |
| Loguru | MIT |
| Pydantic | MIT |
| Click | BSD 3-Clause |
| DuckDB | MIT |

- BSD 3-Clause : https://opensource.org/license/bsd-3-clause
- MIT : https://opensource.org/license/mit

### 4.2 Données normatives intégrées

Les tables de données intégrées (`donnees/materiaux_bois.csv`, `donnees/kmod.csv`, etc.) sont des retranscriptions de valeurs publiées dans les normes EN 338, EN 14080, EN 1995-1-1 et leurs annexes nationales françaises. Leur utilisation est soumise aux droits de reproduction des organismes de normalisation (AFNOR, CEN).
