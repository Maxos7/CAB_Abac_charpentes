"""Lecture du fichier stock SAPEG et attribution des valeurs (EF-001, EF-002).

Le CSV est lu UNE fois ; chaque profil d'article le parcourt ligne à ligne :

    1. périmètre        catégories (branches de l'arbre), unité de vente, type de produit
    2. doublons         identifiant produit
    3. attributs        les [[profil.attribut]] du profil, dans l'ordre (classe `Extracteur`)
    4. disponibilité    commandable (fait foi) et recoupement « en stock »
    5. famille          chemin complet de la catégorie
    6. identifiant      hash des colonnes choisies par le profil

Sources d'attribut : simples (colonne, libelle, table, constante) et composites (dimensions,
classe_resistance, controle_libelle, essence). Aucune valeur de réglage n'est écrite ici.
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace

import pandas as pd
from loguru import logger

from sapeg_regen_stock.extraction import analyser_classe, Arbre, controler_libelle, hash_identifiant, norm, qualifier_essence, reparer_mojibake, unite_colonne, vers_mm
from sapeg_regen_stock.reglages import Profil, Reglages


# ──── detecteur ─────────────────────────────────────────────────────────────────────────────

def detecter_fichier_stock(
    repertoire: Path,
    pattern: str = "ALL_PRODUIT_*.csv",
) -> Path:
    """Détecte le fichier stock le plus récent dans le répertoire.

    Paramètres :
        repertoire : répertoire où chercher (chemin absolu ou relatif)
        pattern    : glob de sélection du fichier (défaut : "ALL_PRODUIT_*.csv")

    Retourne :
        Chemin absolu du fichier le plus récent.

    Lève :
        FileNotFoundError : si aucun fichier correspondant au pattern n'est trouvé.
    """
    repertoire = Path(repertoire).resolve()
    fichiers = sorted(
        repertoire.glob(pattern),
        reverse=True,  # tri décroissant → plus récent en premier
    )

    if not fichiers:
        raise FileNotFoundError(
            f"Aucun fichier '{pattern}' trouvé dans : {repertoire}"
        )

    sélectionné = fichiers[0]
    logger.info(f"Fichier stock sélectionné : {sélectionné.name}")
    return sélectionné


# ──── extracteur ────────────────────────────────────────────────────────────────────────────

class Extracteur:
    """Calcule les attributs d'un produit selon les [[profil.attribut]] du profil, dans l'ordre.

    Sources simples (un attribut = un nom) : colonne, libelle, table, constante.
    Sources composites (une brique de logique, plusieurs champs de noms fixes) :
        dimensions         b_mm, h_mm, L_max_m          colonnes + unités, b = petite dimension
        classe_resistance  classe_resistance, classe_dans_libelle, classe_estimee, qualite
        controle_libelle   anomalie                     libellé / colonnes (après « dimensions »)
        essence            essence                      essences du questionnaire ou « Autre »

    `extraire` retourne les attributs du produit, ou None s'il est rejeté (rejet compté et tracé).
    """

    def __init__(self, ch) -> None:
        self.ch = ch
        self.specs = ch.profil.attributs
        self.motifs: dict[int, object] = {}
        self.classe: dict = {}
        self._sources = {
            "colonne": self._s_simple, "libelle": self._s_simple, "table": self._s_simple,
            "constante": self._s_simple, "dimensions": self._s_dimensions,
            "classe_resistance": self._s_classe, "controle_libelle": self._s_controle,
            "essence": self._s_essence,
        }
        for i, spec in enumerate(self.specs):
            src = spec["source"]
            if src == "colonne" and spec["colonne"] not in ch.df_colonnes:
                logger.error(f"Profil '{ch.profil.nom}' : colonne '{spec['colonne']}' absente du CSV.")
                sys.exit(2)
            if src == "libelle":
                self.motifs[i] = re.compile(spec["motif"], re.IGNORECASE)
            elif src == "table":
                self.motifs[i] = [(re.compile(m["motif"], re.IGNORECASE), m["valeur"]) for m in spec["motifs"]]
            elif src == "dimensions":
                c = ch.cols
                if c.longueur is None or c.largeur is None or c.hauteur is None:
                    logger.error("Source 'dimensions' : colonnes longueur/largeur/hauteur introuvables.")
                    sys.exit(2)
            elif src == "classe_resistance":
                self.classe = {
                    "inclure": spec.get("inclure_estimee", False),
                    "defaut": spec.get("classe_defaut", "C18"),
                    "par_essence": {
                        tuple(norm(x).strip() for x in (k.split("|") + [""])[:2]): v
                        for k, v in dict(spec.get("classes_essence_qualite", {})).items()
                    },
                    "par_categorie": {
                        k.strip().upper(): v for k, v in dict(spec.get("classes_par_categorie", {})).items()
                    },
                    "alias": dict(spec.get("alias", {})),
                }

    def extraire(self, ligne: dict, ctx) -> dict | None:
        attributs: dict = {}
        for i, spec in enumerate(self.specs):
            produits = self._sources[spec["source"]](i, spec, ligne, ctx, attributs)
            if produits is None:
                return None
            attributs.update(produits)
        return attributs

    # ── sources composites ──────────────────────────────────────────────────────────────────────
    def _s_dimensions(self, i, spec, ligne, ctx, attrs):
        """(b_mm, h_mm, L_max_m) ou None si rejeté."""
        un, c = self.ch.cfg.unites, self.ch.cols

        def en_mm(col: str) -> float:
            return vers_mm(float(ligne[col]), unite_colonne(ligne, col, self.ch.df_colonnes, un), un)

        try:
            L_m = en_mm(c.longueur) / 1000.0
            b_mm = en_mm(c.largeur)
            h_mm = en_mm(c.hauteur)
        except (ValueError, TypeError):
            self.ch.rejeter("dimensions_non_numeriques", niveau="warning")
            return None
        if b_mm > h_mm and h_mm > 0:  # b = petite dimension
            b_mm, h_mm = h_mm, b_mm
        if b_mm <= 0 or h_mm <= 0 or L_m <= 0:
            # Longueur 0 = article « mère » à longueur variable (déclinaisons « code/400 »)
            self.ch.rejeter("dimensions_nulles", f"(b={b_mm}, h={h_mm}, L={L_m})")
            return None
        return {"b_mm": b_mm, "h_mm": h_mm, "L_max_m": L_m}

    def _classe_lue(self, texte: str):
        return analyser_classe(texte, self.ch.r.rx, self.classe["alias"])

    def _s_classe(self, i, spec, ligne, ctx, attrs):
        """classe, classe_dans_libelle, classe_estimee, qualite ou None si rejeté."""
        texte, k = ctx.texte, self.classe
        classe, jeton = self._classe_lue(texte)
        if jeton:
            # Un jeton qui ressemble à une classe sans en être une ne doit JAMAIS être remplacé par
            # une classe estimée : rejet explicite (alias dans le TOML si le jeton est légitime).
            self.ch.rejeter("classe_illisible", f"jeton '{jeton}' dans '{texte[:60]}'", niveau="warning")
            return None
        sortie = {"classe_resistance": classe, "classe_dans_libelle": True, "classe_estimee": False, "qualite": ""}
        if classe:
            return sortie
        if self.ch.cols.classe:
            classe, _ = self._classe_lue(texte_cellule(ligne[self.ch.cols.classe]))
            if classe:
                return {**sortie, "classe_resistance": classe, "classe_dans_libelle": False}

        # Estimation : essence+qualité > catégorie (branche) > classe par défaut
        essence_n = norm(self._essence(texte))
        m_q = self.ch.r.rx.qualite.search(texte)
        qualite = m_q.group(1).upper() if m_q else ""
        estimee = k["par_essence"].get((essence_n, norm(qualite))) or k["par_essence"].get((essence_n, ""))
        if not estimee:
            for code in ctx.codes:
                estimee = next((k["par_categorie"][a] for a in self.ch.arbre.ancetres(code) if a in k["par_categorie"]), None)
                if estimee:
                    break
        estimee = estimee or (k["defaut"] if self.ch.restreint else "")
        if estimee and k["inclure"]:
            return {"classe_resistance": estimee, "classe_dans_libelle": False, "classe_estimee": True, "qualite": qualite}
        self.ch.rejeter("classe_absente_estimable" if estimee else "classe_non_detectee", f"'{texte[:60]}'")
        return None

    def _s_controle(self, i, spec, ligne, ctx, attrs):
        """anomalie : écart libellé / colonnes (rejet ou conservation selon `mode`)."""
        anomalie = controler_libelle(
            ctx.texte, attrs["b_mm"], attrs["h_mm"], attrs["L_max_m"], self.ch.r.rx, self.ch.cfg.extraction
        )
        if anomalie:
            if spec.get("mode", "exclure") == "exclure":
                self.ch.rejeter("dimensions_incoherentes_libelle", anomalie, niveau="warning")
                return None
            logger.warning(f"[{ctx.id_produit}] anomalie conservée : {anomalie}")
            self.ch.bilan["anomalie_conservee"] += 1
        return {"anomalie": anomalie}

    def _essence(self, texte: str) -> str:
        ess = self.ch.cfg.essences
        return qualifier_essence(texte, self.ch.r.motifs_essence, ess.couvertes, ess.autre)

    def _s_essence(self, i, spec, ligne, ctx, attrs):
        essence = self._essence(ctx.texte)
        autre = self.ch.cfg.essences.autre
        if essence == autre:
            # Libellé muet : l'essence se lit dans le nom de la catégorie (ex. « Épicéa non Sec »).
            for code in ctx.codes:
                for libelle_cat in self.ch.arbre.libelles(code):
                    essence = self._essence(libelle_cat)
                    if essence != autre:
                        self.ch.bilan["essence_depuis_categorie"] += 1
                        break
                if essence != autre:
                    break
        if essence == autre:
            self.ch.bilan["essence_autre"] += 1
        return {"essence": essence}

    # ── sources simples ─────────────────────────────────────────────────────────────────────────
    @staticmethod
    def _convertir(brut, type_: str):
        """Convertit vers le type demandé ; None si impossible ou vide."""
        if brut is None or (isinstance(brut, float) and brut != brut):  # None ou NaN (cellule vide)
            return None
        if isinstance(brut, str):
            brut = brut.strip()
            if brut == "" or brut.lower() == "nan":
                return None
        if type_ == "texte":
            return str(brut)
        try:
            nombre = float(str(brut).replace(",", "."))
        except ValueError:
            return None
        return int(nombre) if type_ == "entier" else nombre

    def _brut(self, i: int, spec: dict, ligne: dict, ctx):
        src = spec["source"]
        if src == "constante":
            return spec["valeur"]
        if src == "colonne":
            valeur = ligne.get(spec["colonne"])
            cible = spec.get("unite_cible")
            if cible and spec.get("type") in ("nombre", "entier"):
                un = self.ch.cfg.unites
                v = self._convertir(valeur, "nombre")
                if v is None:
                    return None
                u = unite_colonne(ligne, spec["colonne"], self.ch.df_colonnes, un)
                return vers_mm(v, u, un) / un.facteurs_mm[cible]
            return valeur
        if src == "libelle":
            m = self.motifs[i].search(ctx.texte)
            return None if not m else (m.group(1) if m.groups() else m.group(0))
        for motif, valeur in self.motifs[i]:  # table
            if motif.search(ctx.texte):
                return valeur
        return None

    def _s_simple(self, i, spec, ligne, ctx, attrs):
        type_ = spec.get("type", "texte")
        valeur = self._convertir(self._brut(i, spec, ligne, ctx), type_)
        if valeur is None and spec.get("defaut") not in (None, ""):
            valeur = self._convertir(spec["defaut"], type_)
        if valeur is None:
            if spec.get("requis"):
                self.ch.rejeter("attribut_manquant", spec["nom"])
                return None
            return {spec["nom"]: None}
        acceptees = spec.get("valeurs_acceptees") or []
        if acceptees and str(valeur) not in acceptees:
            self.ch.rejeter("attribut_invalide", f"{spec['nom']}='{valeur}'")
            return None
        return {spec["nom"]: valeur}


def texte_cellule(valeur) -> str:
    """Texte d'une cellule du CSV ; vide si la cellule est vide (NaN pandas), jamais « nan »."""
    if valeur is None or (isinstance(valeur, float) and valeur != valeur):
        return ""
    return str(valeur).strip()


