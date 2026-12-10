#!/usr/bin/env python3
"""luxscrape — collecte des catalogues produits des enseignes luxembourgeoises.

Quatre modes de collecte, choisis par la clé « mode » de la configuration :
  fiches (défaut) : on repère les fiches produit (rayons, sitemaps ou parcours
                    du site), puis on les lit une par une (Auchan) ;
  liste           : les produits se lisent directement sur les pages de rayon,
                    sans ouvrir les fiches (Aldi) ;
  api             : le catalogue se lit en JSON sur l'API publique que le site
                    appelle lui-même (Luxcaddy) ;
  offres          : les offres des dépliants promotionnels, lues sur un site
                    agrégateur (Biscuit) ; elles vont dans la table « offres ».
Les produits sont enregistrés dans SQLite avec un historique des prix.

Commandes :
    sonder      diagnostique une enseigne sans rien enregistrer
    tester-url  lance l'extraction sur une seule URL
    collecter   collecte une enseigne (ou « toutes »)
    exporter    exporte les derniers prix (ou les offres) en CSV ou JSON
"""
from __future__ import annotations

import argparse
import csv
import gzip
import json
import re
import sqlite3
import sys
import time
import tomllib
import xml.etree.ElementTree as ET
from collections import deque
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import parse_qs, urldefrag, urljoin, urlparse

import requests
from bs4 import BeautifulSoup

AGENT = "luxscrape/1.3 (projet etudiant, usage personnel)"
ICI = Path(__file__).resolve().parent


class Bloque(Exception):
    """Le site refuse l'accès (401/403) : on s'arrête, on ne contourne pas."""


# --------------------------------------------------------------------------- #
# robots.txt (avec les jokers * et $, que urllib.robotparser ne gère pas)
# --------------------------------------------------------------------------- #
class Robots:
    def __init__(self, texte: str, agent: str = "luxscrape"):
        groupes: dict[str, list] = {}
        delais: dict[str, float] = {}
        self.sitemaps: list[str] = []
        agents: list[str] = []
        precedent_ua = False
        for ligne in texte.splitlines():
            ligne = ligne.split("#", 1)[0].strip()
            if ":" not in ligne:
                continue
            cle, val = (x.strip() for x in ligne.split(":", 1))
            cle = cle.lower()
            if cle == "user-agent":
                if not precedent_ua:
                    agents = []
                agents.append(val.lower())
                groupes.setdefault(val.lower(), [])
                precedent_ua = True
                continue
            precedent_ua = False
            if cle == "sitemap":
                self.sitemaps.append(val)
            elif cle in ("allow", "disallow") and val:
                motif = re.escape(val).replace(r"\*", ".*")
                if motif.endswith(r"\$"):
                    motif = motif[:-2] + "$"
                regle = (len(val), cle == "allow", re.compile(motif))
                for a in agents:
                    groupes[a].append(regle)
            elif cle == "crawl-delay":
                for a in agents:
                    try:
                        delais[a] = float(val)
                    except ValueError:
                        pass
        nom = agent if agent in groupes else "*"
        self.regles = groupes.get(nom, [])
        self.delai = delais.get(nom, 0.0)

    def autorise(self, url: str) -> bool:
        p = urlparse(url)
        chemin = (p.path or "/") + ("?" + p.query if p.query else "")
        trouvees = [(n, permis) for n, permis, rx in self.regles if rx.match(chemin)]
        return max(trouvees)[1] if trouvees else True


# --------------------------------------------------------------------------- #
# Accès réseau : débit limité, robots.txt respecté, navigateur en option
# --------------------------------------------------------------------------- #
class Client:
    def __init__(self, base: str, delai: float = 2.0, navigateur: bool = False,
                 ignorer_robots: bool = False, entetes: dict | None = None,
                 attendre: str | None = None, attente: float = 10.0):
        self.base = base.rstrip("/")
        self.navigateur = navigateur
        self.attendre, self.attente = attendre, attente  # mode navigateur uniquement
        self.ignorer_robots = ignorer_robots
        self.refus_robots = 0
        self.session = requests.Session()
        self.session.headers.update({"User-Agent": AGENT,
                                     "Accept-Language": "fr-LU,fr;q=0.9"})
        self.session.headers.update(entetes or {})
        self._dernier = 0.0
        self._pw = self._nav = self._ctx = self._page = None
        self.robots_txt = self._lire_robots()
        self.robots = Robots(self.robots_txt)
        self.delai = max(delai, self.robots.delai)

    def _lire_robots(self) -> str:
        try:
            r = self.session.get(self.base + "/robots.txt", timeout=30)
            return r.text if r.ok else ""
        except requests.RequestException as err:
            sys.exit(f"Site injoignable ({self.base}) : {err}")

    def autorise(self, url: str) -> bool:
        if self.ignorer_robots or self.robots.autorise(url):
            return True
        self.refus_robots += 1
        return False

    def _attendre(self) -> None:
        reste = self.delai - (time.monotonic() - self._dernier)
        if reste > 0:
            time.sleep(reste)
        self._dernier = time.monotonic()

    def _demarrer_navigateur(self) -> None:
        if self._page is None:
            from playwright.sync_api import sync_playwright
            self._pw = sync_playwright().start()
            self._nav = self._pw.chromium.launch(headless=True)
            self._ctx = self._nav.new_context(locale="fr-LU")
            self._page = self._ctx.new_page()

    def octets(self, url: str) -> bytes | None:
        """Télécharge une ressource brute. None si absente ou interdite."""
        if not self.autorise(url):
            return None
        self._attendre()
        if self.navigateur:
            self._demarrer_navigateur()
            try:
                rep = self._ctx.request.get(url)
            except Exception as err:  # erreur réseau côté Playwright
                print(f"  ! réseau : {str(err).splitlines()[0]}", file=sys.stderr)
                return None
            if rep.status in (401, 403):
                raise Bloque(f"{rep.status} sur {url}")
            return rep.body() if rep.ok else None
        for essai in range(4):
            try:
                r = self.session.get(url, timeout=60)
            except requests.RequestException as err:
                print(f"  ! réseau : {err}", file=sys.stderr)
                time.sleep(5 * (essai + 1))
                continue
            if r.status_code in (429, 500, 502, 503, 504):
                pause = r.headers.get("Retry-After", "")
                time.sleep(int(pause) if pause.isdigit() else 10 * 2 ** essai)
                continue
            if r.status_code in (401, 403):
                raise Bloque(f"{r.status_code} sur {url}")
            return r.content if r.ok else None
        return None

    def html(self, url: str) -> str | None:
        """Renvoie le HTML d'une page (rendu JavaScript si mode navigateur)."""
        if not self.navigateur:
            brut = self.octets(url)
            return brut.decode("utf-8", errors="replace") if brut else None
        if not self.autorise(url):
            return None
        self._attendre()
        self._demarrer_navigateur()
        try:
            rep = self._page.goto(url, wait_until="domcontentloaded", timeout=60_000)
        except Exception as err:  # délai dépassé, erreur réseau
            print(f"  ! réseau : {str(err).splitlines()[0]}", file=sys.stderr)
            return None
        if rep is not None and rep.status in (401, 403):
            raise Bloque(f"{rep.status} sur {url}")
        if rep is not None and not rep.ok:
            return None
        # Le contenu peut arriver après coup (appel JavaScript) : on attend
        # l'élément annoncé, ou à défaut que le réseau se calme ; sans y arriver,
        # on lit la page telle quelle (rayon vide, ou page lente).
        try:
            if self.attendre:
                self._page.wait_for_selector(self.attendre, state="attached",
                                             timeout=self.attente * 1000)
                self._page.wait_for_timeout(1000)  # laisse finir l'affichage du lot
            else:
                self._page.wait_for_load_state("networkidle", timeout=self.attente * 1000)
        except Exception:
            pass
        return self._page.content()

    def fermer(self) -> None:
        if self._nav:
            self._nav.close()
            self._pw.stop()


# --------------------------------------------------------------------------- #
# Découverte des URL
# --------------------------------------------------------------------------- #
SITEMAPS_USUELS = ("/sitemap.xml", "/1_index_sitemap.xml", "/sitemap_index.xml",
                   "/sitemap-index.xml")


