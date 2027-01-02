"""TiltoCore — Voisins : les nœuds entendus par le compagnon (annonces, relais, contacts, messages), enregistrés
dans voisins.json.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


NB_FILE = os.path.join(APP_DIR, "voisins.json")
NODE_TYPES = {1: "compagnon", 2: "répéteur", 3: "salon", 4: "capteur"}


LPP_FR = {   # type Cayenne LPP -> (nom affiché, unité)
    "temperature": ("température", "°C"), "voltage": ("tension", "V"), "current": ("courant", "A"),
    "power": ("puissance", "W"), "energy": ("énergie", "kWh"), "humidity": ("humidité", "%"),
    "barometer": ("pression", "hPa"), "pressure": ("pression", "hPa"), "altitude": ("altitude", "m"),
    "illuminance": ("luminosité", "lux"), "luminosity": ("luminosité", "lux"), "percentage": ("niveau", "%"),
    "distance": ("distance", "m"), "frequency": ("fréquence", "Hz"), "direction": ("direction", "°"),
    "concentration": ("concentration", "ppm"), "analog_input": ("entrée analogique", ""),
    "digital_input": ("entrée numérique", ""), "presence": ("présence", ""),
}


def lpp_text(x, with_channel=False):
    """Mesure d'un capteur avec son unité, ex. « température 21.5 °C »."""
    typ = str(x.get("type", "?"))
    name, unit = LPP_FR.get(typ, (typ, ""))
    v = x.get("value")
    if isinstance(v, dict):                       # ex. GPS : {latitude, longitude, altitude}
        val = ", ".join(f"{k} {w}" for k, w in v.items())
    elif isinstance(v, float):
        val = f"{v:g}"
    else:
        val = str(v)
    txt = f"{name} {val}{(' ' + unit) if unit else ''}"
    return f"Canal {x.get('channel')} : {txt}" if with_channel else txt


def name_norm(s):
    """Nom réduit à ses lettres et chiffres (sans émojis, espaces ni ponctuation), en minuscules."""
    return "".join(c for c in (s or "").lower() if c.isalnum())


SOURCES_WEB = {"on8ar": "ON8AR", "carte": "MeshCore"}      # noms courts affichés


def source_texte(s):
    """Source d'une fiche, en clair : écoute radio ou recherche web."""
    if s in SOURCES_WEB:
        return f"{SOURCES_WEB[s]} (recherche web)"
    return {"annonce": "annonce (écoute radio)", "message": "message (écoute radio)",
            "contact": "contact du compagnon"}.get(s, s)


def entendu(n):
    """Nœud entendu par ce compagnon (annonce, message, contact) ou ajouté à la main ; faux s'il vient seulement du web ou
    d'un autre compagnon."""
    ss = n.get("sources") or []
    return not ss or any(s not in SOURCES_WEB and not s.startswith("repris") for s in ss)


def origine(n):
    """Meilleure source d'un nœud, en deux ou trois mots : ce qui est entendu passe avant le web."""
    ss = n.get("sources") or []
    if "annonce" in ss or "message" in ss:
        return "écoute radio"
    if "contact" in ss:
        return "contact du compagnon"
    web = next((SOURCES_WEB[s] for s in ss if s in SOURCES_WEB), None)
    if web:
        return web
    return "autre compagnon" if any(s.startswith("repris") for s in ss) else (ss[0] if ss else "")


