"""TiltoCore — radio : détection des canaux inconnus (scanner), noms de canaux
et de régions (listes communes GitHub), journal des paquets radio (radio.json).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.12.4 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ======================================================================
#   DÉTECTION DES CANAUX QUI NE SONT PAS SUR LE MODULE
# ======================================================================
SCAN_FILE = os.path.join(APP_DIR, "canaux_detectes.json")
HASHTAG_RE = re.compile(r"(?<![\w#])#[A-Za-z0-9][\w.\-]{0,30}")

NAMES_FILE = os.path.join(APP_DIR, "noms_canaux.json")
_FETCHED = set()


def fetch_data_file(fname, timeout=15):
    """Fichier de données absent (table des localités, noms des canaux…) : on le reprend sur GitHub
    (dépôt de TiltoCore, branche main). Une seule tentative par lancement. Renvoie True si téléchargé."""
    if fname in _FETCHED:
        return False
    _FETCHED.add(fname)
    repo = "Tilto/TiltoCore"
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as fh:
            repo = json.load(fh).get("depot_github") or repo
    except (OSError, ValueError, AttributeError):
        pass
    dest = os.path.join(APP_DIR, fname)
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/main/{fname}",
                                     headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = r.read()
        if not data:
            raise ValueError("fichier vide")
        if fname.endswith(".json"):
            json.loads(data.decode("utf-8"))           # vérifie que c'est bien du JSON
        elif fname.endswith(".gz"):
            import gzip
            json.loads(gzip.decompress(data).decode("utf-8"))
        tmp = dest + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(data)
        os.replace(tmp, dest)
        log.info("%s absent : repris sur GitHub (%s, %d octets)", fname, repo, len(data))
        return True
    except Exception as e:
        log.warning("%s absent et pas téléchargeable depuis GitHub (%s) : %s", fname, repo, e)
        return False


def load_candidate_names():
    """Noms de canaux # à essayer (fichier noms_canaux.json, modifiable à la main).
    Le fichier est créé avec la liste par défaut s'il n'existe pas."""
    if not os.path.exists(NAMES_FILE) and not fetch_data_file("noms_canaux.json"):
        try:
            with open(NAMES_FILE, "w", encoding="utf-8") as f:
                json.dump({"_info": "Noms de canaux # que TiltoCore essaie pour reconnaitre les "
                                    "canaux captes a la radio. Ajoutez ou retirez des noms, puis "
                                    "relancez TiltoCore.",
                           "noms": DEFAULT_NAMES}, f, ensure_ascii=False, indent=1)
        except Exception:
            log.exception("Création de noms_canaux.json")
        return list(DEFAULT_NAMES)
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        names = data.get("noms", []) if isinstance(data, dict) else data
        names = [n if n.startswith("#") else "#" + n for n in (str(x).strip() for x in names) if n]
        log.info("noms_canaux.json : %d nom(s)", len(names))
        return names
    except Exception:
        log.exception("Lecture de noms_canaux.json (liste par défaut utilisée)")
        return list(DEFAULT_NAMES)


def fichier_commun(fname, timeout=15):
    """Lit un fichier partagé (noms_canaux.json, noms_regions.json) sur GitHub, sans rien écrire. Renvoie
    (noms, contenu complet). Lève une exception s'il n'est pas accessible."""
    repo = "Tilto/TiltoCore"
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as fh:
            repo = json.load(fh).get("depot_github") or repo
    except (OSError, ValueError, AttributeError):
        pass
    req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/main/{fname}",
                                 headers={"User-Agent": "TiltoCore"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        data = json.loads(r.read().decode("utf-8"))
    names = data.get("noms", []) if isinstance(data, dict) else data
    return [n for n in (str(x).strip() for x in names) if n], data if isinstance(data, dict) else {}


def liste_commune(fname, timeout=15):
    """Liste « noms » d'un fichier partagé sur GitHub."""
    return fichier_commun(fname, timeout)[0]


def sync_common_names(timeout=15):
    """Liste commune des noms de canaux (noms_canaux.json sur GitHub) : les noms absents sont AJOUTÉS au
    fichier local ; les noms locaux ne sont jamais retirés. Renvoie le nombre de noms ajoutés (ou None)."""
    try:
        names = [n if n.startswith("#") else "#" + n for n in liste_commune("noms_canaux.json", timeout)]
    except Exception as e:
        log.info("Liste commune des canaux (GitHub) : %s", e)
        return None
    if not os.path.exists(NAMES_FILE):
        load_candidate_names()                   # crée le fichier local
    try:
        with open(NAMES_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        have = {str(x).strip().lower().lstrip("#") for x in (d.get("noms", []) if isinstance(d, dict) else d)}
    except Exception:
        have = set()
    have |= retired_names()                  # noms retirés à la main : pas remis par la liste commune
    new = [n for n in names if n.lower().lstrip("#") not in have]
    if new:
        add_names_to_file(new)
    prune_retired({n.lower().lstrip("#") for n in names})
    log.info("Liste commune des canaux : %d nom(s), %d ajouté(s) au fichier local", len(names), len(new))
    return len(new)


def retire_name(name):
    """Retire un nom de noms_canaux.json et le note dans « retires » : la liste commune (GitHub) et les
    ajouts automatiques ne le remettent plus (seul « Ajouter à la liste » le remet)."""
    low = name.lower().lstrip("#")
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {"noms": data}
        data["noms"] = [x for x in data.get("noms", []) if str(x).strip().lower().lstrip("#") != low]
        ret = data.setdefault("retires", [])
        if low not in {str(x).lower().lstrip("#") for x in ret}:
            ret.append(name.lower())
            ret.sort()
        tmp = NAMES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, NAMES_FILE)
        log.info("noms_canaux.json : retiré %s", name)
        return True
    except Exception:
        log.exception("Retrait d'un nom de noms_canaux.json")
        return False


