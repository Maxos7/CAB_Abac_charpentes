"""Réglages : profils d'article, chargement et validation STRICTE des TOML.

Ordre de lecture :
    1. donnees/reglages_defaut.toml (livré avec l'application) : valeurs par défaut ET liste des
       réglages autorisés ;
    2. configs_regen.toml : ne contient que ce qui diffère des défauts + les [[profil]] ;
    3. configs_filtre_regen.toml : filtres de sortie.

Toute clé inconnue, valeur de mauvais type, expression régulière invalide, classe inexistante, code
de catégorie absent de la table, cause inconnue, colonne de sortie inexistante ou champ de filtre
inexistant est signalé (toutes les erreurs d'un coup) et arrête l'exécution (code de sortie 1).

Un PROFIL = une famille d'articles (bois de structure, quincaillerie…) : périmètre + attributs +
sortie. Un produit du stock est un simple dict « champ -> valeur » : champs communs à tout article
et attributs déclarés par les [[profil.attribut]] du profil.
"""

from __future__ import annotations

import dataclasses
import hashlib
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sapeg_regen_stock.extraction import Arbre, norm
from sapeg_regen_stock.filtres import ConfigFiltre


# ──── profils ───────────────────────────────────────────────────────────────────────────────

# Champs communs à tout article.
COLONNES_COMMUNES = [
    "id_produit", "libelle", "famille", "categories", "fournisseur",
    "disponible", "stocke", "produit_statut", "ligne_csv_source",
]
# Sources simples d'un attribut : un attribut = un nom + d'où vient sa valeur.
SOURCES_SIMPLES = ("colonne", "libelle", "table", "constante")
# Sources composites : une brique de logique qui produit PLUSIEURS champs de noms fixes.
SOURCES_COMPOSITES = {
    "dimensions": ["b_mm", "h_mm", "L_max_m"],
    "classe_resistance": ["classe_resistance", "classe_dans_libelle", "classe_estimee", "qualite"],
    "controle_libelle": ["anomalie"],
    "essence": ["essence"],
}
# Colonnes calculées à l'écriture.
CHAMPS_CALCULES = [
    "libelle_config_materiau", "statut_ingestion", "raison_exclusion",
    "config_hash", "statut_filtre", "regle_violee",
]
# Vocabulaire du moteur : causes de rejet (clés du bilan produites par le chargeur).
CAUSES_REJET: tuple[str, ...] = (
    "branche_exclue",
    "unite_vente_non_acceptee",
    "type_produit_exclu",
    "dimensions_non_numeriques",
    "dimensions_nulles",
    "id_produit_en_double",
    "classe_illisible",
    "classe_absente_estimable",
    "classe_non_detectee",
    "dimensions_incoherentes_libelle",
    "attribut_manquant",  # attribut requis absent
    "attribut_invalide",  # valeur hors valeurs_acceptees
)

# Exclusions décidées par la config (périmètre) : comptées et rapportées, mais pas dans le total
# de rejets surveillé par `rejet_total_max_pct` (seuls les produits « en défaut » y comptent).
EXCLUSIONS_CONFIG: tuple[str, ...] = ("branche_exclue", "unite_vente_non_acceptee", "type_produit_exclu")

# Compteurs d'alerte qui n'entraînent pas de rejet mais que le mode strict peut rendre bloquants.
CAUSES_ALERTE: tuple[str, ...] = ("essence_autre", "anomalie_conservee")

CAUSES_CONNUES: tuple[str, ...] = CAUSES_REJET + CAUSES_ALERTE