def urls_des_sitemaps(client: Client, extras: list[str] = ()):
    """Parcourt récursivement les sitemaps ; produit (url, sitemap_d_origine)."""
    racines = list(client.robots.sitemaps) + list(extras)
    if not racines:
        racines = [client.base + c for c in SITEMAPS_USUELS]
    file, vus = deque(racines), set()
    while file:
        sm = file.popleft()
        if sm in vus:
            continue
        vus.add(sm)
        brut = client.octets(sm)
        if not brut:
            continue
        if brut[:2] == b"\x1f\x8b":
            brut = gzip.decompress(brut)
        try:
            racine = ET.fromstring(brut)
        except ET.ParseError:
            continue
        locs = [e.text.strip() for e in racine.iter()
                if e.tag.endswith("}loc") or e.tag == "loc" if e.text]
        if racine.tag.endswith("sitemapindex"):
            file.extend(locs)
        else:
            for loc in locs:
                yield loc, sm


def filtrer_urls_produit(paires: list[tuple[str, str]], motif: str) -> list[str]:
    """Garde les URL produit : motif explicite, sinon sitemaps « produits »."""
    if motif:
        rx = re.compile(motif)
        return sorted({u for u, _ in paires if rx.search(u)})
    rx_sm = re.compile(r"prod|artic|pdp", re.I)
    dans_sm_produit = {u for u, sm in paires if rx_sm.search(sm)}
    return sorted(dans_sm_produit or {u for u, _ in paires})


def urls_par_parcours(client: Client, departs: list[str], limite: int):
    """Dernier recours : parcours en largeur du site ; produit (url, html)."""
    hote = urlparse(client.base).netloc
    file, vus = deque(departs or [client.base + "/"]), set()
    while file and len(vus) < limite:
        url = urldefrag(file.popleft())[0]
        if url in vus or not client.autorise(url):
            continue
        vus.add(url)
        page = client.html(url)
        if not page:
            continue
        yield url, page
        for a in BeautifulSoup(page, "html.parser").find_all("a", href=True):
            cible = urldefrag(urljoin(url, a["href"]))[0]
            if urlparse(cible).netloc == hote and cible not in vus:
                file.append(cible)


def liens_de_rayon(page: str, url: str, rx_rayon, rx_produit,
                   param_page: str = "page") -> tuple[set[str], set[str]]:
    """Trie les liens d'une page de rayon : (rayons et pages suivantes, fiches)."""
    rayons, fiches = set(), set()
    for a in BeautifulSoup(page, "html.parser").find_all("a", href=True):
        cible = urldefrag(urljoin(url, a["href"].strip()))[0]
        nu, _, requete = cible.partition("?")
        if rx_produit.search(nu):
            fiches.add(nu)
        elif rx_rayon.search(nu):
            n = parse_qs(requete).get(param_page, [""])[0]
            rayons.add(f"{nu}?{param_page}={n}" if n.isdigit() and int(n) > 1 else nu)
    return rayons, fiches


# --------------------------------------------------------------------------- #
# Extraction d'une fiche produit
# --------------------------------------------------------------------------- #
RX_UNITE = re.compile(
    r"(?:\d+\s?[x×]\s?)?\d+(?:[.,]\d+)?\s?"
    r"(?:kg|mg|g|cl|ml|l|pièces?|pcs?|rouleaux|sachets|capsules|tranches|"
    r"lavages|œufs|oeufs)\b", re.I)
RX_PRIX = re.compile(r"(\d{1,5}[.,]\d{2})\s*€(?!\s*/)")
RX_PRIX_UNITAIRE = re.compile(
    r"(\d+(?:[.,]\d+)?)\s*€\s*/\s*(kg|g|l|cl|ml|m|pièce|pce|unité|lavage|dose)\b", re.I)
RX_CLASSE_PRIX_EXCLUE = re.compile(r"regular|old|discount|unit|crossed|barre|without", re.I)
CLES_PRIX = ("price", "prix", "sellingPrice", "unitPrice", "currentPrice")
CLES_NOM = ("name", "nom", "title", "label", "libelle")
CLES_EAN = ("gtin13", "gtin", "gtin14", "gtin12", "gtin8", "ean", "ean13",
            "barcode", "sku", "mpn", "productID")
CHAMPS = ("nom", "prix", "devise", "marque", "ean", "unite", "prix_unitaire")


def ean_valide(code) -> str | None:
    """Renvoie le code si c'est un GTIN-8/12/13/14 au chiffre de contrôle juste."""
    code = re.sub(r"\D", "", str(code or ""))
    if len(code) not in (8, 12, 13, 14):
        return None
    chiffres = [int(c) for c in code]
    somme = sum(c * (3 if i % 2 == 0 else 1)
                for i, c in enumerate(reversed(chiffres[:-1])))
    return code if (10 - somme % 10) % 10 == chiffres[-1] else None


def en_prix(valeur) -> float | None:
    if isinstance(valeur, dict):
        valeur = valeur.get("value") or valeur.get("amount") or valeur.get("price")
    if isinstance(valeur, bool) or valeur is None:
        return None
    if isinstance(valeur, (int, float)):
        return float(valeur)
    m = re.search(r"\d+(?:[.,]\d+)?", str(valeur).replace(" ", ""))
    return float(m.group().replace(",", ".")) if m else None


def _produit(**champs) -> dict:
    return {c: champs.get(c) for c in CHAMPS} | {"source": champs["source"]}


def _texte(v) -> str | None:
    if isinstance(v, dict):
        v = v.get("name") or v.get("value")
    return str(v).strip() if isinstance(v, (str, int, float)) and str(v).strip() else None


def _noeuds(obj):
    """Aplatit un document JSON-LD (listes, @graph) en dictionnaires."""
    if isinstance(obj, list):
        for x in obj:
            yield from _noeuds(x)
    elif isinstance(obj, dict):
        yield obj
        yield from _noeuds(obj.get("@graph", []))


def _depuis_jsonld(soupe) -> dict | None:
    for balise in soupe.find_all("script", type="application/ld+json"):
        try:
            doc = json.loads(balise.string or "", strict=False)
        except (json.JSONDecodeError, TypeError):
            continue
        for n in _noeuds(doc):
            types = n.get("@type", [])
            types = types if isinstance(types, list) else [types]
            if "Product" not in types or not n.get("name"):
                continue
            offres = n.get("offers") or {}
            offres = offres[0] if isinstance(offres, list) and offres else offres
            offres = offres if isinstance(offres, dict) else {}
            taille = n.get("size") or n.get("weight")
            if isinstance(taille, dict):
                taille = " ".join(str(taille[k]) for k in ("value", "unitText", "unitCode")
                                  if taille.get(k))
            return _produit(
                nom=_texte(n["name"]),
                prix=en_prix(offres.get("price") or offres.get("lowPrice")
                             or offres.get("priceSpecification")),
                devise=offres.get("priceCurrency"), marque=_texte(n.get("brand")),
                ean=next((e for k in CLES_EAN if (e := ean_valide(n.get(k)))), None),
                unite=_texte(taille), source="json-ld")
    return None


def _depuis_data_product(soupe) -> dict | None:
    """PrestaShop : la fiche porte un attribut data-product contenant du JSON."""
    for b in soupe.find_all(attrs={"data-product": True}):
        try:
            d = json.loads(b["data-product"])
        except (json.JSONDecodeError, TypeError):
            continue
        if not isinstance(d, dict) or not d.get("name"):
            continue
        prix = en_prix(d.get("price_amount"))
        return _produit(
            nom=str(d["name"]).strip(),
            prix=prix if prix is not None else en_prix(d.get("price")),
            marque=_texte(d.get("manufacturer_name")),
            ean=ean_valide(d.get("ean13")) or ean_valide(d.get("upc")),
            prix_unitaire=_texte(d.get("unit_price_full")), source="data-product")
    return None


def _depuis_meta(soupe) -> dict | None:
    def meta(*cles):
        for c in cles:
            b = soupe.find("meta", attrs={"property": c}) or soupe.find("meta", attrs={"name": c})
            if b and b.get("content"):
                return b["content"].strip()
        return None

    prix = en_prix(meta("product:price:amount", "og:price:amount"))
    nom = meta("og:title")
    if prix is None or not nom:  # sans prix « produit » déclaré, ce n'est pas une fiche
        return None
    return _produit(nom=nom, prix=prix, devise=meta("product:price:currency"),
                    marque=meta("product:brand"), ean=ean_valide(meta("product:ean")),
                    source="meta")