def prune_retired(common):
    """Noms retirés qui ne sont plus dans la liste commune (GitHub) : rien ne les remettra, ils sont
    oubliés définitivement (effacés de « retires »)."""
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict) or not data.get("retires"):
            return 0
        keep = [x for x in data["retires"] if str(x).lower().lstrip("#") in common]
        gone = len(data["retires"]) - len(keep)
        if not gone:
            return 0
        data["retires"] = keep
        if not keep:
            del data["retires"]
        tmp = NAMES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, NAMES_FILE)
        log.info("noms_canaux.json : %d nom(s) retiré(s) absent(s) de la liste commune, oublié(s)", gone)
        return gone
    except Exception:
        log.exception("Nettoyage des noms retirés")
        return 0


def retired_names():
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        return {str(x).lower().lstrip("#") for x in (data.get("retires", []) if isinstance(data, dict) else [])}
    except Exception:
        return set()


def add_names_to_file(names, force=False):
    """Ajoute à noms_canaux.json les canaux # installés qui n'y sont pas encore
    (les canaux privés n'y sont jamais mis : leur clé ne se déduit pas du nom).
    Les noms retirés à la main ne sont remis que si force (bouton « Ajouter à la liste »)."""
    names = [n for n in names if n.startswith("#") and len(n) > 1]
    if not names:
        return
    try:
        with open(NAMES_FILE, encoding="utf-8") as f:
            data = json.load(f)
        if not isinstance(data, dict):
            data = {"noms": data}
        lst = data.setdefault("noms", [])
        have = {str(x).strip().lower().lstrip("#") for x in lst}
        ret = data.get("retires", [])
        if force:
            lows = {n.lower().lstrip("#") for n in names}
            data["retires"] = [x for x in ret if str(x).lower().lstrip("#") not in lows]
        else:
            have |= {str(x).lower().lstrip("#") for x in ret}
        new = [n for n in names if n.lower().lstrip("#") not in have]
        if not new and len(data.get("retires", [])) == len(ret):
            return
        lst.extend(new)
        lst.sort(key=lambda x: str(x).lower().lstrip("#"))      # liste gardée en ordre alphabétique
        tmp = NAMES_FILE + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, NAMES_FILE)
        log.info("noms_canaux.json : ajouté %s", ", ".join(new))
    except Exception:
        log.exception("Mise à jour de noms_canaux.json (fichier laissé tel quel)")