@dataclass
class Profil:
    """Profil validé et complété de ses valeurs par défaut."""

    nom: str
    sortie: Path
    cfg: dict          # réglages du profil (périmètre, identifiant, colonnes…) — accès par attribut
    attributs: list    # [[profil.attribut]] : sources des attributs
    controles: dict    # garde-fous : [controles] commun surchargé par [profil.controles]
    identifiant: list[str]
    colonnes: list[str]
    colonnes_filtre: list[str]
    champs: list[str]  # champs d'un enregistrement (pour valider les règles de filtre)

    @property
    def dossier(self) -> Path:
        return self.sortie.parent

    @property
    def candidats_possibles(self) -> bool:
        """La détection des catégories candidates repose sur la lecture d'une classe de résistance."""
        return any(a["source"] == "classe_resistance" for a in self.attributs)


def champs_attributs(attributs: list) -> list[str]:
    """Noms des champs que les attributs ajoutent à l'enregistrement."""
    champs: list[str] = []
    for a in attributs:
        champs += SOURCES_COMPOSITES[a["source"]] if a["source"] in SOURCES_COMPOSITES else [a["nom"]]
    return champs


def construire_profil(cfg_profil: dict, controles: dict) -> Profil:
    """Complète un profil validé : colonnes et champs par défaut."""
    attributs = list(cfg_profil.get("attribut", []))
    noms = champs_attributs(attributs)
    identifiant = list(cfg_profil["identifiant"])
    avec_id = ["id_config_materiau"] if identifiant else []
    champs = COLONNES_COMMUNES + noms + avec_id

    colonnes = list(cfg_profil["colonnes"]) or (
        ["id_produit", "libelle", "famille"] + noms + avec_id
        + ["disponible", "stocke", "categories", "fournisseur", "statut_ingestion",
           "ligne_csv_source", "config_hash"]
    )
    colonnes_filtre = list(cfg_profil["colonnes_filtre"]) or (
        ["id_produit", "libelle"] + noms + avec_id
        + ["disponible", "statut_filtre", "regle_violee", "config_hash"]
    )
    return Profil(
        nom=cfg_profil["nom"],
        sortie=Path(cfg_profil["sortie"]),
        cfg=cfg_profil,
        attributs=attributs,
        controles=controles,
        identifiant=identifiant,
        colonnes=colonnes,
        colonnes_filtre=colonnes_filtre,
        champs=champs,
    )


# ──── reglages ──────────────────────────────────────────────────────────────────────────────

REGLAGES_PAR_DEFAUT = Path(__file__).parent / "donnees" / "reglages_defaut.toml"

# Tables dont les clés sont libres (l'utilisateur en ajoute) : chemin pointé, indices de profil retirés.
_TABLES_LIBRES = {"unites.facteurs_mm", "unites.defaut_par_prefixe", "controles.rejet_max_pct"}
# Tables libres à l'intérieur d'un [[profil]].
_TABLES_LIBRES_PROFIL = {"controles"}
_TYPES_ATTRIBUT = ("texte", "nombre", "entier")


class ConfigError(Exception):
    """Configuration invalide : le message liste toutes les erreurs."""

    def __init__(self, erreurs: list[str]) -> None:
        self.erreurs = erreurs
        super().__init__("\n".join(f"  - {e}" for e in erreurs))


class Section(dict):
    """Dictionnaire à accès par attribut (cfg.extraction.regex_dimensions)."""

    def __getattr__(self, nom: str) -> Any:
        try:
            return self[nom]
        except KeyError as e:
            raise AttributeError(nom) from e


def _en_section(valeur: Any) -> Any:
    if isinstance(valeur, dict):
        return Section({k: _en_section(v) for k, v in valeur.items()})
    return valeur


@dataclasses.dataclass
class Reglages:
    """Réglages validés. Les sections du TOML sont accessibles par attribut (r.cfg.<section>)."""

    cfg: Section
    profils: list[Profil]
    filtres: list[ConfigFiltre]
    empreinte: str
    rx: Section  # expressions régulières compilées
    motifs_essence: list[tuple[re.Pattern, str]]


def _fusion(defaut: dict, utilisateur: dict) -> dict:
    res = dict(defaut)
    for k, v in utilisateur.items():
        if isinstance(v, dict) and isinstance(res.get(k), dict):
            res[k] = _fusion(res[k], v)
        else:
            res[k] = v
    return res


