---
name: audit-fiabilite-2026-11-30
description: "Audit de fiabilité abac-vect (EC5) du 2026-11-30 — bugs, risques, ordre de correction"
metadata:
  node_type: memory
  type: project
  originSessionId: 6d83ac1f-95d8-4fc5-b5e1-367a5191b34f
  modified: 2026-11-30T13:01:52.408Z
---

Audit du 2026-11-30 (lecture du cœur du calcul + 2 tests numériques ; sapeg_regen_stock/sortie survolés ; comparatif MD Bat non rejoué ; valeurs normes de mémoire).

Verdict : ELU sain (k_crit, k_c, flexion, double flexion, cisaillement, tables kmod/kdef/γM OK) ; ELS fin + hypothèses de charge + 0 test = outil de prédimensionnement seulement.

**Erreurs non conservatrices**
1. w_fin_brut / w_net_fin sous-estimées : G2 sans (1+k_def) (traité comme Q) + terme ψ2·k_def·w_Q absent. Test solive C24 63x225 L=4 cat A : 7,90 mm code vs 9,04 mm EC5 (−12,5 %). ETAT_FLECHES.md prétend "formule exacte" : faux. (w_2 est correct : G2 inst dans w_Q + k_def(wG+wG2).)
2. Durées de charge : Q toujours moyen_terme (cat E = long terme) ; neige toujours court_terme ; neige_altitude (>1000 m) jamais utilisée par _charger_psi.
3. Vent : c_pe fixe 0,8 pression, pas de soulèvement / G favorable (1,0·G+1,5W), vent décomposé comme charge verticale (cos/sin) au lieu de ⊥ rampant (q_y=w, q_z=0).
4. PanneAplomb q_z=q·tanα non standard, à valider.
5. N_d jamais calculé (effort_normal_kN non surchargé) → traction/compression/flambement/flexion composée = code mort ; compression axiale chevron ignorée.

**Conservateur / masqué**: Hankinson inversé (angle = 90°−α) masqué par Appui ; chevron charge non projetée ⊥ (docstring fausse) + flèche /cosα ; k_h, k_sys, réduction V près appuis ignorés ; E_0,05 feuillus D* et E/f_v GL à recouper avec EN 338 / EN 14080.

**Process**: aucun test (testpaths=tests inexistant) ; p5_synthese L_max = dernier L admissible (pas premier échec), pas d'interpolation, taux_determinant sur toute la plage ; fallbacks silencieux (filtre introuvable→stock_enrichi, except Exception ignorés, section custom→rectangle, id_config_materiau tronque int(b)xint(h), pas de validation L_min>L_max) ; Reserve.md décrit un registre_calcul.csv/hash inexistant dans le code ; .pyc versionnés ; uv.lock présent.

**Usage**: bon = solive/panne déversée neige seule ψ2=0 ELU ; moyen = ELS fin/2nd œuvre ; à éviter = cat E, altitude>1000, vent ; à vérifier main = chevron, aplomb, effort normal.

**Ordre de correction**: 1) w_fin 2) tests golden pytest 3) durées de charge/neige_altitude 4) L_max 5) tables matériaux 6) vent, Hankinson, doc chevron.

**Why:** l'utilisateur veut un état des lieux de fiabilité réutilisable (et à confronter au questionnaire adhérent). **How to apply:** relire avant toute modif du moteur ; vérifier si un point est déjà corrigé (git log) avant de le re-signaler.

## Addendum — concordance avec le questionnaire adhérent (docs/Etat du questionnaire_2026-11-30.docx, 23 captures)
Questionnaire n'expose que PanneDeversee (pentes 4-45°, entraxe 1,2/1,7) et Solive (habitation 150 kg/m², entraxe 0,4/0,5/0,6), portée 2-10 m arrondie 0,25 sup., essence (Épicéa/Douglas/Chêne/Pin), total chargement 64 daN/m² (panne) / 52 (solive) = g_k des TOML. Chevron/aplomb/vent/cat E/altitude inaccessibles → bugs correspondants non exposés.
Écarts relevés : (a) "vent 3" annoncé en hypothèse mais vent non pris en compte (w_k=0) ; (b) s_k=0,36 = 0,8×0,45 (A1) → μ1 peut être appliqué 2 fois (−20 % neige) — À CONFIRMER ; (c) pas de question altitude ; (d) w_fin (bug 1) jamais déterminant dans verification_calcul.csv (masqué) ; vérif déterminante panne = w_2_z (1,03 M/1,3 M cas), critère par axe non normatif ; (e) limite w_2 solive 400 (TOML) vs 350 (CSV) vs 500 (BA13 fragile, CODIFAB) ; (f) "avec anti-déversement" mais entraxe_antideversement_mm=0 (conservateur) ; (g) g2=0,17 et second_oeuvre=true fixes quel que soit BA13/Lambris ; (h) "Toiture-terrasse accessible non couverte uniquement" ambigu, q_k=0 en panne ; (i) Chêne = classe D, E_0,05 table suspecte ; (j) 52 daN/m² solive absent de la liste g_k (0,515/0,525) → arrondi d'affichage.