class ChannelScanner:
    """Repère dans les paquets radio les messages de canaux absents du module et
    retrouve le nom des canaux # en essayant des noms candidats."""

    def __init__(self):
        self.lock = threading.RLock()
        self.cands = {}          # nom -> (clé 16 o, hash 1 o hex)
        self.det = {}            # id ("#nom" ou "hash:xx") -> infos
        self.seen = []           # empreintes des derniers paquets (dédoublonnage)
        self.module_keys = []    # (hash, clé) des canaux du module
        self.refused = set()     # canaux refusés : comptés mais leurs messages ne sont plus gardés
        self._last_save = 0
        try:
            with open(SCAN_FILE, encoding="utf-8") as f:
                self.det = json.load(f).get("canaux", {})
        except Exception:
            pass
        self._names_mtime = self.names_mtime()
        for n in load_candidate_names():
            self.add_candidate(n)
        for d in list(self.det.values()):
            if d.get("nom"):
                self.add_candidate(d["nom"])

    # ---------------------------------------------------------- outils
    @staticmethod
    def key_of(name):
        k = hashlib.sha256(name.encode("utf-8")).digest()[:16]
        return k, hashlib.sha256(k).hexdigest()[:2]

    @staticmethod
    def mac_ok(key, mac_hex, crypted_hex):
        try:
            return hmac.new(key, bytes.fromhex(crypted_hex), "sha256").digest()[:2].hex() == mac_hex
        except Exception:
            return False

    @staticmethod
    def decrypt(key, crypted_hex):
        """Déchiffre un message de canal : (horodatage, texte) ou None."""
        try:
            from Crypto.Cipher import AES
            raw = AES.new(key, AES.MODE_ECB).decrypt(bytes.fromhex(crypted_hex))
            ts = int.from_bytes(raw[0:4], "little")
            return ts, raw[5:].split(b"\0")[0].decode("utf-8", "ignore")
        except Exception:
            return None

    def add_candidate(self, name):
        name = name.strip().rstrip(".,;:!?)")
        if not name.startswith("#") or len(name) < 2:
            return False
        added = False
        for n in {name, name.lower()}:
            if n not in self.cands:
                self.cands[n] = self.key_of(n)
                added = True
        return added

    @staticmethod
    def names_mtime():
        try:
            return os.path.getmtime(NAMES_FILE)
        except OSError:
            return 0

    def reload_names_if_changed(self):
        """Recharge noms_canaux.json s'il a été modifié (à la main ou par une autre action)."""
        m = self.names_mtime()
        if m == self._names_mtime:
            return False
        self._names_mtime = m
        added = False
        for n in load_candidate_names():
            added = self.add_candidate(n) or added
        return added

    def add_candidates_from_text(self, text):
        """Ajoute les #mots cités dans un message : en mémoire et dans noms_canaux.json,
        puis réessaie d'identifier les canaux inconnus avec ces nouveaux noms."""
        changed = self.reload_names_if_changed()
        new = []
        for t in HASHTAG_RE.findall(text or ""):
            t = t.rstrip(".,;:!?)-")
            if len(t) < 3 or t[1:].isdigit():
                continue                      # « #1 », « #3 »…
            if self.add_candidate(t) and t not in new:
                new.append(t)
        if new:
            add_names_to_file(new)
            self._names_mtime = self.names_mtime()
            log.info("Canaux cités dans un message, ajoutés aux noms à essayer : %s", ", ".join(new))
        if new or changed:
            self.retry_unknown()
        return new or changed

    def set_module_channels(self, channels):
        if os.path.exists(NAMES_FILE):
            add_names_to_file([ch["name"] for ch in channels
                               if not ch.get("empty") and ch.get("name", "").startswith("#")
                               and (not ch.get("secret")
                                    or ch["secret"].lower() == self.key_of(ch["name"])[0].hex())])
        keys = []
        for ch in channels:
            if ch.get("empty"):
                continue
            sec = ch.get("secret") or ""
            if not sec and ch.get("name", "").startswith("#"):
                sec = self.key_of(ch["name"])[0].hex()
            if ch.get("name", "").lower() == "public" and not sec:
                sec = PUBLIC_KEY
            if sec:
                k = bytes.fromhex(sec)
                keys.append((hashlib.sha256(k).hexdigest()[:2], k))
        with self.lock:
            self.module_keys = keys
            # un canal installé n'est plus « détecté » (y compris un « canal inconnu »
            # dont les messages correspondent à sa clé)
            for ch in channels:
                if not ch.get("empty") and ch.get("name"):
                    self.det.pop(ch["name"], None)
            for det_id, d in list(self.det.items()):
                if d.get("nom"):
                    continue
                for h, k in keys:
                    if h == d["hash"] and any(self.mac_ok(k, mac, cr) for mac, cr in d.get("paquets", [])):
                        self.det.pop(det_id, None)
                        break
        self.save(force=True)

    def save(self, force=False):
        if not force and time.time() - self._last_save < 30:
            return
        self._last_save = time.time()
        with self.lock:
            try:
                tmp = SCAN_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump({"canaux": self.det}, f, ensure_ascii=False, indent=1)
                os.replace(tmp, SCAN_FILE)
            except Exception:
                log.exception("Sauvegarde canaux détectés")

    # ---------------------------------------------------------- paquets
    def on_rx(self, p):
        """Paquet radio : renvoie True si un canal détecté a changé."""
        if p.get("payload_type") != 5 or not p.get("chan_hash") or not p.get("crypted"):
            return False
        h, mac, cr = p["chan_hash"], p.get("cipher_mac", ""), p["crypted"]
        fp = (h, mac, cr[:32])
        with self.lock:
            if fp in self.seen:                       # même message relayé plusieurs fois
                return False
            self.seen.append(fp)
            del self.seen[:-500]
            for mh, k in self.module_keys:            # canal déjà sur le module
                if mh == h and self.mac_ok(k, mac, cr):
                    return False
            name = next((n for n, (k, hh) in self.cands.items() if hh == h and self.mac_ok(k, mac, cr)), None)
            now = datetime.datetime.now().strftime(DT_FMT)
            if name:
                d = self.det.setdefault(name, {"nom": name, "hash": h, "premier": now, "nb": 0, "messages": []})
                d["nb"] += 1
                d["dernier"] = now
                d["snr"] = p.get("snr")
                dec = self.decrypt(self.cands[name][0], cr)
                if dec and name in self.refused:
                    d["messages"] = []
                    self.add_candidates_from_text(dec[1].partition(": ")[2] or dec[1])
                elif dec:
                    ts, txt = dec
                    de, _, msg = txt.partition(": ") if ": " in txt else ("?", "", txt)
                    try:
                        envoi = datetime.datetime.fromtimestamp(ts).strftime(DT_FMT)
                    except Exception:
                        envoi = now
                    hs = int(p.get("path_hash_size") or 1)
                    path = p.get("path") or ""
                    d["messages"].append({"date_envoi": envoi, "date_reception": now, "expediteur": de,
                                          "texte": msg, "snr": p.get("snr"), "rssi": p.get("rssi"),
                                          "sauts": p.get("path_len"),
                                          "chemin": [path[i:i + 2 * hs] for i in range(0, len(path), 2 * hs)]})
                    del d["messages"][:-50]
                    self.add_candidates_from_text(msg)
            else:
                d = self.det.setdefault("hash:" + h, {"nom": None, "hash": h, "premier": now, "nb": 0,
                                                      "paquets": []})
                d["nb"] += 1
                d["dernier"] = now
                d["snr"] = p.get("snr")
                if "hash:" + h not in self.refused:
                    d.setdefault("paquets", []).append([mac, cr])
                    del d["paquets"][:-30]
        self.save()
        return True

    def _identify(self, det_id, name, key):
        """Transforme un canal inconnu en canal identifié (messages déchiffrés)."""
        d = self.det.pop(det_id)
        new = self.det.setdefault(name, {"nom": name, "hash": d["hash"], "premier": d["premier"],
                                         "nb": 0, "messages": []})
        # le code du canal n'a qu'un octet : d'autres canaux peuvent avoir le même. Seuls les paquets qui
        # s'ouvrent avec la clé de ce nom vont dans ce canal ; les autres restent dans le canal inconnu.
        mine = [pk for pk in d.get("paquets", []) if self.mac_ok(key, pk[0], pk[1])]
        rest = [pk for pk in d.get("paquets", []) if not self.mac_ok(key, pk[0], pk[1])]
        lost = max(0, d.get("nb", 0) - len(d.get("paquets", [])))   # anciens paquets non gardés (limite de 30)
        new["nb"] += len(mine) + (lost if not rest else 0)
        new["dernier"] = d.get("dernier", new.get("dernier"))
        if rest:
            self.det[det_id] = dict(d, paquets=rest, nb=len(rest) + lost)
            log.info("Canal ‹%s› : %d paquet(s) de %s, %d d'un autre canal (même code)", d["hash"], len(mine),
                     name, len(rest))
        for mac, cr in mine:
            dec = self.decrypt(key, cr)
            if dec:
                ts, txt = dec
                de, _, msg = txt.partition(": ") if ": " in txt else ("?", "", txt)
                new["messages"].append({"date_envoi": datetime.datetime.fromtimestamp(ts).strftime(DT_FMT),
                                        "date_reception": d.get("dernier"), "expediteur": de, "texte": msg})
        log.info("Canal détecté identifié : %s", name)

    def drop_messages(self, det_id):
        """Canal refusé : efface ses messages (et paquets chiffrés) ; il reste connu et compté."""
        with self.lock:
            d = self.det.get(det_id)
            if not d:
                return 0
            n = len(d.get("messages", [])) + len(d.get("paquets", []))
            for k in ("messages", "paquets"):
                if k in d:
                    d[k] = []
        if n:
            self.save(force=True)
        return n

    def retry_unknown(self):
        with self.lock:
            for det_id, d in list(self.det.items()):
                if d.get("nom"):
                    continue
                for n, (k, h) in list(self.cands.items()):    # plusieurs canaux peuvent partager ce code
                    d = self.det.get(det_id)
                    if not d:
                        break
                    if h == d["hash"] and any(self.mac_ok(k, mac, cr) for mac, cr in d.get("paquets", [])):
                        self._identify(det_id, n, k)

    def snapshot(self):
        with self.lock:
            return json.loads(json.dumps(self.det))

    def purge(self, cutoff):
        """Oublie les canaux détectés non vus depuis `cutoff`."""
        lim = cutoff.strftime(DT_FMT)
        with self.lock:
            old = [k for k, d in self.det.items() if (d.get("dernier") or d.get("premier") or "9") < lim]
            for k in old:
                del self.det[k]
        if old:
            self.save(force=True)
        return len(old)

    def forget(self, det_id):
        with self.lock:
            self.det.pop(det_id, None)
        self.save(force=True)