def _depuis_html(soupe) -> dict | None:
    """Lecture du HTML visible : titre h1, puis premier prix qui le suit."""
    h1 = soupe.find("h1")
    if not h1 or not h1.get_text(strip=True):
        return None
    prix = None
    for el in h1.find_all_next(class_=re.compile("price", re.I)):
        classes = " ".join(el.get("class", []))
        if RX_CLASSE_PRIX_EXCLUE.search(classes) or el.find(class_=re.compile("price", re.I)):
            continue  # prix barré, prix au kilo, ou simple conteneur
        m = RX_PRIX.search(el.get_text("", strip=True).replace(" ", " "))
        if m and en_prix(m.group(1)):
            prix = en_prix(m.group(1))
            break
    suite = " ".join(s.strip() for s in h1.find_all_next(string=True, limit=400) if s.strip())
    suite = suite.replace(" ", " ")
    if prix is None:
        m = RX_PRIX.search(suite)
        prix = en_prix(m.group(1)) if m else None
    mu = RX_PRIX_UNITAIRE.search(suite)
    marque, bloc = None, h1
    for _ in range(4):  # la marque est un lien /brand/… proche du titre
        bloc = bloc.parent
        if bloc is None:
            break
        lien = bloc.find("a", href=re.compile(r"/brand/|/marque/|manufacturer"))
        if lien:
            img = lien.find("img", alt=True)
            marque = lien.get_text(" ", strip=True) or (img["alt"].strip() if img else None)
            break
    return _produit(nom=h1.get_text(" ", strip=True), prix=prix, marque=marque or None,
                    prix_unitaire=f"{mu.group(1).replace(',', '.')} €/{mu.group(2).lower()}"
                    if mu else None, source="html")


def _candidats_json(obj, prof=0):
    if prof > 12:
        return
    if isinstance(obj, dict):
        nom = next((obj[k] for k in CLES_NOM if isinstance(obj.get(k), str)), None)
        prix = next((p for k in CLES_PRIX if (p := en_prix(obj.get(k))) is not None), None)
        if nom and prix is not None:
            yield _produit(
                nom=nom.strip(), prix=prix,
                marque=_texte(obj.get("brand") or obj.get("marque")),
                ean=next((e for k in CLES_EAN if (e := ean_valide(obj.get(k)))), None),
                unite=_texte(obj.get("size") or obj.get("packaging")),
                source="json-embarque")
        for v in obj.values():
            yield from _candidats_json(v, prof + 1)
    elif isinstance(obj, list):
        for v in obj:
            yield from _candidats_json(v, prof + 1)


def _depuis_json_embarque(soupe) -> dict | None:
    titre = (soupe.title.string or "").lower() if soupe.title else ""
    candidats = []
    for b in soupe.find_all("script"):
        if b.get("type") not in ("application/json", None) and b.get("id") != "__NEXT_DATA__":
            continue
        texte = (b.string or "").strip()
        if not texte.startswith(("{", "[")):
            continue
        try:
            candidats.extend(_candidats_json(json.loads(texte)))
        except json.JSONDecodeError:
            continue
    # Une fiche contient aussi des recommandations : on ne retient que le
    # candidat dont le nom figure dans le titre de la page.
    return next((c for c in candidats if c["nom"].lower() in titre), None)


def extraire(page: str, url: str, html_visible: bool = True) -> dict | None:
    """Extrait un produit d'une page ; None si ce n'est pas une fiche produit.

    html_visible=False désactive la lecture du HTML visible (h1 + prix), trop
    permissive quand on ne sait pas si la page est une fiche.
    """
    soupe = BeautifulSoup(page, "html.parser")
    sources = [_depuis_jsonld(soupe), _depuis_data_product(soupe), _depuis_meta(soupe),
               _depuis_json_embarque(soupe)]
    if html_visible:
        sources.append(_depuis_html(soupe))
    sources = [s for s in sources if s and s["nom"]]
    if not sources:
        return None
    p = next((s for s in sources if s["prix"] is not None), sources[0])
    for autre in sources:  # complète les champs manquants avec les autres sources
        for champ in CHAMPS:
            if p[champ] is None:
                p[champ] = autre[champ]
    p["devise"] = p["devise"] or "EUR"
    if not p["unite"]:
        m = RX_UNITE.search(p["nom"])
        p["unite"] = m.group().strip() if m else None
    # PrestaShop termine l'adresse d'une fiche par la référence du produit,
    # qui est son code-barres quand le marchand l'a renseigné.
    m = re.search(r"-(\d{4,14})\.html$", url)
    p["reference"] = m.group(1) if m else None
    if not p["ean"]:
        p["ean"] = ean_valide(p["reference"])
    p["url"] = url
    return p


# --------------------------------------------------------------------------- #
# Base SQLite
# --------------------------------------------------------------------------- #
SCHEMA = """
CREATE TABLE IF NOT EXISTS produits(
    id INTEGER PRIMARY KEY, enseigne TEXT NOT NULL, url TEXT NOT NULL,
    nom TEXT NOT NULL, marque TEXT, ean TEXT, unite TEXT, source TEXT,
    vu_premier TEXT NOT NULL, vu_dernier TEXT NOT NULL,
    UNIQUE(enseigne, url));
CREATE TABLE IF NOT EXISTS releves(
    produit_id INTEGER NOT NULL REFERENCES produits(id),
    prix REAL, devise TEXT, releve_le TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS rayons(
    enseigne TEXT NOT NULL, url TEXT NOT NULL, vu_le TEXT, UNIQUE(enseigne, url));
CREATE TABLE IF NOT EXISTS fiches(
    enseigne TEXT NOT NULL, url TEXT NOT NULL, UNIQUE(enseigne, url));
CREATE TABLE IF NOT EXISTS promos(
    produit_id INTEGER NOT NULL REFERENCES produits(id), prix_normal REAL,
    prix_promo REAL, mention TEXT, releve_le TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS offres(
    source TEXT NOT NULL, offre_id INTEGER NOT NULL, enseigne TEXT NOT NULL,
    catalogue_id INTEGER, catalogue TEXT, produit TEXT NOT NULL, description TEXT,
    prix REAL, prix_normal REAL, contenance TEXT, promo TEXT, prix_unitaire TEXT,
    debut TEXT, fin TEXT, page INTEGER, image TEXT, url TEXT,
    vu_premier TEXT NOT NULL, vu_dernier TEXT NOT NULL,
    UNIQUE(source, offre_id));
CREATE INDEX IF NOT EXISTS idx_produits_ean ON produits(ean);
CREATE INDEX IF NOT EXISTS idx_releves_produit ON releves(produit_id, releve_le);
CREATE INDEX IF NOT EXISTS idx_offres_dates ON offres(enseigne, debut, fin);
"""
VUE = """
DROP VIEW IF EXISTS derniers_prix;
CREATE VIEW derniers_prix AS
    SELECT p.enseigne, p.magasin, p.nom, p.marque, p.unite, r.prix, r.devise,
           p.prix_unitaire, p.ean, p.reference, r.releve_le, p.url
    FROM produits p JOIN releves r ON r.produit_id = p.id
    WHERE r.rowid = (SELECT MAX(rowid) FROM releves WHERE produit_id = p.id);
DROP VIEW IF EXISTS offres_en_cours;
CREATE VIEW offres_en_cours AS
    SELECT enseigne, produit, description, contenance, prix, prix_normal, promo,
           prix_unitaire, debut, fin, catalogue, page, source, url
    FROM offres WHERE date('now', 'localtime') BETWEEN debut AND fin;
"""


def maintenant() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def ouvrir_base(chemin: str) -> sqlite3.Connection:
    base = sqlite3.connect(chemin)
    base.executescript(SCHEMA)
    presentes = {l[1] for l in base.execute("PRAGMA table_info(produits)")}
    for colonne in ("magasin", "prix_unitaire", "reference"):  # bases de la v1.0
        if colonne not in presentes:
            base.execute(f"ALTER TABLE produits ADD COLUMN {colonne} TEXT")
    base.executescript(VUE)
    return base


def enregistrer(base: sqlite3.Connection, enseigne: str, p: dict, magasin: str = "") -> None:
    m = maintenant()
    base.execute(
        """INSERT INTO produits(enseigne,magasin,url,nom,marque,ean,unite,prix_unitaire,
                                reference,source,vu_premier,vu_dernier)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(enseigne,url) DO UPDATE SET nom=excluded.nom,
             magasin=excluded.magasin, source=excluded.source,
             marque=COALESCE(excluded.marque, marque), ean=COALESCE(excluded.ean, ean),
             unite=COALESCE(excluded.unite, unite),
             prix_unitaire=COALESCE(excluded.prix_unitaire, prix_unitaire),
             reference=COALESCE(excluded.reference, reference),
             vu_dernier=excluded.vu_dernier""",
        (enseigne, magasin or None, p["url"], p["nom"], p["marque"], p["ean"], p["unite"],
         p["prix_unitaire"], p.get("reference"), p["source"], m, m))
    pid = base.execute("SELECT id FROM produits WHERE enseigne=? AND url=?",
                       (enseigne, p["url"])).fetchone()[0]
    base.execute("INSERT INTO releves VALUES(?,?,?,?)", (pid, p["prix"], p["devise"], m))
    if p.get("prix_normal") is not None:  # prix barré : le prix relevé est une promotion
        base.execute("INSERT INTO promos VALUES(?,?,?,?,?)",
                     (pid, p["prix_normal"], p["prix"], p.get("mention"), m))
    base.commit()