def _lire(chemin: Path, nom: str) -> dict:
    try:
        with open(chemin, "rb") as f:
            return tomllib.load(f)
    except tomllib.TOMLDecodeError as e:
        raise ConfigError([f"{nom} : TOML mal formé — {e}"]) from e


def _libre(chemin: str) -> bool:
    m = re.match(r"^profil\[\d+\]\.(.+)$", chemin)
    return (m.group(1) in _TABLES_LIBRES_PROFIL) if m else chemin in _TABLES_LIBRES


def _verifier_cles(defaut: dict, utilisateur: dict, chemin: str, err: list[str], extra: set[str] = frozenset()) -> None:
    """Clés connues et types compatibles, récursivement."""
    if _libre(chemin):
        return
    for k, v in utilisateur.items():
        ou = f"{chemin}.{k}" if chemin else k
        if k in extra:
            continue
        if k not in defaut:
            proches = [c for c in defaut if c[:4] == k[:4]]
            aide = f" (voulez-vous dire {proches} ?)" if proches else ""
            err.append(f"{'section' if isinstance(v, dict) else 'clé'} inconnue : '{ou}'{aide}")
            continue
        d = defaut[k]
        if isinstance(d, dict):
            if not isinstance(v, dict):
                err.append(f"{ou} : section (table) attendue")
            else:
                _verifier_cles(d, v, ou, err)
            continue
        if isinstance(d, bool):
            ok = isinstance(v, bool)
        elif isinstance(d, (int, float)):
            ok = isinstance(v, (int, float)) and not isinstance(v, bool)
        elif isinstance(d, str):
            ok = isinstance(v, str)
        elif isinstance(d, list):
            ok = isinstance(v, list) and (ou == "essences.motifs" or all(isinstance(x, str) for x in v))
        else:
            ok = True
        if not ok:
            attendu = {bool: "true ou false", str: "texte", list: "liste de textes"}.get(type(d), "nombre")
            err.append(f"{ou} : {attendu} attendu")


def _compiler(motif: str, nom: str, err: list[str]) -> re.Pattern | None:
    try:
        return re.compile(motif, re.IGNORECASE)
    except re.error as e:
        err.append(f"{nom} : expression régulière invalide — {e}")
        return None


def _valider_controles(ctl: dict, nom: str, err: list[str]) -> None:
    for cause in [*ctl["causes_bloquantes"], *ctl["rejet_max_pct"]]:
        if cause not in CAUSES_CONNUES:
            err.append(f"{nom} : cause inconnue '{cause}' (connues : {list(CAUSES_CONNUES)})")
    for cause, v in ctl["rejet_max_pct"].items():
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not 0 <= v <= 100:
            err.append(f"{nom}.rejet_max_pct.{cause} : nombre entre 0 et 100 attendu")
    if not 0 <= ctl["rejet_total_max_pct"] <= 100:
        err.append(f"{nom}.rejet_total_max_pct : nombre entre 0 et 100 attendu")
    for k in ("produits_charges_min", "filtre_retenus_min"):
        v = ctl[k]
        if isinstance(v, bool) or not isinstance(v, int) or v < 0:
            err.append(f"{nom}.{k} : entier positif attendu")