# ======================================================================
#   JOURNAL RADIO (paquets reçus par le module, décodés)
# ======================================================================
PKT_TYPES_FR = {
    0: ("REQ", "requête"), 1: ("RESPONSE", "réponse"), 2: ("TXT_MSG", "message privé"),
    3: ("ACK", "accusé de réception"), 4: ("ADVERT", "annonce de nœud"), 5: ("GRP_TXT", "message de canal"),
    6: ("GRP_DATA", "données de canal"), 7: ("ANON_REQ", "requête anonyme (connexion)"),
    8: ("PATH", "retour de chemin"), 9: ("TRACE", "traceroute"), 10: ("MULTIPART", "multi-parties"),
    11: ("CONTROL", "contrôle / découverte"),
}
ROUTES_FR = {0: "flood + région", 1: "flood", 2: "direct", 3: "direct + région"}
RADIO_FILE = os.path.join(APP_DIR, "radio.json")


class RadioLog:
    """Garde les derniers paquets radio reçus, avec un décodage lisible."""

    MAX = 2000

    def __init__(self, worker):
        self.w = worker
        self.lock = threading.Lock()
        self.items = collections.deque(maxlen=self.MAX)
        self.count = 0
        self._last_grp = None
        self._dirty = False
        self.set_max(load_config().get("arch_radio_max", self.MAX))
        self._last_save = 0
        self._dirty = False
        self.load()

    def load(self):
        try:
            with open(RADIO_FILE, encoding="utf-8") as f:
                data = json.load(f)
            for r in data.get("paquets", [])[-(self.items.maxlen or 10 ** 9):]:
                r["heure"] = datetime.datetime.strptime(r["heure"], DT_FMT)
                r["type_nom"] = tuple(r["type_nom"])
                if r.get("type") == 5 and "de" not in r:      # paquets enregistrés avant la version « toi »
                    canal, sep, inner = r.get("decodage", "").partition(" : ")
                    de, sep2, texte = inner.partition(": ")
                    ok = sep and sep2
                    r["canal"] = canal.replace(" (détecté)", "") if ok else None
                    r["de"], r["texte"] = (de, texte) if ok else (None, None)
                self.items.append(r)
            self.count = max([data.get("total", 0)] + [r["n"] for r in self.items])
            log.info("radio.json : %d paquet(s) rechargé(s)", len(self.items))
        except FileNotFoundError:
            pass
        except Exception as e:
            log.warning("radio.json illisible (%s) : on repart de zéro", e)

    def save(self, force=False):
        """Enregistre au plus toutes les 30 s (ou tout de suite si force)."""
        if not self._dirty or (not force and time.time() - self._last_save < 30):
            return
        with self.lock:
            rows = [dict(r, heure=r["heure"].strftime(DT_FMT)) for r in self.items]
            total = self.count
            self._dirty = False
        self._last_save = time.time()
        try:
            tmp = RADIO_FILE + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"total": total, "paquets": rows}, f, ensure_ascii=False, default=str)
            os.replace(tmp, RADIO_FILE)
        except Exception as e:
            log.warning("Sauvegarde de radio.json impossible : %s", e)

    def names(self, prefix, maxn=3):
        if not prefix:
            return ""
        n = self.w.nb.names_for(prefix)
        if not n:
            return f"‹{prefix}›"
        s = " / ".join(n[:maxn]) + (f" (+{len(n) - maxn})" if len(n) > maxn else "")
        return f"‹{prefix}› {s}"

    def _grp(self, canal, inner):
        de, sep, txt = inner.partition(": ")
        self._last_grp = (canal, de, txt) if sep else (canal, None, inner)

    def decode(self, p):
        """Texte lisible du contenu du paquet."""
        t = p.get("payload_type")
        body = p.get("pkt_payload") or b""
        if isinstance(body, str):
            try:
                body = bytes.fromhex(body)
            except ValueError:
                body = b""
        try:
            if t == 4:                                  # annonce
                typ = NODE_TYPES.get(p.get("adv_type"), f"type {p.get('adv_type')}")
                txt = f"{p.get('adv_name') or '(sans nom)'} — {typ}"
                if p.get("adv_lat") or p.get("adv_lon"):
                    txt += f" — position {p.get('adv_lat', 0):.5f},{p.get('adv_lon', 0):.5f}"
                if zeph_annonce(p.get("adv_feat2")):
                    txt += f" — firmware ZephCore {zeph_annonce(p.get('adv_feat2'))}"
                key = p.get("adv_key")
                if key:
                    txt += f" — clé {str(key)[:8]}…"
                return txt
            if t == 5:                                  # message de canal
                if p.get("message") is not None:
                    self._grp(p.get("chan_name") or "?", p["message"])
                    return f"{p.get('chan_name') or '?'} : {p['message']}"
                h, mac, cr = p.get("chan_hash"), p.get("cipher_mac", ""), p.get("crypted", "")
                sc = self.w.scan
                for ch in list(self.w.channels):           # canaux du module
                    if ch.get("empty"):
                        continue
                    sec = ch.get("secret") or (sc.key_of(ch["name"])[0].hex() if ch.get("name", "").startswith("#")
                                               else "")
                    try:
                        k = bytes.fromhex(sec)
                    except ValueError:
                        continue
                    if len(k) == 16 and hashlib.sha256(k).hexdigest()[:2] == h and sc.mac_ok(k, mac, cr):
                        dec = sc.decrypt(k, cr)
                        if dec:
                            self._grp(ch["name"], dec[1])
                        return f"{ch['name']} : {dec[1] if dec else '?'}"
                with sc.lock:
                    name = next((n for n, (k, hh) in sc.cands.items() if hh == h and sc.mac_ok(k, mac, cr)), None)
                    key = sc.cands[name][0] if name else None
                if name:
                    dec = sc.decrypt(key, cr)
                    if dec:
                        self._grp(name, dec[1])
                    return f"{name} (détecté) : {dec[1] if dec else '?'}"
                return f"canal ‹{h}› inconnu — chiffré"
            if t == 6:
                return f"canal ‹{body[:1].hex()}› — données chiffrées ({len(body)} o)"
            if t in (0, 1, 2, 8) and len(body) >= 2:   # dest(1) + src(1) + MAC + chiffré
                return f"de {self.names(body[1:2].hex())} vers {self.names(body[0:1].hex())} — chiffré"
            if t == 7 and len(body) >= 33:             # dest(1) + clé publique de l'expéditeur(32)
                return f"de {self.names(body[1:33].hex()[:8])} vers {self.names(body[0:1].hex())} — " \
                       "demande de connexion chiffrée"
            if t == 3 and len(body) >= 4:
                return f"accusé {body[:4].hex()}"
            if t == 9 and len(body) >= 9:
                return f"traceroute, étiquette {body[:4].hex()}"
            if t == 11 and body:
                return f"contrôle, sous-type 0x{body[0]:02x} ({len(body)} o)"
        except Exception as e:
            return f"(décodage impossible : {e})"
        return f"{len(body)} octet(s)"

    def add(self, p):
        if not p.get("payload"):
            return None
        t = p.get("payload_type", -1)
        hs = int(p.get("path_hash_size") or 1)
        self._last_grp = None
        path = p.get("path") or ""
        hops = [path[i:i + 2 * hs] for i in range(0, len(path), 2 * hs)]
        rec = {
            "n": self.count + 1, "heure": datetime.datetime.now(),
            "type": t, "type_nom": PKT_TYPES_FR.get(t, (p.get("payload_typename", "?"), "?")),
            "route": ROUTES_FR.get(p.get("route_type"), str(p.get("route_type"))),
            "sauts": p.get("path_len", 0), "chemin": hops, "hash_size": hs,
            "snr": p.get("snr"), "rssi": p.get("rssi"), "taille": len(p["payload"]) // 2,
            "region": p.get("scope") or "", "decodage": self.decode(p), "brut": p["payload"].upper(),
            "canal": (self._last_grp or (None,))[0], "de": (self._last_grp or (None, None))[1],
            "texte": (self._last_grp or (None, None, None))[2],
            "champs": {k: (v.hex() if isinstance(v, (bytes, bytearray)) else v) for k, v in p.items()
                       if k not in ("payload", "raw_hex")},
        }
        with self.lock:
            self.count += 1
            self.items.append(rec)
            self._dirty = True
        self.save()
        return rec

    def snapshot(self):
        with self.lock:
            return list(self.items)

    def set_max(self, n):
        try:
            n = int(n)
        except (TypeError, ValueError):
            n = self.MAX
        with self.lock:
            if (n or None) != self.items.maxlen:
                self.items = collections.deque(self.items, maxlen=n if n > 0 else None)
                self._dirty = True

    def purge(self, cutoff):
        with self.lock:
            before = len(self.items)
            self.items = collections.deque((r for r in self.items if r["heure"] >= cutoff),
                                           maxlen=self.items.maxlen)
            n = before - len(self.items)
            if n:
                self._dirty = True
        self.save(force=True)
        return n

    def clear(self):
        with self.lock:
            self.items.clear()
            self._dirty = True
        self.save(force=True)