def seuil(heures: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(hours=heures)).isoformat(timespec="seconds")


def urls_recentes(base: sqlite3.Connection, enseigne: str, heures: float) -> set[str]:
    if heures <= 0:  # --fraicheur 0 : tout relire
        return set()
    return {u for (u,) in base.execute(
        "SELECT url FROM produits WHERE enseigne=? AND vu_dernier>=?",
        (enseigne, seuil(heures)))}


def limite_fraicheur(heures: float) -> str:
    """Horodatage sous lequel une page est à relire ; avec 0 heure, tout est à relire."""
    return seuil(heures) if heures > 0 else "9999"


def prochain_rayon(base: sqlite3.Connection, enseigne: str, limite: str,
                   faits: set[str]) -> str | None:
    """Rayon suivant : jamais lu, ou lu avant « limite », et pas déjà lu pendant cette
    collecte. La limite est fixée au départ de la collecte et « faits » retient ce qui
    a été lu : sans cela, un délai de fraîcheur plus court que la collecte elle-même
    ferait relire les mêmes rayons sans fin."""
    for (url,) in base.execute(
            "SELECT url FROM rayons WHERE enseigne=? AND (vu_le IS NULL OR vu_le<?) "
            "ORDER BY vu_le IS NOT NULL, rowid", (enseigne, limite)):
        if url not in faits:
            return url
    return None


def rayons_recents(base: sqlite3.Connection, enseigne: str, heures: float) -> set[str]:
    if heures <= 0:  # --fraicheur 0 : tout relire
        return set()
    return {u for (u,) in base.execute(
        "SELECT url FROM rayons WHERE enseigne=? AND vu_le>=?", (enseigne, seuil(heures)))}


# --------------------------------------------------------------------------- #
# Mode « liste » : les produits se lisent sur la page de rayon (Aldi)
# --------------------------------------------------------------------------- #
RX_PRIX_BASE = re.compile(r"par\s+(.+?)\s*=\s*(\d+(?:[.,]\d+)?)", re.I)
AUCUNE_FICHE = re.compile(r"(?!)")  # motif qui ne reconnaît rien


def _testid(racine, suffixe: str) -> str | None:
    """Texte du premier descendant dont l'attribut data-testid finit par suffixe."""
    el = racine.find(attrs={"data-testid": re.compile(re.escape(suffixe) + "$")})
    texte = el.get_text(" ", strip=True) if el else ""
    return texte or None


def liste_aldi(page: str, url: str) -> list[dict]:
    """Produits d'une page de rayon aldi.lu : une tuile div.product-tile par produit.

    Les champs sont repérés par leur attribut data-testid ; le numéro d'article
    termine l'adresse de la fiche (…/product/boisson-proteinee-au-skyr-3015134.html,
    parfois sur 4 chiffres seulement : …/product/skyr-aux-fruits-0127.html).
    """
    produits = []
    for tuile in BeautifulSoup(page, "html.parser").select("div.product-tile"):
        lien = tuile.find("a", href=re.compile(r"/product/"))
        nom = _testid(tuile, "-product-name")
        if not lien or not nom:
            continue
        adresse = urljoin(url, lien["href"]).split("?")[0].split("#")[0]
        prix = en_prix(_testid(tuile, "-tag-current-price-amount"))
        barre = en_prix(_testid(tuile, "-tag-cross-price"))
        base_m = RX_PRIX_BASE.search(_testid(tuile, "-tag-base-price") or "")
        article = re.search(r"-(\d{4,9})\.html$", adresse)
        p = _produit(nom=nom, prix=prix, devise="EUR", marque=_testid(tuile, "-brand-name"),
                     unite=_testid(tuile, "-tag-sales-unit"),
                     prix_unitaire=(f"{base_m.group(2).replace(',', '.')} €/"
                                    f"{base_m.group(1).strip()}") if base_m else None,
                     source="liste-aldi")
        produits.append(p | {
            "url": adresse, "reference": article.group(1) if article else None,
            "prix_normal": barre if barre and prix and barre > prix else None})
    return produits


EXTRACTEURS_LISTE = {"aldi": liste_aldi}


def departs(cfg: dict) -> list[str]:
    """Pages de départ : la liste « depart », plus celles du fichier « depart_fichier »
    (une adresse par ligne), qui sert de filet si le menu du site n'est pas dans le HTML."""
    urls = list(cfg.get("depart", []))
    if cfg.get("depart_fichier"):
        chemin = Path(cfg["depart_fichier"])
        chemin = chemin if chemin.is_absolute() else ICI / chemin
        if chemin.is_file():
            urls += [l.strip() for l in chemin.read_text(encoding="utf-8").splitlines()
                     if l.strip() and not l.lstrip().startswith("#")]
        else:
            print(f"  {chemin.name} introuvable : seules les pages « depart » servent de départ.",
                  file=sys.stderr)
    return list(dict.fromkeys(urls))


def collecter_liste(cle: str, cfg: dict, client: Client, base, args, compte: dict) -> None:
    """Parcourt les rayons ; chaque page de rayon livre directement ses produits."""
    nom, extracteur = cfg["nom"], EXTRACTEURS_LISTE[cfg["extracteur"]]
    rx_rayon, signature = re.compile(cfg["motif_rayon"]), cfg.get("signature")
    base.executemany("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)",
                     [(nom, u) for u in departs(cfg)])
    base.commit()
    deja, vus = urls_recentes(base, nom, args.fraicheur), set()
    limite, faits = limite_fraicheur(args.fraicheur), set()
    while not (args.max and compte["produits"] >= args.max):
        url = prochain_rayon(base, nom, limite, faits)
        if url is None:
            break
        faits.add(url)
        page = client.html(url)
        if page and signature and signature not in page:
            raise Bloque(f"page inattendue sur {url} (protection anti-robot ?)")
        if page:
            rayons, _ = liens_de_rayon(page, url, rx_rayon, AUCUNE_FICHE,
                                       cfg.get("param_page", "page"))
            base.executemany("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)",
                             [(nom, u) for u in sorted(rayons)])
            for p in extracteur(page, url):
                if p["url"] in vus or p["url"] in deja:
                    continue
                vus.add(p["url"])
                enregistrer(base, nom, p, cfg.get("magasin", ""))
                compte["produits"] += 1
                compte["sans_prix"] += p["prix"] is None
        base.execute("UPDATE rayons SET vu_le=? WHERE enseigne=? AND url=?",
                     (maintenant(), nom, url))
        base.commit()
        compte["rayons"] += 1
        if compte["rayons"] % 10 == 0:
            total = base.execute("SELECT COUNT(*) FROM rayons WHERE enseigne=?",
                                 (nom,)).fetchone()[0]
            restants = sum(1 for (u,) in base.execute(
                "SELECT url FROM rayons WHERE enseigne=? AND (vu_le IS NULL OR vu_le<?)",
                (nom, limite)) if u not in faits)
            print(f"[{cle}] {total - restants}/{total} rayons lus, {compte['produits']} produits")


def sonder_liste(cfg: dict, client: Client) -> None:
    extracteur = EXTRACTEURS_LISTE[cfg["extracteur"]]
    rx_rayon, depart = re.compile(cfg["motif_rayon"]), cfg["depart"][0]
    page = client.html(depart)
    if not page:
        print(f"Page de départ inaccessible ou interdite : {depart}")
        return
    if cfg.get("signature") and cfg["signature"] not in page:
        print(f"Page de départ inattendue (protection anti-robot ?) : {len(page)} octets.")
        return
    rayons, _ = liens_de_rayon(page, depart, rx_rayon, AUCUNE_FICHE)
    connus = [u for u in departs(cfg)[1:] if rx_rayon.search(u)]
    print(f"Page de départ {depart} : {len(rayons)} rayons dans le menu ; "
          f"{len(connus)} rayons dans le fichier de départ")
    if not rayons:
        print("  (menu absent du HTML : la collecte partira du fichier de départ)")
        rayons = set(connus)
    exemples, avec_produits = [], 0
    for rayon in sorted(rayons, key=lambda u: (-u.count("/"), u))[:6]:
        p2 = client.html(rayon)
        trouves = extracteur(p2, rayon) if p2 else []
        print(f"  {rayon} : {len(trouves)} produits")
        exemples += trouves
        avec_produits += bool(trouves)
        if avec_produits >= 2:
            break
    for p in exemples[:3]:
        print("\n  ->", json.dumps(p, ensure_ascii=False))
    if not exemples:
        print("Aucun produit lu : la page ne contient pas les tuiles attendues.")