def _valider_commun(cfg: Section, err: list[str]) -> tuple[Section, list]:
    """Cohérence des sections communes ; retourne (regex compilées, motifs d'essence compilés)."""
    rx = Section()
    for cle in ("dimensions", "longueur", "qualite", "jeton_classe"):
        rx[cle] = _compiler(cfg.extraction[f"regex_{cle}"], f"extraction.regex_{cle}", err)
    rx["classes_lisibles"] = _compiler(cfg.classes.lisibles, "classes.lisibles", err)
    rx["classes_valides"] = _compiler(cfg.classes.valides, "classes.valides", err)

    motifs: list[tuple[re.Pattern, str]] = []
    for i, m in enumerate(cfg.essences.motifs, start=1):
        if not isinstance(m, dict) or set(m) != {"motif", "nom"} or not all(isinstance(x, str) for x in m.values()):
            err.append(f'essences.motifs #{i} : table {{ motif = "…", nom = "…" }} attendue')
            continue
        p = _compiler(m["motif"], f"essences.motifs #{i}", err)
        if p:
            motifs.append((p, m["nom"]))
    noms = {nom for _, nom in motifs}
    for e in cfg.essences.couvertes:
        if e not in noms:
            err.append(f"essences.couvertes : '{e}' n'est produite par aucun motif de essences.motifs")

    un = cfg.unites
    for u, f in un.facteurs_mm.items():
        if isinstance(f, bool) or not isinstance(f, (int, float)) or f <= 0:
            err.append(f"unites.facteurs_mm.{u} : nombre positif attendu")
    if un.defaut not in un.facteurs_mm:
        err.append(f"unites.defaut : unité '{un.defaut}' absente de unites.facteurs_mm")
    for pref, u in un.defaut_par_prefixe.items():
        if u not in un.facteurs_mm:
            err.append(f"unites.defaut_par_prefixe.{pref} : unité '{u}' absente de unites.facteurs_mm")

    if not 1 <= cfg.id_materiau.longueur_hex <= 64:
        err.append("id_materiau.longueur_hex : entier entre 1 et 64 attendu")
    for k, v in cfg.mappage_colonnes.items():
        if not isinstance(v, str):
            err.append(f"mappage_colonnes.{k} : texte attendu")

    srt = cfg.sortie
    try:
        srt.format_libelle_config.format(b=1.0, h=1.0, classe="C24", L=1.0)
    except (KeyError, IndexError, ValueError) as e:
        err.append(f"sortie.format_libelle_config : champs b, h, classe, L uniquement ({e})")

    _valider_controles(cfg.controles, "controles", err)
    cfg.controles["mots_structure"] = [norm(m) for m in cfg.controles.mots_structure]
    return rx, motifs


def _codes_existent(arbre: Arbre, nom: str, codes, err: list[str]) -> None:
    if not arbre:
        if codes:
            err.append(f"{nom} : table des catégories introuvable")
        return
    err += [f"{nom} : code '{c}' absent de la table des catégories" for c in codes if c.strip() not in arbre]


_CLES_SIMPLES = {"source", "nom", "type", "requis", "defaut", "valeurs_acceptees"}
_CLES_PAR_SOURCE = {
    "colonne": {"colonne", "unite_cible"},
    "libelle": {"motif"},
    "table": {"motifs"},
    "constante": {"valeur"},
    "dimensions": set(),
    "classe_resistance": {"inclure_estimee", "classe_defaut", "classes_par_categorie",
                          "classes_essence_qualite", "alias"},
    "controle_libelle": {"mode"},
    "essence": set(),
}
_OBLIGATOIRE = {"colonne": "colonne", "libelle": "motif", "table": "motifs", "constante": "valeur"}