class Neighbours:
    """Nœuds entendus par le module (annonces, paquets relayés, contacts, messages)."""
    JOURS_DIRECTS = 30       # réglage arch_directs_jours (0 = jamais oubliés)
    A_LA_MAIN = "ajouté à la main"      # source d'un nœud ajouté par QR code, lien ou clé

    def __init__(self, hash_bytes=2):
        self.hb = max(1, min(3, int(hash_bytes or 2)))
        self.lock = threading.RLock()
        self.nodes = {}      # id -> infos (id = clé publique hex, ou "nom:<nom>")
        self.direct = {}     # identifiant court (préfixe hex) -> infos radio du voisin direct
        self.since = datetime.datetime.now().strftime(DT_FMT)
        self.packets = 0
        self._last_save = 0
        try:
            with open(NB_FILE, encoding="utf-8") as f:
                d = json.load(f)
            self.nodes = d.get("noeuds", {})
            # ne garde que les identifiants à la bonne taille (les autres seront recréés), entendus par la radio
            self.direct = {k: v for k, v in d.get("voisins_directs", {}).items()
                           if (k.startswith("nom:") or len(k) == 2 * self.hb) and v.get("paquets")}
            self.since = d.get("depuis", self.since)
        except Exception:
            pass
        self.merge_named()

    def keyed_for_name(self, name):
        """Nœud À CLÉ correspondant à un nom vu dans un message de canal : nom actuel, ancien nom, ou même
        nom aux émojis / espaces / ponctuation près (s'il n'y en a qu'un)."""
        if not name:
            return None
        keyed = [v for k, v in self.nodes.items() if v.get("cle") and not k.startswith("nom:")]
        for v in keyed:
            if v.get("nom") == name:
                return v
        for v in keyed:
            if name in (v.get("anciens_noms") or []) or name in (v.get("noms_rapproches") or []):
                return v
        nn = name_norm(name)
        if len(nn) >= 4:
            hits = [v for v in keyed if name_norm(v.get("nom")) == nn
                    or any(name_norm(o) == nn for o in v.get("anciens_noms") or [])]
            if len(hits) == 1:
                return hits[0]
        return None

    def _absorb(self, nk, n):
        """Fusionne la fiche « nom:… » (sans clé) dans le nœud à clé n."""
        o = self.nodes.pop(nk, None)
        if not o or o is n:
            return
        if o.get("premiere") and o["premiere"] < n.get("premiere", "9"):
            n["premiere"] = o["premiere"]
        if o.get("derniere", "") > n.get("derniere", ""):
            n["derniere"] = o["derniere"]
        n["paquets"] = n.get("paquets", 0) + o.get("paquets", 0)
        for src in o.get("sources", []):
            if src not in n.setdefault("sources", []):
                n["sources"].append(src)
        old = nk[4:]
        if old != n.get("nom") and old not in (n.get("anciens_noms") or []):
            rp = n.setdefault("noms_rapproches", [])   # rapproché d'après le nom : séparable plus tard
            if old not in rp:
                rp.append(old)
        for f in ("note", "sauts", "sauts_min", "snr"):
            if f in o and f not in n:
                n[f] = o[f]
        log.info("Nœud %s : fiche « %s » (sans clé) fusionnée", (n.get("cle") or "")[:8], old)

    def merge_named(self):
        """Au chargement : rattache aux nœuds à clé les fiches connues seulement par un nom (messages de canaux)
        qui leur correspondent (ancien nom, émojis différents…)."""
        with self.lock:
            n_ok = 0
            for nk in [k for k in self.nodes if k.startswith("nom:")]:
                v = self.keyed_for_name(nk[4:])
                if v is not None:
                    self._absorb(nk, v)
                    n_ok += 1
        if n_ok:
            self.save(force=True)

    # ---------------------------------------------------------- stockage
    def save(self, force=False):
        if not force and time.time() - self._last_save < 30:
            return
        self._last_save = time.time()
        with self.lock:
            data = {"depuis": self.since, "noeuds": self.nodes, "voisins_directs": self.direct}
            try:
                ecrire_json(NB_FILE, data)
            except Exception:
                log.exception("Sauvegarde voisins")

    def limite_directs(self):
        """Date sous laquelle un voisin direct est oublié ("" = jamais)."""
        j = self.JOURS_DIRECTS
        return (datetime.datetime.now() - datetime.timedelta(days=j)).strftime(DT_FMT) if j > 0 else ""

    def purge_directs(self):
        """Oublie les voisins directs non entendus depuis JOURS_DIRECTS jours ; leurs fiches restent dans les nœuds entendus."""
        lim = self.limite_directs()
        with self.lock:
            faux = [k for k, d in self.direct.items() if not d.get("paquets")]       # jamais entendus par la radio
            for k in faux:
                del self.direct[k]
            old = [k for k, d in self.direct.items() if d.get("derniere") and d["derniere"] < lim]
            for k in old:
                del self.direct[k]
        if faux:
            self.save(force=True)
            log.info("%d faux voisin(s) direct(s) retiré(s) : jamais entendus sans relais", len(faux))
        if old:
            self.save(force=True)
            log.info("%d voisin(s) direct(s) oublié(s) (pas entendus depuis %s jours)", len(old), self.JOURS_DIRECTS)
        return len(old)

    def oublier(self, k):
        """Retire un nœud à la demande, et son voisin direct si aucun autre nœud n'a le même identifiant court."""
        with self.lock:
            n = self.nodes.pop(k, None)
            if n is None:
                return False
            cle, nom = n.get("cle") or "", n.get("nom")
            for d in list(self.direct):
                if d == "nom:" + (nom or "") or (cle and cle.startswith(d) and not any(
                        (o.get("cle") or "").startswith(d) for o in self.nodes.values())):
                    del self.direct[d]
        self.save(force=True)
        log.info("Nœud supprimé de la liste : %s (%s)", nom or "?", cle[:8] or "sans clé")
        return True

    def a_garder(self, k, n, extraits):
        """Vrai si ce nœud ne doit pas être oublié : ajouté à la main, avec une note, ou présent dans les modules extraits."""
        if self.A_LA_MAIN in n.get("sources", []):
            return True
        cle = (n.get("cle") or "").lower()
        return bool((cle and cle in extraits) or has_note(cle or None, None if cle else k, n.get("nom"))
                    or any(has_note(None, None, o) for o in n.get("anciens_noms") or []))

    def snapshot(self):
        with self.lock:
            return (json.loads(json.dumps(self.nodes)), json.loads(json.dumps(self.direct)),
                    self.since, self.packets)

    # ---------------------------------------------------------- outils
    def _node(self, key=None, name=None):
        """Retrouve (ou crée) un nœud par clé publique, sinon par nom."""
        if key:
            n = self.nodes.get(key)
            if n is None and name:          # un nœud connu seulement par son nom ?
                old = self.nodes.pop("nom:" + name, None)
                n = old or {}
                for v in self.nodes.values():      # ce nom avait été rapproché d'un AUTRE nœud : on sépare
                    rp = v.get("noms_rapproches") or []
                    if name in rp and v.get("cle") != key:
                        rp.remove(name)
                        log.info("Nom « %s » : c'est un autre nœud (%s), plus rattaché à %s",
                                 name, key[:8], v.get("nom"))
            if n is None:
                n = {}
            self.nodes[key] = n
            n["cle"] = key
        else:
            n = self.keyed_for_name(name) or self.nodes.get("nom:" + name)
            if n is None:
                n = next((v for v in self.nodes.values() if v.get("nom") == name), None)
            if n is None:
                n = self.nodes.setdefault("nom:" + name, {})
            if n.get("cle"):
                return n                       # nom d'un message : ne pas renommer le nœud à clé
        if name:
            old = n.get("nom")
            if key and old and old != name:            # même clé, nouveau nom : on garde l'ancien
                an = n.setdefault("anciens_noms", [])
                if old not in an:
                    an.append(old)
                if name in an:
                    an.remove(name)
                log.info("Nœud %s renommé : %s → %s", key[:8], old, name)
            if key and self.nodes.get("nom:" + name) is not None and self.nodes.get("nom:" + name) is not n:
                self._absorb("nom:" + name, n)         # était connu seulement par son nom : fusion
            n["nom"] = name
        n.setdefault("premiere", datetime.datetime.now().strftime(DT_FMT))
        n.setdefault("sources", [])
        return n

    # ---------------------------------------------------------- jonction avec les autres modules
    def import_foreign(self, it):
        """Reprend dans ce module un nœud trouvé ailleurs (clé, nom, type, position). Renvoie la clé."""
        with self.lock:
            n = self._node(it["cle"], it["nom"] or None)
            if it.get("type") is not None and n.get("type") is None:
                n["type"] = it["type"]
            if it.get("lat") and it.get("lon") and not n.get("lat"):
                n["lat"], n["lon"] = it["lat"], it["lon"]
            src = f"repris du module {it['module']}"
            if src not in n.setdefault("sources", []):
                n["sources"].append(src)
        log.info("Nœud %s (%s) relié automatiquement (trouvé dans %s, %s)", it["nom"] or "?", it["cle"][:8],
                 it["module"], it["source"])
        return it["cle"]

    def link_name(self, name):
        """Nœud connu ici seulement par son nom : si un autre module / journal radio connaît UNE clé
        pour ce nom, on le relie. Renvoie la clé ou None."""
        if not name or name == "?":
            return None
        found = [it for it in foreign_lookup(name=name) if it["cle"]]
        return self.import_foreign(found[0]) if len(found) == 1 else None

    def link_prefix(self, hid):
        """Identifiant de relais inconnu ici : si UNE seule clé ailleurs commence par cet ID, on la reprend."""
        hid = (hid or "").lower()
        if len(hid) < 4 or any(c not in "0123456789abcdef" for c in hid):
            return None
        with self.lock:
            if any(n.get("cle", "").startswith(hid) for n in self.nodes.values()):
                return None
        found = [it for it in foreign_lookup(prefix=hid) if it["cle"]]
        return self.import_foreign(found[0]) if len(found) == 1 else None

    def auto_link(self):
        """Relie tous les nœuds sans clé (et voisins directs inconnus) trouvés ailleurs. Renvoie le nombre."""
        with self.lock:
            names = [n.get("nom") for k, n in self.nodes.items() if k.startswith("nom:")]
            ids = [k for k in self.direct if not k.startswith("nom:")]
        done = 0
        for nm in names:
            try:
                done += bool(self.link_name(nm))
            except Exception:
                log.exception("Jonction %s", nm)
        for h in ids:
            try:
                done += bool(self.link_prefix(h))
            except Exception:
                log.exception("Jonction %s", h)
        if done:
            self.save(force=True)
        return done

    @staticmethod
    def _seen(n, source, hops=None, snr=None, rssi=None):
        now = datetime.datetime.now().strftime(DT_FMT)
        n["derniere"] = now
        n["paquets"] = n.get("paquets", 0) + 1
        if source not in n["sources"]:
            n["sources"].append(source)
        if hops is not None and hops >= 0:
            n["sauts"] = hops
            n["sauts_min"] = min(hops, n.get("sauts_min", hops))
        if snr is not None:
            n["snr"] = snr
        if rssi is not None:
            n["rssi"] = rssi

    def _direct_seen(self, prefix, snr, rssi, name=None):
        now = datetime.datetime.now().strftime(DT_FMT)
        d = self.direct.setdefault(prefix, {"id": prefix, "premiere": now, "paquets": 0, "snr_total": 0.0,
                                            "snr_nb": 0})
        d["derniere"] = now
        d["paquets"] += 1
        if snr is not None:
            d["snr"] = snr
            d["snr_total"] += snr
            d["snr_nb"] += 1
        if rssi is not None:
            d["rssi"] = rssi
        if name:
            d["nom"] = name

    def alias_map(self):
        """{nom en minuscules: nom actuel} pour les nœuds renommés (même clé publique)."""
        out = {}
        with self.lock:
            for n in self.nodes.values():
                if n.get("cle") and n.get("anciens_noms") and n.get("nom"):
                    for a in n["anciens_noms"]:
                        out[a.lower()] = n["nom"]
        return out

    def old_names(self, name):
        with self.lock:
            for n in self.nodes.values():
                if n.get("nom") == name and n.get("anciens_noms"):
                    return list(n["anciens_noms"])
        return []

    def names_for(self, prefix):
        """Noms des nœuds dont la clé publique commence par ce préfixe."""
        if prefix.startswith("nom:"):
            return [prefix[4:]]
        out = [n for n in list(self.nodes.values()) if n.get("cle", "").startswith(prefix)]
        if len(out) > 1:
            out.sort(key=self.rang)
        return list(dict.fromkeys(n.get("nom") or n["cle"][:8] for n in out))

    def rang(self, n):
        """Ordre des nœuds qui partagent un identifiant court, le plus probable d'abord : voisin direct déjà reconnu
        par un identifiant plus long (le plus reçu), puis le moins de sauts, puis le plus entendu, puis le nom."""
        cle = n.get("cle") or ""
        # l'identifiant d'un octet ne départage pas : il correspond à tous
        directs = sum(d.get("paquets") or 0 for i, d in list(self.direct.items()) if len(i) >= 4 and cle.startswith(i))
        sauts = n.get("sauts_min")
        return (-directs, 99 if sauts is None else sauts, -(n.get("paquets") or 0), (n.get("nom") or cle).lower())

    def types_for(self, prefix):
        return sorted({NODE_TYPES.get(n.get("type"), "") for n in self.nodes.values()
                       if n.get("cle", "").startswith(prefix) and n.get("type")})

    # ---------------------------------------------------------- événements
    def on_rx(self, p):
        """Paquet radio brut reçu par le module (RX_LOG_DATA)."""
        snr, rssi = p.get("snr"), p.get("rssi")
        hops = p.get("path_len")
        hs = p.get("path_hash_size") or 1
        path = p.get("path") or ""
        flood = p.get("route_type") in (0, 1)
        with self.lock:
            self.packets += 1
            # le dernier répéteur d'un paquet relayé est un voisin direct
            if flood and hops and len(path) >= 2 * hs:
                self._direct_seen(path[-2 * hs:], snr, rssi)
                if hs != self.hb:
                    log.info("Chemin reçu avec des identifiants de %d octet(s) (réglage : %d)", hs, self.hb)
            if p.get("payload_type") == 4 and p.get("adv_key"):          # annonce (advert)
                key = p["adv_key"]
                n = self._node(key, p.get("adv_name") or None)
                if p.get("adv_type"):
                    n["type"] = p["adv_type"]
                z = zeph_annonce(p.get("adv_feat2"))         # ZephCore signe ses annonces avec sa version
                if z:
                    n["firmware"], n["firmware_src"] = f"{z}-zephcore", "annonce"
                elif n.get("firmware_src") == "annonce":     # plus de marque : il a changé de firmware
                    n.pop("firmware", None)
                    n.pop("firmware_src", None)
                lat, lon = p.get("adv_lat"), p.get("adv_lon")
                if lat and lon:
                    n["lat"], n["lon"] = lat, lon
                self._seen(n, "annonce", hops if flood else None, snr, rssi)
                if flood and hops == 0:
                    self._direct_seen(key[:2 * self.hb], snr, rssi, n.get("nom"))
        self.save()

    def on_contact(self, c):
        """Contact connu du module (liste des contacts ou nouvelle annonce)."""
        key = c.get("public_key")
        if not key:
            return
        with self.lock:
            n = self._node(key, c.get("adv_name") or None)
            if c.get("type"):
                n["type"] = c["type"]
            if c.get("adv_lat") and c.get("adv_lon"):
                n["lat"], n["lon"] = c["adv_lat"], c["adv_lon"]
            if c.get("out_path_len", -1) >= 0:
                n["sauts_route"] = c["out_path_len"]
            # lastmod = heure du module à la réception de l'annonce (plus fiable que
            # last_advert, qui vient de l'horloge du nœud distant)
            if c.get("last_advert"):
                n["advert_ts"] = int(c["last_advert"])     # date signée dans l'annonce (horloge du nœud)
            for field, ts in (("derniere_annonce", c.get("lastmod") or c.get("last_advert")),):
                if ts:
                    try:
                        n[field] = datetime.datetime.fromtimestamp(ts).strftime(DT_FMT)
                    except Exception:
                        pass
            # une « route directe » du compagnon ne prouve pas qu'il entend ce nœud (essai à 0 saut resté enregistré) :
            # elle est seulement notée sur un voisin déjà entendu par la radio sans relais
            d = self.direct.get(key[:2 * self.hb])
            if d and d.get("paquets"):
                d["nom"] = n.get("nom") or d.get("nom")
                d["route_directe"] = c.get("out_path_len") == 0
            if "contact" not in n.setdefault("sources", []):
                n["sources"].append("contact")
        self.save()

    def on_message(self, sender, hops, snr):
        """Message de canal reçu : on connaît le nom de l'expéditeur et le nombre de sauts."""
        if not sender or sender == "?":
            return
        with self.lock:
            n = self._node(None, sender)
            self._seen(n, "message", hops, snr, None)
            if hops == 0:
                key = n.get("cle")
                self._direct_seen(key[:2 * self.hb] if key else "nom:" + sender, snr, None, sender)
        self.save()
