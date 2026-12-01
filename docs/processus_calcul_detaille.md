# Processus de calcul ABAC-Charpente — Référence technique

> **Périmètre** : du CLI `abac-vect` jusqu'aux CSV de sortie. Formules, hypothèses, structures de données.
> **État** : décembre 2026 (calcul par section, base DuckDB). Les formules renvoient à `src/abac_charpente_vectoriser/` ;
> les colonnes de sortie sont décrites dans [COLONNES_ABAQUE.md](COLONNES_ABAQUE.md), les paramètres dans [../modeles_config.md](../modeles_config.md).

---

## 1. Vue d'ensemble

```mermaid
flowchart TD
    CLI["abac-vect --toml-calcul …"] --> REGEN
    REGEN["sapeg_regen_stock\nALL_PRODUIT_*.csv → resultats/stock.duckdb\n(article_<profil>, filtre_resultat, vue_<filtre>, rapport_*, execution)\n(ou --stock : CSV direct, sans régénération)"] -->|"ATTACH lecture seule\nvue du filtre (--filtre)"| LOAD
    LOAD["charger_depuis_dataframe\nstock → list[ConfigMatériauVect]\n(propriétés EN 338 / EN 14080 jointes sur la classe)"] --> SEC
    SEC["Sections distinctes\n(classe, b, h, propriétés) — 51 pour 230 articles\nchaque article renvoie à son id_section"] --> BOUCLE

    subgraph BOUCLE["Pour chaque [[config_calcul]], puis chaque combinaison du produit cartésien"]
        direction TB
        F["Filtres matériaux → perimetres"] --> C0["EC0 : combinaisons ELU / ELS"]
        C0 --> P1["p1 : charges caractéristiques (kN/m)"]
        P1 --> P2["p2 : espace tenseur (n_L, n_C, n_M)\nM_d, V_d, N_d, résistances, k_crit, k_c, limites ELS"]
        P2 --> P3["p3 : vérifications ELU → taux max par (L, matériau)"]
        P2 --> P4["p4 : vérifications ELS → taux max par (L, matériau)"]
        P3 & P4 --> P5["construire_resultats\n(taux global, verifie)"]
    end

    BOUCLE -->|"écriture par blocs de 50 combinaisons"| DB[("resultats/abaque.duckdb\nconfigs · sections · articles\nperimetres · resultats")]
    DB --> VUE["vue SQL « abaque »\nlongueur max article + marge, indice de classement"]
    VUE --> VUES["vues persistantes vue_<nom>\n(configs_sortie_vect.toml)"]
    VUES -->|"csv = true seulement"| CSV["abaque_questionnaire.csv"]
```

Les portées, les combinaisons EC0 et les **sections** sont traitées en une passe NumPy (tenseur `(n_L, n_C, n_M)`).
Les résultats ne sont jamais accumulés en mémoire : ils sont écrits dans la base par blocs.

### Calcul par section, pas par article

Le calcul ne dépend que de la section et de la classe (`b`, `h`, propriétés mécaniques). Deux articles qui ne diffèrent que par
`id_produit`, libellé, essence, classe estimée ou longueur commerciale donnent les mêmes taux : ils partagent le même `id_section`.
Les articles sont rattachés aux résultats **à la lecture** (vue `abaque`), pas dans le calcul.

---

## 2. Structures de données

| Objet | Rôle |
|---|---|
| `ConfigMatériauVect` (dataclass figée) | classe, famille (`bois_massif`, `bois_lamelle_colle`, `bois_massif_reconstitue`), `b`, `h`, `A`, `I_y`, `I_z`, `W_y`, `W_z`, `A_eff` (= A·k_cr), résistances `f_*_k`, `E_0,mean`, `E_0,05`, `ρ_k`, `type_section`, + identité article (`id_produit`, `libelle`, `essence`, `classe_estimee`) |
| `ConfigCalculVect` (Pydantic) | une section `[[config_calcul]]` ; valide `classe_service ∈ {1,2,3}`, `L_min ≤ L_max`, `g_k ≥ g2_k` |
| `CombinaisonEC0Vect` (dataclass figée) | `γ_G`, `γ_G2`, `γ_Q1`, `γ_Q,accomp`, `psi_accomp`, `type_charge_principale`, `duree_charge`, `sens_vent` |
| `EspaceCombinaisonTenseur` | tenseurs de sollicitations `(n_L, n_C, n_M)`, résistances `(n_C, n_M)`, `k_crit` / `k_c` `(n_L, n_M)`, limites ELS |
| `TypePoutreVect` (ABC) | polymorphisme : décomposition des charges, déversement, effort normal, compression oblique. Aucun `if` sur le type dans p3/p4 |
| `ResultatVerification` | `taux_LCM` + `valeur_intermediaire` optionnelle (MPa, mm, adim) |