def nouveau_contexte(**kw) -> SimpleNamespace:
    return SimpleNamespace(**kw)


# ──── chargeur ──────────────────────────────────────────────────────────────────────────────

# Colonnes facultatives : absentes du CSV, elles sont simplement ignorées.
_FACULTATIVES = ("categories", "unite_vente", "statut", "stocke")
# Colonnes dont l'absence (si elles sont mappées explicitement) arrête l'exécution.
_PRINCIPALES = (
    "code_article", "designation", "famille", "disponibilite",
    "longueur", "largeur", "hauteur", "classe", "fournisseur",
)


@dataclass
class Colonnes:
    """Nom des colonnes du CSV pour chaque champ interne (None = absente)."""

    code_article: str | None = None
    designation: str | None = None
    famille: str | None = None
    disponibilite: str | None = None
    longueur: str | None = None
    largeur: str | None = None
    hauteur: str | None = None
    classe: str | None = None
    fournisseur: str | None = None
    categories: str | None = None
    unite_vente: str | None = None
    statut: str | None = None
    stocke: str | None = None


def lire_stock(chemin: Path, reglages: Reglages) -> tuple[pd.DataFrame, Colonnes, Counter]:
    """Lit le CSV et résout ses colonnes. Retourne (df, colonnes, bilan de lecture).

    Lève SystemExit(2) : CSV illisible, colonne mappée absente ou colonne code article introuvable.
    """
    cfg = reglages.cfg
    bilan: Counter = Counter()
    try:
        df = pd.read_csv(
            chemin,
            encoding=cfg.ingestion.encodage,
            sep=cfg.ingestion.separateur,
            dtype=str,
            on_bad_lines=lambda ligne: bilan.update(["lignes_mal_formees"]) or None,
            engine="python",
        )
    except Exception as e:
        logger.error(f"Impossible de lire le fichier stock : {chemin} — {e}")
        sys.exit(2)
    bilan["lignes_lues"] = len(df)
    if bilan.get("lignes_mal_formees"):
        logger.warning(f"{bilan['lignes_mal_formees']} ligne(s) mal formée(s) du CSV ignorées")

    mappage = cfg.mappage_colonnes
    absentes = [
        f"{k} → '{mappage[k]}'" for k in _PRINCIPALES if mappage.get(k) and mappage[k] not in df.columns
    ]
    if absentes:
        logger.error(f"Colonnes mappées absentes de {chemin.name} : {absentes}")
        sys.exit(2)
    cols = Colonnes()
    for cle in _PRINCIPALES:
        trouvee = mappage.get(cle) or next((c for c in cfg.alias_colonnes[cle] if c in df.columns), None)
        setattr(cols, cle, trouvee)
    for cle in _FACULTATIVES:
        nom = mappage.get(cle)
        setattr(cols, cle, nom if nom and nom in df.columns else None)
    if not cols.code_article:
        logger.error("Colonne code article introuvable dans le stock.")
        sys.exit(2)
    return df, cols, bilan


