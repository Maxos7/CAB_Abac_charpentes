---
name: audit-regen-stock-2026-11-30
description: Audit fiabilité sapeg_regen_stock (ingestion stock SAPEG → stock_enrichi/filtre) du 2026-11-30
metadata:
  node_type: memory
  type: project
  originSessionId: 09560ac0-e99d-46c0-9e2a-9073637d7618
  modified: 2026-11-30T13:04:25.789Z
---

Constats (testés sur ALL_PRODUIT_2026-10-23, 21156 lignes → 172 produits enrichis, 110 retenus filtre charpente) :
- configs_regen.toml `famille="Famille"` : colonne inexistante (c'est produit_categories) → KeyError chargeur.py:225 ; le stock_enrichi.csv existant (famille=INCONNU) date d'une config antérieure.
- Regex classe `D\d\d` + recherche dans libellé/code article : faux positifs (D60 pied de table, D20 bouton, Cedral C18 bardage) ; seule la dimension 0 les écarte aujourd'hui.
- Dimensions colonnes ≠ libellé : tasseaux 21x40 → h=45 (2 cas), L 6,6 vs 6,00 (1 cas) ; pas de contrôle croisé.
- Lignes écartées silencieusement (21156→172), on_bad_lines="skip", pas de bilan par cause ; id_config_materiau = hash 8 hex (collision théorique), libellé tronqué int().
- disponible mappé sur produit_statut (1/0/3) au lieu de produit_commandable ; classe_dans_libelle non filtrée.
- Dépendances CLI (click) absentes du .venv.

**Why:** étude de fiabilité demandée par l'utilisateur. **How to apply:** vérifier git log avant de re-signaler ; voir [[audit-fiabilite-2026-11-30]].

**Règles métier confirmées par l'utilisateur (regen stock)** : commandable=1 fait foi ; contrecollé = GT24 ; bois de charpente non spécifié = C18 ; chêne QP1 = D24 ; classes estimées intégrables mais désactivées (`inclure_classe_estimee=false`) ; essence TOUJOURS qualifiée (non négociable) parmi les 5 du questionnaire : Épicéa, Douglas, Chêne, Pin, Autre (jamais vide). Catégories structure déduites : CB40008 CB50002/3/6/7/8/9 CB50012/13/14/17/18/179 (à valider). Config : bloc [classification] de configs_regen.toml.

**Catégories SAPEG confirmées** par docs/Catégories.xlsx (arbre Code/Parent/Libelle, copié en docs/categories_sapeg.csv) : structure = CB20001 Charpente et panneaux de structure (Bois Collé, Charpente, chevron CB50015/16) + CB50179 chêne équarri. LVL/poutre en I volontairement exclus. famille = chemin complet.

**À faire plus tard (décidé 2026-11-30)** : faire suivre `classe_estimee` (fiabilité) et l'essence jusqu'à la sortie du moteur — le moteur recalcule `id = classe_BxH` et prend le max des longueurs par section, sans essence ni indicateur d'estimation ; l'utilisateur veut traiter cela "à la réattribution des codes article en sortie du moteur". Périmètre regen = branches de l'arbre (branches_incluses/exclues) ; lamellé structure CB40004=GL24h, contrecollé CB40003=GT24. Principe : le TOML est la seule porte de réglage (personne ne touche au code).

**Regen stock — solidité TOML implémentée 2026-11-30** : config_toml.py (validation stricte), controles.py (garde-fous, exit 3, stock non écrasé), rapport.py (bilan/rejets/diff/candidates/meta), --strict, config_hash. Bloc [controles] de configs_regen.toml.

**Refactor 2026-11-30 (A+B)** : tous réglages dans donnees/reglages_defaut.toml (défauts + schéma) ; configs_regen.toml = différences + [[profil]] ; profils (bois_structure / generique) avec extracteurs, un produit = dict ; rapports <nom> ; sorties bois identiques à l avant-refactor (vérifié). Profil visserie testé sur CB20224.

**Audit complet 2026-12-01 (code + run réel, 377 chargés / 230 retenus, rien corrigé)** : (1) `--strict` est un NO-OP (cli.py mute cfg.controles, mais profil.controles est une copie fusionnée à la validation) — exit 0 alors que essence_autre=2 ; (2) colonne texte vide → "nan" (`_convertir` sur float NaN, latent profils génériques) ; (3) essence lue seulement dans le libellé : 2 "CHARP. RESINEUX JAUNE" → Autre alors que la catégorie dit Épicéa ; (4) branche_exclue (12,6 %) compte dans rejet_total_max_pct (35 %) ; (5) 46 produits commandable=0 mais ok_stocke ; (6) aucun test regen ; (7) écriture non atomique ; (8) lancer_regen_stock.bat fait cd dans commande/ avec chemins relatifs racine (à vérifier). Points OK : classes D plus lues, faux positifs disparus, pas de collision de hash, pas de doublon, CSV 94 champs partout.

**Corrigés 2026-12-01** : points 1-7 de l'audit complet (strict CLI, NaN→'', essence depuis catégorie, EXCLUSIONS_CONFIG hors total rejets, tests/test_regen_stock.py, écritures atomiques .tmp, .bat avec repli cd ..). Non commité.