# --------------------------------------------------------------------------- #
# Mode « api » : le catalogue se lit en JSON sur l'API publique du site (Luxcaddy)
# --------------------------------------------------------------------------- #
UNITES_API = {"ut": "pce"}
CLES_HORS_CATEGORIES = {"images", "image", "header", "brand", "tags", "products",
                        "campaigns", "seo", "banner", "banners"}


def json_de(client: Client, url: str):
    """Réponse JSON d'une adresse ; None si absente, Bloque si ce n'est pas du JSON."""
    brut = client.octets(url)
    if brut is None:
        return None
    try:
        return json.loads(brut)
    except json.JSONDecodeError:
        raise Bloque(f"réponse non JSON sur {url} (protection anti-robot ?)") from None


def categories_api(doc) -> list[dict]:
    """Toutes les catégories d'une réponse /categories, sous-catégories comprises."""
    trouvees, vues = [], set()

    def marcher(o):
        if isinstance(o, dict):
            if (isinstance(o.get("id"), int) and isinstance(o.get("slug"), str)
                    and "sellingData" not in o and o["id"] not in vues):
                vues.add(o["id"])
                trouvees.append({"id": o["id"],
                                 "nom": o.get("name") or o.get("title") or o["slug"]})
            for k, v in o.items():
                if k not in CLES_HORS_CATEGORIES:
                    marcher(v)
        elif isinstance(o, list):
            for v in o:
                marcher(v)
    marcher(doc)
    return trouvees


def produits_api(doc) -> list[dict]:
    """Les objets produit (ceux qui portent sellingData) d'une réponse JSON."""
    trouves = []

    def marcher(o):
        if isinstance(o, dict):
            if "sellingData" in o and "id" in o:
                trouves.append(o)
                return
            for v in o.values():
                marcher(v)
        elif isinstance(o, list):
            for v in o:
                marcher(v)
    marcher(doc)
    return trouves


def page_suivante_api(doc, page: int) -> int | None:
    """Numéro de la page suivante d'une réponse paginée (format Laravel), sinon None."""
    if not isinstance(doc, dict):
        return None
    meta = doc["meta"] if isinstance(doc.get("meta"), dict) else doc
    derniere = meta.get("last_page") or meta.get("lastPage") or meta.get("totalPages")
    if isinstance(derniere, int):
        return page + 1 if page < derniere else None
    liens = doc.get("links")
    return page + 1 if isinstance(liens, dict) and liens.get("next") else None


def _nombre(x) -> str:
    try:
        return f"{float(x):g}"
    except (TypeError, ValueError):
        return str(x)


def produit_luxcaddy(p: dict, site: str) -> dict:
    """Objet produit de l'API Luxcaddy -> produit luxscrape (prix en centimes)."""
    vente = p.get("sellingData") or {}
    lot, ppu, prix = vente.get("bundle") or {}, vente.get("pricePerUnit") or {}, vente.get("price")
    unite = None
    if lot.get("content"):
        contenu = f"{_nombre(lot['content'])} {UNITES_API.get(lot.get('unit'), lot.get('unit') or '')}"
        n = lot.get("quantity") or 1
        unite = (f"{n} x {contenu}" if n > 1 else contenu).strip()
    prix_unitaire = None
    if isinstance(ppu.get("price"), (int, float)) and ppu.get("unit"):
        prix_unitaire = f"{ppu['price'] / 100:.2f} €/{UNITES_API.get(ppu['unit'], ppu['unit'])}"
    sortie = _produit(nom=(p.get("name") or p.get("title") or "").strip(),
                      prix=prix / 100 if isinstance(prix, (int, float)) else None,
                      devise="EUR", marque=_texte(p.get("brand")), unite=unite,
                      prix_unitaire=prix_unitaire, source="api-luxcaddy")
    return sortie | {"url": f"{site}/fr/products/{p['id']}/{p.get('slug') or ''}".rstrip("/"),
                     "reference": str(p["id"])}


CONVERTISSEURS_API = {"luxcaddy": produit_luxcaddy}


def collecter_api(cle: str, cfg: dict, client: Client, base, args, compte: dict) -> None:
    """Liste des rayons, puis produits de chaque rayon (en suivant la pagination)."""
    nom, api, site = cfg["nom"], cfg["api"].rstrip("/"), cfg["site"].rstrip("/")
    convertir = CONVERTISSEURS_API[cfg.get("convertisseur", cle)]
    doc = json_de(client, f"{api}/categories?type=product")
    if doc is None:
        raise Bloque(f"liste des rayons inaccessible : {api}/categories?type=product")
    urls = [f"{api}/categories/{c['id']}/products" for c in categories_api(doc)]
    base.executemany("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)", [(nom, u) for u in urls])
    base.commit()
    lus = rayons_recents(base, nom, args.fraicheur)
    a_lire = [u for u in urls if u not in lus]
    print(f"[{cle}] {len(urls)} rayons, {len(a_lire)} à lire "
          f"(environ {len(a_lire) * client.delai / 60:.0f} min)")
    deja, vus = urls_recentes(base, nom, args.fraicheur), set()
    for url in a_lire:
        if args.max and compte["produits"] >= args.max:
            break
        page, precedents = 1, None
        while page and page <= 500:
            doc = json_de(client, url if page == 1 else f"{url}?page={page}")
            lot = produits_api(doc) if doc is not None else []
            ids = {b["id"] for b in lot}
            if not lot or ids == precedents:  # page vide, ou pagination ignorée par le site
                break
            precedents = ids
            for brut in lot:
                p = convertir(brut, site)
                if not p["nom"] or p["url"] in vus or p["url"] in deja:
                    continue
                vus.add(p["url"])
                enregistrer(base, nom, p, cfg.get("magasin", ""))
                compte["produits"] += 1
                compte["sans_prix"] += p["prix"] is None
            page = page_suivante_api(doc, page)
        base.execute("UPDATE rayons SET vu_le=? WHERE enseigne=? AND url=?",
                     (maintenant(), nom, url))
        base.commit()
        compte["rayons"] += 1
        if compte["rayons"] % 10 == 0:
            print(f"[{cle}] {compte['rayons']}/{len(a_lire)} rayons lus, "
                  f"{compte['produits']} produits")


def _enveloppe(doc) -> str:
    """Résumé de la forme d'une réponse JSON, pour le diagnostic."""
    if isinstance(doc, list):
        return f"liste de {len(doc)} éléments"
    if isinstance(doc, dict):
        meta = doc.get("meta")
        pagination = {k: meta[k] for k in ("current_page", "last_page", "per_page", "total")
                      if k in meta} if isinstance(meta, dict) else None
        return f"objet {list(doc)[:8]}" + (f", pagination {pagination}" if pagination else "")
    return type(doc).__name__