def _valider_attribut(a: Any, ou: str, vus: dict, ctx: dict, err: list[str]) -> None:
    """Valide un [[profil.attribut]]. vus : champs déjà produits ; ctx : rx, cfg, arbre."""
    if not isinstance(a, dict):
        err.append(f"{ou} : table attendue")
        return
    src = a.get("source")
    toutes = list(SOURCES_SIMPLES) + list(SOURCES_COMPOSITES)
    if src not in toutes:
        err.append(f"{ou} : source '{src}' inconnue (attendues : {toutes})")
        return
    composite = src in SOURCES_COMPOSITES
    permises = _CLES_PAR_SOURCE[src] | {"source"} | (set() if composite else _CLES_SIMPLES)
    err += [f"{ou} : clé inconnue '{k}' pour la source '{src}'" for k in a if k not in permises]

    # champs produits : uniques dans le profil
    produits = SOURCES_COMPOSITES[src] if composite else [a.get("nom")]
    if not composite and (not isinstance(a.get("nom"), str) or not a.get("nom")):
        err.append(f"{ou} : 'nom' obligatoire")
        return
    for champ in produits:
        if champ in vus or champ in COLONNES_COMMUNES or champ == "id_config_materiau":
            err.append(f"{ou} : le champ '{champ}' est déjà produit ({vus.get(champ, 'champ commun')})")
        vus[champ] = ou

    if not composite:
        if a.get("type", "texte") not in _TYPES_ATTRIBUT:
            err.append(f"{ou} : type '{a.get('type')}' inconnu (attendus : {list(_TYPES_ATTRIBUT)})")
        if "requis" in a and not isinstance(a["requis"], bool):
            err.append(f"{ou} : requis = true ou false attendu")
        if "valeurs_acceptees" in a and not (
            isinstance(a["valeurs_acceptees"], list) and all(isinstance(x, str) for x in a["valeurs_acceptees"])
        ):
            err.append(f"{ou} : valeurs_acceptees = liste de textes attendue")
        if _OBLIGATOIRE[src] not in a:
            err.append(f"{ou} : source '{src}' exige '{_OBLIGATOIRE[src]}'")
        if src == "libelle" and isinstance(a.get("motif"), str):
            _compiler(a["motif"], f"{ou}.motif", err)
        if src == "table":
            for j, m in enumerate(a.get("motifs", []), start=1):
                if not isinstance(m, dict) or set(m) != {"motif", "valeur"}:
                    err.append(f'{ou}.motifs #{j} : table {{ motif = "…", valeur = "…" }} attendue')
                elif isinstance(m["motif"], str):
                    _compiler(m["motif"], f"{ou}.motifs #{j}", err)
        return

    # sources composites
    if src in ctx["composites_vus"]:
        err.append(f"{ou} : la source '{src}' ne peut apparaître qu'une fois par profil")
    ctx["composites_vus"].add(src)
    if src == "controle_libelle":
        if "dimensions" not in ctx["composites_vus"]:
            err.append(f"{ou} : 'controle_libelle' doit venir APRÈS un attribut de source 'dimensions'")
        if a.get("mode", "exclure") not in ("exclure", "avertir"):
            err.append(f"{ou} : mode 'exclure' ou 'avertir' attendu (reçu '{a.get('mode')}')")
    if src == "classe_resistance":
        rx, cfg, arbre = ctx["rx"], ctx["cfg"], ctx["arbre"]

        def classe_valide(v: Any, nom: str) -> None:
            if not isinstance(v, str) or not (rx["classes_valides"] and rx["classes_valides"].match(v)):
                err.append(f"{ou} {nom} : classe de résistance invalide '{v}' (ex. C24, D24, GL24h, GT24)")

        if "inclure_estimee" in a and not isinstance(a["inclure_estimee"], bool):
            err.append(f"{ou} : inclure_estimee = true ou false attendu")
        classe_valide(a.get("classe_defaut", "C18"), "classe_defaut")
        for cle in ("classes_par_categorie", "classes_essence_qualite", "alias"):
            if cle in a and not isinstance(a[cle], dict):
                err.append(f"{ou} : {cle} = table attendue")
        essences = {norm(m["nom"]) for m in cfg.essences.motifs if isinstance(m, dict) and "nom" in m}
        for k, v in dict(a.get("classes_par_categorie", {})).items():
            classe_valide(v, f"classes_par_categorie.{k}")
        _codes_existent(arbre, f"{ou} classes_par_categorie", list(dict(a.get("classes_par_categorie", {}))), err)
        for k, v in dict(a.get("classes_essence_qualite", {})).items():
            classe_valide(v, f"classes_essence_qualite.'{k}'")
            if norm(k.split("|")[0]).strip() not in essences:
                err.append(f"{ou} classes_essence_qualite.'{k}' : essence absente de essences.motifs")
        for k, v in dict(a.get("alias", {})).items():
            classe_valide(v, f"alias.'{k}'")