# --- région d'un paquet : elle ne circule pas en clair, seulement un code calculé avec son nom et le contenu
# du paquet. On essaie donc les noms connus : réglages et noms_regions.json.
REGIONS_SECOURS = ["be", "be-wal", "be-vlg", "eu", "nl", "de", "fr", "lu"]     # si noms_regions.json manque
REGIONS_FILE = os.path.join(APP_DIR, "noms_regions.json")
_regions_cache = {"vu": 0, "mtime": None, "noms": list(REGIONS_SECOURS), "desc": {}, "parents": {}}
_regions_lock = threading.RLock()


def load_region_names():
    """Noms de régions à essayer (noms_regions.json, modifiable à la main, relu s'il change). Le fichier est
    créé avec la liste de secours s'il n'existe pas ; la synchronisation GitHub le complète ensuite."""
    c = _regions_cache
    if time.time() - c["vu"] < 1:
        return c["noms"]
    with _regions_lock:
        c["vu"] = time.time()
        try:
            if not os.path.exists(REGIONS_FILE):
                _write_region_names({"_info": "Noms de regions que TiltoCore essaie pour reconnaitre la region mise "
                                              "par l'emetteur d'un paquet radio. Ajoutez ou retirez des noms.",
                                     "noms": REGIONS_SECOURS})
            mt = os.path.getmtime(REGIONS_FILE)
            if mt != c["mtime"]:
                c["mtime"] = mt
                with open(REGIONS_FILE, encoding="utf-8") as f:
                    data = json.load(f)
                names = data.get("noms", []) if isinstance(data, dict) else data
                c["noms"] = [n for n in (str(x).strip().lstrip("#") for x in names) if n]
                c["desc"] = _bloc_regions(data, "descriptions")
                c["parents"] = _bloc_regions(data, "parents")
                log.info("noms_regions.json : %d nom(s)", len(c["noms"]))
        except Exception:
            log.exception("Lecture de noms_regions.json (liste précédente gardée)")
        return c["noms"]


