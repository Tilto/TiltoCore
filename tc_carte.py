"""TiltoCore — Carte publique MeshCore (map.meshcore.io) : publication, lecture des clés, signature Ed25519 et clés privées de mes nœuds.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ---------------------------------------------------------------- clés privées de mes nœuds (Ed25519)
PRIV_FILE = os.path.join(APP_DIR, "cles_privees.json")     # local seulement : jamais dans le zip ni sur GitHub
_ED_Q = 2 ** 255 - 19
_ED_L = 2 ** 252 + 27742317777372353535851937790883648493
_ED_D = -121665 * pow(121666, _ED_Q - 2, _ED_Q) % _ED_Q
_ED_I = pow(2, (_ED_Q - 1) // 4, _ED_Q)


def _ed_xrecover(y):
    xx = (y * y - 1) * pow(_ED_D * y * y + 1, _ED_Q - 2, _ED_Q)
    x = pow(xx, (_ED_Q + 3) // 8, _ED_Q)
    if (x * x - xx) % _ED_Q:
        x = x * _ED_I % _ED_Q
    return _ED_Q - x if x & 1 else x


_ED_BY = 4 * pow(5, _ED_Q - 2, _ED_Q) % _ED_Q
_ED_B = (_ed_xrecover(_ED_BY), _ED_BY, 1, _ed_xrecover(_ED_BY) * _ED_BY % _ED_Q)


def _ed_add(P, Q):
    q = _ED_Q
    a = (P[1] - P[0]) * (Q[1] - Q[0]) % q
    b = (P[1] + P[0]) * (Q[1] + Q[0]) % q
    c = 2 * P[3] * Q[3] * _ED_D % q
    d = 2 * P[2] * Q[2] % q
    e, f, g, h = b - a, d - c, d + c, b + a
    return e * f % q, g * h % q, f * g % q, e * h % q


def _ed_mul(P, n):
    R = (0, 1, 1, 0)
    while n:
        if n & 1:
            R = _ed_add(R, P)
        P = _ed_add(P, P)
        n >>= 1
    return R


def _ed_enc(P):
    zi = pow(P[2], _ED_Q - 2, _ED_Q)
    x, y = P[0] * zi % _ED_Q, P[1] * zi % _ED_Q
    return (y | ((x & 1) << 255)).to_bytes(32, "little")


def ed_expand(priv_hex):
    """Clé privée MeshCore : 64 octets (scalaire || préfixe, format exporté par MeshCore) ou graine de 32 octets.
    Renvoie (scalaire, préfixe, clé publique)."""
    import hashlib
    b = bytes.fromhex(re.sub(r"[^0-9a-fA-F]", "", priv_hex or ""))
    if len(b) == 32:
        h = bytearray(hashlib.sha512(b).digest())
        h[0] &= 248
        h[31] &= 127
        h[31] |= 64
        b = bytes(h)
    if len(b) != 64:
        raise ValueError("clé privée : 64 octets (128 caractères hexadécimaux) attendus")
    a = int.from_bytes(b[:32], "little")
    return a, b[32:], _ed_enc(_ed_mul(_ED_B, a))


def ed_sign(msg, priv_hex):
    """Signature Ed25519 avec une clé privée MeshCore (comme la librairie orlp/ed25519 du firmware)."""
    import hashlib
    a, prefix, pub = ed_expand(priv_hex)
    r = int.from_bytes(hashlib.sha512(prefix + msg).digest(), "little") % _ED_L
    R = _ed_enc(_ed_mul(_ED_B, r))
    k = int.from_bytes(hashlib.sha512(R + pub + msg).digest(), "little") % _ED_L
    return R + ((r + k * a) % _ED_L).to_bytes(32, "little")


def priv_keys_load():
    """{clé publique: {"prive": clé privée en clair, "nom"}} ; dans le fichier, la clé privée est brouillée
    (un ancien fichier en clair est brouillé à la première lecture)."""
    try:
        with open(PRIV_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
    except (OSError, ValueError):
        return {}
    if not isinstance(d, dict):
        return {}
    en_clair = False
    for v in d.values():
        if isinstance(v, dict) and v.get("prive"):
            en_clair = en_clair or not str(v["prive"]).startswith(BROUILLE_PREFIXE)
            v["prive"] = debrouiller(v["prive"])
    if en_clair:
        try:
            priv_keys_save(d)
            log.info("cles_privees.json : clés privées brouillées dans le fichier")
        except OSError:
            log.exception("cles_privees.json")
    return d


def priv_keys_save(d):
    """Enregistre les clés privées brouillées (jamais en clair dans le fichier)."""
    disk = {k: (dict(v, prive=brouiller(v.get("prive", ""))) if isinstance(v, dict) else v) for k, v in d.items()}
    ecrire_json(PRIV_FILE, disk, coupure=True, ensure_ascii=True)


def priv_key_garder(pub, prive, nom="", typ=None):
    """Garde la clé privée lue sur un module (vérifiée). Un nouveau nœud est marqué "auto" : clé gardée, mais nœud pas
    publié sur la carte tant que ce n'est pas demandé dans sa fiche. Une clé déjà enregistrée garde son choix."""
    pub, prive = pub.lower(), prive.lower()
    if ed_expand(prive)[2].hex() != pub:
        raise ValueError("la clé privée lue ne correspond pas à la clé publique du module")
    d = priv_keys_load()
    if not d and os.path.exists(PRIV_FILE) and os.path.getsize(PRIV_FILE) > 4:
        raise ValueError("cles_privees.json est illisible : clé pas ajoutée, pour ne pas écraser les autres")
    e = dict(d.get(pub) or {"auto": True}, prive=prive)
    if nom or not e.get("nom"):
        e["nom"] = nom or "module"
    if typ:
        e["type"] = typ
    d[pub] = e
    priv_keys_save(d)