def _valider_profils(
    defaut: dict, brut: list, cfg: Section, rx: Section, arbre: Arbre, err: list[str]
) -> list[Profil]:
    if not isinstance(brut, list) or not brut:
        err.append("aucun profil défini : au moins un [[profil]] est requis dans configs_regen.toml")
        return []
    profils: list[Profil] = []
    noms, sorties = set(), set()
    for i, utilisateur in enumerate(brut, start=1):
        ou = f"profil[{i}]"
        n_err = len(err)
        _verifier_cles(defaut, utilisateur, ou, err, extra={"attribut"})
        if len(err) > n_err:
            continue
        p = _en_section(_fusion(defaut, {k: v for k, v in utilisateur.items() if k != "attribut"}))
        p["attribut"] = list(utilisateur.get("attribut", []))
        nom = p.nom or f"#{i}"
        ou = f"profil '{nom}'"

        if not p.nom:
            err.append(f"{ou} : 'nom' obligatoire")
        elif p.nom in noms:
            err.append(f"{ou} : nom déjà utilisé")
        noms.add(p.nom)
        if not p.sortie:
            err.append(f"{ou} : 'sortie' obligatoire (chemin du CSV enrichi)")
        elif p.sortie in sorties:
            err.append(f"{ou} : sortie '{p.sortie}' déjà utilisée par un autre profil")
        sorties.add(p.sortie)

        for cle in ("branches_incluses", "branches_exclues", "categories"):
            _codes_existent(arbre, f"{ou} {cle}", p[cle], err)

        ctl = _en_section(_fusion(cfg.controles, dict(p.controles)))
        err_ctl: list[str] = []
        _verifier_cles(cfg.controles, dict(p.controles), "controles", err_ctl)
        err += [f"{ou} : {e}" for e in err_ctl]
        _valider_controles(ctl, f"{ou}.controles", err)
        ctl["mots_structure"] = [norm(m) for m in ctl["mots_structure"]]
        _codes_existent(arbre, f"{ou} controles.branches_candidates_ignorees", ctl["branches_candidates_ignorees"], err)

        if not p["attribut"]:
            err.append(f"{ou} : au moins un [[profil.attribut]] est requis")
        vus: dict = {}
        ctx = {"rx": rx, "cfg": cfg, "arbre": arbre, "composites_vus": set()}
        for j, a in enumerate(p["attribut"], start=1):
            _valider_attribut(a, f"{ou} attribut {j}", vus, ctx, err)

        if len(err) > n_err:
            continue
        profil = construire_profil(p, ctl)
        champs_ok = set(profil.champs) | set(CHAMPS_CALCULES)
        for cle, cols in (("colonnes", profil.colonnes), ("colonnes_filtre", profil.colonnes_filtre)):
            err += [
                f"{ou} {cle} : colonne inconnue '{c}' (disponibles : {sorted(champs_ok)})"
                for c in cols
                if c not in champs_ok
            ]
        err += [
            f"{ou} identifiant : champ inconnu '{c}' (disponibles : {profil.champs})"
            for c in profil.identifiant
            if c not in profil.champs or c == "id_config_materiau"
        ]
        profils.append(profil)
    return profils


# ── Filtres de sortie ────────────────────────────────────────────────────────────────────────────
_REGLES = {
    "egal": ({"type", "champ", "valeur"}, {"champ", "valeur"}),
    "plage": ({"type", "champ", "min", "max"}, {"champ"}),
    "liste": ({"type", "champ", "valeurs"}, {"champ", "valeurs"}),
    "non_nul": ({"type", "champ"}, {"champ"}),
}