def _bloc_regions(data, bloc):
    """Bloc « descriptions » ({nom: texte}) ou « parents » ({nom: région dont elle dépend, « * » = pas de région},
    un seul parent par région) d'un noms_regions.json ; noms en minuscules."""
    d = data.get(bloc) if isinstance(data, dict) else None
    return {str(k).strip().lstrip("#").lower(): " ".join(str(v).split()) for k, v in d.items()
            if str(v).strip()} if isinstance(d, dict) else {}


def region_texte(nom):
    """Nom de région pour une liste : « be-wlg — Wallonie-Liège », ou le nom seul sans description."""
    load_region_names()
    d = _regions_cache["desc"].get(str(nom).lower())
    return f"{nom} — {d}" if d else nom


# Bandes sans licence en Belgique et en France pour ce type d'appareil : (de, à) en MHz, puissance max en dBm, temps
# d'émission max en %. Sources : IBPT, spécifications d'interface radio B01-15, B01-19 à B01-23 et B01-26 ; ANFR, tableau des
# dispositifs à courte portée (décision 2006/771/CE modifiée, commune aux deux pays).
BANDES_LIBRES = (
    (433.05, 434.79, 10, 10), (863.0, 865.0, 14, 0.1), (865.0, 868.0, 14, 1), (868.0, 868.6, 14, 1),
    (868.7, 869.2, 14, 0.1), (869.4, 869.65, 27, 10), (869.7, 870.0, 14, 1))
