# Colonnes de l'abaque — vue `abaque` de `resultats/abaque.duckdb`

> Le calcul n'écrit plus `abaque_complet_global.csv` (plusieurs dizaines de Go). Le détail est dans la base DuckDB
> `resultats/abaque.duckdb` : tables `configs`, `sections`, `articles`, `perimetres`, `resultats`, et la **vue `abaque`**
> qui les assemble en « une ligne par combinaison × article × longueur ». Les vues de sortie (`configs_sortie_vect.toml`) sont des
> requêtes sur cette vue, enregistrées dans la base (`vue_<nom>`) ; seule celle du questionnaire est aussi exportée en CSV. Le stock utilisé est copié dans `stock_source` (origine : `stock_source_origine`). Export CSV complet de la vue : `abac-vect --export-complet`.
>
> Formules et hypothèses : [processus_calcul_detaille.md](processus_calcul_detaille.md). Paramètres TOML : [../modeles_config.md](../modeles_config.md).

Chaque vérification donne un **taux d'utilisation** `η ∈ [0, +∞[` ; la section est vérifiée si `η ≤ 1,0`.

## Lecture dans VSCodium / Python

```sql
ATTACH 'resultats/abaque.duckdb' AS ab (READ_ONLY);
SELECT verifie_raison, count(*) FROM ab.abaque GROUP BY 1 ORDER BY 2 DESC;
```

L'extension « DuckDB » de VSCodium sait attacher le fichier ; exécuter chaque instruction séparément. Ne pas ouvrir la base pendant un calcul.

---

## 1. Colonnes de configuration (une valeur par combinaison, table `configs`)

| Colonne | Description |
|---|---|
| `id_config_calcul` | Identifiant unique de la combinaison, avec **toutes** les valeurs variables (ex. `PANNE_DEVERSEE_W2_P30_E1.2_G0.35_G20.17`) |
| `type_poutre`, `usage` | Type d'élément ; usage pour les limites de flèche |
| `pente_deg`, `entraxe_m`, `classe_service` | Géométrie et classe de service |
| `g_k_kNm2`, `g2_k_kNm2` | Charge permanente **totale** (G1 + G2) et part fragile G2, kN/m² |
| `q_k_kNm2`, `categorie_q`, `s_k_kNm2`, `w_k_kNm2`, `type_toiture_vent` | Charges variables et vent |
| `double_flexion`, `fleches_double`, `contre_fleche_mm`, `second_oeuvre` | Options de vérification |
| `entraxe_antideversement_mm`, `longueur_appui_mm` | Déversement ; longueur d'appui |
| `marge_longueur_article_m` | Marge ajoutée à la portée pour juger la longueur d'un article (2 × appui par défaut), en m |
| `limite_fleche_inst`, `limite_fleche_fin_brut`, `limite_fleche_fin`, `limite_fleche_2` | Limites effectivement appliquées (`L/x`) ; `None` = vérification désactivée |

## 2. Colonnes article / section

| Colonne | Description |
|---|---|
| `id_produit`, `libelle`, `essence` | Article SAPEG (table `articles`) |
| `id_config_materiau` | Identifiant section `classe_b×h` (non unique par article) |
| `classe_resistance` | Classe EC5 (C18, C24, D24, GL24h, GT24…) |
| `classe_estimee` | **`True` si la classe n'est pas écrite sur l'article** (estimée par le regen stock : C18 par défaut, GT24 contrecollé, D24 chêne QP1) |
| `b_mm`, `h_mm` | Section |
| `longueur_m` | Portée entre appuis `L` (m) |
| `longueur_max_article_m` | Longueur commerciale de l'article (stock) |

## 3. Résultat global

| Colonne | Calcul |
|---|---|
| `taux_global` | `max` de tous les taux ELU et ELS |
| `verifie_raison` | Vérification qui produit `taux_global` ; ou `longueur_dépassée` si l'article est trop court |
| `verifie` | `True` si `taux_global ≤ 1,0` **et** article assez long : `longueur_m + marge_longueur_article_m ≤ longueur_max_article_m` |
| `indice_de_classement` | coût relatif estimé = volume de l'article (m³) × coefficient de classe ; faible = plus économique, ce n'est pas un prix. Absent si `actif = false` |

---

## 4. Colonnes de vérification

Pour chaque vérification `<id>` : taux `elu_<id>` / `els_<id>`, combinaison déterminante `elu_<id>_combi` / `els_<id>_combi`
(id EC0 : `ELU_STR_G+S`, `ELS_CAR_G+Q`…), valeur intermédiaire `elu_<id>_val_MPa` (contrainte), `elu_<id>_val_adim`
(`k_crit`, `k_c_y`, `k_c_z`) ou `els_<id>_val_mm` (flèche).
**Dans les CSV de sortie, les colonnes sont renommées** `<id>_[elu]` / `<id>_[els]` (ex. `sigma_m_y_[elu]`, `w_2_z_[els]`).