def _parser_filtres(donnees: dict, profils: list[Profil], err: list[str]) -> list[ConfigFiltre]:
    filtres: list[ConfigFiltre] = []
    par_nom = {p.nom: p for p in profils}
    for k in donnees:
        if k != "filtre":
            err.append(f"filtres : clé inconnue '{k}' (seul [[filtre]] est attendu)")
    for i, bloc in enumerate(donnees.get("filtre", []), start=1):
        nom = bloc.get("nom", f"#{i}")
        n_err = len(err)
        for k in bloc:
            if k not in {"nom", "sortie", "description", "profil", "regles"}:
                err.append(f"[[filtre]] '{nom}' : clé inconnue '{k}'")
        profil = par_nom.get(bloc.get("profil") or (profils[0].nom if profils else ""))
        if profil is None:
            err.append(f"[[filtre]] '{nom}' : profil '{bloc.get('profil')}' inconnu (profils : {sorted(par_nom)})")
            continue
        champs = set(profil.champs)
        for j, r in enumerate(bloc.get("regles", []), start=1):
            ou = f"[[filtre]] '{nom}' règle {j}"
            t = r.get("type")
            if t not in _REGLES:
                err.append(f"{ou} : type '{t}' inconnu (attendus : {sorted(_REGLES)})")
                continue
            permis, requis = _REGLES[t]
            err += [f"{ou} : clé inconnue '{k}'" for k in r if k not in permis]
            err += [f"{ou} : clé obligatoire manquante '{k}'" for k in requis if k not in r]
            if r.get("champ") not in champs:
                err.append(f"{ou} : champ '{r.get('champ')}' inexistant dans le profil '{profil.nom}' (champs : {sorted(champs)})")
            if t == "plage" and "min" not in r and "max" not in r:
                err.append(f"{ou} : une plage exige min et/ou max")
        if len(err) > n_err:
            continue
        try:
            filtres.append(ConfigFiltre(**{**bloc, "profil": profil.nom}))
        except Exception as e:  # erreurs pydantic
            err.append(f"[[filtre]] '{nom}' : {e}")
    return filtres


def charger_reglages(config: Path | None = None, filtres: Path | None = None) -> Reglages:
    """Charge et valide les réglages. Lève ConfigError (toutes les erreurs) si invalide."""
    err: list[str] = []
    empreinte = hashlib.sha256()

    defaut = _lire(REGLAGES_PAR_DEFAUT, REGLAGES_PAR_DEFAUT.name)
    empreinte.update(REGLAGES_PAR_DEFAUT.read_bytes())
    defaut_profil = defaut.pop("profil_defaut")

    utilisateur: dict = {}
    if config is not None and config.exists():
        empreinte.update(config.read_bytes())
        utilisateur = _lire(config, config.name)
    profils_bruts = utilisateur.pop("profil", [])
    if "profil_defaut" in utilisateur:
        err.append("section inconnue : 'profil_defaut' (réservée au fichier de défauts)")
        utilisateur.pop("profil_defaut")
    _verifier_cles(defaut, utilisateur, "", err)
    if err:  # inutile d'aller plus loin si la structure est fausse
        raise ConfigError(err)

    cfg = _en_section(_fusion(defaut, utilisateur))
    rx, motifs = _valider_commun(cfg, err)

    arbre = Arbre.charger(cfg.ingestion.fichier_categories)
    cat_fichier = Arbre.fichier(cfg.ingestion.fichier_categories)
    if cat_fichier.exists():
        empreinte.update(cat_fichier.read_bytes())
    profils = _valider_profils(defaut_profil, profils_bruts, cfg, rx, arbre, err)

    liste_filtres: list[ConfigFiltre] = []
    if filtres is not None and filtres.exists():
        empreinte.update(filtres.read_bytes())
        liste_filtres = _parser_filtres(_lire(filtres, filtres.name), profils, err)

    if err:
        raise ConfigError(err)
    return Reglages(
        cfg=cfg,
        profils=profils,
        filtres=liste_filtres,
        empreinte=empreinte.hexdigest()[:12],
        rx=rx,
        motifs_essence=motifs,
    )