class _Chargeur:
    """Traite les lignes du CSV pour UN profil ; accumule bilan, rejets et catégories candidates."""

    def __init__(self, reglages: Reglages, profil: Profil, df: pd.DataFrame, cols: Colonnes,
                 bilan: Counter, rejets: list[dict], candidats: dict[str, dict]):
        self.r = reglages
        self.cfg = reglages.cfg
        self.profil = profil
        self.df_colonnes = df.columns
        self.cols = cols
        self.bilan, self.rejets, self.candidats = bilan, rejets, candidats
        self.arbre = Arbre.charger(self.cfg.ingestion.fichier_categories)
        p, ctl = profil.cfg, profil.controles

        self.cats_ok = {c.strip().upper() for c in p["categories"]}
        self.branches_in = {c.strip().upper() for c in p["branches_incluses"]}
        self.branches_ex = {c.strip().upper() for c in p["branches_exclues"]}
        self.restreint = bool(self.cats_ok or self.branches_in)
        if self.restreint and not cols.categories:
            logger.error("Périmètre par catégories défini mais colonne des catégories absente du CSV.")
            sys.exit(2)
        self.unites_ok = {u.strip().lower() for u in p["unites_vente_acceptees"]}
        self.types_ex = {norm(t).strip() for t in p["types_produit_exclus"]}
        self.mots_ex = [norm(m) for m in p["mots_exclus_libelle"]]
        self.motifs_structure = [m for m in ctl["mots_structure"] if m]
        self.ignorees = {x.strip().upper() for x in ctl["branches_candidates_ignorees"]}
        self.types_vus: Counter = Counter()
        self.vus: set[str] = set()
        self.ctx = None
        self.extracteur = Extracteur(self)

    # ── utilitaires ─────────────────────────────────────────────────────────────────────────────
    def rejeter(self, cause: str, detail: str = "", niveau: str = "debug") -> None:
        """Compte et trace le rejet du produit en cours de traitement."""
        self.bilan[cause] += 1
        self.rejets.append(
            {
                "id_produit": self.ctx.id_produit,
                "ligne_csv": self.ctx.ligne_csv,
                "cause": cause,
                "detail": detail,
                "libelle": self.ctx.libelle,
            }
        )
        getattr(logger, niveau)(f"[{self.ctx.id_produit}] {cause} {detail}".strip())

    def _ressemble_structure(self, libelle: str) -> bool:
        """Libellé qui a l'allure du bois de structure : section + (classe ou mot-clé)."""
        if not self.r.rx.dimensions.search(libelle):
            return False
        classe, jeton = analyser_classe(libelle, self.r.rx)
        if classe or jeton:
            return True
        ln = norm(libelle)
        return any(m in ln for m in self.motifs_structure)

    # ── 1. périmètre ────────────────────────────────────────────────────────────────────────────
    def _perimetre(self, ligne: dict, ctx) -> bool:
        """True si le produit est dans le périmètre ; sinon compte le rejet et retourne False."""
        if self.restreint:
            dans = any(
                k in self.cats_ok or (set(self.arbre.ancetres(k)) & self.branches_in) for k in ctx.codes
            )
            if not dans:
                self.bilan["hors_categorie_structure"] += 1
                reelles = [k for k in ctx.codes if k in self.arbre]
                if (
                    self.profil.candidats_possibles
                    and reelles
                    and not any(set(self.arbre.ancetres(k)) & self.ignorees for k in reelles)
                    and self._ressemble_structure(ctx.libelle)
                ):
                    ref = self.candidats.setdefault(reelles[0], {"n": 0, "exemple": ctx.libelle[:90]})
                    ref["n"] += 1
                return False
            self.bilan["dans_perimetre"] += 1
            if any(set(self.arbre.ancetres(k)) & self.branches_ex for k in ctx.codes):
                self.rejeter("branche_exclue", ",".join(ctx.codes))
                return False
        else:
            self.bilan["dans_perimetre"] += 1

        if self.unites_ok and self.cols.unite_vente:
            unite = texte_cellule(ligne.get(self.cols.unite_vente)).lower()
            if unite not in self.unites_ok:
                self.rejeter("unite_vente_non_acceptee", f"unité '{unite}'")
                return False

        lib_n = norm(ctx.libelle)
        premier_mot = (lib_n.split() or [""])[0].strip(".,;:")
        self.types_vus[premier_mot] += 1
        if premier_mot in self.types_ex or any(m in lib_n for m in self.mots_ex):
            self.rejeter("type_produit_exclu", f"type '{premier_mot}'")
            return False
        return True

    # ── ligne complète ──────────────────────────────────────────────────────────────────────────
    def traiter(self, idx: int, ligne: dict) -> dict | None:
        c, cfg = self.cols, self.cfg
        id_produit = texte_cellule(ligne.get(c.code_article)) or f"LIGNE_{idx}"
        libelle = reparer_mojibake(texte_cellule(ligne[c.designation])) if c.designation else ""
        categories = texte_cellule(ligne.get(c.categories)) if c.categories else ""
        ctx = nouveau_contexte(
            id_produit=id_produit,
            ligne_csv=int(idx) + 2,  # +2 : 1 pour l'en-tête, 1 pour base-1
            libelle=libelle,
            # texte analysé par les extracteurs : le libellé, ou à défaut le code article
            texte=libelle if c.designation else texte_cellule(ligne.get(c.code_article)),
            categories=categories,
            codes=[k.strip().upper() for k in categories.split("@") if k.strip()],
        )
        self.ctx = ctx

        if not self._perimetre(ligne, ctx):
            return None
        if id_produit in self.vus:
            self.rejeter("id_produit_en_double", niveau="warning")
            return None

        attributs = self.extracteur.extraire(ligne, ctx)
        if attributs is None:
            return None
        # Marqué « vu » seulement une fois retenu : une ligne rejetée plus haut ne fait pas
        # disparaître un doublon valide du même article.
        self.vus.add(id_produit)

        dispo = cfg.disponibilite
        disponible = texte_cellule(ligne.get(c.disponibilite)).lower() in dispo.valeurs_vraies
        stocke = None
        if c.stocke:
            stocke = texte_cellule(ligne.get(c.stocke)).lower().startswith(dispo.prefixe_stocke)
            if disponible != stocke:
                self.bilan["commandable_different_de_stocke"] += 1

        premier = next((k.strip() for k in categories.split("@") if k.strip() in self.arbre), "")
        if premier:
            famille = self.arbre.chemin(premier)
        elif c.famille and c.famille != c.categories:
            famille = reparer_mojibake(texte_cellule(ligne[c.famille]))
        else:
            famille = categories or "INCONNU"

        produit = {
            "id_produit": id_produit,
            "libelle": ctx.texte,
            "famille": famille,
            "categories": categories,
            "fournisseur": reparer_mojibake(texte_cellule(ligne[c.fournisseur])) if c.fournisseur else "",
            "disponible": disponible,
            "stocke": stocke,
            "produit_statut": texte_cellule(ligne.get(c.statut)) if c.statut else "",
            "ligne_csv_source": ctx.ligne_csv,
            **attributs,
        }
        if self.profil.identifiant:
            produit["id_config_materiau"] = hash_identifiant(
                [produit[k] for k in self.profil.identifiant], cfg.id_materiau
            )
        return produit


def charger_profil(
    df: pd.DataFrame,
    cols: Colonnes,
    reglages: Reglages,
    profil: Profil,
    bilan: Counter,
    rejets: list[dict],
    candidats: dict[str, dict],
) -> list[dict]:
    """Produits valides du périmètre d'un profil (bilan, rejets et candidats sont remplis)."""
    chargeur = _Chargeur(reglages, profil, df, cols, bilan, rejets, candidats)
    produits = [
        p for idx, ligne in enumerate(df.to_dict("records")) if (p := chargeur.traiter(idx, ligne))
    ]
    logger.info(
        f"[{profil.nom}] types de produit (1er mot du libellé) dans le périmètre : "
        f"{dict(chargeur.types_vus.most_common())}"
    )
    bilan["produits_charges"] = len(produits)
    logger.info(f"[{profil.nom}] {len(produits)} produits chargés — bilan : {dict(bilan)}")
    return produits