REGLES_RADIO = {"BE": ("en Belgique", "IBPT"), "FR": ("en France", "ANFR")}      # autres pays : pas d'avertissement


def _nb(x):
    return f"{x:g}".replace(".", ",")


def defauts_radio(app, r):
    """Réglages radio hors des règles du pays (Région du programme) : liste de textes, vide si rien à signaler.
    r : {"freq" (MHz), "bw" (kHz), "tx" (dBm réglés sur l'émetteur), "duty" (%)}, ce qui est inconnu étant absent."""
    f, bw = r.get("freq"), r.get("bw") or 0
    if not f or f >= 1000 or nom_pays_defaut(app) not in REGLES_RADIO:
        return []
    b = next((b for b in BANDES_LIBRES if b[0] - 1e-6 <= f - bw / 2000 and f + bw / 2000 <= b[1] + 1e-6), None)
    if b is None:
        return [f"{_nb(f)} MHz avec {_nb(bw)} kHz de largeur sort des bandes sans licence. MeshCore utilise ici 869,4 à "
                "869,65 MHz (ex. 869,618) ou 433,05 à 434,79 MHz (ex. 433,65)."]
    out, ou = [], f"entre {_nb(b[0])} et {_nb(b[1])} MHz"
    if r.get("tx") is not None and r["tx"] > b[2]:
        mw = 500 if b[2] == 27 else round(10 ** (b[2] / 10))
        out.append(f"{_nb(r['tx'])} dBm réglés : le maximum est {b[2]} dBm ({mw} mW) {ou}.")
    if r.get("duty") is not None and r["duty"] > b[3] + 0.05:
        out.append(f"{_nb(round(r['duty'], 1))} % du temps d'émission : le maximum est {_nb(b[3])} % {ou}.")
    return out


def radio_compagnon(app, tx=True):
    """Réglages radio du compagnon connecté, pour defauts_radio et alerte_radio."""
    si = (app.worker.mc.self_info or {}) if app.worker.mc else {}
    r = {"freq": si.get("radio_freq"), "bw": si.get("radio_bw"), "tx": si.get("tx_power") if tx else None}
    return {k: v for k, v in r.items() if isinstance(v, (int, float)) and v}


def alerte_radio(app, cmds, actuel=None):
    """Avertissement à ajouter à une confirmation si ces commandes (compagnon ou répéteur) mettent la radio hors des règles
    du pays, sinon "". actuel : réglages déjà en place, complétés par ceux des commandes."""
    r, vu = dict(actuel or {}), False
    for c in cmds or []:
        c = str(c).strip()
        for rx, champs in ((r"(?:set\s+|temp)?radio\s+([\d.]+)[,\s]+([\d.]+)[,\s]+\d+[,\s]+\d+", ("freq", "bw")),
                           (r"set\s+freq\s+([\d.]+)", ("freq",)), (r"(?:set\s+)?tx\s+(-?[\d.]+)\s*$", ("tx",)),
                           (r"set\s+dutycycle\s+([\d.]+)", ("duty",)), (r"set\s+af\s+([\d.]+)", ("af",))):
            m = re.match(rx, c, re.I)
            if m:
                try:
                    r.update(zip(champs, map(float, m.groups())))
                    vu = True
                except ValueError:
                    pass
    if "af" in r:                                # facteur d'attente : 9 = 10 % du temps d'émission
        r["duty"] = 100 / (1 + r.pop("af"))
    d = defauts_radio(app, r) if vu else []
    if not d:
        return ""
    ou, qui = REGLES_RADIO[nom_pays_defaut(app)]
    return f"\n\nATTENTION, réglage radio non autorisé {ou} (règles de l'{qui}) :\n- " + "\n- ".join(d)