def sonder_api(cfg: dict, client: Client, cle: str) -> None:
    api, site = cfg["api"].rstrip("/"), cfg["site"].rstrip("/")
    convertir = CONVERTISSEURS_API[cfg.get("convertisseur", cle)]
    doc = json_de(client, f"{api}/categories?type=product")
    if doc is None:
        print(f"Liste des rayons inaccessible ou interdite : {api}/categories?type=product")
        return
    categories = categories_api(doc)
    print(f"Rayons : {len(categories)} (réponse : {_enveloppe(doc)})")
    exemples = []
    for cat in categories[:1] + categories[len(categories) // 2:][:1]:
        d = json_de(client, f"{api}/categories/{cat['id']}/products")
        lot = produits_api(d) if d is not None else []
        print(f"  rayon {cat['id']} « {cat['nom']} » : {len(lot)} produits ; "
              f"réponse : {_enveloppe(d)} ; page suivante : {page_suivante_api(d, 1)}")
        exemples += [convertir(b, site) for b in lot[:2]]
    for p in exemples[:3]:
        print("\n  ->", json.dumps(p, ensure_ascii=False))


# --------------------------------------------------------------------------- #
# Mode « offres » : dépliants promotionnels d'un agrégateur (Biscuit)
# --------------------------------------------------------------------------- #
# Les pages Nuxt 3 embarquent leurs données dans <script id="__NUXT_DATA__"> au
# format « devalue » : un tableau JSON plat où chaque objet désigne ses valeurs
# par leur indice dans le tableau. On le décode sans exécuter de JavaScript.
DEVALUE_SPECIAUX = {-1: None, -2: None, -3: float("nan"), -4: float("inf"),
                    -5: float("-inf"), -6: 0.0}
DEVALUE_ENVELOPPES = {"Reactive", "ShallowReactive", "Ref", "ShallowRef", "EmptyRef",
                      "EmptyShallowRef", "NuxtError", "Island", "Object"}


def devalue(valeurs: list):
    """Reconstruit la valeur racine d'un tableau devalue."""
    cache: dict[int, object] = {}

    def valeur(i):
        if not isinstance(i, int) or isinstance(i, bool):
            return i
        if i < 0:
            return DEVALUE_SPECIAUX.get(i)
        if i in cache:
            return cache[i]
        v = valeurs[i]
        if isinstance(v, list) and v and isinstance(v[0], str):  # valeur typée
            genre = v[0]
            if genre == "Date":
                cache[i] = v[1]
            elif genre == "Set":
                cache[i] = sortie = []
                sortie.extend(valeur(x) for x in v[1:])
            elif genre in ("Map", "null"):
                cache[i] = sortie = {}
                for k, x in zip(v[1::2], v[2::2]):
                    sortie[str(valeur(k)) if genre == "Map" else k] = valeur(x)
            elif genre == "BigInt":
                cache[i] = int(v[1])
            elif genre in DEVALUE_ENVELOPPES:
                cache[i] = valeur(v[1]) if len(v) > 1 else None
            else:
                cache[i] = [valeur(x) for x in v[1:]]
            return cache[i]
        if isinstance(v, list):
            cache[i] = sortie = []
            sortie.extend(valeur(x) for x in v)
            return sortie
        if isinstance(v, dict):
            cache[i] = sortie = {}
            for k, x in v.items():
                sortie[k] = valeur(x)
            return sortie
        cache[i] = v
        return v
    return valeur(0)


def donnees_nuxt(page: str):
    """Données embarquées d'une page Nuxt 3 ; None si la page n'en contient pas."""
    m = re.search(r'<script[^>]*id="__NUXT_DATA__"[^>]*>(.*?)</script>', page, re.S)
    if not m:
        return None
    try:
        return devalue(json.loads(m.group(1)))
    except (json.JSONDecodeError, IndexError, TypeError):
        return None


RX_PRIX_UNITAIRE_TEXTE = re.compile(
    r"(\d+(?:[.,]\d{1,2})?)\s*(?:€|eur|\.-|,-)?\s*/\s*"
    r"(kg|l|litre|100\s?g|100\s?ml|g|cl|ml|pce|pièce|unité|m)\b", re.I)
RX_VENTE_A_L_UNITE = re.compile(r"^(?:le|la|au)\s+(kg|kilo|l|litre)$", re.I)


def _date_iso(texte) -> str | None:
    """« 2026-12-08 23:59:59 » ou « 08/12/2026 » -> « 2026-12-08 »."""
    texte = str(texte or "").strip()
    m = re.match(r"(\d{4})-(\d{2})-(\d{2})", texte)
    if m:
        return "-".join(m.groups())
    m = re.match(r"(\d{2})/(\d{2})/(\d{4})", texte)
    return f"{m.group(3)}-{m.group(2)}-{m.group(1)}" if m else None


def catalogues_biscuit(page: str, site: str) -> list[dict]:
    """Catalogues listés sur la page /catalogues de Biscuit."""
    d = donnees_nuxt(page)
    if not isinstance(d, dict):
        return []
    trouves: dict[int, dict] = {}

    def marcher(o):
        if isinstance(o, dict):
            if (isinstance(o.get("id"), int) and isinstance(o.get("slug"), str)
                    and isinstance(o.get("brand"), dict) and "begin_at" in o):
                b = o["brand"]
                trouves.setdefault(o["id"], {
                    "id": o["id"], "titre": o.get("title") or o["slug"],
                    "url": f"{site}/catalogues/{o['slug']}",
                    "enseigne": (b.get("name") or "").strip(), "enseigne_id": b.get("id"),
                    "categories": sorted(c.get("id") for c in b.get("categories") or []
                                         if isinstance(c, dict)),
                    "debut": _date_iso(o.get("begin_at")), "fin": _date_iso(o.get("ending_at"))})
                return
            for v in o.values():
                marcher(v)
        elif isinstance(o, list):
            for v in o:
                marcher(v)
    marcher(d.get("data"))
    return list(trouves.values())


def offres_biscuit(page: str, url: str) -> list[dict]:
    """Offres d'un dépliant Biscuit : chaque zone cliquable d'une page du dépliant
    porte une offre (produit, prix, prix normal, contenance, promotion, dates)."""
    d = donnees_nuxt(page)
    if not isinstance(d, dict):
        return []
    blocs = [v for k, v in (d.get("data") or {}).items()
             if k.startswith("catalog-") and isinstance(v, dict)]
    sortie: dict[int, dict] = {}
    for bloc in blocs:
        cat = bloc.get("catalog") or {}
        marque_cat = ((cat.get("brand") or {}).get("name") or "").strip()
        zones = [(z.get("offer"), z.get("page_index")) for z in cat.get("links") or []
                 if isinstance(z, dict)]
        zones += [(o, None) for o in bloc.get("catalogOffers") or []]  # offres mises en avant
        for offre, page_index in zones:
            if not isinstance(offre, dict) or not isinstance(offre.get("id"), int):
                continue
            produit = offre.get("product") or {}
            nom = (produit.get("name") or "").strip()
            if not nom or offre["id"] in sortie:
                continue
            prix = en_prix(offre.get("price_amount"))
            normal = en_prix(offre.get("default_price_amount"))
            description = (produit.get("description") or "").strip() or None
            contenance = (offre.get("price_unit") or "").strip() or None
            pu = RX_PRIX_UNITAIRE_TEXTE.search(description or "")
            if pu:
                unite = re.sub(r"\s", "", pu.group(2).lower())
                prix_unitaire = f"{pu.group(1).replace(',', '.')} €/{unite}"
            else:  # vendu « le kg » ou « le litre » : le prix est déjà un prix unitaire
                vu = RX_VENTE_A_L_UNITE.match(contenance or "")
                prix_unitaire = (f"{prix:.2f} €/{'l' if vu.group(1).lower().startswith('l') else 'kg'}"
                                 if vu and prix is not None else None)
            images = produit.get("images") or []
            sortie[offre["id"]] = {
                "offre_id": offre["id"],
                "enseigne": (produit.get("brand_name") or marque_cat).strip() or marque_cat,
                "catalogue_id": cat.get("id"), "catalogue": cat.get("title"),
                "produit": nom, "description": description,
                "prix": prix, "prix_normal": normal if normal and prix and normal > prix else None,
                "contenance": contenance,
                "promo": (offre.get("promotion_description") or "").strip() or None,
                "prix_unitaire": prix_unitaire,
                "debut": _date_iso(offre.get("begin_at")) or _date_iso(cat.get("begin_at")),
                "fin": _date_iso(offre.get("ending_at")) or _date_iso(cat.get("ending_at")),
                "page": page_index + 1 if isinstance(page_index, int) else None,
                "image": images[0] if images and isinstance(images[0], str) else None,
                "url": url}
    return list(sortie.values())


def enregistrer_offre(base: sqlite3.Connection, source: str, o: dict) -> None:
    m = maintenant()
    base.execute(
        """INSERT INTO offres(source, offre_id, enseigne, catalogue_id, catalogue, produit,
               description, prix, prix_normal, contenance, promo, prix_unitaire, debut, fin,
               page, image, url, vu_premier, vu_dernier)
           VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
           ON CONFLICT(source, offre_id) DO UPDATE SET enseigne=excluded.enseigne,
             catalogue_id=excluded.catalogue_id, catalogue=excluded.catalogue,
             produit=excluded.produit, description=excluded.description, prix=excluded.prix,
             prix_normal=excluded.prix_normal, contenance=excluded.contenance,
             promo=excluded.promo, prix_unitaire=excluded.prix_unitaire,
             debut=excluded.debut, fin=excluded.fin, page=COALESCE(excluded.page, page),
             image=excluded.image, url=excluded.url, vu_dernier=excluded.vu_dernier""",
        (source, o["offre_id"], o["enseigne"], o["catalogue_id"], o["catalogue"], o["produit"],
         o["description"], o["prix"], o["prix_normal"], o["contenance"], o["promo"],
         o["prix_unitaire"], o["debut"], o["fin"], o["page"], o["image"], o["url"], m, m))


def aujourdhui() -> str:
    """Date du jour (AAAA-MM-JJ), à part pour que les tests puissent la fixer."""
    return datetime.now().date().isoformat()


def catalogues_retenus(cfg: dict, catalogues: list[dict], jour: str) -> list[dict]:
    """Catalogues de la catégorie voulue, hors enseignes exclues et dépliants expirés."""
    categorie, exclues = cfg.get("categorie"), set(cfg.get("exclure_enseignes") or [])
    return [c for c in catalogues
            if (categorie is None or categorie in c["categories"])
            and c["enseigne_id"] not in exclues
            and not (c["fin"] and c["fin"] < jour)]


def collecter_offres(cle: str, cfg: dict, client: Client, base, args, compte: dict) -> None:
    """Liste des catalogues, puis offres de chaque dépliant retenu."""
    nom, signature = cfg["nom"], cfg.get("signature")
    site, depart = cfg["base"].rstrip("/"), cfg["depart"][0]
    page = client.html(depart)
    if page is None:
        raise Bloque(f"liste des catalogues inaccessible : {depart}")
    if signature and signature not in page:
        raise Bloque(f"page inattendue sur {depart} (protection anti-robot ?)")
    tous = catalogues_biscuit(page, site)
    retenus = catalogues_retenus(cfg, tous, aujourdhui())
    lus = rayons_recents(base, nom, args.fraicheur)
    a_lire = [c for c in retenus if c["url"] not in lus]
    print(f"[{cle}] {len(tous)} catalogues, {len(retenus)} retenus, {len(a_lire)} à lire")
    for c in a_lire:
        if args.max and compte["produits"] >= args.max:
            break
        p = client.html(c["url"])
        if p is None:  # dépliant indisponible : non marqué comme lu, la relance le reprendra
            print(f"[{cle}] {c['enseigne']} — {c['titre']} : page indisponible, sautée")
            continue
        if signature and signature not in p:
            raise Bloque(f"page inattendue sur {c['url']} (protection anti-robot ?)")
        offres = offres_biscuit(p, c["url"])
        for o in offres:
            enregistrer_offre(base, nom, o)
        compte["produits"] += len(offres)
        compte["sans_prix"] += sum(o["prix"] is None for o in offres)
        base.execute("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)", (nom, c["url"]))
        base.execute("UPDATE rayons SET vu_le=? WHERE enseigne=? AND url=?",
                     (maintenant(), nom, c["url"]))
        base.commit()
        compte["rayons"] += 1
        print(f"[{cle}] {c['enseigne']} — {c['titre']} ({c['debut']} → {c['fin']}) : "
              f"{len(offres)} offres")


def sonder_offres(cfg: dict, client: Client) -> None:
    site, depart = cfg["base"].rstrip("/"), cfg["depart"][0]
    page = client.html(depart)
    if not page:
        print(f"Liste des catalogues inaccessible ou interdite : {depart}")
        return
    if cfg.get("signature") and cfg["signature"] not in page:
        print(f"Page inattendue (protection anti-robot ?) : {len(page)} octets.")
        return
    tous = catalogues_biscuit(page, site)
    retenus = catalogues_retenus(cfg, tous, aujourdhui())
    par_enseigne: dict[str, int] = {}
    for c in retenus:
        par_enseigne[c["enseigne"]] = par_enseigne.get(c["enseigne"], 0) + 1
    print(f"Catalogues : {len(tous)} au total, {len(retenus)} retenus : "
          + ", ".join(f"{e} {n}" for e, n in sorted(par_enseigne.items())))
    for c in retenus[:2]:
        p = client.html(c["url"])
        offres = offres_biscuit(p, c["url"]) if p else []
        print(f"\n  {c['enseigne']} — {c['titre']} ({c['debut']} → {c['fin']}) : "
              f"{len(offres)} offres")
        for o in offres[:2]:
            print("  ->", json.dumps({k: o[k] for k in (
                "produit", "prix", "prix_normal", "contenance", "promo", "prix_unitaire",
                "debut", "fin", "page")}, ensure_ascii=False))


# --------------------------------------------------------------------------- #
# Commandes
# --------------------------------------------------------------------------- #
def charger_config(chemin: str, magasin: str | None) -> dict:
    if not Path(chemin).exists():
        sys.exit(f"Configuration introuvable : {chemin}\n"
                 "Place enseignes.toml à côté de luxscrape.py ou passe --config.")
    with open(chemin, "rb") as f:
        config = tomllib.load(f)
    for cfg in config.values():  # remplace @MAGASIN@ dans toutes les valeurs
        cfg["magasin"] = magasin or cfg.get("magasin", "")
        for cle, val in cfg.items():
            if isinstance(val, str):
                cfg[cle] = val.replace("@MAGASIN@", cfg["magasin"])
            elif isinstance(val, list):
                cfg[cle] = [v.replace("@MAGASIN@", cfg["magasin"]) if isinstance(v, str) else v
                            for v in val]
    return config


def creer_client(cfg: dict, args) -> Client:
    return Client(cfg["base"], delai=args.delai,
                  navigateur=args.navigateur or cfg.get("navigateur", False),
                  ignorer_robots=args.ignorer_robots, entetes=cfg.get("entetes"),
                  attendre=cfg.get("attendre"), attente=float(cfg.get("attente", 10)))


def decouvrir_rayons(client: Client, base, cfg: dict, fraicheur: float,
                     assez: int = 0) -> None:
    """Parcourt les rayons et note dans la base les fiches qu'ils listent."""
    nom = cfg["nom"]
    rx_rayon, rx_produit = re.compile(cfg["motif_rayon"]), re.compile(cfg["motif_produit"])
    base.executemany("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)",
                     [(nom, u) for u in cfg["depart"]])
    fait, limite, faits = 0, limite_fraicheur(fraicheur), set()
    while True:
        if assez and base.execute("SELECT COUNT(*) FROM fiches WHERE enseigne=?",
                                  (nom,)).fetchone()[0] >= assez:
            break
        url = prochain_rayon(base, nom, limite, faits)
        if url is None:
            break
        faits.add(url)
        page = client.html(url)
        if page:
            rayons, fiches = liens_de_rayon(page, url, rx_rayon, rx_produit,
                                            cfg.get("param_page", "page"))
            base.executemany("INSERT OR IGNORE INTO rayons VALUES(?,?,NULL)",
                             [(nom, u) for u in sorted(rayons)])
            base.executemany("INSERT OR IGNORE INTO fiches VALUES(?,?)",
                             [(nom, u) for u in sorted(fiches)])
        base.execute("UPDATE rayons SET vu_le=? WHERE enseigne=? AND url=?",
                     (maintenant(), nom, url))
        base.commit()
        fait += 1
        if fait % 20 == 0:
            n_r, n_reste = base.execute(
                "SELECT COUNT(*), SUM(vu_le IS NULL) FROM rayons WHERE enseigne=?",
                (nom,)).fetchone()
            n_f = base.execute("SELECT COUNT(*) FROM fiches WHERE enseigne=?",
                               (nom,)).fetchone()[0]
            print(f"[rayons] {n_r - (n_reste or 0)}/{n_r} pages de rayon lues, "
                  f"{n_f} fiches repérées")


def cmd_sonder(cle: str, cfg: dict, args) -> None:
    client = creer_client(cfg, args)
    try:
        print(f"== {cfg['nom']} — {cfg['base']} (mode {cfg.get('mode', 'fiches')})")
        print(f"robots.txt : {len(client.robots_txt.splitlines())} lignes, "
              f"{len(client.robots.regles)} règles applicables, "
              f"délai appliqué {client.delai:.1f} s")
        if cfg.get("mode") == "liste":
            return sonder_liste(cfg, client)
        if cfg.get("mode") == "api":
            return sonder_api(cfg, client, cle)
        if cfg.get("mode") == "offres":
            return sonder_offres(cfg, client)
        if cfg.get("motif_rayon"):
            rx_r, rx_p = re.compile(cfg["motif_rayon"]), re.compile(cfg["motif_produit"])
            depart = cfg["depart"][0]
            page = client.html(depart)
            if not page:
                print(f"Page de départ inaccessible ou interdite : {depart}")
                return
            rayons, fiches = liens_de_rayon(page, depart, rx_r, rx_p)
            print(f"Page de départ {depart} : {len(rayons)} rayons, {len(fiches)} fiches")
            exemples = sorted(fiches)
            for rayon in sorted(rayons)[:6]:
                if len(exemples) >= 3:
                    break
                p2 = client.html(rayon)
                r2, f2 = liens_de_rayon(p2, rayon, rx_r, rx_p) if p2 else (set(), set())
                suivantes = sorted(u for u in r2 if u.startswith(rayon + "?"))
                print(f"  {rayon} : {len(f2)} fiches, pages suivantes : {suivantes or 'aucune'}")
                exemples += sorted(f2)
            essai = sorted(rayons)[0] + "?page=2" if rayons else depart
            print(f"robots.txt autorise la pagination ({essai}) : "
                  f"{'oui' if client.robots.autorise(essai) else 'NON'}")
        else:
            paires = list(urls_des_sitemaps(client, cfg.get("sitemaps", [])))
            exemples = filtrer_urls_produit(paires, cfg.get("motif_produit", ""))
            print(f"URL dans les sitemaps : {len(paires)}, retenues comme fiches : "
                  f"{len(exemples)}")
            if not paires:
                print("Aucun sitemap : il faut configurer motif_rayon et depart.")
        pas = max(1, len(exemples) // 3)
        for url in exemples[::pas][:3]:
            page = client.html(url)
            print(f"\n  {url}")
            print("  ->", json.dumps(extraire(page, url), ensure_ascii=False)
                  if page else "page inaccessible")
    finally:
        client.fermer()


def cmd_tester_url(args) -> None:
    if not args.url.startswith("http"):
        sys.exit("Donne une adresse complète, par exemple https://auchan.lu/…/123-nom.html")
    racine = "{0.scheme}://{0.netloc}".format(urlparse(args.url))
    client = Client(racine, delai=args.delai, navigateur=args.navigateur,
                    ignorer_robots=args.ignorer_robots)
    try:
        page = client.html(args.url)
        print(json.dumps(extraire(page, args.url) if page else None,
                         ensure_ascii=False, indent=2))
    finally:
        client.fermer()


def collecter_direct(cle: str, cfg: dict, args) -> None:
    """Modes « liste », « api » et « offres » : les données arrivent par lots."""
    fonction = {"liste": collecter_liste, "api": collecter_api,
                "offres": collecter_offres}[cfg["mode"]]
    base = ouvrir_base(args.base)
    client = creer_client(cfg, args)
    compte = {"produits": 0, "sans_prix": 0, "rayons": 0}
    try:
        fonction(cle, cfg, client, base, args, compte)
    except Bloque as err:
        print(f"[{cle}] accès refusé par le site ({err}) : collecte interrompue.",
              file=sys.stderr)
    except KeyboardInterrupt:
        print(f"\n[{cle}] interrompu ; relance la même commande pour reprendre.")
    finally:
        client.fermer()
        base.close()
    quoi, ou = (("offres enregistrées", "catalogues") if cfg["mode"] == "offres"
                else ("produits enregistrés", "rayons"))
    print(f"[{cle}] terminé : {compte['produits']} {quoi}, "
          f"{compte['sans_prix']} sans prix, {compte['rayons']} {ou} lus, "
          f"{client.refus_robots} adresses écartées par robots.txt.")


def cmd_collecter(cle: str, cfg: dict, args) -> None:
    if cfg.get("mode") in ("liste", "api", "offres"):
        return collecter_direct(cle, cfg, args)
    base = ouvrir_base(args.base)
    client = creer_client(cfg, args)
    nom, motif = cfg["nom"], cfg.get("motif_produit", "")
    ok = sans_prix = rate = 0
    try:
        if cfg.get("motif_rayon"):
            print(f"[{cle}] étape 1/2 : parcours des rayons")
            decouvrir_rayons(client, base, cfg, args.fraicheur_rayons, args.max)
            urls = [u for (u,) in base.execute(
                "SELECT url FROM fiches WHERE enseigne=? ORDER BY rowid", (nom,))]
            pages = None
        else:
            paires = list(urls_des_sitemaps(client, cfg.get("sitemaps", [])))
            urls = filtrer_urls_produit(paires, motif) if paires else []
            pages = None if paires else urls_par_parcours(
                client, cfg.get("depart", []), args.max or 5000)
        if pages is None:
            deja = urls_recentes(base, nom, args.fraicheur)
            a_faire = [u for u in urls if u not in deja][: args.max or None]
            duree = len(a_faire) * client.delai / 3600
            print(f"[{cle}] étape 2/2 : {len(a_faire)} fiches à relever "
                  f"({len(deja)} déjà à jour), environ {duree:.1f} h")
            pages = ((u, client.html(u)) for u in a_faire)
            html_visible = True
        else:
            print(f"[{cle}] ni rayons ni sitemap : parcours du site")
            rx = re.compile(motif) if motif else None
            pages = ((u, p) for u, p in pages if rx is None or rx.search(u))
            html_visible = bool(motif)
        for i, (url, page) in enumerate(pages, 1):
            produit = extraire(page, url, html_visible) if page else None
            if produit:
                enregistrer(base, nom, produit, cfg.get("magasin", ""))
                ok += 1
                sans_prix += produit["prix"] is None
            else:
                rate += 1
            if i % 50 == 0:
                print(f"[{cle}] {i} fiches — {ok} produits, {sans_prix} sans prix, "
                      f"{rate} illisibles")
    except Bloque as err:
        print(f"[{cle}] accès refusé par le site ({err}) : collecte interrompue.",
              file=sys.stderr)
    except KeyboardInterrupt:
        print(f"\n[{cle}] interrompu ; relance la même commande pour reprendre.")
    finally:
        client.fermer()
        base.close()
    print(f"[{cle}] terminé : {ok} produits enregistrés, {sans_prix} sans prix, "
          f"{rate} fiches illisibles, {client.refus_robots} adresses écartées par robots.txt.")


def cmd_exporter(args) -> None:
    base = ouvrir_base(args.base)
    if args.offres:
        curseur = base.execute(
            "SELECT enseigne, produit, description, contenance, prix, prix_normal, promo, "
            "prix_unitaire, debut, fin, catalogue, page, source, url "
            "FROM offres ORDER BY enseigne, fin DESC, produit")
    else:
        curseur = base.execute("SELECT * FROM derniers_prix ORDER BY enseigne, nom")
    colonnes = [c[0] for c in curseur.description]
    lignes = curseur.fetchall()
    with open(args.sortie, "w", newline="", encoding="utf-8") as f:
        if args.format == "csv":
            w = csv.writer(f)
            w.writerow(colonnes)
            w.writerows(lignes)
        else:
            json.dump([dict(zip(colonnes, l)) for l in lignes], f, ensure_ascii=False, indent=1)
    print(f"{len(lignes)} lignes écrites dans {args.sortie}")


def main(argv=None) -> None:
    commun = argparse.ArgumentParser(add_help=False)
    commun.add_argument("--config", default=str(ICI / "enseignes.toml"),
                        help="fichier de configuration des enseignes")
    commun.add_argument("--base", default="produits.sqlite", help="base SQLite de sortie")
    commun.add_argument("--delai", type=float, default=2.0,
                        help="secondes entre deux requêtes (défaut : 2)")
    commun.add_argument("--magasin", help="magasin ou drive (Auchan : munsbach, "
                                          "bertrange, foetz)")
    commun.add_argument("--navigateur", action="store_true",
                        help="rend les pages avec Playwright (sites en JavaScript)")
    commun.add_argument("--ignorer-robots", action="store_true",
                        help="ne pas appliquer robots.txt (déconseillé)")

    analyseur = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sous = analyseur.add_subparsers(dest="commande", required=True)
    s = sous.add_parser("sonder", parents=[commun], help="diagnostique une enseigne")
    s.add_argument("enseigne")
    s = sous.add_parser("tester-url", parents=[commun], help="extrait une seule URL")
    s.add_argument("url")
    s = sous.add_parser("collecter", parents=[commun], help="collecte les produits")
    s.add_argument("enseigne", help="clé du fichier de configuration, ou « toutes »")
    s.add_argument("--max", type=int, default=0,
                   help="nombre maximal de fiches (0 = tout le catalogue)")
    s.add_argument("--fraicheur", type=float, default=20,
                   help="ne pas relever à nouveau une fiche vue depuis moins de N heures")
    s.add_argument("--fraicheur-rayons", type=float, default=24 * 7,
                   help="ne pas relire un rayon lu depuis moins de N heures (défaut : 7 jours)")
    s = sous.add_parser("exporter", parents=[commun],
                        help="exporte les derniers prix, ou les offres des dépliants")
    s.add_argument("--format", choices=["csv", "json"], default="csv")
    s.add_argument("--sortie", default="produits.csv")
    s.add_argument("--offres", action="store_true",
                   help="exporte les offres des dépliants (table offres) au lieu des prix")
    args = analyseur.parse_args(argv)

    if args.commande == "exporter":
        return cmd_exporter(args)
    if args.commande == "tester-url":
        return cmd_tester_url(args)
    config = charger_config(args.config, args.magasin)
    cles = list(config) if args.enseigne == "toutes" else [args.enseigne]
    for cle in cles:
        if cle not in config:
            sys.exit(f"Enseigne inconnue : {cle} (disponibles : {', '.join(config)})")
        if args.commande == "sonder":
            cmd_sonder(cle, config[cle], args)
        else:
            cmd_collecter(cle, config[cle], args)


if __name__ == "__main__":
    main()