**Produit cartésien** : chaque champ en liste (`L_min_m`, `L_max_m`, `pente_deg`, `entraxe_m`, `classe_service`, `g_k_kNm2`,
`g2_k_kNm2`, `q_k_kNm2`, `s_k_kNm2`, `w_k_kNm2`, `longueur_appui_mm`, `k_c90`, `altitude_m`) engendre une combinaison par valeur.
Les doublons d'une liste sont retirés. L'`id_config_calcul` de chaque combinaison porte **toutes** les valeurs variables
(ex. `PANNE_DEVERSEE_W2_P30_E1.2_G0.35_G20.17`) ; un id en double arrête le calcul.

---

## 3. Charges caractéristiques (p1, kN/m)

`e` = entraxe, `α` = pente. Les charges surfaciques sont celles de la TOML.

| Charge | Formule | Remarque |
|---|---|---|
| Poids propre `g_pp` | `ρ · 9,81e-3 · A` avec `ρ = ρ_mean = 1,2·ρ_k` (massif, BMR) ou `1,1·ρ_k` (lamellé-collé) | réglable : `poids_propre_masse_volumique` |
| G1 | `(g_k − g2_k) · e` | `g_k` est la charge permanente **totale** G1 + G2 |
| G2 (fragile) | `g2_k · e` | toujours défavorable |
| Q | `q_k · e` | |
| Neige S | `μ₁(α) · s_k · e · cos α` | `s_k` au sol, sur projection horizontale ; μ₁ = 0,8 jusqu'à 30°, décroît linéairement jusqu'à 0 à 60° |
| Vent W (pression) | `\|w_k · c_pe · e\|` | perpendiculaire au rampant ; `c_pe` = 0,8 (simplifié) |
| Vent W (soulèvement) | `\|w_k · c_pe,dép · e\|` | `c_pe,dép` = 0,6 (simplifié, à valider) |

### Décomposition par type de poutre

| Type | `q_y` (axe fort) | `q_z` (axe faible) | Autres |
|---|---|---|---|
| Solive, Sommier | `q` | 0 | horizontale |
| Chevron | `q · cos α` | 0 | `N_d = −q · sin α · L` (compression) ; `L_proj = L · cos α` ; compression oblique à l'appui |
| PanneDeversee | `q · cos α` | `q · sin α` (si `double_flexion`) | section ⊥ rampant ; axe fort incliné de α |
| PanneAplomb | `q` | `q · tan α` (toujours) | section verticale |

Le vent, perpendiculaire au rampant, s'ajoute à `q_y` sans projection (Aplomb : `y = w cos α`, `z = w sin α`). Efforts, appuis simples :

`M_d = |q_y| · L² / 8` · `V_d = √(q_y² + q_z²) · L / 2`

---

## 4. Combinaisons EC0 et durées de charge

Une charge variable est **active** si sa valeur caractéristique est > 0. ψ lus dans `donnees/psi_coefficients.csv` (AN France).

| Identifiant | État | Contenu |
|---|---|---|
| `ELU_STR_G` | ELU | `1,35·G` seul (toujours générée ; `k_mod` permanent) |
| `ELU_STR_G+Q` / `+S` / `+W` | ELU | `1,35·G + 1,5·variable principale + 1,5·Σψ₀·accompagnement` |
| `ELU_STR_Gfav+W` | ELU | `1,0·G + 1,5·W` en **soulèvement** (G favorable), si vent actif |
| `ELS_CAR_G+Q` / `+S` / `+W` | ELS | `G + principale + Σψ₀·accompagnement` (EN 1990 6.14) |
| `ELS_FREQ_G+Q` | ELS | `G + ψ₁·Q + Σψ₂·accompagnement`, si Q actif |
| `ELS_QPERM` | ELS | `G + Σψ₂·variables` (sert au fluage `k_def`) |

**Durée de charge** (EC5 §3.1.3(2)) = la plus courte parmi G (permanent) et les variables réellement présentes, y compris
celles d'accompagnement de poids non nul : Q selon `categorie_q` (A–D moyen terme, E long terme, H court terme, forçable par
`duree_charge_q`) ; neige court terme (≤ 1000 m) ou moyen terme (> 1000 m, `altitude_m`) ; vent instantané.
`k_mod` : `donnees/kmod.csv` selon famille × classe de service × durée.