def priv_keys_carte():
    """Clés privées des nœuds à publier sur la carte (pas celles gardées automatiquement)."""
    return {k: v for k, v in priv_keys_load().items() if not v.get("auto")}


def make_advert(priv_hex, name, typ, lat=None, lon=None, ts=None):
    """Annonce (advert) signée, au format radio MeshCore : 0x11 (flood, annonce), chemin vide, puis
    clé publique, date, signature et données (type, position, nom). Renvoie les octets du paquet."""
    import struct
    _, _, pub = ed_expand(priv_hex)
    flags = (int(typ) if typ in (1, 2, 3, 4) else 2)
    app = b""
    if lat is not None and lon is not None and (lat or lon):
        flags |= 0x10
        app += struct.pack("<ii", int(round(float(lat) * 1e6)), int(round(float(lon) * 1e6)))
    nm = (name or "").encode("utf-8")
    room = 31 - len(app)
    while len(nm) > room:                       # 32 octets de données au plus
        nm = nm[:-1]
    if nm:
        flags |= 0x80
        try:
            nm.decode("utf-8")
        except UnicodeDecodeError:
            nm = nm[:-1]
    app = bytes([flags]) + app + nm
    tsb = struct.pack("<I", int(ts or time.time()))
    sig = ed_sign(pub + tsb + app, priv_hex)
    return bytes([0x11, 0x00]) + pub + tsb + sig + app


