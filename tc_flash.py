"""TiltoCore — Flasher un module : recherche des firmwares MeshCore et ZephCore et du bootloader OTAFIX sur
GitHub, dossier « firmware » (flasher sans Internet), flash USB (esptool, UF2), DFU Bluetooth (nRF52).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.13.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ---------------------------------------------------------------- firmware du module (GitHub MeshCore)
FW_REPO = "meshcore-dev/MeshCore"
FW_ROLE = "companion_radio_ble"


def fw_version(v):
    """« v1.19.0-a292187 » -> (1, 19, 0) ; None si illisible."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(v or ""))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


def fw_zeph(v):
    """Numéro de version si c'est un ZephCore (MeshCore réécrit sur Zephyr, non officiel) : « 1.19.1-zephcore » ->
    « 1.19.1 » ; « ? » si la version est illisible ; None pour les autres firmwares."""
    if "zephcore" not in str(v or "").lower():
        return None
    n = fw_version(v)
    return ".".join(map(str, n)) if n else "?"


def fw_label(v):
    """Version à afficher : « ZephCore 1.19.1 (non officiel) », sinon le texte du module tel quel."""
    z = fw_zeph(v)
    return f"ZephCore {z} (non officiel)" if z else str(v or "?")


def zeph_annonce(feat2):
    """Marque ZephCore d'une annonce radio (champ FEAT2, hex) : 5A puis mineure (5 bits) et correctif (3 bits) d'une
    version 1.x. « 5a99 » -> « 1.19.1 » ; None si ce n'est pas elle."""
    try:
        b = bytes.fromhex(str(feat2 or ""))
    except ValueError:
        return None
    return f"1.{b[1] >> 3}.{b[1] & 7}" if len(b) == 2 and b[0] == 0x5A else None


ZEPH_CONF = ("Ce module a le firmware ZephCore (non officiel). TiltoCore le reconnaît, mais ne le configure pas encore : "
             "utilise l'application MeshCore ou sa console.")
ZEPH_ESP32 = ("Ce module ESP32 a ZephCore, qui range la mémoire autrement : une simple mise à jour (ou le WiFi) ne "
              "suffit pas pour revenir au firmware officiel.\n\nBranche-le en USB et choisis l'installation complète (« Effacer… » dans « Préparer "
              "un module »). "
              "Tous ses réglages seront perdus.")
ZEPH_FLASH = ("\n\nATTENTION : ce module a ZephCore {v} (non officiel). Le firmware officiel le remplacera et TOUS ses "
              "réglages seront perdus : il faudra le reconfigurer entièrement.")


def fw_norm(x):
    return re.sub(r"[^a-z0-9]+", "_", str(x or "").lower()).strip("_")


FW_ROLES = {"companion": ("companion-v", "companion_radio_ble", "compagnon Bluetooth"),
            "repeater": ("repeater-v", "repeater", "répéteur"),
            "room_server": ("room-server-v", "room_server", "room server")}


def fw_latest_companion():
    return fw_latest("companion")


_FW_CACHE = {}


def fw_latest(role="companion"):
    """Dernière version publiée pour ce rôle : {"tag", "version", "page", "assets": [{nom, url, taille, sha256}]}.
    Gardée 30 min en mémoire (rouvrir la fenêtre est alors immédiat)."""
    hit = _FW_CACHE.get(role)
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    try:
        res = _fw_latest(role)
    except Exception as e:                       # pas d'Internet : les firmwares déjà téléchargés (dossier firmware)
        res = fw_stock(role)
        if not res:
            raise
        log.info("Firmware %s : GitHub injoignable (%s), stock local utilisé", role, e)
        res["raison"] = str(e)
        return res                               # pas gardé en mémoire : nouvel essai à la prochaine ouverture
    for a in res["assets"]:
        a.update(genre=role, version=res["version"])
    stock_noms(role, [a["nom"] for a in res["assets"]])
    _FW_CACHE[role] = (time.time(), res)
    return res