---

## 5. Vérifications ELU (p3)

Résistances : `f_d = k_mod · f_k / γ_M` ; `γ_M` : `donnees/gamma_m.csv` (massif 1,30 ; lamellé-collé 1,25 ; BMR 1,30 par prudence).
Pour chaque vérification, le taux retenu est le **maximum sur les combinaisons ELU** ; l'identifiant de la combinaison
déterminante et la valeur intermédiaire (MPa) sont conservés.

| Id | Vérification | Taux |
|---|---|---|
| `sigma_m_y` | flexion axe fort, EC5 §6.1.6 (6.11) | `σ_m,y / (k_crit · f_m,d)` ; `σ_m,y = M_y / W_y` |
| `sigma_m_z` | flexion axe faible (6.12), double flexion | `σ_m,z / f_m,d` |
| `eta_m_y`, `eta_m_z` | double flexion (6.19), (6.20) | `σ_y/(k_crit f_m) + k_m σ_z/f_m` ; `k_m σ_y/(k_crit f_m) + σ_z/f_m` ; `k_m = 0,7` |
| `tau_d` | cisaillement §6.1.7 | `1,5 · V_d / (k_cr · A) / f_v,d` ; `k_cr = 0,67` |
| `sigma_c90` | appui §6.1.5 | `V_d / (b · l_appui) / (k_c90 · f_c90,d)` |
| `k_crit` | **information** (déversement §6.3.3) | taux **nul** ; la valeur de `k_crit` reste en `*_val_adim`. Le déversement est vérifié dans `sigma_m_y` |
| `sigma_t0` | traction // fil §6.1.2 | `N_d / A / f_t0,d` (N_d > 0) |
| `sigma_t90` | traction ⊥ fil §6.1.3 | `N_d sin α / A / f_t90,d` (N_d > 0, pièce inclinée) |
| `sigma_c0` | compression // fil §6.1.4 | `\|N_d\| / A / f_c0,d` (N_d < 0) |
| `k_c_y`, `k_c_z` | flambement §6.3.2 | `σ_c0 / (k_c · f_c0,d)` (N_d < 0) |
| `eta_ft` | flexion + traction §6.2.3 | `σ_t0/f_t0 + σ_m/f_m` |
| `eta_fc_y`, `eta_fc_z` | flexion + compression §6.2.4 (6.23), (6.24) | `(σ_c/f_c)² + σ_m/(k_crit f_m)` ; `… + k_m σ_m/(k_crit f_m)` |
| `eta_fdc_y`, `eta_fdc_z` | flexion + compression **avec flambement** §6.3.2 (6.23), (6.24) | `σ_c/(k_c,y f_c) + σ_m,y/f_m + k_m σ_m,z/f_m` ; `σ_c/(k_c,z f_c) + k_m σ_m,y/f_m + σ_m,z/f_m`. Actives dès que N_d < 0 ; **σ_m,z = 0 en flexion simple** (chevron) |
| `sigma_c_alpha` | compression oblique à l'appui §6.2.2 (6.16) | **chevron seulement** (fil le long du rampant). `θ = 90° − α` entre la réaction verticale et le fil ; `f_c,θ,d = f_c0 / (f_c0/(k_c90 f_c90) · sin²θ + cos²θ)`. Jamais plus sévère que `sigma_c90` |

**Effort normal** : seul le chevron en produit (`N_d = −q_vert sin α L`, appui bas reprenant tout l'axial, hypothèse conservatrice
au point de moment maximal). Les autres types ont `N_d = None` : les vérifications d'effort normal restent inactives.

**Déversement** : `l_ef = L` (ou `L/2` si `L ≤ 2·e_antidév`, ou `e_antidév`) ; avec `deversement_charge_rive_comprimee`
(défaut) `l_ef = 0,9·l + 2·h` (EC5 Tab. 6.1). `σ_m,crit = 0,78 b² E_0,05 / (h · l_ef)` ; `λ_rel,m = √(f_m,k / σ_m,crit)` ;
`k_crit = 1` si `λ ≤ 0,75`, `1,56 − 0,75 λ` jusqu'à 1,4, `1/λ²` au-delà. Sections rondes : `k_crit = 1`.

**Flambement** : `L₀ = L` (bi-appui), `λ_rel = (λ/π)·√(f_c0,k / E_0,05)`, `β_c = 0,2` (massif, BMR) ou `0,1` (lamellé-collé).

