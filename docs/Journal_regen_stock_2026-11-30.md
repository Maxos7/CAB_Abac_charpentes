# Journal de session — fiabilisation du regen stock (2026-11-30)

Mémoire de la session de travail sur `sapeg_regen_stock` (régénération du stock SAPEG et attribution des valeurs). Ce document est une **synthèse** de la conversation (demandes, décisions, constats, résultats), pas une transcription mot à mot. Référence technique à jour : [REGEN_STOCK.md](REGEN_STOCK.md) et [../modeles_config.md](../modeles_config.md).

## 1. Point de départ

Demande : étudier la fiabilité du regen stock et de l'attribution des valeurs (essence, classe de résistance, dimensions, disponibilité).

Constats du premier audit :

- La régénération **plantait** avec la config d'alors : `famille = "Famille"` pointait une colonne inexistante (`KeyError`). Le `stock_enrichi.csv` présent datait d'une config antérieure.
- La regex de classe acceptait `D\d\d` : faux positifs (D60 pied de table, D20 bouton) ; le code article servait aussi à deviner la classe.
- Dimensions des colonnes jamais recoupées avec le libellé (tasseaux « 21x40 » enregistrés en 21x45…).
- Lignes écartées en silence (21 156 lignes → 172 produits) : pas de bilan par cause.
- `disponible` lu sur `produit_statut` (valeurs 0/1/3) plutôt que `produit_commandable`.
- Aucun test automatisé.

## 2. Ce que contient réellement l'export SAPEG (export du 2026-10-23, 21 156 lignes)

- `produit_mots_cles` : vide à 100 % → la classe, l'essence et les dimensions de contrôle viennent du **libellé**.
- `produit_categories` : codes `CBxxxxx` (séparés par `@`) sans libellé. La table de correspondance est `docs/Catégories.xlsx`, copiée en `donnees/categories_sapeg.csv`.
- Dimensions en cm (`produit_epaisseur` = b, `produit_largeur` = h, `produit_longueur`).
- Longueur 0 = article « mère » à longueur variable ; ses déclinaisons (`code/400`) portent les longueurs réelles.
- `produit_commandable` = 1 fait foi ; `produit_logotype` (`ok_stocke`) sert de recoupement.
- Les panneaux lamellé-collé sont dans une autre branche (« Agencement > Panneau Massif > Lamellé collé ») que le lamellé de structure (« Bois > Charpente et panneaux de structure > Bois Collé »).

## 3. Règles métier confirmées par l'utilisateur

| Sujet | Règle |
|-------|-------|
| Disponibilité | `produit_commandable = 1` fait foi ; recoupé avec `produit_logotype` |
| Contrecollé | classe **GT** (GT24 retenu, valeur à confirmer auprès du fabricant) |
| Lamellé-collé de structure | classe estimée GL24h ; à distinguer des panneaux |
| Bois de charpente non spécifié (tasseaux, ossature, KVH…) | déclassé **C18** |
| Chêne qualité QP1 | **D24** |
| Classes estimées | intégrables avec annotation (`classe_estimee`) ; réglage `inclure_classe_estimee`, actuellement `true` |
| Essence | **non négociable** : toujours qualifiée parmi Épicéa, Douglas, Chêne, Pin, Autre (menu du questionnaire) |
| Table des catégories | fichier CSV dans les données de l'application : mise à jour = remplacer le fichier |
| Réglages | le TOML est la **seule porte de réglage** ; les futurs utilisateurs ne toucheront jamais au code |
| Extension | le regen doit rester prêt pour d'autres articles (quincaillerie…) |