def _fw_latest(role):
    prefix = FW_ROLES[role][0]
    def get(url):
        req = urllib.request.Request(url, headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            return json.loads(r.read().decode("utf-8"))
    rels = get(f"https://api.github.com/repos/{FW_REPO}/releases?per_page=40")
    rel = next((r for r in rels if str(r.get("tag_name", "")).startswith(prefix)
                and not r.get("prerelease") and not r.get("draft")), None)
    if not rel:
        raise RuntimeError(f"aucune version « {prefix}… » trouvée sur GitHub")
    assets = [{"nom": x["name"], "url": x["browser_download_url"], "taille": x.get("size", 0),
               "sha256": (x.get("digest") or "").replace("sha256:", "").lower()} for x in rel.get("assets") or []]
    for page in range(1, 8) if not assets else ():  # liste incomplète : on lit les fichiers page par page
        a = get(f"https://api.github.com/repos/{FW_REPO}/releases/{rel['id']}/assets?per_page=100&page={page}")
        if not a:
            break
        assets += [{"nom": x["name"], "url": x["browser_download_url"], "taille": x.get("size", 0),
                    "sha256": (x.get("digest") or "").replace("sha256:", "").lower()} for x in a]
    return {"tag": rel["tag_name"], "version": rel["tag_name"].split("-v", 1)[-1], "page": rel.get("html_url", ""),
            "assets": assets}


def fw_boards(assets, role=FW_ROLE):
    """Cartes disponibles pour ce rôle : {carte: {"bin", "merged", "uf2", "zip"}}."""
    out = {}
    for a in assets:
        n = a["nom"]
        parts = re.split(f"_{re.escape(role)}-", n, maxsplit=1, flags=re.I)     # parfois « _Repeater- »
        if len(parts) < 2:
            continue
        board = parts[0]
        kind = "merged" if n.endswith("-merged.bin") else n.rsplit(".", 1)[-1]
        out.setdefault(board, {})[kind] = a
    return out


# ---------------------------------------------------------------- ZephCore (MeshCore sur Zephyr, non officiel)
ZEPH_REPO = "liquidraver/ZephCore"
ZEPH_CARTES = {              # nom exact annoncé par le module (CONFIG_ZEPHCORE_BOARD_NAME) -> carte dans les fichiers publiés
    "GAT562 30S Mesh Kit": "gat562_30s", "Heltec T096": "heltec_t096", "Heltec Mesh Node T1": "heltec_t1",
    "Heltec T114": "heltec_t114", "Ikoka Nano-E22-30dBm (Xiao_nrf52)": "ikoka_nano_30dbm", "LilyGo T-Echo": "lilygo_techo",
    "LilyGo T-Impulse Plus": "lilygo_timpulse_plus", "MeshTracker X1": "meshtracker_x1", "muzi works R1 Neo": "muziworks_r1neo",
    "ProMicro SX1262": "promicro_sx1262", "RAK 3401": "rak3401_1watt", "RAK 4631": "rak4631",
    "RAK WisMesh Tag": "rak_wismesh_tag", "SenseCAP Solar": "sensecap_solar", "T1000-E": "t1000_e",
    "ThinkNode M1": "thinknode_m1", "ThinkNode M3": "thinknode_m3", "ThinkNode M6": "thinknode_m6",
    "Wio Tracker L1": "wio_tracker_l1", "Wio Tracker L1 Pro 1W": "wio_tracker_l1_1w", "XIAO nRF52840": "xiao_nrf52840",
    "Heltec V3": "heltec_wifi_lora32_v3", "Heltec V4": "heltec_wifi_lora32_v4", "Heltec V4.3": "heltec_wifi_lora32_v43",
    "Heltec V4-R8": "heltec_wifi_lora32_v4_r8", "Heltec Tracker": "heltec_wireless_tracker",
    "Heltec Tracker V2": "heltec_wireless_tracker_v2", "LilyGo T3S3 (SX1262)": "lilygo_t3s3",
    "LilyGo TLoRa C6": "lilygo_tlora_c6", "Meshnology W12": "meshnology_w12", "Station G2": "station_g2",
    "LilyGo T-Beam": "ttgo_tbeam", "XIAO ESP32-C3": "xiao_esp32c3", "XIAO ESP32-C6": "xiao_esp32c6",
    "XIAO ESP32-S3": "xiao_esp32s3"}
_ZEPH_NOM = re.compile(r"^(.+?)(?:-esp32\w*-(?:procpu|hpcore))?-(companion|repeater|room_server)(?:-([a-z]+))?-[0-9a-f]{7,}"
                       r"(-merged\.bin|\.uf2|\.zip)$")


def zeph_carte(model):
    """Carte ZephCore du modèle annoncé : nom exact seulement (une carte voisine aurait un autre câblage), ou None."""
    return ZEPH_CARTES.get(str(model or "").strip())


def zeph_boards(assets, role):
    """Comme fw_boards, pour les fichiers ZephCore : {carte: {"merged", "uf2", "zip"}}. Les « -update.bin » (WiFi) et les
    programmes seuls ne servent pas : pour un ESP32, on écrit toujours le fichier complet, qui garde les réglages."""
    out = {}
    for a in assets:
        m = _ZEPH_NOM.match(a["nom"])
        if m and m.group(2) == role:
            carte = m.group(1) + (f"-{m.group(3)}" if m.group(3) else "")
            out.setdefault(carte, {})["merged" if "merged" in m.group(4) else m.group(4)[1:]] = a
    return out


def zeph_latest():
    """Dernière version ZephCore publiée (même forme que fw_latest, avec "zeph": True) ; sans Internet, le stock."""
    hit = _FW_CACHE.get("zephcore")
    if hit and time.time() - hit[0] < 1800:
        return hit[1]
    page = f"https://github.com/{ZEPH_REPO}/releases"
    try:
        req = urllib.request.Request(f"https://api.github.com/repos/{ZEPH_REPO}/releases/latest",
                                     headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=20) as r:
            rel = json.loads(r.read().decode("utf-8"))
        ver = str(rel.get("tag_name", ""))
        if not fw_version(ver):
            raise RuntimeError("version ZephCore illisible sur GitHub")
        assets = [{"nom": x["name"], "url": x["browser_download_url"], "taille": x.get("size", 0), "genre": "zephcore",
                   "version": ver, "sha256": (x.get("digest") or "").replace("sha256:", "").lower()}
                  for x in rel.get("assets") or []]
        res = {"tag": ver, "version": ver, "page": rel.get("html_url") or page, "assets": assets, "zeph": True}
    except Exception as e:
        assets = _stock_recents("zephcore", lambda n: re.sub(r"-[0-9a-f]{7,}(?=[-.])", "", n))
        if not assets:
            raise
        for a in assets:
            a["genre"] = "zephcore"
        log.info("ZephCore : GitHub injoignable (%s), stock local utilisé", e)
        return {"tag": "", "version": max((a["version"] for a in assets), key=lambda v: fw_version(v) or (0,)), "page": page,
                "assets": assets, "zeph": True, "hors_ligne": True, "raison": str(e)}
    _FW_CACHE["zephcore"] = (time.time(), res)
    return res


FW_MARQUES = {"lilygo", "heltec", "seeed", "elecrow", "studio", "board", "dev"}


def fw_mots(n):
    """Mots utiles d'un nom normalisé : sans la marque, et « t_beam » = « tbeam » (sinon un T-Beam ressemble à un
    T-Echo : même marque, même « T »)."""
    out = []
    for t in n.split("_"):
        if out and len(out[-1]) == 1 and out[-1].isalpha():
            out[-1] += t
        else:
            out.append(t)
    return {t for t in out if t not in FW_MARQUES}


def fw_tbeam(model):
    """Vrai pour « LilyGo T-Beam » tout court : deux cartes portent ce nom (radio SX1262 ou SX1276)."""
    return bool(re.fullmatch(r"(lilygo)?tbeam", fw_norm(model).replace("_", "")))


def fw_guess_board(model, boards, tx_max=None):
    """Carte correspondant au modèle annoncé par le module (ex. « Xiao S3 WIO » -> Xiao_S3_WIO), ou None.
    tx_max : puissance maximale annoncée (dBm) ; elle départage les deux T-Beam (SX1276 : 20, SX1262 : 22)."""
    if fw_norm(model) and "(" in str(model):     # « Ikoka … (Xiao_nrf52) » : d'abord sans la parenthèse
        hit = fw_guess_board(re.sub(r"\(.*?\)", " ", str(model)), boards, tx_max)
        if hit:
            return hit
    m = fw_norm(model)
    if not m:
        return None
    by = {fw_norm(b): b for b in boards}
    if m in by:
        return by[m]
    sq = m.replace("_", "")                       # « Seeed T1000-E » contient « t1000e »
    if fw_tbeam(model):
        puce = {20: "sx1276", 22: "sx1262"}.get(tx_max, r"sx12(62|76)")
        hits = [b for nb_, b in by.items() if re.fullmatch("(lilygo)?tbeam" + puce, nb_.replace("_", ""))]
        return hits[0] if len(hits) == 1 else None
    inside = []
    for nb_, b in by.items():
        n = nb_.replace("_", "")
        if len(n) >= 5 and re.search(re.escape(n) + (r"(?!\d)" if n[-1].isdigit() else ""), sq):   # t1 ≠ t190
            inside.append(b)
    if inside:
        return max(inside, key=len)
    mt = fw_mots(m)
    best, score = None, 0.0
    for nb_, b in by.items():
        bt = fw_mots(nb_)
        sc = len(mt & bt) / max(len(mt | bt), 1)
        if sc > score:
            best, score = b, sc
    return best if score >= 0.5 else None


def find_uf2_drive():
    """Lecteur USB d'un module nRF52/RP2040 en mode bootloader (fichier INFO_UF2.TXT), ou None."""
    import glob
    import string
    if IS_WIN:
        for d in string.ascii_uppercase[3:]:
            if os.path.exists(f"{d}:\\INFO_UF2.TXT"):
                return f"{d}:\\"
        return None
    for pat in ("/media/*/*/INFO_UF2.TXT", "/run/media/*/*/INFO_UF2.TXT", "/media/*/INFO_UF2.TXT",
                "/Volumes/*/INFO_UF2.TXT"):
        hits = glob.glob(pat)
        if hits:
            return os.path.dirname(hits[0])
    return None


# ---------------------------------------------------------------- bootloader OTAFIX (nRF52)
OTAFIX_REPO = "oltaco/Adafruit_nRF52_Bootloader_OTAFIX"
OTAFIX_BOARDS = {                    # carte MeshCore -> carte du bootloader OTAFIX
    "rak_4631": "wiscore_rak4631_board", "rak_3401": "wiscore_rak3401", "rak_wismesh_tag": "wismesh_tag",
    "sensecap_solar": "sensecap_solar_p1", "t1000e": "t1000_e", "heltec_t114": "heltec_t114",
    "heltec_t114_without_display": "heltec_t114", "heltec_t096": "heltec_t096", "heltec_t1": "heltec_t1",
    "lilygo_t_echo": "lilygo_techo", "promicro": "promicro_nrf52840", "thinknode_m1": "thinknode_m1",
    "thinknode_m3": "thinknode_m3", "thinknode_m6": "thinknode_m6", "wiotrackerl1": "wio_tracker_l1",
    "xiao_nrf52": "xiao_nrf52840_ble"}


def otafix_board(board):
    return OTAFIX_BOARDS.get(fw_norm(board).replace("-", "_")) if board else None


def otafix_latest():
    """Dernier bootloader OTAFIX publié ; sans Internet, ceux du dossier firmware."""
    try:
        return _otafix_latest()
    except Exception as e:
        res = otafix_stock()
        if not res:
            raise
        log.info("OTAFIX : GitHub injoignable (%s), stock local utilisé", e)
        return res


def _otafix_boards(assets):
    """{carte: {"uf2", "zip"}} d'après les noms des fichiers OTAFIX."""
    boards = {}
    for a in assets:
        n = a["nom"]
        if n.startswith("update-") and n.endswith("_nosd.uf2"):
            boards.setdefault(n[7:].split("_bootloader-")[0], {})["uf2"] = a
        elif n.endswith(".zip") and "_bootloader-" in n:
            boards.setdefault(n.split("_bootloader-")[0], {})["zip"] = a
    return boards


def _otafix_latest():
    """Dernier bootloader OTAFIX : {"version", "page", "boards": {carte: {"uf2", "zip"}}}."""
    req = urllib.request.Request(f"https://api.github.com/repos/{OTAFIX_REPO}/releases/latest",
                                 headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rel = json.loads(r.read().decode("utf-8"))
    m = re.search(r"OTAFIX\s*([\d.]+)", rel.get("tag_name", ""), re.I)
    boards = _otafix_boards([{
        "nom": x["name"], "url": x["browser_download_url"], "taille": x.get("size", 0), "genre": "otafix",
        "version": m.group(1) if m else "", "sha256": (x.get("digest") or "").replace("sha256:", "").lower()}
        for x in rel.get("assets", [])])
    return {"tag": rel.get("tag_name", ""), "version": m.group(1) if m else "", "page": rel.get("html_url", ""),
            "boards": boards}


# ---------------------------------------------------------------- stock de firmwares (flasher sans Internet)
FW_STOCK_DIR = os.path.join(APP_DIR, "firmware")
FW_STOCK_JSON = os.path.join(FW_STOCK_DIR, "stock.json")
_STOCK_LOCK = threading.RLock()


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def fw_genre(nom):
    """Genre d'un fichier d'après son nom : companion, repeater, room_server, otafix, ou None."""
    if re.search(r"_bootloader-.*OTAFIX", nom, re.I):
        return "otafix"
    m = re.search(r"_(companion|repeater|room_server)(?:_radio_\w+?)?-v?\d", nom, re.I)
    return m.group(1).lower() if m else None


def fw_nom_version(nom):
    """Version lue dans un nom de fichier (« …-v1.19.0-a292187.bin », « …OTAFIX2.3… »), ou ""."""
    m = re.search(r"OTAFIX\s*([\d.]*\d)", nom, re.I) or re.search(r"-v?(\d+(?:\.\d+)+)", nom)
    return m.group(1) if m else ""


def stock_lire():
    """stock.json : {"fichiers": {nom: {genre, version, sha256, taille, url, date}}, "noms": {genre: [tous les noms
    publiés]}}. Les fichiers disparus sont ignorés ; ceux ajoutés à la main dans le dossier sont reconnus par leur nom."""
    with _STOCK_LOCK:
        try:
            with open(FW_STOCK_JSON, encoding="utf-8") as fh:
                d = json.load(fh)
            if not isinstance(d, dict):
                d = {}
        except FileNotFoundError:
            d = {}
        except Exception:
            log.exception("Lecture de firmware/stock.json (index refait)")
            d = {}
        connus = d.get("fichiers") if isinstance(d.get("fichiers"), dict) else {}
        out = {}
        try:
            presents = sorted(os.listdir(FW_STOCK_DIR))
        except OSError:
            presents = []
        for nom in presents:
            x = connus.get(nom)
            g, path = (x.get("genre") if isinstance(x, dict) else None) or fw_genre(nom), os.path.join(FW_STOCK_DIR, nom)
            if not g or not nom.lower().endswith((".bin", ".uf2", ".zip")) or not os.path.isfile(path):
                continue
            if not isinstance(x, dict) or not x.get("sha256"):
                with open(path, "rb") as fh:
                    data = fh.read()
                x = {"genre": g, "version": fw_nom_version(nom), "sha256": _sha256(data), "taille": len(data), "url": "",
                     "date": f"{datetime.datetime.fromtimestamp(os.path.getmtime(path)):%Y-%m-%d %H:%M}"}
            out[nom] = x
        return {"fichiers": out, "noms": d.get("noms") if isinstance(d.get("noms"), dict) else {}}


def _stock_ecrire(d):
    os.makedirs(FW_STOCK_DIR, exist_ok=True)
    ecrire_json(FW_STOCK_JSON, {
        "_info": "Firmwares et bootloaders déjà téléchargés par TiltoCore : ils servent à flasher sans Internet. "
                 "Un fichier peut être effacé ou ajouté à la main (garder son nom officiel).", **d})


def stock_noms(genre, noms):
    """Retient la liste de tous les fichiers publiés : hors ligne, elle évite de confondre deux cartes voisines."""
    try:
        with _STOCK_LOCK:
            d = stock_lire()
            if d["noms"].get(genre) != noms:
                d["noms"][genre] = noms
                _stock_ecrire(d)
    except Exception:
        log.exception("Stock de firmwares : liste des noms")


def stock_octets(a):
    """Contenu du fichier s'il est en stock et intact (empreinte vérifiée), sinon None."""
    x = stock_lire()["fichiers"].get(a["nom"])
    if not x:
        return None
    try:
        with open(os.path.join(FW_STOCK_DIR, a["nom"]), "rb") as fh:
            data = fh.read()
    except OSError:
        return None
    h = _sha256(data)
    if h != x["sha256"].lower() or (a.get("sha256") and h != a["sha256"].lower()):
        log.warning("Stock : %s abîmé ou différent de la version officielle, pas utilisé", a["nom"])
        return None
    return data


def fw_fetch(a, say=lambda *x: None):
    """Contenu d'un firmware ou bootloader : du dossier firmware s'il y est, sinon téléchargé, vérifié et gardé."""
    if a.get("local"):                           # fichier du PC : lu sur place, jamais copié dans le stock
        with open(a["local"], "rb") as fh:
            data = fh.read()
        say(f"Fichier local (non officiel) : {a['local']}\n", "warn")
        return data
    data = stock_octets(a)
    if data is not None:
        say(f"{a['nom']} : repris du dossier firmware (empreinte vérifiée), pas de téléchargement.\n", "ok")
        return data
    if not a.get("url"):
        raise RuntimeError(f"{a['nom']} n'est plus en stock ou est abîmé : il faut Internet pour le reprendre")
    say(f"Téléchargement de {a['nom']}…\n")
    req = urllib.request.Request(a["url"], headers={"User-Agent": "TiltoCore"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
    except OSError as e:                         # URLError, délai dépassé…
        raise RuntimeError(f"téléchargement impossible, et {a['nom']} n'est pas en stock (ou il est abîmé) : il faut "
                           f"Internet ({e})")
    if a.get("sha256"):
        if _sha256(data) != a["sha256"].lower():
            raise RuntimeError(f"empreinte SHA-256 incorrecte pour {a['nom']} : fichier abîmé, installation annulée")
        say("Empreinte SHA-256 vérifiée.\n", "ok")
    log.info("Firmware %s téléchargé (%d octets)", a["nom"], len(data))
    try:                                         # le garder ne doit jamais empêcher de flasher
        nom, g = os.path.basename(a["nom"]), a.get("genre") or fw_genre(a["nom"])
        if g:
            with _STOCK_LOCK:
                os.makedirs(FW_STOCK_DIR, exist_ok=True)
                path = os.path.join(FW_STOCK_DIR, nom)
                ecrire_octets(path, data)
                d = stock_lire()
                d["fichiers"][nom] = {"genre": g, "version": a.get("version") or fw_nom_version(nom), "sha256": _sha256(data),
                                      "taille": len(data), "url": a["url"],
                                      "date": f"{datetime.datetime.now():%Y-%m-%d %H:%M}"}
                _stock_ecrire(d)
    except Exception as e:
        log.exception("Stock de firmwares")
        say(f"(pas gardé dans le dossier firmware : {e})\n", "warn")
    return data


def stock_completer(assets, say=lambda *x: None):
    """En arrière-plan : garde aussi les autres fichiers utiles de la même carte (mise à jour ET installation complète,
    bootloader), pour pouvoir refaire n'importe quel flash hors ligne."""
    todo = [a for a in assets if a and a.get("url")]

    def work():
        n = 0
        for a in todo:
            try:
                if stock_octets(a) is None:
                    fw_fetch(a)
                    n += 1
            except Exception as e:
                log.info("Stock : %s pas repris (%s)", a["nom"], e)
        if n:
            say(f"{n} autre(s) fichier(s) de cette carte gardé(s) dans le dossier firmware, pour flasher sans Internet.\n")
    if todo:
        threading.Thread(target=work, daemon=True).start()


FW_LOCAL = "-- Fichier local --"                 # première entrée de la liste des cartes
ESP_PUCES = {0: "ESP32", 2: "ESP32-S2", 5: "ESP32-C3", 9: "ESP32-S3", 12: "ESP32-C2", 13: "ESP32-C6", 16: "ESP32-H2",
             18: "ESP32-P4"}


def fw_marque(d):
    """Marque d'un firmware d'après son CONTENU (le nom du fichier peut avoir été changé) : « ZephCore », « MeshCore », ou
    "" si rien ne le dit. d : octets du programme (paquet .zip déjà ouvert)."""
    if d[:4] == b"UF2\n":                         # .uf2 : le programme est découpé en blocs de 256 octets
        d = b"".join(d[i + 32:i + 32 + min(476, int.from_bytes(d[i + 16:i + 20], "little"))] for i in range(0, len(d), 512))
    if re.search(rb"zephcore", d, re.I):
        return "ZephCore"
    return "MeshCore" if re.search(rb"meshcore|v\d+\.\d+\.\d+-[0-9a-f]{7}\0", d, re.I) else ""


def fw_local(path):
    """Analyse un firmware du PC (compilé maison…) d'après son CONTENU : {"nom", "local", "taille", "sha256", "forme"
    ("bin" = programme seul, "merged" = complet, "uf2", "zip"), "puce", "marque" (voir fw_marque)}. Lève une erreur claire si ce n'est pas un
    firmware installable ici."""
    with open(path, "rb") as fh:
        d = fh.read()
    a = {"nom": os.path.basename(path), "local": path, "taille": len(d), "sha256": "", "url": "", "marque": fw_marque(d)}

    def u32(i):
        return int.from_bytes(d[i:i + 4], "little")
    if d[:4] == b"PK\x03\x04":
        try:
            _dat, img = dfu_package(d)
        except RuntimeError:
            raise
        except Exception:
            raise RuntimeError("ce .zip n'est pas un paquet DFU nRF52 (manifest.json et application attendus)")
        if len(img) < 50000:
            raise RuntimeError("le programme contenu dans ce .zip est trop petit pour être un firmware MeshCore")
        return dict(a, forme="zip", puce="nRF52", marque=fw_marque(img))
    if len(d) >= 512 and u32(0) == 0x0A324655 and u32(4) == 0x9E5D5157:
        fam = u32(28) if u32(8) & 0x2000 else 0
        if fam == 0xD663823C:
            raise RuntimeError("c'est un bootloader nRF52, pas un firmware")
        puce = {0xADA52840: "nRF52", 0xE48BFF56: "RP2040", 0xE48BFF59: "RP2350"}.get(fam)
        if not puce:
            raise RuntimeError(f"fichier .uf2 pour une puce non prise en charge (famille {fam:#010x})")
        return dict(a, forme="uf2", puce=puce)
    complet = d[0x8000:0x8002] == b"\xaa\x50" and d[0x10000:0x10001] == b"\xe9" and \
        (d[:1] == b"\xe9" or (d[:1] == b"\xff" and d[0x1000:0x1001] == b"\xe9"))      # table des partitions + programme
    if complet or (d[:1] == b"\xe9" and u32(0x20) == 0xABCD5432):                     # ou programme seul
        i = 0x10000 if complet else 0
        n = int.from_bytes(d[i + 12:i + 14], "little")
        return dict(a, forme="merged" if complet else "bin", puce=ESP_PUCES.get(n, f"ESP32 (type {n})"))
    if a["marque"] == "ZephCore":
        raise RuntimeError("c'est un ZephCore pour ESP32 : il ne s'installe pas comme fichier local. Pour un répéteur, "
                           "utilise « Passer à ZephCore… » dans « Installer un module »")
    if d[:1] == b"\xe9":
        raise RuntimeError("c'est un morceau de firmware ESP32 (bootloader ?), pas le programme : prends firmware.bin ou "
                           "le fichier « merged »")
    raise RuntimeError("ce fichier n'est pas un firmware reconnu (.bin ESP32, .uf2 ou .zip nRF52)")


# ---------------------------------------------------------------- flash ESP32 par USB (commun aux deux fenêtres)
class EspArret(RuntimeError):
    """Échec qu'un nouvel essai ne réglera pas (mauvaise puce, port occupé)."""


def _esp_puce(ligne):
    """Puce annoncée par esptool (« Chip type: ESP32-S3 (QFN56)… » ou « Chip is ESP32-D0WD… »), sinon None."""
    m = re.search(r"Chip (?:type:|is)\s+(ESP32\S*)", ligne)
    if not m:
        return None
    v = re.match(r"ESP32-(S2|S3|C61|C2|C3|C5|C6|H2|P4)", m.group(1))
    return "ESP32-" + v.group(1) if v else "ESP32"


def _esptool_lance(args, attendu, titre, say, progres):
    """Lance esptool en suivant sa sortie. S'arrête AVANT l'écriture si la puce n'est pas `attendu`. Code de retour."""
    import subprocess
    cmd = [venv_python(), "-u", "-m", "esptool", *args]       # -u : sortie lue tout de suite
    log.info("esptool %s", " ".join(args))
    pr = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    buf, vu, port_ko = b"", -1, False
    while True:
        ch = pr.stdout.read(1)
        if ch and ch not in (b"\n", b"\r"):
            buf += ch
            continue
        ligne, buf = buf.decode("utf-8", "replace").strip(), b""
        if ligne:
            puce = _esp_puce(ligne)
            if puce and attendu and puce != attendu:
                pr.kill()
                pr.wait()
                raise EspArret(f"ce firmware est fait pour une puce {attendu}, mais le module est un {puce} : rien n'a été "
                               "écrit. Débranche et rebranche le module pour qu'il redémarre")
            port_ko = port_ko or bool(re.search(r"could not open", ligne, re.I))
            m = re.search(r"(\d+)(?:\.\d+)?\s*%", ligne)
            if m:
                pct = min(100, int(m.group(1)))
                if pct != vu:
                    vu = pct
                    progres(pct, titre)
            else:
                say("  " + ligne + "\n")
        if not ch:
            break
    rc = pr.wait()
    if rc and port_ko:
        raise EspArret("le port USB ne s'ouvre pas : module débranché, ou port utilisé par un autre programme (console "
                       "série, autre logiciel MeshCore…)" + (" ; sous Linux, ajoute-toi au groupe « dialout » : sudo usermod "
                                                             "-aG dialout $USER, puis reconnecte-toi" if IS_LINUX else ""))
    return rc


def esp_entete_puce(path):
    """Puce d'après l'en-tête d'une image ESP32 complète (à 0x0, ou 0x1000 pour l'ESP32 d'origine), ou None."""
    try:
        with open(path, "rb") as fh:
            d = fh.read(0x1010)
    except OSError:
        return None
    for i in (0, 0x1000):
        if d[i:i + 1] == b"\xe9" and len(d) >= i + 14:
            return ESP_PUCES.get(int.from_bytes(d[i + 12:i + 14], "little"))
    return None


def esptool_flash(port, path, complet, say, effacer=False, guide=lambda t: None, progres=lambda pct, titre: None):
    """Écrit un firmware ESP32 par USB : à 0x0 s'il est complet, sinon à 0x10000 (programme seul), après un effacement si
    demandé. Vérifie que la puce est la bonne ; un 2e essai guide la manœuvre BOOT + RESET (texte donné à guide(),
    "" pour l'enlever). Lève une erreur en cas d'échec."""
    ensure_esptool(say)
    try:
        attendu = fw_local(path)["puce"]
    except Exception as e:                       # contenu non reconnu : esptool fera ses propres contrôles
        attendu = esp_entete_puce(path)          # image ZephCore (Zephyr) : l'en-tête suffit
        if not attendu:
            log.info("Puce du firmware non reconnue : %s", e)
    if attendu not in ESP_PUCES.values():
        attendu = None
    if effacer and not complet:
        raise RuntimeError("effacement refusé : ce fichier ne contient pas de quoi redémarrer un module vide")
    etapes = [("Effacement", "Effacement complet du module", ["--port", port, "erase_flash"])] if effacer else []
    offset = "0x0" if complet else "0x10000"
    etapes.append(("Écriture", f"Écriture du firmware à l'adresse {offset}",
                   ["--port", port, "--baud", "460800", "write_flash", offset, path]))
    for court, titre, args in etapes:
        for essai in (1, 2):
            say(f"{titre}…\n")
            rc = _esptool_lance(args, attendu, court, say, progres)
            if rc == 0:
                break
            if essai == 2:
                raise RuntimeError(f"esptool a échoué deux fois (code {rc}). Vérifie le câble (de données) et le port USB "
                                   "choisi, et refais la manœuvre BOOT + RESET")
            guide("➜ Le module ne passe pas seul en mode installation : MAINTIENS le bouton BOOT, appuie UNE fois sur "
                  "RESET, puis relâche BOOT. Nouvel essai dans 15 s…")
            time.sleep(15)
            guide("")


def fw_local_marque(a, zeph, connu=True):
    """Avertissement si le fichier local n'est pas de la même marque que le module, sinon "". zeph : version ZephCore du
    module (fw_zeph), None s'il n'en a pas ; connu : False si le module n'a ni MeshCore ni ZephCore."""
    m = a.get("marque")
    suite = ("Les deux ne rangent pas la mémoire de la même façon : le nom, la clé et TOUS les réglages seront perdus. "
             "Pour un répéteur, « Passer à … » dans « Installer un module » les reprend.")
    if m == "ZephCore" and not zeph and connu:
        return f"\n\nATTENTION, AUTRE MARQUE : ce fichier est un ZephCore, et le module est en MeshCore officiel. {suite}"
    if zeph and m != "ZephCore":
        quoi = "est un MeshCore" if m else "n'est pas un ZephCore"
        return f"\n\nATTENTION, AUTRE MARQUE : ce fichier {quoi}, et le module est en ZephCore. {suite}"
    return ""


def fw_local_alertes(a, carte, famille=None, meshcore=None, role=""):
    """Avertissements avant d'installer un fichier local. famille : nrf52 / esp32 / rp2040 du module, si on la connaît ;
    meshcore : False si le module n'a pas MeshCore."""
    txt = (f"\n\nFIRMWARE NON OFFICIEL, pour puce {a['puce']}. TiltoCore ne peut pas vérifier qu'il est fait pour cette "
           f"carte ({carte}) : une autre carte avec la même puce peut avoir un autre câblage.")
    if role:
        txt += f" Vérifie aussi que c'est bien un firmware « {role} »."
    fam = "nrf52" if a["puce"] == "nRF52" else "esp32" if a["puce"].startswith("ESP32") else "rp2040"
    if famille in ("nrf52", "esp32", "rp2040") and famille != fam:
        txt += f"\n\nATTENTION : le module est un {famille.upper()}, pas ce type de puce."
    if a["forme"] == "bin" and meshcore is False:
        txt += ("\n\nATTENTION : ce fichier contient le programme seul. Il ne démarre que si le module a déjà MeshCore ; "
                "pour un module neuf, prends le fichier « merged ».")
    return txt


FW_FORMES = {"bin": "programme seul", "merged": "complet : efface les réglages", "uf2": "copie USB",
             "zip": "paquet Bluetooth"}


def fw_choisir_fichier(app, parent):
    """Boîte de sélection de fichier du système, dans le dernier dossier utilisé. Renvoie le chemin, ou ""."""
    from tkinter import filedialog
    d = app.cfg.get("firmware_dossier") or ""
    path = filedialog.askopenfilename(
        parent=parent, title="Firmware à installer", initialdir=d if os.path.isdir(d) else None,
        filetypes=[("Firmware (.bin, .uf2, .zip)", "*.bin *.uf2 *.zip"), ("Tous les fichiers", "*.*")])
    if not path:
        return ""
    path = os.path.normpath(path)
    app.cfg["firmware_dossier"] = os.path.dirname(path)
    save_config(app.cfg)
    return path


def fw_precharger(files, esp, say):
    """Module pas branché : met en stock tous les fichiers de la carte (et l'outil esptool pour un ESP32), pour pouvoir
    le flasher plus tard sans Internet. Renvoie True si tout est prêt."""
    files = [a for a in files if a]
    ok = bool(files)
    for a in files:
        if stock_octets(a) is not None:
            say(f"{a['nom']} : déjà dans le dossier firmware.\n", "ok")
            continue
        try:
            fw_fetch(a, say)
        except Exception as e:
            ok = False
            say(f"✖ {a['nom']} : {e}\n", "err")
    if esp:
        try:
            ensure_esptool(say)
        except Exception as e:
            ok = False
            say(f"✖ outil esptool : {e}\n", "err")
    say("\n✔ Tout est prêt : ce type de module peut être flashé sans Internet. Branche-le en USB, puis relance "
        "l'installation.\n" if ok else
        "\nTout n'a pas pu être préparé : réessaie avec Internet avant de partir.\n", "ok" if ok else "err")
    return ok


def fichiers_de_carte(boards, board, otafix=None):
    """Tous les fichiers d'une carte : firmware (toutes les formes) et bootloader OTAFIX si c'est un nRF52."""
    b = (boards or {}).get(board) or {}
    out = list(b.values())
    if "uf2" in b and "zip" in b and otafix:
        out += list(((otafix.get("boards") or {}).get(otafix_board(board)) or {}).values())
    return out


def _stock_recents(genre, cle):
    """Fichiers en stock d'un genre : pour chaque carte (cle(nom)), seulement ceux de sa version la plus récente."""
    par = {}
    for nom, x in stock_lire()["fichiers"].items():
        if x.get("genre") == genre:
            par.setdefault(cle(nom), []).append((fw_version(x.get("version") or "") or (0,), nom, x))
    out = []
    for lst in par.values():
        top = max(v for v, _n, _x in lst)
        out += [{"nom": n, "url": x.get("url", ""), "taille": x.get("taille", 0), "sha256": x["sha256"],
                 "version": x.get("version", "")} for v, n, x in lst if v == top]
    return out


def ouvrir_stock():
    """Ouvre le dossier des firmwares gardés dans l'explorateur de fichiers."""
    import subprocess
    try:
        os.makedirs(FW_STOCK_DIR, exist_ok=True)
        if IS_WIN:
            os.startfile(FW_STOCK_DIR)
        else:
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", FW_STOCK_DIR])
    except Exception as e:
        messagebox.showerror("TiltoCore", f"Impossible d'ouvrir le dossier {FW_STOCK_DIR} : {e}")


def fw_stock(role):
    """Comme fw_latest, avec les seuls fichiers en stock ("hors_ligne": True) ; None s'il n'y en a pas."""
    assets = _stock_recents(role, lambda n: re.split(r"-v?\d+\.\d+", n)[0])
    if not assets:
        return None
    ver = max((a["version"] for a in assets), key=lambda v: fw_version(v) or (0,))
    return {"tag": "", "version": ver, "page": f"https://github.com/{FW_REPO}/releases", "assets": assets,
            "hors_ligne": True, "noms": stock_lire()["noms"].get(role) or []}


def otafix_stock():
    """Comme otafix_latest, avec les seuls bootloaders en stock ; None s'il n'y en a pas."""
    assets = _stock_recents("otafix", lambda n: re.sub(r"^update-", "", n).split("_bootloader-")[0])
    if not assets:
        return None
    return {"tag": "", "version": max((a["version"] for a in assets), key=lambda v: fw_version(v) or (0,)),
            "page": f"https://github.com/{OTAFIX_REPO}/releases", "boards": _otafix_boards(assets), "hors_ligne": True}


def fw_guess_rel(model, boards, rel, pat, tx_max=None):
    """fw_guess_board, prudent hors ligne : (carte, None), ou (None, carte reconnue mais pas en stock)."""
    noms = (rel or {}).get("noms") if (rel or {}).get("hors_ligne") else None
    toutes = fw_boards([{"nom": n} for n in noms], pat) if noms else boards
    g = fw_guess_board(model, toutes, tx_max)
    return (g, None) if g in boards else (None, g)


def bootloader_info(text):
    """Analyse INFO_UF2.TXT (ou une chaîne d'identification) : {"texte", "otafix" (version ou ""), "modele"}."""
    first = ""
    for line in (text or "").splitlines():
        if "bootloader" in line.lower():
            first = line.strip()
            break
    m = re.search(r"OTAFIX\s*([\d.]+)", text or "", re.I)
    mo = re.search(r"^Model:\s*(.+)$", text or "", re.M)
    return {"texte": first or (text or "").strip()[:80], "otafix": m.group(1) if m else "",
            "modele": mo.group(1).strip() if mo else ""}


# ---------------------------------------------------------------- DFU Bluetooth nRF52 (bootloader Adafruit)
DFU_SERVICE = "00001530-1212-efde-1523-785feabcd123"
DFU_CTRL = "00001531-1212-efde-1523-785feabcd123"      # point de contrôle (écriture + notifications)
DFU_PACKET = "00001532-1212-efde-1523-785feabcd123"    # données (écriture sans réponse)
DFU_NAME_RX = re.compile(r"(dfu|_ota)$|^adadfu", re.I)
OTAFIX_NAME_RX = re.compile(r"_(ota|dfu)$", re.I)     # « RAK4631_OTA », « 4631_DFU » ; Adafruit d'origine : « AdaDFU »


def dfu_package_sdbl(zdata):
    """(init .dat, image .bin, taille SoftDevice, taille bootloader) d'un paquet bootloader (.zip)."""
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(zdata)) as z:
        man = json.loads(z.read("manifest.json")).get("manifest", {})
        p = man.get("softdevice_bootloader")
        if p:
            return z.read(p["dat_file"]), z.read(p["bin_file"]), int(p["sd_size"]), int(p["bl_size"])
        p = man.get("bootloader")
        if p:
            img = z.read(p["bin_file"])
            return z.read(p["dat_file"]), img, 0, len(img)
    raise RuntimeError("ce paquet ne contient pas de bootloader")


def dfu_package(zdata):
    """(init .dat, image .bin) d'un paquet DFU nRF52 (.zip adafruit-nrfutil) ; application seule."""
    import io
    import zipfile
    with zipfile.ZipFile(io.BytesIO(zdata)) as z:
        man = json.loads(z.read("manifest.json")).get("manifest", {})
        if any(k in man for k in ("softdevice", "bootloader", "softdevice_bootloader")):
            raise RuntimeError("ce paquet contient un bootloader ou un SoftDevice : pas installé à distance")
        app = man.get("application")
        if not app:
            raise RuntimeError("paquet DFU sans application")
        return z.read(app["dat_file"]), z.read(app["bin_file"])


class DfuCancelled(Exception):
    pass


async def dfu_find(timeout=120, say=None, cancel=None):
    """Cherche un module nRF52 en mode DFU Bluetooth (service DFU ou nom « …_DFU », « …_OTA », « AdaDFU »)."""
    t_end = time.time() + timeout
    while time.time() < t_end:
        if cancel and cancel():
            raise DfuCancelled()
        found = await BleakScanner.discover(timeout=6.0, return_adv=True)
        cand = []
        for dev, adv in found.values():
            name = adv.local_name or dev.name or ""
            uu = [u.lower() for u in (adv.service_uuids or [])]
            if DFU_SERVICE in uu or DFU_NAME_RX.search(name):
                cand.append((adv.rssi if adv.rssi is not None else -999, dev, name))
        if cand:
            cand.sort(key=lambda c: c[0], reverse=True)
            return cand[0][1], cand[0][2], cand[0][0], len(cand)
        if say:
            say(f"\rRecherche du répéteur en mode DFU… ({int(t_end - time.time())} s)\n")
    return None


async def dfu_buttonless(address, say=None):
    """Compagnon nRF52 connecté par Bluetooth : son firmware publie le service DFU d'Adafruit (réservé aux
    appareils appairés). Écrire START DFU sur le point de contrôle le fait redémarrer en mode DFU."""
    from bleak import BleakClient
    async with BleakClient(address, timeout=30.0) as c:
        try:
            await c.pair()                       # déjà appairé (code PIN) : sans effet, sinon Windows le demande
        except Exception:
            pass
        try:
            await c.start_notify(DFU_CTRL, lambda *_: None)
        except Exception as e:
            raise RuntimeError(f"le module ne propose pas la mise à jour par Bluetooth ({e})")
        try:
            await c.write_gatt_char(DFU_CTRL, bytes([0x01, 0x04]), response=True)
        except Exception:
            pass                                 # le module redémarre aussitôt en mode DFU : liaison coupée
    return True


async def dfu_reset(dev):
    """Fait quitter le mode DFU : commande RESET, le bootloader relance le programme actuel."""
    from bleak import BleakClient
    async with BleakClient(dev, timeout=30.0) as c:
        try:
            await c.start_notify(DFU_CTRL, lambda *_: None)
        except Exception:
            pass
        try:
            await c.write_gatt_char(DFU_CTRL, bytes([0x06]), response=True)
        except Exception:
            pass                                       # le module redémarre et coupe la liaison : normal
    return True


async def dfu_legacy(dev, dat, img, say, prn=12, chunk=20, cancel=None, kind=0x04, sizes=None):
    """Envoi d'une application par le DFU Bluetooth « legacy » de Nordic (bootloader Adafruit / OTAFIX)."""
    from bleak import BleakClient
    notes = asyncio.Queue()

    def on_note(_, data):
        notes.put_nowait(bytes(data))

    async def response(op, timeout=60):
        t_end = time.time() + timeout
        while True:
            try:
                d = await asyncio.wait_for(notes.get(), timeout=max(0.1, t_end - time.time()))
            except asyncio.TimeoutError:
                raise RuntimeError(f"le bootloader ne répond pas (étape {op})")
            if len(d) >= 3 and d[0] == 0x10 and d[1] == op:
                if d[2] != 1:
                    raise RuntimeError(f"le bootloader refuse l'étape {op} (code {d[2]}"
                                       + {2: " : état invalide", 3: " : non supporté", 4: " : image trop grande",
                                          5: " : erreur CRC", 6: " : échec"}.get(d[2], "") + ")")
                return

    try:
        return await _dfu_legacy_run(BleakClient, dev, dat, img, say, prn, chunk, cancel, kind, sizes,
                                     notes, on_note, response)
    except DfuCancelled:
        raise
    except Exception as e:
        if "disconnect" in str(e).lower() or "annul" in str(e).lower():
            raise RuntimeError("liaison Bluetooth coupée par le module") from e
        raise


async def _dfu_legacy_run(BleakClient, dev, dat, img, say, prn, chunk, cancel, kind, sizes, notes, on_note,
                          response):
    async def send(data):
        for i in range(0, len(data), chunk):
            await c.write_gatt_char(DFU_PACKET, data[i:i + chunk], response=False)

    async with BleakClient(dev, timeout=30.0) as c:
        await c.start_notify(DFU_CTRL, on_note)
        await asyncio.sleep(1.0)                       # laisser la liaison se stabiliser (Windows)
        say("Connecté au bootloader. Préparation (effacement de la mémoire)…\n")
        await c.write_gatt_char(DFU_CTRL, bytes([0x01, kind]), response=True)            # START_DFU (4 = appli)
        await c.write_gatt_char(DFU_PACKET, struct_pack("<III", *(sizes or (0, 0, len(img)))), response=False)
        await response(0x01, 120)
        await c.write_gatt_char(DFU_CTRL, bytes([0x02, 0x00]), response=True)            # paramètres d'init
        await send(dat)
        await c.write_gatt_char(DFU_CTRL, bytes([0x02, 0x01]), response=True)
        await response(0x02)
        await c.write_gatt_char(DFU_CTRL, bytes([0x08, prn & 0xFF, prn >> 8]), response=True)
        await c.write_gatt_char(DFU_CTRL, bytes([0x03]), response=True)                  # réception de l'image
        n, last, t0 = 0, -1, time.time()
        for i in range(0, len(img), chunk):
            if cancel and cancel():
                raise DfuCancelled()
            await c.write_gatt_char(DFU_PACKET, img[i:i + chunk], response=False)
            n += 1
            if n % prn == 0 and i + chunk < len(img):
                while True:
                    try:
                        d = await asyncio.wait_for(notes.get(), timeout=20)
                    except asyncio.TimeoutError:
                        raise RuntimeError("transfert interrompu (le répéteur ne confirme plus la réception)")
                    if d[:1] == b"\x11":
                        break
                    if d[:1] == b"\x10" and len(d) >= 3 and d[2] != 1:
                        raise RuntimeError(f"le bootloader a interrompu le transfert (code {d[2]})")
            pct = min(100, (i + chunk) * 100 // len(img))
            if pct // 2 != last:
                last = pct // 2
                left = (time.time() - t0) * (len(img) - i) / max(i, 1)
                say(f"\rEnvoi : {pct} %" + (f"  (encore ~{int(left)} s)" if i else "") + "\n")
        await response(0x03, 60)
        say("Image reçue. Vérification par le bootloader…\n")
        await c.write_gatt_char(DFU_CTRL, bytes([0x04]), response=True)                  # VALIDATE
        await response(0x04, 60)
        try:
            await c.write_gatt_char(DFU_CTRL, bytes([0x05]), response=True)              # ACTIVATE_AND_RESET
        except Exception:
            pass                                       # le module redémarre et coupe la liaison : normal
    return True


def struct_pack(fmt, *v):
    import struct
    return struct.pack(fmt, *v)


def a_zeph(b):
    """Vrai si ces fichiers de carte sont ceux de ZephCore."""
    return any(a.get("genre") == "zephcore" for a in (b or {}).values())


# ---------------------------------------------------------------- outils USB (esptool, passage en bootloader)
def esptool_cmd(*args):
    import subprocess
    py = venv_python()
    return subprocess.run([py, "-m", "esptool", *args], capture_output=True, text=True, timeout=90,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ensure_esptool(say):
    import subprocess
    if esptool_cmd("version").returncode == 0:
        return
    say("Installation de l'outil esptool (une seule fois)…\n")
    r = subprocess.run([venv_python(), "-m", "pip", "install", "esptool"], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("installation d'esptool impossible : " + (r.stderr or r.stdout)[-300:])


def touch_1200(port):
    """« 1200 bauds » : un firmware nRF52 (cœur Adafruit) redémarre alors en mode bootloader (lecteur USB)."""
    try:
        import serial
        s = serial.Serial(port, 1200)
        time.sleep(0.2)
        s.close()
        return True
    except Exception as e:
        log.info("Passage 1200 bauds %s : %s", port, e)
        return False
