"""Briques d'extraction réutilisables : arbre des catégories, texte, unités, classe, essence.

    Arbre            arborescence des catégories SAPEG (donnees/categories_sapeg.csv)
    norm, reparer_mojibake, unite_colonne, vers_mm, controler_libelle
    analyser_classe, qualifier_essence, hash_identifiant

Aucune valeur de réglage n'est écrite ici : unités, expressions régulières, tolérances, essences et
formats viennent du TOML ([unites], [extraction], [classes], [essences], [id_materiau]).
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path
from typing import Any

import pandas as pd
from loguru import logger


# ──── categories ────────────────────────────────────────────────────────────────────────────

CATEGORIES_PAR_DEFAUT = Path(__file__).parent / "donnees" / "categories_sapeg.csv"


class Arbre:
    """Arbre des catégories : code → (parent, libellé)."""

    def __init__(self, noeuds: dict[str, tuple[str, str]] | None = None) -> None:
        self._noeuds = noeuds or {}

    @classmethod
    def charger(cls, chemin: str | Path = "") -> "Arbre":
        """Charge la table (celle de l'application si chemin vide). Vide si fichier absent."""
        p = Path(chemin) if chemin else CATEGORIES_PAR_DEFAUT
        if not p.exists():
            logger.warning(f"Table des catégories introuvable : {p} — famille = codes bruts")
            return cls()
        df = pd.read_csv(p, sep=";", encoding="utf-8", dtype=str, keep_default_na=False)
        return cls({r["Code"]: (r["Parent"], r["Libelle"]) for _, r in df.iterrows()})

    def __bool__(self) -> bool:
        return bool(self._noeuds)

    def __contains__(self, code: str) -> bool:
        return code in self._noeuds

    def ancetres(self, code: str) -> list[str]:
        """[code, parent, grand-parent…] jusqu'à la racine (protégé contre les boucles)."""
        chaine: list[str] = []
        vus: set[str] = set()
        while code and code not in vus:
            vus.add(code)
            chaine.append(code)
            code = self._noeuds.get(code, ("", ""))[0]
        return chaine

    def libelles(self, code: str) -> list[str]:
        """Libellés de la catégorie puis de ses ancêtres (du plus précis au plus général)."""
        return [self._noeuds[c][1] for c in self.ancetres(code) if c in self._noeuds]

    def chemin(self, code: str) -> str:
        """« Bois > Charpente et panneaux de structure > … » ; chaîne vide si code inconnu."""
        return " > ".join(
            reversed([self._noeuds[c][1] for c in self.ancetres(code) if c in self._noeuds])
        )

    @staticmethod
    def fichier(chemin: str | Path = "") -> Path:
        return Path(chemin) if chemin else CATEGORIES_PAR_DEFAUT


# ──── extraction ────────────────────────────────────────────────────────────────────────────

def norm(texte: str) -> str:
    """Minuscules sans accents (comparaisons de mots-clés et clés essence|qualité)."""
    return "".join(
        c for c in unicodedata.normalize("NFD", str(texte).lower()) if unicodedata.category(c) != "Mn"
    )


def reparer_mojibake(texte: str) -> str:
    """Répare le double-encodage latin-1/UTF-8 (« Ã© » → « é ») ; texte inchangé sinon."""
    try:
        return texte.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return texte


def unite_colonne(ligne: dict[str, Any], colonne: str, colonnes, unites) -> str:
    """Unité d'une colonne : colonne « X_unite » si présente, sinon préfixe reconnu, sinon défaut."""
    col_unite = f"{colonne}{unites.suffixe_colonne}"
    if col_unite in colonnes:
        return str(ligne.get(col_unite, unites.defaut)).strip().lower()
    for prefixe, unite in unites.defaut_par_prefixe.items():
        if colonne.startswith(prefixe):
            return unite
    return unites.defaut


def vers_mm(valeur: float, unite: str, unites) -> float:
    """Convertit en mm ; unité inconnue = unité par défaut."""
    facteurs = unites.facteurs_mm
    return valeur * facteurs.get(unite, facteurs[unites.defaut])


def controler_libelle(libelle: str, b_mm: float, h_mm: float, L_m: float, rx, ext) -> str:
    """Compare section et longueur des colonnes à celles écrites dans le libellé.

    Retourne "" si cohérent (ou si le libellé n'a rien à comparer), sinon la description de
    l'écart. Un libellé avec plusieurs longueurs n'est pas comparé sur la longueur.
    """
    ecarts = []
    m = rx.dimensions.search(libelle)
    if m:
        a, b = sorted(float(v.replace(",", ".")) for v in m.groups())
        if abs(a - b_mm) > ext.tolerance_section_mm or abs(b - h_mm) > ext.tolerance_section_mm:
            ecarts.append(f"section libellé {a:g}x{b:g} / colonnes {b_mm:g}x{h_mm:g}")
    longueurs = rx.longueur.findall(libelle)
    if len(longueurs) == 1:
        lib_L = float(longueurs[0].replace(",", "."))
        if abs(lib_L - L_m) > ext.tolerance_longueur_m:
            ecarts.append(f"longueur libellé {lib_L:g} m / colonne {L_m:g} m")
    return " ; ".join(ecarts)


# ──── derivateur ────────────────────────────────────────────────────────────────────────────

def normaliser_classe(classe: str) -> str:
    """Majuscules ; suffixe h/c des classes GL/GT en minuscule (convention EN 14080)."""
    classe = classe.upper()
    if classe.startswith(("GL", "GT")) and classe[-1] in "HC":
        classe = classe[:-1] + classe[-1].lower()
    return classe


def analyser_classe(texte: str, rx, alias: dict[str, str] | None = None) -> tuple[str | None, str]:
    """Lit une classe de résistance dans un texte.

    Retourne (classe, jeton_illisible) :
      - (classe, "")   : classe reconnue ;
      - (None, "")     : aucun jeton de classe dans le texte ;
      - (None, jeton)  : un jeton ressemble à une classe mais n'est pas valide
                         (ex. « GL24 » sans h/c, « C14 », « C24M ») → à traiter, pas à deviner.

    rx    : expressions compilées (jeton_classe, classes_lisibles).
    alias : table {jeton: classe} du TOML, ex. {"GL24": "GL24h"}.
    """
    alias = {k.upper().replace(" ", ""): v for k, v in (alias or {}).items()}
    for m in rx.jeton_classe.finditer(str(texte)):
        cle = f"{m.group(1)}{m.group(2)}{m.group(3)}".upper()
        if rx.classes_lisibles.fullmatch(cle):
            return normaliser_classe(cle), ""
        if cle in alias:
            return alias[cle], ""
        return None, m.group(0).strip()
    return None, ""


def qualifier_essence(
    libelle: str,
    motifs: list[tuple[re.Pattern, str]],
    couvertes: list[str],
    autre: str,
) -> str:
    """Essence d'un libellé : premier motif qui correspond, puis contrôle « couverte ».

    Toujours une valeur non vide : une essence de `couvertes` (si la liste est vide, toute essence
    reconnue) ou `autre`.
    """
    for motif, nom in motifs:
        if motif.search(libelle):
            return nom if (not couvertes or nom in couvertes) else autre
    return autre


def hash_identifiant(valeurs: list, idm) -> str:
    """Identifiant d'article : hash SHA-256 des valeurs (nombres arrondis à 3 décimales, textes en
    majuscules, séparés par « | »), tronqué à `idm.longueur_hex` caractères, préfixé."""
    morceaux = [str(round(v, 3)) if isinstance(v, float) else str(v).upper() for v in valeurs]
    digest = hashlib.sha256("|".join(morceaux).encode("utf-8")).hexdigest()
    return f"{idm.prefixe}{digest[: idm.longueur_hex]}"
