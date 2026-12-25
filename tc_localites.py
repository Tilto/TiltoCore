"""TiltoCore — Localités (table UN/LOCODE hors ligne) : d'après le nom PAYS-CODE-… et la position GPS.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.11.4 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ---------------------------------------------------------------- localités (UN/LOCODE, hors ligne)
LOCALITES = None
LIEU_CODE_RX = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2})-([A-Za-z0-9]{3})(?=[-_.\s)\]]|$)")
PAYS = {"BE": "Belgique", "NL": "Pays-Bas", "LU": "Luxembourg", "FR": "France", "DE": "Allemagne"}


def localites():
    """Table des localités (UN/LOCODE : Belgique, Pays-Bas, Luxembourg, régions voisines de France et
    d'Allemagne) : ({"BE-HRS": (nom, lat, lon)}, [(lat, lon, pays, nom)])."""
    global LOCALITES
    if LOCALITES is None:
        import gzip
        codes, pts = {}, []
        if not os.path.exists(os.path.join(APP_DIR, "localites.json.gz")):
            fetch_data_file("localites.json.gz")
        try:
            with gzip.open(os.path.join(APP_DIR, "localites.json.gz"), "rt", encoding="utf-8") as fh:
                for e in json.load(fh):
                    cc, code, nm, la, lo = e[:5]
                    codes.setdefault(f"{cc}-{code}", (nm, la, lo))
                    if la is not None and len(e) < 6:       # sans les terminaux, ports, aéroports
                        pts.append((la, lo, cc, nm))
        except (OSError, ValueError) as ex:
            log.warning("Table des localités illisible : %s", ex)
        LOCALITES = (codes, pts)
    return LOCALITES


def lieu_proche(lat, lon):
    """Localité la plus proche d'une position : (pays, nom, km) ou None (calcul local, sans service)."""
    try:
        lat, lon = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not (lat or lon):
        return None
    best = None
    for la, lo, cc, nm in localites()[1]:
        if abs(la - lat) > 0.4 or abs(lo - lon) > 0.6:
            continue
        d = distance_km((lat, lon), (la, lo))
        if best is None or d < best[2]:
            best = (cc, nm, d)
    return best


def lieu_du_nom(app, name):
    """Localité d'après la norme de nommage « PAYS-CODE-… » (ex. BE-HRS-EP.tchs.be = Herstal) :
    (clé « BE-HRS », nom, lat, lon, corrigé) ou None."""
    for m in LIEU_CODE_RX.finditer(name or ""):
        key = f"{m.group(1)}-{m.group(2)}".upper()
        if key[:2] not in PAYS:
            continue
        perso = (app.cfg.get("codes_lieux") or {}).get(key)
        if perso:
            return key, perso, None, None, True
        hit = localites()[0].get(key)
        if hit:
            return key, hit[0], hit[1], hit[2], False
        return key, None, None, None, False
    return None


def pays_maison(app, ref):
    """Pays de l'utilisateur (d'après sa position de référence), pour ne pas répéter « Belgique »."""
    if not getattr(app, "_pays_maison", None):
        p = lieu_proche(*ref) if ref else None
        app._pays_maison = p[0] if p else "BE"
    return app._pays_maison


def nom_lieu(app, ref, cc, nm):
    return nm if cc == pays_maison(app, ref) else f"{nm} ({PAYS.get(cc, cc)})"