def add_region_bloc(bloc, vals):
    """Ajoute les descriptions ou parents qui manquent (ceux du fichier local sont gardés). Renvoie leur nombre."""
    with _regions_lock:
        load_region_names()
        try:
            with open(REGIONS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {"noms": data}
            have = _bloc_regions(data, bloc)
            ret = _regions_retirees(data)
            new = {k: v for k, v in vals.items() if k not in have and k not in ret}
            if new:
                data[bloc] = dict(data.get(bloc) or {}, **new)
                _write_region_names(data)
                _regions_cache.update(vu=0, mtime=None)
                log.info("noms_regions.json : %d ajout(s) dans « %s »", len(new), bloc)
            return len(new)
        except Exception:
            log.exception("Bloc « %s » de noms_regions.json (fichier laissé tel quel)", bloc)
            return 0


def _write_region_names(data):
    tmp = REGIONS_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=1)
    os.replace(tmp, REGIONS_FILE)


def _regions_retirees(data):
    return {str(x).strip().lstrip("#").lower() for x in data.get("retires") or []}


def add_region_names(names, force=False):
    """Ajoute à noms_regions.json les noms qui n'y sont pas encore. Renvoie le nombre de noms ajoutés.
    Un nom de « retires » (effacé exprès) ne revient que si l'utilisateur le tape lui-même (force=True)."""
    with _regions_lock:
        load_region_names()                      # crée le fichier s'il manque
        try:
            with open(REGIONS_FILE, encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                data = {"noms": data}
            lst = data.setdefault("noms", [])
            have = {str(x).strip().lstrip("#") for x in lst}
            new = [n for n in dict.fromkeys(str(x).strip().lstrip("#") for x in names) if n and n not in have]
            ret = _regions_retirees(data)
            if force and ret & {n.lower() for n in new}:
                data["retires"] = sorted(ret - {n.lower() for n in new})
            elif not force:
                new = [n for n in new if n.lower() not in ret]
            if new:
                data["noms"] = sorted(lst + new, key=lambda x: str(x).lower())
                _write_region_names(data)
                _regions_cache.update(vu=0, mtime=None)
                log.info("noms_regions.json : ajouté %s", ", ".join(new))
            return len(new)
        except Exception:
            log.exception("Mise à jour de noms_regions.json (fichier laissé tel quel)")
            return 0


def sync_common_regions(timeout=15):
    """Comme sync_common_names, pour les régions (noms_regions.json sur GitHub)."""
    try:
        names, data = fichier_commun("noms_regions.json", timeout)
    except Exception as e:
        log.info("Liste commune des régions (GitHub) : %s", e)
        return None
    n = add_region_names(names)
    for bloc in ("descriptions", "parents"):
        add_region_bloc(bloc, _bloc_regions(data, bloc))
    log.info("Liste commune des régions : %d nom(s), %d ajouté(s) au fichier local", len(names), n)
    return n


def regions_a_essayer(worker):
    """Noms de régions à essayer, ceux des réglages d'abord."""
    cfg = worker.cfg or {}
    out = [worker.default_scope, cfg.get("region_attendue"), *(cfg.get("regions") or {}).values()]
    reg0 = str(cfg.get("region_attendue", "be") or "be").lstrip("#")
    cmds = list(cfg.get("modele_region") or [])
    try:
        for mods in (modeles_communs(), modeles_perso()):
            for c in mods.values():
                cmds += [x.replace("{region}", reg0) for x in c]
    except Exception:
        pass
    out += [c.split()[2] for c in cmds if c.startswith("region put ") and len(c.split()) > 2]
    out = [str(x).strip().lstrip("#") for x in out if x]
    return [x for x in dict.fromkeys(out + load_region_names()) if x and x not in ("*", "0", "None")]


def region_correspond(nom, r):
    """Le code de région du paquet `r` (journal radio) est-il celui de la région `nom` ?"""
    ch = r.get("champs") or {}
    try:
        code, body = bytes.fromhex(ch["transport_code"])[:2], bytes.fromhex(ch["pkt_payload"])
        cle = hashlib.sha256(("#" + nom).encode("utf-8")).digest()[:16]
        c = hmac.digest(cle, bytes([r["type"]]) + body, "sha256")[:2]
    except (KeyError, TypeError, ValueError):
        return False
    return code == {b"\x00\x00": b"\x01\x00", b"\xff\xff": b"\xfe\xff"}.get(c, c)


def region_paquet(worker, r):
    """Région mise par l'émetteur : son nom, "?" (région présente mais nom inconnu) ou "" (sans région)."""
    if not (r.get("champs") or {}).get("transport_code"):
        return ""
    return next((n for n in regions_a_essayer(worker) if region_correspond(n, r)), "?")


def paquets_du_message(worker, m):
    """Paquets radio (toutes les copies captées, dans l'ordre d'arrivée) d'un message de canal reçu."""
    txt = (m.get("texte") or "").strip()
    cands = [r for r in worker.radio.snapshot() if r["type"] == 5 and r.get("de") == m["de"]
             and (r.get("texte") or "").strip() == txt and abs((r["heure"] - m["recu"]).total_seconds()) < 900]
    if not cands:
        return []
    # même texte envoyé plusieurs fois : garder l'envoi le plus proche (même contenu chiffré)
    ref = min(cands, key=lambda r: abs((r["heure"] - m["recu"]).total_seconds()))["champs"].get("pkt_payload")
    return [r for r in cands if r["champs"].get("pkt_payload") == ref]