## Neige — vérifié (2026-11-30)
CONFIRMÉ : TOML s_k=0,36 (=0,8×0,45 A1, valeur toiture) mais p1/ec1.neige réappliquent μ1(α) → neige effective = 0,8× la valeur EC1 correcte à toute pente (0,288 ≤30°, 0,144 à 45°). Rétro-calcul du cas MD Bat (45°, GL28h 10x32, e=1,2, ELU2) : MD Bat applique 0,36×cosα×e SANS μ1 (S=0,3055 kN/m) ; le code donne 0,1222 à 45°. Cas de référence NON reproduit avec les entrées d'ETAT_FLECHES : code eta_m_y≈25 % (MD Bat 35 %), w_2≈91 % (MD Bat 167 %). Aussi : FlexionAxeFort utilise M_d (pas M_y) contrairement à sa docstring (conservateur). Décision à prendre : s_k=0,45 sol + μ1 (EC1 correct, recommandé) ou s_k toiture sans μ1 (aligné MD Bat). Docs incohérentes (processus_calcul_detaille: sans cos pour panne).

## État à la fin de la session (2026-11-30) — reprise sur un autre poste
**Fait et commité** : commit 445339d sur main (NON poussé) : w_fin EC5 (7.3), L_max avant premier échec (p5_synthese + vues.py), s_k=0,45 dans configs_calcul_vect.toml, docs ETAT_FLECHES (#5) et Structure Form.md (A1 ≤ 200 m, vent non pris en compte), tests/test_golden_ec5.py (8 OK ; 4 échouent sur l'ancien code). Périmètre : panne déversée + solive, sans vent, altitude ≤ 200 m, option A neige (μ1 appliqué une fois par le code).
**Calcul complet relancé** (2026-11-30 ~15h30, resultats/ ignoré par git → à relancer sur l'autre poste) : abaque_questionnaire.csv 1 572 438 lignes (PanneDeversee 1 496 870 + Solive 75 568), aucun trou de portée, aucune portée > longueur_max_article_m. Portées max panne : 4° = 10,0 m (= borne de grille L_max_m=10, pas une convergence), 15° = 9,25, 30–45° = 7,5 m (section 140×480, vérif déterminante w_2_z ; taux min à 7,75 m = 1,02–1,08 > 1 : convergence réelle par le calcul, pas une règle). 9,6 % des produits sont limités par la longueur d'article du stock, pas par le calcul (raison `longueur_dépassée`).
**Reste à faire** :
1. Docs : modeles_config.md (exemples s_k_kNm2=0.36 ~l.263/293/347 → 0,45 valeur au sol) ; processus_calcul_detaille.md (cos α manquant pour la panne) ; vérifier rendu LaTeX ligne #5 de ETAT_FLECHES.md.
2. Écran d'accueil du questionnaire en ligne (Typeform, hors dépôt) : retirer « vent 3 », ajouter « altitude ≤ 200 m ».
3. Rejouer le cas témoin MD Bat (resultats/comparatif/Temoin Panne devers.png) : non reproduit (η 25 % vs 35 %, w_2 91 % vs 167 %) ; MD Bat semble prendre la résultante vectorielle pour w_inst ; écart neige à forte pente (MD Bat sans μ1).
4. Audit non traité : durées de charge (cat E, neige_altitude), recoupement tables matériaux EN 338/EN 14080 (Chêne D, E_0,05), Hankinson inversé, doc chevron/aplomb/N_d, fallbacks silencieux, limite w_2 solive (400/350/500), g2/second-œuvre selon BA13 vs lambris, FlexionAxeFort M_d vs M_y, critère w_2 par axe non normatif, confirmer zone A1 Bretagne/Ille-et-Vilaine sur la carte NA.
5. Non commité : docs/Etat du questionnaire_2026-11-30.docx (non suivi). Pas de push fait.

## Réaudit 2026-12-01 — corrections 1→17 faites (NON commitées)
ρ_mean pour poids propre, w_2 avec fluage ψ2·Q (= w_fin − w_inst(G1)), ELS_CAR en ψ0, accompagnement ψ par charge (psi_accomp), durées de charge via psi_coefficients.csv (+altitude_m, duree_charge_q), l_ef=0,9l+2h, M_y en axe fort, combo déterminante renseignée, plus de repli silencieux (moteur), L_min>L_max refusé, doublon ELU_STR_G supprimé, tables C f_v EN 338:2016 / D E_0,05 ; GL/GT restent valeurs EN 1194 à recouper. Vent/aplomb/N_d : non modélisés (avertissement vent seulement ; tanα aplomb = équilibre correct). 23 tests OK. Calcul complet (abaque 1,5 M lignes) à relancer.

## État au 2026-12-01 (2e audit, commit 0e40ac6 + corrections non commitées)
**Traité depuis hier** : w_fin, durées de charge/neige_altitude, vent ⊥ rampant + soulèvement, N_d chevron, L_max avant premier échec, s_k=0,45, fallbacks silencieux (filtre introuvable, except), FlexionAxeFort M_y, tests golden (44). Aujourd'hui : base DuckDB `resultats/abaque.duckdb` (tables configs/sections/articles/perimetres/resultats + vue abaque, vues CSV en SQL, `--vues-seulement`, `--export-complet`), calcul par section (51 pour 230 articles, 14-17 min, 528 Mo au lieu de 18 Go), ids de config uniques (tous champs multi-valués), `classe_estimee` propagée, k_crit = information (taux 0), flexion+compression flambement 6.23/6.24 active en flexion simple, compression oblique chevron seulement avec θ=90°−α (mon 1er audit avait faussement validé θ=α), g_k = G1+G2 (g_k ≥ g2 exigé), altitude_m développable, GL24h/GL28h f_v=3,5, D30–D70 retirées.
**Cas témoin MD Bat rejoué (panne déversée GL28h 100×320, L=5, 45°, e=1,2, g=0,40, g2=0,17, neige 0,36 sans μ1 ⇔ s_k=0,9 avec μ1)** : contraintes σ_m,y/σ_m,z identiques à 0,3 % (charges et décomposition validées). Écarts : f_m,d MD Bat 184 vs code 201,6 daN/cm² (−9 %, inexpliqué) ; cisaillement code +48 % (MD Bat sans k_cr) ; flèches : résultante vectorielle du code ≈ 0,90 × MD Bat (22,1/5,3/15,1 mm vs 24,5/5,8/16,7), flèche verticale du code ≈ 0,70 × MD Bat. MD Bat prend la RÉSULTANTE ; le code a basculé sur la composante verticale, et les critères ELS PAR AXE (w_*_y, w_*_z) rapprochent le résultat de MD Bat : ils causent 413 110 échecs de panne (6,9 %) et retirent 0,75–1,25 m de portée max à 30–45°. DÉCISION OUVERTE : garder les critères par axe (option explicite + doc) ou non.
**Reste ouvert** : (7) flèche chevron /cosα (≈ +50 % à 35°) ; (9) longueur commerciale sans marge d'appui ; limite w_2 solive TOML 400 vs CSV 350 vs CODIFAB 500 (fragile ≤5 m) ; g2=0,17/second_oeuvre fixes ; entraxe_antideversement=0 ; GT18/GT24 (famille bois_reconstitue, k_def 0,8, valeurs non vérifiées) ; `verification_calcul.csv` 4,9 Go à alléger ou supprimer ; `inclure_estimee=true` (120 articles sur classe estimée dans le calcul, mémoire d'hier disait désactivé) ; docs modeles_config.md/processus_calcul_detaille.md à vérifier (s_k, cos α) ; écran d'accueil Typeform (vent 3 / altitude) ; configs de test chevron absentes de la TOML (corrections chevron couvertes par tests seulement).
**GT18/GT24 résolu (2026-12-01, non commité)** : GT = bois massif reconstitué (BMR, contrecollé duo/trio) ; FNB fiche produit n°7 (mai 2018, NF EN 14080) : classes GT18/GT24 = classes C18/C24 des lamelles, propriétés (résistance, rigidité, masse volumique) = celles des lamelles. Table : GT18=C18, GT24=C24 (f_v 3,4/4,0 au lieu de 1,8/2,5 d'une ancienne fiche CTBA prNF B52-010), famille `bois_massif_reconstitue` (k_def 0,6/0,8/2,0, kmod du massif), γ_M=1,30 par prudence, sans source normative pour le BMR (annexe nationale NF EN 1995-1-1/NA à lire dans le texte officiel). Reste : confirmer fabricant = lamelles C24 pour les 38 contrecollés (classe estimée, aucune classe écrite) ; C24 f_t0 table=14 vs 14,5 cité EN 338:2016 (source secondaire, à recouper).

**Règle de sources (utilisateur, 2026-12-01)** : ec5pe.com est un site généré par IA, PAS une référence valide ; ne jamais s'en servir ni le citer. Sources acceptables : normes (EN/NF/NA), FNB/CNDB/FCBA/CODIFAB, fiches fabricants, logiciel MD Bat. Sites de calcul et blogs : à écarter.