Catégories de structure retenues (confirmées par l'arborescence) : Bois Collé (`CB30001`), Charpente (`CB30002`) et chêne équarri (`CB50179`). Exclus : CLT, LVL, poutre en I, bois de coffrage, liteau, nord menuiserie, volige, panneaux, bardage, plot/avivé, exotique.

## 4. Étapes réalisées, dans l'ordre

1. **Chargeur corrigé** : colonne `famille`, classes C/GL/GT uniquement, contrôle libellé/colonnes, `disponible` sur `produit_commandable`, bilan par cause de rejet.
2. **Catégories** : périmètre déduit des libellés, puis confirmé et remplacé par les **branches de l'arborescence** (un code = nœud + descendants).
3. **Classe estimée** : priorité essence+qualité > branche > défaut ; un jeton qui ressemble à une classe sans être valide (`GL24`, `C14`, `C24M`) est **rejeté**, jamais remplacé par une estimation.
4. **Essence** : qualification en 5 valeurs ; motifs dans le TOML.
5. **Solidité** (le TOML étant la seule porte de réglage) :
   - validation stricte des TOML au démarrage (toutes les erreurs d'un coup) ;
   - garde-fous chiffrés (minimum de produits, % de rejets) : violation = **aucun stock écrasé**, code 3 ;
   - mode strict (`--strict`) ;
   - rapports par profil : bilan, rejets, diff avec l'exécution précédente, catégories candidates, `regen_meta.json` ;
   - empreinte de configuration (`config_hash`).
6. **Réglages externalisés** : tout est dans `donnees/reglages_defaut.toml` (défauts + liste des réglages autorisés) ; `configs_regen.toml` ne contient que les différences.
7. **Profils d'article** : une famille d'articles = un `[[profil]]` (périmètre, attributs, sortie) ; testé sur un profil de visserie (592 produits).
8. **Simplification** : 16 modules ramenés à 7 (`reglages`, `chargeur`, `extraction`, `filtres`, `sortie`, `pipeline`, `cli`).
9. **Un seul type de profil** : attributs composables par `[[profil.attribut]]` avec des sources simples (`colonne`, `libelle`, `table`, `constante`) et composites (`dimensions`, `classe_resistance`, `controle_libelle`, `essence`). Un attribut libre peut s'ajouter au bois (testé : « traitement » CL2/CL3/CL4).
10. **Régression corrigée** : `abac-vect` appelait l'ancienne API du regen ; il utilise maintenant les mêmes réglages que `sapeg-regen-stock` (option `--toml-regen`). Avant, il régénérait avec les réglages par défaut, donc un stock potentiellement différent.

## 5. Résultat sur l'export du 2026-10-23

| | Nombre |
|---|---|
| Lignes lues | 21 156 |
| Produits dans le périmètre | 454 |
| Produits chargés (`stock_enrichi.csv`) | 377 (dont 210 à classe estimée) |
| Retenus par le filtre charpente (`stock_charpente.csv`) | 230 |

Les 230 retenus : 151 épicéa, 35 douglas, 26 pin, 18 chêne ; 76 C24, 54 C18, 44 GL24h, 38 GT24, 18 D24. Écarts dans le périmètre : 57 branches exclues, 11 dimensions nulles, 4 incohérences libellé/colonnes, 3 types exclus, 2 unités de vente non acceptées.

Vérification de non-régression : après chaque refonte (externalisation, profils, un seul type de profil, fusion des modules), `stock_enrichi.csv` et `stock_charpente.csv` ont été comparés cellule par cellule à la version d'origine : **identiques** (hors colonne `config_hash`).

## 6. Points ouverts

- **Faire suivre `classe_estimee` et l'essence jusqu'au moteur de calcul** : le moteur recalcule `id = classe_BxH` et prend le maximum des longueurs par section, sans essence ni indicateur d'estimation ; un résultat sur classe estimée n'est donc pas repérable. À traiter « à la réattribution des codes article en sortie du moteur ».
- **GT24** (contrecollé) à confirmer auprès du fabricant ; D24 et C18 sont des règles métier de CAB.
- **Longueur récupérable dans le libellé** : au moins 3 produits (dont 103506, 103507 « lot de 4 ») ont la longueur à 0 en colonne mais « L.x m » dans le libellé. La famille « tasseaux douglas 27x40 » disparaît entièrement (mère à longueur 0 + enfant rejeté pour incohérence).
- **Seuils des garde-fous** (10 %, 5 %, 35 %) : choisis sans historique ; à rapporter à un historique d'exports (ex. export de février).
- **Produits non couverts** : LVL et poutre en I (sans classe EN 338/14080), iroko et exotiques.
- **Libellé de configuration** : `libelle_config_materiau` n'est plus tronqué en entier (`{b:g}`) ; seul changement de format possible sur des sections fractionnaires.
- **Aucun test automatisé** sur le regen (un `tests/test_golden_ec5.py` existe côté moteur).
- **Fichiers `.bat` de `commande/`** : ils s'exécutent dans `commande/` (`cd /d "%~dp0"`) où il n'y a ni `configs_regen.toml` ni CSV ; `vider_resultats.bat` ne connaît pas les nouveaux rapports.
- **Dépendance** : `click` est déclaré dans `src/sapeg_regen_stock/pyproject.toml` (il manquait dans le `.venv`).

## 7. Commits

| Commit | Contenu |
|--------|---------|
| `54358bd` | Regen stock : profils d'article, réglages externalisés, garde-fous et rapports |
| `38fb802` | Regen stock : un seul type de profil, attributs composables par sources |

Les commits `445339d` (correction w_fin EC5, tests golden) et `ea8ce24` (info questionnaire) ont été faits par l'utilisateur sur la même branche.

## 8. Audit de fiabilité du moteur EC5 (même journée, hors regen)

Un audit distinct a classé les points du calcul : ELU sain ; ELS fin, hypothèses de charge et absence de tests = prédimensionnement seulement. Principaux points : `w_fin` sous-estimé, durées de charge, vent, effort normal jamais calculé, `L_max` dernier L admissible. Détail dans la mémoire du projet (`audit-fiabilite-2026-11-30`). Le commit `445339d` en traite une partie.