def map_upload(advert_packet, priv_hex, params):
    """Envoie une annonce à la carte publique, la demande étant signée avec la clé privée donnée."""
    import hashlib
    _, _, pub = ed_expand(priv_hex)
    data = json.dumps({"params": params, "links": ["meshcore://" + advert_packet.hex()]}, separators=(",", ":"))
    sig = ed_sign(hashlib.sha256(data.encode("utf-8")).digest(), priv_hex)
    body = json.dumps({"data": data, "signature": sig.hex(), "publicKey": pub.hex()}).encode("utf-8")
    req = urllib.request.Request(MAP_UPLOAD_API, data=body, method="POST",
                                 headers={"User-Agent": "TiltoCore", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            code, txt = r.status, r.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as he:
        code, txt = he.code, he.read().decode("utf-8", "replace")
    try:
        res = json.loads(txt)
    except ValueError:
        res = {"error": txt[:120]}
    if code == 200 and "error" not in res:
        return "publié"
    if res.get("code") == "ERR_ADVERT_DUPLICATE":
        return "déjà à jour sur la carte"
    return f"refusé : {res.get('error', '?')} ({res.get('code', code)})"


def map_node(key):
    """Fiche d'un nœud sur la carte publique (dernière annonce connue) ou None s'il n'y est pas."""
    req = urllib.request.Request(f"https://map.meshcore.io/api/v1/nodes/{key}", headers={"User-Agent": "TiltoCore"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        if he.code == 404:
            return None
        raise


def iso_epoch(s):
    """« 2026-12-20T21:17:43.000Z » → secondes depuis 1970 (UTC)."""
    try:
        return datetime.datetime.strptime(s[:19], "%Y-%m-%dT%H:%M:%S").replace(
            tzinfo=datetime.timezone.utc).timestamp()
    except (TypeError, ValueError):
        return 0


MAP_API = "https://map.meshcore.io/api/v1/nodes"
MAP_UPLOAD_API = "https://map.meshcore.io/api/v1/uploader/node"


# ---------------------------------------------------------------- relais inconnus (identifiant court sans nom)
ANALYSEUR = "https://analyzer.on8ar.eu"        # CoreScope d'ON8AR : les nœuds entendus par les observateurs belges
PORTEE_KM = 150                                # un relais plus loin de ses voisins de chemin n'est pas le bon


def id_cherchable(h):
    """Identifiant d'au moins 2 octets : un seul octet correspond à trop de nœuds."""
    return isinstance(h, str) and 4 <= len(h) < 64 and len(h) % 2 == 0 and all(c in "0123456789abcdef" for c in h.lower())


def analyseur_json(chemin, timeout=20):
    req = urllib.request.Request(ANALYSEUR + chemin, headers={"User-Agent": "TiltoCore"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return json.loads(r.read(4 << 20).decode("utf-8"))


def analyseur_relais(ids):
    """Relais connus de l'analyseur pour ces identifiants : {id: (sûr, [{cle, nom, lat, lon}])}."""
    out, ids = {}, [h.lower() for h in ids]
    for i in range(0, len(ids), 40):
        d = analyseur_json("/api/resolve-hops?hops=" + ",".join(ids[i:i + 40]))
        for h, x in (d.get("resolved") or {}).items():
            c = [{"cle": str(y.get("pubkey") or "").lower(), "nom": str(y.get("name") or ""), "lat": y.get("lat"),
                  "lon": y.get("lon")} for y in (x or {}).get("candidates") or []]
            out[h] = ((x or {}).get("confidence") == "unique_prefix",
                      [y for y in c if len(y["cle"]) == 64 and y["cle"].startswith(h) and y["nom"]])
    return out


def choisir_relais(cands, voisins, sur):
    """Le bon relais parmi ceux qui ont cet identifiant, ou None. `voisins` : positions connues des relais d'avant et
    d'après dans les chemins. Seul candidat annoncé sûr : gardé, sauf s'il est bien trop loin d'eux. Sinon, il doit
    être le seul à leur portée (un autre sans position laisse le doute)."""
    def loin(c):
        if not voisins or not c.get("lat") or not c.get("lon"):
            return None
        return min(distance_km((float(c["lat"]), float(c["lon"])), v) for v in voisins) > PORTEE_KM
    reste = [c for c in cands if loin(c) is not True]
    if len(reste) != 1:
        return None
    return reste[0] if (sur and len(cands) == 1) or loin(reste[0]) is False else None


def enregistrer_relais(nb, c, source):
    """Ajoute aux voisins un relais trouvé ailleurs que par la radio (source « on8ar » ou « carte »)."""
    with nb.lock:
        n = nb._node(c["cle"], c["nom"])
        if n.get("type") is None:
            n["type"] = c.get("type") or 2
        if c.get("lat") and c.get("lon") and not n.get("lat"):
            n["lat"], n["lon"] = float(c["lat"]), float(c["lon"])
        if source not in n.setdefault("sources", []):
            n["sources"].append(source)
    log.info("Relais %s trouvé (%s) : %s", c["cle"][:8], source, c["nom"])


def relais_inconnus(nb, chemins):
    """Identifiants (2 octets ou plus) sans nœud connu dans ces chemins : {id: [positions des relais voisins]}."""
    with nb.lock:
        nds = [(n["cle"].lower(), n) for n in nb.nodes.values() if n.get("cle")]
    vus = {}

    def qui(h):
        if h not in vus:
            vus[h] = [n for k, n in nds if k.startswith(h)]
        return vus[h]
    out = {}
    for ch in chemins:
        ch = [str(h).lower() for h in ch or []]
        for i, h in enumerate(ch):
            if not id_cherchable(h) or qui(h):
                continue
            pos = out.setdefault(h, [])
            for v in ch[max(0, i - 1):i] + ch[i + 1:i + 2]:
                q = qui(v) if id_cherchable(v) else []
                if len(q) == 1 and q[0].get("lat") and q[0].get("lon"):
                    p = (float(q[0]["lat"]), float(q[0]["lon"]))
                    if p not in pos:
                        pos.append(p)
    return out


CARTE_RELAIS = os.path.join(APP_DIR, "carte_relais.json.gz")      # répéteurs et room servers de la carte MeshCore (copie locale)


def carte_relais_age():
    """Âge en heures de la copie locale de la carte, ou None si elle n'existe pas."""
    try:
        return (time.time() - os.path.getmtime(CARTE_RELAIS)) / 3600
    except OSError:
        return None


def carte_relais_ecrire(lst):
    import gzip
    tmp = CARTE_RELAIS + ".tmp"
    with gzip.open(tmp, "wt", encoding="utf-8") as f:
        json.dump(lst, f, ensure_ascii=False, separators=(",", ":"))
    os.replace(tmp, CARTE_RELAIS)


def carte_relais(ids):
    """Relais de la copie locale de la carte dont la clé commence par ces identifiants : {id: [{cle, nom, lat, lon, type}]}."""
    import gzip
    out, pre = {}, tuple(ids)
    if not pre or carte_relais_age() is None:
        return out
    with gzip.open(CARTE_RELAIS, "rt", encoding="utf-8") as f:
        lst = json.load(f)
    for cle, nom, lat, lon, typ in lst:
        if cle.startswith(pre):
            for h in pre:
                if cle.startswith(h):
                    out.setdefault(h, []).append({"cle": cle, "nom": nom, "lat": lat, "lon": lon, "type": typ})
    return out


def a_portee(c, voisins):
    """Relais à portée d'un de ses voisins de chemin (position connue des deux côtés)."""
    return bool(voisins and c.get("lat") and c.get("lon")) and min(
        distance_km((float(c["lat"]), float(c["lon"])), v) for v in voisins) <= PORTEE_KM


def chercher_relais(nb, chemins, maxi=200, on8ar=True, carte=True):
    """Cherche les relais inconnus de ces chemins dans les sources permises, l'une après l'autre : autres compagnons et
    journaux radio, copie locale de la carte officielle MeshCore, analyseur d'ON8AR. Enregistre les sûrs.
    Renvoie ({id: (nom, source)}, {id: ([noms possibles], source)}, [sources qui n'ont pas répondu])."""
    trouves, possibles, pannes = {}, {}, []
    for h in list(relais_inconnus(nb, chemins)):
        if nb.link_prefix(h):
            trouves[h] = ((nb.names_for(h) or [h])[0], "autre compagnon")
    if carte:
        inc = relais_inconnus(nb, chemins)
        try:
            rep = carte_relais(inc) if inc else {}
        except (OSError, ValueError) as e:
            log.warning("Copie de la carte MeshCore illisible : %s", e)
            rep = {}
        for h, cands in rep.items():
            c = choisir_relais(cands, inc[h], False)
            pres = [x["nom"] for x in cands if a_portee(x, inc[h])]
            if c:
                enregistrer_relais(nb, c, "carte")
                trouves[h] = (c["nom"], SOURCES_WEB["carte"])
            elif pres:
                possibles[h] = (pres, SOURCES_WEB["carte"])
    inc = relais_inconnus(nb, chemins)           # les relais tout juste trouvés servent de voisins aux suivants
    if inc and on8ar:
        ids = list(inc)[:maxi]
        try:
            rep = analyseur_relais(ids)
        except Exception as e:
            log.info("Relais inconnus : analyzer.on8ar.eu ne répond pas (%s)", e)
            rep = {}
            pannes.append("on8ar")
        for h, (sur, cands) in rep.items():
            c = choisir_relais(cands, inc.get(h) or [], sur)
            if c:
                try:                             # répéteur ou room server ? sans réponse : répéteur
                    role = (analyseur_json(f"/api/nodes/{c['cle']}", 10).get("node") or {}).get("role") if len(ids) < 10 else ""
                    c["type"] = {"room": 3}.get(role, 2)
                except Exception as e:
                    log.debug("Rôle de %s : %s", c["cle"][:8], e)
                enregistrer_relais(nb, c, "on8ar")
                trouves[h] = (c["nom"], SOURCES_WEB["on8ar"])
                possibles.pop(h, None)
            elif cands:
                possibles.setdefault(h, ([x["nom"] for x in cands], SOURCES_WEB["on8ar"]))
    if trouves:
        nb.save(force=True)
    return trouves, possibles, pannes


def map_nodes_stream(wanted, timeout=60, progress=None, ids=(), relais=None):
    """Lit la liste publique des nœuds de la carte MeshCore (~60 Mo, ~80 000 nœuds) objet par objet, sans tout
    charger en mémoire, et ne garde que ceux dont le nom réduit (name_norm) est dans `wanted` ou dont la clé commence
    par un des identifiants `ids`. `relais` : liste remplie avec tous les répéteurs et room servers."""
    ids = tuple(ids)
    import codecs
    req = urllib.request.Request(MAP_API, headers={"User-Agent": "TiltoCore"})
    dec, raw = codecs.getincrementaldecoder("utf-8")(), json.JSONDecoder()
    found, txt, total, step = [], "", 0, 8 << 20
    with urllib.request.urlopen(req, timeout=timeout) as r:
        while True:
            chunk = r.read(1 << 18)
            if not chunk:
                break
            total += len(chunk)
            if progress and total >= step:
                step += 8 << 20
                progress(total)
            txt += dec.decode(chunk)
            pos, n = 0, len(txt)
            while True:
                while pos < n and txt[pos] in " \t\r\n,[]":
                    pos += 1
                if pos >= n:
                    break
                try:
                    o, end = raw.raw_decode(txt, pos)
                except ValueError:
                    break                        # objet incomplet : on attend la suite
                pos = end
                if relais is not None and isinstance(o, dict) and o.get("type") in (2, 3) and o.get("adv_name") \
                        and len(str(o.get("public_key"))) == 64:
                    relais.append([o["public_key"].lower(), o["adv_name"], o.get("adv_lat"), o.get("adv_lon"), o["type"]])
                if isinstance(o, dict) and o.get("public_key") and (name_norm(o.get("adv_name")) in wanted or (
                        ids and str(o["public_key"]).lower().startswith(ids))):
                    found.append(o)
            txt = txt[pos:]
    return found, total


def sync_map_keys(nb, ref=None, progress=None, chemins=()):
    """Fiches connues seulement par leur nom : clé publique cherchée sur la carte publique MeshCore.
    Rattache seulement si le nom correspond à un seul nœud de la carte (ou, s'il y en a plusieurs, à un seul
    près de chez nous). Renvoie (trouvées, cherchées, octets lus)."""
    with nb.lock:
        names = [k[4:] for k in nb.nodes if k.startswith("nom:")]
    want = {}
    for nm in names:
        nn = name_norm(nm)
        if len(nn) >= 3:
            want.setdefault(nn, []).append(nm)
    inc = relais_inconnus(nb, chemins)
    tous = []
    found, total = map_nodes_stream(set(want), progress=progress, ids=inc, relais=tous)
    if tous:                                     # copie locale : chaque chemin ouvert peut ensuite y chercher, sans Internet
        carte_relais_ecrire(tous)
    relies = 0
    for h, pos in inc.items():                   # relais inconnus des chemins : seulement à portée de leurs voisins
        c = choisir_relais([{"cle": o["public_key"].lower(), "nom": o.get("adv_name") or "", "lat": o.get("adv_lat"),
                             "lon": o.get("adv_lon"), "type": o["type"]} for o in found
                            if o["public_key"].lower().startswith(h) and o.get("type") in (2, 3)
                            and len(o["public_key"]) == 64 and o.get("adv_name")], pos, False)
        if c:
            enregistrer_relais(nb, c, "carte")
            relies += 1
    found = [o for o in found if name_norm(o.get("adv_name")) in want]
    by = {}
    for o in found:
        by.setdefault(name_norm(o["adv_name"]), []).append(o)
    ok = 0
    for nn, cands in by.items():
        for nm in want.get(nn, []):
            exact = [o for o in cands if o["adv_name"] == nm]
            pool = exact or cands
            if len(pool) > 1 and ref:            # plusieurs nœuds de ce nom : le seul à moins de 150 km
                near = [o for o in pool if o.get("adv_lat") and o.get("adv_lon")
                        and distance_km(ref, (o["adv_lat"], o["adv_lon"])) < 150]
                pool = near
            if len(pool) != 1:
                if len(pool) > 1:
                    log.info("Carte MeshCore : « %s » ambigu (%d nœuds), pas rattaché", nm, len(pool))
                continue
            o = pool[0]
            key = o["public_key"].lower()
            if len(key) != 64:
                continue
            with nb.lock:
                if ("nom:" + nm) not in nb.nodes:
                    continue
                if key in nb.nodes:
                    n = nb.nodes[key]
                    nb._absorb("nom:" + nm, n)
                else:
                    n = nb._node(key, nm)
                if n.get("type") is None and o.get("type") in (1, 2, 3, 4):
                    n["type"] = o["type"]
                if not n.get("lat") and o.get("adv_lat") and o.get("adv_lon"):
                    n["lat"], n["lon"] = o["adv_lat"], o["adv_lon"]
                if "carte" not in n.setdefault("sources", []):
                    n["sources"].append("carte")
                ok += 1
                log.info("Carte MeshCore : « %s » → clé %s", nm, key[:8])
    if ok or relies:
        nb.save(force=True)
    return ok + relies, len(names) + len(inc), total