---

## 6. Vérifications ELS (p4)

Flèche bi-appui `w = 5 q L⁴ / (384 E_mean I)` (kN/m = N/mm). Les taux ELS sont calculés **sur les combinaisons ELS seulement**.

| Id | Flèche | Formule |
|---|---|---|
| `w_inst` | instantanée sous charges **variables seules** (AN France) | `w(Q)` ; désactivée si `w_inst = 0` dans le CSV (ex. chevron) |
| `w_fin_brut` | finale brute, EC5 §7.2(2) éq. (7.3) | `w_inst(CAR) + k_def · w(QPERM)` soit `(G1+G2)(1+k_def) + Q(1+ψ₂ k_def)` |
| `w_net_fin` | finale nette | `w_fin − contre-flèche` |
| `w_2` | second œuvre | `w_inst(G2 + Q) + k_def · w(QPERM)` = `w_fin − w_inst(G1)` ; si `second_oeuvre` |

Chaque flèche existe en trois variantes : **combinée** (`w_*`), **axe fort** (`w_*_y`) et **axe faible** (`w_*_z`, double flexion).
La flèche combinée est la composante **verticale** : `w_y cos(inclinaison) + w_z sin(inclinaison)` ; pour le chevron, divisée par
`cos α` et rapportée à la portée projetée.

Limites (`donnees/limites_fleche_ec5.csv`, source MD Bat / CODIFAB 1951, surchargeables dans la TOML) : par exemple panne
`L/300` (inst.), `L/125` (brute), `L/200` (nette), `L/500` (second œuvre) ; chevron `L/150` (nette), pas de `w_inst`.

> **Critères par axe** — les variantes `_y` et `_z` sont chacune comparées à la limite complète. Ce n'est pas un critère de l'EC5 :
> il rapproche le résultat de MD Bat, qui prend la résultante vectorielle des deux axes. Voir [ETAT_FLECHES.md](ETAT_FLECHES.md) §7.

---

## 7. Synthèse et longueur commerciale