### ELU

| `<id>` | Vérification | Remarque |
|---|---|---|
| `sigma_m_y` | Flexion axe fort, EC5 §6.1.6 (6.11) | `σ_m,y / (k_crit f_m,d)` ; `M_y` si double flexion, sinon `M_d` |
| `sigma_m_z` | Flexion axe faible (6.12) | double flexion seulement |
| `eta_m_y`, `eta_m_z` | Double flexion (6.19), (6.20) | `k_m = 0,7` |
| `tau_d` | Cisaillement §6.1.7 | `k_cr = 0,67` |
| `sigma_c90` | Appui §6.1.5 | `R_d = V_d`, `k_c90` de la TOML |
| `k_crit` | **Information** (déversement §6.3.3) | **taux toujours 0** ; `k_crit` dans `*_val_adim`. Le déversement est vérifié dans `sigma_m_y` |
| `sigma_t0`, `sigma_t90`, `sigma_c0` | Traction // fil, traction ⊥ fil, compression // fil (§6.1.2 à 6.1.4) | effort normal : chevron seulement |
| `k_c_y`, `k_c_z` | Flambement §6.3.2 | N_d < 0 ; `k_c` dans `*_val_adim` |
| `eta_ft` | Flexion + traction §6.2.3 | N_d > 0 |
| `eta_fc_y`, `eta_fc_z` | Flexion + compression §6.2.4 (6.23), (6.24) | sans flambement |
| `eta_fdc_y`, `eta_fdc_z` | Flexion + compression **avec flambement** §6.3.2 (6.23), (6.24) | actives dès N_d < 0, y compris en flexion simple (chevron, σ_m,z = 0) |
| `sigma_c_alpha` | Compression oblique §6.2.2 (6.16) | chevron seulement ; `θ = 90° − pente` ; jamais plus sévère que `sigma_c90` |

Une vérification inactive (condition non remplie) a un taux 0.

### ELS (flèches, `w_*`)

Quatre flèches, chacune en trois variantes (combinée `w_*`, axe fort `w_*_y`, axe faible `w_*_z`) :

| Base | Flèche | Limite (colonne de config) |
|---|---|---|
| `w_inst` | Instantanée sous charges **variables seules** (AN France) | `limite_fleche_inst` |
| `w_fin_brut` | Finale brute `w_inst(CAR) + k_def · w(QPERM)` (EC5 7.3), avant contre-flèche | `limite_fleche_fin_brut` |
| `w_net_fin` | Finale nette = brute − `contre_fleche_mm` | `limite_fleche_fin` |
| `w_2` | Second œuvre `w_inst(G2+Q) + k_def · w(QPERM)` | `limite_fleche_2` |

- La variante **combinée** est la composante **verticale** ; pour le chevron, divisée par `cos α` et rapportée à la portée projetée.
- Les variantes **par axe** (`_y`, `_z`) sont chacune comparées à la limite complète : critère **non normatif** qui rapproche le résultat
  de MD Bat (résultante vectorielle). Voir [ETAT_FLECHES.md](ETAT_FLECHES.md) §7.
- Valeur intermédiaire : flèche en mm.

---

## 5. Combinaisons EC0 (valeurs de `*_combi`)

| Identifiant | État | Contenu |
|---|---|---|
| `ELU_STR_G` | ELU | `1,35·G` |
| `ELU_STR_G+Q`, `ELU_STR_G+S`, `ELU_STR_G+W` | ELU | variable principale (γ = 1,5) + accompagnement ψ₀ |
| `ELU_STR_Gfav+W` | ELU | `1,0·G + 1,5·W` en soulèvement |
| `ELS_CAR_G+Q`, `ELS_CAR_G+S`, `ELS_CAR_G+W` | ELS | caractéristique |
| `ELS_FREQ_G+Q` | ELS | fréquente (ψ₁) |
| `ELS_QPERM` | ELS | quasi-permanente (ψ₂), pour le fluage |

Seules les charges actives (valeur > 0) donnent des combinaisons. `k_mod` suit la durée de charge de la combinaison (voir
[processus_calcul_detaille.md](processus_calcul_detaille.md) §4).

---

## 6. Colonnes calculées par les vues de type `agregation`

| Colonne | Calcul |
|---|---|
| `longueur_max_admissible_m` | Plus grande portée vérifiée **avant le premier échec** (par config × article) |
| `verif_determinante`, `taux_determinant` | Vérification au taux le plus élevé à cette portée, et son taux |
| `csl_valide` | `True` si la portée admissible ne dépasse pas la longueur commerciale |

---

*Mis à jour en décembre 2026 — pipeline abac-vect (base DuckDB).*