- **Taux global** par (section, longueur) = maximum de tous les taux ELU et ELS (`construire_resultats`). `verifie = taux_global ≤ 1,0`.
- **Portée maximale admissible** (vues de type `agregation`) = dernière portée **avant le premier échec** (une portée plus longue qui repasse sous 1,0 n'est pas validée).
- **Longueur commerciale** (vue `abaque`) : un article est refusé (`verifie = False`, `verifie_raison = longueur_dépassée`) si
  `longueur_m + marge > longueur_max_article_m`. La marge vaut `2 × longueur_appui_mm` par défaut (`marge_longueur_article_mm`) :
  l'article doit couvrir la portée **et** les appuis, quelle que soit la façon dont l'utilisateur lit « portée entre appuis ».
- **Indice de classement** = coût relatif estimé (faible = plus économique ; pas de tarif réel) : volume de l'article acheté
  (b·h·longueur commerciale, m³) × coefficient de classe (`[indice_de_classement.coefficient_classe]`). La vue `questionnaire`
  n'en garde que les N meilleurs (`limite_par_groupe`, 10) par combinaison de réponses.

---

## 8. Sorties

| Sortie | Contenu |
|---|---|
| `resultats/stock.duckdb` | base du stock, **propre au regen** : `article_<profil>`, `filtre_resultat`, vues `vue_<filtre>` (retenus) et `vue_<filtre>_exclus`, `rapport_*`, `execution` (historique) ; écrite par `sapeg-regen-stock`, lue par `abac-vect` en lecture seule |
| `resultats/abaque.duckdb` | tables `configs`, `sections`, `articles`, `perimetres`, `resultats`, `stock_source` (copie du stock utilisé) et `stock_source_origine` (base, table, filtre, empreintes, date du regen) + vue `abaque` + vues `vue_<nom>` ; recréée à chaque calcul |
| `resultats/abaque_questionnaire.csv` | seule vue exportée en CSV (`csv = true`) : lignes vérifiées, pour la comparaison avec le questionnaire |
| vue `vue_verification_calcul` | toutes les portées par section × config, sans doublon d'article ; **dans la base seulement** (pas de CSV) |
| `--export-complet` | `abaque_complet_global.csv` : toute la vue en CSV (plusieurs dizaines de Go) |

`abac-vect --vues-seulement` régénère les CSV de vues depuis une base existante, sans recalcul (utile pour ajuster
`configs_sortie_vect.toml` ou les poids de l'indice). Le fichier `.duckdb` ne peut être ouvert que par un processus à la fois pendant l'écriture.

---

## 9. Tables normatives (`donnees/`)

| Fichier | Contenu | Source |
|---|---|---|
| `materiaux_bois.csv` | résistances, modules, masses volumiques | EN 338 (C, D) ; EN 14080 (GL24h, GL28h) ; GT18/GT24 = classes des lamelles C18/C24 (FNB fiche n°7, NF EN 14080). Autres GL : valeurs EN 1194 anciennes, **à recouper** |
| `kmod.csv`, `kdef.csv` | EC5 Tab. 3.1 et 3.2 | |
| `gamma_m.csv` | γ_M | AN France ; BMR 1,30 par prudence (non confirmé) |
| `params_ec5.csv` | `k_cr`, `k_m`, seuils de déversement, `β_c`, rapports ρ_mean/ρ_k | |
| `psi_coefficients.csv` | ψ₀, ψ₁, ψ₂ et durée de charge par catégorie | EN 1990 / AN France |
| `ec1_mu1_neige.csv`, `ec1_cpe_vent.csv` | μ₁(α), c_pe | EN 1991-1-3, EN 1991-1-4 (c_pe simplifié) |
| `limites_fleche_ec5.csv` | limites de flèche par usage | MD Bat, CODIFAB 1951 |

Les tables sont chargées une fois (cache `lru_cache`) à partir du paquet.

---

## 10. Tests

`uv run pytest` (64 tests) : cas « golden » recalculés à la main (EC5, EC0, EC1, flèches, déversement, chevron, vent), regen stock,
et sorties du moteur (ids uniques, calcul par section, classe estimée, longueur commerciale, vues CSV). Un test qui casse signale
qu'une formule du moteur a changé.

---

## 11. Carte du code

Détail des fonctions : docstrings des modules (`src/abac_charpente_vectoriser/abac_charpente_vectoriser/`). Vue d'ensemble :

| Module | Rôle |
|---|---|
| `moteur_vect.py` | CLI `abac-vect` et orchestration (`run`, `regenerer_vues`) ; produit cartésien, ids, calcul par section, longueur commerciale |
| `modeles/` | `ConfigCalculVect` (Pydantic), `ConfigMatériauVect`, `CombinaisonEC0Vect`, `TypeSection` |
| `chargeur/` | `charger_depuis_csv` (stock → matériaux, propriétés de section), `appliquer_filtres` |
| `ec0/combinaisons.py` | combinaisons ELU / ELS et durées de charge |
| `ec1/neige.py`, `ec1/vent.py` | charges de neige (μ₁) et de vent (c_pe) |
| `ec5/proprietes.py` | `k_mod`, `k_def`, `γ_M`, résistances de calcul, `k_crit`, `k_c` |
| `pipeline/p1_charges.py` … `p4_els.py` | charges, espace tenseur (`espace.py`, `p2_combinaison.py`), vérifications ELU, vérifications ELS |
| `protocoles/` | interfaces abstraites : `TypePoutreVect`, `VerificationELU`, `VerificationELS`, `ResultatVerification` |
| `types_poutre/` | `SoliveVect`, `SommierVect`, `ChevronVect`, `PanneDeverseeVect`, `PanneAplombVect` |
| `verifications/ec5/` | une classe par vérification (flexion, tranchant, appui, déversement, flambement, effort normal, combinées, compression oblique, flèches) ; registres `VERIFICATIONS_ELU` / `VERIFICATIONS_ELS` |
| `sortie/abaque_complet.py` | `construire_resultats` (résultats d'une combinaison), `ligne_config` (ses paramètres) |
| `sortie/base_duck.py` | `BaseAbaque` (écriture par blocs), `creer_vue_abaque` (vue SQL, indice de classement) |
| `sortie/vues.py` | vues CSV en SQL ; `exporter_abaque_csv` |
| `outils.py`, `sortie/sql.py` | `lire_toml`, `scalaire` ; helpers SQL partagés |
| `donnees/` | tables normatives CSV (section 9) |
| `sapeg_regen_stock/` | paquet séparé : ingestion de l'export SAPEG ([REGEN_STOCK.md](REGEN_STOCK.md)) ; aucun import depuis `abac_charpente_vectoriser` |

Pour ajouter un type de poutre : sous-classe de `TypePoutreVect` enregistrée dans `types_poutre/__init__.py` (aucun `if` sur le type dans p3/p4).
Pour ajouter une vérification : classe `VerificationELU` / `VerificationELS` ajoutée à `verifications/__init__.py`.
