# -*- coding: utf-8 -*-
"""
TiltoCore - envoi / réception de messages sur les canaux # d'un module
MeshCore Companion en Bluetooth (BLE), depuis Windows.

Dépendances : meshcore (pip install meshcore), qui installe bleak.
"""
import asyncio
import collections
import datetime
import hashlib
import hmac
import json
import math
import logging
import urllib.parse
import os
import queue
import re
import shutil
import socket
import sys
import threading
import time
import unicodedata
import urllib.request
import webbrowser
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import tkinter.font as tkfont

APP_DIR = os.path.dirname(os.path.abspath(__file__))
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
OS_NAME = "Windows" if IS_WIN else "macOS" if IS_MAC else "Linux"
UI_FONT = "Segoe UI" if IS_WIN else "Helvetica Neue" if IS_MAC else "DejaVu Sans"
MONO_FONT = "Consolas" if IS_WIN else "Menlo" if IS_MAC else "DejaVu Sans Mono"
INSTALLER = "Installer.bat" if IS_WIN else "installer.sh"


def venv_python(gui=False):
    """Interpréteur Python de l'application (celui du venv) : python.exe / pythonw.exe sous Windows."""
    exe = sys.executable
    if IS_WIN:
        d = os.path.dirname(exe)
        cand = os.path.join(d, "pythonw.exe" if gui else "python.exe")
        if os.path.exists(cand):
            return cand
    return exe


def _rotate_log():
    """Journal trop gros (réglage Archives) : il devient tiltocore.log.1 (l'ancien .1 est écrasé)."""
    path = os.path.join(APP_DIR, "tiltocore.log")
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
            mo = float(json.load(f).get("arch_journal_mo", 5) or 0)
    except Exception:
        mo = 5
    try:
        if mo > 0 and os.path.getsize(path) > mo * 1024 * 1024:
            os.replace(path, path + ".1")
    except OSError:
        pass


_rotate_log()
logging.basicConfig(filename=os.path.join(APP_DIR, "tiltocore.log"), level=logging.INFO,
                    format="%(asctime)s %(levelname)s %(name)s: %(message)s", encoding="utf-8")
log = logging.getLogger("app")

from bleak import BleakScanner
try:
    from bleak.exc import BleakBluetoothNotAvailableError
except Exception:
    BleakBluetoothNotAvailableError = None
from meshcore import MeshCore, EventType

try:                                   # QR code (optionnel)
    import qrcode
    from PIL import ImageTk
except Exception:
    qrcode = None

try:                                   # icône dans la zone de notification (optionnel)
    import pystray
    from PIL import Image, ImageDraw
except Exception:
    pystray = None

CONFIG_FILE = os.path.join(APP_DIR, "config.json")
MODULES_DIR = os.path.join(APP_DIR, "modules")
# Données propres à un module (dossier modules/<4 premiers caractères hex de sa clé>) ;
# avant la première connexion d'une version « par module », ce sont les anciens fichiers à la racine.
DATA_DIR = APP_DIR
LOG_DIR = os.path.join(APP_DIR, "historique")
# réglages propres au module (module.json) ; tous les autres restent dans config.json (communs)
MODULE_KEYS = ("mon_nom", "canal", "canaux_connus", "canaux_refuses", "regions", "region_attendue",
               "hash_octets", "mon_relais", "lus", "observateur", "noms_utilises", "privees")
LEGACY_FILES = ("voisins.json", "canaux_detectes.json", "radio.json", "noeuds_tiltocore.kml")
MODULE_INFO = {}                   # {"id", "nom", "cle"} du module dont les données sont chargées

DEFAULT_CONFIG = {
    "appareil": "Tilto-mobil",
    "adresse": "",
    "tcp_actif": False,            # serveur de commandes TCP (désactivé par défaut)
    "demarrage_windows": False,    # reflet de la clé « Run » du registre (la vraie référence)
    "demarrage_reduit": True,      # au démarrage de Windows : directement près de l'horloge
    "tcp_port": 868,
    "tcp_ecoute": "127.0.0.1",     # "0.0.0.0" pour accepter les autres PC du réseau
    "tcp_motdepasse": "",          # si non vide : commande AUTH obligatoire
    "tri_envoi": True,             # True = tri par heure d'envoi, False = heure de réception
    "mon_nom": "",                 # nom du module (pour reconnaître les messages émis)
    "canal": "",                   # dernier canal affiché (rouvert au démarrage)
    "canaux_connus": [],           # canaux déjà vus sur le module
    "reduire_dans_zone_notif": True,
    "carte": "google",             # "google" ou "osm" (OpenStreetMap) pour les positions GPS
    "verif_messages_minutes": 10,  # vérifie la file du module toutes les N minutes (0 = jamais)
    "regions": {},                 # région choisie par canal (pour le lien de partage)
    "hash_octets": 2,              # taille des identifiants de nœud dans les chemins (1, 2 ou 3)
    "region_attendue": "be",
    "mon_relais": "",              # nom ou ID de mon répéteur (distance par défaut si mon module n'a pas de
                                   # position) ; vide = le voisin direct répéteur le plus entendu       # région par défaut attendue sur le module (affichée en rouge sinon)
    "notifications": "tous",       # notification Windows si la fenêtre est réduite :
                                   # "tous", "mentions" (seulement si on te cite) ou "non"
    "notif_quand": "sans_focus",   # "reduite" = fenêtre réduite seulement,
                                   # "sans_focus" = aussi quand TiltoCore n'est pas la fenêtre active
    "canaux_refuses": [],          # canaux détectés refusés, plus proposés ("#nom" ou "hash:xx")
    "afficher_detectes_nom": True,     # liste principale : canaux détectés identifiés (mauves)
    "afficher_detectes_inconnus": True,  # liste principale : canaux détectés sans nom (orange)
    "verif_maj_jours": 7,          # vérifie les nouvelles versions tous les N jours (0 = jamais)
    # archives : 0 = pas de limite / jamais
    "arch_radio_max": 2000,        # paquets radio gardés (radio.json)
    "arch_radio_jours": 0,         # … et pas plus vieux que N jours
    "arch_historique_jours": 0,    # messages des canaux (historique/) plus vieux que N jours effacés
    "arch_voisins_jours": 0,       # nœuds non entendus depuis N jours oubliés (voisins.json)
    "arch_detectes_jours": 0,      # canaux détectés non vus depuis N jours oubliés
    "arch_journal_mo": 5,          # tiltocore.log : archivé en .log.1 au démarrage au-delà de N Mo
    "arch_nettoyage_jours": 7,     # nettoyage automatique tous les N jours
    "arch_dernier_nettoyage": "",
    "derniere_verif_maj": "",
    "maj_disponibles": [],
    "pin_ble": "",                 # Linux : code PIN d'appairage Bluetooth du module (souvent 123456)
    "maj_app_auto": True,          # vérifie les nouvelles versions de TiltoCore sur GitHub (au démarrage + 1×/jour)
    "depot_github": "Tilto/TiltoCore",
    "maj_app_ignoree": "",         # version que l'utilisateur a choisi d'ignorer
    "canaux_communs": True,        # ajoute au fichier local les noms de la liste commune (GitHub), 1×/jour
    "canaux_communs_dernier": "",  # résultat de la dernière synchronisation
    "cles_carte": True,            # clés manquantes cherchées sur la carte publique MeshCore (tous les 3 jours)
    "cles_carte_dernier": "",      # résultat de la dernière recherche
    "cles_carte_date": "",         # date de la dernière recherche (AAAA-MM-JJ HH:MM:SS)
    "carte_publier": True,         # publie mes modules sur la carte publique MeshCore (1×/jour)
    "carte_publier_dernier": "",
    "carte_publier_date": "",
    "mes_repeteurs": {},           # répéteurs où je me suis connecté en admin : {clé: nom} (publiés sur la carte)
}
PUBLIC_KEY = "8b3387e9c5cdea6ac9e5edbaa115cd72"
VERSION = "1.6.3"
LICENCE = "Creative Commons BY-NC-SA 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr"
AUTEUR = "Tilto / Pascal Duc"
PROJET_URL = "https://tchiniss.net/"
INSTANCE_PORT = 48868              # port local (127.0.0.1) utilisé pour éviter une 2e instance


def wake_other_instance():
    """Si TiltoCore tourne déjà, lui demande de se montrer. Retourne True dans ce cas."""
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=1.5) as s:
            s.sendall(b"TILTOCORE SHOW\n")
            return s.recv(64).startswith(b"OK")
    except OSError:
        return False


def listen_for_instances(ui_queue):
    """Écoute les demandes d'une nouvelle instance (dans un thread)."""
    try:
        srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv.bind(("127.0.0.1", INSTANCE_PORT))
        srv.listen(5)
    except OSError as e:
        log.warning("Contrôle d'instance unique indisponible (port %d) : %s", INSTANCE_PORT, e)
        return

    def loop():
        while True:
            try:
                conn, _ = srv.accept()
                with conn:
                    conn.settimeout(2)
                    if conn.recv(64).startswith(b"TILTOCORE SHOW"):
                        conn.sendall(b"OK\n")
                        log.info("Nouvelle instance refusée : fenêtre existante affichée")
                        ui_queue.put(("tray_show", {}))
            except Exception:
                time.sleep(0.5)
    threading.Thread(target=loop, daemon=True).start()
DT_FMT = "%Y-%m-%d %H:%M:%S"
JOURS = ["lundi", "mardi", "mercredi", "jeudi", "vendredi", "samedi", "dimanche"]


def set_data_dir(path):
    """Change le dossier des données du module (historique, voisins, radio, canaux détectés)."""
    global DATA_DIR, LOG_DIR, NB_FILE, SCAN_FILE, RADIO_FILE
    DATA_DIR = path
    LOG_DIR = os.path.join(path, "historique")
    NB_FILE = os.path.join(path, "voisins.json")
    SCAN_FILE = os.path.join(path, "canaux_detectes.json")
    RADIO_FILE = os.path.join(path, "radio.json")


def module_file():
    return None if DATA_DIR == APP_DIR else os.path.join(DATA_DIR, "module.json")


def read_module_json(path):
    try:
        with open(os.path.join(path, "module.json"), encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if "tcp_actif" not in saved:       # config d'avant la case à cocher : un port non nul = actif
            saved["tcp_actif"] = bool(saved.get("tcp_port", 0))
            if not saved.get("tcp_port"):
                saved.pop("tcp_port", None)
        if "carte_publier_ok" not in saved:      # nouveau défaut : publication sur la carte cochée
            saved["carte_publier"] = True
            saved["carte_publier_ok"] = True
        cfg.update(saved)
    except Exception:
        pass
    mid = cfg.get("module_courant")
    if mid and os.path.isdir(os.path.join(MODULES_DIR, mid)):
        path = os.path.join(MODULES_DIR, mid)
        set_data_dir(path)
        mj = read_module_json(path)
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": mj.get("nom", ""), "cle": mj.get("cle", "")})
        reg = mj.get("reglages", {})
        for k in MODULE_KEYS:
            v = reg.get(k, DEFAULT_CONFIG.get(k))
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        cfg.setdefault("lus", {})
    return cfg


def save_config(cfg):
    """config.json = réglages communs ; modules/<id>/module.json = réglages du module chargé."""
    mf = module_file()
    try:
        common = {k: v for k, v in cfg.items() if not (mf and k in MODULE_KEYS)}
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(common, f, indent=2, ensure_ascii=False)
        if mf:
            data = {"nom": MODULE_INFO.get("nom", ""), "cle": MODULE_INFO.get("cle", ""),
                    "reglages": {k: cfg[k] for k in MODULE_KEYS if k in cfg}}
            tmp = mf + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, mf)
    except Exception:
        log.exception("Enregistrement de la configuration")


def module_dir_for(pubkey):
    """Dossier du module de clé `pubkey` : modules/<4 premiers caractères hex>, ou <id>-2… si un
    autre module (autre clé) a déjà pris ce nom."""
    base = (pubkey or "0000")[:4].lower()
    n = 1
    while True:
        mid = base if n == 1 else f"{base}-{n}"
        path = os.path.join(MODULES_DIR, mid)
        cle = read_module_json(path).get("cle", "")
        if not os.path.isdir(path) or not cle or cle.lower() == pubkey.lower():
            return mid, path
        n += 1


def legacy_data_present():
    return (os.path.isdir(os.path.join(APP_DIR, "historique"))
            or any(os.path.exists(os.path.join(APP_DIR, f)) for f in LEGACY_FILES))


def safe_filename(name):
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in name) or "canal"


def pv_key(cle):
    """Clé (= nom du fichier d'historique) d'une conversation privée : pv_ + 12 premiers hex de la clé."""
    return "pv_" + (cle or "")[:12].lower()


PV_STATUS = {"envoi": "⏳ envoi…", "recu": "✓ reçu", "sans_accuse": "✗ pas d'accusé de réception",
             "interrompu": "✗ envoi interrompu (TiltoCore fermé avant l'accusé)"}


def chan_key(c):
    """Clé stable d'un canal (= nom du fichier d historique, sans extension)."""
    return safe_filename(c["name"] or f"canal{c['idx']}")


def _clean(t):
    return str(t).replace("\t", " ").replace("\r", " ").replace("\n", " ")


URL_RE = re.compile(r'(?:https?://|www\.)[^\s<>"\']+', re.I)
GEO_RE = re.compile(r'geo:(-?\d{1,2}(?:\.\d+)?),\s*(-?\d{1,3}(?:\.\d+)?)', re.I)
GPS_RE = re.compile(r'(?<![\d.])(-?\d{1,2}\.\d{3,})\s*[,;/ ]\s*(-?\d{1,3}\.\d{3,})(?![\d.])')


def find_links(text, carte="google"):
    """Liste de (début, fin, url) pour les liens web et positions GPS d'un texte."""
    found = []
    for mo in URL_RE.finditer(text):
        a, b = mo.span()
        while b > a and text[b - 1] in ".,;:!?)]}>'\"":
            b -= 1
        url = text[a:b]
        if url.lower().startswith("www."):
            url = "http://" + url
        found.append((a, b, url))
    for mo in list(GEO_RE.finditer(text)) + list(GPS_RE.finditer(text)):
        a, b = mo.span()
        if any(a < fb and b > fa for fa, fb, _ in found):      # déjà dans une URL
            continue
        lat, lon = float(mo.group(1)), float(mo.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            continue
        if carte == "osm":
            url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=15/{lat}/{lon}"
        else:
            url = f"https://www.google.com/maps?q={lat},{lon}"
        found.append((a, b, url))
    return sorted(found)


def _pdt(t):
    try:
        return datetime.datetime.strptime(t.strip(), DT_FMT)
    except Exception:
        return None


class Store:
    """Historique de tous les messages, en mémoire et dans historique/<canal>.json.

    Un fichier JSON par canal :
      {"canal": "#liege", "cle": "_liege", "messages": [
         {"numero": 12, "date_envoi": "2026-12-12 21:31:04",
          "date_reception": "2026-12-12 21:31:05", "sens": "recu",
          "expediteur": "Bob", "snr": 5.25, "sauts": 2, "texte": "salut"}, ...]}
    numero = numéro unique et croissant des messages reçus (null pour les émis).
    sauts = nombre de répéteurs traversés (0 = reçu en direct, null = inconnu).
    """

    def __init__(self, folder):
        self.folder = folder
        self.lock = threading.RLock()
        self.msgs = []
        self.counter = 0
        os.makedirs(folder, exist_ok=True)

    def _path(self, key):
        return os.path.join(self.folder, key + ".json")

    def purge(self, cutoff):
        """Efface les messages reçus/émis avant `cutoff`. Renvoie le nombre effacé."""
        with self.lock:
            old = [m for m in self.msgs if m["recu"] < cutoff]
            if not old:
                return 0
            keys = {m["key"] for m in old}
            canals = {m["key"]: m["canal"] for m in old}
            self.msgs = [m for m in self.msgs if m["recu"] >= cutoff]
            for key in keys:
                if any(m["key"] == key for m in self.msgs):
                    self._save(key)
                else:                       # plus aucun message : fichier vide (le canal reste connu)
                    tmp = self._path(key) + ".tmp"
                    with open(tmp, "w", encoding="utf-8") as f:
                        json.dump({"canal": canals[key], "cle": key, "messages": []}, f, ensure_ascii=False)
                    os.replace(tmp, self._path(key))
            return len(old)

    @staticmethod
    def _to_json(m):
        return {"numero": m["n"],
                "date_envoi": f"{m['envoi']:{DT_FMT}}",
                "date_reception": f"{m['recu']:{DT_FMT}}",
                "sens": "emis" if m["sortant"] else "recu",
                "expediteur": m["de"], "snr": m["snr"], "rssi": m.get("rssi"), "sauts": m.get("sauts"),
                "chemin": m.get("chemin"), "texte": m["texte"],
                **({"statut": m["statut"]} if m.get("statut") else {}),
                **({"ts": m["ts"]} if m.get("ts") else {})}

    def _save(self, key):
        """Réécrit le fichier JSON du canal (écriture atomique)."""
        rows = [m for m in self.msgs if m["key"] == key]
        if not rows:
            return
        data = {"canal": rows[-1]["canal"], "cle": key,
                "messages": [self._to_json(m) for m in rows]}
        tmp = self._path(key) + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, self._path(key))

    # ---------------------------------------------------------- chargement
    def _load_json(self, key):
        with open(self._path(key), encoding="utf-8") as f:
            data = json.load(f)
        canal = data.get("canal") or ("#" + key[1:] if key.startswith("_") else key)
        rows = []
        for j in data.get("messages", []):
            envoi = _pdt(j.get("date_envoi", ""))
            if envoi is None:
                continue
            rows.append({"n": j.get("numero"), "key": key, "canal": canal, "envoi": envoi,
                         "recu": _pdt(j.get("date_reception", "")) or envoi,
                         "sortant": j.get("sens") == "emis", "de": j.get("expediteur", ""),
                         "snr": j.get("snr"), "rssi": j.get("rssi"), "sauts": j.get("sauts"),
                         "chemin": j.get("chemin"), "texte": j.get("texte", ""),
                         # envoi privé coupé par une fermeture de TiltoCore : plus d'accusé possible
                         "statut": "interrompu" if j.get("statut") == "envoi" else j.get("statut"),
                         "ts": j.get("ts")})
        return rows

    def _load_txt(self, key, my_name):
        """Ancien format texte (TAB), versions 1 et 2."""
        disp = "#" + key[1:] if key.startswith("_") else key
        rows = []
        with open(os.path.join(self.folder, key + ".txt"), encoding="utf-8", errors="replace") as f:
            lines = f.read().splitlines()
        for line in lines:
            if not line.strip():
                continue
            p = line.split("\t")
            if len(p) >= 8 and (p[0].isdigit() or p[0] == "-"):
                try:
                    snr = float(p[6]) if p[6] else None
                except ValueError:
                    snr = None
                m = {"n": int(p[0]) if p[0].isdigit() else None, "key": key,
                     "canal": p[4] or disp, "envoi": _pdt(p[1]), "recu": _pdt(p[2]),
                     "sortant": p[3] == "E", "de": p[5], "snr": snr,
                     "texte": "\t".join(p[7:])}
            elif len(p) >= 3:
                d = _pdt(p[0])
                m = {"n": None, "key": key, "canal": disp, "envoi": d, "recu": d,
                     "sortant": bool(my_name) and p[1] == my_name, "de": p[1],
                     "snr": None, "texte": "\t".join(p[2:]), "sans_numero": True}
            else:
                continue
            if m["envoi"] is None:
                continue
            if m["recu"] is None:
                m["recu"] = m["envoi"]
            rows.append(m)
        return rows

    def load(self, my_name):
        names = os.listdir(self.folder)
        json_keys = sorted(fn[:-5] for fn in names if fn.endswith(".json"))
        txt_keys = sorted(fn[:-4] for fn in names if fn.endswith(".txt"))
        allm, converted = [], set()
        for key in json_keys:
            try:
                allm += self._load_json(key)
            except Exception:
                log.exception("Lecture %s.json", key)
        for key in txt_keys:
            try:
                rows = self._load_txt(key, my_name)
            except Exception:
                log.exception("Lecture %s.txt", key)
                continue
            # évite les doublons si un .json existe déjà pour ce canal
            have = {(m["envoi"], m["de"], m["texte"]) for m in allm if m["key"] == key}
            allm += [m for m in rows if (m["envoi"], m["de"], m["texte"]) not in have]
            converted.add(key)
        self.counter = max([m["n"] for m in allm if m["n"]] or [0])
        sans = sorted([m for m in allm if m.pop("sans_numero", False) and not m["sortant"]],
                      key=lambda m: (m["envoi"], m["key"]))
        for m in sans:
            self.counter += 1
            m["n"] = self.counter
        with self.lock:
            self.msgs = allm
            # convertit les anciens fichiers texte en JSON, puis les range dans archive
            for key in converted:
                try:
                    self._save(key)
                    dest_dir = os.path.join(self.folder, "archive", "ancien_format_txt")
                    os.makedirs(dest_dir, exist_ok=True)
                    os.replace(os.path.join(self.folder, key + ".txt"),
                               os.path.join(dest_dir, key + ".txt"))
                    log.info("Historique %s converti en JSON", key)
                except Exception:
                    log.exception("Conversion %s", key)

    # ------------------------------------------------------------ écriture
    def set_status(self, m, statut):
        """Statut d'un message privé émis (envoi…, reçu, sans accusé)."""
        with self.lock:
            m["statut"] = statut
            try:
                self._save(m["key"])
            except Exception:
                log.exception("Écriture historique")

    def add(self, key, canal, envoi, recu, sortant, de, texte, snr=None, sauts=None, chemin=None, rssi=None):
        with self.lock:
            n = None
            if not sortant:
                self.counter += 1
                n = self.counter
            m = {"n": n, "key": key, "canal": canal, "envoi": envoi, "recu": recu,
                 "sortant": sortant, "de": de, "snr": snr, "sauts": sauts, "texte": texte,
                 "chemin": chemin, "rssi": rssi}
            self.msgs.append(m)
            try:
                self._save(key)
            except Exception:
                log.exception("Écriture historique")
            return m

    # ------------------------------------------------------------ lecture
    def channel(self, key):
        with self.lock:
            return [m for m in self.msgs if m["key"] == key]

    def received(self, key=None):
        with self.lock:
            sel = [m for m in self.msgs if not m["sortant"] and (key is None or m["key"] == key)]
        return sorted(sel, key=lambda m: m["n"])

    def get(self, n):
        with self.lock:
            return next((m for m in self.msgs if m["n"] == n), None)

    def keys_names(self):
        """{clé: nom du canal} pour tous les canaux présents dans l'historique."""
        with self.lock:
            return {m["key"]: m["canal"] for m in self.msgs}

    def archive(self, key):
        """Déplace l'historique du canal dans historique/archive et l'oublie."""
        with self.lock:
            self.msgs = [m for m in self.msgs if m["key"] != key]
            src = self._path(key)
            if os.path.exists(src):
                dest_dir = os.path.join(self.folder, "archive")
                os.makedirs(dest_dir, exist_ok=True)
                dest = os.path.join(dest_dir, f"{key}_{datetime.datetime.now():%Y%m%d-%H%M%S}.json")
                os.replace(src, dest)
                return dest
        return None

    def max_n(self, key=None):
        with self.lock:
            return max([m["n"] for m in self.msgs
                        if m["n"] and (key is None or m["key"] == key)] or [0])


# ======================================================================
#   MACROS (&meteo, &user… remplacées au moment de l'envoi d'un message)
# ======================================================================
MAX_BYTES = 140
OLD_AUTO_FILE = os.path.join(APP_DIR, "automatisations.json")    # ancien module (plus utilisé)
METEO_DEFAUT = {"lieu": "Liège", "latitude": 50.6326, "longitude": 5.5797}

# (nom, description) — l'ordre est celui de la fenêtre « Macros »
MACROS = [
    ("meteo", "météo actuelle du lieu réglé ci-dessous (Open-Meteo), avec min/max du jour"),
    ("date", "date du jour (jj/mm/aaaa)"),
    ("heure", "heure actuelle (hh:mm)"),
    ("jour", "jour de la semaine (lundi…)"),
    ("canal", "nom du canal où le message est envoyé"),
    ("moi", "nom de mon nœud"),
    ("gps", "position de mon module (latitude,longitude), ex. 50.838141,4.349876"),
    ("user", "auteur du dernier message reçu sur ce canal"),
    ("mention", "@[auteur du dernier message reçu] : le notifie dans son appli"),
    ("message", "texte du dernier message reçu sur ce canal"),
    ("snr", "SNR (dB) du dernier message reçu sur ce canal"),
    ("sauts", "nombre de sauts du dernier message reçu sur ce canal"),
]
MACRO_NAMES = tuple(n for n, _ in MACROS)
MACRO_RE = re.compile(r"&(" + "|".join(MACRO_NAMES) + r")\b", re.I)

WMO_FR = {
    0: "ciel clair", 1: "plutôt dégagé", 2: "partiellement nuageux", 3: "couvert",
    45: "brouillard", 48: "brouillard givrant",
    51: "bruine légère", 53: "bruine", 55: "bruine dense",
    56: "bruine verglaçante", 57: "bruine verglaçante",
    61: "pluie faible", 63: "pluie", 65: "forte pluie",
    66: "pluie verglaçante", 67: "pluie verglaçante",
    71: "neige faible", 73: "neige", 75: "forte neige", 77: "grains de neige",
    80: "averses", 81: "averses", 82: "fortes averses",
    85: "averses de neige", 86: "fortes averses de neige",
    95: "orage", 96: "orage avec grêle", 97: "fort orage", 99: "orage avec grêle",
}


def norm(t):
    """minuscules, sans accents, espaces simplifiés"""
    t = unicodedata.normalize("NFD", str(t).lower())
    t = "".join(c for c in t if unicodedata.category(c) != "Mn")
    return " ".join(t.split())


def cut_bytes(text, limit=MAX_BYTES):
    b = text.encode("utf-8")
    if len(b) <= limit:
        return text
    return b[:limit].decode("utf-8", "ignore").rstrip()


# ======================================================================
#   VÉRIFICATION DES MISES À JOUR (information seulement, rien n'est installé)
# ======================================================================
UPD_PACKAGES = ["meshcore", "bleak", "pystray", "pillow", "qrcode", "paho-mqtt"]


def _vtuple(v):
    return tuple(int(x) for x in re.findall(r"\d+", str(v).split("!")[-1])[:4])


def check_updates():
    """Compare les versions installées aux dernières versions publiées."""
    import importlib.metadata as md
    import sys
    found = []

    def get_json(url):
        req = urllib.request.Request(url, headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=10) as r:
            return json.loads(r.read().decode("utf-8"))
    for pkg in UPD_PACKAGES:
        try:
            inst = md.version(pkg)
            latest = get_json(f"https://pypi.org/pypi/{pkg}/json")["info"]["version"]
            if _vtuple(latest) > _vtuple(inst):
                found.append({"nom": pkg, "installe": inst, "dispo": latest})
        except Exception as e:
            log.info("Vérif. version %s : %s", pkg, e)
    try:
        branch = f"{sys.version_info.major}.{sys.version_info.minor}"
        inst = ".".join(map(str, sys.version_info[:3]))
        info = get_json(f"https://endoflife.date/api/python/{branch}.json")
        # Les correctifs 3.12.x récents sont publiés en code source uniquement (pas
        # d'installateur Windows) : on ne signale que la fin de support de la branche.
        eol = info.get("eol")
        if isinstance(eol, str) and eol <= datetime.date.today().isoformat():
            found.append({"nom": f"python {branch} (fin de support le {eol})", "installe": inst,
                          "dispo": "version plus récente"})
    except Exception as e:
        log.info("Vérif. version Python : %s", e)
    return found


# ---------------------------------------------------------------- mise à jour de l'application (GitHub)
APP_FILES_KEEP = {"noms_canaux.json"}        # fichier partagé : fusionné, jamais écrasé


def check_app_release(repo):
    """Dernière version publiée sur GitHub (Releases). Renvoie un dict ou None si pas plus récente."""
    req = urllib.request.Request(f"https://api.github.com/repos/{repo}/releases/latest",
                                 headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=15) as r:
        rel = json.loads(r.read().decode("utf-8"))
    tag = (rel.get("tag_name") or "").lstrip("vV")
    if not tag or _vtuple(tag) <= _vtuple(VERSION):
        return None
    asset = next((a for a in rel.get("assets", [])
                  if re.fullmatch(rf"TiltoCore-{re.escape(tag)}\.zip", a.get("name", ""), re.I)), None)
    if asset is None:
        asset = next((a for a in rel.get("assets", []) if a.get("name", "").lower().endswith(".zip")), None)
    if asset is None:
        return None
    return {"version": tag, "titre": rel.get("name") or f"TiltoCore {tag}", "notes": rel.get("body") or "",
            "url": asset["browser_download_url"], "nom": asset["name"], "taille": asset.get("size", 0),
            "sha256": (asset.get("digest") or "").replace("sha256:", "").lower(), "page": rel.get("html_url", "")}


def install_app_update(info, progress=lambda t: None):
    """Télécharge le zip de la release, vérifie son empreinte, sauvegarde les fichiers actuels puis les
    remplace. noms_canaux.json est fusionné (les noms ajoutés par l'utilisateur sont gardés).
    Met à jour les librairies si requirements.txt a changé. Renvoie un texte de résumé."""
    import io
    import subprocess
    import tempfile
    import zipfile
    progress("téléchargement…")
    req = urllib.request.Request(info["url"], headers={"User-Agent": "TiltoCore"})
    with urllib.request.urlopen(req, timeout=60) as r:
        data = r.read()
    if info.get("sha256"):
        if hashlib.sha256(data).hexdigest() != info["sha256"]:
            raise RuntimeError("empreinte SHA-256 incorrecte : fichier abîmé ou modifié, mise à jour annulée")
    progress("décompression…")
    tmp = tempfile.mkdtemp(prefix="tiltocore_maj_")
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            for n in z.namelist():                   # pas de chemin qui sorte du dossier
                if n.startswith("/") or ".." in n.replace("\\", "/").split("/"):
                    raise RuntimeError(f"zip invalide ({n})")
            z.extractall(tmp)
        src = tmp
        subs = [d for d in os.listdir(tmp) if os.path.isdir(os.path.join(tmp, d))]
        if not os.path.exists(os.path.join(tmp, "tiltocore.pyw")) and len(subs) == 1:
            src = os.path.join(tmp, subs[0])
        if not os.path.exists(os.path.join(src, "tiltocore.pyw")):
            raise RuntimeError("le zip ne contient pas tiltocore.pyw")
        files = [f for f in os.listdir(src) if os.path.isfile(os.path.join(src, f))]
        progress("sauvegarde de la version actuelle…")
        bak = os.path.join(APP_DIR, "sauvegardes", f"avant_{info['version']}_(version_{VERSION})")
        os.makedirs(bak, exist_ok=True)
        old_req = ""
        try:
            with open(os.path.join(APP_DIR, "requirements.txt"), encoding="utf-8") as f:
                old_req = f.read()
        except OSError:
            pass
        for f in files:
            cur = os.path.join(APP_DIR, f)
            if os.path.exists(cur):
                shutil.copy2(cur, os.path.join(bak, f))
        progress("installation des fichiers…")
        for f in files:
            new, cur = os.path.join(src, f), os.path.join(APP_DIR, f)
            if f in APP_FILES_KEEP and os.path.exists(cur):
                try:                                  # fusion : on ajoute seulement les nouveaux noms
                    with open(cur, encoding="utf-8") as fh:
                        mine = json.load(fh)
                    with open(new, encoding="utf-8") as fh:
                        theirs = json.load(fh)
                    names = list(mine.get("noms", []))
                    added = [x for x in theirs.get("noms", []) if x not in names]
                    if added:
                        mine["noms"] = sorted(names + added, key=str.lower)
                        with open(cur + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump(mine, fh, ensure_ascii=False, indent=1)
                        os.replace(cur + ".tmp", cur)
                except Exception:
                    log.exception("Fusion %s", f)
                continue
            shutil.copy2(new, cur + ".maj")
            os.replace(cur + ".maj", cur)
        new_req = open(os.path.join(src, "requirements.txt"), encoding="utf-8").read() \
            if os.path.exists(os.path.join(src, "requirements.txt")) else old_req
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    msg = f"TiltoCore {info['version']} installé (ancienne version sauvegardée dans {bak})."
    if new_req.strip() != old_req.strip():
        progress("mise à jour des librairies (pip)…")
        py = venv_python()
        r = subprocess.run([py, "-m", "pip", "install", "-r", os.path.join(APP_DIR, "requirements.txt")],
                           cwd=APP_DIR, capture_output=True, text=True, timeout=900,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        log.info("pip (mise à jour %s) : code %s\n%s", info["version"], r.returncode, (r.stdout or "")[-2000:])
        if r.returncode != 0:
            msg += ("\n\nAttention : la mise à jour des librairies a échoué (détail dans tiltocore.log). "
                    f"Lance {INSTALLER} avant de redémarrer.")
        else:
            msg += "\nLibrairies mises à jour."
    log.info("Mise à jour de l'application : %s", msg)
    return msg


class Macros:
    """Remplace les macros &xxx d'un message sortant par leur valeur."""

    def __init__(self, worker):
        self.worker = worker
        self.meteo_cache = {}        # (lat, lon) -> (instant, texte)

    def meteo_cfg(self):
        cfg = dict(METEO_DEFAUT)
        cfg.update((self.worker.cfg or {}).get("meteo") or {})
        return cfg

    async def meteo(self):
        cfg = self.meteo_cfg()
        lat, lon = cfg.get("latitude"), cfg.get("longitude")
        if lat is None or lon is None:
            return "météo non configurée"
        key = (round(float(lat), 3), round(float(lon), 3))
        hit = self.meteo_cache.get(key)
        if hit and (time.time() - hit[0]) < 900:
            return hit[1]
        url = ("https://api.open-meteo.com/v1/forecast?"
               f"latitude={lat}&longitude={lon}"
               "&current=temperature_2m,weather_code,wind_speed_10m"
               "&daily=temperature_2m_max,temperature_2m_min&timezone=auto&forecast_days=1")

        def fetch():
            req = urllib.request.Request(url, headers={"User-Agent": "TiltoCore"})
            with urllib.request.urlopen(req, timeout=10) as r:
                return json.loads(r.read().decode("utf-8"))
        try:
            j = await asyncio.to_thread(fetch)
            cur, day = j["current"], j.get("daily", {})
            desc = WMO_FR.get(int(cur.get("weather_code", -1)), "?")
            txt = f"{cfg.get('lieu', '')} {cur['temperature_2m']:.0f}°C, {desc}, " \
                  f"vent {cur['wind_speed_10m']:.0f} km/h"
            if day.get("temperature_2m_min") and day.get("temperature_2m_max"):
                txt += f" ({day['temperature_2m_min'][0]:.0f}/{day['temperature_2m_max'][0]:.0f}°)"
            txt = txt.strip()
            self.meteo_cache[key] = (time.time(), txt)
            return txt
        except Exception as e:
            log.warning("Météo indisponible : %s", e)
            return "météo indisponible"

    def gps(self):
        si = (self.worker.mc.self_info or {}) if self.worker.mc else {}
        lat, lon = si.get("adv_lat"), si.get("adv_lon")
        if lat is None or lon is None:
            return "position inconnue (module non connecté)"
        if not lat and not lon:
            return "position non réglée sur le module"
        return f"{lat:.6f},{lon:.6f}"

    def values(self, key, canal):
        """Valeurs des macros (sans la météo) pour le canal de clé `key`."""
        now = datetime.datetime.now()
        last = next((m for m in reversed(self.worker.store.channel(key)) if not m["sortant"]), None) \
            if key else None
        de = last["de"] if last else ""
        return {
            "date": now.strftime("%d/%m/%Y"), "heure": now.strftime("%H:%M"),
            "jour": JOURS[now.weekday()], "canal": canal or "", "moi": self.worker.my_name or "",
            "gps": self.gps(),
            "user": de, "mention": f"@[{de}]" if de else "",
            "message": last["texte"] if last else "",
            "snr": "" if not last or last.get("snr") is None else f"{last['snr']:g}",
            "sauts": "" if not last or last.get("sauts") is None else str(last["sauts"]),
        }

    async def expand(self, text, key, canal):
        if not MACRO_RE.search(text or ""):
            return text
        vals = self.values(key, canal)
        if re.search(r"&meteo\b", text, re.I):
            vals["meteo"] = await self.meteo()
        out = MACRO_RE.sub(lambda mo: vals.get(mo.group(1).lower(), mo.group(0)), text)
        if len(out.encode("utf-8")) > MAX_BYTES:
            log.info("Message après macros trop long : coupé à %d octets", MAX_BYTES)
            out = cut_bytes(out)
        return out


def import_old_automations(cfg):
    """Reprend le lieu météo de l'ancien automatisations.json (module supprimé)."""
    if cfg.get("meteo") or not os.path.exists(OLD_AUTO_FILE):
        return False
    try:
        with open(OLD_AUTO_FILE, encoding="utf-8") as f:
            m = json.load(f).get("meteo") or {}
        if m.get("latitude") is not None and m.get("longitude") is not None:
            cfg["meteo"] = {"lieu": m.get("lieu", ""), "latitude": float(m["latitude"]),
                            "longitude": float(m["longitude"])}
            log.info("Lieu météo repris de automatisations.json : %s", cfg["meteo"]["lieu"])
            return True
    except Exception as e:
        log.info("automatisations.json illisible : %s", e)
    return False



# ======================================================================
#   VOISINS
# ======================================================================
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


class Neighbours:
    """Nœuds entendus par le module (annonces, paquets relayés, contacts, messages)."""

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
            # ne garde que les identifiants à la bonne taille (les autres seront recréés)
            self.direct = {k: v for k, v in d.get("voisins_directs", {}).items()
                           if k.startswith("nom:") or len(k) == 2 * self.hb}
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
                tmp = NB_FILE + ".tmp"
                with open(tmp, "w", encoding="utf-8") as f:
                    json.dump(data, f, ensure_ascii=False, indent=1)
                os.replace(tmp, NB_FILE)
            except Exception:
                log.exception("Sauvegarde voisins")

    def purge(self, cutoff):
        """Oublie les nœuds et voisins directs non entendus depuis `cutoff`."""
        lim = cutoff.strftime(DT_FMT)
        with self.lock:
            old = [k for k, n in self.nodes.items() if n.get("derniere") and n["derniere"] < lim]
            oldd = [k for k, d in self.direct.items() if d.get("derniere") and d["derniere"] < lim]
            for k in old:
                del self.nodes[k]
            for k in oldd:
                del self.direct[k]
        if old or oldd:
            self.save(force=True)
        return len(old) + len(oldd)

    def clear(self):
        with self.lock:
            self.nodes, self.direct = {}, {}
            self.since = datetime.datetime.now().strftime(DT_FMT)
            self.packets = 0
        self.save(force=True)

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
        out = [n.get("nom") or n["cle"][:8] for k, n in self.nodes.items()
               if n.get("cle", "").startswith(prefix)]
        return sorted(set(out))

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
            if c.get("out_path_len") == 0:
                # le module joint ce contact en direct : c'est un voisin direct
                pid = key[:2 * self.hb]
                when = n.get("derniere_annonce", "")
                d = self.direct.setdefault(pid, {"id": pid, "premiere": when, "paquets": 0,
                                                 "snr_total": 0.0, "snr_nb": 0})
                d["nom"] = n.get("nom") or d.get("nom")
                d["route_directe"] = True
                if when and when > d.get("derniere", ""):
                    d["derniere"] = when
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


# ======================================================================
#   DÉTECTION DES CANAUX QUI NE SONT PAS SUR LE MODULE
# ======================================================================
SCAN_FILE = os.path.join(APP_DIR, "canaux_detectes.json")
HASHTAG_RE = re.compile(r"(?<![\w#])#[A-Za-z0-9][\w.\-]{0,30}")
DEFAULT_NAMES = [
    # Canaux actifs (module + détectés)
    "#public", "#lghs", "#liege", "#bruxelles", "#bemesh", "#befr", "#wallonie-fr",
    "#todayinliege",
    # Canaux belges connus (Radio-Actief, LoraMesh, Meshpot)
    "#radio-actief", "#brussels", "#namur", "#charleroi", "#hainaut", "#bw",
    "#antwerpen", "#gent", "#brugge", "#limburg", "#leuven",
]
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
    try:
        with open(PRIV_FILE, encoding="utf-8") as fh:
            d = json.load(fh)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def priv_keys_save(d):
    tmp = PRIV_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(d, fh, indent=1)
    os.replace(tmp, PRIV_FILE)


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


def map_nodes_stream(wanted, timeout=60, progress=None):
    """Lit la liste publique des nœuds de la carte MeshCore (~60 Mo, ~80 000 nœuds) objet par objet, sans tout
    charger en mémoire, et ne garde que ceux dont le nom réduit (name_norm) est dans `wanted`."""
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
                if isinstance(o, dict) and o.get("public_key") and name_norm(o.get("adv_name")) in wanted:
                    found.append(o)
            txt = txt[pos:]
    return found, total


def sync_map_keys(nb, ref=None, progress=None):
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
    if not want:
        return 0, 0, 0
    found, total = map_nodes_stream(set(want), progress=progress)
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
    if ok:
        nb.save(force=True)
    return ok, len(names), total


def sync_common_names(timeout=15):
    """Liste commune des noms de canaux (noms_canaux.json sur GitHub) : les noms absents sont AJOUTÉS au
    fichier local ; les noms locaux ne sont jamais retirés. Renvoie le nombre de noms ajoutés (ou None)."""
    repo = "Tilto/TiltoCore"
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as fh:
            repo = json.load(fh).get("depot_github") or repo
    except (OSError, ValueError, AttributeError):
        pass
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/main/noms_canaux.json",
                                     headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8"))
        names = data.get("noms", []) if isinstance(data, dict) else data
        names = [n if n.startswith("#") else "#" + n for n in (str(x).strip() for x in names) if n]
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
    new = [n for n in names if n.lower().lstrip("#") not in have]
    if new:
        add_names_to_file(new)
    log.info("Liste commune des canaux : %d nom(s), %d ajouté(s) au fichier local", len(names), len(new))
    return len(new)


def add_names_to_file(names):
    """Ajoute à noms_canaux.json les canaux # installés qui n'y sont pas encore
    (les canaux privés n'y sont jamais mis : leur clé ne se déduit pas du nom)."""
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
        new = [n for n in names if n.lower().lstrip("#") not in have]
        if not new:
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

    def try_name(self, det_id, name):
        """Vérifie si « name » est le nom d'un canal inconnu ; l'identifie si oui."""
        name = name.strip()
        if not name.startswith("#"):
            name = "#" + name
        k, h = self.key_of(name)
        with self.lock:
            d = self.det.get(det_id)
            if not d or d.get("nom") or d["hash"] != h:
                return False
            if not any(self.mac_ok(k, mac, cr) for mac, cr in d.get("paquets", [])):
                return False
            self.add_candidate(name)
            self._identify(det_id, name, k)
        self.save(force=True)
        return True

    def _identify(self, det_id, name, key):
        """Transforme un canal inconnu en canal identifié (messages déchiffrés)."""
        d = self.det.pop(det_id)
        new = self.det.setdefault(name, {"nom": name, "hash": d["hash"], "premier": d["premier"],
                                         "nb": 0, "messages": []})
        new["nb"] += d.get("nb", 0)
        new["dernier"] = d.get("dernier", new.get("dernier"))
        for mac, cr in d.get("paquets", []):
            if self.mac_ok(key, mac, cr):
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
                for n, (k, h) in list(self.cands.items()):
                    if h == d["hash"] and any(self.mac_ok(k, mac, cr) for mac, cr in d.get("paquets", [])):
                        self._identify(det_id, n, k)
                        break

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


# ======================================================================
#   OBSERVATEUR MQTT (format meshcoretomqtt / CoreScope / LetsMesh)
# ======================================================================
try:
    import paho.mqtt.client as paho_mqtt
except Exception:
    paho_mqtt = None

OBS_DEFAULT = {
    "actif": False,
    "serveur": "",
    "port": 443,
    "transport": "websockets",      # "websockets" ou "tcp"
    "chemin_ws": "/",
    "tls": True,
    "auth": "jeton",                # "jeton" (signé par le module), "motdepasse" ou "aucune"
    "utilisateur": "",
    "motdepasse": "",
    "audience": "",                 # vide = adresse du serveur
    "iata": "",                     # code région à 3 lettres, ex. LGG
    "statut_retenu": True,          # message de statut « retain » (demandé par la plupart des analyseurs)
    "topic_packets": "meshcore/{IATA}/{PUBLIC_KEY}/packets",
    "topic_status": "meshcore/{IATA}/{PUBLIC_KEY}/status",
}
ROUTE_LETTERS = {0: "T", 1: "F", 2: "D", 3: "T"}


def _b64url(data):
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


NUS_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"     # service série BLE des modules MeshCore
BT_MESSAGES = {
    "off": "Le Bluetooth du PC est désactivé : active-le dans Paramètres > Bluetooth et appareils." if IS_WIN
           else "Le Bluetooth du PC est désactivé : active-le (paramètres du bureau, ou « bluetoothctl power on »).",
    "absent": "Aucun adaptateur Bluetooth trouvé sur ce PC (ou il est désactivé dans le Gestionnaire "
              "de périphériques)." if IS_WIN else
              "Aucun adaptateur Bluetooth trouvé (ou service bluetooth arrêté : « sudo systemctl start bluetooth »).",
    "no_le": "L'adaptateur Bluetooth de ce PC ne gère pas le Bluetooth Low Energy (BLE) nécessaire "
             "aux modules MeshCore.",
    "denied": "Windows refuse l'accès au Bluetooth à TiltoCore (Paramètres > Confidentialité > Radios).",
}


async def bt_state():
    """État du Bluetooth du PC : "ok", "off", "absent", "no_le", "denied" ou "inconnu"."""
    if IS_LINUX:
        return await bt_state_linux()
    if not IS_WIN:
        return "ok"
    try:
        from winrt.windows.devices.bluetooth import BluetoothAdapter
        from winrt.windows.devices.radios import RadioState
    except Exception as e:
        log.info("État Bluetooth non vérifiable : %s", e)
        return "inconnu"
    try:
        adapter = await asyncio.wait_for(BluetoothAdapter.get_default_async(), timeout=5)
        if adapter is None:
            return "absent"
        if not adapter.is_low_energy_supported or not adapter.is_central_role_supported:
            return "no_le"
        radio = await asyncio.wait_for(adapter.get_radio_async(), timeout=5)
        if radio is None:
            return "absent"
        return "ok" if radio.state == RadioState.ON else "off"
    except Exception as e:
        log.info("État Bluetooth : %s", e)
        return "inconnu"


async def bt_state_linux():
    """Linux (BlueZ) : état de l'adaptateur par « bluetoothctl show »."""
    if not shutil.which("bluetoothctl"):
        return "inconnu"
    try:
        p = await asyncio.create_subprocess_exec("bluetoothctl", "show", stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=5)
        txt = out.decode("utf-8", "replace")
    except Exception as e:
        log.info("État Bluetooth (bluetoothctl) : %s", e)
        return "inconnu"
    if "No default controller" in txt or "Controller" not in txt:
        return "absent"
    m = re.search(r"Powered:\s*(yes|no)", txt)
    if m and m.group(1) == "no":
        return "off"
    return "ok"


async def bt_bonded_linux(address):
    """Linux : le module est-il déjà appairé (lié) dans BlueZ ? True / False / None (inconnu)."""
    if not shutil.which("bluetoothctl") or not re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", address or ""):
        return None
    try:
        p = await asyncio.create_subprocess_exec("bluetoothctl", "info", address, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=5)
        txt = out.decode("utf-8", "replace")
    except Exception:
        return None
    if "not available" in txt or "Device " not in txt:
        return False
    return bool(re.search(r"(Paired|Bonded):\s*yes", txt))


def bt_code_from_error(exc):
    """Traduit une erreur de bleak « Bluetooth indisponible » en code d'état."""
    if BleakBluetoothNotAvailableError is None or not isinstance(exc, BleakBluetoothNotAvailableError):
        return None
    name = getattr(getattr(exc, "reason", None), "name", "")
    return {"NO_BLUETOOTH": "absent", "NO_BLE_CENTRAL_ROLE": "no_le", "POWERED_OFF": "off",
            "DENIED_BY_USER": "denied"}.get(name, "off")


class MqttObserver:
    """Publie les paquets radio reçus par le module vers un serveur MQTT d'analyse."""

    TOKEN_LIFE = 3600

    def __init__(self, worker):
        self.w = worker
        self.cfg = dict(OBS_DEFAULT)
        self.client = None
        self.state = "arrêté"
        self.sent = 0
        self.errors = 0
        self.token_exp = 0
        self.pub = ""
        self.lock = threading.Lock()
        self._status_task = None
        self._renew_task = None

    # ---------------------------------------------------------- outils
    def set_state(self, text):
        self.state = text
        log.info("Observateur MQTT : %s", text)
        self.w.post("obs_state", text=self.summary())

    def summary(self):
        if not self.cfg.get("actif"):
            return "Observateur : arrêté"
        return f"Observateur : {self.state}" + (f" · {self.sent} paquet(s)" if self.sent else "")

    def topic(self, kind):
        t = self.cfg.get("topic_" + kind) or OBS_DEFAULT["topic_" + kind]
        return t.replace("{IATA}", (self.cfg.get("iata") or "XXX").upper()).replace("{PUBLIC_KEY}", self.pub)

    async def make_token(self):
        """Jeton JWT signé par le module (Ed25519), comme meshcoretomqtt / LetsMesh."""
        now = int(time.time())
        aud = self.cfg.get("audience") or self.cfg.get("serveur")
        header = {"alg": "Ed25519", "typ": "JWT"}
        payload = {"publicKey": self.pub, "iat": now, "exp": now + self.TOKEN_LIFE}
        if aud:
            payload["aud"] = aud
        signing_input = (_b64url(json.dumps(header, separators=(",", ":")).encode()) + "." +
                         _b64url(json.dumps(payload, separators=(",", ":")).encode()))
        r = await asyncio.wait_for(self.w.mc.commands.sign(signing_input.encode("utf-8")), timeout=20)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError(f"le module refuse de signer ({getattr(r, 'payload', '')})")
        sig = (r.payload or {}).get("signature", b"")
        if len(sig) != 64:
            raise RuntimeError(f"signature inattendue ({len(sig)} octets)")
        self.token_exp = payload["exp"]
        return f"{signing_input}.{sig.hex().upper()}"

    def status_message(self, status):
        si = (self.w.mc.self_info or {}) if self.w.mc else {}
        msg = {"status": status, "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "origin": si.get("name", self.w.my_name), "origin_id": self.pub,
               "radio": f"{si.get('radio_freq', '?')},{si.get('radio_bw', '?')},{si.get('radio_sf', '?')},"
                        f"{si.get('radio_cr', '?')}",
               "model": getattr(self, "model", "unknown"), "firmware_version": getattr(self, "fw", "unknown"),
               "client_version": f"TiltoCore/{VERSION}"}
        if getattr(self, "stats", None):
            msg["stats"] = self.stats
        return json.dumps(msg, ensure_ascii=False)

    # ---------------------------------------------------------- démarrage / arrêt
    async def apply(self, cfg):
        """(Re)démarre l'observateur selon la configuration."""
        await self.stop()
        self.cfg = dict(OBS_DEFAULT)
        self.cfg.update(cfg or {})
        if not self.cfg.get("actif"):
            self.set_state("arrêté")
            return
        if paho_mqtt is None:
            self.set_state(f"librairie paho-mqtt absente (relance {INSTALLER})")
            return
        if not self.cfg.get("serveur") or not self.cfg.get("iata"):
            self.set_state("à configurer (serveur et code région)")
            return
        if not self.w.is_connected():
            self.set_state("en attente du module")
            return
        await self.start()

    async def start(self):
        mc = self.w.mc
        self.pub = (mc.self_info or {}).get("public_key", "").upper()
        if not self.pub:
            self.set_state("clé publique du module inconnue")
            return
        try:
            d = await self.w._q(mc.commands.send_device_query())
            self.model = (d or {}).get("model", "unknown")
            self.fw = (d or {}).get("ver", "unknown")
        except Exception:
            pass
        c = self.cfg
        user, pwd = None, None
        if c.get("auth") == "jeton":
            try:
                pwd = await self.make_token()
                user = f"v1_{self.pub}"
            except Exception as e:
                self.set_state(f"jeton impossible : {e}")
                return
        elif c.get("auth") == "motdepasse":
            user, pwd = c.get("utilisateur") or None, c.get("motdepasse") or None
        transport = "websockets" if c.get("transport") == "websockets" else "tcp"
        cid = ("tiltocore_" + self.pub[:12]).lower()
        cl = paho_mqtt.Client(paho_mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport=transport)
        if transport == "websockets":
            cl.ws_set_options(path=c.get("chemin_ws") or "/")
        if c.get("tls"):
            import ssl
            cl.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        if user is not None:
            cl.username_pw_set(user, pwd)
        cl.will_set(self.topic("status"), self.status_message("offline"), qos=0,
                    retain=bool(self.cfg.get("statut_retenu", True)))
        cl.on_connect = self._on_connect
        cl.on_disconnect = self._on_disconnect
        cl.reconnect_delay_set(5, 120)
        self.client = cl
        self.set_state(f"connexion à {c['serveur']}…")
        try:
            cl.connect_async(c["serveur"], int(c.get("port") or 443), keepalive=60)
            cl.loop_start()
        except Exception as e:
            self.set_state(f"connexion impossible : {e}")
            self.client = None
            return
        loop = asyncio.get_event_loop()
        self._status_task = loop.create_task(self._status_loop())
        if c.get("auth") == "jeton":
            self._renew_task = loop.create_task(self._renew_loop())

    async def stop(self):
        for t in (self._status_task, self._renew_task):
            if t:
                t.cancel()
        self._status_task = self._renew_task = None
        cl, self.client = self.client, None
        if cl:
            try:
                cl.publish(self.topic("status"), self.status_message("offline"), qos=0,
                           retain=bool(self.cfg.get("statut_retenu", True))).wait_for_publish(2)
            except Exception:
                pass
            try:
                cl.disconnect()
                cl.loop_stop()
            except Exception:
                pass

    # ---------------------------------------------------------- rappels paho (thread paho)
    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0 or str(reason_code) == "Success":
            self.set_state("connecté")
            client.publish(self.topic("status"), self.status_message("online"), qos=0,
                           retain=bool(self.cfg.get("statut_retenu", True)))
        else:
            self.set_state(f"refusé par le serveur ({reason_code})")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        if self.client is client:
            self.set_state(f"déconnecté ({reason_code}), nouvel essai…")

    # ---------------------------------------------------------- tâches périodiques
    async def _status_loop(self):
        while True:
            await asyncio.sleep(300)
            try:
                core = await self.w._q(self.w.mc.commands.get_stats_core()) if self.w.is_connected() else None
                rad = await self.w._q(self.w.mc.commands.get_stats_radio()) if self.w.is_connected() else None
                st = {}
                for src in (core or {}, rad or {}):
                    st.update({k: v for k, v in src.items() if isinstance(v, (int, float))})
                self.stats = st
                if self.client and self.client.is_connected():
                    self.client.publish(self.topic("status"), self.status_message("online"), qos=0,
                                        retain=bool(self.cfg.get("statut_retenu", True)))
            except Exception:
                log.exception("Statut observateur")

    async def _renew_loop(self):
        """Le jeton expire après 1 h : on en signe un nouveau et on se reconnecte."""
        while True:
            await asyncio.sleep(max(60, self.token_exp - time.time() - 300))
            if not (self.client and self.w.is_connected()):
                continue
            try:
                tok = await self.make_token()
                self.client.username_pw_set(f"v1_{self.pub}", tok)
                self.client.reconnect()
                log.info("Observateur MQTT : jeton renouvelé")
            except Exception as e:
                self.set_state(f"renouvellement du jeton impossible : {e}")

    # ---------------------------------------------------------- paquets
    def on_rx(self, p):
        cl = self.client
        if not cl or not cl.is_connected() or not p.get("payload"):
            return
        now = datetime.datetime.now(datetime.timezone.utc)
        loc = datetime.datetime.now()
        raw = p["payload"].upper()
        msg = {"origin": (self.w.mc.self_info or {}).get("name", self.w.my_name) if self.w.mc else self.w.my_name,
               "origin_id": self.pub, "timestamp": now.isoformat(),
               "type": "PACKET", "direction": "rx",
               "time": loc.strftime("%H:%M:%S"), "date": f"{loc.day}/{loc.month}/{loc.year}",
               "len": str(len(raw) // 2), "packet_type": str(p.get("payload_type", "")),
               "route": ROUTE_LETTERS.get(p.get("route_type"), "F"),
               "payload_len": str(len(p.get("pkt_payload") or b"") if isinstance(p.get("pkt_payload"), (bytes, bytearray))
                                  else max(0, len(raw) // 2 - 2 - len(p.get("path") or "") // 2)),
               "raw": raw,
               "SNR": f"{p['snr']:g}" if p.get("snr") is not None else "",
               "RSSI": str(p.get("rssi", "")),
               }
        if p.get("pkt_hash") is not None:
            msg["hash"] = f"{p['pkt_hash']:08X}"
        if msg["route"] == "D" and p.get("path"):
            msg["path"] = str(p["path"]).upper()
        try:
            r = cl.publish(self.topic("packets"), json.dumps(msg, ensure_ascii=False), qos=0)
            if r.rc == 0:
                self.sent += 1
                if self.sent % 20 == 1:
                    self.w.post("obs_state", text=self.summary())
            else:
                self.errors += 1
        except Exception:
            self.errors += 1


class MeshWorker:
    """Fait tourner la boucle asyncio + meshcore dans un thread séparé."""

    def __init__(self, ui_queue, store):
        self.ui = ui_queue
        self.store = store
        self.loop = asyncio.new_event_loop()
        self.mc = None
        self.max_channels = 8
        self.want = False
        self.target = None
        self.wake = None
        self.supervisor_task = None
        self.cfg = None                 # configuration de l'application (régions par canal…)
        self.poll_task = None
        self.poll_minutes = 10
        self.retry_soon = False
        self.fetch_lock = asyncio.Lock()
        self.macros = Macros(self)
        self.nb = Neighbours()
        self.scan = ChannelScanner()
        self.obs = MqttObserver(self)
        self.radio = RadioLog(self)
        self.channels = []
        self.default_scope = None
        self.my_name = "?"
        self.tcp_password = ""
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def post(self, kind, **data):
        self.ui.put((kind, data))

    # ------------------------------------------------------------------ BLE
    async def ble_scan(self):
        st = await bt_state()
        if st in BT_MESSAGES:
            log.info("Recherche impossible : Bluetooth %s", st)
            self.post("status", text="Bluetooth indisponible — " + BT_MESSAGES[st].split(" :")[0].split(" (")[0])
            self.post("error", text=BT_MESSAGES[st])
            self.post("scan", found=None)
            return
        self.post("status", text="Recherche des modules Bluetooth (8 s)…")
        found = []
        try:
            res = await BleakScanner.discover(timeout=8.0, return_adv=True)
            for addr, (dev, adv) in res.items():
                name = adv.local_name or dev.name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                log.info("Scan: %s %r rssi=%s uuids=%s", addr, name, adv.rssi, uuids)
                if "meshcore" in name.lower():
                    kind = "meshcore"
                elif NUS_UUID in uuids:
                    kind = "uart"          # service série Bluetooth utilisé par MeshCore (nom non standard)
                elif name.upper().startswith("ESP32") or name.upper().startswith("NRF"):
                    kind = "puce"          # nom par défaut de la puce : module au nom Bluetooth non réglé ?
                else:
                    kind = "autre"
                found.append({"adresse": addr, "nom": name, "rssi": adv.rssi, "type": kind})
        except Exception as e:
            code = bt_code_from_error(e)
            if code:
                log.info("Scan : Bluetooth %s (%s)", code, e)
                self.post("error", text=BT_MESSAGES[code])
            else:
                log.exception("Scan")
                self.post("error", text=f"Erreur pendant la recherche Bluetooth : {e}")
            self.post("scan", found=None)
            return
        self.post("scan", found=found)
        n = sum(1 for f in found if f["type"] != "autre")
        self.post("status", text=f"{n} module(s) MeshCore possible(s) trouvé(s)")

    # ------------------------------------------------ reconnexion automatique
    RETRY_SECONDS = 60

    def is_connected(self):
        if self.mc is None:
            return False
        try:
            ic = self.mc.is_connected
            return bool(ic() if callable(ic) else ic)
        except Exception:
            return False

    async def start_auto(self, target):
        """Active la connexion automatique vers `target` (adresse BLE)."""
        log.info("Connexion demandée (reconnexion automatique activée)")
        self.target = target
        self.want = True
        if self.wake is None:
            self.wake = asyncio.Event()
        if self.supervisor_task is None or self.supervisor_task.done():
            self.supervisor_task = asyncio.ensure_future(self._supervisor())
        if self.poll_task is None or self.poll_task.done():
            self.poll_task = asyncio.ensure_future(self._poll_loop())
        self.wake.set()
        self.post("auto", on=True)

    async def stop_auto(self):
        log.info("Déconnexion demandée (reconnexion automatique arrêtée)")
        self.want = False
        self.nb.save(force=True)
        self.radio.save(force=True)
        await self.obs.stop()
        if self.wake:
            self.wake.set()
        await self._close_mc()
        if self.want:          # « Connecter » recliqué pendant la déconnexion : ne pas écraser l'état
            return
        self.post("auto", on=False)
        self.post("link", up=False)
        self.post("status", text="Déconnecté (reconnexion automatique arrêtée)")

    async def _supervisor(self):
        last_bt = "ok"
        while True:
            delay = self.RETRY_SECONDS
            if self.want and self.target and not self.is_connected():
                st = await bt_state()
                if st in BT_MESSAGES:
                    # Bluetooth coupé : on surveille toutes les 5 s pour reconnecter dès son retour
                    if st != last_bt:
                        log.info("Bluetooth du PC : %s", st)
                        if st == "off":
                            self.post("notify", title="TiltoCore", text="Bluetooth du PC désactivé : "
                                      "reconnexion automatique dès qu'il sera réactivé.")
                    self.post("status", text="Bluetooth du PC indisponible — "
                                             "reconnexion automatique dès qu'il sera réactivé")
                    delay = 5
                else:
                    if last_bt in BT_MESSAGES:
                        log.info("Bluetooth du PC de nouveau disponible")
                    self.retry_soon = False
                    ok = await self._try_connect(self.target)
                    if self.retry_soon and self.want:
                        delay = 5
                    elif not ok and self.want:
                        nxt = datetime.datetime.now() + datetime.timedelta(seconds=self.RETRY_SECONDS)
                        self.post("status", text=f"Module occupé ou hors de portée — "
                                                 f"nouvel essai à {nxt:%H:%M:%S}")
                last_bt = st
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def drain(self, why):
        """Récupère tous les messages en attente dans la file du module."""
        if not self.is_connected():
            return 0
        async with self.fetch_lock:
            mc = self.mc
            task = getattr(mc, "_auto_fetch_task", None)
            if task is not None and not task.done():
                return 0          # la récupération sur notification est déjà en cours
            n = 0
            for _ in range(500):
                try:
                    r = await asyncio.wait_for(mc.commands.get_msg(timeout=5), timeout=8)
                except Exception as e:
                    log.warning("Lecture de la file (%s) : %s", why, e)
                    break
                if r is None or r.type in (EventType.NO_MORE_MSGS, EventType.ERROR):
                    break
                n += 1
                await asyncio.sleep(0.1)
        if n:
            log.info("%s : %d message(s) récupéré(s) dans la file du module", why, n)
        else:
            log.info("%s : file du module vide", why)
        return n

    async def _poll_loop(self):
        """Filet de sécurité si une notification du module a été manquée."""
        while True:
            minutes = self.poll_minutes or 0
            await asyncio.sleep(max(minutes * 60, 5) if minutes > 0 else 60)
            if minutes > 0 and self.want and self.is_connected():
                try:
                    await self.drain("Vérification périodique")
                except Exception:
                    log.exception("Vérification périodique")

    async def cleanup(self, cfg):
        """Nettoyage des archives selon les réglages. Renvoie un résumé."""
        now = datetime.datetime.now()

        def cut(key):
            try:
                j = float(cfg.get(key) or 0)
            except (TypeError, ValueError):
                j = 0
            return now - datetime.timedelta(days=j) if j > 0 else None

        def run():
            res = []
            self.radio.set_max(cfg.get("arch_radio_max", RadioLog.MAX))
            c = cut("arch_radio_jours")
            if c:
                n = self.radio.purge(c)
                if n:
                    res.append(f"{n} paquet(s) radio")
            self.radio.save(force=True)
            c = cut("arch_historique_jours")
            if c:
                n = self.store.purge(c)
                if n:
                    res.append(f"{n} message(s) de l'historique")
            c = cut("arch_voisins_jours")
            if c:
                n = self.nb.purge(c)
                if n:
                    res.append(f"{n} nœud(s)")
            c = cut("arch_detectes_jours")
            if c:
                n = self.scan.purge(c)
                if n:
                    res.append(f"{n} canal(aux) détecté(s)")
            return res
        res = await asyncio.to_thread(run)
        txt = ("effacé : " + ", ".join(res)) if res else "rien à effacer"
        log.info("Nettoyage des archives : %s", txt)
        self.post("archives_done", text=txt, changed=bool(res))
        return txt

    def _on_rx_log(self, event):
        try:
            rec = self.radio.add(event.payload or {})
            if rec:
                self.post("radio", rec=rec)
        except Exception:
            log.exception("Journal radio")
        try:
            self.nb.on_rx(event.payload or {})
        except Exception:
            log.exception("Paquet radio")
        try:
            self.obs.on_rx(event.payload or {})
        except Exception:
            log.exception("Observateur MQTT")
        try:
            if self.scan.on_rx(event.payload or {}):
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")

    def _on_new_contact(self, event):
        try:
            self.nb.on_contact(event.payload or {})
        except Exception:
            log.exception("Nouveau contact")

    async def read_contacts(self):
        """Lit la liste des contacts du module (nœuds connus)."""
        if not self.is_connected():
            return 0
        try:
            r = await asyncio.wait_for(self.mc.commands.get_contacts(), timeout=30)
        except Exception as e:
            log.warning("Lecture des contacts : %s", e)
            return 0
        if r is None or r.type == EventType.ERROR:
            return 0
        contacts = r.payload or {}
        for c in contacts.values():
            self.nb.on_contact(c)
        self.nb.save(force=True)
        log.info("%d contact(s) lus dans le module", len(contacts))
        self.post("nb_update")
        return len(contacts)

    async def _close_mc(self):
        mc, self.mc = self.mc, None
        if mc:
            try:
                await mc.stop_auto_message_fetching()
            except Exception:
                pass
            try:
                await asyncio.wait_for(mc.disconnect(), timeout=10)
            except Exception:
                pass

    def _on_disconnected(self, event):
        if self.obs.client:
            asyncio.ensure_future(self.obs.stop())
            self.obs.set_state("en attente du module")
        log.info("Déconnexion : %s", getattr(event, "payload", None))
        self.post("link", up=False)
        if self.want:
            self.post("status", text="Connexion perdue — nouvel essai dans 1 minute")

    async def switch_module(self, info, address):
        """Données par module : charge le dossier modules/<id> du module qui vient de se connecter
        (le crée si besoin ; y déplace les anciennes données la première fois)."""
        pub = (info.get("public_key") or "").lower()
        if not pub:
            return
        name = info.get("name", "")
        mid, path = module_dir_for(pub)
        if os.path.normcase(path) == os.path.normcase(DATA_DIR):
            nu = self.cfg.setdefault("noms_utilises", [])
            if MODULE_INFO.get("nom") != name or (name and name not in nu):   # le module a changé de nom
                MODULE_INFO["nom"] = name
                if name and name not in nu:
                    nu.append(name)
                save_config(self.cfg)
            return
        cfg = self.cfg
        # 1. enregistrer les données du module précédent
        self.nb.save(force=True)
        self.scan.save(force=True)
        self.radio.save(force=True)
        save_config(cfg)
        # 2. anciennes données (à la racine) : elles vont au module qui était utilisé avant la mise à jour
        migrate = (legacy_data_present() and not os.path.isdir(path)
                   and address == cfg.get("donnees_anciennes_adresse", cfg.get("adresse")))
        os.makedirs(path, exist_ok=True)
        if migrate:
            moved = []
            for f in ("historique",) + LEGACY_FILES:
                src = os.path.join(APP_DIR, f)
                if os.path.exists(src):
                    shutil.move(src, os.path.join(path, f))
                    moved.append(f)
            log.info("Données existantes déplacées dans modules\\%s : %s", mid, ", ".join(moved))
        # 3. réglages du module : ceux de son module.json, sinon (migration) les réglages actuels
        mj = read_module_json(path)
        if migrate:
            reglages = cfg.get("donnees_anciennes_reglages") or {k: cfg.get(k) for k in MODULE_KEYS if k in cfg}
        else:
            reglages = mj.get("reglages", {})
        for k in MODULE_KEYS:
            v = reglages.get(k, DEFAULT_CONFIG.get(k))
            cfg[k] = json.loads(json.dumps(v)) if v is not None else None
            if v is None:
                cfg.pop(k, None)
        set_data_dir(path)
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": name, "cle": pub})
        cfg["module_courant"] = mid
        if migrate:
            cfg.pop("donnees_anciennes_adresse", None)
            cfg.pop("donnees_anciennes_reglages", None)
        if not isinstance(cfg.get("lus"), dict):
            cfg["lus"] = {}
        if name and name not in cfg.setdefault("noms_utilises", []):
            cfg["noms_utilises"].append(name)
        save_config(cfg)
        # 4. recharger les données de ce module
        store = Store(LOG_DIR)
        store.load(name)
        self.store = store
        self.nb = Neighbours(cfg.get("hash_octets", 2))
        self.scan = ChannelScanner()
        self.scan.refused = set(cfg.get("canaux_refuses", []))
        self.radio = RadioLog(self)
        log.info("Module %s (%s) : données de modules\\%s%s", name, pub[:8], mid,
                 " (anciennes données reprises)" if migrate else "")
        self.post("module_switched", store=store, mid=mid, name=name)

    async def _try_connect(self, target):
        await self._close_mc()
        pin = (str((self.cfg or {}).get("pin_ble") or "").strip() or None) if IS_LINUX else None
        if IS_LINUX and not pin:
            # Linux : un module MeshCore demande un code PIN au premier appairage. Sans PIN, BlueZ ouvre
            # la fenêtre du bureau pendant la connexion et le lien tombe : on demande le PIN ici d'abord.
            bonded = await bt_bonded_linux(target)
            log.info("Module %s déjà appairé dans BlueZ : %s", target, bonded)
            if bonded is False:
                self.want = False
                self.post("auto", on=False)
                self.post("need_pin", target=target)
                return False
        self.post("status", text=f"Connexion à {target}…")
        log.info("Connexion à %r%s", target, " (appairage avec code PIN)" if pin else "")
        try:
            mc = await asyncio.wait_for(
                MeshCore.create_ble(target, auto_reconnect=False, pin=pin),
                timeout=90 if pin else 40)
        except asyncio.TimeoutError:
            log.warning("Délai de connexion dépassé")
            if IS_LINUX:
                self.retry_soon = True
            return False
        except Exception as e:
            log.warning("Connexion impossible : %s (%s)", e, type(e).__name__)
            if IS_LINUX and ("pair" in str(e).lower() or "auth" in str(e).lower()
                             or type(e).__name__ == "BlePairingError"):
                self.post("error", text="Appairage Bluetooth refusé : vérifie le code PIN du module "
                                        "(Réglages > MeshCore > Code PIN Bluetooth).")
            elif IS_LINUX:
                self.retry_soon = True             # souvent : appairage du bureau qui vient de finir
            return False
        if mc is None:
            log.warning("Module introuvable ou pas de réponse")
            return False
        if not self.want:            # arrêt demandé pendant la connexion
            try:
                await mc.disconnect()
            except Exception:
                pass
            return False
        self.mc = mc
        try:
            await self.switch_module(mc.self_info or {}, target)
        except Exception:
            log.exception("Changement du dossier de données du module")

        mc.subscribe(EventType.CHANNEL_MSG_RECV, self._on_chan_msg)
        mc.subscribe(EventType.CONTACT_MSG_RECV, self._on_priv_msg)
        mc.subscribe(EventType.DISCONNECTED, self._on_disconnected)
        mc.subscribe(EventType.RX_LOG_DATA, self._on_rx_log)
        try:
            mc.set_decrypt_channel_logs(True)      # permet de retrouver le chemin des messages
        except Exception as e:
            log.info("Chemin des messages non disponible : %s", e)
        mc.subscribe(EventType.NEW_CONTACT, self._on_new_contact)

        name = (mc.self_info or {}).get("name", "?")
        self.my_name = name
        try:
            r = await mc.commands.send_device_query()
            if r.type != EventType.ERROR:
                self.max_channels = int(r.payload.get("max_channels", 8) or 8)
        except Exception:
            pass

        try:
            fn = getattr(mc.commands, "get_default_flood_scope", None)
            if fn:
                r = await asyncio.wait_for(fn(), timeout=5)
                if r.type != EventType.ERROR:
                    self.default_scope = (r.payload or {}).get("scope_name") or None
                    log.info("Région par défaut du module : %s", self.default_scope)
        except Exception as e:
            log.info("Région par défaut non disponible : %s", e)

        try:
            await self.refresh_channels()
            await mc.start_auto_message_fetching()
            await self.drain("Connexion")
            if (self.cfg or {}).get("observateur", {}).get("actif"):
                asyncio.ensure_future(self.obs.apply(self.cfg.get("observateur")))
            asyncio.ensure_future(self.read_contacts())
        except Exception as e:
            log.exception("Initialisation après connexion")
            await self._close_mc()
            return False
        if not self.is_connected() or not self.want:
            # le lien Bluetooth est tombé pendant l'initialisation (ou arrêt demandé entre-temps)
            log.warning("Lien perdu pendant l'initialisation de la connexion")
            await self._close_mc()
            if self.want:
                self.retry_soon = True
                self.post("status", text="Connexion interrompue pendant l'initialisation — nouvel essai dans 5 s")
            return False
        log.info("Connecté à %s", name)
        self.post("link", up=True, name=name)
        asyncio.ensure_future(self.resend_interrupted())
        self.post("status", text=f"Connecté à {name} — {datetime.datetime.now():%H:%M:%S}")
        return True

    def find_path(self, p, raw_text):
        """Retrouve dans le journal radio le chemin (liste des répéteurs) d'un message de canal."""
        try:
            parser = self.mc._reader.packet_parser
            ts = int(p.get("sender_timestamp") or 0)
            h = int.from_bytes(hashlib.sha256(ts.to_bytes(4, "little") + raw_text.encode("utf-8")).digest()[0:4],
                               "little")
            copies = [x for x in parser.channels_log if x.get("msg_hash") == h]
            if not copies:
                return None, None
            # même message relayé par plusieurs chemins : on garde celui du nombre de sauts reçu
            want = p.get("path_len")
            best = next((x for x in copies if x.get("path_len") == want), copies[0])
            hs = int(best.get("path_hash_size") or 1)
            path = best.get("path") or ""
            hops = [path[i:i + 2 * hs] for i in range(0, len(path), 2 * hs)]
            return hops, best.get("rssi")
        except Exception as e:
            log.debug("Chemin du message : %s", e)
            return None, None

    async def _on_chan_msg(self, event):
        p = event.payload or {}
        idx = p.get("channel_idx", 0)
        raw = p.get("text", "")
        ts = p.get("sender_timestamp")
        sender, text = (raw.split(": ", 1) if ": " in raw else ("?", raw))
        c = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        now = datetime.datetime.now().replace(microsecond=0)
        try:
            envoi = datetime.datetime.fromtimestamp(ts) if ts else now
        except Exception:
            envoi = now
        plen = p.get("path_len")
        sauts = plen if isinstance(plen, int) and plen != 255 and p.get("path_hash_mode", 0) != -1 else None
        chemin, rssi = self.find_path(p, raw) if sauts else (None, None)
        if chemin is not None and len(chemin) != sauts:
            log.info("Chemin incomplet pour un message (%d/%s sauts)", len(chemin), sauts)
        m = self.store.add(chan_key(c), c["name"] or f"canal{idx}", envoi, now, False,
                           sender, text, p.get("SNR"), sauts, chemin, rssi if rssi is not None else p.get("RSSI"))
        self.post("message", key=m["key"], n=m["n"])
        try:
            if self.scan.add_candidates_from_text(text):
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")
        try:
            self.nb.on_message(sender, sauts, p.get("SNR"))
        except Exception:
            log.exception("Voisins")

    # ------------------------------------------------------------- messages privés
    def contact_name(self, prefix):
        """Nom d'un contact / nœud à partir du début de sa clé."""
        prefix = (prefix or "").lower()
        ct = self.mc.get_contact_by_key_prefix(prefix) if self.mc else None
        if ct and ct.get("adv_name"):
            return ct["adv_name"], ct.get("public_key", prefix)
        with self.nb.lock:
            for k, n in self.nb.nodes.items():
                if n.get("cle", "").startswith(prefix) and n.get("nom"):
                    return n["nom"], n["cle"]
        return prefix[:8], prefix

    def remember_private(self, cle, name):
        """Mémorise la conversation (réglage « privees » du module) ; renvoie sa clé de liste."""
        key = pv_key(cle)
        pv = self.cfg.setdefault("privees", {})
        cur = pv.get(key) or {}
        if cur.get("cle", "") != cle and len(cle) >= len(cur.get("cle", "")) or cur.get("nom") != name:
            pv[key] = {"cle": cle if len(cle) >= len(cur.get("cle", "")) else cur["cle"], "nom": name}
            save_config(self.cfg)
        return key

    async def _on_priv_msg(self, event):
        p = event.payload or {}
        tt = p.get("txt_type", 0)
        if tt == 1:                               # réponse CLI d'un répéteur (fenêtre d'administration)
            return
        prefix = (p.get("pubkey_prefix") or "").lower()
        name, cle = self.contact_name(prefix)
        sender = name
        if tt == 2 and p.get("signature"):        # room server : l'auteur est dans la signature
            sender = self.contact_name(p["signature"])[0]
        now = datetime.datetime.now().replace(microsecond=0)
        ts = p.get("sender_timestamp")
        try:
            envoi = datetime.datetime.fromtimestamp(ts) if ts else now
        except Exception:
            envoi = now
        plen = p.get("path_len")
        sauts = plen if isinstance(plen, int) and plen != 255 and p.get("path_hash_mode", 0) != -1 else None
        key = self.remember_private(cle, name)
        m = self.store.add(key, "✉ " + name, envoi, now, False, sender, p.get("text", ""), p.get("SNR"), sauts)
        log.info("Message privé reçu de %s", name)
        self.post("message", key=m["key"], n=m["n"], prive=True)

    async def send_private(self, cle, name, text):
        """Message privé (avec accusé de réception et nouveaux essais). Le contact est ajouté au module
        s'il n'y est pas (clé complète nécessaire)."""
        if not self.is_connected():
            self.post("error", text="Message non envoyé : pas connecté au module")
            return
        key = self.remember_private(cle, name)
        try:
            text = await self.macros.expand(text, key, name)
        except Exception:
            log.exception("Macros")
        mc = self.mc
        ct = mc.get_contact_by_key_prefix(cle[:12])
        if not ct:
            if len(cle) < 64:
                self.post("error", text=f"Message non envoyé : clé complète de {name} inconnue "
                                        "(attends une de ses annonces).")
                return
            n = self.nb.nodes.get(cle, {})
            try:
                ct = await self.admin_contact(cle, name, n.get("type") or 1, n.get("lat"), n.get("lon"))
            except Exception as e:
                self.post("error", text=f"Message non envoyé : {e}")
                return
        now = datetime.datetime.now().replace(microsecond=0)
        m = self.store.add(key, "✉ " + name, now, now, True, self.my_name, text)
        m["ts"] = int(time.time())
        await self._deliver_private(m, ct, name)

    async def _deliver_private(self, m, ct, name):
        """Envoie (ou renvoie) un message privé avec son horodatage d'origine : si le premier envoi
        était quand même arrivé, le destinataire reconnaît le doublon."""
        self.store.set_status(m, "envoi")
        self.post("message", key=m["key"], n=None)
        try:
            r = await asyncio.wait_for(self.mc.commands.send_msg_with_retry(
                ct, m["texte"], timestamp=m.get("ts") or int(time.time())), timeout=120)
        except Exception as e:
            log.info("Message privé à %s : %s", name, e)
            r = None
        self.store.set_status(m, "recu" if r is not None else "sans_accuse")
        log.info("Message privé à %s : %s", name, "accusé reçu" if r is not None else "pas d'accusé")
        self.post("message", key=m["key"], n=None)

    async def resend_private(self, m):
        """Renvoie un message privé émis resté sans accusé (ou interrompu)."""
        if not self.is_connected():
            self.post("error", text="Pas connecté au module : renvoi impossible pour l'instant.")
            return
        pv = (self.cfg.get("privees") or {}).get(m["key"]) or {}
        cle, name = pv.get("cle") or m["key"][3:], pv.get("nom") or m["canal"].lstrip("✉ ")
        ct = self.mc.get_contact_by_key_prefix(cle[:12])
        if not ct and len(cle) >= 64:
            try:
                ct = await self.admin_contact(cle, name, 1)
            except Exception as e:
                self.post("error", text=f"Renvoi impossible : {e}")
                return
        if not ct:
            self.post("error", text=f"Renvoi impossible : {name} n'est pas dans les contacts du module.")
            return
        log.info("Renvoi d'un message privé à %s", name)
        await self._deliver_private(m, ct, name)

    async def resend_interrupted(self):
        """À la connexion : renvoie les messages privés interrompus par une fermeture récente (< 15 min)."""
        await asyncio.sleep(8)                    # laisse finir la lecture des contacts
        lim = datetime.datetime.now() - datetime.timedelta(minutes=15)
        with self.store.lock:
            todo = [m for m in self.store.msgs if m["sortant"] and m["key"].startswith("pv_")
                    and m.get("statut") == "interrompu" and m["envoi"] >= lim]
        for m in todo:
            if not self.is_connected():
                return
            try:
                await self.resend_private(m)
            except Exception:
                log.exception("Renvoi automatique")

    def find_chan(self, arg):
        arg = (arg or "").strip()
        for c in self.channels:
            if c["empty"]:
                continue
            if arg.isdigit():
                if c["idx"] == int(arg):
                    return c
            else:
                n = c["name"].lower()
                a = arg.lower()
                if n == a or n == "#" + a.lstrip("#"):
                    return c
        return None

    # ------------------------------------------------------------- canaux
    async def refresh_channels(self):
        chans = []
        for i in range(self.max_channels):
            try:
                r = await self.mc.commands.get_channel(i)
            except Exception:
                break
            if r.type == EventType.ERROR:
                break
            n = r.payload.get("channel_name", "")
            secret = r.payload.get("channel_secret", b"")
            empty = (not n) and (not secret or secret == bytes(16))
            chans.append({"idx": i, "name": n, "empty": empty,
                          "secret": secret.hex() if isinstance(secret, (bytes, bytearray)) else ""})
        self.channels = chans
        self.scan.set_module_channels(chans)
        self.post("channels", channels=chans)

    async def add_channel_secret(self, name, idx, secret_hex):
        """Installe un canal avec sa clé exacte (lien de partage, canal privé)."""
        name_b = name.encode("utf-8")[:32].ljust(32, b"\x00")
        data = b"\x20" + idx.to_bytes(1, "little") + name_b + bytes.fromhex(secret_hex)
        r = await self.mc.commands.send(data, [EventType.OK, EventType.ERROR])
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible d'ajouter {name} : {r.payload}")
        await self.refresh_channels()

    async def add_channel(self, name, idx):
        r = await self.mc.commands.set_channel(idx, name)
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible d'ajouter {name} : {r.payload}")
        await self.refresh_channels()

    async def remove_channel(self, idx):
        name_bytes = ""
        r = await self.mc.commands.set_channel(idx, name_bytes, bytes(16))
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible de supprimer le canal : {r.payload}")
        await self.refresh_channels()

    def channel_region(self, idx):
        """Région à utiliser pour un canal : "" = celle du module, "*" = aucune, sinon son nom."""
        c = self.find_chan(str(idx))
        if not c:
            return ""
        reg = str((self.cfg or {}).get("regions", {}).get(chan_key(c), "") or "").strip()
        return "*" if reg == "*" else reg.lstrip("#")

    async def send_raw(self, idx, text):
        """Envoie sur le canal idx (macros &xxx remplacées). Retourne (ok, message_erreur)."""
        if not self.is_connected():
            return False, "pas connecté au module"
        c0 = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        try:
            text = await self.macros.expand(text, chan_key(c0), c0["name"])
        except Exception:
            log.exception("Macros")
        # région de ce message : celle du canal, sinon celle du module ("0" = revenir au défaut)
        reg = self.channel_region(idx)
        scope = reg if reg else "0"
        try:
            r = await asyncio.wait_for(self.mc.commands.set_flood_scope(scope), timeout=5)
            if r is not None and r.type == EventType.ERROR:
                log.warning("Région %r refusée par le module (firmware trop ancien ?)", scope)
            elif reg:
                log.info("Message sur le canal %s avec la région %s", idx, "aucune" if reg == "*" else reg)
        except Exception as e:
            log.warning("Réglage de la région impossible : %s", e)
        try:
            r = await asyncio.wait_for(self.mc.commands.send_chan_msg(idx, text), timeout=15)
        except Exception as e:
            return False, f"envoi échoué ({e})"
        if r.type == EventType.ERROR:
            return False, f"envoi échoué ({r.payload})"
        c = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        now = datetime.datetime.now().replace(microsecond=0)
        m = self.store.add(chan_key(c), c["name"] or f"canal{idx}", now, now, True,
                           self.my_name, text)
        self.post("message", key=m["key"], n=None)
        try:
            if self.scan.add_candidates_from_text(text):     # canaux # cités dans mes propres messages
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")
        return True, ""

    async def send(self, idx, text):
        ok, err = await self.send_raw(idx, text)
        if not ok:
            self.post("error", text=f"Message non envoyé : {err}")

    # ------------------------------------------------------ mon nœud
    @staticmethod
    def battery_pct(mv):
        """Estimation pour un accu LiPo (3,3 V = vide, 4,2 V = plein)."""
        pts = [(3300, 0), (3500, 10), (3600, 20), (3700, 35), (3800, 50), (3900, 65),
               (4000, 80), (4100, 90), (4200, 100)]
        if mv <= pts[0][0]:
            return 0
        for (v1, p1), (v2, p2) in zip(pts, pts[1:]):
            if mv <= v2:
                return round(p1 + (p2 - p1) * (mv - v1) / (v2 - v1))
        return 100

    # ---------------------------------------------------------- administration à distance d'un répéteur
    async def add_contact_link(self, info):
        """Ajoute un contact au module depuis un lien (meshcore://contact/add… ou carte de visite)."""
        if not self.is_connected():
            raise RuntimeError("module non connecté")
        mc = self.mc
        key = info["key"]
        if mc.get_contact_by_key_prefix(key[:12]):
            return "déjà dans les contacts du module"
        if info.get("advert"):
            r = await asyncio.wait_for(mc.commands.import_contact(info["advert"][2:]
                                                                  if info["advert"][:1] == b"\x11" else info["advert"]),
                                       timeout=10)
            if r is None or r.type == EventType.ERROR:
                r = await asyncio.wait_for(mc.commands.import_contact(info["advert"]), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le module refuse cette carte de visite")
        else:
            ct = {"public_key": key, "type": int(info.get("type") or 1), "flags": 0, "out_path_len": -1,
                  "out_path": "", "out_path_hash_mode": 0, "adv_name": (info.get("name") or key[:8])[:31],
                  "last_advert": int(time.time()), "adv_lat": 0.0, "adv_lon": 0.0}
            r = await asyncio.wait_for(mc.commands.add_contact(ct), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le module refuse d'ajouter ce contact (liste pleine ?)")
        try:
            await asyncio.wait_for(mc.ensure_contacts(follow=True), timeout=20)
        except Exception:
            pass
        with self.nb.lock:                       # fiche : clé + nom (fusionne une fiche « sans clé »)
            n = self.nb._node(key, info.get("name") or None)
            if n.get("type") is None:
                n["type"] = int(info.get("type") or 1)
            if "contact" not in n.setdefault("sources", []):
                n["sources"].append("contact")
        self.nb.save(force=True)
        log.info("Contact ajouté par lien : %s (%s)", info.get("name"), key[:8])
        return "ajouté aux contacts du module"

    async def admin_contact(self, key, name, typ=2, lat=None, lon=None):
        """Contact du module pour ce répéteur ; l'ajoute (route flood) s'il n'y est pas."""
        mc = self.mc
        ct = mc.get_contact_by_key_prefix(key[:12]) if mc else None
        if ct:
            return ct
        ct = {"public_key": key, "type": int(typ or 2), "flags": 0, "out_path_len": -1, "out_path": "",
              "out_path_hash_mode": 0, "adv_name": (name or key[:8])[:31], "last_advert": int(time.time()),
              "adv_lat": float(lat or 0), "adv_lon": float(lon or 0)}
        r = await asyncio.wait_for(mc.commands.add_contact(ct), timeout=10)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError("le module refuse d'ajouter ce répéteur à ses contacts (liste pleine ?)")
        log.info("Répéteur %s ajouté aux contacts du module pour l'administration", name)
        try:
            await asyncio.wait_for(mc.ensure_contacts(follow=True), timeout=20)
        except Exception:
            pass
        return mc.get_contact_by_key_prefix(key[:12]) or ct

    async def publish_to_map(self, rep_keys):
        """Publie sur la carte publique MeshCore (map.meshcore.io) l'annonce signée de ce compagnon et celles des
        répéteurs donnés (gardées par le module), comme le fait l'appli mobile : requête signée par le module.
        Renvoie [(nom, clé, résultat)]."""
        import hashlib
        out = []
        privs = priv_keys_load()
        si = (self.mc.self_info or {}) if self.is_connected() else {}
        params = {"freq": si.get("radio_freq", 0), "cr": si.get("radio_cr", 0),
                  "sf": si.get("radio_sf", 0), "bw": si.get("radio_bw", 0)}
        cfg = self.cfg if isinstance(self.cfg, dict) else {}
        if not si.get("radio_freq"):
            params = cfg.get("carte_params") or params
        else:
            cfg["carte_params"] = params
        # 1) nœuds dont j'ai la clé privée : annonce fabriquée et signée ici (pas besoin d'être à portée)
        with self.nb.lock:
            nodes = {k: dict(v) for k, v in self.nb.nodes.items() if k in privs}
        for key, ent in privs.items():
            n = nodes.get(key, {})
            name = n.get("nom") or ent.get("nom") or key[:8]
            try:
                res = None
                # a) la vraie annonce du nœud, si le module l'a : toujours la plus juste (position, GPS…)
                if self.is_connected():
                    try:
                        ev = await self.mc.commands.export_contact(key)
                        if ev.type == EventType.CONTACT_URI:
                            pkt = bytes.fromhex(ev.payload["uri"].split("://", 1)[1])
                            res = await asyncio.to_thread(map_upload, pkt, ent["prive"], params)
                            res += " (annonce du nœud)"
                    except Exception as e:
                        log.info("Carte : annonce de %s pas disponible dans le module (%s)", name, e)
                if res is None:
                    # b) sinon : la carte a-t-elle plus récent que la fiche ?
                    mine_ts = n.get("advert_ts") or 0
                    if not mine_ts and n.get("derniere_annonce"):
                        try:
                            mine_ts = datetime.datetime.strptime(n["derniere_annonce"], DT_FMT).timestamp()
                        except ValueError:
                            mine_ts = 0
                    on_map = await asyncio.to_thread(map_node, key)
                    map_ts = iso_epoch((on_map or {}).get("last_advert"))
                    if on_map and map_ts >= mine_ts:
                        res = ("déjà à jour sur la carte (annonce plus récente que la fiche, du "
                               f"{datetime.datetime.fromtimestamp(map_ts):%d/%m %H:%M})")
                        with self.nb.lock:                  # la fiche reprend la position de la carte
                            fn = self.nb.nodes.get(key)
                            if fn is not None and on_map.get("adv_lat") and on_map.get("adv_lon"):
                                fn["lat"], fn["lon"] = on_map["adv_lat"], on_map["adv_lon"]
                    elif mine_ts or not on_map:
                        # c) la fiche est la donnée la plus récente (ou le nœud n'est pas sur la carte)
                        pkt = make_advert(ent["prive"], name, n.get("type") or ent.get("type") or 2,
                                          n.get("lat", ent.get("lat")), n.get("lon", ent.get("lon")),
                                          ts=int(mine_ts) or None)
                        res = await asyncio.to_thread(map_upload, pkt, ent["prive"], params)
                        res += " (fabriquée d'après la fiche)"
                    else:
                        res = "rien à publier (fiche sans date d'annonce)"
            except Exception as e:
                res = f"erreur : {e}"
            out.append((name + " (clé privée)", key, res))
            log.info("Carte MeshCore, publication de %s (clé privée) : %s", name, res)
        rep_keys = {k: v for k, v in rep_keys.items() if k not in privs}
        if not self.is_connected():
            if not out:
                raise RuntimeError("module non connecté")
            return out
        pub = (si.get("public_key") or "").lower()
        own = [] if pub in privs else [(None, si.get("name") or self.my_name or "ce compagnon")]
        for key, name in own + list(rep_keys.items()):
            try:
                ev = await self.mc.commands.export_contact(key) if key else await self.mc.commands.export_contact()
                if ev.type != EventType.CONTACT_URI:
                    out.append((name, key or pub, "annonce indisponible (pas dans les contacts du module ?)"))
                    continue
                data = json.dumps({"params": params, "links": [ev.payload["uri"]]}, separators=(",", ":"))
                sig = await self.mc.commands.sign(hashlib.sha256(data.encode("utf-8")).digest(), timeout=15)
                if sig.type != EventType.SIGNATURE:
                    out.append((name, key or pub, f"signature refusée par le module ({sig.payload})"))
                    continue
                body = json.dumps({"data": data, "signature": sig.payload["signature"].hex(),
                                   "publicKey": pub}).encode("utf-8")

                def post():
                    req = urllib.request.Request(MAP_UPLOAD_API, data=body, method="POST", headers={
                        "User-Agent": "TiltoCore", "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=20) as r:
                            return r.status, r.read().decode("utf-8", "replace")
                    except urllib.error.HTTPError as he:
                        return he.code, he.read().decode("utf-8", "replace")
                code, txt = await asyncio.to_thread(post)
                try:
                    res = json.loads(txt)
                except ValueError:
                    res = {"error": txt[:120]}
                if code == 200 and "error" not in res:
                    out.append((name, key or pub, "publié"))
                elif res.get("code") == "ERR_ADVERT_DUPLICATE":
                    out.append((name, key or pub, "déjà à jour sur la carte"))
                else:
                    out.append((name, key or pub, f"refusé : {res.get('error', '?')} ({res.get('code', code)})"))
            except Exception as e:
                out.append((name, key or pub, f"erreur : {e}"))
            log.info("Carte MeshCore, publication de %s : %s", name, out[-1][2])
        return out

    async def admin_acl(self, key, name, typ=2):
        """Liste des accès du répéteur (requête binaire ACL, admin) : [{"key": 12 hex, "perm": n}] ou None."""
        if not self.is_connected():
            return None
        ct = await self.admin_contact(key, name, typ)
        return await self.mc.commands.req_acl_sync(ct, min_timeout=20)

    async def admin_logout(self, key, name, typ=2):
        """Fin de la session avec un répéteur (le module arrête de la maintenir)."""
        if not self.is_connected():
            return
        try:
            ct = await self.admin_contact(key, name, typ)
            await asyncio.wait_for(self.mc.commands.send_logout(ct), timeout=10)
        except Exception as e:
            log.info("Déconnexion de %s : %s", name, e)

    async def admin_login(self, key, name, pwd, typ=2, lat=None, lon=None):
        """Connexion admin (ou invité si mot de passe vide). Renvoie (ok, texte)."""
        if not self.is_connected():
            return False, "Module non connecté."
        mc = self.mc
        ct = await self.admin_contact(key, name, typ, lat, lon)
        flt = {"pubkey_prefix": key[:12]}
        ok_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_SUCCESS, flt, timeout=40))
        ko_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_FAILED, flt, timeout=40))
        try:
            r = await asyncio.wait_for(mc.commands.send_login(ct, pwd or ""), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return False, "Le module n'a pas pu envoyer la demande de connexion."
            done, _ = await asyncio.wait({ok_t, ko_t}, return_when=asyncio.FIRST_COMPLETED, timeout=42)
            ev = None
            for t in done:
                if t.result() is not None:
                    ev = t.result()
            if ev is None:
                return False, "Pas de réponse du répéteur (hors de portée ? essaie à nouveau)."
            if ev.type == EventType.LOGIN_FAILED:
                return False, "Connexion refusée : mot de passe incorrect."
            adm = (ev.payload or {}).get("is_admin")
            return True, "Connecté " + ("en administrateur." if adm else "en invité (lecture seule).")
        finally:
            ok_t.cancel()
            ko_t.cancel()

    async def admin_cmd(self, key, cmd, name="", typ=2):
        """Commande CLI envoyée au répéteur ; renvoie sa réponse (texte)."""
        if not self.is_connected():
            return "Erreur : module non connecté."
        mc = self.mc
        ct = await self.admin_contact(key, name, typ)
        waiter = asyncio.ensure_future(mc.dispatcher.wait_for_event(
            EventType.CONTACT_MSG_RECV, {"pubkey_prefix": key[:12]}, timeout=45))
        try:
            r = await asyncio.wait_for(mc.commands.send_cmd(ct, cmd), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return "Erreur : le module n'a pas pu envoyer la commande."
            ev = await waiter
            if ev is None:
                return "Erreur : pas de réponse du répéteur (hors de portée, ou pas connecté en admin)."
            return (ev.payload or {}).get("text", "").strip() or "(réponse vide)"
        finally:
            waiter.cancel()

    async def _q(self, coro, timeout=6):
        """Exécute une commande du module ; renvoie le payload ou None."""
        try:
            r = await asyncio.wait_for(coro, timeout=timeout)
        except Exception as e:
            log.info("Commande module : %s", e)
            return None
        if r is None or r.type == EventType.ERROR:
            return None
        return r.payload if r.payload is not None else {}

    async def node_info(self):
        """Rassemble toutes les informations disponibles sur le module connecté."""
        if not self.is_connected():
            return None
        mc = self.mc
        info = {"self": dict(mc.self_info or {})}
        info["device"] = await self._q(mc.commands.send_device_query())
        info["bat"] = await self._q(mc.commands.get_bat())
        info["time"] = await self._q(mc.commands.get_time())
        for k, fn in (("core", "get_stats_core"), ("radio", "get_stats_radio"),
                      ("packets", "get_stats_packets")):
            f = getattr(mc.commands, fn, None)
            info[k] = await self._q(f()) if f else None
        tel = await self._q(mc.commands.get_self_telemetry())
        info["telemetry"] = (tel or {}).get("lpp") if tel else None
        info["scope"] = self.default_scope
        return info

    CONSOLE_HELP = [
        "Commandes TiltoCore :",
        "  info                     résumé du nœud",
        "  ver                      version du firmware et modèle",
        "  bat                      batterie et stockage",
        "  stats                    statistiques radio et paquets",
        "  telemetry                capteurs du nœud",
        "  name <nom>               changer le nom du nœud",
        "  advert                   envoyer une annonce (0 saut)",
        "  floodadv                 envoyer une annonce relayée (flood)",
        "  time                     heure du nœud",
        "  clock sync               régler l'heure du nœud sur celle du PC",
        "  tx <dBm>                 puissance d'émission",
        "  radio <MHz> <kHz> <SF> <CR>   paramètres radio (attention !)",
        "  coords <lat> <lon>       position annoncée",
        "  region <nom>             région par défaut (ex. region be ; region aucune)",
        "  hash <1|2|3>             taille des identifiants de nœud dans les chemins (octets)",
        "  contacts [n]             derniers contacts (n = nombre, 20 par défaut)",
        "  channels                 canaux du module",
        "  reboot                   redémarrer le module",
        "  cli <commande>           envoyer une commande brute au firmware",
        "Toute autre commande est transmise telle quelle au firmware (si celui-ci a une console).",
    ]

    async def console(self, line):
        """Interprète une commande de la console ; renvoie le texte de la réponse."""
        line = line.strip()
        if not line:
            return ""
        parts = line.split()
        cmd, args = parts[0].lower(), parts[1:]
        rest = line[len(parts[0]):].strip()
        if cmd in ("help", "aide", "?"):
            return "\n".join(self.CONSOLE_HELP)
        if not self.is_connected():
            return "Erreur : module non connecté."
        mc = self.mc
        c = mc.commands

        def ok(r, msg):
            return msg if r is not None else "Erreur : commande refusée par le module."

        if cmd == "info":
            si = mc.self_info or {}
            return "\n".join([
                f"Nom : {si.get('name', '?')}",
                f"Clé publique : {si.get('public_key', '?')}",
                f"Radio : {si.get('radio_freq', '?')} MHz, BW {si.get('radio_bw', '?')} kHz, "
                f"SF{si.get('radio_sf', '?')}, CR{si.get('radio_cr', '?')}",
                f"Puissance : {si.get('tx_power', '?')} dBm (max {si.get('max_tx_power', '?')})",
                f"Position : {si.get('adv_lat', 0)}, {si.get('adv_lon', 0)}",
                f"Région par défaut : {self.default_scope or 'aucune'}"])
        if cmd == "ver":
            d = await self._q(c.send_device_query())
            if d is None:
                return "Erreur : pas de réponse."
            return (f"Firmware {d.get('ver', '?')} (compilé le {d.get('fw_build', '?')}), "
                    f"protocole {d.get('fw ver', '?')}\nModèle : {d.get('model', '?')}")
        if cmd in ("bat", "batterie"):
            b = await self._q(c.get_bat())
            if b is None:
                return "Erreur : pas de réponse."
            mv = b.get("level", 0)
            txt = f"Batterie : {mv} mV (~{self.battery_pct(mv)} %)"
            if b.get("total_kb"):
                txt += f"\nStockage : {b.get('used_kb', 0)} / {b['total_kb']} Ko utilisés"
            return txt
        if cmd == "stats":
            out = []
            core = await self._q(c.get_stats_core()) if hasattr(c, "get_stats_core") else None
            rad = await self._q(c.get_stats_radio()) if hasattr(c, "get_stats_radio") else None
            pk = await self._q(c.get_stats_packets()) if hasattr(c, "get_stats_packets") else None
            if core:
                up = int(core.get("uptime_secs", 0))
                out.append(f"En marche depuis {up // 86400} j {up % 86400 // 3600} h {up % 3600 // 60} min, "
                           f"batterie {core.get('battery_mv', '?')} mV, file {core.get('queue_len', '?')}, "
                           f"erreurs {core.get('errors', '?')}")
            if rad:
                out.append(f"Bruit de fond {rad.get('noise_floor', '?')} dBm, dernier RSSI "
                           f"{rad.get('last_rssi', '?')} dBm, dernier SNR {rad.get('last_snr', '?')} dB, "
                           f"temps d'émission {rad.get('tx_air_secs', '?')} s, réception {rad.get('rx_air_secs', '?')} s")
            if pk:
                out.append(f"Paquets reçus {pk.get('recv', '?')} (flood {pk.get('flood_rx', '?')}, direct "
                           f"{pk.get('direct_rx', '?')}), envoyés {pk.get('sent', '?')} (flood "
                           f"{pk.get('flood_tx', '?')}, direct {pk.get('direct_tx', '?')})")
            return "\n".join(out) or "Statistiques non disponibles avec ce firmware."
        if cmd in ("telemetry", "capteurs"):
            t = await self._q(c.get_self_telemetry())
            lpp = (t or {}).get("lpp") if t is not None else None
            if not lpp:
                return "Aucune donnée de capteur."
            return "\n".join(lpp_text(x, with_channel=True) for x in lpp)
        if cmd == "name":
            if not rest:
                return f"Nom actuel : {(mc.self_info or {}).get('name', '?')}   (usage : name <nouveau nom>)"
            r = await self._q(c.set_name(rest))
            if r is None:
                return "Erreur : nom refusé."
            await self._q(c.send_appstart())
            if isinstance(mc.self_info, dict) and mc.self_info.get("name") != rest:
                mc.self_info["name"] = rest            # réponse pas encore relue : on prend le nom demandé
            self.my_name = rest
            MODULE_INFO["nom"] = rest
            self.post("link", up=True, name=self.my_name, renamed=True)
            return f"Nom changé en « {self.my_name} ». (Le nom Bluetooth change au prochain redémarrage.)"
        if cmd == "advert":
            return ok(await self._q(c.send_advert(flood=False)), "Annonce envoyée (voisins directs).")
        if cmd in ("floodadv", "advert-flood"):
            return ok(await self._q(c.send_advert(flood=True)), "Annonce relayée envoyée (flood).")
        if cmd == "time":
            t = await self._q(c.get_time())
            if t is None:
                return "Erreur : pas de réponse."
            ts = t.get("time", 0)
            dt = datetime.datetime.fromtimestamp(ts)
            ecart = int(ts - time.time())
            return f"Heure du nœud : {dt:%d/%m/%Y %H:%M:%S} (écart avec le PC : {ecart:+d} s)"
        if cmd == "clock" and args[:1] == ["sync"]:
            return ok(await self._q(c.set_time(int(time.time()))), "Heure du nœud réglée sur celle du PC.")
        if cmd == "tx":
            if len(args) != 1:
                return "Usage : tx <dBm>"
            return ok(await self._q(c.set_tx_power(int(args[0]))), f"Puissance réglée à {args[0]} dBm.")
        if cmd == "radio":
            if len(args) != 4:
                si = mc.self_info or {}
                return (f"Actuel : {si.get('radio_freq')} {si.get('radio_bw')} {si.get('radio_sf')} "
                        f"{si.get('radio_cr')}\nUsage : radio <MHz> <kHz> <SF> <CR>")
            r = await self._q(c.set_radio(float(args[0]), float(args[1]), int(args[2]), int(args[3])))
            if r is None:
                return "Erreur : paramètres refusés."
            await self._q(c.send_appstart())
            return "Paramètres radio modifiés (un redémarrage du module peut être nécessaire)."
        if cmd == "coords":
            if len(args) != 2:
                return "Usage : coords <latitude> <longitude>   (ex. coords 50.61 5.49)"
            r = await self._q(c.set_coords(float(args[0].rstrip(",")), float(args[1])))
            if r is None:
                return "Erreur : position refusée."
            await self._q(c.send_appstart())
            return f"Position réglée sur {args[0].rstrip(',')}, {args[1]}."
        if cmd == "contacts":
            n = int(args[0]) if args and args[0].isdigit() else 20
            r = await self._q(c.get_contacts(), timeout=30)
            if r is None:
                return "Erreur : pas de réponse."
            lst = sorted(r.values(), key=lambda x: x.get("lastmod", 0), reverse=True)
            lines = [f"{len(lst)} contact(s), les {min(n, len(lst))} plus récents :"]
            for x in lst[:n]:
                when = datetime.datetime.fromtimestamp(x.get("lastmod", 0)).strftime("%d/%m %H:%M")
                hops = x.get("out_path_len", -1)
                lines.append(f"  {x.get('public_key', '')[:2 * self.nb.hb]}  {when}  "
                             f"{NODE_TYPES.get(x.get('type'), '?'):9}  "
                             f"{'flood' if hops < 0 else str(hops) + ' saut(s)':10}  {x.get('adv_name', '')}")
            return "\n".join(lines)
        if cmd in ("channels", "canaux"):
            await self.refresh_channels()
            return "\n".join(f"  {ch['idx']:2d}  {ch['name'] or '(vide)'}" for ch in self.channels) or "Aucun canal."
        if cmd in ("region", "région"):
            if not args:
                return (f"Région par défaut du module : {self.default_scope or 'aucune'}\n"
                        "Usage : region <nom>  (ex. region be)   |   region aucune")
            name = args[0].lstrip("#")
            if name.lower() in ("aucune", "none", "0", "*"):
                r = await self._q(c.set_default_flood_scope(None))
            else:
                r = await self._q(c.set_default_flood_scope(name))
            if r is None:
                return "Erreur : région refusée (firmware trop ancien ?)."
            g = await self._q(c.get_default_flood_scope())
            self.default_scope = (g or {}).get("scope_name") or None
            return f"Région par défaut : {self.default_scope or 'aucune'}"
        if cmd == "hash":
            d = await self._q(c.send_device_query())
            cur = (d or {}).get("path_hash_mode")
            if not args:
                return (f"Taille des identifiants dans les chemins : "
                        f"{cur + 1 if cur is not None else '?'} octet(s)\nUsage : hash <1|2|3>")
            if args[0] not in ("1", "2", "3"):
                return "Usage : hash <1|2|3>   (nombre d'octets par saut dans les chemins)"
            r = await self._q(c.set_path_hash_mode(int(args[0]) - 1))
            if r is None:
                return "Erreur : réglage refusé (firmware trop ancien ?)."
            return f"Identifiants des chemins réglés sur {args[0]} octet(s)."
        if cmd == "reboot":
            r = await self._q(c.reboot(), timeout=4)
            return "Redémarrage demandé : TiltoCore se reconnectera automatiquement (≈ 1 min)."
        # commande brute vers la console du firmware
        raw = rest if cmd == "cli" else line
        if not raw:
            return "Usage : cli <commande>"
        r = await self._q(c.run_cli_command(raw), timeout=8) if hasattr(c, "run_cli_command") else None
        if r is None:
            return (f"« {raw} » : commande inconnue de TiltoCore et refusée par le firmware "
                    "(console non disponible ?). Tape help pour la liste.")
        return r.get("text", "").rstrip() or "(réponse vide)"

    # ------------------------------------------------------ serveur TCP
    async def start_tcp(self, host, port, password):
        self.tcp_password = password or ""
        old = getattr(self, "tcp_server", None)
        if old is not None:                      # réglages changés : on arrête l'ancien serveur
            old.close()
            try:
                await asyncio.wait_for(old.wait_closed(), timeout=2)
            except Exception:
                pass
            self.tcp_server = None
            log.info("Serveur TCP arrêté")
        if not port:
            self.post("tcp", text="TCP : désactivé")
            return
        try:
            self.tcp_server = await asyncio.start_server(self._tcp_client, host, int(port))
            log.info("Serveur TCP sur %s:%s", host, port)
            self.post("tcp", text=f"TCP : {host}:{port}")
        except OSError as e:
            log.error("Serveur TCP %s:%s impossible : %s", host, port, e)
            self.post("tcp", text=f"TCP : port {port} indisponible")

    async def _tcp_client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        log.info("TCP : connexion de %s", peer)
        sess = {"chan": None, "key": None, "auth": not self.tcp_password}

        def out(line=""):
            writer.write((line + "\r\n").encode("utf-8"))

        out("+OK TiltoCore pret (HELP pour l'aide)")
        try:
            await writer.drain()
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip().lstrip("\ufffd")
                if not line:
                    continue
                cmd, _, arg = line.partition(" ")
                try:
                    stop = await self._tcp_cmd(cmd.upper(), arg.strip(), sess, out)
                except Exception as e:
                    log.exception("TCP commande %r", line)
                    out(f"-ERR erreur interne : {e}")
                    stop = False
                await writer.drain()
                if stop:
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass
            log.info("TCP : fin de connexion %s", peer)

    def _msg_line(self, m):
        return (f"{m['n']}\t{m['envoi']:{DT_FMT}}\t{m['canal']}\t"
                f"{m['de']}\t{m['texte']}")

    @staticmethod
    def _dot(line):
        return "." + line if line.startswith(".") else line

    def _retr(self, m, out):
        out(f"+OK message {m['n']}")
        out(f"Numero: {m['n']}")
        out(f"Date: {m['envoi']:{DT_FMT}}")
        out(f"Recu: {m['recu']:{DT_FMT}}")
        out(f"Canal: {m['canal']}")
        out(f"De: {m['de']}")
        if m.get("snr") is not None:
            out(f"SNR: {m['snr']}")
        if m.get("sauts") is not None:
            out(f"Sauts: {m['sauts']}")
        out("")
        out(self._dot(m["texte"]))
        out(".")

    def _selection(self, sess):
        return self.store.received(sess["key"])

    async def _tcp_cmd(self, cmd, arg, sess, out):
        if cmd == "QUIT":
            out("+OK au revoir")
            return True
        if cmd == "HELP":
            for l in HELP_TEXT:
                out(self._dot(l))
            out(".")
            return False
        if cmd == "AUTH":
            if not self.tcp_password or arg == self.tcp_password:
                sess["auth"] = True
                out("+OK authentifie")
            else:
                out("-ERR mot de passe incorrect")
            return False
        if not sess["auth"]:
            out("-ERR authentification requise (AUTH motdepasse)")
            return False

        if cmd == "STATUS":
            cur = self.find_chan(str(sess["chan"])) if sess["chan"] is not None else None
            etat = f"CONNECTE {self.my_name}" if self.is_connected() else "DECONNECTE"
            out(f"+OK {etat} canal={cur['idx'] if cur else '*'} "
                f"{cur['name'] if cur else 'tous'} messages={len(self.store.received())} "
                f"dernier={self.store.max_n()}")
        elif cmd == "CHANNELS":
            vis = [c for c in self.channels if not c["empty"]]
            out(f"+OK {len(vis)} canaux")
            for c in vis:
                out(self._dot(f"{c['idx']}\t{c['name'] or 'canal' + str(c['idx'])}"))
            out(".")
        elif cmd == "CHAN":
            if not arg:
                cur = self.find_chan(str(sess["chan"])) if sess["chan"] is not None else None
                out(f"+OK {cur['idx']} {cur['name']}" if cur else "+OK * tous")
            elif arg in ("*", "ALL", "all", "TOUS", "tous"):
                sess["chan"] = None
                sess["key"] = None
                out("+OK * tous les canaux")
            else:
                c = self.find_chan(arg)
                if c:
                    sess["chan"] = c["idx"]
                    sess["key"] = chan_key(c)
                    out(f"+OK {c['idx']} {c['name']}")
                else:
                    out(f"-ERR canal inconnu : {arg}")
        elif cmd == "SEND":
            if sess["chan"] is None:
                out("-ERR choisis d'abord un canal (CHAN numero|#nom)")
            elif not arg:
                out("-ERR message vide")
            else:
                ok, err = await self.send_raw(sess["chan"], arg)
                out("+OK envoye" if ok else f"-ERR {err}")
        elif cmd == "STAT":
            sel = self._selection(sess)
            out(f"+OK {len(sel)} {sel[-1]['n'] if sel else 0}")
        elif cmd in ("LIST", "SINCE"):
            sel = self._selection(sess)
            if cmd == "SINCE":
                if not arg.isdigit():
                    out("-ERR usage : SINCE numero")
                    return False
                sel = [m for m in sel if m["n"] > int(arg)]
            elif arg:
                if not arg.isdigit():
                    out("-ERR usage : LIST [numero]")
                    return False
                m = next((m for m in sel if m["n"] == int(arg)), None)
                out(f"+OK {self._msg_line(m)}" if m else f"-ERR pas de message {arg}")
                return False
            out(f"+OK {len(sel)} messages")
            for m in sel:
                out(self._dot(self._msg_line(m)))
            out(".")
        elif cmd == "RETR":
            if not arg.isdigit():
                out("-ERR usage : RETR numero")
                return False
            m = self.store.get(int(arg))
            if m:
                self._retr(m, out)
            else:
                out(f"-ERR pas de message {arg}")
        elif cmd == "LAST":
            sel = self._selection(sess)
            if sel:
                self._retr(sel[-1], out)
            else:
                out("-ERR aucun message")
        elif cmd == "NOOP":
            out("+OK")
        else:
            out(f"-ERR commande inconnue : {cmd} (HELP)")
        return False


HELP_TEXT = [
    "+OK commandes disponibles :",
    "AUTH motdepasse        s'authentifier (si un mot de passe est configure)",
    "STATUS                 etat de la liaison avec le module",
    "CHANNELS               liste des canaux du module (index<TAB>nom)",
    "CHAN numero|#nom       choisir le canal de travail (CHAN * = tous)",
    "CHAN                   afficher le canal choisi",
    "SEND texte             envoyer un message sur le canal choisi",
    "STAT                   nombre de messages et numero du dernier",
    "LIST                   liste des messages recus",
    "LIST n                 une ligne de liste pour le message n",
    "SINCE n                messages recus dont le numero est > n",
    "RETR n                 lire le message n",
    "LAST                   lire le dernier message recu",
    "NOOP                   ne fait rien (garde la connexion)",
    "QUIT                   fermer la connexion",
    "Format de liste : numero<TAB>date<TAB>canal<TAB>expediteur<TAB>texte",
    "Les numeros sont uniques et croissants (tous canaux confondus).",
    "Les listes multi-lignes se terminent par une ligne contenant un seul point.",
]


class SelLabel(tk.Text):
    """Texte d'information qui ressemble à une étiquette mais se sélectionne à la souris
    (surligné en bleu) et se copie avec Ctrl+C ou le clic droit."""

    def __init__(self, parent, text="", wraplength=None, foreground="black", font=None, **_kw):
        font = font or "TkDefaultFont"          # même police que les étiquettes
        try:
            bg = ttk.Style().lookup("TFrame", "background") or parent.winfo_toplevel().cget("bg")
        except Exception:
            bg = "SystemButtonFace"
        super().__init__(parent, borderwidth=0, highlightthickness=0, relief="flat", wrap="word", font=font,
                         fg=foreground, bg=bg, padx=0, pady=0, cursor="xterm", takefocus=0,
                         selectbackground="#0078d7", selectforeground="white",
                         inactiveselectbackground="#0078d7", exportselection=True, spacing1=0, spacing3=0)
        text = str(text)
        self.insert("1.0", text)
        self.configure(state="disabled")
        f = tkfont.Font(font=font)
        widest = max((f.measure(line) for line in text.split("\n")), default=1) + 2
        px = min(widest, wraplength) if wraplength else widest
        self.configure(width=max(1, int(px / max(1, f.measure("0"))) + 1))
        est = sum(max(1, -(-f.measure(line) // max(1, px))) for line in text.split("\n"))
        self.configure(height=est)
        self.bind("<Configure>", self._fit, add="+")
        self.bind("<Button-1>", lambda e: self.focus_set(), add="+")
        self.bind("<Control-c>", self._copy)
        self.bind("<Control-C>", self._copy)
        self.bind("<Button-3>", self._menu)

    def _fit(self, _e=None):
        try:
            n = self.count("1.0", "end", "displaylines")
            n = n[0] if isinstance(n, tuple) else n
            if n and int(self.cget("height")) != n:
                self.configure(height=n)
        except Exception:
            pass

    def _copy(self, _e=None):
        try:
            txt = self.get("sel.first", "sel.last")
        except tk.TclError:
            txt = self.get("1.0", "end-1c")
        self.clipboard_clear()
        self.clipboard_append(txt)
        return "break"

    def _menu(self, ev):
        mnu = tk.Menu(self, tearoff=0)
        if self.tag_ranges("sel"):
            mnu.add_command(label="Copier la sélection", command=self._copy)
        mnu.add_command(label="Copier ce texte", command=lambda: (self.clipboard_clear(),
                                                                  self.clipboard_append(self.get("1.0", "end-1c"))))
        mnu.add_command(label="Copier tout le texte de la fenêtre",
                        command=lambda: (self.clipboard_clear(),
                                         self.clipboard_append(_all_texts(self.winfo_toplevel()))))
        mnu.tk_popup(ev.x_root, ev.y_root)
        return "break"


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "TiltoCore"


AUTOSTART_DESKTOP = os.path.join(os.path.expanduser("~"), ".config", "autostart", "tiltocore.desktop")


def autostart_command(reduced=True):
    """Commande lancée à l'ouverture de session (pythonw du venv sous Windows, sans console)."""
    return f'"{venv_python(gui=True)}" "{os.path.abspath(__file__)}"' + (" --reduit" if reduced else "")


def desktop_entry(cmd, autostart=False):
    """Fichier .desktop (Linux) : raccourci du menu des applications ou démarrage automatique."""
    icon = os.path.join(APP_DIR, "tiltocore.png")
    return ("[Desktop Entry]\nType=Application\nName=TiltoCore\nComment=Client MeshCore (Bluetooth)\n"
            f"Exec={cmd}\nPath={APP_DIR}\nIcon={icon}\nTerminal=false\nCategories=Network;HamRadio;\n"
            + ("X-GNOME-Autostart-enabled=true\n" if autostart else "StartupWMClass=Tk\n"))


def autostart_get():
    """Commande enregistrée pour le démarrage de session (registre Run sous Windows,
    ~/.config/autostart sous Linux), ou None."""
    if IS_LINUX:
        try:
            with open(AUTOSTART_DESKTOP, encoding="utf-8") as f:
                m = re.search(r"^Exec=(.*)$", f.read(), re.M)
            return m.group(1).strip() if m else None
        except OSError:
            return None
    if not IS_WIN:
        return None
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            return winreg.QueryValueEx(k, RUN_NAME)[0]
    except OSError:
        return None


def autostart_set(on, reduced=True):
    if IS_LINUX:
        if on:
            os.makedirs(os.path.dirname(AUTOSTART_DESKTOP), exist_ok=True)
            with open(AUTOSTART_DESKTOP, "w", encoding="utf-8") as f:
                f.write(desktop_entry(autostart_command(reduced), autostart=True))
        else:
            try:
                os.remove(AUTOSTART_DESKTOP)
            except FileNotFoundError:
                pass
        log.info("Démarrage avec la session : %s", autostart_command(reduced) if on else "désactivé")
        return True
    if not IS_WIN:
        return False
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, RUN_NAME, 0, winreg.REG_SZ, autostart_command(reduced))
        else:
            try:
                winreg.DeleteValue(k, RUN_NAME)
            except FileNotFoundError:
                pass
    log.info("Démarrage avec Windows : %s", autostart_command(reduced) if on else "désactivé")
    return True


def _widget_text(w):
    try:
        if isinstance(w, (tk.Label, ttk.Label)):
            return str(w.cget("text"))
        if isinstance(w, (tk.Entry, ttk.Entry)):
            return w.get()
        if isinstance(w, tk.Text):
            return w.get("1.0", "end-1c")
        if isinstance(w, ttk.Treeview):
            heads = [w.heading(c, "text") for c in w["columns"]]
            rows = ["\t".join(heads)]
            for iid in w.get_children():
                rows.append("\t".join(str(v) for v in w.item(iid, "values")))
            return "\n".join(rows)
    except Exception:
        pass
    return ""


def _all_texts(widget):
    """Textes d'une fenêtre, dans l'ordre d'affichage (haut en bas, gauche à droite)."""
    found = []

    def walk(w):
        for c in w.winfo_children():
            if isinstance(c, tk.Toplevel):
                continue
            t = _widget_text(c) if isinstance(c, SelLabel) or not isinstance(c, (ttk.Treeview, tk.Text)) else ""
            if t.strip() and c.winfo_ismapped():
                found.append((c.winfo_rooty(), c.winfo_rootx(), t.strip()))
            walk(c)
    walk(widget)
    found.sort()
    lines, last_y = [], None
    for y, _x, t in found:                   # même ligne (étiquette + valeur) → séparées par une tabulation
        if last_y is not None and abs(y - last_y) < 6:
            lines[-1] += "\t" + t
        else:
            lines.append(t)
            last_y = y
    return "\n".join(lines)


def install_copy_menu(root):
    """Clic droit sur un texte d'information (étiquette, liste) : le copier, ou toute la fenêtre."""
    def copy(text):
        root.clipboard_clear()
        root.clipboard_append(text)

    def popup(ev):
        w = ev.widget
        txt = _widget_text(w).strip()
        mnu = tk.Menu(root, tearoff=0)
        if txt and not isinstance(w, ttk.Treeview):
            short = txt.replace("\n", " ")
            mnu.add_command(label=f"Copier « {short[:40]}{'…' if len(short) > 40 else ''} »",
                            command=lambda: copy(txt))
        if isinstance(w, ttk.Treeview):
            sel = w.selection()
            if sel:
                mnu.add_command(label="Copier la ligne",
                                command=lambda: copy("\t".join(str(v) for v in w.item(sel[0], "values"))))
            mnu.add_command(label="Copier tout le tableau", command=lambda: copy(_widget_text(w)))
        mnu.add_command(label="Copier tout le texte de la fenêtre",
                        command=lambda: copy(_all_texts(w.winfo_toplevel())))
        mnu.tk_popup(ev.x_root, ev.y_root)
    for cls in ("TLabel", "Label"):
        root.bind_class(cls, "<Button-3>", popup, add="+")
    root.bind_class("Treeview", "<Button-3>", lambda ev: None if ev.widget.bind("<Button-3>") else popup(ev),
                    add="+")


def _tray_image(alert=False):
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse((2, 2, 62, 62), fill=(10, 91, 214, 255))
    d.rectangle((14, 14, 50, 23), fill="white")      # barre du T
    d.rectangle((27, 14, 37, 52), fill="white")      # pied du T
    if alert:
        d.ellipse((40, 0, 64, 24), fill=(255, 196, 0, 255), outline=(120, 80, 0, 255), width=2)
    return img


class Tray:
    """Icône TiltoCore dans la zone de notification de Windows."""

    def __init__(self, ui_queue):
        self.ok = pystray is not None
        if not self.ok:
            return
        self.img = _tray_image(False)
        self.img_alert = _tray_image(True)
        menu = pystray.Menu(
            # clic gauche sur l'icône : afficher / réduire (alterne)
            pystray.MenuItem("Afficher / réduire", lambda *a: ui_queue.put(("tray_toggle", {})),
                             default=True, visible=False),
            pystray.MenuItem("Ouvrir TiltoCore", lambda *a: ui_queue.put(("tray_show", {}))),
            pystray.MenuItem("Redémarrer l'application", lambda *a: ui_queue.put(("tray_restart", {}))),
            pystray.MenuItem("Quitter", lambda *a: ui_queue.put(("tray_quit", {}))),
        )
        self.icon = pystray.Icon("TiltoCore", self.img, "TiltoCore", menu)
        self._hook_balloon_click(ui_queue)
        threading.Thread(target=self._run, daemon=True).start()
        if not IS_WIN:
            threading.Timer(3, self._check_docked).start()

    def _check_docked(self):
        """Linux : bureau sans zone de notification (GNOME sans extension, Wayland…) : pas d'icône,
        donc on ne cache jamais la fenêtre (elle reste réduite dans la barre des tâches)."""
        try:
            if hasattr(self.icon, "_systray_manager") and not self.icon._systray_manager:
                self.ok = False
                log.info("Pas de zone de notification sur ce bureau : icône désactivée")
        except Exception:
            pass

    def _hook_balloon_click(self, ui_queue):
        """Windows : un clic sur la notification (bulle) envoie NIN_BALLOONUSERCLICK à l'icône ;
        pystray l'ignore, on l'intercepte pour ouvrir le canal du message."""
        if sys.platform != "win32":
            return
        try:
            from pystray._util import win32 as pw32
            handlers = self.icon._message_handlers
            orig = handlers[pw32.WM_NOTIFY]
        except Exception as e:
            log.info("Clic sur les notifications non géré : %s", e)
            return
        NIN_BALLOONUSERCLICK = 0x0405

        def on_notify(wparam, lparam):
            if lparam == NIN_BALLOONUSERCLICK:
                ui_queue.put(("notif_click", {}))
                return 0
            return orig(wparam, lparam)
        handlers[pw32.WM_NOTIFY] = on_notify

    def _run(self):
        try:
            self.icon.run()
        except Exception:
            log.exception("Icône de notification")
            self.ok = False

    def update(self, title, alert):
        if not self.ok:
            return
        try:
            self.icon.title = title[:120]
            self.icon.icon = self.img_alert if alert else self.img
        except Exception:
            pass

    def notify(self, title, text):
        """Notification : bulle Windows, ou notification du bureau sous Linux (notify-send)."""
        if not IS_WIN and shutil.which("notify-send") and \
                not (self.ok and getattr(self.icon, "HAS_NOTIFICATION", False)):
            try:
                import subprocess
                icon = os.path.join(APP_DIR, "tiltocore.png")
                subprocess.Popen(["notify-send", "-a", "TiltoCore"] + (["-i", icon] if os.path.exists(icon) else [])
                                 + [title[:60], text[:250]], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception as e:
                log.info("notify-send : %s", e)
        if not self.ok:
            return False
        try:
            self.icon.notify(text[:250], title[:60])
            return True
        except Exception as e:
            log.info("Notification impossible : %s", e)
            return False

    def stop(self):
        if self.ok:
            try:
                self.icon.stop()
            except Exception:
                pass


class MacrosWindow:
    """Liste des macros &xxx utilisables dans les messages (double-clic = insérer)."""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Macros")
        w.geometry("900x470")
        w.protocol("WM_DELETE_WINDOW", self.close)
        ttk.Label(w, padding=(8, 8, 8, 2), justify="left", wraplength=860, text=(
            "Écris une macro dans un message (ex. « Salut &user, météo : &meteo ») : elle est remplacée par "
            "sa valeur au moment de l'envoi, y compris pour les messages envoyés par le serveur TCP. "
            "Double-clic sur une macro pour l'insérer dans la zone de saisie.")).pack(anchor="w")
        fr = ttk.Frame(w, padding=(8, 4))
        fr.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(fr, columns=("m", "d", "v"), show="headings", height=11)
        for c, t, wd in (("m", "Macro", 90), ("d", "Description", 470), ("v", "Valeur maintenant", 280)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=wd, anchor="w", stretch=(c != "m"))
        self.tree.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tree.yview)
        sb.pack(side="left", fill="y")
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.bind("<Double-Button-1>", self.insert)
        self.ctx_var = tk.StringVar()
        ttk.Label(w, textvariable=self.ctx_var, foreground="#777", padding=(8, 0)).pack(anchor="w")

        mf = ttk.LabelFrame(w, text="Lieu pour &meteo", padding=6)
        mf.pack(fill="x", padx=8, pady=8)
        mc = app.worker.macros.meteo_cfg()
        self.lieu = tk.StringVar(value=mc.get("lieu", ""))
        self.lat = tk.StringVar(value=str(mc.get("latitude", "")))
        self.lon = tk.StringVar(value=str(mc.get("longitude", "")))
        ttk.Label(mf, text="Lieu").pack(side="left")
        ttk.Entry(mf, textvariable=self.lieu, width=20).pack(side="left", padx=4)
        ttk.Button(mf, text="Chercher les coordonnées", command=self.geocode).pack(side="left", padx=4)
        ttk.Label(mf, text="Latitude").pack(side="left", padx=(10, 0))
        ttk.Entry(mf, textvariable=self.lat, width=9).pack(side="left", padx=4)
        ttk.Label(mf, text="Longitude").pack(side="left")
        ttk.Entry(mf, textvariable=self.lon, width=9).pack(side="left", padx=4)
        ttk.Button(mf, text="Enregistrer", command=self.save_meteo).pack(side="left", padx=8)
        self.refresh()

    def refresh(self):
        app = self.app
        e = app.entry(app.cur) if app.cur else None
        key = app.cur if e and not e.get("det") else None
        canal = e["name"] if e else ""
        vals = app.worker.macros.values(key, canal)
        vals["meteo"] = "(calculée à l'envoi)"
        self.tree.delete(*self.tree.get_children())
        for name, desc in MACROS:
            self.tree.insert("", "end", iid=name, values=(f"&{name}", desc, vals.get(name) or "—"))
        self.ctx_var.set(f"Valeurs pour le canal affiché : {canal}" if canal else "Aucun canal affiché.")
        fut = app.worker.submit(app.worker.macros.meteo())

        def done(f):
            try:
                txt = f.result()
            except Exception:
                return
            app.ui_queue.put(("macro_meteo", {"text": txt}))
        if fut:
            fut.add_done_callback(done)

    def show_meteo(self, txt):
        if self.win.winfo_exists() and self.tree.exists("meteo"):
            self.tree.set("meteo", "v", txt)

    def insert(self, _evt=None):
        sel = self.tree.selection()
        if not sel:
            return
        box = self.app.entry_box
        pos = box.index("insert")
        before = box.get()[:pos]
        txt = ("" if not before or before.endswith(" ") else " ") + f"&{sel[0]} "
        box.insert(pos, txt)
        box.icursor(pos + len(txt))
        self.app.root.lift()
        box.focus_force()

    def geocode(self):
        name = self.lieu.get().strip()
        if not name:
            return
        url = ("https://geocoding-api.open-meteo.com/v1/search?count=1&language=fr&name="
               + urllib.parse.quote(name))
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "TiltoCore"})
            with urllib.request.urlopen(req, timeout=10) as r:
                res = (json.loads(r.read().decode("utf-8")).get("results") or [])
        except Exception as e:
            messagebox.showerror("TiltoCore", f"Recherche impossible : {e}", parent=self.win)
            return
        if not res:
            messagebox.showinfo("TiltoCore", f"Lieu « {name} » introuvable.", parent=self.win)
            return
        r = res[0]
        self.lat.set(f"{r['latitude']:.4f}")
        self.lon.set(f"{r['longitude']:.4f}")
        messagebox.showinfo("TiltoCore", f"Trouvé : {r.get('name')} ({r.get('admin1', '')}, "
                                         f"{r.get('country', '')}). Clique « Enregistrer » pour garder ce lieu.",
                            parent=self.win)

    def save_meteo(self):
        try:
            lat, lon = float(self.lat.get().replace(",", ".")), float(self.lon.get().replace(",", "."))
        except ValueError:
            messagebox.showerror("TiltoCore", "Latitude / longitude invalides.", parent=self.win)
            return
        self.app.cfg["meteo"] = {"lieu": self.lieu.get().strip(), "latitude": lat, "longitude": lon}
        save_config(self.app.cfg)
        log.info("Lieu météo : %s (%s, %s)", self.lieu.get().strip(), lat, lon)
        self.refresh()

    def close(self):
        self.app.macros_win = None
        self.win.destroy()


def channel_secret_hex(name, secret_hex):
    """Clé connue du canal : celle du module, sinon dérivée du nom pour un canal #."""
    if secret_hex and secret_hex != "0" * 32:
        return secret_hex
    if name.startswith("#"):
        return hashlib.sha256(name.encode("utf-8")).digest()[:16].hex()
    if name.lower() == "public":
        return PUBLIC_KEY
    return ""


def channel_type(name, secret_hex):
    if secret_hex == PUBLIC_KEY:
        return "Public (clé connue de tous)"
    if name.startswith("#") and secret_hex == hashlib.sha256(name.encode("utf-8")).digest()[:16].hex():
        return "Hashtag (clé calculée à partir du nom)"
    if secret_hex:
        return "Privé (clé aléatoire : ne la partager qu'aux membres)"
    return "Inconnu"


def qr_pil(data, box_size=5, border=2):
    img = qrcode.make(data, box_size=box_size, border=border)
    img = img.get_image() if hasattr(img, "get_image") else getattr(img, "_img", img)
    return img.convert("RGB")


def share_url(name, secret_hex, region=""):
    url = (f"meshcore://channel/add?name={urllib.parse.quote(name, safe='')}"
           f"&secret={secret_hex}")
    if region:
        url += f"&region_scope={urllib.parse.quote(region, safe='')}"
    return url


class DetectedInfoWindow:
    """Fiche d'un canal capté à la radio mais absent du module."""

    def __init__(self, app, e):
        self.app, self.e = app, e
        d = app.worker.scan.snapshot().get(e["det"], {})
        nom = d.get("nom")
        cle = ChannelScanner.key_of(nom)[0].hex() if nom else ""
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — {e['name']}")
        w.resizable(False, False)
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=e["name"], font=(UI_FONT, 14, "bold")).grid(row=0, column=0, columnspan=2,
                                                                          sticky="w", pady=(0, 8))
        msgs = d.get("messages") or []
        last = msgs[-1] if msgs else None
        rows = [
            ("Sur le module", "non"),
            ("Hash du canal", f"{d.get('hash', '?')}  (identifiant visible dans les paquets radio)"),
            ("Messages captés", str(d.get("nb", 0))),
            ("Premier / dernier", f"{d.get('premier', '—')}  →  {d.get('dernier', '—')}"),
            ("SNR (dernier)", f"{d['snr']} dB" if d.get("snr") is not None else "—"),
            ("Dernier message", f"{last['expediteur']} : {last['texte']}" if last else
             ("—" if nom else "illisible tant que le nom ou la clé du canal n'est pas connu")),
        ]
        r = 1
        ttk.Label(f, text="Clé du canal :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=1)
        kf = ttk.Frame(f)
        kf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
        if cle:
            self.cle = tk.StringVar(value=cle)
            ttk.Entry(kf, textvariable=self.cle, width=36, state="readonly",
                      font=(MONO_FONT, 10)).pack(side="left")
            ttk.Button(kf, text="Copier", command=self.copy).pack(side="left", padx=4)
            self.ok = ttk.Label(kf, text="", foreground="#1a7f37")
            self.ok.pack(side="left")
        else:
            ttk.Label(kf, text="inconnue (canal privé ou nom pas encore trouvé)").pack(side="left")
        for k, v in rows:
            r += 1
            ttk.Label(f, text=k + " :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=1)
            SelLabel(f, text=v, wraplength=420).grid(row=r, column=1, sticky="nw", padx=6, pady=1)
        r += 1
        ttk.Label(f, foreground="#888", wraplength=520, text=(
            "Les canaux sont identifiés par leur clé, pas par leur nom : deux canaux "
            "peuvent porter le même nom avec des clés différentes. Un canal # a pour clé "
            "les 16 premiers octets du SHA-256 de son nom.")).grid(row=r, column=0, columnspan=2,
                                                                   sticky="w", pady=(10, 6))
        r += 1
        bf = ttk.Frame(f)
        bf.grid(row=r, column=0, columnspan=2, sticky="e", pady=(6, 0))
        ttk.Button(bf, text="+ Ajouter…", command=self.add).pack(side="left")
        ttk.Button(bf, text="Ignorer", command=lambda: self.act(app.ignore)).pack(side="left", padx=4)
        ttk.Button(bf, text="Refuser", command=lambda: self.act(app.refuse)).pack(side="left")
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="left", padx=(12, 0))

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.cle.get())
        self.ok.configure(text="copiée")

    def add(self):
        self.win.destroy()
        AddChannelDialog(self.app, self.e["name"] if self.e["identified"] else "", select=self.e["det"])

    def act(self, fn):
        self.win.destroy()
        fn(self.e)


class InfoWindow:
    """Fenêtre d'informations sur un canal (clé, lien de partage, QR code)."""

    def __init__(self, app, e):
        # vérifie directement dans la liste des canaux lue dans le module
        c = next((ch for ch in app.channels if not ch["empty"] and chan_key(ch) == e["key"]), None)
        e = dict(e, idx=c["idx"] if c else None)
        log.info("Infos canal %s : sur le module=%s (liste lue : %s, %d canal(aux) : %s)", e["key"],
                 c["idx"] if c else None, app.channels_loaded, len(app.visible_channels()),
                 ", ".join(ch["name"] for ch in app.visible_channels()))
        self.app, self.e = app, e
        name = e["name"]
        self.secret = channel_secret_hex(name, (c or {}).get("secret", ""))
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — infos {name}")
        w.resizable(False, False)
        body = ttk.Frame(w, padding=10)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nw")
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="n", padx=(16, 0))

        msgs = app.store.channel(e["key"])
        recus = [m for m in msgs if not m["sortant"]]
        emis = [m for m in msgs if m["sortant"]]
        dates = sorted(m["envoi"] for m in msgs)
        senders = {m["de"] for m in recus}
        last = max(recus, key=lambda m: m["recu"]) if recus else None
        chash = hashlib.sha256(bytes.fromhex(self.secret)).hexdigest()[:2] if self.secret else "?"
        scope = app.worker.default_scope

        rows = [
            ("Nom", name),
            ("Type", channel_type(name, self.secret)),
            ("Sur le module", f"oui, emplacement {e['idx']}" if e["idx"] is not None else
             ("non (absent du module)" if app.channels_loaded else "inconnu (liste des canaux pas encore lue)")),
            ("Clé (hex)", self.secret or "inconnue (canal privé absent du module)"),
            ("Hash du canal", f"{chash}  (identifiant visible dans les paquets radio)"),
            ("Région du module", scope or "aucune (non configurée ou non disponible)"),
            ("Messages", f"{len(msgs)}  ({len(recus)} reçus, {len(emis)} émis)"),
            ("Période", f"{dates[0]:%d/%m/%Y %H:%M}  →  {dates[-1]:%d/%m/%Y %H:%M}" if dates else "—"),
            ("Expéditeurs", str(len(senders))),
            ("Dernier reçu", f"{last['de']} le {last['recu']:%d/%m/%Y à %H:%M}" if last else "—"),
        ]
        for i, (k, v) in enumerate(rows):
            ttk.Label(left, text=k + " :", foreground="#555").grid(row=i, column=0, sticky="nw", pady=1)
            SelLabel(left, text=v, wraplength=380).grid(row=i, column=1, sticky="nw", padx=6, pady=1)
        r = len(rows)
        ttk.Label(left, text="Région du canal :", foreground="#555").grid(row=r, column=0, sticky="w", pady=(8, 1))
        rf = ttk.Frame(left)
        rf.grid(row=r, column=1, sticky="w", padx=6, pady=(8, 1))
        self.region = tk.StringVar(value=app.cfg.get("regions", {}).get(e["key"], ""))
        ent = ttk.Entry(rf, textvariable=self.region, width=12)
        ent.pack(side="left")
        self.scope = (scope or "").lstrip("#")
        hint = (f"vide = région du module ({self.scope})" if self.scope else "vide = aucune (pas de région sur le module)")
        ttk.Label(rf, text=f"({hint} ; * = aucune)", foreground="#888").pack(side="left", padx=4)
        self.region.trace_add("write", lambda *a: self.update_link(save=True))

        ttk.Label(left, text="Lien de partage :", foreground="#555").grid(row=r + 1, column=0, sticky="nw", pady=(8, 1))
        lf = ttk.Frame(left)
        lf.grid(row=r + 1, column=1, sticky="we", padx=6, pady=(8, 1))
        self.url = tk.StringVar()
        ttk.Entry(lf, textvariable=self.url, width=56, state="readonly").pack(fill="x")
        bf = ttk.Frame(lf)
        bf.pack(anchor="w", pady=4)
        ttk.Button(bf, text="Copier le lien", command=self.copy).pack(side="left")
        self.btn_png = ttk.Button(bf, text="Enregistrer le QR (PNG)…", command=self.save_png)
        self.btn_png.pack(side="left", padx=4)
        self.copied = ttk.Label(bf, text="", foreground="#1a7f37")
        self.copied.pack(side="left", padx=4)

        self.qr_label = ttk.Label(right)
        self.qr_label.pack()
        ttk.Label(right, text="à scanner avec l'appli MeshCore", foreground="#888").pack()
        ttk.Button(body, text="Fermer", command=w.destroy).grid(row=1, column=1, sticky="e", pady=(8, 0))
        if not self.secret:
            self.btn_png.configure(state="disabled")
        self.update_link()

    def update_link(self, save=False):
        reg = self.region.get().strip()
        regs = self.app.cfg.setdefault("regions", {})
        if save and regs.get(self.e["key"], "") != reg:
            if reg:
                regs[self.e["key"]] = reg
            else:
                regs.pop(self.e["key"], None)
            save_config(self.app.cfg)
        if not self.secret:
            self.url.set("indisponible : clé inconnue")
            self.qr_label.configure(image="", text="(pas de QR code)")
            return
        # champ vide -> région du module ; "*" -> aucune région
        eff = "" if reg == "*" else (reg.lstrip("#") if reg else self.scope)
        url = share_url(self.e["name"], self.secret, eff)
        self.url.set(url)
        if qrcode is None:
            self.qr_label.configure(text=f"QR code indisponible :\nrelance {INSTALLER}\n(librairie qrcode)")
            return
        img = qr_pil(url)
        self.qr_pil = img
        self.qr_img = ImageTk.PhotoImage(img)
        self.qr_label.configure(image=self.qr_img, text="")

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.url.get())
        self.copied.configure(text="copié ✓")
        self.win.after(2000, lambda: self.copied.configure(text=""))

    def save_png(self):
        if qrcode is None or not getattr(self, "qr_pil", None):
            return
        from tkinter import filedialog
        fn = filedialog.asksaveasfilename(parent=self.win, defaultextension=".png",
                                          initialfile=f"canal{safe_filename(self.e['name'])}.png",
                                          filetypes=[("Image PNG", "*.png")])
        if fn:
            qr_pil(self.url.get(), box_size=10, border=4).save(fn)


def _age(ts):
    """'il y a 5 min' à partir d'une date texte."""
    d = _pdt(ts or "")
    if not d:
        return ""
    sec = (datetime.datetime.now() - d).total_seconds()
    if sec < 60:
        return "à l'instant"
    if sec < 3600:
        return f"il y a {int(sec // 60)} min"
    if sec < 86400:
        return f"il y a {int(sec // 3600)} h"
    return f"il y a {int(sec // 86400)} j"


def contact_url(name, key, typ):
    return (f"meshcore://contact/add?name={urllib.parse.quote_plus(name or '')}"
            f"&public_key={key}&type={int(typ) if typ in (1, 2, 3, 4) else 1}")


NOTES_FILE = os.path.join(APP_DIR, "notes.json")


def load_notes():
    try:
        with open(NOTES_FILE, encoding="utf-8") as f:
            return json.load(f).get("notes", {})
    except FileNotFoundError:
        return {}
    except Exception as e:
        log.warning("notes.json illisible : %s", e)
        return {}


_notes_cache = {"mtime": None, "notes": {}}


def notes_cached():
    """Notes, relues seulement si notes.json a changé."""
    try:
        m = os.path.getmtime(NOTES_FILE)
    except OSError:
        return {}
    if m != _notes_cache["mtime"]:
        _notes_cache["mtime"], _notes_cache["notes"] = m, load_notes()
    return _notes_cache["notes"]


def has_note(key=None, node_id=None, name=None):
    notes = notes_cached()
    if not notes:
        return False
    if key and ("cle:" + key.lower()) in notes:
        return True
    if name and ("id:" + name.lower()) in notes:
        return True
    if node_id:
        nid = node_id.lower()
        return ("id:" + nid) in notes or any(k.startswith("cle:" + nid) for k in notes)
    return False


NOTE_MARK = "📝 "


def save_note(note_key, name, text, replaces=()):
    """Note libre sur un nœud, gardée à part (le nettoyage des voisins ne l'efface pas).
    `replaces` : anciennes clés de la même note (prise sous le nom, avant que la clé soit connue)."""
    notes = load_notes()
    for old in replaces:
        if old != note_key:
            notes.pop(old, None)
    text = text.strip()
    if text:
        notes[note_key] = {"nom": name, "note": text,
                           "modifiee": datetime.datetime.now().strftime(DT_FMT)}
    else:
        notes.pop(note_key, None)
    tmp = NOTES_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"notes": notes}, f, indent=1, ensure_ascii=False)
    os.replace(tmp, NOTES_FILE)


def channel_observations(app):
    """Toutes les réceptions de messages de canal avec leur chemin :
    (émetteur, texte, chemin, date, canal) — historique, canaux détectés et journal radio."""
    out = []
    with app.worker.store.lock:
        msgs = list(app.worker.store.msgs)
    for m in msgs:
        if not m["sortant"] and m.get("chemin"):
            out.append((m["de"], m["texte"], m["chemin"], m["recu"].strftime(DT_FMT) if m.get("recu") else "",
                        m["canal"]))
    for d in app.worker.scan.snapshot().values():
        for m in d.get("messages", []):
            if m.get("chemin"):
                out.append((m.get("expediteur"), m.get("texte"), m["chemin"], m.get("date_reception") or "",
                            d.get("nom") or ""))
    for r in app.worker.radio.snapshot():         # y compris l'écho de mes propres messages
        if r["type"] == 5 and r.get("de") and r["chemin"]:
            out.append((r["de"], r.get("texte"), r["chemin"], r["heure"].strftime(DT_FMT), r.get("canal")))
    # nœud renommé (même clé publique) : ses anciens noms sont regroupés sous le nom actuel
    alias = app.worker.nb.alias_map()
    if alias:
        out = [(alias.get((de or "").lower(), de),) + o[1:] for o in out for de in (o[0],)]
    return out


def name_with_old(app, name):
    old = app.worker.nb.old_names(name)
    return f"{name} (ex-{', ex-'.join(old)})" if old else name


_xcache = {"sig": None, "items": []}


def foreign_nodes():
    """Nœuds connus ailleurs : voisins.json des AUTRES modules, et annonces (adverts) de tous les
    journaux radio. Liste de dicts {module, cle, nom, type, lat, lon, derniere, source}. Mis en cache."""
    files = []
    if os.path.isdir(MODULES_DIR):
        for mid in sorted(os.listdir(MODULES_DIR)):
            p = os.path.join(MODULES_DIR, mid)
            for f in ("voisins.json", "radio.json"):
                fp = os.path.join(p, f)
                if os.path.isfile(fp):
                    files.append((mid, f, fp, os.path.getmtime(fp)))
    sig = tuple((fp, mt) for _, _, fp, mt in files) + (DATA_DIR,)
    if sig == _xcache["sig"]:
        return _xcache["items"]
    items = []
    cur = os.path.normcase(DATA_DIR)
    for mid, f, fp, _ in files:
        try:
            with open(fp, encoding="utf-8") as fh:
                data = json.load(fh)
        except Exception:
            continue
        if f == "voisins.json":
            if os.path.normcase(os.path.dirname(fp)) == cur:
                continue                          # le module actuel : déjà dans la liste des voisins
            for k, n in (data.get("noeuds") or {}).items():
                if n.get("cle") or n.get("nom"):
                    items.append({"module": mid, "cle": (n.get("cle") or "").lower(), "nom": n.get("nom") or "",
                                  "anciens": n.get("anciens_noms", []), "type": n.get("type"),
                                  "lat": n.get("lat"), "lon": n.get("lon"), "derniere": n.get("derniere") or "",
                                  "source": "voisins"})
        else:
            for r in data.get("paquets", []):
                c = r.get("champs") or {}
                if r.get("type") == 4 and c.get("adv_key"):
                    items.append({"module": mid, "cle": str(c["adv_key"]).lower(), "nom": c.get("adv_name") or "",
                                  "anciens": [], "type": c.get("adv_type"), "lat": c.get("adv_lat"),
                                  "lon": c.get("adv_lon"), "derniere": r.get("heure") or "", "source": "radio"})
    _xcache.update(sig=sig, items=items)
    return items


def foreign_lookup(name=None, prefix=None):
    """Cherche un nœud (par nom ou par début de clé) dans les autres modules et les journaux radio.
    Un résultat par clé publique, le plus récent."""
    name_l = (name or "").lower()
    pre = (prefix or "").lower()
    best = {}
    for it in foreign_nodes():
        ok = (name_l and (it["nom"].lower() == name_l or name_l in [a.lower() for a in it["anciens"]])) or \
             (pre and it["cle"] and it["cle"].startswith(pre))
        if not ok:
            continue
        k = it["cle"] or ("nom:" + it["nom"])
        if k not in best or it["derniere"] > best[k]["derniere"]:
            best[k] = it
    return sorted(best.values(), key=lambda x: x["derniere"], reverse=True)


def foreign_names(prefix):
    """Noms trouvés ailleurs pour un identifiant de relais inconnu ici."""
    return sorted({it["nom"] for it in foreign_lookup(prefix=prefix) if it["nom"]})


def node_info_by_id(app, rid):
    """Ouvre la fiche d'un relais à partir de son ID (ou de sa clé) ; choix si plusieurs nœuds."""
    nodes, _, _, _ = app.worker.nb.snapshot()
    rid = rid.lower()
    cands = [(k, n) for k, n in nodes.items() if n.get("cle") and (n["cle"].lower().startswith(rid)
                                                                      or rid.startswith(n["cle"].lower()))]
    if len(cands) == 1:
        NodeInfoWindow(app, cands[0][0], rid[:2 * app.worker.nb.hb])
    else:
        NodeInfoWindow(app, None, rid[:2 * app.worker.nb.hb])


def node_info_by_name(app, name):
    """Fiche d'un nœud d'après son nom ; s'il n'est pas encore connu (pas d'annonce reçue),
    fiche minimale quand même, pour pouvoir y mettre une note."""
    nodes, _, _, _ = app.worker.nb.snapshot()
    cands = [k for k, n in nodes.items() if n.get("nom") == name]
    if cands:
        cands.sort(key=lambda k: nodes[k].get("derniere") or "", reverse=True)   # le plus récent
        NodeInfoWindow(app, cands[0])
    else:
        NodeInfoWindow(app, None, None, display_name=name)


def _reuse_window(app, key):
    """Fenêtre de détail déjà ouverte pour ce nœud : la remettre au premier plan au lieu d'en ouvrir une autre."""
    reg = app.__dict__.setdefault("detail_wins", {})
    w = reg.get(key)
    if w is not None and w.win.winfo_exists():
        w.win.deiconify()
        w.win.lift()
        w.win.focus_force()
        return True
    reg.pop(key, None)
    return False


def open_sender_relays(app, sender):
    sender = app.worker.nb.alias_map().get(sender.lower(), sender)
    key = ("relais_de", sender)
    if not _reuse_window(app, key):
        app.detail_wins[key] = SenderRelaysWindow(app, sender)


def open_repeater_senders(app, rid, name):
    key = ("emetteurs", (rid or "").lower()[:2 * app.worker.nb.hb])
    if not _reuse_window(app, key):
        app.detail_wins[key] = RepeaterSendersWindow(app, rid, name)


class SenderRelaysWindow:
    """Relais par lesquels un émetteur passe en premier (où il émet le plus souvent)."""

    def __init__(self, app, sender):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        sender = app.worker.nb.alias_map().get(sender.lower(), sender)     # ancien nom → nom actuel
        w.title(f"TiltoCore — relais utilisés par {sender}")
        w.geometry("820x400")
        first = {}                     # (texte) -> set des 1ers relais vus pour ce message
        dates = {}
        for de, texte, hops, date, canal in channel_observations(app):
            if de != sender or not hops:
                continue
            h = hops[0].lower()
            first.setdefault(texte or "", set()).add(h)
            dates[h] = max(dates.get(h, ""), date or "")
        stats = {}
        for hs in first.values():
            for h in hs:
                stats[h] = stats.get(h, 0) + 1
        rows = sorted(stats.items(), key=lambda kv: -kv[1])
        total = len(first)
        ttk.Label(w, padding=(8, 8, 8, 4), wraplength=790, justify="left", text=(
            f"Premiers relais des messages de {name_with_old(app, sender)} : le répéteur qui a reçu son message en direct (saut zéro). "
            "Celui qui revient le plus est le plus proche de lui. Un message capté par plusieurs chemins compte "
            "une fois par relais.")).pack(anchor="w")
        fr = ttk.Frame(w, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("id", "ID", 70), ("nom", "Relais", 380), ("n", "Messages", 80), ("pc", "%", 60),
                ("d", "Dernier", 130))
        t = self.tree = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, wd in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=wd, anchor="w" if cid in ("nom", "d", "id") else "center", stretch=(cid == "nom"))
        t.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sb.pack(side="left", fill="y")
        t.configure(yscrollcommand=sb.set)
        nb = app.worker.nb
        self.names = {}
        for h, n in rows:
            names = nb.names_for(h)
            if not names and nb.link_prefix(h):     # inconnu ici, connu ailleurs : relié
                nb.save(force=True)
                names = nb.names_for(h)
            if not names:                            # plusieurs possibilités ailleurs
                fn = foreign_names(h)
                names = [x + " (autre module)" for x in fn]
            nm = " / ".join(names[:3]) + (f" (+{len(names) - 3})" if len(names) > 3 else "") if names else "(inconnu)"
            self.names[h] = nm if names else f"relais {h}"
            t.insert("", "end", iid=h, values=(h, nm, n, f"{100 * n / total:.0f}" if total else "",
                                               dates.get(h, "")[:16]))
        t.bind("<Double-1>", self.open_relay)
        t.bind("<Button-3>", self.popup)
        bot = ttk.Frame(w, padding=8)
        bot.pack(fill="x")
        ttk.Label(bot, foreground="#777", text=(f"{total} message(s) de {sender} avec chemin connu" if total else
                                                f"Aucun message de {sender} avec chemin connu pour l'instant "
                                                "(messages reçus en direct, sans relais, ou pas encore reçus).")
                  ).pack(side="left")
        ttk.Label(bot, foreground="#888", text="Double-clic : émetteurs partis par ce relais").pack(side="left",
                                                                                                   padx=12)
        ttk.Button(bot, text="Fermer", command=w.destroy).pack(side="right")

    def open_relay(self, _e=None):
        sel = self.tree.selection()
        if sel:
            open_repeater_senders(self.app, sel[0], self.names.get(sel[0], sel[0]))

    def popup(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        mnu = tk.Menu(self.win, tearoff=0)
        mnu.add_command(label="Infos…", command=lambda: node_info_by_id(self.app, iid))
        mnu.add_command(label="Émetteurs partis par ce relais…", command=self.open_relay)
        mnu.tk_popup(e.x_root, e.y_root)


class RepeaterSendersWindow:
    """Compagnons dont les messages sont partis par ce répéteur (1er saut) : aide à trouver son propriétaire."""

    def __init__(self, app, key, name):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — émetteurs passés par {name}")
        w.geometry("860x440")
        key = (key or "").lower()          # clé publique complète, ou seulement l'ID vu dans les chemins
        msgs_seen = {}                         # (émetteur, texte) -> infos agrégées sur toutes les copies

        def same(h):
            return key.startswith(h) or h.startswith(key)

        def count(de, texte, chemin, date, canal):
            if not de or not chemin:
                return
            hops = [h.lower() for h in chemin if h]
            if not hops or not any(same(h) for h in hops):
                return
            m = msgs_seen.setdefault((de, texte or ""), {"premier": False, "date": "", "canal": canal})
            m["premier"] = m["premier"] or same(hops[0])
            m["date"] = max(m["date"], date or "")
        for de, texte, hops, date, canal in channel_observations(app):
            count(de, texte, hops, date, canal)
        me = app.worker.my_name or ""
        me = app.worker.nb.alias_map().get(me.lower(), me)
        stats = {}
        for (de, _), m in msgs_seen.items():
            label = f"toi ({de})" if me and de == me else name_with_old(app, de)
            st = stats.setdefault(label, {"premier": 0, "via": 0, "dernier": "", "canaux": set(), "nom": de})
            st["via"] += 1
            st["premier"] += 1 if m["premier"] else 0
            st["dernier"] = max(st["dernier"], m["date"])
            if m["canal"]:
                st["canaux"].add(m["canal"])
        rows = sorted(stats.items(), key=lambda kv: (-kv[1]["premier"], -kv[1]["via"], kv[0].lower()))

        ttk.Label(w, padding=(8, 8, 8, 4), wraplength=830, justify="left", text=(
            f"Émetteurs dont {name} (ID {key[:2 * app.worker.nb.hb]}) a été le 1er relais : leur message est "
            "parti d'eux et a été reçu en direct (saut zéro) par ce répéteur. Ce sont ses voisins directs ; "
            "celui qui en a le plus est le plus probablement son propriétaire. Basé sur l'historique et les "
            "canaux détectés ; les identifiants courts peuvent correspondre à plusieurs répéteurs.")).pack(anchor="w")
        fr = ttk.Frame(w, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("de", "Émetteur", 220), ("p", "1er saut", 70), ("v", "Via (total)", 90),
                ("d", "Dernier message", 130), ("c", "Canaux", 300))
        t = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, wd in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=wd, anchor="w" if cid in ("de", "c", "d") else "center", stretch=(cid == "c"))
        t.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sb.pack(side="left", fill="y")
        t.configure(yscrollcommand=sb.set)
        self.tree, self.sender_names = t, {}

        def popup(e):
            iid = t.identify_row(e.y)
            if not iid or iid not in self.sender_names:
                return
            t.selection_set(iid)
            nm = self.sender_names[iid]
            mnu = tk.Menu(w, tearoff=0)
            mnu.add_command(label="Infos…", command=lambda: node_info_by_name(app, nm))
            mnu.add_command(label="Relais d'où il émet le plus souvent…",
                            command=lambda: open_sender_relays(app, nm))
            mnu.tk_popup(e.x_root, e.y_root)
        t.bind("<Button-3>", popup)
        t.bind("<Double-1>", lambda e: (lambda s: open_sender_relays(app, self.sender_names[s[0]])
                                        if s else None)(t.selection()))
        bot = ttk.Frame(w, padding=8)
        bot.pack(fill="x")
        allv = tk.BooleanVar(value=False)
        info = ttk.Label(bot, foreground="#777", wraplength=520, justify="left")

        def fill():
            t.delete(*t.get_children())
            shown = [(de, s) for de, s in rows if allv.get() or s["premier"]]
            for i, (de, s) in enumerate(shown):
                iid = f"s{i}"
                self.sender_names[iid] = s["nom"]
                t.insert("", "end", iid=iid, values=(de, s["premier"], s["via"], s["dernier"][:16],
                                                     ", ".join(sorted(s["canaux"]))))
            if shown:
                info.configure(text=f"{len(shown)} émetteur(s)")
            elif rows:
                info.configure(text=f"Aucun émetteur ne l'a eu en 1er saut ({len(rows)} passent par lui plus loin "
                                    "dans le chemin). Normal pour un répéteur qui relaie surtout vers toi, "
                                    "comme ton propre répéteur : il est le dernier relais avant ton module.")
            else:
                info.configure(text="Aucun message de canal reçu par ce répéteur pour l'instant.")
        ttk.Checkbutton(bot, text="Afficher aussi les messages où il n'est pas le 1er saut", variable=allv,
                        command=fill).pack(side="left")
        info.pack(side="left", padx=10)
        ttk.Button(bot, text="Fermer", command=w.destroy).pack(side="right")
        fill()


def pc_position(timeout=15):
    """Position du PC via le service de localisation de Windows (PowerShell, GeoCoordinateWatcher).
    Renvoie (lat, lon) ou lève RuntimeError avec un message clair."""
    if IS_LINUX:
        return pc_position_linux(timeout)
    if not IS_WIN:
        raise RuntimeError("position du PC non disponible sur ce système : tape-la dans le champ")
    import subprocess
    ps = ("Add-Type -AssemblyName System.Device; "
          "$w = New-Object System.Device.Location.GeoCoordinateWatcher('High'); $w.Start(); $t = 0; "
          f"while (($w.Status -ne 'Ready') -and ($w.Permission -ne 'Denied') -and ($t -lt {timeout * 10})) "
          "{ Start-Sleep -Milliseconds 100; $t++ }; "
          "if ($w.Permission -eq 'Denied') { 'DENIED' } else { $c = $w.Position.Location; "
          "if ($c.IsUnknown) { 'NONE' } else { $ic = [cultureinfo]::InvariantCulture; "
          "$c.Latitude.ToString($ic) + ',' + $c.Longitude.ToString($ic) } }; $w.Stop()")
    try:
        r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                           capture_output=True, text=True, timeout=timeout + 15,
                           creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except Exception as e:
        raise RuntimeError(f"localisation Windows indisponible ({e})")
    out = (r.stdout or "").strip().splitlines()
    out = out[-1].strip() if out else ""
    if out == "DENIED":
        raise RuntimeError("localisation refusée : active-la dans Paramètres Windows > Confidentialité > "
                           "Localisation (y compris pour les applications de bureau)")
    m = re.match(r"^(-?\d+(?:\.\d+)?),(-?\d+(?:\.\d+)?)$", out)
    if not m:
        raise RuntimeError("position du PC inconnue (service de localisation Windows désactivé ou sans fix)")
    return float(m.group(1)), float(m.group(2))


def pc_position_linux(timeout=15):
    """Linux : position par GeoClue (programme « where-am-i » des démos GeoClue), si présent."""
    import glob
    import subprocess
    tools = [t for t in ["where-am-i"] + glob.glob("/usr/lib*/geoclue-2.0/demos/where-am-i")
             + glob.glob("/usr/libexec/geoclue-2.0/demos/where-am-i") if shutil.which(t) or os.path.exists(t)]
    if not tools:
        raise RuntimeError("position du PC indisponible : GeoClue n'est pas installé "
                           "(paquet geoclue-2-demo), tape la position dans le champ")
    try:
        r = subprocess.run([tools[0], "-t", str(timeout)], capture_output=True, text=True, timeout=timeout + 10)
    except Exception as e:
        raise RuntimeError(f"localisation GeoClue impossible ({e})")
    lat = re.search(r"Latitude:\s*(-?\d+(?:[.,]\d+)?)", r.stdout or "")
    lon = re.search(r"Longitude:\s*(-?\d+(?:[.,]\d+)?)", r.stdout or "")
    if not (lat and lon):
        raise RuntimeError("position du PC inconnue (GeoClue sans réponse ou localisation désactivée)")
    return float(lat.group(1).replace(",", ".")), float(lon.group(1).replace(",", "."))


def parse_latlon(text):
    """« 50.838141, 4.349876 » (ou avec ; / espace) -> (lat, lon) ou None."""
    m = re.match(r"^\s*(-?\d+(?:[.,]\d+)?)\s*[,; ]\s*(-?\d+(?:[.,]\d+)?)\s*$", text or "")
    if not m:
        nums = re.findall(r"-?\d+\.\d+", text or "")
        if len(nums) != 2:
            return None
        lat, lon = float(nums[0]), float(nums[1])
    else:
        lat, lon = float(m.group(1).replace(",", ".")), float(m.group(2).replace(",", "."))
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return lat, lon


def open_repeater_admin(app, key, name, typ=2):
    """Ouvre (ou réactive) la fenêtre d'administration d'un répéteur."""
    w = app.__dict__.setdefault("detail_wins", {}).get(("admin", key))
    try:
        if w and w.win.winfo_exists():
            w.win.deiconify()
            w.win.lift()
            w.win.focus_force()
            return
    except Exception:
        pass
    app.__dict__.setdefault("detail_wins", {})[("admin", key)] = RepeaterAdminWindow(app, key, name, typ)


ACL_ROLES = ["Invité", "Lecture seule", "Lecture-écriture", "Administrateur"]


class AclWindow:
    """Clés autorisées sur un répéteur / room server (liste d'accès) : voir, changer le droit, ajouter, retirer."""
    wins = {}

    @classmethod
    def open(cls, adm):
        w = cls.wins.get(adm.key)
        try:
            if w and w.win.winfo_exists():
                w.win.deiconify()
                w.win.lift()
                return
        except tk.TclError:
            pass
        cls.wins[adm.key] = cls(adm)

    def __init__(self, adm):
        self.adm, self.app = adm, adm.app
        self.rows = []
        w = self.win = tk.Toplevel(adm.win)
        w.title(f"TiltoCore — accès à {adm.name}")
        w.geometry("780x460")
        f = ttk.Frame(w, padding=8)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=740, justify="left", foreground="#555", text=(
            "Compagnons autorisés sur ce répéteur (clé publique, droit). Un compagnon qui s'est connecté avec le "
            "mot de passe admin y est ajouté automatiquement. Droits : Invité, Lecture seule, Lecture-écriture "
            "(room server : peut poster), Administrateur (configuration à distance).")).pack(anchor="w")
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True, pady=6)
        cols = ("cle", "nom", "droit")
        self.t = ttk.Treeview(tf, columns=cols, show="headings", height=12, selectmode="browse")
        for c, txt, wd in (("cle", "Clé (début)", 130), ("nom", "Nom", 360), ("droit", "Droit", 180)):
            self.t.heading(c, text=txt)
            self.t.column(c, width=wd, anchor="w")
        sb = ttk.Scrollbar(tf, command=self.t.yview)
        self.t.configure(yscrollcommand=sb.set)
        self.t.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.t.bind("<Double-1>", lambda e: self.change())
        bf = ttk.Frame(f)
        bf.pack(fill="x")
        ttk.Button(bf, text="Actualiser", command=self.refresh).pack(side="left")
        ttk.Button(bf, text="Ajouter…", command=self.add).pack(side="left", padx=4)
        ttk.Button(bf, text="Changer le droit…", command=self.change).pack(side="left")
        ttk.Button(bf, text="Retirer", command=self.remove).pack(side="left", padx=4)
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="right")
        self.info = ttk.Label(f, text="", foreground="#555")
        self.info.pack(anchor="w", pady=(6, 0))
        self.refresh()

    # ---------------------------------------------------------------- outils
    def ui(self, fn):
        self.app.ui_queue.put(("call", {"fn": fn}))

    def mine(self):
        w = self.app.worker
        return (((w.mc.self_info or {}).get("public_key", "") if w.mc else "") or MODULE_INFO.get("cle", "")).lower()

    def name_of(self, prefix):
        prefix = prefix.lower()
        if self.mine().startswith(prefix):
            return "★ ce compagnon (moi)"
        hits = [n.get("nom") or "?" for k, n in self.app.worker.nb.nodes.items()
                if (n.get("cle") or k).lower().startswith(prefix)]
        return " / ".join(sorted(set(hits))[:3]) if hits else "(inconnu)"

    def full_key(self, prefix):
        """Clé complète si on la connaît (plus sûr pour setperm), sinon le début reçu du répéteur."""
        prefix = prefix.lower()
        if self.mine().startswith(prefix):
            return self.mine()
        hits = {(n.get("cle") or "").lower() for n in self.app.worker.nb.nodes.values()
                if len(n.get("cle") or "") == 64 and n["cle"].lower().startswith(prefix)}
        return hits.pop() if len(hits) == 1 else prefix

    @staticmethod
    def role(perm):
        r = ACL_ROLES[perm & 3]
        return r + (f"  (code {perm})" if perm > 3 else "")

    # ---------------------------------------------------------------- lecture
    def refresh(self):
        self.info.configure(text="Lecture de la liste par la radio…", foreground="#555")
        w = self.app.worker
        fut = w.submit(w.admin_acl(self.adm.key, self.adm.name, self.adm.typ))

        def done(f):
            try:
                res, err = f.result(), None
            except Exception as e:
                res, err = None, str(e)
            self.ui(lambda: self.show(res, err))
        fut.add_done_callback(done)

    def show(self, res, err):
        try:
            self.t.delete(*self.t.get_children())
        except tk.TclError:
            return
        if res is None:
            self.info.configure(text="Pas de réponse : " + (err or "répéteur hors de portée, ou pas connecté en "
                                                            "administrateur") + ". Réessaie avec « Actualiser ».",
                                foreground="#c00000")
            return
        self.rows = res
        for i, e in enumerate(res):
            self.t.insert("", "end", iid=str(i), values=(e["key"], self.name_of(e["key"]), self.role(e["perm"])))
        self.info.configure(text=f"{len(res)} clé(s) — double-clic pour changer le droit.", foreground="#1a7f37")

    def selected(self):
        sel = self.t.selection()
        if not sel:
            messagebox.showinfo("TiltoCore", "Choisis d'abord une ligne.", parent=self.win)
            return None
        return self.rows[int(sel[0])]

    # ---------------------------------------------------------------- écriture
    def send(self, cmd, what):
        self.info.configure(text=f"{what}…", foreground="#555")
        self.adm.write(f"> {cmd}\n", "cmd")
        w = self.app.worker
        fut = w.submit(w.admin_cmd(self.adm.key, cmd, self.adm.name, self.adm.typ))

        def done(f):
            try:
                res = f.result() or ""
            except Exception as e:
                res = f"Erreur : {e}"
            ok = res.strip().lstrip("> ").upper().startswith("OK")

            def show():
                self.adm.write(res + "\n", None if ok else "err")
                if ok:
                    self.info.configure(text=f"{what} : OK", foreground="#1a7f37")
                    self.win.after(800, self.refresh)
                else:
                    self.info.configure(text=f"{what} : {res[:120]}", foreground="#c00000")
            self.ui(show)
        fut.add_done_callback(done)

    def ask_role(self, title, cur=3):
        d = tk.Toplevel(self.win)
        d.title(title)
        d.transient(self.win)
        d.grab_set()
        v = tk.IntVar(value=cur)
        fr = ttk.Frame(d, padding=10)
        fr.pack()
        ttk.Label(fr, text=title).pack(anchor="w", pady=(0, 6))
        for i, r in enumerate(ACL_ROLES):
            ttk.Radiobutton(fr, text=f"{r} ({i})", variable=v, value=i).pack(anchor="w")
        out = []
        b = ttk.Frame(fr)
        b.pack(pady=(8, 0))
        ttk.Button(b, text="OK", command=lambda: (out.append(v.get()), d.destroy())).pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=4)
        d.wait_window()
        return out[0] if out else None

    def change(self):
        e = self.selected()
        if not e:
            return
        r = self.ask_role(f"Droit de {self.name_of(e['key'])} ({e['key']})", e["perm"] & 3)
        if r is None or r == (e["perm"] & 3):
            return
        if self.mine().startswith(e["key"].lower()) and r < 3 and not messagebox.askyesno(
                "TiltoCore", "C'est TON compagnon : sans le droit administrateur, tu ne pourras plus configurer "
                "ce répéteur sans le mot de passe admin. Continuer ?", parent=self.win, icon="warning"):
            return
        self.send(f"setperm {self.full_key(e['key'])} {r}", f"Droit → {ACL_ROLES[r]}")

    def remove(self):
        e = self.selected()
        if not e:
            return
        me = self.mine().startswith(e["key"].lower())
        if not messagebox.askyesno("TiltoCore", f"Retirer {self.name_of(e['key'])} ({e['key']}) de la liste "
                                   "d'accès ?" + ("\n\nC'est TON compagnon : il faudra de nouveau le mot de passe "
                                                 "admin pour configurer ce répéteur." if me else ""),
                                   parent=self.win, icon="warning" if me else "question"):
            return
        self.send(f"setperm {self.full_key(e['key'])}", "Retrait")

    def add(self):
        """Ajoute un compagnon : choisi parmi les nœuds connus (clé complète) ou clé collée."""
        known = sorted(((n.get("nom") or "?", (n.get("cle") or "").lower()) for n in self.app.worker.nb.nodes.values()
                        if n.get("type") in (1, None) and len(n.get("cle") or "") == 64), key=lambda x: x[0].lower())
        d = tk.Toplevel(self.win)
        d.title("Ajouter un accès")
        d.transient(self.win)
        d.grab_set()
        fr = ttk.Frame(d, padding=10)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, text="Compagnon connu (tape pour filtrer) :").grid(row=0, column=0, sticky="w")
        labels = [f"{nm}  —  {k[:12]}" for nm, k in known]
        cb = ttk.Combobox(fr, values=labels, width=60)
        cb.grid(row=1, column=0, columnspan=2, sticky="we", pady=(2, 8))
        ttk.Label(fr, text="ou clé publique complète (64 caractères hexadécimaux) :").grid(row=2, column=0, sticky="w")
        ke = ttk.Entry(fr, width=70, font=(MONO_FONT, 9))
        ke.grid(row=3, column=0, columnspan=2, sticky="we", pady=(2, 8))
        ttk.Label(fr, text="Droit :").grid(row=4, column=0, sticky="w")
        rv = tk.StringVar(value=ACL_ROLES[3])
        ttk.Combobox(fr, values=ACL_ROLES, textvariable=rv, state="readonly", width=22).grid(row=5, column=0,
                                                                                              sticky="w")
        msg = ttk.Label(fr, text="", foreground="#c00000")
        msg.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))

        def filt(_e=None):
            q = cb.get().lower()
            cb.configure(values=[x for x in labels if q in x.lower()] if q else labels)

        def pick(_e=None):
            i = labels.index(cb.get()) if cb.get() in labels else -1
            if i >= 0:
                ke.delete(0, "end")
                ke.insert(0, known[i][1])
        cb.bind("<KeyRelease>", filt)
        cb.bind("<<ComboboxSelected>>", pick)

        def ok():
            k = re.sub(r"[^0-9a-fA-F]", "", ke.get()).lower()
            if len(k) != 64:
                msg.configure(text=f"Clé invalide : il faut 64 caractères hexadécimaux (ici {len(k)}).")
                return
            r = ACL_ROLES.index(rv.get())
            d.destroy()
            nm = next((n for n, kk in known if kk == k), k[:12])
            self.send(f"setperm {k} {r}", f"Ajout de {nm} ({ACL_ROLES[r]})")
        b = ttk.Frame(fr)
        b.grid(row=7, column=0, columnspan=2, pady=(8, 0))
        ttk.Button(b, text="Ajouter", command=ok).pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=4)
        cb.focus_set()


class RepeaterAdminWindow:
    """Configuration à distance d'un répéteur : connexion admin, terminal CLI, raccourcis."""
    PASSWORDS = {}                 # mots de passe gardés en mémoire seulement (jamais écrits sur disque)

    def __init__(self, app, key, name, typ=2):
        self.app, self.key, self.name, self.typ = app, key, name, typ
        self.history, self.hpos = [], 0
        self.logged = False
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — configuration de {name}")
        w.geometry("960x720")
        w.protocol("WM_DELETE_WINDOW", self.close)
        top = ttk.Frame(w, padding=8)
        top.pack(fill="x")
        self.title_lbl = ttk.Label(top, text=f"{name}   ({key[:8]})", font=(UI_FONT, 10, "bold"))
        self.title_lbl.pack(side="left")
        lf = ttk.LabelFrame(w, text="Connexion", padding=6)
        lf.pack(fill="x", padx=8)
        self.pwf = ttk.Frame(lf)                    # caché une fois connecté en administrateur
        self.pwf.pack(side="left")
        ttk.Label(self.pwf, text="Mot de passe admin :").pack(side="left")
        self.pwd = ttk.Entry(self.pwf, show="•", width=24)
        self.pwd.pack(side="left", padx=4)
        self.pwd.insert(0, self.PASSWORDS.get(key, ""))
        self.pwd.bind("<Return>", lambda e: self.login())
        self.btn_login = ttk.Button(self.pwf, text="Passer en mode configuration", command=self.login)
        self.btn_login.pack(side="left", padx=4)
        self.state = ttk.Label(lf, text="non connecté", foreground="#a15c00")
        self.state.pack(side="left", padx=8)
        self.btn_logout = ttk.Button(lf, text="Déconnexion", command=self.logout)
        self.btn_acl = ttk.Button(lf, text="Accès (clés)…", command=lambda: AclWindow.open(self))
        self.pw_hint = ttk.Label(lf, text="(gardé en mémoire, jamais enregistré)", foreground="#888")
        self.pw_hint.pack(side="left")

        qf = ttk.LabelFrame(w, text="Actions", padding=6)
        qf.pack(fill="x", padx=8, pady=(6, 0))
        acts = [("Synchroniser l'heure (PC)", "@heure_pc", None),
                ("Lire l'heure", "clock", None),
                ("Version", "ver", None),
                ("Hash 2 octets", "set path.hash.mode 1",
                 "Forcer le hash des chemins sur 2 octets (path.hash.mode 1) ?\n\n"
                 "Il doit correspondre à celui utilisé par le réseau. Firmware 1.14 ou plus récent."),
                ("Lire le hash", "get path.hash.mode", None),
                ("Modèle de région…", None, None),
                ("Lire les régions", "region", None),
                ("Annonce flood", "advert", None),
                ("Redémarrer", "reboot", "Redémarrer le répéteur ?"),
                ("Firmware…", None, "fw")]
        for i, (lbl, cmd, conf) in enumerate(acts):
            if cmd is None and conf == "fw":
                b = ttk.Button(qf, text=lbl, command=lambda: FirmwareWindow.open(
                    self.app, {}, role="room_server" if self.typ == 3 else "repeater",
                    repeater={"key": self.key, "name": self.name, "typ": self.typ}))
            elif cmd is None:
                b = ttk.Button(qf, text=lbl, command=self.region_model)
            else:
                b = ttk.Button(qf, text=lbl, command=lambda c=cmd, q=conf: self.run(c, q))
            b.grid(row=i // 5, column=i % 5, padx=2, pady=2, sticky="we")
        for c in range(5):
            qf.columnconfigure(c, weight=1)
        lp = ttk.Frame(qf)
        lp.grid(row=2, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(lp, text="Détection de boucle :").pack(side="left")
        self.loop = tk.StringVar(value=self.app.cfg.get("loop_detect") or "moderate")
        self.loop_menu = tk.OptionMenu(lp, self.loop, "off", "minimal", "moderate", "strict",
                                       command=lambda v: self.mark(self.loop_menu, True))
        self.loop_menu.configure(width=9, relief="solid", bd=1, highlightthickness=0, anchor="w")
        self.loop_menu.pack(side="left", padx=4)
        ttk.Button(lp, text="Appliquer", command=self.set_loop).pack(side="left")
        ttk.Button(lp, text="Lire", command=lambda: self.run("get loop.detect")).pack(side="left", padx=4)
        ttk.Label(lp, foreground="#888", text="(firmware 1.14+ ; jette les floods où son ID "
                                              "revient trop dans le chemin)").pack(side="left", padx=4)
        gp = ttk.Frame(qf)
        gp.grid(row=3, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(gp, text="Position GPS :").pack(side="left")
        self.gps = tk.Entry(gp, width=28, relief="solid", bd=1)
        self.gps.pack(side="left", padx=4)
        self.gps.bind("<Return>", lambda e: self.set_position())
        ttk.Button(gp, text="Forcer la position", command=self.set_position).pack(side="left")
        ttk.Button(gp, text="Lire", command=self.get_position).pack(side="left", padx=4)
        ttk.Label(gp, foreground="#888", text="(lat, lon — vide = position du PC)").pack(side="left", padx=4)
        npf = ttk.Frame(qf)
        npf.grid(row=4, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(npf, text="Nom :").pack(side="left")
        self.new_name = tk.Entry(npf, width=34, relief="solid", bd=1)
        self.new_name.pack(side="left", padx=4)
        self.new_name.insert(0, self.name)
        self.new_name.bind("<Return>", lambda e: self.rename())
        self.new_name.bind("<KeyRelease>", lambda e: self.show_lieu())
        self.btn_rename = ttk.Button(npf, text="Renommer", command=self.rename)
        self.btn_rename.pack(side="left")
        ttk.Button(npf, text="Lire", command=lambda: self.run("get name")).pack(side="left", padx=4)
        self.lieu_lbl = ttk.Label(npf, foreground="#888")
        self.lieu_lbl.pack(side="left", padx=4)
        self.pending_advert = False
        self.show_lieu()

        of = ttk.LabelFrame(w, text="Propriétaire (owner info)", padding=6)
        of.pack(fill="x", padx=8, pady=(6, 0))
        ttk.Label(of, text="Texte :").pack(side="left")
        self.owner = tk.Entry(of, width=50, relief="solid", bd=1)
        self.owner.pack(side="left", padx=4, fill="x", expand=True)
        self.owner.insert(0, self.app.cfg.get("owner_info") or "Tchiniss.net")
        self.owner.bind("<Return>", lambda e: self.set_owner())
        ttk.Button(of, text="Enregistrer sur le répéteur", command=self.set_owner).pack(side="left", padx=4)
        ttk.Button(of, text="Lire", command=lambda: self.run("get owner.info")).pack(side="left")
        ttk.Label(of, text="| = retour à la ligne", foreground="#888").pack(side="left", padx=6)

        tf = ttk.LabelFrame(w, text="Terminal (commandes CLI du répéteur)", padding=6)
        tf.pack(fill="both", expand=True, padx=8, pady=6)
        fr = ttk.Frame(tf)
        fr.pack(fill="both", expand=True)
        self.out = tk.Text(fr, bg="#0d1117", fg="#d0d7de", insertbackground="white", font=(MONO_FONT, 10),
                           wrap="word", state="disabled", height=12)
        sb = ttk.Scrollbar(fr, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        self.out.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.out.tag_configure("cmd", foreground="#7ee787")
        self.out.tag_configure("err", foreground="#ff7b72")
        self.out.tag_configure("info", foreground="#8b949e")
        self.out.bind("<Button-1>", lambda e: self.out.focus_set())
        cf = ttk.Frame(tf)
        cf.pack(fill="x", pady=(4, 0))
        ttk.Label(cf, text=">").pack(side="left")
        self.cmd = ttk.Entry(cf, font=(MONO_FONT, 10))
        self.cmd.pack(side="left", fill="x", expand=True, padx=4)
        self.cmd.bind("<Return>", lambda e: self.send())
        self.cmd.bind("<Up>", lambda e: self.hist(-1))
        self.cmd.bind("<Down>", lambda e: self.hist(1))
        ttk.Button(cf, text="Envoyer", command=self.send).pack(side="left")
        self.write("Configuration à distance. TiltoCore essaie d'abord sans mot de passe (le répéteur mémorise la "
                   "clé d'un compagnon déjà connecté en admin) ; sinon entre le mot de passe admin. Tape ensuite une commande "
                   "(ex. ver, clock, get name, set name …, neighbors, help). Les réponses passent par la radio : "
                   "compte quelques secondes.\n\n", "info")
        for wdg in (self.gps, self.owner, self.loop_menu):   # gris = pas encore lu ni modifié
            self.mark(wdg, False)
        for wdg in (self.gps, self.owner, self.new_name):
            wdg.bind("<Key>", lambda e, x=wdg: self.mark(x, True) if e.keysym not in ("Tab", "Return") else None)
            wdg.bind("<<Paste>>", lambda e, x=wdg: self.mark(x, True), add="+")
        self.admin = False
        self.admin_ui()
        if self.app.connected:
            self.login()                   # sans mot de passe : marche si le répéteur connaît déjà ce compagnon
        else:
            self.pwd.focus_set()

    def default_model(self):
        reg = str(self.app.cfg.get("region_attendue", "be") or "be").lstrip("#").lower()
        if reg == "be":                        # arbre belge : * > eu > be > be-wal / be-vlg
            return ["region put eu *", "region put be eu", "region put be-wal be", "region put be-vlg be",
                    "region allowf *", "region allowf eu", "region allowf be", "region allowf be-wal",
                    "region allowf be-vlg", "region default be", "region home be",
                    "set flood.max.unscoped 3", "region save"]
        return [f"region put {reg}", "region allowf *", f"region allowf {reg}", f"region default {reg}",
                f"region home {reg}", "set flood.max.unscoped 3", "region save"]

    def write(self, text, tag=None):
        try:
            self.out.configure(state="normal")
            self.out.insert("end", text, tag)
            self.out.configure(state="disabled")
            self.out.see("end")
        except tk.TclError:
            pass

    def ui(self, fn):
        self.app.ui_queue.put(("call", {"fn": fn}))

    def login(self):
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Module non connecté.", parent=self.win)
            return
        pwd = self.pwd.get()
        self.state.configure(text="connexion en cours…", foreground="#555")
        self.btn_login.configure(state="disabled")
        self.write("> connexion" + (" sans mot de passe (si ce compagnon est déjà connu du répéteur)"
                                    if not pwd else "") + "\n", "cmd")
        n = self.app.worker.nb.nodes.get(self.key, {})
        fut = self.app.worker.submit(self.app.worker.admin_login(self.key, self.name, pwd, self.typ,
                                                                 n.get("lat"), n.get("lon")))

        def done(f):
            try:
                ok, txt = f.result()
            except Exception as e:
                ok, txt = False, f"Erreur : {e}"
            self.ui(lambda: self.logged_in(ok, txt, pwd))
        fut.add_done_callback(done)

    def logged_in(self, ok, txt, pwd):
        try:
            self.btn_login.configure(state="normal")
            self.state.configure(text=txt, foreground="#1a7f37" if ok else "#c00000")
        except tk.TclError:
            return
        self.logged = ok
        self.admin = ok and "administrateur" in txt
        if self.admin:
            mine = self.app.cfg.setdefault("mes_repeteurs", {})
            if mine.get(self.key) != self.name:
                mine[self.key] = self.name
                save_config(self.app.cfg)
        if ok and not self.admin:
            self.state.configure(text="invité (lecture seule)",
                                 foreground="#a15c00")
        if not ok and not pwd and "refusée" in txt:
            txt = ("Ce compagnon n'est pas encore connu du répéteur en admin : entre le mot de passe admin "
                   "(une seule fois, le répéteur mémorise ensuite la clé du compagnon).")
            self.state.configure(text="mot de passe nécessaire", foreground="#a15c00")
        elif ok and not pwd and self.admin:
            txt += " (clé du compagnon reconnue, pas besoin de mot de passe)"
            self.state.configure(text="connecté en administrateur (clé reconnue)", foreground="#1a7f37")
        self.write(txt + "\n\n", None if ok else "info" if not pwd else "err")
        if ok and pwd:
            self.PASSWORDS[self.key] = pwd
        self.admin_ui()
        log.info("Administration %s : %s", self.name, txt)

    def run(self, cmd, confirm=None):
        if cmd == "@heure_pc":                 # heure du PC au moment du clic (UTC, secondes)
            cmd = f"time {int(time.time())}"
            self.write(f"(heure du PC : {datetime.datetime.now():%d/%m/%Y %H:%M:%S})\n", "info")
        if confirm and not messagebox.askyesno("TiltoCore", confirm + f"\n\n> {cmd}", parent=self.win):
            return
        self.cmd.delete(0, "end")
        self.cmd.insert(0, cmd)
        self.send()

    def send(self):
        line = self.cmd.get().strip()
        if not line:
            return
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Module non connecté.", parent=self.win)
            return
        if not self.history or self.history[-1] != line:
            self.history.append(line)
        self.hpos = len(self.history)
        self.cmd.delete(0, "end")
        self.write(f"> {line}\n", "cmd")
        if not self.logged:
            self.write("(pas encore connecté : le répéteur risque d'ignorer la commande)\n", "info")
        fut = self.app.worker.submit(self.app.worker.admin_cmd(self.key, line, self.name, self.typ))

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.ui(lambda: (self.write(res + "\n\n", "err" if res.startswith("Erreur") else None),
                             self.learn(line, res)))
        fut.add_done_callback(done)
        log.info("Administration %s : commande %s", self.name, line.split()[0] if line.split() else "")

    def hist(self, step):
        if not self.history:
            return "break"
        self.hpos = max(0, min(len(self.history), self.hpos + step))
        self.cmd.delete(0, "end")
        if self.hpos < len(self.history):
            self.cmd.insert(0, self.history[self.hpos])
        return "break"

    def get_position(self):
        self.run_sequence(["get lat", "get lon"], title="position")

    def set_position(self):
        """Envoie la position (set lat / set lon). Champ vide : position du PC (localisation Windows)."""
        txt = self.gps.get().strip()
        if txt:
            ll = parse_latlon(txt)
            if not ll:
                messagebox.showwarning("TiltoCore", "Position non comprise.\nFormat : 50.838141, 4.349876",
                                       parent=self.win)
                return
            self.send_position(ll)
            return
        self.write(f"> position du PC (localisation {'Windows' if IS_WIN else 'GeoClue'})…\n", "cmd")

        def work():
            try:
                ll, err = pc_position(), None
            except Exception as e:
                ll, err = None, str(e)
            self.ui(lambda: self.pc_pos_done(ll, err))
        threading.Thread(target=work, daemon=True).start()

    def pc_pos_done(self, ll, err):
        if not ll:
            self.write(f"Erreur : {err}\n\n", "err")
            return
        try:
            self.gps.delete(0, "end")
            self.gps.insert(0, f"{ll[0]:.6f}, {ll[1]:.6f}")
            self.mark(self.gps, True)
        except tk.TclError:
            return
        self.write(f"Position du PC : {ll[0]:.6f}, {ll[1]:.6f}\n", "info")
        self.send_position(ll)

    def send_position(self, ll):
        if not messagebox.askyesno("TiltoCore", f"Forcer la position du répéteur sur\n{ll[0]:.6f}, {ll[1]:.6f} ?",
                                   parent=self.win):
            return
        self.run_sequence([f"set lat {ll[0]:.6f}", f"set lon {ll[1]:.6f}"], title="position GPS")

    UNREAD_BG = "#e4e4e4"

    def mark(self, wdg, fresh):
        """Fond gris clair tant que la valeur n'est ni lue sur le répéteur ni modifiée ; blanc ensuite."""
        try:
            bg = "white" if fresh else self.UNREAD_BG
            wdg.configure(bg=bg)
            if isinstance(wdg, tk.Menubutton):
                wdg.configure(activebackground="#f0f0f0" if fresh else "#d8d8d8")
        except tk.TclError:
            pass

    def learn(self, cmd, res):
        """Réponse d'un get/set name, lat, lon : met à jour le nœud dans TiltoCore (voisins.json)."""
        if not res or res.startswith("Erreur"):
            return
        parts = cmd.strip().split(None, 2)
        if len(parts) < 2 or parts[0].lower() not in ("get", "set"):
            return
        what = parts[1].lower()
        if parts[0].lower() == "get" and what in ("owner.info", "loop.detect", "lat", "lon"):
            v = res.strip()
            if v.startswith(">"):
                v = v[1:].strip()
            if v and not v.upper().startswith(("ERR", "UNKNOWN")):
                try:
                    if what == "owner.info":          # retours à la ligne -> | (format de set owner.info)
                        self.owner.delete(0, "end")
                        self.owner.insert(0, "|".join(x.strip() for x in v.splitlines() if x.strip()))
                        self.mark(self.owner, True)
                    elif what == "loop.detect":
                        lv = v.split()[0].lower()
                        if lv in ("off", "minimal", "moderate", "strict"):
                            self.loop.set(lv)
                            self.mark(self.loop_menu, True)
                    else:
                        self._pos = getattr(self, "_pos", {})
                        self._pos[what] = v.replace(",", ".")
                        if "lat" in self._pos and "lon" in self._pos:
                            self.gps.delete(0, "end")
                            self.gps.insert(0, f"{self._pos['lat']}, {self._pos['lon']}")
                            self._pos = {}
                            self.mark(self.gps, True)
                except tk.TclError:
                    return
        if what not in ("name", "lat", "lon"):
            return
        val = res.strip()
        if parts[0].lower() == "set":
            if len(parts) < 3 or not val.upper().startswith("OK"):
                return
            val = parts[2].strip()
        else:
            if val.startswith(">"):
                val = val[1:].strip()
            if not val or val.upper().startswith(("ERR", "UNKNOWN")):
                return
        nb = self.app.worker.nb
        changed = None
        with nb.lock:
            n = nb.nodes.get(self.key)
            if n is None:
                return
            if what == "name":
                try:
                    st = self.new_name.cget("state")
                    self.new_name.configure(state="normal")
                    self.new_name.delete(0, "end")
                    self.new_name.insert(0, val)
                    self.new_name.configure(state=st)
                    self.mark(self.new_name, True)
                    self.show_lieu()
                except tk.TclError:
                    pass
                if parts[0].lower() == "set" and self.pending_advert:
                    self.pending_advert = False
                    self.win.after(500, lambda: self.run("advert"))
                    if self.app.cfg.get("carte_publier"):     # la carte suit le nouveau nom
                        self.write("Publication sur la carte MeshCore dans 1 minute (nouveau nom)…\n", "info")
                        self.win.after(60000, self.app.map_publish_now)
                if val != n.get("nom"):
                    old = n.get("nom")
                    nb._node(self.key, val)
                    changed = f"nom : {old} → {val}"
                    self.name = val
            else:
                try:
                    f = float(val.replace(",", "."))
                except ValueError:
                    return
                fld = what
                if f == 0 or abs(f) > (90 if fld == "lat" else 180):   # 0 = position non réglée
                    return
                if n.get(fld) is None or abs(float(n.get(fld) or 0) - f) > 1e-6:
                    n[fld] = f
                    changed = f"{'latitude' if fld == 'lat' else 'longitude'} : {f:.6f}"
        if not changed:
            return
        nb.save(force=True)
        log.info("Répéteur %s mis à jour depuis sa réponse : %s", self.key[:8], changed)
        self.write(f"(mis à jour dans TiltoCore — {changed})\n", "info")
        try:
            self.title_lbl.configure(text=f"{self.name}   ({self.key[:8]})")
            self.win.title(f"TiltoCore — configuration de {self.name}")
        except tk.TclError:
            pass
        w = getattr(self.app, "nb_win", None)
        try:
            if w and w.win.winfo_exists():
                w.refresh()
        except Exception:
            pass

    def set_loop(self):
        """Règle la détection de boucle (set loop.detect) ; le choix est mémorisé."""
        v = self.loop.get()
        if self.app.cfg.get("loop_detect") != v:
            self.app.cfg["loop_detect"] = v
            save_config(self.app.cfg)
        self.run("set loop.detect " + v)

    def logout(self):
        """Déconnexion (ex. pour passer d'invité à administrateur avec le mot de passe)."""
        self.app.worker.submit(self.app.worker.admin_logout(self.key, self.name, self.typ))
        self.logged = self.admin = False
        self.write("> déconnexion\n\n", "cmd")
        try:
            self.state.configure(text="déconnecté", foreground="#a15c00")
        except tk.TclError:
            return
        self.admin_ui()
        self.pwd.focus_set()

    def admin_ui(self):
        """Admin : mot de passe caché, bouton Déconnexion ; invité : mot de passe visible (pour passer
        admin) + Déconnexion ; non connecté : mot de passe seul. Renommer : admin seulement."""
        try:
            self.pwf.pack_forget()
            self.pw_hint.pack_forget()
            self.btn_logout.pack_forget()
            self.btn_acl.pack_forget()
            if self.admin:
                self.btn_acl.pack(side="right", padx=4)
            if not self.admin:
                self.pwf.pack(side="left", before=self.state)
            if self.logged:
                if self.admin:
                    self.btn_logout.pack(side="left", padx=4, after=self.state)
                else:
                    self.btn_logout.pack(side="left", padx=4, before=self.state)
            if not self.admin:
                self.pw_hint.pack(side="left")
        except (tk.TclError, AttributeError):
            pass
        try:
            st = "normal" if self.admin else "disabled"
            self.btn_rename.configure(state=st)
            self.new_name.configure(state="normal" if self.admin else "readonly")
        except (tk.TclError, AttributeError):
            pass

    def show_lieu(self):
        """Sous le nom tapé : localité d'après la norme PAYS-CODE-… (aide au choix du code)."""
        try:
            dn = lieu_du_nom(self.app, self.new_name.get())
            self.lieu_lbl.configure(text=(f"= {dn[1]} ({dn[0]})" if dn and dn[1] else
                                          f"code {dn[0]} inconnu" if dn else
                                          "norme : PAYS-CODE-NOM, ex. BE-HRS-EP.tchs.be"))
        except tk.TclError:
            pass

    def rename(self):
        """Renomme le répéteur (set name), puis envoie une annonce pour que le réseau connaisse le nom."""
        if not self.admin:
            return
        new = self.new_name.get().strip()
        if not new or new == self.name:
            return
        if len(new.encode("utf-8")) > 31:
            messagebox.showwarning("TiltoCore", "Nom trop long : 31 octets au maximum "
                                   f"(ici {len(new.encode('utf-8'))}).", parent=self.win)
            return
        if not messagebox.askyesno("TiltoCore", f"Renommer le répéteur\n\n{self.name}\n→ {new}\n\n"
                                   "Une annonce (advert) sera envoyée ensuite pour que le réseau connaisse "
                                   "le nouveau nom.", parent=self.win):
            return
        self.pending_advert = True
        self.run("set name " + new)

    def set_owner(self):
        """Écrit l'info propriétaire sur le répéteur (set owner.info, firmware 1.12+) ; texte mémorisé."""
        txt = self.owner.get().strip()
        if not txt:
            return
        if self.app.cfg.get("owner_info") != txt:
            self.app.cfg["owner_info"] = txt
            save_config(self.app.cfg)
        self.run("set owner.info " + txt)

    def region_model(self):
        """Applique le modèle de région (liste de commandes, modifiable et mémorisée dans config.json)."""
        model = self.app.cfg.get("modele_region") or self.default_model()
        d = tk.Toplevel(self.win)
        d.title("Modèle de région")
        d.transient(self.win)
        f = ttk.Frame(d, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=440, justify="left", text=(
            "Commandes envoyées au répéteur, une par ligne, dans l'ordre. Modifie-les si besoin : "
            "le modèle est mémorisé pour les prochains répéteurs.")).pack(anchor="w")
        t = tk.Text(f, width=56, height=9, font=(MONO_FONT, 10))
        t.pack(fill="both", expand=True, pady=6)
        t.insert("1.0", "\n".join(model))
        bf = ttk.Frame(f)
        bf.pack(anchor="e")

        def apply():
            cmds = [x.strip() for x in t.get("1.0", "end").splitlines() if x.strip()]
            if not cmds:
                return
            self.app.cfg["modele_region"] = cmds
            save_config(self.app.cfg)
            d.destroy()
            self.run_sequence(cmds)

        def reset():
            t.delete("1.0", "end")
            t.insert("1.0", "\n".join(self.default_model()))
        ttk.Button(bf, text="Modèle par défaut", command=reset).pack(side="left")
        ttk.Button(bf, text="Appliquer au répéteur", command=apply).pack(side="left", padx=6)
        ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="left")
        d.grab_set()

    def run_sequence(self, cmds, title="modèle de région"):
        """Envoie plusieurs commandes l'une après l'autre (attend chaque réponse)."""
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Module non connecté.", parent=self.win)
            return
        self.write(f"> {title} ({len(cmds)} commandes)\n", "cmd")
        w = self.app.worker

        async def seq():
            for c in cmds:
                res = await w.admin_cmd(self.key, c, self.name, self.typ)
                self.ui(lambda c=c, res=res: (self.write(f"  {c}  →  {res}\n",
                                                          "err" if res.startswith("Erreur") else None),
                                               self.learn(c, res)))
            self.ui(lambda: self.write("\n"))
        w.submit(seq())

    def close(self):
        self.app.detail_wins.pop(("admin", self.key), None)
        self.win.destroy()


def open_own_firmware(app):
    """Fenêtre firmware du compagnon actif, avec ses infos lues sur le module si possible."""
    win = getattr(app, "node_win", None)
    dev = getattr(win, "dev", None) if win else None
    FirmwareWindow.open(app, dict(dev or {}))      # sans infos : la fenêtre les lit elle-même (ligne d'état)


class NodeInfoWindow:
    """Infos sur un nœud du réseau + lien et QR code pour l'ajouter comme contact."""

    def lieu_row(self, left, r, app, name, n, nodes, direct):
        """Ligne « Localité » : d'après le nom (PAYS-CODE-…) et/ou la position GPS, sans service externe."""
        ref = reference_position(app, nodes, direct)[0]
        parts = []
        dn = lieu_du_nom(app, name)
        pg = lieu_proche(n.get("lat"), n.get("lon")) if n.get("lat") and n.get("lon") else None
        if dn and dn[1]:
            key, nm, la, lo, perso = dn
            cc = key[:2]
            txt = f"{nom_lieu(app, ref, cc, nm)} — d'après le nom ({key}" + (", corrigé" if perso else "") + ")"
            if pg and la is not None:
                try:
                    far = distance_km((float(n["lat"]), float(n["lon"])), (la, lo))
                except (TypeError, ValueError):
                    far = 0
                if far > 15:
                    txt += (f" ; ⚠ la position GPS est à {fmt_km(far)} de là" +
                            (" : code local ? clique sur « corriger »" if far > 30 and not perso else ""))
            parts.append(txt)
        elif dn:
            parts.append(f"code {dn[0]} inconnu dans la table des localités")
        if pg:
            cc, nm, d = pg
            same = dn and dn[1] and nm.lower() == dn[1].lower()
            if not same:
                parts.append(("près de " if d >= 1 else "") + nom_lieu(app, ref, cc, nm)
                             + (f" ({fmt_km(d)})" if d >= 1 else "") + " — d'après la position GPS")
            else:
                parts[-1] = parts[-1].replace(" — d'après le nom", " — d'après le nom et la position GPS")
        if not parts:
            return
        ttk.Label(left, text="Localité :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=1)
        lf = ttk.Frame(left)
        lf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
        ttk.Label(lf, text="\n".join(parts), justify="left").pack(side="left")
        if dn:
            fix = tk.Label(lf, text="corriger", fg="#0645ad", cursor="hand2", font=(UI_FONT, 8, "underline"))
            fix.pack(side="left", padx=(8, 0), anchor="n")
            fix.bind("<Button-1>", lambda e, k=dn[0]: self.fix_lieu(app, k, dn[1] or ""))

    def priv_ui(self, key):
        has = key.lower() in priv_keys_load()
        self.btn_priv.configure(text="Modifier la clé privée…" if has else "Ajouter la clé privée…")
        self.lbl_priv.configure(text="clé privée enregistrée (publication sur la carte)" if has else "")

    def edit_priv(self, app, key, name):
        """Clé privée de ce nœud (le mien) : vérifiée (elle doit donner cette clé publique), gardée dans
        cles_privees.json, sur ce PC uniquement."""
        key = key.lower()
        d = priv_keys_load()
        dlg = tk.Toplevel(self.win)
        dlg.title(f"Clé privée — {name}")
        dlg.transient(self.win)
        dlg.grab_set()
        fr = ttk.Frame(dlg, padding=10)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, wraplength=520, justify="left", text=(
            f"Clé privée de {name} (128 caractères hexadécimaux, tels qu'exportés par MeshCore). Elle sert à publier "
            "ce nœud sur la carte publique sans être à portée. Gardée seulement sur ce PC (cles_privees.json), jamais "
            "envoyée : seules les signatures le sont.")).pack(anchor="w")
        ent = ttk.Entry(fr, width=70, show="•", font=(MONO_FONT, 9))
        ent.pack(fill="x", pady=(8, 2))
        if key in d:
            ent.insert(0, d[key].get("prive", ""))
        sv = tk.BooleanVar(value=False)
        ttk.Checkbutton(fr, text="Afficher", variable=sv,
                        command=lambda: ent.configure(show="" if sv.get() else "•")).pack(anchor="w")
        msg = ttk.Label(fr, text="", foreground="#c00000", wraplength=520)
        msg.pack(anchor="w", pady=(4, 0))
        b = ttk.Frame(fr)
        b.pack(anchor="w", pady=(8, 0))

        def ok():
            v = re.sub(r"[^0-9a-fA-F]", "", ent.get()).lower()
            try:
                pub = ed_expand(v)[2].hex()
            except ValueError as e:
                msg.configure(text=str(e))
                return
            if pub != key:
                msg.configure(text=f"Cette clé privée correspond à la clé publique {pub[:12]}…, pas à celle de ce "
                                   f"nœud ({key[:12]}…).")
                return
            d2 = priv_keys_load()
            d2[key] = {"prive": v, "nom": name}
            priv_keys_save(d2)
            log.info("Clé privée enregistrée pour %s", name)
            dlg.destroy()
            self.priv_ui(key)

        def delete():
            if messagebox.askyesno("TiltoCore", f"Oublier la clé privée de {name} ?", parent=dlg):
                d2 = priv_keys_load()
                d2.pop(key, None)
                priv_keys_save(d2)
                dlg.destroy()
                self.priv_ui(key)
        ttk.Button(b, text="Enregistrer", command=ok).pack(side="left")
        if key in d:
            ttk.Button(b, text="Supprimer", command=delete).pack(side="left", padx=4)
        ttk.Button(b, text="Annuler", command=dlg.destroy).pack(side="left", padx=4)
        ent.focus_set()

    def fix_lieu(self, app, key, cur):
        v = simpledialog.askstring("TiltoCore", f"Localité pour le code {key} (vide = table officielle) :",
                                   initialvalue=cur, parent=self.win)
        if v is None:
            return
        d = app.cfg.setdefault("codes_lieux", {})
        if v.strip():
            d[key] = v.strip()
        else:
            d.pop(key, None)
        save_config(app.cfg)
        messagebox.showinfo("TiltoCore", f"{key} = {v.strip() or 'table officielle'}\n"
                            "(pris en compte à la prochaine ouverture d'une fiche)", parent=self.win)

    def __init__(self, app, node_id, direct_id=None, display_name=None):
        self.app = app
        nb = app.worker.nb
        nodes, direct, _, _ = nb.snapshot()
        n = nodes.get(node_id, {}) if node_id else {}
        if not n.get("cle"):                   # inconnu ici : connu par un autre module / la radio ? → relier
            nm = n.get("nom") or display_name
            pre = direct_id if direct_id and not direct_id.startswith("nom:") else None
            if not pre and node_id and not node_id.startswith("nom:"):
                pre = node_id
            try:
                k2 = (nb.link_name(nm) if nm and nm != pre else None) or (nb.link_prefix(pre) if pre else None)
            except Exception:
                log.exception("Jonction fiche")
                k2 = None
            if k2:
                nb.save(force=True)
                nodes, direct, _, _ = nb.snapshot()
                node_id, n = k2, nodes.get(k2, {})
        d = direct.get(direct_id) if direct_id else None
        if d is None and n.get("cle"):
            d = direct.get(n["cle"][:2 * nb.hb])
        key = n.get("cle", "")
        mine = ((app.worker.mc.self_info or {}).get("public_key", "") if app.worker.mc else "") or MODULE_INFO.get("cle", "")
        if not key and mine and node_id and node_id.lower() == mine.lower():
            key = mine
            display_name = display_name or MODULE_INFO.get("nom") or app.worker.my_name
        name = n.get("nom") or (d or {}).get("nom") or display_name or (direct_id or "?")
        typ = n.get("type")
        is_mine = bool(key and mine and key.lower() == mine.lower())
        if is_mine and typ is None:
            typ = 1                            # le compagnon actif lui-même
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — {name}")
        w.resizable(False, False)
        body = ttk.Frame(w, padding=10)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nw")
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="n", padx=(16, 0))

        def fmt(v, unit=""):
            return "—" if v is None or v == "" else (f"{v:g}{unit}" if isinstance(v, float) else f"{v}{unit}")
        sauts = []
        if n.get("sauts") is not None:
            sauts.append(f"dernier paquet : {n['sauts']}")
        if n.get("sauts_min") is not None:
            sauts.append(f"minimum : {n['sauts_min']}")
        if n.get("sauts_route") is not None:
            sauts.append(f"route du module : {n['sauts_route']}")
        rows = [("Nom", name)]
        if n.get("anciens_noms"):
            rows.append(("Anciens noms", ", ".join(n["anciens_noms"])))
        if n.get("noms_rapproches"):
            rows.append(("Vu aussi sous", ", ".join(n["noms_rapproches"]) + "  (rapproché d'après le nom)"))
        rows += [
            ("Type", NODE_TYPES.get(typ, "inconnu")),
            ("ID", key[:2 * nb.hb] if key else (direct_id or "—")),
            ("Clé publique", key or "inconnue (nœud vu seulement par ses messages)"),
            ("Sauts", ", ".join(sauts) or "—"),
            ("SNR (dernier saut)", fmt(n.get("snr", (d or {}).get("snr")), " dB")),
            ("RSSI (dernier saut)", fmt(n.get("rssi", (d or {}).get("rssi")), " dBm")),
        ]
        if d:
            moy = d["snr_total"] / d["snr_nb"] if d.get("snr_nb") else None
            src = ", ".join(x for x in ("radio" if d.get("paquets") else "",
                                        "contact (route directe)" if d.get("route_directe") else "") if x)
            rows.append(("Voisin direct", f"oui — {d.get('paquets', 0)} paquet(s), SNR moyen "
                                          f"{fmt(round(moy, 1) if moy is not None else None, ' dB')} ({src})"))
        else:
            rows.append(("Voisin direct", "non observé"))
        rows += [
            ("Première réception", n.get("premiere") or (d or {}).get("premiere") or "—"),
            ("Dernière réception", n.get("derniere") or (d or {}).get("derniere") or "—"),
            ("Dernière annonce", n.get("derniere_annonce") or "—"),
            ("Paquets reçus", fmt(n.get("paquets"))),
            ("Sources", ", ".join(n.get("sources", [])) or "—"),
        ]
        for i, (k, v) in enumerate(rows):
            ttk.Label(left, text=k + " :", foreground="#555").grid(row=i, column=0, sticky="nw", pady=1)
            if k == "Clé publique" and key:
                e = ttk.Entry(left, width=66)
                e.insert(0, key)
                e.configure(state="readonly")
                e.grid(row=i, column=1, sticky="w", padx=6, pady=1)
            else:
                SelLabel(left, text=v, wraplength=460).grid(row=i, column=1, sticky="nw", padx=6, pady=1)
        r = len(rows)
        # ---- note libre (commentaire, adresse, contact…)
        ident = direct_id or (node_id if node_id and not node_id.startswith("nom:") else None) or name
        self.note_key = ("cle:" + key.lower()) if key else ("id:" + ident.lower())
        self.note_name = name
        nt = load_notes().get(self.note_key) or load_notes().get("id:nom:" + name.lower()) or {}
        self.note_old_keys = []
        if key:                                # note prise avant que la clé soit connue (par ID ou par nom)
            allnotes = load_notes()
            for k2 in ["id:" + key[:2 * nb.hb], "id:" + name.lower(), "id:nom:" + name.lower()] + \
                      ["id:" + o.lower() for o in n.get("anciens_noms", [])]:
                if k2 in allnotes:
                    self.note_old_keys.append(k2)
                    if not nt:
                        nt = allnotes[k2]
                    elif allnotes[k2].get("note") and allnotes[k2]["note"] not in nt.get("note", ""):
                        nt = dict(nt, note=nt.get("note", "") + "\n" + allnotes[k2]["note"])
        self.note_saved = nt.get("note", "")
        ttk.Label(left, text="Note :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=(6, 1))
        nf = ttk.Frame(left)
        nf.grid(row=r, column=1, sticky="we", padx=6, pady=(6, 1))
        self.note = tk.Text(nf, width=66, height=4, wrap="word", font=(UI_FONT, 9), undo=True)
        self.note.pack(fill="x")
        self.note.insert("1.0", self.note_saved)
        nb_bar = ttk.Frame(nf)
        nb_bar.pack(fill="x", pady=(2, 0))
        ttk.Button(nb_bar, text="Enregistrer la note", command=self.save_note).pack(side="left")
        self.note_msg = ttk.Label(nb_bar, foreground="#888",
                                  text=f"modifiée le {nt['modifiee'][:16]}" if nt.get("modifiee") else
                                  "commentaire, adresse, contact… (gardée dans notes.json)")
        self.note_msg.pack(side="left", padx=6)
        w.protocol("WM_DELETE_WINDOW", self.close)
        r += 1
        if n.get("lat") and n.get("lon"):
            ttk.Label(left, text="Position :", foreground="#555").grid(row=r, column=0, sticky="w", pady=1)
            pos = f"{n['lat']:.5f}, {n['lon']:.5f}"
            pf = ttk.Frame(left)
            pf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
            lk = tk.Label(pf, text=pos + "  (voir la carte)", fg="#0645ad", cursor="hand2",
                          font=(UI_FONT, 9, "underline"))
            lk.pack(side="left")
            url = (f"https://www.openstreetmap.org/?mlat={n['lat']}&mlon={n['lon']}#map=14/{n['lat']}/{n['lon']}"
                   if app.cfg.get("carte") == "osm" else f"https://www.google.com/maps?q={n['lat']},{n['lon']}")
            lk.bind("<Button-1>", lambda e, u=url: app.open_url(u))
            ref, ref_lbl = reference_position(app, nodes, direct)
            if ref:
                try:
                    dist = distance_km(ref, (float(n["lat"]), float(n["lon"])))
                    ttk.Label(pf, text=f"—  {fmt_km(dist)} à vol d'oiseau de {ref_lbl}",
                              foreground="#555").pack(side="left", padx=(8, 0))
                except (TypeError, ValueError):
                    pass
            r += 1

        self.lieu_row(left, r, app, name, n, nodes, direct)
        r += 1

        ttk.Label(left, text="Lien contact :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=(8, 1))
        lf = ttk.Frame(left)
        lf.grid(row=r, column=1, sticky="we", padx=6, pady=(8, 1))
        self.url = contact_url(name, key, typ) if key else ""
        ent = ttk.Entry(lf, width=66)
        ent.insert(0, self.url or "indisponible : clé publique inconnue")
        ent.configure(state="readonly")
        ent.pack(fill="x")
        bf = ttk.Frame(lf)
        bf.pack(anchor="w", pady=4)
        b1 = ttk.Button(bf, text="Copier le lien", command=self.copy)
        b1.pack(side="left")
        b2 = ttk.Button(bf, text="Enregistrer le QR (PNG)…", command=lambda: self.save_png(name))
        b2.pack(side="left", padx=4)
        self.copied = ttk.Label(bf, text="", foreground="#1a7f37")
        self.copied.pack(side="left", padx=4)
        rid = key or (direct_id if direct_id and not direct_id.startswith("nom:") else "")
        if rid and typ not in (1, 4):          # répéteur, room server ou type inconnu (vu seulement en relais)
            rbf = ttk.Frame(left)
            rbf.grid(row=r + 1, column=1, sticky="w", padx=6, pady=(4, 1))
            ttk.Button(rbf, text="Émetteurs partis par ce répéteur (trouver le propriétaire)…",
                       command=lambda: open_repeater_senders(app, rid, name)).pack(side="left")
            if key and typ in (2, 3):
                ttk.Button(rbf, text="Configuration (admin)…",
                           command=lambda: open_repeater_admin(app, key, name, typ)).pack(side="left", padx=(6, 0))
                ttk.Button(rbf, text="Firmware…", command=lambda: FirmwareWindow.open(
                    app, {}, role="room_server" if typ == 3 else "repeater",
                    repeater={"key": key, "name": name, "typ": typ})).pack(side="left", padx=(6, 0))
            if key and typ == 3:
                ttk.Button(rbf, text="Message privé…",
                           command=lambda: app.open_private(key, name)).pack(side="left", padx=(6, 0))
        elif typ == 1 or (typ is None and not key and name and name != "?"):
            # compagnon (ou émetteur connu par son nom) : par quel relais il arrive
            cbf = ttk.Frame(left)
            cbf.grid(row=r + 1, column=1, sticky="w", padx=6, pady=(4, 1))
            ttk.Button(cbf, text="Relais d'où il émet le plus souvent…",
                       command=lambda: open_sender_relays(app, name)).pack(side="left")
            if is_mine:
                ttk.Button(cbf, text="Firmware…", command=lambda: open_own_firmware(app)).pack(side="left", padx=(6, 0))
            elif key:
                ttk.Button(cbf, text="Message privé…",
                           command=lambda: app.open_private(key, name)).pack(side="left", padx=(6, 0))
        if key and len(key) == 64:             # clé privée de MES nœuds (publication sur la carte)
            pk = ttk.Frame(left)
            pk.grid(row=r + 3, column=1, sticky="w", padx=6, pady=(4, 1))
            self.btn_priv = ttk.Button(pk, command=lambda: self.edit_priv(app, key, name))
            self.btn_priv.pack(side="left")
            self.lbl_priv = ttk.Label(pk, foreground="#777")
            self.lbl_priv.pack(side="left", padx=6)
            self.priv_ui(key)
        if not key:                            # nœud sans clé : chercher dans les autres modules / la radio
            pre = direct_id if direct_id and not direct_id.startswith("nom:") else None
            found = foreign_lookup(name if name not in ("?", direct_id) else None, pre)[:5]
            xf = ttk.LabelFrame(left, text="Trouvé ailleurs (autres modules, journaux radio)", padding=6)
            xf.grid(row=r + 2, column=0, columnspan=2, sticky="we", pady=(8, 0))
            if len([it for it in found if it["cle"]]) > 1:
                ttk.Label(xf, foreground="#a15c00", text="Plusieurs nœuds correspondent : choisis le bon.").pack(anchor="w")
            if not found:
                ttk.Label(xf, foreground="#777", text="Rien trouvé : aucun autre module ni journal radio ne "
                                                      "connaît ce nœud.").pack(anchor="w")
            for it in found:
                line = ttk.Frame(xf)
                line.pack(fill="x", pady=1)
                pos = f", position {it['lat']:.5f},{it['lon']:.5f}" if it.get("lat") and it.get("lon") else ""
                SelLabel(line, wraplength=520, text=(
                    f"{it['nom'] or '(sans nom)'} — {NODE_TYPES.get(it['type'], 'type inconnu')}{pos}\n"
                    f"clé {it['cle'][:16]}… — module {it['module']} ({it['source']}), vu le {it['derniere'][:16]}")
                         ).pack(side="left")
                if it["cle"]:
                    ttk.Button(line, text="Reprendre dans ce module",
                               command=lambda it=it: self.import_foreign(it)).pack(side="right", padx=4)
        if not self.url:
            b1.configure(state="disabled")
            b2.configure(state="disabled")

        self.qr_label = ttk.Label(right)
        self.qr_label.pack()
        if not self.url:
            self.qr_label.configure(text="(pas de QR code :\nclé publique inconnue)")
        elif qrcode is None:
            self.qr_label.configure(text=f"QR code indisponible :\nrelance {INSTALLER}\n(librairie qrcode)")
        else:
            self.qr_img = ImageTk.PhotoImage(qr_pil(self.url, box_size=4))
            self.qr_label.configure(image=self.qr_img)
            ttk.Label(right, text="à scanner avec l'appli MeshCore\npour l'ajouter comme contact",
                      foreground="#888", justify="center").pack()
        ttk.Button(body, text="Fermer", command=self.close).grid(row=1, column=1, sticky="e", pady=(8, 0))

    def import_foreign(self, it):
        """Ajoute au module actuel le nœud trouvé ailleurs (clé, nom, type, position)."""
        nb = self.app.worker.nb
        nb.import_foreign(it)
        nb.save(force=True)
        self.close()
        NodeInfoWindow(self.app, it["cle"])

    def save_note(self):
        txt = self.note.get("1.0", "end").strip()
        try:
            save_note(self.note_key, self.note_name, txt, self.note_old_keys)
            self.note_old_keys = []
        except Exception as e:
            messagebox.showerror("TiltoCore", f"Note non enregistrée : {e}", parent=self.win)
            return False
        self.note_saved = txt
        self.note_msg.configure(text="note enregistrée ✓" if txt else "note effacée", foreground="#1a7f37")
        return True

    def close(self):
        """Fermer enregistre la note si elle a été modifiée."""
        if self.note.get("1.0", "end").strip() != self.note_saved.strip() or self.note_old_keys:
            if not self.save_note():
                return
        self.win.destroy()

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.url)
        self.copied.configure(text="copié ✓")
        self.win.after(2000, lambda: self.copied.configure(text=""))

    def save_png(self, name):
        if qrcode is None or not self.url:
            return
        from tkinter import filedialog
        fn = filedialog.asksaveasfilename(parent=self.win, defaultextension=".png",
                                          initialfile=f"contact_{safe_filename(name)}.png",
                                          filetypes=[("Image PNG", "*.png")])
        if fn:
            qr_pil(self.url, box_size=10, border=4).save(fn)


class NeighboursWindow:
    """Fenêtre « Voisins » : voisins directs et nœuds entendus."""

    D_COLS = (("nom", "Nom", 200), ("type", "Type", 80), ("id", "ID", 60), ("snr", "SNR dB", 65),
              ("snr_moy", "SNR moy.", 65), ("rssi", "RSSI dBm", 70), ("paquets", "Paquets", 60),
              ("derniere", "Dernière réception", 135), ("age", "", 80), ("source", "Source", 170))
    N_COLS = (("nom", "Nom", 200), ("id", "ID", 55), ("type", "Type", 80), ("sauts", "Sauts", 50), ("sauts_min", "Min", 40),
              ("snr", "SNR dB", 65), ("rssi", "RSSI dBm", 70), ("derniere", "Dernière réception", 135),
              ("age", "", 90), ("position", "Position", 140), ("sources", "Source", 150))

    def __init__(self, app):
        self.app = app
        self.nb = app.worker.nb
        self.sort = {"d": ("derniere", True), "n": ("derniere", True)}
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Voisins")
        w.geometry("1080x680")
        w.protocol("WM_DELETE_WINDOW", self.close)

        top = ttk.Frame(w, padding=(6, 6, 6, 0))
        top.pack(fill="x")
        self.info = tk.StringVar()
        ttk.Label(top, textvariable=self.info, foreground="#555").pack(side="left")
        ttk.Button(top, text="Fermer", command=self.close).pack(side="right")
        ttk.Button(top, text="Effacer la liste", command=self.clear).pack(side="right", padx=4)
        ttk.Button(top, text="Lire les contacts du module", command=self.read_contacts).pack(side="right")

        f1 = ttk.LabelFrame(w, text="Voisins directs (0 saut) — entendus sans relais — double-clic = fiche du nœud", padding=4)
        f1.pack(fill="both", expand=True, padx=6, pady=(6, 3))
        self.t1 = self._tree(f1, self.D_COLS, "d", 7)
        f2 = ttk.LabelFrame(w, text="Nœuds entendus — double-clic = fiche du nœud, clic droit = autres actions (carte…)", padding=4)
        f2.pack(fill="both", expand=True, padx=6, pady=(3, 3))
        ff = ttk.Frame(f2)
        ff.pack(fill="x", pady=(0, 4))
        ttk.Label(ff, text="Filtrer :").pack(side="left")
        self.filt = tk.StringVar()
        fe = ttk.Entry(ff, textvariable=self.filt, width=30)
        fe.pack(side="left", padx=4)
        fe.bind("<KeyRelease>", lambda e: self.refresh())
        ttk.Button(ff, text="Effacer", command=lambda: (self.filt.set(""), self.refresh())).pack(side="left")
        self.filt_info = ttk.Label(ff, foreground="#777",
                                   text="un morceau du nom, de l'ID, du type ou des sources (ex. tchs)")
        self.filt_info.pack(side="left", padx=8)
        ttk.Button(ff, text="Annonce flood (tout le réseau)",
                   command=lambda: self.advert(True)).pack(side="right")
        ttk.Button(ff, text="Annonce 0 saut", command=lambda: self.advert(False)).pack(side="right", padx=4)
        self.t2 = self._tree(f2, self.N_COLS, "n", 12)
        self.t1.bind("<Double-1>", lambda e: self.open_info(self.t1, "d", e))
        self.t2.bind("<Double-1>", lambda e: self.open_info(self.t2, "n", e))
        self.menu = tk.Menu(self.win, tearoff=0)
        self.t1.bind("<Button-3>", lambda e: self.popup(e, self.t1, "d"))
        self.t2.bind("<Button-3>", lambda e: self.popup(e, self.t2, "n"))
        ttk.Label(w, padding=(6, 0, 6, 6), foreground="#888", wraplength=1050, text=(
            "SNR et RSSI = qualité du DERNIER saut radio (du dernier répéteur vers ton module). "
            "Sauts = nombre de répéteurs traversés par le dernier paquet reçu de ce nœud. "
            f"ID = {self.nb.hb} premier(s) octet(s) de la clé publique, comme dans les chemins des paquets relayés "
            "(réglage \"hash_octets\" dans config.json). 📝 = une note est enregistrée pour ce nœud "
            "(clic droit > Infos…).")).pack(anchor="w")
        self.refresh()
        self._tick()

    def _tree(self, parent, cols, which, height):
        fr = ttk.Frame(parent)
        fr.pack(fill="both", expand=True)
        t = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings", height=height)
        for cid, title, width in cols:
            t.heading(cid, text=title, command=lambda c=cid: self.sort_by(which, c))
            t.column(cid, width=width, anchor="w" if cid in ("nom", "sources", "source", "position", "derniere", "age")
                     else "center")
        sb = ttk.Scrollbar(fr, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        return t

    def _tick(self):
        if self.win.winfo_exists():
            self.refresh()
            self.win.after(3000, self._tick)

    def close(self):
        self.app.nb_win = None
        self.win.destroy()

    def sort_by(self, which, col):
        cur, rev = self.sort[which]
        self.sort[which] = (col, not rev if cur == col else col in ("derniere", "snr", "snr_moy", "rssi",
                                                                      "paquets"))
        self.refresh()

    @staticmethod
    def _sortkey(v):
        if v is None or v == "":
            return (1, 0, "")
        if isinstance(v, (int, float)):
            return (0, v, "")
        return (0, 0, str(v).removeprefix(NOTE_MARK).lower())

    def refresh(self):
        nodes, direct, since, packets = self.nb.snapshot()
        mods = sum(1 for _ in nodes)
        self.info.set(f"Depuis le {since[:16]} — {len(direct)} voisin(s) direct(s), {mods} nœud(s) connu(s), "
                      f"{packets} paquet(s) radio reçu(s) depuis le lancement")
        # voisins directs
        rows = []
        for pid, d in direct.items():
            names = [d["nom"]] if d.get("nom") else self.nb.names_for(pid)
            moy = d["snr_total"] / d["snr_nb"] if d.get("snr_nb") else None
            rows.append({"_id": pid, "nom": (NOTE_MARK if not pid.startswith("nom:") and has_note(node_id=pid)
                                             else "") + (" / ".join(names) if names else "(inconnu)"),
                         "type": ", ".join(self.nb.types_for(pid)) if not pid.startswith("nom:") else "",
                         "id": "" if pid.startswith("nom:") else pid, "snr": d.get("snr"),
                         "snr_moy": round(moy, 1) if moy is not None else None, "rssi": d.get("rssi"),
                         "paquets": d.get("paquets"), "derniere": d.get("derniere", ""),
                         "age": _age(d.get("derniere")),
                         "source": ", ".join(x for x in (
                             "radio" if d.get("paquets") else "",
                             "contact (route directe)" if d.get("route_directe") else "") if x)})
        self._fill(self.t1, self.D_COLS, rows, "d")
        # nœuds entendus
        rows = []
        self.positions = {}
        for k, n in nodes.items():
            pos = ""
            if n.get("lat") and n.get("lon"):
                pos = f"{n['lat']:.5f}, {n['lon']:.5f}"
            sauts = n.get("sauts", n.get("sauts_route"))
            noted = has_note(n.get("cle"), None if n.get("cle") else k, n.get("nom")) or any(
                has_note(None, None, o) for o in n.get("anciens_noms", []))
            ex = f" (ex-{', ex-'.join(n['anciens_noms'])})" if n.get("anciens_noms") else ""
            rows.append({"_id": k, "nom": (NOTE_MARK if noted else "") + (n.get("nom") or k[:12]) + ex,
                         "id": n["cle"][:2 * self.nb.hb] if n.get("cle") else "",
                         "type": NODE_TYPES.get(n.get("type"), ""),
                         "sauts": sauts, "sauts_min": n.get("sauts_min"), "snr": n.get("snr"),
                         "rssi": n.get("rssi"),
                         "derniere": n.get("derniere") or n.get("derniere_annonce", ""),
                         "age": _age(n.get("derniere") or n.get("derniere_annonce")),
                         "position": pos, "sources": ", ".join(n.get("sources", []))})
            if pos:
                self.positions[k] = (n["lat"], n["lon"])
        q = self.filt.get().strip().lower()
        if q:
            total = len(rows)
            rows = [r for r in rows if q in " ".join(str(r.get(c) or "") for c in
                                                    ("nom", "id", "type", "sources")).lower()]
            self.filt_info.configure(text=f"{len(rows)} / {total} nœud(s)")
        else:
            self.filt_info.configure(text="un morceau du nom, de l'ID, du type ou des sources (ex. tchs)")
        self._fill(self.t2, self.N_COLS, rows, "n")

    def _fill(self, tree, cols, rows, which):
        col, rev = self.sort[which]
        rows.sort(key=lambda r: self._sortkey(r.get(col)), reverse=rev)
        sel = tree.selection()
        tree.delete(*tree.get_children())
        for i, r in enumerate(rows):
            vals = []
            for cid, _, _ in cols:
                v = r.get(cid)
                vals.append("" if v is None else (f"{v:g}" if isinstance(v, float) else v))
            tree.insert("", "end", iid=r.get("_id", str(i)), values=vals)
        try:
            tree.selection_set([x for x in sel if tree.exists(x)])
        except Exception:
            pass

    def popup(self, event, tree, which):
        iid = tree.identify_row(event.y)
        if not iid:
            return
        tree.selection_set(iid)
        self.menu.delete(0, "end")
        nodes, _, _, _ = self.nb.snapshot()
        if which == "n":
            self.menu.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, iid))
            if iid in self.positions:
                self.menu.add_command(label="Voir sur la carte", command=lambda: self.open_map(None))
            n = nodes.get(iid, {})
            rid = n.get("cle") or ("" if iid.startswith("nom:") else iid)
            if rid and n.get("type") not in (1, 4):          # pas pour un compagnon ou un capteur
                name = n.get("nom") or rid[:12]
                self.menu.add_command(label="Émetteurs partis par ce relais…",
                                      command=lambda: open_repeater_senders(self.app, rid, name))
            if n.get("nom") and (n.get("type") == 1 or (not n.get("cle") and n.get("type") is None)):
                # compagnon, ou émetteur connu seulement par son nom (vu dans les messages)
                self.menu.add_command(label="Relais d'où il émet le plus souvent…",
                                      command=lambda: open_sender_relays(self.app, n["nom"]))
        else:
            # un identifiant court peut correspondre à plusieurs nœuds
            cands = [(k, n.get("nom") or k[:12]) for k, n in nodes.items()
                     if (iid.startswith("nom:") and n.get("nom") == iid[4:])
                     or (not iid.startswith("nom:") and n.get("cle", "").startswith(iid))]
            if len(cands) <= 1:
                k = cands[0][0] if cands else None
                self.menu.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, k, iid))
            else:
                sub = tk.Menu(self.menu, tearoff=0)
                for k, name in sorted(cands, key=lambda c: c[1].lower()):
                    sub.add_command(label=name, command=lambda k=k: NodeInfoWindow(self.app, k, iid))
                self.menu.add_cascade(label=f"Infos ({len(cands)} nœuds avec cet ID)", menu=sub)
            comps = [nodes[k].get("nom") for k, _ in cands if nodes[k].get("type") == 1 and nodes[k].get("nom")]
            if iid.startswith("nom:"):
                comps = comps or [iid[4:]]
            if not iid.startswith("nom:") and len(comps) < len(cands) or not cands and not iid.startswith("nom:"):
                name = cands[0][1] if len(cands) == 1 else f"relais {iid}"
                self.menu.add_command(label="Émetteurs partis par ce relais…",
                                      command=lambda: open_repeater_senders(self.app, iid, name))
            for cn in comps[:5]:
                self.menu.add_command(label=f"Relais d'où émet {cn} le plus souvent…" if len(comps) > 1 else
                                      "Relais d'où il émet le plus souvent…",
                                      command=lambda cn=cn: open_sender_relays(self.app, cn))
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def open_info(self, tree, which, event):
        """Double-clic sur une ligne : fiche info du nœud (répéteur, compagnon…)."""
        iid = tree.identify_row(event.y)
        if not iid:
            return
        if which == "n":
            NodeInfoWindow(self.app, iid)
            return
        nodes, _, _, _ = self.nb.snapshot()
        cands = [k for k, n in nodes.items()
                 if (iid.startswith("nom:") and n.get("nom") == iid[4:])
                 or (not iid.startswith("nom:") and n.get("cle", "").startswith(iid))]
        if len(cands) > 1:                      # identifiant court partagé : le menu propose le choix
            self.popup(event, tree, which)
            return
        NodeInfoWindow(self.app, cands[0] if cands else None, iid)

    def open_map(self, _evt):
        sel = self.t2.selection()
        if sel and sel[0] in self.positions:
            lat, lon = self.positions[sel[0]]
            if self.app.cfg.get("carte") == "osm":
                url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=13/{lat}/{lon}"
            else:
                url = f"https://www.google.com/maps?q={lat},{lon}"
            self.app.open_url(url)

    def advert(self, flood):
        """Envoie l'annonce de ton nœud : 0 saut (voisins directs) ou flood (relayée dans tout le réseau)."""
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Module non connecté.", parent=self.win)
            return
        self.info.set("Envoi de l'annonce…")
        fut = self.app.worker.submit(self.app.worker.console("floodadv" if flood else "advert"))

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("status", {"text": f"{res} — {datetime.datetime.now():%H:%M:%S}"}))
        fut.add_done_callback(done)
        log.info("Annonce %s demandée depuis la fenêtre Voisins", "flood" if flood else "0 saut")

    def read_contacts(self):
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Le module n'est pas connecté.", parent=self.win)
            return
        self.info.set("Lecture des contacts du module…")
        self.app.worker.submit(self.app.worker.read_contacts())

    def clear(self):
        if messagebox.askyesno("TiltoCore", "Effacer la liste des voisins et des nœuds entendus ?",
                               parent=self.win):
            self.nb.clear()
            self.refresh()


class Tooltip:
    """Petite bulle d'aide affichée au survol d'un widget."""

    def __init__(self, widget, text, delay=500):
        self.w, self.text, self.delay = widget, text, delay
        self.tip, self.job = None, None
        widget.bind("<Enter>", self.schedule, add="+")
        widget.bind("<Leave>", self.hide, add="+")
        widget.bind("<ButtonPress>", self.hide, add="+")

    def schedule(self, _e=None):
        self.cancel()
        self.job = self.w.after(self.delay, self.show)

    def cancel(self):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None

    def show(self):
        if self.tip:
            return
        x = self.w.winfo_rootx() + 10
        y = self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tip = tw = tk.Toplevel(self.w)
        tw.wm_overrideredirect(True)
        tw.wm_geometry(f"+{x}+{y}")
        tk.Label(tw, text=self.text, justify="left", background="#ffffe1", relief="solid", borderwidth=1,
                 wraplength=360, font=(UI_FONT, 9), padx=6, pady=4).pack()

    def hide(self, _e=None):
        self.cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


# ---------------------------------------------------------------- firmware du module (GitHub MeshCore)
FW_REPO = "meshcore-dev/MeshCore"
FW_ROLE = "companion_radio_ble"


def fw_version(v):
    """« v1.19.0-a292187 » -> (1, 19, 0) ; None si illisible."""
    m = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", str(v or ""))
    return (int(m.group(1)), int(m.group(2)), int(m.group(3) or 0)) if m else None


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
    res = _fw_latest(role)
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
        if f"_{role}-" not in n:
            continue
        board = n.split(f"_{role}-")[0]
        kind = "merged" if n.endswith("-merged.bin") else n.rsplit(".", 1)[-1]
        out.setdefault(board, {})[kind] = a
    return out


def fw_guess_board(model, boards):
    """Carte correspondant au modèle annoncé par le module (ex. « Xiao S3 WIO » -> Xiao_S3_WIO)."""
    m = fw_norm(model)
    if not m:
        return None
    by = {fw_norm(b): b for b in boards}
    if m in by:
        return by[m]
    sq = m.replace("_", "")                       # « Seeed T1000-E » contient « t1000e »
    inside = [b for nb_, b in by.items() if len(nb_.replace("_", "")) >= 5 and nb_.replace("_", "") in sq]
    if inside:
        return max(inside, key=len)
    mt = set(m.split("_"))
    best, score = None, 0.0
    for nb_, b in by.items():
        bt = set(nb_.split("_"))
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
    """Dernier bootloader OTAFIX : {"version", "page", "boards": {carte: {"uf2", "zip"}}}."""
    req = urllib.request.Request(f"https://api.github.com/repos/{OTAFIX_REPO}/releases/latest",
                                 headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rel = json.loads(r.read().decode("utf-8"))
    boards = {}
    for x in rel.get("assets", []):
        n = x["name"]
        a = {"nom": n, "url": x["browser_download_url"], "taille": x.get("size", 0),
             "sha256": (x.get("digest") or "").replace("sha256:", "")}
        if n.startswith("update-") and n.endswith("_nosd.uf2"):
            boards.setdefault(n[7:].split("_bootloader-")[0], {})["uf2"] = a
        elif n.endswith(".zip") and "_bootloader-" in n:
            boards.setdefault(n.split("_bootloader-")[0], {})["zip"] = a
    m = re.search(r"OTAFIX\s*([\d.]+)", rel.get("tag_name", ""), re.I)
    return {"tag": rel.get("tag_name", ""), "version": m.group(1) if m else "", "page": rel.get("html_url", ""),
            "boards": boards}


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


class FirmwareWindow:
    """Mise à jour du firmware du module compagnon : dernière version officielle MeshCore (GitHub),
    choix de la carte, flash ESP32 par USB (esptool) ou copie UF2 (nRF52)."""
    inst = None

    wins = {}

    @classmethod
    def open(cls, app, dev, role="companion", repeater=None):
        k = (role, (repeater or {}).get("key"))
        w = cls.wins.get(k)
        try:
            if w and w.win.winfo_exists():
                w.win.deiconify()
                w.win.lift()
                return
        except Exception:
            pass
        cls.wins[k] = FirmwareWindow(app, dev or {}, role, repeater)

    def __init__(self, app, dev, role="companion", repeater=None):
        self.app, self.dev, self.role, self.rep = app, dev, role, repeater
        self.rel, self.boards, self.busy = None, {}, False
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — firmware " + (f"de {repeater['name']} ({FW_ROLES[role][2]})" if repeater else "du module"))
        w.geometry("860x640")
        w.protocol("WM_DELETE_WINDOW", self.close)
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        inf = ttk.LabelFrame(f, text=FW_ROLES[role][2].capitalize() if repeater else "Module", padding=8)
        inf.pack(fill="x")
        if repeater:
            self.v_inst = "?"
            row = ttk.Frame(inf)
            row.pack(fill="x")
            nm = ttk.Label(row, text=repeater["name"], foreground="#0b57d0", cursor="hand2",
                           font=(UI_FONT, 9, "underline"))
            nm.pack(side="left")
            nm.bind("<Button-1>", lambda e: NodeInfoWindow(app, repeater["key"]))
            ttk.Button(row, text="Configuration…", command=lambda: open_repeater_admin(
                app, repeater["key"], repeater["name"], repeater.get("typ", 2))).pack(side="right")
            self.lbl_inst = ttk.Label(row, text="      Firmware installé : lecture par la radio (commande ver)…")
            self.lbl_inst.pack(side="left")
        else:
            self.v_inst = dev.get("ver", "?") if dev else "…"
            self.lbl_inst = ttk.Label(inf, text=f"Modèle : {dev.get('model', '?')}      Firmware installé : "
                                                f"{self.v_inst}")
        if not repeater:
            self.lbl_inst.pack(anchor="w")
        self.lbl_latest = ttk.Label(inf, text="Dernière version officielle : recherche sur GitHub…", foreground="#555")
        self.lbl_latest.pack(anchor="w", pady=(4, 0))
        if True:                             # état de l'interrogation du module (radio ou Bluetooth)
            self.rdf = ttk.Frame(inf)
            self.rdf.pack(anchor="w", fill="x", pady=(4, 0))
            self.rd_lbl = ttk.Label(self.rdf, foreground="#555", wraplength=640, justify="left")
            self.rd_lbl.pack(side="left")
            self.rd_btn = ttk.Button(self.rdf, text="Réessayer", command=self.start_read)

        cf = ttk.LabelFrame(f, text=f"Firmware à installer ({FW_ROLES[role][2]})", padding=8)
        cf.pack(fill="x", pady=(8, 0))
        self.mode = tk.StringVar(value="usb")
        if repeater:
            mf = ttk.Frame(cf)
            mf.pack(fill="x", pady=(0, 6))
            ttk.Label(mf, text="Méthode :").pack(side="left")
            ttk.Radiobutton(mf, text="USB (répéteur branché au PC)", variable=self.mode, value="usb",
                            command=self.update_choice).pack(side="left", padx=6)
            self.rb_ota = ttk.Radiobutton(mf, text="À distance (WiFi pour ESP32, Bluetooth pour nRF52 ; PC à proximité)",
                                          variable=self.mode, value="ota", command=self.update_choice)
            self.rb_ota.pack(side="left", padx=6)
        r1 = ttk.Frame(cf)
        r1.pack(fill="x")
        ttk.Label(r1, text="Carte :").pack(side="left")
        self.board = tk.StringVar()
        self.cb_board = ttk.Combobox(r1, textvariable=self.board, width=40, state="readonly")
        self.cb_board.pack(side="left", padx=6)
        self.cb_board.bind("<<ComboboxSelected>>", lambda e: self.update_choice())
        self.lbl_guess = ttk.Label(r1, foreground="#888", text="")
        self.lbl_guess.pack(side="left")
        r2 = ttk.Frame(cf)
        r2.pack(fill="x", pady=(6, 0))
        self.full = tk.BooleanVar(value=False)
        self.chk_full = ttk.Checkbutton(r2, variable=self.full, command=self.update_choice, text=(
            "Installation complète (fichier « merged » depuis 0x0 : efface les réglages et les contacts du module)"))
        self.chk_full.pack(side="left")
        r3 = ttk.Frame(cf)
        r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, text="Port USB :").pack(side="left")
        self.port = tk.StringVar()
        self.cb_port = ttk.Combobox(r3, textvariable=self.port, width=40)
        self.cb_port.pack(side="left", padx=6)
        ttk.Button(r3, text="Actualiser les ports", command=self.refresh_ports).pack(side="left")
        lff = ttk.Frame(cf)
        lff.pack(anchor="w", fill="x", pady=(6, 0))
        self.lbl_file = ttk.Label(lff, text="", foreground="#1a5fb4")
        self.lbl_file.pack(side="left")
        self.btn_fw_retry = ttk.Button(lff, text="Réessayer", command=self.reload_fw)
        bf = ttk.Frame(cf)
        bf.pack(fill="x", pady=(8, 0))
        self.btn_flash = ttk.Button(bf, text="Installer ce firmware", command=self.flash, state="disabled")
        self.btn_flash.pack(side="left")
        self.cancel = False
        self.btn_cancel = ttk.Button(bf, text="Annuler", state="disabled", command=self.ask_cancel)
        if repeater:
            self.btn_cancel.pack(side="left", padx=(6, 0))
            self.btn_dfu_out = ttk.Button(bf, text="Sortir du mode DFU", command=self.leave_dfu)
            self.btn_dfu_out.pack(side="left", padx=(6, 0))
        ttk.Button(bf, text="Flasheur web officiel",
                   command=lambda: webbrowser.open("https://flasher.meshcore.io")).pack(side="left", padx=6)
        self.btn_page = ttk.Button(bf, text="Voir la version sur GitHub", state="disabled",
                                   command=lambda: webbrowser.open(self.rel["page"]) if self.rel else None)
        self.btn_page.pack(side="left")

        self.otafix, self.bl_found, self.force_bl = None, None, False
        self.blf = ttk.LabelFrame(f, text="Bootloader OTAFIX (nRF52 : mises à jour Bluetooth plus sûres)", padding=8)
        self.blf.pack(fill="x", pady=(8, 0))
        self.lbl_bl = ttk.Label(self.blf, text="Recherche de la dernière version sur GitHub…", foreground="#555",
                                wraplength=760, justify="left")
        self.lbl_bl.pack(anchor="w")
        bb = ttk.Frame(self.blf)
        bb.pack(fill="x", pady=(6, 0))
        self.btn_bl_read = ttk.Button(bb, text="Lire le bootloader (USB)", command=self.bl_read)
        self.btn_bl_read.pack(side="left")
        self.btn_bl = ttk.Button(bb, text="Installer le bootloader OTAFIX + le firmware", command=self.bl_flash,
                                 state="disabled")
        self.btn_bl.pack(side="left", padx=6)
        ttk.Button(bb, text="Page OTAFIX", command=lambda: webbrowser.open(
            (self.otafix or {}).get("page") or f"https://github.com/{OTAFIX_REPO}/releases")).pack(side="left")

        lf = ttk.LabelFrame(f, text="Déroulement", padding=6)
        lf.pack(fill="both", expand=True, pady=(8, 0))
        self.out = tk.Text(lf, height=12, bg="#0d1117", fg="#d0d7de", font=(MONO_FONT, 9), wrap="word",
                           state="disabled")
        sb = ttk.Scrollbar(lf, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        self.out.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.out.tag_configure("err", foreground="#ff7b72")
        self.out.tag_configure("ok", foreground="#7ee787")
        self.out.tag_configure("warn", foreground="#f0a040")
        if repeater:
            self.write("USB : répéteur branché au PC. À distance : après « start ota », un ESP32 ouvre un point "
                       "d'accès WiFi « MeshCore-OTA » et un nRF52 (RAK, T1000-E…) passe en mode DFU Bluetooth ; "
                       "le PC doit être à portée (WiFi : quelques dizaines de mètres, Bluetooth : souvent moins). "
                       "Une mise à jour normale garde les réglages du répéteur.\n")
            self.start_read()
        else:
            self.write("Le flash se fait par le câble USB (pas par Bluetooth). Une mise à jour normale garde les "
                       "réglages, les contacts et les canaux du module.\n")
            if dev.get("ver") and dev.get("model"):
                self.rd_lbl.configure(text="✔ Infos du module déjà lues (fenêtre « Mon nœud »).", foreground="#1a7f37")
                self.rd_btn.configure(text="Relire")
                self.rd_btn.pack(side="left", padx=(8, 0))
            else:
                self.start_read()
        self.refresh_ports()
        threading.Thread(target=self.load, daemon=True).start()

    def start_read(self):
        """Lance (ou relance) l'interrogation du répéteur, avec une ligne d'état qui compte les secondes."""
        if getattr(self, "_reading", False):
            return
        self._reading, self._read_t0 = True, time.time()
        self.rd_btn.pack_forget()
        self.rd_btn.configure(text="Réessayer")
        self.rd_lbl.configure(foreground="#a15c00")
        if self.rep:
            self.lbl_inst.configure(text="      Firmware installé : interrogation en cours…")
        self._read_tick()
        threading.Thread(target=self.read_repeater if self.rep else self.read_companion, daemon=True).start()

    def read_companion(self):
        """Modèle et version du compagnon connecté (par Bluetooth)."""
        w = self.app.worker
        if not self.app.connected:
            self.ui(lambda: self.read_done(False, "Module non connecté : impossible de lire son modèle et sa "
                                                  "version (le flash USB reste possible en choisissant la carte)."))
            return
        try:
            info = w.submit(w.node_info()).result(60)
            d = (info or {}).get("device") or {}
            err = None if d.get("ver") or d.get("model") else "le module n'a pas donné son modèle ni sa version"
        except Exception as e:
            d, err = {}, str(e) or "pas de réponse"

        def done():
            if err:
                self.read_done(False, f"Lecture impossible ({err}). Vérifie la connexion du module, puis réessaie.")
                return
            self.dev.update(d)
            self.v_inst = d.get("ver", "?")
            self.lbl_inst.configure(text=f"Modèle : {d.get('model', '?')}      Firmware installé : {self.v_inst}")
            self.read_done(True, "")
            if self.rel:
                self.loaded(self.rel, None)
        self.ui(done)

    def _read_tick(self):
        if not getattr(self, "_reading", False):
            return
        try:
            self.rd_lbl.configure(text=("⏳ Interrogation du répéteur par la radio (connexion, ver, board)… "
                                        if self.rep else "⏳ Lecture du modèle et de la version du module… ")
                                  + f"{int(time.time() - self._read_t0)} s")
            self.win.after(1000, self._read_tick)
        except tk.TclError:
            pass

    def read_done(self, ok, msg):
        self._reading = False
        try:
            if ok:
                self.rd_lbl.configure(text=f"✔ {'Répéteur interrogé' if self.rep else 'Module lu'} "
                                           f"({int(time.time() - self._read_t0)} s).", foreground="#1a7f37")
                self.rd_btn.pack_forget()
            else:
                self.rd_lbl.configure(text=f"✖ {msg}", foreground="#c00000")
                self.rd_btn.pack(side="left", padx=(8, 0))
        except tk.TclError:
            pass

    def read_repeater(self):
        """Version (ver) et carte (board) du répéteur, par la radio (connexion admin conseillée)."""
        w, r = self.app.worker, self.rep
        if not self.app.connected:
            self.ui(lambda: (self.lbl_inst.configure(text="      Firmware installé : inconnu"),
                             self.read_done(False, "Module non connecté : impossible d'interroger le répéteur.")))
            return
        try:                                   # connexion (sans mot de passe si la clé du compagnon est connue)
            w.submit(w.admin_login(r["key"], r["name"], RepeaterAdminWindow.PASSWORDS.get(r["key"], ""),
                                   r["typ"])).result(60)
        except Exception:
            pass
        try:
            ver = w.submit(w.admin_cmd(r["key"], "ver", r["name"], r["typ"])).result(60)
        except Exception as e:
            ver = f"Erreur : {e}"
        try:
            board = w.submit(w.admin_cmd(r["key"], "board", r["name"], r["typ"])).result(60)
        except Exception:
            board = ""

        def done():
            v = (ver or "").lstrip("> ").strip()
            b = (board or "").lstrip("> ").strip()
            if v.startswith("Erreur") or not fw_version(v):
                self.lbl_inst.configure(text="      Firmware installé : inconnu")
                self.read_done(False, f"Pas de réponse utilisable du répéteur ({v[:90] or 'rien reçu'}). "
                                      "Il est peut-être hors de portée, ou il faut se connecter en admin "
                                      "(bouton « Configuration… »), puis réessayer.")
            else:
                self.read_done(True, "")
                self.v_inst = v.split()[0]
                bt = "" if (not b or b.startswith("Erreur") or "unknown" in b.lower() or "error" in b.lower()) else b
                if bt:
                    self.dev["model"] = bt
                self.lbl_inst.configure(text=(f"   — carte : {bt}" if bt else "")
                                             + f"      Firmware installé : {v[:60]}")
                if self.rel:
                    self.loaded(self.rel, None)
            self.write(f"ver → {v[:120]}\n" + (f"board → {b[:80]}\n" if b else ""))
        self.ui(done)

    # ---------------------------------------------------------------- outils
    def ui(self, fn):
        self.app.ui_queue.put(("call", {"fn": fn}))

    def write(self, text, tag=None):
        try:
            self.out.configure(state="normal")
            prog = text.startswith("\r")
            if prog:                                    # progression d'esptool : remplace la ligne précédente
                if getattr(self, "_prog", False):
                    self.out.delete("end-2l linestart", "end-1c")
                text = text[1:]
            self._prog = prog
            self.out.insert("end", text, tag)
            self.out.configure(state="disabled")
            self.out.see("end")
        except tk.TclError:
            pass

    def refresh_ports(self):
        try:
            from serial.tools import list_ports
            ports = [(p.device, p.description or "") for p in list_ports.comports()]
        except Exception as e:
            ports = []
            log.info("Ports série : %s", e)
        self.ports = ports
        vals = [f"{d} — {desc}" for d, desc in ports]
        self.cb_port.configure(values=vals)
        if vals and not self.port.get():
            pref = next((v for v in vals if re.search(r"usb|serial|cp210|ch34|esp|jtag|uart", v, re.I)), vals[0])
            self.port.set(pref)

    def reload_fw(self):
        self.btn_fw_retry.pack_forget()
        self.lbl_latest.configure(text="Dernière version officielle : recherche sur GitHub…", foreground="#555")
        threading.Thread(target=self.load, args=(False,), daemon=True).start()

    def _fw_tick(self):
        if getattr(self, "rel", None) or not getattr(self, "_fw_wait", False):
            return
        try:
            self.lbl_file.configure(text=f"⏳ Recherche du dernier firmware officiel sur GitHub… "
                                         f"{int(time.time() - self._fw_t0)} s", foreground="#a15c00")
            self.win.after(1000, self._fw_tick)
        except tk.TclError:
            pass

    def load(self, with_otafix=True):
        self._fw_wait, self._fw_t0 = True, time.time()
        self.ui(self._fw_tick)
        try:
            rel = fw_latest(self.role) if self.role != "companion" else fw_latest_companion()
            err = None
        except Exception as e:
            rel, err = None, str(e)
        self.ui(lambda: self.loaded(rel, err))
        if not with_otafix:
            return
        try:
            ota = otafix_latest()
        except Exception as e:
            ota = {"erreur": str(e)}
        self.ui(lambda: self.bl_loaded(ota))

    def loaded(self, rel, err):
        self._fw_wait = False
        if not rel:
            self.lbl_latest.configure(text=f"Dernière version : vérification impossible ({err})", foreground="#c00000")
            self.lbl_file.configure(text="✖ Liste des firmwares non disponible (GitHub injoignable ?).",
                                    foreground="#c00000")
            self.btn_fw_retry.pack(side="left", padx=(8, 0))
            return
        self.lbl_file.configure(foreground="#1a5fb4")
        self.rel = rel
        self.boards = fw_boards(rel["assets"], FW_ROLES[self.role][1])
        latest, inst = fw_version(rel["version"]), fw_version(self.v_inst)
        if inst and latest and inst >= latest:
            txt, col = f"Dernière version officielle : v{rel['version']} — ton module est à jour", "#1a7f37"
        elif inst and latest:
            txt, col = f"Dernière version officielle : v{rel['version']} — mise à jour disponible", "#a15c00"
        else:
            txt, col = f"Dernière version officielle : v{rel['version']}", "#555"
        self.lbl_latest.configure(text=txt, foreground=col)
        self.btn_page.configure(state="normal")
        names = sorted(self.boards, key=str.lower)
        self.cb_board.configure(values=names)
        g = fw_guess_board(self.dev.get("model"), self.boards) or (
            fw_guess_board(self.rep["name"], self.boards) if self.rep and not self.board.get() else None)
        if self.board.get() and not g:
            g = self.board.get()
        if g:
            self.board.set(g)
            self.lbl_guess.configure(text="(choisie d'après le modèle du module — vérifie)")
        else:
            self.lbl_guess.configure(text="(modèle non reconnu : choisis ta carte)", foreground="#c00000")
        self.update_choice()

    def choice(self):
        """(type, fichier) à installer : ("esp32", asset) ou ("uf2", asset) ou (None, None)."""
        b = self.boards.get(self.board.get()) or {}
        if self.mode.get() == "ota" and "zip" in b and "uf2" in b:   # nRF52 : DFU Bluetooth avec le .zip
            return "dfu", b["zip"]
        if "uf2" in b:                               # nRF52 / RP2040 (un .bin RP2040 n'est pas pour esptool)
            return "uf2", b["uf2"]
        if "bin" in b or "merged" in b:
            if self.mode.get() == "ota":
                return ("ota", b["bin"]) if b.get("bin") else (None, None)
            a = b.get("merged") if self.full.get() else b.get("bin")
            return ("esp32", a) if a else (None, None)
        return None, None

    def bl_loaded(self, ota):
        self.otafix = ota if not ota.get("erreur") else None
        if not self.otafix:
            self.lbl_bl.configure(text=f"Dernier bootloader OTAFIX : vérification impossible ({ota.get('erreur')})",
                                  foreground="#c00000")
        self.update_choice()

    def bl_assets(self):
        """(carte OTAFIX, {"uf2", "zip"}) pour la carte choisie, ou (None, {})."""
        ob = otafix_board(self.board.get())
        return ob, ((self.otafix or {}).get("boards", {}).get(ob) or {}) if ob else {}

    def bl_update(self):
        b = self.boards.get(self.board.get()) or {}
        if not b:
            return
        ob, ba = self.bl_assets()
        nrf = "uf2" in b and "zip" in b
        found = ""
        if self.bl_found:
            bi = self.bl_found
            found = ("Bootloader du module : " + (f"OTAFIX {bi['otafix']}" if bi["otafix"] else
                                                  "OTAFIX (version lisible en USB)" if bi.get("probable") else
                                                  "pas OTAFIX")
                     + (f" ({bi['texte']})" if bi["texte"] else "") + ".  ")
        if not nrf:
            txt, col = "Pas de bootloader à installer pour cette carte (pas un nRF52).", "#888"
        elif not self.otafix:
            txt, col = found + "Dernière version OTAFIX inconnue.", "#555"
        elif not ba:
            txt, col = found + f"Pas de bootloader OTAFIX connu pour la carte {self.board.get()}.", "#a15c00"
        else:
            last = self.otafix["version"]
            if self.bl_found and self.bl_found["otafix"] and fw_version(self.bl_found["otafix"]) >= fw_version(last):
                col = "#1a7f37"
                found += "À jour. "
            else:
                col = "#a15c00" if self.bl_found else "#555"
            txt = (found + f"Dernière version : OTAFIX {last} ({ob}). "
                   + ("Méthode USB : mise à jour par copie sur le lecteur du module, puis firmware. "
                      if self.mode.get() != "ota" else
                      "Méthode à distance : SoftDevice + bootloader par Bluetooth, puis firmware. ")
                   + "Le bootloader efface le programme : le firmware est réinstallé juste après (réglages gardés).")
        self.lbl_bl.configure(text=txt, foreground=col)
        ok = nrf and bool(ba) and not self.busy and (ba.get("zip") if self.mode.get() == "ota" else ba.get("uf2"))
        self.btn_bl.configure(state="normal" if ok else "disabled")
        self.btn_bl_read.configure(state="normal" if nrf and not self.busy else "disabled")

    def update_choice(self):
        self.bl_update()
        if not getattr(self, "rel", None):     # liste des firmwares pas encore lue (attente ou erreur affichée)
            return
        b = self.boards.get(self.board.get()) or {}
        if self.rep:
            esp = ("bin" in b) and "uf2" not in b
            nrf = "zip" in b and "uf2" in b
            self.rb_ota.configure(state="normal" if esp or nrf or not b else "disabled")
            if not (esp or nrf) and b and self.mode.get() == "ota":
                self.mode.set("usb")
        kind, a = self.choice()
        if kind in ("ota", "dfu"):
            self.full.set(False)
        self.chk_full.configure(state="normal" if "merged" in b and kind == "esp32" else "disabled")
        if not a:
            self.lbl_file.configure(text="Pas de fichier installable ici pour cette carte : utilise le flasheur "
                                         "web officiel." if self.board.get() else "")
            self.btn_flash.configure(state="disabled")
            return
        where = ("à l'adresse 0x0 (complète)" if self.full.get() else "à l'adresse 0x10000 (programme seul)") \
            if kind == "esp32" else "par WiFi (point d'accès MeshCore-OTA du répéteur)" if kind == "ota" \
            else "par Bluetooth (mode DFU du répéteur, PC à portée Bluetooth)" if kind == "dfu" \
            else "par copie sur le lecteur USB du module (mode bootloader)"
        self.lbl_file.configure(text=f"{a['nom']}  ({a['taille'] // 1024} Ko) — {where}")
        self.cb_port.configure(state="normal" if kind == "esp32" else "disabled")
        self.btn_flash.configure(state="disabled" if self.busy else "normal")

    # ---------------------------------------------------------------- installation
    def flash(self):
        kind, a = self.choice()
        if not a or self.busy:
            return
        board = self.board.get()
        model = self.dev.get("model", "?")
        warn = "" if fw_guess_board(model, {board: 1}) else \
            f"\n\nATTENTION : la carte choisie ({board}) ne correspond pas au modèle annoncé ({model})."
        if self.rep and model == "?":
            warn = f"\n\nVérifie bien que le répéteur est une carte « {board} » : il n'a pas donné son modèle."
        port = None
        if kind == "ota":
            msg = (f"Mettre à jour le répéteur {self.rep['name']} par WiFi avec {a['nom']} ?\n\n"
                   "1. TiltoCore télécharge le firmware (tant que le PC a Internet).\n"
                   "2. Il envoie « start ota » au répéteur (connexion admin nécessaire).\n"
                   "3. Tu connectes le WiFi du PC au réseau « MeshCore-OTA ».\n"
                   "4. TiltoCore envoie le firmware ; le répéteur redémarre ensuite.\n\n"
                   "Le PC doit être à portée WiFi du répéteur." + warn)
        elif kind == "dfu":
            msg = (f"Mettre à jour le répéteur {self.rep['name']} par Bluetooth avec {a['nom']} ?\n\n"
                   "1. TiltoCore télécharge le firmware.\n"
                   "2. Il envoie « start ota » au répéteur (connexion admin nécessaire) : le répéteur passe en "
                   "mode DFU Bluetooth.\n"
                   "3. TiltoCore le trouve en Bluetooth, envoie le firmware (quelques minutes), puis le "
                   "répéteur redémarre.\n\n"
                   "Le PC doit être à portée Bluetooth du répéteur. Le bootloader « OTAFIX » est conseillé : "
                   "en cas d'échec, le répéteur reste alors en mode DFU et on peut recommencer." + warn)
        elif kind == "esp32":
            port = (self.port.get().split(" — ")[0]).strip()
            if not port:
                messagebox.showwarning("TiltoCore", "Choisis le port USB du module.", parent=self.win)
                return
            msg = (f"Installer {a['nom']} sur le {'répéteur' if self.rep else 'module'} branché en USB ({port}) ?\n\n"
                   + ("Installation COMPLÈTE : les réglages, contacts et canaux seront effacés."
                      if self.full.get() else "Mise à jour : réglages, contacts et canaux sont gardés.")
                   + ("" if self.rep else "\n\nLa connexion Bluetooth de TiltoCore sera coupée pendant le flash.")
                   + warn)
        elif kind == "uf2":
            msg = (f"Installer {a['nom']} ?\n\nAprès le téléchargement, mets le module en mode bootloader "
                   "(double appui rapide sur le bouton reset) : il apparaît comme une clé USB et TiltoCore y "
                   "copie le firmware." + warn)
        if not messagebox.askyesno("TiltoCore — firmware", msg, parent=self.win, icon="warning" if warn else "question"):
            return
        self.busy = True
        self.cancel = False
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        self.btn_bl_read.configure(state="disabled")
        if self.rep:
            self.btn_dfu_out.configure(state="disabled")
            self.btn_cancel.configure(state="normal" if kind == "dfu" else "disabled")
        threading.Thread(target=self.run_flash, args=(kind, a, port), daemon=True).start()

    def say(self, text, tag=None):
        self.ui(lambda: self.write(text, tag))

    def run_flash(self, kind, a, port):
        import hashlib
        import subprocess
        import tempfile
        target = None if self.rep else self.app.worker.target
        ok = False
        try:
            self.say(f"\nTéléchargement de {a['nom']}…\n")
            req = urllib.request.Request(a["url"], headers={"User-Agent": "TiltoCore"})
            with urllib.request.urlopen(req, timeout=120) as r:
                data = r.read()
            if a.get("sha256"):
                if hashlib.sha256(data).hexdigest() != a["sha256"]:
                    raise RuntimeError("empreinte SHA-256 incorrecte : fichier abîmé, installation annulée")
                self.say("Empreinte SHA-256 vérifiée.\n", "ok")
            path = os.path.join(tempfile.gettempdir(), a["nom"])
            with open(path, "wb") as fh:
                fh.write(data)
            log.info("Firmware %s téléchargé (%d octets)", a["nom"], len(data))
            if kind == "ota":
                ok = self.run_ota(data, a)
            elif kind == "dfu":
                ok = self.run_dfu(data, a)
            elif kind == "uf2":
                self.say("Mets maintenant le module en mode bootloader (double appui rapide sur reset).\n"
                         "Attente du lecteur USB du module (2 minutes max)…\n")
                t_end = time.time() + 120
                drive = None
                while time.time() < t_end and not drive:
                    drive = find_uf2_drive()
                    time.sleep(1)
                if not drive:
                    raise RuntimeError("lecteur du module introuvable (mode bootloader non détecté)")
                self.say(f"Lecteur trouvé : {drive} — copie du firmware…\n")
                try:
                    shutil.copyfile(path, os.path.join(drive, a["nom"]))
                except OSError as e:
                    if not os.path.exists(drive):       # le module a redémarré avant la fin de la copie : normal
                        log.info("Copie UF2 : %s (le module a redémarré)", e)
                    else:
                        raise
                ok = True
            else:
                py = venv_python()
                chk = subprocess.run([py, "-m", "esptool", "version"], capture_output=True, text=True,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                if chk.returncode != 0:
                    self.say("Installation de l'outil esptool (une seule fois)…\n")
                    r = subprocess.run([py, "-m", "pip", "install", "esptool"], capture_output=True, text=True,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if r.returncode != 0:
                        raise RuntimeError("installation d'esptool impossible : " + (r.stderr or r.stdout)[-300:])
                if not self.rep:
                    self.say("Déconnexion Bluetooth du module…\n")
                    try:
                        self.app.worker.submit(self.app.worker.stop_auto()).result(20)
                    except Exception:
                        pass
                offset = "0x0" if self.full.get() else "0x10000"
                cmd = [py, "-m", "esptool", "--port", port, "--baud", "460800", "write_flash", offset, path]
                self.say(f"esptool --port {port} write_flash {offset} {a['nom']}\n")
                log.info("Flash firmware : %s", " ".join(cmd[2:]))
                p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                     creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                buf = b""
                while True:
                    ch = p.stdout.read(1)
                    if not ch:
                        break
                    if ch in (b"\n", b"\r"):
                        line = buf.decode("utf-8", "replace")
                        buf = b""
                        if line.strip():
                            pct = re.search(r"\(\s*\d+\s*%\)|\d+\.\d+%|\d+ %", line)
                            self.say(("\r" if pct else "") + line + "\n")
                    else:
                        buf += ch
                rc = p.wait()
                if rc != 0:
                    hint = ""
                    if IS_LINUX:
                        hint = " (Linux : ajoute-toi au groupe « dialout » : sudo usermod -aG dialout $USER, " \
                               "puis reconnecte-toi)"
                    raise RuntimeError(f"esptool a échoué (code {rc}){hint}")
                ok = True
        except Exception as e:
            log.exception("Flash du firmware")
            self.say(f"\nÉchec : {e}\n", "err")
        finally:
            def done():
                self.busy = False
                self.update_choice()
                if self.rep:
                    self.btn_cancel.configure(state="disabled")
                    self.btn_dfu_out.configure(state="normal")
                if ok and self.rep:
                    self.write("\nFirmware installé. Le répéteur redémarre." + (
                        " Reconnecte le WiFi du PC à ton réseau habituel." if kind == "ota" else "") + "\n", "ok")
                    if kind in ("ota", "dfu"):
                        self.verify_later(a)
                elif ok:
                    self.write("\nFirmware installé. Le module redémarre ; reconnexion Bluetooth dans 15 s.\n", "ok")
                    if target:
                        self.app.root.after(15000, lambda: self.app.worker.submit(self.app.worker.start_auto(target)))
            self.ui(done)

    OTA_HOST = "192.168.4.1"

    def run_dfu(self, zdata, a):
        """nRF52 à distance : start ota (le répéteur redémarre en mode DFU Bluetooth), puis DFU legacy."""
        w, r = self.app.worker, self.rep
        dat, img = dfu_package(zdata)
        self.say(f"Paquet DFU : application {len(img) // 1024} Ko.\n")
        self.say("Envoi de « start ota » au répéteur…\n")
        try:
            res = w.submit(w.admin_cmd(r["key"], "start ota", r["name"], r["typ"])).result(90)
        except Exception as e:
            res = f"Erreur : {e}"
        self.say(f"Réponse : {res}\n", "err" if res.startswith("Erreur") else None)
        if res.startswith("Erreur"):
            self.say("Pas de réponse : s'il est déjà en mode DFU (essai précédent raté), on le cherche quand même.\n")
        stop = lambda: self.cancel
        try:
            found = w.submit(dfu_find(120 if not res.startswith("Erreur") else 30, self.say, stop)).result(200)
        except DfuCancelled:
            self.say("Annulé. Recherche du répéteur pour le faire sortir du mode DFU…\n")
            self.dfu_out(w)
            return False
        if not found:
            raise RuntimeError("aucun module en mode DFU Bluetooth trouvé : PC hors de portée Bluetooth du "
                               "répéteur, ou « start ota » refusé (connexion admin ?)")
        dev, name, rssi, n = found
        self.say(f"Trouvé : {name or '?'} ({dev.address}, {rssi} dBm)"
                 + (f" — {n} modules en mode DFU, je prends le plus proche" if n > 1 else "") + "\n", "ok")
        log.info("DFU %s via %s %s", r["name"], name, dev.address)
        last = None
        for essai in (1, 2):
            try:
                return w.submit(dfu_legacy(dev, dat, img, self.say, cancel=stop)).result(1800)
            except DfuCancelled:
                self.say("Annulé. Sortie du mode DFU…\n")
                time.sleep(2)
                self.dfu_out(w, dev)
                return False
            except Exception as e:
                last = e
                log.warning("DFU essai %d : %s", essai, e)
                if essai == 1:
                    self.say(f"Problème : {e} — nouvel essai…\n", "warn")
                    time.sleep(3)
                    again = w.submit(dfu_find(45, self.say, stop)).result(90)
                    if again:
                        dev = again[0]
        self.say(f"Échec : {last}\nSortie du mode DFU (le répéteur relance son programme actuel s'il est "
                 "intact ; sinon il reste en mode DFU et il faut relancer l'installation)…\n", "err")
        time.sleep(2)
        self.dfu_out(w, dev)
        raise RuntimeError(f"{last}. Relance l'installation, ou utilise l'appli DFU du téléphone avec "
                           f"{os.path.join(__import__('tempfile').gettempdir(), a['nom'])}")

    def dfu_out(self, w, dev=None):
        """Cherche le répéteur en mode DFU (si besoin) et le fait redémarrer sur son programme actuel."""
        try:
            if dev is None:
                found = w.submit(dfu_find(30, self.say)).result(60)
                if not found:
                    self.say("Aucun module en mode DFU à portée Bluetooth : rien à faire (ou PC trop loin).\n")
                    return False
                dev = found[0]
                self.say(f"Trouvé : {found[1] or '?'} ({dev.address}). Envoi de la commande « reset »…\n")
            w.submit(dfu_reset(dev)).result(60)
            self.say("Commande « reset » envoyée : le répéteur quitte le mode DFU et relance son programme "
                     "actuel. Vérifie avec « ver » dans une minute ; s'il ne répond pas, c'est que son programme "
                     "a été effacé par un envoi interrompu : il est resté en mode DFU, relance l'installation.\n", "ok")
            log.info("Sortie du mode DFU : %s", dev.address)
            return True
        except Exception as e:
            log.warning("Sortie du mode DFU : %s", e)
            self.say(f"Impossible de le faire sortir du mode DFU ({e}). Dernier recours : couper son "
                     "alimentation (batterie et panneau) puis la remettre.\n", "err")
            return False

    def verify_later(self, a, delay=45):
        """Après une installation à distance : attendre le redémarrage, puis lire « ver » par la radio."""
        want = fw_version(self.rel["version"]) if self.rel else fw_version(a["nom"])
        self.write(f"Vérification automatique de la version (commande ver) dans {delay} s…\n")

        def run():
            w, r = self.app.worker, self.rep
            time.sleep(delay)
            v = ""
            for essai in range(1, 5):
                pwd = RepeaterAdminWindow.PASSWORDS.get(r["key"], "")
                # sans mot de passe si le répéteur connaît déjà la clé du compagnon
                try:
                    w.submit(w.admin_login(r["key"], r["name"], pwd, r["typ"])).result(60)
                except Exception:
                    pass
                try:
                    v = (w.submit(w.admin_cmd(r["key"], "ver", r["name"], r["typ"])).result(60) or "")
                except Exception as e:
                    v = f"Erreur : {e}"
                v = v.lstrip("> ").strip()
                if fw_version(v) and not v.startswith("Erreur"):
                    break
                self.say(f"ver (essai {essai}) : {v[:100]}" + (" — nouvel essai dans 20 s…" if essai < 4 else "")
                         + "\n", "warn")
                if essai < 4:
                    time.sleep(20)

            def done():
                if fw_version(v) and not v.startswith("Erreur"):
                    self.v_inst = v.split()[0]
                    self.lbl_inst.configure(text=(f"   — carte : {self.dev['model']}" if self.dev.get("model") else "")
                                            + f"      Firmware installé : {v[:60]}")
                    if self.rel:
                        self.loaded(self.rel, None)
                    good = want and fw_version(v)[:3] == want[:3]
                    self.write(f"ver → {v}\n" + ("Le répéteur fonctionne avec la nouvelle version. ✔\n" if good
                                                 else "Attention : ce n'est pas la version installée.\n"),
                               "ok" if good else "warn")
                else:
                    self.write("Le répéteur ne répond pas encore à « ver » : réessaie dans quelques minutes depuis "
                               "« Configuration… » (reconnexion admin si besoin).\n", "warn")
            self.ui(done)
        threading.Thread(target=run, daemon=True).start()

    # ---------------------------------------------------------------- bootloader OTAFIX
    def bl_read(self):
        """Lit INFO_UF2.TXT sur le lecteur du module en mode bootloader USB."""
        drive = find_uf2_drive()
        if not drive:
            self.write("\nBranche le module en USB et mets-le en mode bootloader (double appui rapide sur reset) : "
                       "un lecteur apparaît, puis clique à nouveau sur « Lire le bootloader (USB) ».\n")
            return
        try:
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
        except OSError as e:
            self.write(f"\nLecture de INFO_UF2.TXT impossible : {e}\n", "err")
            return
        self.bl_found = bootloader_info(txt)
        self.write(f"\nINFO_UF2.TXT ({drive}) :\n{txt.strip()}\n")
        if self.bl_found["otafix"]:
            self.write(f"Bootloader OTAFIX {self.bl_found['otafix']} déjà installé.\n", "ok")
        else:
            self.write("Ce n'est pas le bootloader OTAFIX.\n", "err")
        self.write("Le module est en mode bootloader : remets-le en marche (débranche-le, ou installe le "
                   "firmware).\n")
        self.update_choice()

    def bl_flash(self):
        if self.busy:
            return
        ob, ba = self.bl_assets()
        remote = self.mode.get() == "ota"
        b = self.boards.get(self.board.get()) or {}
        fwa = b.get("zip") if remote else b.get("uf2")
        bla = ba.get("zip") if remote else ba.get("uf2")
        if not (ob and bla and fwa):
            return
        self.force_bl = False
        if self.bl_found and self.bl_found["otafix"] and self.otafix and \
                fw_version(self.bl_found["otafix"]) >= fw_version(self.otafix["version"]):
            self.force_bl = True
            if not messagebox.askyesno("TiltoCore", f"Le bootloader OTAFIX {self.bl_found['otafix']} est déjà "
                                       "installé et à jour. Le réinstaller quand même ?", parent=self.win):
                return
        who = f"le répéteur {self.rep['name']}" if self.rep else "le module"
        if remote:
            msg = (f"Installer le bootloader OTAFIX {self.otafix['version']} ({ob}) sur {who} PAR BLUETOOTH, "
                   f"puis le firmware {fwa['nom']} ?\n\n"
                   "1. « start ota » : le répéteur passe en mode DFU Bluetooth.\n"
                   "2. TiltoCore lit son bootloader ; s'il est déjà OTAFIX à jour, il passe directement au firmware.\n"
                   "3. Sinon il envoie SoftDevice + bootloader (environ 190 Ko). Le répéteur les installe puis "
                   "redémarre en mode DFU, sans programme.\n"
                   "4. TiltoCore envoie ensuite le firmware.\n\n"
                   "RISQUE : une coupure de courant pendant que le répéteur recopie son bootloader (quelques "
                   "secondes après l'envoi) peut le bloquer, et il faudra alors le reprendre en USB. "
                   "Le faire de préférence quand le répéteur est accessible, batterie chargée.")
        else:
            msg = (f"Installer le bootloader OTAFIX {self.otafix['version']} ({ob}) sur {who} branché en USB, "
                   f"puis le firmware {fwa['nom']} ?\n\n"
                   "1. Mets le module en mode bootloader (double appui rapide sur reset) : un lecteur apparaît.\n"
                   "2. TiltoCore lit INFO_UF2.TXT ; si OTAFIX est déjà à jour, il installe seulement le firmware.\n"
                   "3. Sinon il copie le fichier de mise à jour du bootloader ; le module le recopie puis revient "
                   "en mode bootloader (lecteur).\n"
                   "4. TiltoCore copie ensuite le firmware.\n\n"
                   "Ne débranche pas le module pendant l'opération. Les réglages du module sont gardés.")
        if not messagebox.askyesno("TiltoCore — bootloader", msg, parent=self.win, icon="warning"):
            return
        self.busy, self.cancel = True, False
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        if self.rep:
            self.btn_dfu_out.configure(state="disabled")
            self.btn_cancel.configure(state="normal" if remote else "disabled")
        threading.Thread(target=self.run_bl, args=(remote, bla, fwa), daemon=True).start()

    def fetch(self, a):
        import hashlib
        self.say(f"Téléchargement de {a['nom']}…\n")
        req = urllib.request.Request(a["url"], headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=120) as r:
            data = r.read()
        if a.get("sha256"):
            if hashlib.sha256(data).hexdigest() != a["sha256"]:
                raise RuntimeError(f"empreinte SHA-256 incorrecte pour {a['nom']} : installation annulée")
            self.say("Empreinte SHA-256 vérifiée.\n", "ok")
        return data

    def run_bl(self, remote, bla, fwa):
        ok = False
        self.bl_done = False
        try:
            bl, fw = self.fetch(bla), self.fetch(fwa)
            ok = self.run_bl_dfu(bl, fw, fwa) if remote else self.run_bl_usb(bl, fw, bla, fwa)
        except DfuCancelled:
            self.say("Annulé.\n", "err")
        except Exception as e:
            log.exception("Bootloader OTAFIX")
            self.say(f"\nÉchec : {e}\n", "err")
        finally:
            def done():
                self.busy = False
                if self.rep:
                    self.btn_cancel.configure(state="disabled")
                    self.btn_dfu_out.configure(state="normal")
                self.update_choice()
                if ok:
                    self.write(("\nBootloader OTAFIX et firmware installés" if self.bl_done else
                                "\nFirmware installé (bootloader OTAFIX déjà présent)") + ". Le module redémarre.\n",
                               "ok")
                    if self.rep and remote:
                        self.verify_later(fwa)
            self.ui(done)

    def wait_drive(self, present, timeout):
        t_end = time.time() + timeout
        while time.time() < t_end:
            if self.cancel:
                raise DfuCancelled()
            d = find_uf2_drive()
            if bool(d) == present:
                return d or True
            time.sleep(1)
        return None

    def read_info(self, drive):
        try:
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                return bootloader_info(fh.read())
        except OSError:
            return bootloader_info("")

    def copy_uf2(self, drive, name, data):
        try:
            with open(os.path.join(drive, name), "wb") as fh:
                fh.write(data)
        except OSError as e:
            if os.path.exists(drive):
                raise
            log.info("Copie UF2 %s : %s (le module a redémarré)", name, e)

    def run_bl_usb(self, bl, fw, bla, fwa):
        self.say("Mets le module en mode bootloader (double appui rapide sur reset).\n"
                 "Attente du lecteur USB du module (2 minutes max)…\n")
        drive = self.wait_drive(True, 120)
        if not drive:
            raise RuntimeError("lecteur du module introuvable (mode bootloader non détecté)")
        info = self.read_info(drive)
        self.bl_found = info
        self.say(f"Lecteur {drive} — bootloader actuel : {info['texte'] or '?'}\n")
        last = self.otafix["version"]
        if info["otafix"] and fw_version(info["otafix"]) >= fw_version(last):
            self.say(f"OTAFIX {info['otafix']} déjà installé : seulement le firmware.\n", "ok")
        else:
            self.say(f"Copie de la mise à jour du bootloader ({bla['nom']})…\n")
            self.copy_uf2(drive, bla["nom"], bl)
            self.say("Le module installe son nouveau bootloader (ne pas débrancher)…\n")
            self.wait_drive(False, 30)
            drive = self.wait_drive(True, 90)
            if not drive:
                raise RuntimeError("le module n'est pas revenu en mode bootloader : refais un double appui sur "
                                   "reset, puis installe le firmware avec « Installer ce firmware »")
            info = self.read_info(drive)
            self.bl_found = info
            self.say(f"Bootloader maintenant : {info['texte'] or '?'}\n",
                     "ok" if info["otafix"] else "err")
            self.bl_done = bool(info["otafix"])
            if not info["otafix"]:
                raise RuntimeError("le bootloader n'a pas été mis à jour (INFO_UF2.TXT ne mentionne pas OTAFIX)")
        self.say(f"Copie du firmware ({fwa['nom']})…\n")
        self.copy_uf2(drive, fwa["nom"], fw)
        return True

    def run_bl_dfu(self, bl, fw, fwa):
        w, r = self.app.worker, self.rep
        dat, img, sd, bls = dfu_package_sdbl(bl)
        fdat, fimg = dfu_package(fw)
        stop = lambda: self.cancel
        self.say("Envoi de « start ota » au répéteur…\n")
        try:
            res = w.submit(w.admin_cmd(r["key"], "start ota", r["name"], r["typ"])).result(90)
        except Exception as e:
            res = f"Erreur : {e}"
        self.say(f"Réponse : {res}\n", "err" if res.startswith("Erreur") else None)
        try:
            found = w.submit(dfu_find(120 if not res.startswith("Erreur") else 30, self.say, stop)).result(200)
        except DfuCancelled:
            self.dfu_out(w)
            raise
        if not found:
            raise RuntimeError("aucun module en mode DFU Bluetooth trouvé (PC hors de portée, ou « start ota » "
                               "refusé)")
        dev, name = found[0], found[1]
        self.say(f"Trouvé : {name or '?'} ({dev.address}).\n", "ok")
        if OTAFIX_NAME_RX.search(name or "") and not self.force_bl:
            self.bl_found = {"texte": f"nom DFU « {name} »", "otafix": "", "probable": True}
            self.say(f"Le nom « {name} » est celui du bootloader OTAFIX : il est déjà installé (sa version exacte "
                     "ne se lit qu'en USB, avec « Lire le bootloader »). Installation du firmware seulement.\n", "ok")
        else:
            self.say(f"Nom « {name} » : bootloader d'origine. Envoi SoftDevice + bootloader OTAFIX "
                     f"({len(img) // 1024} Ko)…\n")
            try:
                w.submit(dfu_legacy(dev, dat, img, self.say, cancel=stop, kind=0x03,
                                    sizes=(sd, bls, 0))).result(1800)
            except DfuCancelled:
                time.sleep(2)
                self.dfu_out(w, dev)
                raise
            self.bl_done = True
            self.say("Bootloader envoyé : le répéteur l'installe et redémarre en mode DFU (ne pas couper le "
                     "courant)…\n", "ok")
            time.sleep(15)
            found = w.submit(dfu_find(120, self.say, stop)).result(200)
            if not found:
                raise RuntimeError("le répéteur n'est pas revenu en mode DFU après le bootloader : relance "
                                   "« Installer ce firmware » (méthode à distance), ou reprends-le en USB")
            dev = found[0]
            self.bl_found = {"texte": f"nom DFU « {found[1]} »", "otafix": "", "probable": True}
            self.say(f"Revenu en mode DFU : {found[1] or '?'}\n", "ok")
        self.say(f"Envoi du firmware ({len(fimg) // 1024} Ko)…\n")
        last = None
        for essai in (1, 2):
            try:
                return w.submit(dfu_legacy(dev, fdat, fimg, self.say, cancel=stop)).result(1800)
            except DfuCancelled:
                raise
            except Exception as e:
                last = e
                if essai == 1:
                    self.say(f"Problème : {e} — nouvel essai…\n", "warn")
                    time.sleep(3)
                    again = w.submit(dfu_find(45, self.say, stop)).result(90)
                    if again:
                        dev = again[0]
        raise RuntimeError(f"firmware : {last}. Le répéteur est en mode DFU sans programme : relance "
                           "« Installer ce firmware » (méthode à distance)")

    def ask_cancel(self):
        if self.busy and messagebox.askyesno("TiltoCore", "Annuler la mise à jour ? TiltoCore fera sortir le "
                                             "répéteur du mode DFU.\n\nSi l'envoi du firmware a déjà commencé, "
                                             "l'ancien programme peut être en partie effacé : le répéteur restera "
                                             "alors en mode DFU jusqu'à une nouvelle installation.", parent=self.win):
            self.cancel = True
            self.btn_cancel.configure(state="disabled")

    def leave_dfu(self):
        if self.busy:
            return
        self.busy = True
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        self.btn_dfu_out.configure(state="disabled")
        self.write("\nRecherche d'un module en mode DFU Bluetooth (30 s)…\n")

        def run():
            try:
                self.dfu_out(self.app.worker)
            finally:
                def done():
                    self.busy = False
                    self.btn_dfu_out.configure(state="normal")
                    self.update_choice()
                self.ui(done)
        threading.Thread(target=run, daemon=True).start()

    def run_ota(self, data, a):
        """ESP32 à distance : start ota, attente du WiFi MeshCore-OTA, envoi à /update (AsyncElegantOTA)."""
        import hashlib
        import http.client
        import tempfile
        w, r = self.app.worker, self.rep
        path = os.path.join(tempfile.gettempdir(), a["nom"])
        self.say("Envoi de « start ota » au répéteur…\n")
        res = w.submit(w.admin_cmd(r["key"], "start ota", r["name"], r["typ"])).result(90)
        self.say(f"Réponse : {res}\n")
        if res.startswith("Erreur") or not re.search(r"started|ok|192\.168", res, re.I):
            raise RuntimeError("le répéteur n'a pas démarré l'OTA (connecte-toi en admin, et vérifie que c'est "
                               "bien un ESP32)")
        m = re.search(r"https?://([\d.]+)", res)
        host = m.group(1) if m else self.OTA_HOST
        self.say("\n>>> Connecte maintenant le WiFi du PC au réseau « MeshCore-OTA » (sans mot de passe).\n"
                 f"Attente de http://{host}/update (5 minutes max)…\n")
        t_end = time.time() + 300
        while True:
            try:
                c = http.client.HTTPConnection(host, 80, timeout=3)
                c.request("GET", "/update")
                rr = c.getresponse()
                rr.read()
                c.close()
                if rr.status < 500:
                    break
            except Exception:
                pass
            if time.time() > t_end:
                raise RuntimeError(f"le répéteur n'est pas joignable ({host}) : PC pas connecté à MeshCore-OTA ? "
                                   f"Le fichier est dans {path} (envoi possible à la main sur http://{host}/update)")
            time.sleep(2)
        self.say("Répéteur joignable. Envoi du firmware…\n", "ok")
        md5 = hashlib.md5(data).hexdigest()
        bnd = "----TiltoCore" + md5[:16]
        head = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"MD5\"\r\n\r\n{md5}\r\n"
                f"--{bnd}\r\nContent-Disposition: form-data; name=\"firmware\"; filename=\"firmware\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{bnd}--\r\n".encode()
        c = http.client.HTTPConnection(host, 80, timeout=120)
        c.putrequest("POST", "/update")
        c.putheader("Content-Type", f"multipart/form-data; boundary={bnd}")
        c.putheader("Content-Length", str(len(head) + len(data) + len(tail)))
        c.endheaders()
        c.send(head)
        step, last = 8192, -1
        for i in range(0, len(data), step):
            c.send(data[i:i + step])
            pct = int((i + step) * 100 / len(data))
            if pct // 5 != last:
                last = pct // 5
                self.say(f"\rEnvoi : {min(pct, 100)} %\n")
        c.send(tail)
        rr = c.getresponse()
        body = rr.read().decode("utf-8", "replace")[:200]
        c.close()
        log.info("OTA %s : HTTP %s %s", r["name"], rr.status, body)
        if rr.status != 200:
            raise RuntimeError(f"le répéteur a refusé le firmware (HTTP {rr.status} : {body}). "
                               f"Envoi possible à la main sur http://{host}/update avec {path}")
        self.say(f"Réponse du répéteur : {body or 'OK'}\n", "ok")
        return True

    def close(self):
        if self.busy and not messagebox.askyesno("TiltoCore", "Un flash est en cours. Fermer quand même la "
                                                              "fenêtre ? (le flash continue)", parent=self.win):
            return
        for k, v in list(FirmwareWindow.wins.items()):
            if v is self:
                FirmwareWindow.wins.pop(k, None)
        self.win.destroy()



class MyNodeWindow:
    """Fenêtre « Mon nœud » : infos du module connecté et console de commandes."""

    PRESETS = [   # (libellé, commande, explication)
        ("ver", "ver", "Version du firmware, date de compilation et modèle du module."),
        ("info", "info", "Résumé : nom, clé publique, réglages radio, position, région."),
        ("bat", "bat", "Tension de la batterie, pourcentage estimé et stockage utilisé."),
        ("stats", "stats", "Durée de fonctionnement, bruit de fond, dernier RSSI/SNR, "
                           "temps d'émission et nombre de paquets reçus/envoyés."),
        ("capteurs", "telemetry", "Valeurs des capteurs du module (tension, température…)."),
        ("heure", "time", "Heure du module et écart avec l'horloge du PC."),
        ("régler l'heure", "clock sync", "Règle l'horloge du module sur celle du PC. "
                                         "Utile si l'écart dépasse une minute."),
        ("annonce", "advert", "Envoie une annonce de ton nœud aux voisins directs seulement (0 saut)."),
        ("annonce flood", "floodadv", "Envoie une annonce relayée par les répéteurs dans tout le réseau. "
                                      "À utiliser avec modération."),
        ("contacts", "contacts 20", "Liste les 20 contacts mis à jour le plus récemment "
                                    "(change le nombre si besoin)."),
        ("canaux", "channels", "Liste les canaux enregistrés dans le module."),
        ("nom…", "name ", "Change le nom de ton nœud : complète avec le nouveau nom puis Entrée."),
        ("puissance…", "tx ", "Puissance d'émission en dBm : complète avec la valeur "
                              "(ex. tx 22). Demande une confirmation."),
        ("position du PC", "@pcpos", "Règle la position du module sur celle du PC (service de localisation), "
                                     "l'enregistre dans le module, envoie une annonce flood et met la carte "
                                     "MeshCore à jour. Pour une autre position : tape coords <lat> <lon>."),
        ("radio…", "radio ", "Paramètres radio : fréquence MHz, BW kHz, SF, CR. Sans valeur, affiche "
                             "les réglages actuels. Attention : de mauvais réglages coupent le nœud du réseau."),
        ("région {region}", "region {region}", "Règle la région par défaut du module sur « {region} » "
                                               "(portée des messages relayés). Demande une confirmation."),
        ("hash {hash} octets", "hash {hash}", "Identifiants de nœud sur {hash} octets dans les chemins "
                                              "(valeur utilisée par le réseau). Demande une confirmation."),
        ("redémarrer", "reboot", "Redémarre le module ; TiltoCore se reconnecte tout seul (≈ 1 min)."),
        ("cli…", "cli ", "Envoie une commande brute à la console du firmware (si elle existe)."),
        ("aide", "help", "Affiche toutes les commandes disponibles."),
    ]
    CONFIRM = {"reboot": "Redémarrer le module ?",
               "region": "Modifier la région par défaut du module ?",
               "région": "Modifier la région par défaut du module ?",
               "hash": "Modifier la taille des identifiants dans les chemins ?\n\n"
                       "Elle doit être la même que celle utilisée par le réseau.",
               "radio": "Modifier les paramètres radio ?\n\nDe mauvais réglages coupent ton nœud du réseau.",
               "tx": "Modifier la puissance d'émission ?"}

    def __init__(self, app):
        self.app = app
        self.history, self.hpos = [], 0
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Mon nœud")
        w.geometry("1000x720")
        w.protocol("WM_DELETE_WINDOW", self.close)

        top = ttk.Frame(w, padding=(8, 8, 8, 0))
        top.pack(fill="x")
        info_f = ttk.LabelFrame(top, text="Informations", padding=6)
        info_f.pack(side="left", fill="both", expand=True)
        self.info_box = ttk.Frame(info_f)
        self.info_box.pack(fill="both", expand=True, anchor="nw")
        bar = ttk.Frame(info_f)
        bar.pack(fill="x", pady=(4, 0))
        ttk.Button(bar, text="Actualiser", command=self.refresh).pack(side="left")
        ttk.Button(bar, text="Firmware…", command=lambda: FirmwareWindow.open(self.app, getattr(self, "dev", {}))
                   ).pack(side="left", padx=(6, 0))
        self.when = ttk.Label(bar, foreground="#888")
        self.when.pack(side="left", padx=8)
        qr_f = ttk.LabelFrame(top, text="Mon contact", padding=6)
        qr_f.pack(side="left", fill="y", padx=(8, 0))
        self.qr = ttk.Label(qr_f, text="")
        self.qr.pack()
        self.qr_txt = ttk.Label(qr_f, foreground="#888", justify="center",
                                text="à scanner avec\nl'appli MeshCore\npour m'ajouter\ncomme contact")
        self.qr_txt.pack()
        ttk.Button(qr_f, text="Copier le lien", command=self.copy_link).pack(pady=(4, 0))
        self.link = ""

        cf = ttk.LabelFrame(w, text="Console", padding=6)
        cf.pack(fill="both", expand=True, padx=8, pady=8)
        tf = ttk.Frame(cf)
        tf.pack(fill="both", expand=True)
        self.out = tk.Text(tf, height=12, wrap="word", font=(MONO_FONT, 10), bg="#101418", fg="#d7e0e8",
                           insertbackground="#d7e0e8", state="disabled")
        sb = ttk.Scrollbar(tf, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        self.out.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.out.tag_configure("cmd", foreground="#7fd1ff")
        self.out.tag_configure("err", foreground="#ff8a80")
        ef = ttk.Frame(cf)
        ef.pack(fill="x", pady=(6, 4))
        ttk.Label(ef, text=">", font=(MONO_FONT, 11, "bold")).pack(side="left")
        self.cmd = ttk.Entry(ef, font=(MONO_FONT, 11))
        self.cmd.pack(side="left", fill="x", expand=True, padx=4)
        self.cmd.bind("<Return>", lambda e: self.send())
        self.cmd.bind("<Up>", lambda e: self.hist(-1))
        self.cmd.bind("<Down>", lambda e: self.hist(1))
        ttk.Button(ef, text="Envoyer", command=self.send).pack(side="left")
        pf = ttk.Frame(cf)
        pf.pack(fill="x")
        subst = {"region": app.cfg.get("region_attendue", "be"), "hash": app.cfg.get("hash_octets", 2)}
        for i, (label, text, tip) in enumerate(self.PRESETS):
            b = ttk.Button(pf, text=label.format(**subst), width=14,
                           command=lambda t=text.format(**subst): self.preset(t))
            b.grid(row=i // 7, column=i % 7, padx=1, pady=1, sticky="we")
            Tooltip(b, (label.format(**subst) if text.startswith("@") else text.format(**subst).strip())
                    + f"\n{tip.format(**subst)}")
        for col in range(7):
            pf.columnconfigure(col, weight=1)
        ttk.Label(cf, foreground="#888", text="Les boutons remplissent la ligne de commande ; "
                  "complète si besoin puis Entrée. Flèches haut/bas : historique.").pack(anchor="w", pady=(4, 0))
        self.write("TiltoCore — console du nœud. Tape help pour la liste des commandes.\n")
        self.refresh()
        self.cmd.focus_set()

    def close(self):
        self.app.node_win = None
        self.win.destroy()

    # ---------------------------------------------------------- infos
    def refresh(self):
        self.when.configure(text="lecture en cours…")
        fut = self.app.worker.submit(self.app.worker.node_info())
        fut.add_done_callback(lambda f: self.app.ui_queue.put(
            ("node_info", {"info": f.result() if not f.exception() else None})))

    def show_info(self, info):
        for wdg in self.info_box.winfo_children():
            wdg.destroy()
        if not info:
            ttk.Label(self.info_box, text="Module non connecté.").grid(row=0, column=0, sticky="w")
            self.when.configure(text="")
            return
        si, dev = info.get("self") or {}, info.get("device") or {}
        self.dev = dict(dev)
        bat, core = info.get("bat") or {}, info.get("core") or {}
        rad, pk = info.get("radio") or {}, info.get("packets") or {}
        key = si.get("public_key", "")
        rows = [("Nom", si.get("name", "?")),
                ("Type", NODE_TYPES.get(si.get("adv_type"), "?")),
                ("ID / clé", f"{key[:2 * self.app.worker.nb.hb]}   {key[:16]}…" if key else "?"),
                ("Firmware", f"{dev.get('ver', '?')} (compilé le {dev.get('fw_build', '?')}), protocole "
                             f"{dev.get('fw ver', '?')}" if dev else "?"),
                ("Modèle", dev.get("model", "?") if dev else "?")]
        if bat:
            mv = bat.get("level", 0)
            b = f"{mv / 1000:.2f} V  (~{MeshWorker.battery_pct(mv)} %)"
            if bat.get("total_kb"):
                b += f"   —   stockage {bat.get('used_kb', 0)} / {bat['total_kb']} Ko"
            rows.append(("Batterie", b))
        rows.append(("Radio", f"{si.get('radio_freq', '?')} MHz, BW {si.get('radio_bw', '?')} kHz, "
                              f"SF{si.get('radio_sf', '?')}, CR{si.get('radio_cr', '?')}, "
                              f"{si.get('tx_power', '?')} dBm (max {si.get('max_tx_power', '?')})"))
        rows.append(("Position", f"{si.get('adv_lat')}, {si.get('adv_lon')}" if si.get("adv_lat") or si.get("adv_lon")
                     else "non réglée"))
        rows.append(("Région", info.get("scope") or "aucune"))
        if dev and dev.get("max_contacts"):
            rows.append(("Capacité", f"{dev.get('max_contacts')} contacts, {dev.get('max_channels')} canaux"))
        if core:
            up = int(core.get("uptime_secs", 0))
            rows.append(("En marche depuis", f"{up // 86400} j {up % 86400 // 3600} h {up % 3600 // 60} min"))
        if rad:
            rows.append(("Radio (mesures)", f"bruit {rad.get('noise_floor', '?')} dBm, dernier RSSI "
                                            f"{rad.get('last_rssi', '?')} dBm / SNR {rad.get('last_snr', '?')} dB, "
                                            f"émission {rad.get('tx_air_secs', '?')} s"))
        if pk:
            rows.append(("Paquets", f"reçus {pk.get('recv', '?')}, envoyés {pk.get('sent', '?')}"))
        t = info.get("time")
        if t and t.get("time"):
            ecart = int(t["time"] - time.time())
            rows.append(("Heure du nœud", f"{datetime.datetime.fromtimestamp(t['time']):%d/%m/%Y %H:%M:%S}"
                                          f"  (écart {ecart:+d} s{' — clock sync conseillé' if abs(ecart) > 60 else ''})"))
        tel = info.get("telemetry")
        rows.append(("Capteurs", ", ".join(lpp_text(x) for x in tel) if tel
                     else "aucun"))
        # région et hash : en rouge s'ils ne correspondent pas à la configuration
        want_reg = str(self.app.cfg.get("region_attendue", "be")).lstrip("#").lower()
        reg = (info.get("scope") or "").lstrip("#")
        rows = [r for r in rows if r[0] != "Région"]
        rows.insert(8, ("Région", (reg or "aucune") + ("" if reg.lower() == want_reg else f"   (attendu : {want_reg})"),
                        reg.lower() != want_reg))
        want_hash = int(self.app.cfg.get("hash_octets", 2) or 2)
        mode = dev.get("path_hash_mode") if dev else None
        hb = mode + 1 if isinstance(mode, int) else None
        rows.insert(9, ("Hash des chemins", (f"{hb} octet(s)" if hb else "inconnu")
                        + ("" if hb == want_hash else f"   (attendu : {want_hash})"), hb != want_hash))
        half = (len(rows) + 1) // 2
        for i, row in enumerate(rows):
            k, v = row[0], row[1]
            bad = len(row) > 2 and row[2]
            r, col = (i, 0) if i < half else (i - half, 2)
            ttk.Label(self.info_box, text=k + " :", foreground="#555").grid(
                row=r, column=col, sticky="nw", pady=1, padx=(0 if col == 0 else 14, 0))
            if k == "Position":
                pf = ttk.Frame(self.info_box)
                pf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                la, lo = si.get("adv_lat"), si.get("adv_lon")
                if la or lo:
                    lk = tk.Label(pf, text=v, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
                    lk.bind("<Button-1>", lambda e, a=la, b=lo: webbrowser.open(
                        f"https://www.openstreetmap.org/?mlat={a}&mlon={b}#map=15/{a}/{b}"))
                else:
                    lk = ttk.Label(pf, text=v)
                lk.pack(side="left")
                if key:
                    ck = tk.Label(pf, text="Carte", fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
                    ck.bind("<Button-1>", lambda e, kk=key: webbrowser.open(
                        f"https://map.meshcore.io/?public_key={kk}"))
                    ck.pack(side="left", padx=(10, 0))
                continue
            if k == "Nom":
                nf = ttk.Frame(self.info_box)
                nf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                SelLabel(nf, text=v, wraplength=220).pack(side="left")
                ttk.Button(nf, text="Renommer…", command=self.rename_dialog).pack(side="left", padx=(10, 0))
                continue
            SelLabel(self.info_box, text=v, wraplength=300, foreground="#c00000" if bad else "black",
                     font=(UI_FONT, 9, "bold" if bad else "normal")
                     ).grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
        self.when.configure(text=f"lu à {datetime.datetime.now():%H:%M:%S}")
        self.cur_name = si.get("name", "")
        self.remember_name(self.cur_name)
        if key:
            self.link = contact_url(si.get("name", ""), key, si.get("adv_type") or 1)
            if qrcode is not None:
                self.qr_img = ImageTk.PhotoImage(qr_pil(self.link, box_size=3))
                self.qr.configure(image=self.qr_img)

    def remember_name(self, name):
        """Mémorise les noms utilisés par ce module (module.json, réglage noms_utilises)."""
        if not name:
            return
        lst = self.app.cfg.setdefault("noms_utilises", [])
        if name not in lst:
            lst.append(name)
            save_config(self.app.cfg)

    def rename_dialog(self):
        """Renommer le compagnon connecté (vrai nom du module, diffusé dans ses annonces)."""
        cur = getattr(self, "cur_name", "") or ""
        known = [x for x in reversed(self.app.cfg.get("noms_utilises", [])) if x]
        d = tk.Toplevel(self.win)
        d.title("Renommer mon nœud")
        d.transient(self.win)
        d.resizable(False, False)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Nom actuel : {cur}", foreground="#555").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Nouveau nom :").grid(row=1, column=0, sticky="w", pady=(8, 2))
        var = tk.StringVar(value=cur)
        cb = ttk.Combobox(f, textvariable=var, values=known, width=40)
        cb.grid(row=1, column=1, sticky="w", padx=6, pady=(8, 2))
        ttk.Label(f, foreground="#777", wraplength=400, justify="left", text=(
            "La liste contient les noms déjà utilisés par ce module. Le nouveau nom est enregistré dans le "
            "module et diffusé dans ses prochaines annonces ; le nom Bluetooth change au prochain "
            "redémarrage du module.")).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 8))
        bf = ttk.Frame(f)
        bf.grid(row=3, column=0, columnspan=2, sticky="e")

        def ok(_e=None):
            new = var.get().strip()
            d.destroy()
            if not new or new == cur:
                return
            self.remember_name(cur)
            self.remember_name(new)
            self.preset("name " + new)
            self.send()
        ttk.Button(bf, text="Renommer", command=ok, default="active").pack(side="left", padx=4)
        ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="left")
        d.bind("<Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        cb.focus_set()
        cb.select_range(0, "end")
        d.grab_set()

    def copy_link(self):
        if self.link:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.link)

    # ---------------------------------------------------------- console
    def write(self, text, tag=None):
        self.out.configure(state="normal")
        self.out.insert("end", text, tag)
        self.out.configure(state="disabled")
        self.out.see("end")

    def preset(self, text):
        if text == "@pcpos":
            self.pc_position_apply()
            return
        self.cmd.delete(0, "end")
        self.cmd.insert(0, text)
        self.cmd.icursor("end")
        self.cmd.focus_set()

    def hist(self, step):
        if not self.history:
            return "break"
        self.hpos = max(0, min(len(self.history), self.hpos + step))
        self.cmd.delete(0, "end")
        if self.hpos < len(self.history):
            self.cmd.insert(0, self.history[self.hpos])
        return "break"

    def send(self):
        line = self.cmd.get().strip()
        if not line:
            return
        word = line.split()[0].lower()
        if word in self.CONFIRM and len(line.split()) > (0 if word == "reboot" else 1):
            if not messagebox.askyesno("TiltoCore", self.CONFIRM[word] + f"\n\n> {line}", parent=self.win):
                return
        if not self.history or self.history[-1] != line:
            self.history.append(line)
        self.hpos = len(self.history)
        self.cmd.delete(0, "end")
        self.write(f"> {line}\n", "cmd")
        fut = self.app.worker.submit(self.app.worker.console(line))

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("node_console", {"text": res, "cmd": word}))
        fut.add_done_callback(done)

    def pc_position_apply(self):
        """Position du PC → module (coords), annonce flood, puis publication sur la carte MeshCore."""
        self.write("> position du PC : localisation…\n", "cmd")

        def run():
            try:
                lat, lon = pc_position()
                err = None
            except Exception as e:
                lat = lon = None
                err = str(e)
            self.app.ui_queue.put(("call", {"fn": lambda: self._pc_pos_got(lat, lon, err)}))
        threading.Thread(target=run, daemon=True).start()

    def _pc_pos_got(self, lat, lon, err):
        if err:
            self.write(f"Erreur : {err}\n\n", "err")
            return
        lat, lon = round(lat, 5), round(lon, 5)
        if not messagebox.askyesno("TiltoCore", f"Position du PC : {lat}, {lon}\n\nL'enregistrer dans le module, "
                                   "l'annoncer à tout le réseau (annonce flood)" +
                                   (" et mettre à jour la carte MeshCore" if self.app.cfg.get("carte_publier") else "")
                                   + " ?", parent=self.win):
            self.write("Annulé.\n\n")
            return
        w = self.app.worker

        async def seq():
            out = [await w.console(f"coords {lat} {lon}")]
            if not out[0].startswith("Erreur"):
                out.append(await w.console("floodadv"))
            return out
        fut = w.submit(seq())

        def done(f):
            try:
                res = "\n".join(f.result())
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("node_console", {"text": res, "cmd": "coords"}))
            if not res.startswith("Erreur") and self.app.cfg.get("carte_publier"):
                def pub():
                    self.write("Mise à jour de la carte MeshCore…\n", "cmd")
                    self.app.map_publish_now()
                    self.win.after(8000, lambda: self.write(
                        "Carte : " + (self.app.cfg.get("carte_publier_dernier") or "?") + "\n\n"))
                self.app.ui_queue.put(("call", {"fn": lambda: self.win.after(3000, pub)}))
        fut.add_done_callback(done)

    def show_result(self, text, cmd):
        tag = "err" if text.startswith("Erreur") or "refusée" in text[:80] else None
        self.write((text or "") + "\n\n", tag)
        if cmd in ("name", "coords", "radio", "tx", "clock", "region", "hash"):
            self.refresh()


def parse_contact_link(text):
    """Lien de contact MeshCore → {"name", "key", "type"} (meshcore://contact/add?name=…&public_key=…&type=…)
    ou {"advert": octets} (carte de visite meshcore://<annonce en hexadécimal>), sinon None."""
    import urllib.parse
    t = (text or "").strip()
    if not t.lower().startswith("meshcore://"):
        return None
    rest = t[11:]
    if rest.lower().startswith("contact/add"):
        q = urllib.parse.parse_qs(urllib.parse.urlparse(t).query)
        key = re.sub(r"[^0-9a-fA-F]", "", (q.get("public_key") or q.get("key") or [""])[0]).lower()
        if len(key) != 64:
            raise ValueError("clé publique absente ou incomplète dans le lien (64 caractères attendus)")
        try:
            typ = int((q.get("type") or ["1"])[0])
        except ValueError:
            typ = 1
        return {"name": (q.get("name") or [key[:8]])[0], "key": key, "type": typ if typ in (1, 2, 3, 4) else 1}
    h = re.sub(r"\s", "", rest)
    if re.fullmatch(r"[0-9a-fA-F]{200,}", h or ""):          # annonce signée (carte de visite)
        b = bytes.fromhex(h)
        return {"advert": b, "key": b[2:34].hex(), "name": "", "type": (b[100] & 0x0F) if len(b) > 100 else 1}
    return None


def parse_channel_url(text):
    """Lien meshcore://channel/add?name=…&secret=…[&region_scope=…] -> (nom, clé, région) ou None."""
    t = text.strip()
    if not t.lower().startswith("meshcore://channel/add"):
        return None
    q = urllib.parse.parse_qs(urllib.parse.urlparse(t).query)
    name = (q.get("name") or [""])[0].strip()
    secret = (q.get("secret") or [""])[0].strip().lower()
    region = (q.get("region_scope") or [""])[0].strip()
    if not name or not re.fullmatch(r"[0-9a-f]{32}", secret):
        raise ValueError("lien incomplet : il faut un nom et une clé de 32 caractères hexadécimaux")
    return name, secret, region


class AddChannelDialog:
    """Ajouter un canal : par nom, par lien de partage, ou parmi les canaux détectés / refusés."""

    def __init__(self, app, preset="", select=None):
        self.app = app
        self.sel_det = None        # canal détecté sélectionné dans la liste
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — ajouter un canal")
        w.transient(app.root)
        w.geometry("620x440")
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Nom du canal (ex. #namur) ou lien de partage meshcore://channel/add?…").pack(anchor="w")
        self.var = tk.StringVar()
        ent = ttk.Entry(f, textvariable=self.var, font=(UI_FONT, 10))
        ent.pack(fill="x", pady=(2, 2))
        ent.bind("<Return>", lambda e: self.install())
        self.hint = ttk.Label(f, foreground="#666", text="")
        self.hint.pack(anchor="w")
        self.var.trace_add("write", lambda *a: self.update_hint())
        self.var.trace_add("write", lambda *a: self.apply_filter())
        self._picking = False

        self.list_title = ttk.Label(f, text="Canaux vus à la radio, suggestions (noms_canaux.json) et canaux "
                                            "refusés :", padding=(0, 10, 0, 2))
        self.list_title.pack(anchor="w")
        lf = ttk.Frame(f)
        lf.pack(fill="both", expand=True)
        self.lst = tk.Listbox(lf, font=(UI_FONT, 10), activestyle="none", exportselection=False,
                              selectbackground="#0078d7", selectforeground="white")
        sb = ttk.Scrollbar(lf, command=self.lst.yview)
        self.lst.configure(yscrollcommand=sb.set)
        self.lst.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.lst.bind("<<ListboxSelect>>", self.on_pick)
        self.lst.bind("<Double-1>", lambda e: self.install())

        b = ttk.Frame(f)
        b.pack(fill="x", pady=(8, 0))
        self.btn_install = ttk.Button(b, text="Installer sur le module", command=self.install, state="disabled")
        self.btn_install.pack(side="left")
        self.btn_unignore = ttk.Button(b, text="Ne plus refuser", command=self.unignore, state="disabled")
        self.btn_unignore.pack(side="left", padx=6)
        ttk.Button(b, text="Fermer", command=w.destroy).pack(side="right")
        self.fill()
        if preset:
            self.var.set(preset)
        if select:                       # canal choisi par clic droit : présélectionné
            for i, (kind, det_id, _) in enumerate(self.items):
                if det_id == select:
                    self.lst.selection_set(i)
                    self.lst.see(i)
                    self.on_pick()
                    break
        self.update_hint()
        ent.focus_set()
        ent.icursor("end")

    def fill(self):
        self.items = []
        self.lst.delete(0, "end")
        det = self.app.worker.scan.snapshot()
        ign = self.app.cfg.get("canaux_refuses", [])
        for det_id, d in sorted(det.items(), key=lambda kv: (kv[1].get("nom") is None, kv[0].lower())):
            if det_id not in ign:
                self.items.append(("det", det_id, d))
        # suggestions : noms de noms_canaux.json pas encore sur le module, ni détectés, ni refusés
        taken = {c["name"].lower() for c in self.app.visible_channels() if c.get("name")}
        taken |= {(d.get("nom") or "").lower() for d in det.values()}
        taken |= {x.lower() for x in ign}
        seen = set()
        for n in sorted(load_candidate_names(), key=lambda x: x.lower().lstrip("#")):
            low = n.lower()
            if low in taken or low in seen or low == "#public":
                continue
            seen.add(low)
            self.items.append(("sug", n, {"nom": n}))
        for det_id in ign:
            self.items.append(("ign", det_id, det.get(det_id, {})))
        self.all_items = list(self.items)
        self.render_list()

    def apply_filter(self):
        """Le texte tapé réduit la liste aux canaux qui le contiennent."""
        if self._picking or not hasattr(self, "all_items"):
            return
        self.render_list()

    def render_list(self):
        q = self.var.get().strip().lower()
        q = "" if q.startswith("meshcore:") else q.lstrip("#")
        self.lst.delete(0, "end")
        self.items = []
        for kind, det_id, d in self.all_items:
            name = d.get("nom") or (det_id if det_id.startswith("#") else f"canal inconnu ‹{det_id[5:]}›")
            if q and q not in name.lower():
                continue
            self.items.append((kind, det_id, d))
        total, shown = len(self.all_items), len(self.items)
        self.list_title.configure(text=("Canaux vus à la radio, suggestions (noms_canaux.json) et canaux refusés :"
                                        if not q else f"Canaux contenant « {q} » : {shown} sur {total}"))
        for kind, det_id, d in self.items:
            name = d.get("nom") or (det_id if det_id.startswith("#") else f"canal inconnu ‹{det_id[5:]}›")
            extra = f"{d.get('nb', 0)} msg, vu {d.get('dernier', '')[5:16]}" if d.get("nb") else ""
            what = {"det": "détecté", "ign": "refusé",
                    "sug": "suggestion, pas forcément utilisé dans ta région"}[kind]
            label = f"{name}   —   {what}" + (f" ({extra})" if extra else "")
            self.lst.insert("end", label)
            self.lst.itemconfig("end", foreground={"ign": "#888888", "sug": "#2b6c8f"}.get(kind) or
                                ("#6a3fb5" if d.get("nom") else "#b06a00"))
        if not self.items:
            self.lst.insert("end", "(aucun pour l'instant)" if not q else
                            "(aucun canal connu ne contient ce texte : il sera créé tel quel)")
            self.lst.itemconfig(0, foreground="#999999")
        mine = [c["name"] for c in self.app.visible_channels() if c.get("name") and q and q in c["name"].lower()]
        if mine:                         # déjà installé sur le module
            self.lst.insert(0, "Déjà sur le module : " + ", ".join(mine))
            self.lst.itemconfig(0, foreground="#1a7f37")
            self.items.insert(0, ("mod", "", {}))

    def on_pick(self, _e=None):
        sel = self.lst.curselection()
        if not sel or sel[0] >= len(self.items):
            self.btn_unignore.configure(state="disabled")
            self.sel_det = None
            return
        kind, det_id, d = self.items[sel[0]]
        if kind == "mod":
            self.lst.selection_clear(0, "end")
            return
        self.btn_unignore.configure(state="normal" if kind == "ign" else "disabled")
        self.sel_det = (det_id, d)
        name = d.get("nom") or (det_id if det_id.startswith("#") else "")
        self._picking = True             # choisir dans la liste ne doit pas la refiltrer
        try:
            self.var.set(name)
        finally:
            self._picking = False
        if not name:
            self.hint.configure(foreground="#a15c00", text=f"Canal inconnu ‹{d.get('hash', '?')}› : tape le nom "
                                "supposé (#…) ou colle son lien de partage")

    def update_hint(self):
        t = self.var.get().strip()
        self.btn_install.configure(state="disabled")
        try:
            is_ct = parse_contact_link(t)
        except ValueError:
            is_ct = True
        if is_ct:
            self.hint.configure(text="C'est un lien de CONTACT (message privé), pas un canal : « Installer » "
                                     "ouvrira l'ajout de contact.", foreground="#a15c00")
            self.btn_install.configure(state="normal")
            return
        try:
            r = parse_channel_url(t)
        except ValueError as e:
            self.hint.configure(text=f"Lien invalide : {e}", foreground="#c00000")
            return
        if t:
            self.btn_install.configure(state="normal")
        if r:
            name, secret, region = r
            typ = "canal #" if name.startswith("#") else "canal privé"
            self.hint.configure(foreground="#1a7f37", text=f"Lien reconnu : {typ} {name}" +
                                (f", région {region}" if region else ""))
        elif t and t.startswith("#"):
            self.hint.configure(foreground="#666", text=f"Canal # « {t.lower()} » (clé calculée à partir du nom)")
        elif t:
            self.hint.configure(foreground="#a15c00", text=f"« {t} » ne commence pas par # : "
                                                          "on te demandera s'il faut l'ajouter")
        elif self.sel_det and not self.sel_det[1].get("nom"):
            self.hint.configure(foreground="#a15c00", text=f"Canal inconnu ‹{self.sel_det[1].get('hash', '?')}› : "
                                "tape le nom supposé (#…) ou colle son lien de partage")
        else:
            self.hint.configure(text="")

    def install(self):
        t = self.var.get().strip()
        if not t:
            return
        try:
            is_ct = parse_contact_link(t)
        except ValueError:
            is_ct = True
        if is_ct:                              # un lien de CONTACT, pas de canal
            self.win.destroy()
            self.app.add_contact_dialog(t)
            return
        try:
            r = parse_channel_url(t)
        except ValueError as e:
            messagebox.showerror("TiltoCore", f"Lien invalide : {e}", parent=self.win)
            return
        if r:
            name, secret, region = r
        else:
            secret, region = None, None
            if t.startswith("#"):
                name = t.lower()
            else:
                ans = messagebox.askyesnocancel(
                    "TiltoCore", f"« {t} » ne commence pas par #.\n\n"
                    f"Oui : installer le canal # « #{t.lower()} » (le cas habituel)\n"
                    f"Non : installer « {t} » tel quel (clé calculée à partir de ce nom exact)\n"
                    "Annuler : revenir à la saisie", parent=self.win)
                if ans is None:
                    return
                name = "#" + t.lower() if ans else t
        if self.sel_det and not self.sel_det[1].get("nom") and not secret:
            d = self.sel_det[1]
            k, h = ChannelScanner.key_of(name)
            if not (h == d.get("hash") and any(ChannelScanner.mac_ok(k, mac, cr) for mac, cr in d.get("paquets", []))):
                if not messagebox.askyesno("TiltoCore", f"« {name} » ne correspond pas aux messages du canal "
                                           f"inconnu ‹{d.get('hash')}› sélectionné.\n\nInstaller quand même ce canal ?",
                                           parent=self.win):
                    return
        if any(c["name"] == name for c in self.app.visible_channels()):
            messagebox.showinfo("TiltoCore", f"{name} est déjà sur le module.", parent=self.win)
            return
        if self.app.install_channel(name, secret, region):
            self.win.destroy()

    def unignore(self):
        sel = self.lst.curselection()
        if not sel or sel[0] >= len(self.items):
            return
        kind, det_id, _ = self.items[sel[0]]
        if kind == "ign":
            self.app.cfg["canaux_refuses"].remove(det_id)
            self.app.worker.scan.refused = set(self.app.cfg["canaux_refuses"])
            save_config(self.app.cfg)
            self.app.redraw_list()
            self.fill()
            self.btn_unignore.configure(state="disabled")


def distance_km(a, b):
    """Distance à vol d'oiseau entre deux points (lat, lon), en km."""
    la1, lo1, la2, lo2 = map(math.radians, (a[0], a[1], b[0], b[1]))
    h = math.sin((la2 - la1) / 2) ** 2 + math.cos(la1) * math.cos(la2) * math.sin((lo2 - lo1) / 2) ** 2
    return 2 * 6371.0 * math.asin(math.sqrt(min(1.0, h)))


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


def reference_position(app, nodes, direct):
    """Point de départ des distances : position de mon module, sinon celle de mon répéteur.
    Renvoie ((lat, lon), libellé) ou (None, None)."""
    si = (app.worker.mc.self_info or {}) if app.worker.mc else {}
    try:
        if si.get("adv_lat") and si.get("adv_lon"):
            return (float(si["adv_lat"]), float(si["adv_lon"])), "ma position"
    except (TypeError, ValueError):
        pass

    def pos(n):
        try:
            return (float(n["lat"]), float(n["lon"])) if n.get("lat") and n.get("lon") else None
        except (TypeError, ValueError):
            return None
    want = str(app.cfg.get("mon_relais") or "").strip().lower()
    if want:
        for k, n in nodes.items():
            if pos(n) and ((n.get("nom") or "").lower() == want or (n.get("cle") or "").lower().startswith(want)):
                return pos(n), f"mon relais {n.get('nom') or want}"
    best, best_n = None, -1
    for pid, d in direct.items():
        if pid.startswith("nom:"):
            continue
        for n in nodes.values():
            if n.get("type") == 2 and (n.get("cle") or "").lower().startswith(pid.lower()) and pos(n):
                if d.get("paquets", 0) > best_n:
                    best, best_n = n, d.get("paquets", 0)
    if best:
        return pos(best), f"mon relais {best.get('nom') or '?'}"
    return None, None


def fmt_km(d):
    return (f"{d:.1f}" if d < 100 else f"{d:.0f}").replace(".", ",") + " km"


class PathWindow:
    """Chemin suivi par un message : liste des répéteurs traversés."""

    def __init__(self, app, m):
        self.app = app
        nb = app.worker.nb
        nodes, _, _, _ = nb.snapshot()
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — chemin du message")
        w.transient(app.root)
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        when = m["envoi"].strftime("%d/%m %H:%M")
        ttk.Label(f, text=f"{m['de']} — {when}", font=(UI_FONT, 10, "bold")).pack(anchor="w")
        ttk.Label(f, text=m["texte"][:120], foreground="#555", wraplength=520).pack(anchor="w", pady=(0, 8))
        cols = (("n", "#", 30), ("id", "ID", 60), ("nom", "Nœud", 240), ("type", "Type", 80),
                ("dist", "Distance", 80), ("info", "", 280))
        t = self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings",
                                     height=min(12, len(m["chemin"]) + 2))
        for cid, title, width in cols:
            t.heading(cid, text=title)
            t.column(cid, width=width, anchor="center" if cid in ("n", "id") else "w")
        t.pack(fill="both", expand=True)
        self.keys = {}

        def pos(n):
            lat, lon = (n or {}).get("lat"), (n or {}).get("lon")
            return (float(lat), float(lon)) if lat and lon else None
        src = [n for n in nodes.values() if n.get("nom") == m["de"]]
        if not any(n.get("cle") for n in src) and nb.link_name(m["de"]):   # expéditeur relié via un autre module
            nb.save(force=True)
            nodes = nb.snapshot()[0]
            src = [n for n in nodes.values() if n.get("nom") == m["de"]]
        points = [pos(src[0]) if len(src) == 1 else None]     # expéditeur, répéteurs…, mon module
        rows = [("src", ("", "", f"{m['de']}  (expéditeur)", "", ""))]
        hops = m["chemin"]
        self.hop_ids = {str(i): h for i, h in enumerate(hops, 1)}
        self.hop_names = {}
        for i, hid in enumerate(hops, 1):
            cands = [(k, n) for k, n in nodes.items() if n.get("cle", "").startswith(hid)]
            if not cands and app.worker.nb.link_prefix(hid):   # inconnu ici, connu ailleurs : relié
                app.worker.nb.save(force=True)
                nodes = app.worker.nb.snapshot()[0]
                cands = [(k, n) for k, n in nodes.items() if n.get("cle", "").startswith(hid)]
            points.append(pos(cands[0][1]) if len(cands) == 1 else None)
            if len(cands) == 1:
                k, n = cands[0]
                name, typ = n.get("nom") or k[:12], NODE_TYPES.get(n.get("type"), "")
                self.keys[str(i)] = k
            elif cands:
                name = " / ".join(sorted(n.get("nom") or k[:8] for k, n in cands))
                typ = "plusieurs nœuds possibles"
            else:
                fn = foreign_names(hid)              # inconnu ici : connu par un autre module ?
                name, typ = (" / ".join(fn[:3]), "autre module") if fn else ("(inconnu)", "")
            info = ""
            if i == len(hops):
                info = "dernier saut → ton module"
                if m.get("snr") is not None:
                    info += f" (SNR {m['snr']:g}" + (f", RSSI {m['rssi']}" if m.get("rssi") is not None else "") + ")"
            self.hop_names[str(i)] = name if name != "(inconnu)" else f"relais {hid}"
            rows.append((str(i), (i, hid, name, typ, info)))
        si = (app.worker.mc.self_info or {}) if app.worker.mc else {}
        points.append((float(si["adv_lat"]), float(si["adv_lon"]))
                      if si.get("adv_lat") and si.get("adv_lon") else None)
        rows.append(("me", ("", "", f"{app.my_name}  (ton module)", "", "")))
        # distances à vol d'oiseau entre étapes successives dont la position est connue
        # (un nœud sans position est sauté : distance depuis la dernière position connue, marquée *)
        total, last, jumped = 0.0, None, False
        for j, (iid, vals) in enumerate(rows):
            d = ""
            if points[j]:
                if last is not None:
                    seg = distance_km(points[last], points[j])
                    total += seg
                    d = fmt_km(seg) + ("*" if last != j - 1 else "")
                    jumped = jumped or last != j - 1
                last = j
            elif j > 0:
                d = "?"
            t.insert("", "end", iid=iid, values=vals[:4] + (d,) + vals[4:])
        unknown = sum(1 for p in points if not p)
        known = len(points) - unknown
        lines = []
        if known >= 2:
            lines.append(f"Distance totale du trajet : {fmt_km(total)}"
                         + (" (sans les extrémités inconnues)" if not points[0] or not points[-1] else ""))
            if jumped:
                lines.append("* depuis la dernière position connue (nœud intermédiaire sans position)")
        if points[0] and points[-1]:
            lines.append(f"Expéditeur → ton module en ligne droite : {fmt_km(distance_km(points[0], points[-1]))}")
        if not lines:
            lines.append("Distances : pas assez de positions connues (nœuds sans position publiée).")
        ttk.Label(f, text="\n".join(lines), font=(UI_FONT, 9, "bold")).pack(anchor="w", pady=(6, 0))
        t.bind("<Double-1>", self.open_node)
        t.bind("<Button-3>", self.popup)
        ttk.Label(f, foreground="#888", wraplength=560, text=(
            "Ordre : du premier répéteur (près de l'expéditeur) au dernier (près de toi). "
            "Double-clic sur un répéteur connu : sa fiche. Clic droit : émetteurs partis par ce relais "
            "(même inconnu).")).pack(anchor="w", pady=(6, 0))
        ttk.Button(f, text="Fermer", command=w.destroy).pack(anchor="e", pady=(6, 0))

    def open_node(self, _e):
        sel = self.tree.selection()
        if sel and sel[0] in self.keys:
            NodeInfoWindow(self.app, self.keys[sel[0]])

    def popup(self, e):
        iid = self.tree.identify_row(e.y)
        if iid not in self.hop_ids:
            return
        self.tree.selection_set(iid)
        mnu = tk.Menu(self.win, tearoff=0)
        if iid in self.keys:
            mnu.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, self.keys[iid]))
        rid = self.keys.get(iid) or self.hop_ids[iid]
        mnu.add_command(label="Émetteurs partis par ce relais…",
                        command=lambda: open_repeater_senders(self.app, rid, self.hop_names[iid]))
        mnu.tk_popup(e.x_root, e.y_root)


class RadioWindow:
    """Paquets radio reçus par le module, en direct, avec leur type et leur décodage."""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — paquets radio reçus")
        w.geometry("1150x560")
        w.protocol("WM_DELETE_WINDOW", self.close)
        bar = ttk.Frame(w, padding=(8, 6))
        bar.pack(fill="x")
        ttk.Label(bar, text="Type").pack(side="left")
        self.types = ["tous"] + [f"{v[0]} — {v[1]}" for v in PKT_TYPES_FR.values()]
        self.ftype = tk.StringVar(value="tous")
        cb = ttk.Combobox(bar, textvariable=self.ftype, values=self.types, state="readonly", width=34)
        cb.pack(side="left", padx=4)
        cb.bind("<<ComboboxSelected>>", lambda e: self.reload())
        ttk.Label(bar, text="Rechercher").pack(side="left", padx=(10, 0))
        self.ftext = tk.StringVar()
        en = ttk.Entry(bar, textvariable=self.ftext, width=22)
        en.pack(side="left", padx=4)
        en.bind("<KeyRelease>", lambda e: self.reload())
        self.pause = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text="Pause", variable=self.pause,
                        command=lambda: None if self.pause.get() else self.reload()).pack(side="left", padx=10)
        ttk.Button(bar, text="Effacer", command=self.clear).pack(side="left")
        self.count_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.count_var, foreground="#777").pack(side="right")

        fr = ttk.Frame(w, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("n", "#", 50), ("h", "Heure", 70), ("t", "Type", 150), ("r", "Route", 95), ("s", "Sauts", 45),
                ("snr", "SNR", 50), ("rssi", "RSSI", 50), ("o", "Octets", 50), ("d", "Décodage", 560))
        t = self.tree = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, width in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=width, anchor="w", stretch=(cid == "d"))
        t.pack(side="left", fill="both", expand=True)
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sb.pack(side="left", fill="y")
        t.configure(yscrollcommand=sb.set)
        for typ, color in ((4, "#1a6e1a"), (5, "#1d4fa0"), (2, "#7a2a9a"), (0, "#8a5a00"), (1, "#8a5a00"),
                           (3, "#777777"), (8, "#777777"), (9, "#a02020"), (7, "#8a5a00")):
            t.tag_configure(f"t{typ}", foreground=color)
        t.bind("<Double-1>", self.details)
        ttk.Label(w, foreground="#888", padding=(8, 0, 8, 6), text=(
            "Tous les paquets captés par ton module (y compris les copies relayées). Seuls les canaux connus "
            "sont déchiffrés ; les messages privés restent chiffrés. Double-clic : détail complet et "
            "paquet brut. Durée de conservation : Réglages > Archives.")).pack(anchor="w")
        self.recs = {}
        self.reload()

    def match(self, r):
        f = self.ftype.get()
        if f != "tous" and not f.startswith(r["type_nom"][0] + " "):
            return False
        q = self.ftext.get().strip().lower()
        return not q or q in r["decodage"].lower() or q in " ".join(r["chemin"]).lower()

    def decodage(self, r):
        mine = r.get("de") and r["de"] == self.app.worker.my_name
        return ("↩ TON message, relayé — " if mine else "") + r["decodage"]

    def row(self, r):
        return (r["n"], r["heure"].strftime("%H:%M:%S"), r["type_nom"][1], r["route"], r["sauts"],
                "" if r["snr"] is None else f"{r['snr']:g}", "" if r["rssi"] is None else r["rssi"],
                r["taille"], self.decodage(r))

    def add(self, r):
        if self.pause.get() or not self.match(r):
            self.update_count()
            return
        at_end = self.tree.yview()[1] >= 0.999
        iid = str(r["n"])
        self.recs[iid] = r
        self.tree.insert("", "end", iid=iid, values=self.row(r), tags=(f"t{r['type']}",))
        kids = self.tree.get_children()
        mx = self.app.worker.radio.items.maxlen
        if mx and len(kids) > mx:
            for k in kids[:len(kids) - mx]:
                self.tree.delete(k)
                self.recs.pop(k, None)
        if at_end:
            self.tree.see(iid)
        self.update_count()

    def reload(self):
        self.tree.delete(*self.tree.get_children())
        self.recs = {}
        for r in self.app.worker.radio.snapshot():
            if self.match(r):
                iid = str(r["n"])
                self.recs[iid] = r
                self.tree.insert("", "end", iid=iid, values=self.row(r), tags=(f"t{r['type']}",))
        kids = self.tree.get_children()
        if kids:
            self.tree.see(kids[-1])
        self.update_count()

    def update_count(self):
        self.count_var.set(f"{len(self.tree.get_children())} affiché(s) · {self.app.worker.radio.count} reçu(s)"
                           + ("  · EN PAUSE" if self.pause.get() else ""))

    def clear(self):
        self.app.worker.radio.clear()
        self.reload()

    def details(self, _e=None):
        sel = self.tree.selection()
        if not sel or sel[0] not in self.recs:
            return
        r = self.recs[sel[0]]
        d = tk.Toplevel(self.win)
        d.title(f"Paquet #{r['n']} — {r['type_nom'][1]}")
        d.geometry("760x520")
        txt = tk.Text(d, wrap="word", font=(MONO_FONT, 9))
        txt.pack(fill="both", expand=True)
        rl = self.app.worker.radio
        lines = [f"Reçu le      : {r['heure']:%d/%m/%Y %H:%M:%S}",
                 f"Type         : {r['type_nom'][0]} — {r['type_nom'][1]}",
                 f"Route        : {r['route']}" + (f" (région {r['region']})" if r["region"] else ""),
                 f"Réception    : SNR {r['snr']} dB, RSSI {r['rssi']} dBm, {r['taille']} octets",
                 f"Décodage     : {self.decodage(r)}",
                 f"Sauts        : {r['sauts']} (identifiants de {r['hash_size']} octet(s))"]
        for i, h in enumerate(r["chemin"], 1):
            lines.append(f"   {i:2d}. {rl.names(h)}")
        lines += ["", "Champs :"]
        for k, v in sorted(r["champs"].items()):
            lines.append(f"   {k:18s} {v}")
        lines += ["", "Paquet brut (hex) :", r["brut"]]
        txt.insert("1.0", "\n".join(lines))
        txt.configure(state="disabled")
        ttk.Button(d, text="Copier le paquet brut",
                   command=lambda: (d.clipboard_clear(), d.clipboard_append(r["brut"]))).pack(side="left", padx=6,
                                                                                            pady=6)
        ttk.Button(d, text="Fermer", command=d.destroy).pack(side="right", padx=6, pady=6)

    def close(self):
        self.app.radio_win = None
        self.win.destroy()


class SettingsWindow:
    """Réglages de TiltoCore (config.json) + à propos."""

    def __init__(self, app):
        self.app = app
        cfg = app.cfg
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — réglages")
        w.transient(app.root)
        w.resizable(False, False)
        nbk = self.nb = ttk.Notebook(w)
        nbk.pack(fill="both", expand=True, padx=8, pady=8)
        self.v = {}

        def page(title):
            f = ttk.Frame(nbk, padding=12)
            nbk.add(f, text=title)
            f.columnconfigure(1, weight=1)
            return f

        def row(f, r, label, widget, hint=""):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=4)
            if hint:
                ttk.Label(f, text=hint, foreground="#888").grid(row=r, column=2, sticky="w", padx=8)

        def combo(f, key, values, width=12):
            var = tk.StringVar(value=str(cfg.get(key, values[0])))
            self.v[key] = var
            return ttk.Combobox(f, textvariable=var, values=values, state="readonly", width=width)

        def check(f, key, text):
            var = tk.BooleanVar(value=bool(cfg.get(key, True)))
            self.v[key] = var
            return ttk.Checkbutton(f, text=text, variable=var)

        def entry(f, key, width=14, show=None):
            var = tk.StringVar(value=str(cfg.get(key, "")))
            self.v[key] = var
            return ttk.Entry(f, textvariable=var, width=width, show=show)

        def spin(f, key, lo, hi, width=6):
            var = tk.StringVar(value=str(cfg.get(key, lo)))
            self.v[key] = var
            return ttk.Spinbox(f, textvariable=var, from_=lo, to=hi, width=width)

        # ---- Affichage
        f = page("Affichage")
        row(f, 0, "Notifications", combo(f, "notifications", ["tous", "mentions", "non"]),
            "tous les messages, seulement quand on te cite, ou aucune")
        self.quand_labels = {"reduite": "fenêtre réduite", "sans_focus": "réduite ou pas active"}
        qv = tk.StringVar(value=self.quand_labels.get(cfg.get("notif_quand", "sans_focus"), "réduite ou pas active"))
        self.v["notif_quand"] = qv
        row(f, 1, "Notifier quand", ttk.Combobox(f, textvariable=qv, values=list(self.quand_labels.values()),
                                                 state="readonly", width=22),
            "« pas active » = une autre fenêtre a le focus")
        row(f, 2, "Réduire", check(f, "reduire_dans_zone_notif", "ranger près de l'horloge quand on réduit"))
        row(f, 3, "Tri des messages", check(f, "tri_envoi", "par heure d'envoi (sinon de réception)"))
        row(f, 4, "Carte des positions", combo(f, "carte", ["google", "osm"]), "osm = OpenStreetMap")
        # démarrage avec Windows : l'état réel est celui du registre (HKCU\...\Run)
        cur_cmd = autostart_get()
        cfg["demarrage_windows"] = bool(cur_cmd)
        if cur_cmd:
            cfg["demarrage_reduit"] = "--reduit" in cur_cmd
        sf = ttk.Frame(f)
        check(sf, "demarrage_windows", f"démarrer TiltoCore avec {OS_NAME if IS_WIN else 'la session'}").pack(
            side="left")
        check(sf, "demarrage_reduit", "réduit près de l'horloge" if IS_WIN else "réduit").pack(side="left", padx=12)
        row(f, 5, "Démarrage", sf, "à l'ouverture de ta session" if (IS_WIN or IS_LINUX)
            else "pas disponible sur ce système")

        # ---- Réseau
        f = page("MeshCore")
        row(f, 0, "Région attendue", entry(f, "region_attendue", 10), "en rouge dans « Mon nœud » si différente")
        row(f, 1, "Identifiants des chemins", combo(f, "hash_octets", ["1", "2", "3"], 4), "octets (redémarrage)")
        row(f, 2, "Vérifier la file du module", spin(f, "verif_messages_minutes", 0, 1440), "minutes (0 = jamais)")
        row(f, 3, "Canaux détectés", check(f, "afficher_detectes_nom", "afficher ceux dont le nom est connu (mauves)"),
            "liste principale seulement")
        row(f, 4, "", check(f, "afficher_detectes_inconnus", "afficher ceux sans nom (orange)"),
            "toujours proposés dans « + Canal # »")
        if IS_LINUX:
            row(f, 5, "Code PIN Bluetooth", entry(f, "pin_ble", 10),
                "appairage avec le module (souvent 123456) ; vide = pas d'appairage")

        # ---- Serveur TCP
        f = page("Serveur TCP")
        tcp_cb = check(f, "tcp_actif", "Activer le serveur de commandes TCP")
        tcp_cb.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        tcp_w = [spin(f, "tcp_port", 1, 65535, 7), combo(f, "tcp_ecoute", ["127.0.0.1", "0.0.0.0"], 12),
                 entry(f, "tcp_motdepasse", 18, show="•")]
        row(f, 1, "Port", tcp_w[0], "868 par défaut")
        row(f, 2, "Écoute", tcp_w[1], "0.0.0.0 = aussi les autres PC du réseau")
        row(f, 3, "Mot de passe", tcp_w[2], "vide = pas d'AUTH")

        def tcp_state(*_):
            st = "normal" if self.v["tcp_actif"].get() else "disabled"
            for wdg in tcp_w:
                try:
                    wdg.configure(state=("readonly" if isinstance(wdg, ttk.Combobox) and st == "normal" else st))
                except tk.TclError:
                    pass
        self.v["tcp_actif"].trace_add("write", tcp_state)
        tcp_state()
        ttk.Label(f, text="Appliqué dès l'enregistrement (le serveur est arrêté ou relancé).",
                  foreground="#555").grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))

        # ---- Observateur MQTT
        f = page("Observateur MQTT")
        oc = dict(OBS_DEFAULT)
        oc.update(cfg.get("observateur") or {})
        self.ov = {}

        def ovar(key, kind=str):
            var = tk.BooleanVar(value=bool(oc.get(key))) if kind is bool else tk.StringVar(value=str(oc.get(key, "")))
            self.ov[key] = var
            return var
        ttk.Checkbutton(f, text="Envoyer les paquets reçus par le module à un serveur MQTT d'analyse",
                        variable=ovar("actif", bool)).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        sf = ttk.Frame(f)
        ttk.Entry(sf, textvariable=ovar("serveur"), width=30).pack(side="left")

        def preset_on8ar():
            for k, v in {"serveur": "emqx.on8ar.eu", "port": "1883", "transport": "tcp", "tls": False,
                         "statut_retenu": True}.items():
                self.ov[k].set(v)
            self.ov["auth"].set(self.auth_labels["motdepasse"])
            if not self.ov["iata"].get().strip():
                self.ov["iata"].set("LGG")
        ttk.Button(sf, text="Préréglage ON8AR", command=preset_on8ar).pack(side="left", padx=6)
        row(f, 1, "Serveur", sf, "")
        pf = ttk.Frame(f)
        ttk.Spinbox(pf, textvariable=ovar("port"), from_=1, to=65535, width=7).pack(side="left")
        ttk.Combobox(pf, textvariable=ovar("transport"), values=["websockets", "tcp"], state="readonly",
                     width=11).pack(side="left", padx=6)
        ttk.Checkbutton(pf, text="TLS", variable=ovar("tls", bool)).pack(side="left")
        ttk.Checkbutton(pf, text="statut retenu", variable=ovar("statut_retenu", bool)).pack(side="left", padx=6)
        row(f, 2, "Port / transport", pf, "souvent 443 + websockets + TLS")
        self.auth_labels = {"jeton": "jeton signé par le module", "motdepasse": "utilisateur + mot de passe",
                            "aucune": "aucune"}
        av = tk.StringVar(value=self.auth_labels.get(oc.get("auth"), self.auth_labels["jeton"]))
        self.ov["auth"] = av
        row(f, 3, "Authentification", ttk.Combobox(f, textvariable=av, values=list(self.auth_labels.values()),
                                                   state="readonly", width=26), "")
        uf = ttk.Frame(f)
        ttk.Entry(uf, textvariable=ovar("utilisateur"), width=16).pack(side="left")
        ttk.Entry(uf, textvariable=ovar("motdepasse"), width=16, show="•").pack(side="left", padx=6)
        row(f, 4, "Utilisateur / mot de passe", uf, "seulement pour « utilisateur + mot de passe »")
        row(f, 5, "Audience du jeton", ttk.Entry(f, textvariable=ovar("audience"), width=30),
            "vide = nom du serveur")
        row(f, 6, "Code région (IATA)", ttk.Entry(f, textvariable=ovar("iata"), width=6),
            "3 lettres, demandé par l'analyseur")
        stf = ttk.Frame(f)
        stf.grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.obs_state = ttk.Label(stf, foreground="#555", text=app.worker.obs.summary())
        self.obs_state.pack(side="left")
        on8ar_url = "https://analyzer.on8ar.eu/#/observers"
        on8ar_lk = tk.Label(stf, text="voir les observateurs sur analyzer.on8ar.eu", fg="#0645ad",
                            cursor="hand2", font=(UI_FONT, 9, "underline"))
        on8ar_lk.bind("<Button-1>", lambda e: webbrowser.open(on8ar_url))

        def show_on8ar(*_):
            if "on8ar" in self.ov["serveur"].get().lower():
                on8ar_lk.pack(side="left", padx=(16, 0))
            else:
                on8ar_lk.pack_forget()
        self.ov["serveur"].trace_add("write", show_on8ar)
        show_on8ar()
        ttk.Label(f, foreground="#888", wraplength=560, justify="left", text=(
            "Seuls les paquets radio bruts sont envoyés (ce que n'importe quel récepteur capte) : les messages "
            "privés restent chiffrés. Format compatible meshcoretomqtt / CoreScope / LetsMesh : topics "
            "meshcore/{IATA}/{clé publique}/packets et …/status. Le jeton est signé par ton module : sa clé "
            "privée ne le quitte jamais. Fonctionne tant que TiltoCore est connecté au module.")).grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(6, 0))

        # ---- Archives
        f = page("Archives")
        ttk.Label(f, foreground="#555", wraplength=600, justify="left", text=(
            "Durée de conservation des données (0 = garder tout). Le nettoyage se fait automatiquement "
            "à la fréquence choisie, ou tout de suite avec le bouton.")).grid(row=0, column=0, columnspan=3,
                                                                           sticky="w", pady=(0, 6))
        rf = ttk.Frame(f)
        spin(rf, "arch_radio_max", 0, 100000, 7).pack(side="left")
        ttk.Label(rf, text="derniers, et pas plus vieux que").pack(side="left", padx=4)
        spin(rf, "arch_radio_jours", 0, 3650).pack(side="left")
        ttk.Label(rf, text="jours").pack(side="left", padx=4)
        row(f, 1, "Paquets radio", rf, "radio.json")
        row(f, 2, "Historique des messages", spin(f, "arch_historique_jours", 0, 3650),
            "jours — messages plus anciens effacés (dossier historique)")
        row(f, 3, "Voisins", spin(f, "arch_voisins_jours", 0, 3650),
            "jours — nœuds non entendus depuis oubliés")
        row(f, 4, "Canaux détectés", spin(f, "arch_detectes_jours", 0, 3650),
            "jours — canaux non revus depuis oubliés")
        row(f, 5, "Journal tiltocore.log", spin(f, "arch_journal_mo", 0, 1000),
            "Mo — au-delà, renommé en .log.1 au démarrage")
        row(f, 6, "Nettoyer tous les", spin(f, "arch_nettoyage_jours", 0, 365), "jours (0 = jamais automatiquement)")
        af = ttk.Frame(f)
        af.grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.arch_state = ttk.Label(af, foreground="#555", text=self.arch_text())
        self.arch_state.pack(side="left")

        def clean_now():
            if any(float(self.v[k].get() or 0) > 0 for k in ("arch_historique_jours",)):
                if not messagebox.askyesno("TiltoCore", "Les messages de l'historique plus anciens que la durée "
                                           "choisie seront effacés définitivement. Continuer ?", parent=self.win):
                    return
            if self.save(close=False):
                app.run_cleanup()
                self.arch_state.configure(text="Nettoyage en cours…")
        ttk.Button(af, text="Enregistrer et nettoyer maintenant", command=clean_now).pack(side="left", padx=12)

        # ---- Mises à jour
        f = page("Mises à jour")
        f.columnconfigure(0, weight=1)
        # 1. le programme lui-même
        fa = ttk.LabelFrame(f, text="  TiltoCore (le programme)  ", padding=10)
        fa.grid(row=0, column=0, sticky="we")
        fa.columnconfigure(1, weight=1)
        ttk.Label(fa, text="Version installée :").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Label(fa, text=VERSION, font=(UI_FONT, 10, "bold")).grid(row=0, column=1, sticky="w", padx=6)
        up = app.app_upd
        ttk.Label(fa, text="Dernière version :").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Label(fa, foreground="#1a7f37" if up else "#555",
                  text=(f"{up['version']} disponible — clique « ⬆ TiltoCore {up['version']} disponible » en bas "
                        f"de la fenêtre principale" if up else "pas de version plus récente connue")).grid(
            row=1, column=1, sticky="w", padx=6)
        check(fa, "maj_app_auto", "Chercher automatiquement les nouvelles versions (au démarrage puis 1 fois par "
                                  "jour)").grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Label(fa, text="Dépôt GitHub :").grid(row=3, column=0, sticky="w", pady=3)
        entry(fa, "depot_github", width=24).grid(row=3, column=1, sticky="w", padx=6)
        ttk.Button(fa, text="Rechercher une nouvelle version maintenant",
                   command=lambda: app.app_update_tick(force=True)).grid(row=4, column=0, columnspan=2,
                                                                        sticky="w", pady=(8, 4))
        ttk.Label(fa, foreground="#777", wraplength=600, justify="left", text=(
            "Une nouvelle version est proposée, jamais installée sans ton accord : « Mettre à jour et "
            "redémarrer » télécharge le zip publié sur GitHub, garde une copie de la version actuelle "
            "(dossier « sauvegardes ») et ne touche pas à tes données.")).grid(row=5, column=0, columnspan=2,
                                                                           sticky="w")
        # 2. données partagées : liste commune des canaux, table des localités
        fmaj = f
        f = page("Partage")
        f.columnconfigure(0, weight=1)
        fd = ttk.LabelFrame(f, text="  Données partagées (GitHub, carte MeshCore)  ", padding=10)
        fd.grid(row=0, column=0, sticky="we")
        fd.columnconfigure(1, weight=1)
        check(fd, "canaux_communs", "Liste commune des noms de canaux : ajouter à ma liste les noms qu'elle n'a pas "
                                    "(au démarrage puis 1 fois par jour)").grid(row=0, column=0, columnspan=2,
                                                                               sticky="w")
        ttk.Label(fd, text="Dernière synchro :").grid(row=1, column=0, sticky="w", pady=3)
        sync_lbl = ttk.Label(fd, foreground="#555", text=app.cfg.get("canaux_communs_dernier") or "jamais")
        sync_lbl.grid(row=1, column=1, sticky="w", padx=6)
        ttk.Button(fd, text="Synchroniser maintenant",
                   command=lambda: app.names_sync_now(sync_lbl)).grid(row=2, column=0, sticky="w", pady=(6, 2))
        ttk.Label(fd, foreground="#777", wraplength=600, justify="left", text=(
            "Tes noms locaux ne sont jamais retirés ; les canaux inconnus sont réessayés avec les nouveaux "
            "noms.")).grid(row=3, column=0, columnspan=2, sticky="w")
        lp = os.path.join(APP_DIR, "localites.json.gz")
        ttk.Label(fd, text="Table des localités :").grid(row=4, column=0, sticky="w", pady=(10, 3))
        loc_lbl = ttk.Label(fd, foreground="#555", text=(
            f"présente ({len(localites()[0])} localités)" if os.path.exists(lp) else "absente"))
        loc_lbl.grid(row=4, column=1, sticky="w", padx=6, pady=(10, 3))
        ttk.Button(fd, text="Retélécharger la table des localités",
                   command=lambda: app.localites_refresh(loc_lbl)).grid(row=5, column=0, columnspan=2,
                                                                       sticky="w", pady=(4, 2))
        def map_link(parent, text="map.meshcore.io"):
            lk = tk.Label(parent, text=text, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
            lk.bind("<Button-1>", lambda e: webbrowser.open("https://map.meshcore.io/"))
            return lk
        ckf = ttk.Frame(fd)
        ckf.grid(row=6, column=0, columnspan=2, sticky="w", pady=(12, 0))
        check(ckf, "cles_carte", "Clés manquantes : chercher sur la carte publique MeshCore").pack(side="left")
        map_link(ckf).pack(side="left", padx=(4, 0))
        ttk.Label(ckf, text="les nœuds connus seulement par leur nom (tous les 3 jours)").pack(side="left", padx=(4, 0))
        ttk.Label(fd, text="Dernière recherche :").grid(row=7, column=0, sticky="w", pady=3)
        map_lbl = ttk.Label(fd, foreground="#555", text=app.cfg.get("cles_carte_dernier") or "jamais")
        map_lbl.grid(row=7, column=1, sticky="w", padx=6)
        ttk.Button(fd, text="Synchroniser les clés maintenant",
                   command=lambda: app.map_keys_now(map_lbl)).grid(row=8, column=0, sticky="w", pady=(6, 2))
        ttk.Label(fd, foreground="#777", wraplength=600, justify="left", text=(
            "Lecture seule (rien n'est envoyé) ; environ 60 Mo téléchargés. Une clé n'est rattachée que si le nom "
            "correspond à un seul nœud de la carte (ou un seul à moins de 150 km). Seuls les nœuds ajoutés à la "
            "carte par leur propriétaire y figurent.")).grid(row=9, column=0, columnspan=2, sticky="w")
        # 3. publication sur la carte publique MeshCore
        fmt = ttk.Frame(f)
        ttk.Label(fmt, text=" Publier mes modules sur la carte MeshCore (").pack(side="left")
        map_link(fmt).pack(side="left")
        ttk.Label(fmt, text=") ").pack(side="left")
        fm = ttk.LabelFrame(f, labelwidget=fmt, padding=10)
        fm.grid(row=1, column=0, sticky="we", pady=(12, 0))
        fm.columnconfigure(1, weight=1)
        check(fm, "carte_publier", "Publier ce compagnon et mes répéteurs sur la carte publique (1 fois par jour)").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(fm, text="Mes répéteurs :").grid(row=1, column=0, sticky="nw", pady=3)
        reps = app.cfg.setdefault("mes_repeteurs", {})
        rl = tk.Listbox(fm, height=4, width=48, exportselection=False)
        rl.grid(row=1, column=1, sticky="w", padx=6, pady=3)
        rkeys = list(reps)
        for k in rkeys:
            rl.insert("end", f"{reps[k]}  ({k[:8]})")

        def rm_rep():
            sel = rl.curselection()
            if sel:
                k = rkeys.pop(sel[0])
                reps.pop(k, None)
                rl.delete(sel[0])
                save_config(app.cfg)
        ttk.Button(fm, text="Retirer de la liste", command=rm_rep).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(fm, text="Dernière publication :").grid(row=3, column=0, sticky="nw", pady=3)
        pub_lbl = ttk.Frame(fm)
        pub_lbl.grid(row=3, column=1, sticky="w", padx=6)
        app.render_publish(pub_lbl, app.cfg)
        ttk.Button(fm, text="Publier maintenant", command=lambda: app.map_publish_now(pub_lbl)).grid(
            row=4, column=0, sticky="w", pady=(6, 2))
        ttk.Label(fm, foreground="#777", wraplength=600, justify="left", text=(
            "Comme « Add me to the Map » de l'appli mobile : l'annonce signée de chaque module (nom, type, "
            "position, clé publique) est envoyée avec les réglages radio, la demande étant signée par ce compagnon. "
            "« Mes répéteurs » = ceux où tu t'es connecté en administrateur. La position de tes modules devient "
            "publique : vérifie-la (décoche pour ne rien publier).")).grid(row=5, column=0, columnspan=2, sticky="w")
        # 4. composants techniques (information seulement) — onglet Mises à jour
        f = fmaj
        fl = ttk.LabelFrame(f, text="  Composants techniques : Python et librairies (avancé)  ", padding=10)
        fl.grid(row=1, column=0, sticky="we", pady=(12, 0))
        ttk.Label(fl, foreground="#555", wraplength=600, justify="left", text=(
            "TiltoCore utilise des librairies Python (meshcore, bleak, pystray, pillow, qrcode, paho-mqtt) dans "
            "des versions testées. Leurs nouvelles versions sont seulement signalées, pour information : rien "
            "n'est installé, et tant que tout fonctionne il n'y a rien à faire. Les versions testées "
            "arrivent avec les mises à jour de TiltoCore.")).grid(row=0, column=0, columnspan=3, sticky="w")
        vf = ttk.Frame(fl)
        vf.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Label(vf, text="Vérifier tous les").pack(side="left")
        spin(vf, "verif_maj_jours", 0, 365).pack(side="left", padx=6)
        ttk.Label(vf, text="jours (0 = jamais)", foreground="#888").pack(side="left")
        libs = [x for x in (app.cfg.get("maj_disponibles") or [])]
        ttk.Label(fl, foreground="#777", text=(
            "Dernier résultat : " + (", ".join(f"{x['nom']} {x['installe']} → {x['dispo']}" for x in libs)
                                     if libs else "rien de nouveau") +
            (f"  ({str(app.cfg.get('derniere_verif_maj', ''))[:16]})" if app.cfg.get("derniere_verif_maj")
             else ""))).grid(row=2, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Button(fl, text="Vérifier les librairies maintenant",
                   command=lambda: app.maybe_check_updates(force=True)).grid(row=3, column=0, columnspan=3,
                                                                            sticky="w", pady=(6, 0))

        # ---- À propos
        f = page("À propos")
        ttk.Label(f, text=f"TiltoCore {VERSION}", font=(UI_FONT, 16, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(f, text="Messagerie MeshCore pour Windows et Linux : canaux, macros, observateur MQTT,\n"
                          "voisins, console du nœud et serveur de commandes TCP.",
                  justify="left").grid(row=1, column=0, sticky="w", pady=(4, 10))
        info = ttk.Frame(f)
        info.grid(row=2, column=0, sticky="w")
        ttk.Label(info, text="Auteur :", foreground="#555").grid(row=0, column=0, sticky="w")
        ttk.Label(info, text=AUTEUR).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(info, text="Un projet :", foreground="#555").grid(row=1, column=0, sticky="w")
        pj = tk.Label(info, text=PROJET_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        pj.grid(row=1, column=1, sticky="w", padx=6)
        pj.bind("<Button-1>", lambda e: app.open_url(PROJET_URL))
        ttk.Label(info, text="Licence :", foreground="#555").grid(row=2, column=0, sticky="w")
        ttk.Label(info, text=f"{LICENCE} — © 2026").grid(row=2, column=1, sticky="w", padx=6)
        lk = tk.Label(info, text=LICENCE_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        lk.grid(row=3, column=1, sticky="w", padx=6)
        lk.bind("<Button-1>", lambda e: app.open_url(LICENCE_URL))
        ttk.Label(info, text="Documentation :", foreground="#555").grid(row=4, column=0, sticky="w", pady=(4, 0))
        doc = tk.Label(info, text="LISEZMOI.txt (ouvrir)", fg="#0645ad", cursor="hand2",
                       font=(UI_FONT, 9, "underline"))
        doc.grid(row=4, column=1, sticky="w", padx=6, pady=(4, 0))
        doc.bind("<Button-1>", lambda e: self.open_doc())
        ttk.Label(f, foreground="#666", justify="left", text=(
            "Tu peux partager et adapter ce programme, en citant l'auteur, sans usage\n"
            "commercial, et en diffusant tes modifications sous la même licence.")).grid(
            row=4, column=0, sticky="w", pady=(8, 8))
        try:
            import importlib.metadata as md
            libs = ", ".join(f"{p} {md.version(p)}" for p in ("meshcore", "bleak"))
        except Exception:
            libs = ""
        ttk.Label(f, foreground="#888", text=f"Python {sys.version.split()[0]}" + (f" — {libs}" if libs else "")).grid(
            row=5, column=0, sticky="w")
        ttk.Label(f, foreground="#888", text=f"Dossier : {APP_DIR}").grid(row=6, column=0, sticky="w")
        ttk.Label(f, foreground="#888", text=f"Données du module : {DATA_DIR}"
                  + (f"  ({MODULE_INFO.get('nom', '')})" if MODULE_INFO else "")).grid(row=7, column=0, sticky="w")

        b = ttk.Frame(w, padding=(8, 0, 8, 8))
        b.pack(fill="x")
        self.msg = ttk.Label(b, foreground="#1a7f37")
        self.msg.pack(side="left")
        ttk.Button(b, text="Fermer", command=w.destroy).pack(side="right")
        ttk.Button(b, text="Enregistrer", command=self.save).pack(side="right", padx=6)

    def open_doc(self):
        path = os.path.join(APP_DIR, "LISEZMOI.txt")
        if not os.path.exists(path):
            messagebox.showinfo("TiltoCore", f"Fichier introuvable :\n{path}", parent=self.win)
            return
        try:
            if IS_WIN:
                os.startfile(path)              # Windows : éditeur associé (Bloc-notes…)
            else:
                import subprocess
                subprocess.Popen(["xdg-open" if IS_LINUX else "open", path])
        except (AttributeError, FileNotFoundError):
            webbrowser.open(path)
        except OSError:
            try:
                import subprocess
                subprocess.Popen(["notepad.exe", path])
            except Exception as e:
                messagebox.showerror("TiltoCore", f"Impossible d'ouvrir {path} : {e}", parent=self.win)

    def arch_text(self):
        last = self.app.cfg.get("arch_dernier_nettoyage") or ""
        return f"Dernier nettoyage : {last[:16]}" if last else "Aucun nettoyage effectué pour l'instant."

    def save(self, close=False):
        cfg, app = self.app.cfg, self.app
        ints = {"hash_octets", "verif_messages_minutes", "tcp_port", "verif_maj_jours", "arch_radio_max",
                "arch_radio_jours", "arch_historique_jours", "arch_voisins_jours", "arch_detectes_jours",
                "arch_journal_mo", "arch_nettoyage_jours"}
        before = {k: cfg.get(k) for k in ("hash_octets",)}
        tcp_before = {k: cfg.get(k) for k in ("tcp_actif", "tcp_port", "tcp_ecoute", "tcp_motdepasse")}
        for k, var in self.v.items():
            val = var.get()
            if k in ints:
                try:
                    val = int(str(val).strip())
                except ValueError:
                    messagebox.showerror("TiltoCore", f"Valeur invalide pour « {k} ».", parent=self.win)
                    return
            elif isinstance(val, str):
                val = val.strip()
            if k == "notif_quand":
                val = next((code for code, lbl in self.quand_labels.items() if lbl == val), "sans_focus")
            cfg[k] = val
        save_config(cfg)
        # application immédiate de ce qui peut l'être
        app.worker.poll_minutes = float(cfg.get("verif_messages_minutes") or 0)
        app.worker.radio.set_max(cfg.get("arch_radio_max", RadioLog.MAX))
        app.redraw_list()
        if app.cur and app.cur.startswith("det:") and not app.entry(app.cur):
            k = app.pick_default()
            if k:
                app.show_channel(k)
        if bool(cfg.get("tri_envoi")) != bool(app.tri_var.get()):
            app.tri_var.set(bool(cfg.get("tri_envoi")))
            app.render()
        # observateur MQTT
        oc = {}
        for k, var in self.ov.items():
            val = var.get()
            if k == "auth":
                val = next((code for code, lbl in self.auth_labels.items() if lbl == val), "jeton")
            elif k == "port":
                try:
                    val = int(str(val).strip())
                except ValueError:
                    messagebox.showerror("TiltoCore", "Port de l'observateur invalide.", parent=self.win)
                    return
            elif isinstance(val, str):
                val = val.strip()
            oc[k] = val
        oc["iata"] = oc.get("iata", "").upper()
        old_obs = dict(OBS_DEFAULT)
        old_obs.update(cfg.get("observateur") or {})
        merged = dict(old_obs)
        merged.update(oc)
        if merged != old_obs or not cfg.get("observateur"):
            cfg["observateur"] = merged
            save_config(cfg)
            app.worker.submit(app.worker.obs.apply(merged))
        if any(cfg.get(k) != v for k, v in tcp_before.items()):
            app.start_tcp()
        if IS_WIN or IS_LINUX:
            want = bool(cfg.get("demarrage_windows"))
            cmd = autostart_command(bool(cfg.get("demarrage_reduit", True)))
            if (autostart_get() or "") != (cmd if want else ""):
                try:
                    autostart_set(want, bool(cfg.get("demarrage_reduit", True)))
                except OSError as e:
                    messagebox.showerror("TiltoCore", f"Démarrage automatique impossible à régler : {e}",
                                         parent=self.win)
        restart = any(cfg.get(k) != v for k, v in before.items())
        self.msg.configure(text="Enregistré." + (" Certains changements demandent de relancer TiltoCore."
                                                 if restart else ""),
                           foreground="#a15c00" if restart else "#1a7f37")
        return True


class App:
    def __init__(self, root):
        self.root = root
        self.cfg = load_config()
        if DATA_DIR == APP_DIR and legacy_data_present() and "donnees_anciennes_adresse" not in self.cfg:
            # données d'avant la version « par module » : elles iront au module utilisé jusqu'ici
            self.cfg["donnees_anciennes_adresse"] = self.cfg.get("adresse", "")
            self.cfg["donnees_anciennes_reglages"] = {k: self.cfg[k] for k in MODULE_KEYS if k in self.cfg}
            save_config(self.cfg)
        mon_nom = self.cfg.get("mon_nom") or self.cfg.get("appareil", "").replace("MeshCore-", "", 1)
        self.store = Store(LOG_DIR)
        self.store.load(mon_nom)
        if not isinstance(self.cfg.get("lus"), dict):
            # première utilisation : l'historique existant est considéré comme lu
            self.cfg["lus"] = {}
            for m in self.store.received():
                self.cfg["lus"][m["key"]] = max(self.cfg["lus"].get(m["key"], 0), m["n"])
        self.ui_queue = queue.Queue()
        self.worker = MeshWorker(self.ui_queue, self.store)
        self.worker.nb = Neighbours(self.cfg.get("hash_octets", 2))
        self.cfg.setdefault("regions", {})
        if import_old_automations(self.cfg):
            save_config(self.cfg)
        self.worker.cfg = self.cfg
        # canaux refusés : on ne garde plus leurs messages (nettoyage de ceux enregistrés avant)
        self.worker.scan.refused = set(self.cfg.get("canaux_refuses", []))
        dropped = sum(self.worker.scan.drop_messages(d) for d in self.worker.scan.refused)
        if dropped:
            log.info("Canaux refusés : %d ancien(s) message(s)/paquet(s) effacé(s)", dropped)
        if "canaux_ignores" in self.cfg:          # ancien nom du réglage
            old = self.cfg.pop("canaux_ignores") or []
            self.cfg["canaux_refuses"] = sorted(set(self.cfg.get("canaux_refuses", [])) | set(old))
            save_config(self.cfg)
        sc = self.worker.scan
        for n in self.cfg.get("canaux_connus", []) + self.cfg.get("canaux_refuses", []):
            sc.add_candidate(n)
        for m in self.store.msgs:
            for t in HASHTAG_RE.findall(m.get("texte", "")):
                sc.add_candidate(t)
        sc.retry_unknown()
        try:
            self.worker.poll_minutes = float(self.cfg.get("verif_messages_minutes", 10) or 0)
        except (TypeError, ValueError):
            self.worker.poll_minutes = 10
        self.channels = []          # liste de dicts {idx, name, empty}
        self.my_name = mon_nom or "Moi"
        self.cur = None             # clé du canal affiché
        self.entries = []           # canaux affichés dans la liste
        self.channels_loaded = False
        self.connected = False
        self.pending_select = None
        self.new_floor = 0          # messages > ce numéro = nouveaux (surlignés)

        root.title(f"TiltoCore {VERSION}")
        root.geometry("1050x600")
        root.minsize(650, 400)

        # --- barre du haut
        top = ttk.Frame(root, padding=6)
        top.pack(fill="x")
        ttk.Label(top, text="Module :").pack(side="left")
        self.dev_var = tk.StringVar(value=self.device_label())
        ttk.Label(top, textvariable=self.dev_var, width=34, relief="sunken").pack(side="left", padx=4)
        self.conn_frame = ttk.Frame(top)          # boutons de connexion (affichés selon l'état)
        self.conn_frame.pack(side="left")
        self.btn_scan = ttk.Button(self.conn_frame, text="Rechercher…", command=self.on_scan)
        self.btn_connect = ttk.Button(self.conn_frame, text="Connecter", command=self.on_connect)
        self.btn_disconnect = ttk.Button(self.conn_frame, text="Déconnecter", command=self.on_disconnect)
        self.set_conn_buttons(False)
        ttk.Button(top, text="Macros…", command=self.open_macros).pack(side="left", padx=(8, 2))
        ttk.Button(top, text="Voisins…", command=self.open_nb).pack(side="left", padx=2)
        ttk.Button(top, text="Radio…", command=self.open_radio).pack(side="left", padx=2)
        ttk.Button(top, text="Mon nœud…", command=self.open_node).pack(side="left", padx=2)
        self.node_win = None
        self.macros_win = None
        self.nb_win = None
        self.radio_win = None
        ttk.Button(top, text="⚙ Réglages…", command=self.open_settings).pack(side="right", padx=2)
        self.settings_win = None
        self.status_var = tk.StringVar(value="Déconnecté")


        # --- barre d'état du bas
        bottombar = ttk.Frame(root, padding=(6, 0, 6, 3))
        bottombar.pack(side="bottom", fill="x")
        ttk.Label(bottombar, textvariable=self.status_var, foreground="#555").pack(side="left")
        ttk.Label(bottombar, text="   ·   ", foreground="#aaa").pack(side="left")
        self.tcp_var = tk.StringVar(value="")
        ttk.Label(bottombar, textvariable=self.tcp_var, foreground="#777").pack(side="left")
        self.obs_var = tk.StringVar(value="")
        self.obs_sep = ttk.Label(bottombar, text="   ·   ", foreground="#aaa")
        self.obs_lbl = ttk.Label(bottombar, textvariable=self.obs_var, foreground="#777")
        self.upd_var = tk.StringVar(value="")
        self.upd_label = tk.Label(bottombar, textvariable=self.upd_var, fg="#888888", cursor="hand2",
                                  font=(UI_FONT, 8, "underline"))
        self.upd_label.bind("<Button-1>", lambda e: self.show_updates())
        self.app_upd = None
        self.app_upd_var = tk.StringVar(value="")
        self.app_upd_label = tk.Label(bottombar, textvariable=self.app_upd_var, fg="#1a7f37", cursor="hand2",
                                      font=(UI_FONT, 9, "bold underline"))
        self.app_upd_label.bind("<Button-1>", lambda e: self.show_app_update())

        # --- corps
        body = ttk.PanedWindow(root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=6, pady=(0, 6))

        left = ttk.Frame(body, width=200)
        ttk.Label(left, text="Canaux").pack(anchor="w")
        self.lst = tk.Listbox(left, exportselection=False, font=(UI_FONT, 11))
        self.lst.pack(fill="both", expand=True)
        self.lst.bind("<<ListboxSelect>>", self.on_select)
        btns = ttk.Frame(left)
        btns.pack(fill="x", pady=4)
        self.btn_add = ttk.Button(btns, text="+ Canal #", command=self.on_add, state="disabled")
        self.btn_add.pack(side="left", expand=True, fill="x")
        self.btn_add_ct = ttk.Button(btns, text="+ Contact", command=self.add_contact_dialog)
        self.btn_add_ct.pack(side="left", expand=True, fill="x", padx=(4, 0))
        self.lst.bind("<Button-3>", self.on_right_click)
        self.menu = tk.Menu(self.root, tearoff=0)
        body.add(left, weight=1)

        right = ttk.Frame(body)
        head = ttk.Frame(right)
        head.pack(fill="x")
        self.title_var = tk.StringVar(value="Connecte-toi au module pour commencer")
        ttk.Label(head, textvariable=self.title_var, font=(UI_FONT, 12, "bold")).pack(side="left")
        self.tri_var = tk.BooleanVar(value=bool(self.cfg.get("tri_envoi", True)))
        ttk.Checkbutton(head, text="Trier par heure d'envoi", variable=self.tri_var,
                        command=self.on_tri).pack(side="right")
        legend = ttk.Frame(right)
        legend.pack(fill="x", pady=(0, 2))
        for txt, bg in (("reçu", "#ffffff"), ("émis", "#e3eefc"), ("nouveau", "#fff1a8")):
            tk.Label(legend, text=f" {txt} ", bg=bg, relief="solid", bd=1,
                     font=(UI_FONT, 8)).pack(side="left", padx=(0, 4))
        txt_frame = ttk.Frame(right)
        txt_frame.pack(fill="both", expand=True)
        self.txt = tk.Text(txt_frame, wrap="word", state="disabled", font=(UI_FONT, 10))
        sb = ttk.Scrollbar(txt_frame, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        sb.pack(side="right", fill="y")
        self.txt.tag_configure("time", foreground="#888")
        self.txt.tag_configure("meta", foreground="#9a9a9a", font=(UI_FONT, 8))
        self.txt.tag_configure("pv_ok", foreground="#1a7f37", font=(UI_FONT, 8))
        self.txt.tag_configure("pv_ko", foreground="#c00000", font=(UI_FONT, 8))
        self.txt.tag_configure("me", foreground="#0a5bd6", font=(UI_FONT, 10, "bold"))
        self.txt.tag_configure("sender", foreground="#1a7f37", font=(UI_FONT, 10, "bold"))
        self.txt.tag_configure("out_line", background="#e3eefc", foreground="#0b3d91")
        self.txt.tag_raise("pv_ok", "out_line")
        self.txt.tag_raise("pv_ko", "out_line")
        self.txt.tag_configure("pv_resend", foreground="#0a5bd6", underline=True, font=(UI_FONT, 8, "bold"))
        self.txt.tag_raise("pv_resend", "out_line")
        self.txt.tag_bind("pv_resend", "<Enter>", lambda e: self.txt.configure(cursor="hand2"))
        self.txt.tag_bind("pv_resend", "<Leave>", lambda e: self.txt.configure(cursor=""))
        self.txt.tag_configure("new_line", background="#fff1a8")
        self.txt.tag_configure("day", foreground="#666", justify="center",
                               font=(UI_FONT, 9, "italic"), spacing1=6, spacing3=4)
        self.txt.tag_raise("new_line")
        self.txt.tag_configure("link", foreground="#0645ad", underline=True)
        self.txt.tag_configure("chanlink", foreground="#7a2a9a", underline=True)
        self.txt.tag_bind("chanlink", "<Enter>", lambda e: self.txt.configure(cursor="hand2"))
        self.txt.tag_bind("chanlink", "<Leave>", lambda e: self.txt.configure(cursor=""))
        self.txt.tag_raise("link")
        self.txt.tag_raise("chanlink")
        self.txt.tag_bind("link", "<Enter>", lambda e: self.txt.configure(cursor="hand2"))
        self.txt.tag_bind("link", "<Leave>", lambda e: self.txt.configure(cursor=""))
        self.txt.tag_configure("hops", foreground="#3a6fb0", underline=True)
        self.txt.tag_raise("hops")
        # sélection visible aussi sur les lignes colorées (messages émis, nouveaux) et copiable
        self.txt.configure(selectbackground="#0078d7", selectforeground="white",
                           inactiveselectbackground="#0078d7", exportselection=True)
        self.txt.tag_raise("sel")
        self.msg_texts = []
        self.txt.bind("<Button-1>", lambda e: self.txt.focus_set(), add="+")
        self.txt.bind("<Control-c>", self.copy_selection)
        self.txt.bind("<Control-C>", self.copy_selection)
        self.txt.bind("<Button-3>", self.txt_menu)
        self.txt.tag_bind("hops", "<Enter>", lambda e: self.txt.configure(cursor="hand2"))
        self.txt.tag_bind("hops", "<Leave>", lambda e: self.txt.configure(cursor=""))
        self.txt.tag_bind("nick", "<Enter>", lambda e: self.txt.configure(cursor="hand2"))
        self.txt.tag_bind("nick", "<Leave>", lambda e: self.txt.configure(cursor=""))
        self.link_urls = {}

        # bandeau d'aide quand on ne peut pas émettre sur le canal affiché
        self.hint_bar = tk.Frame(right, bg="#f1ebfa")
        self.hint_var = tk.StringVar(value="")
        tk.Label(self.hint_bar, textvariable=self.hint_var, bg="#f1ebfa", fg="#4b2a85",
                 font=(UI_FONT, 9), anchor="w").pack(side="left", padx=6, pady=3)
        self.hint_link = tk.Label(self.hint_bar, text="Ajouter ce canal…", bg="#f1ebfa", fg="#0645ad",
                                  cursor="hand2", font=(UI_FONT, 9, "underline"))
        self.hint_link.bind("<Button-1>", lambda ev: self.hint_add())
        bottom = self.bottom_bar = ttk.Frame(right)
        bottom.pack(fill="x", pady=(4, 0))
        self.msg_var = tk.StringVar()
        self.entry_box = ttk.Entry(bottom, textvariable=self.msg_var, font=(UI_FONT, 11))
        self.entry_box.pack(side="left", fill="x", expand=True)
        self.entry_box.bind("<Return>", lambda e: self.on_send())
        self.count_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.count_var, width=8).pack(side="left")
        self.btn_send = ttk.Button(bottom, text="Envoyer", command=self.on_send, state="disabled")
        self.btn_send.pack(side="left")
        self.msg_var.trace_add("write", lambda *a: self.update_count())
        body.add(right, weight=4)

        root.protocol("WM_DELETE_WINDOW", self.ask_close)
        listen_for_instances(self.ui_queue)
        self.tray = Tray(self.ui_queue)
        root.bind("<Unmap>", self.on_unmap)
        root.after(50, self.initial_view)
        root.after(100, self.update_upd_label)
        root.after(20000, self.maybe_check_updates)
        root.after(15000, self.app_update_tick)
        root.after(20000, self.names_sync_tick)
        root.after(60000, self.map_keys_tick)
        root.after(90000, self.map_publish_tick)
        if not os.path.exists(os.path.join(APP_DIR, "localites.json.gz")):    # table absente : GitHub
            threading.Thread(target=fetch_data_file, args=("localites.json.gz",), daemon=True).start()
        root.after(60000, self.archive_tick)
        root.after(20000, self.link_tick)
        root.after(100, self.poll_queue)
        save_config(self.cfg)   # écrit les nouvelles options dans config.json
        self.start_tcp()
        if self.cfg.get("adresse"):
            # reprend automatiquement la dernière liaison qui a fonctionné
            root.after(300, self.on_connect)
        if "--reduit" in sys.argv:          # lancé par Windows à l'ouverture de session
            root.after(500, root.iconify)
        try:                                # dossier déplacé : remettre à jour le lancement automatique
            cur = autostart_get()
            if cur:
                good = autostart_command("--reduit" in cur)
                if cur != good:
                    autostart_set(True, "--reduit" in cur)
        except Exception:
            log.exception("Démarrage avec Windows")

    # ---------------------------------------------------------------- utils
    def device_label(self):
        if self.cfg.get("adresse"):
            return f"{self.cfg['appareil']}  ({self.cfg['adresse']})"
        return "(clique sur Rechercher…)"

    def update_count(self):
        n = len(self.msg_var.get().encode("utf-8"))
        self.count_var.set(f"{n}/140")

    def chan(self, idx):
        for c in self.channels:
            if c["idx"] == idx:
                return c
        return None

    def visible_channels(self):
        return [c for c in self.channels if not c["empty"]]

    def build_entries(self):
        """Canaux du module + canaux connus (historique) qui n'y sont plus."""
        entries, seen = [], set()
        for c in self.visible_channels():
            k = chan_key(c)
            seen.add(k)
            entries.append({"key": k, "name": c["name"] or f"Canal {c['idx']}",
                            "idx": c["idx"], "orphan": False})
        # conversations privées (les plus récentes d'abord)
        pv = dict(self.cfg.get("privees") or {})
        for k, name in self.store.keys_names().items():
            if k.startswith("pv_") and k not in pv:
                pv[k] = {"cle": k[3:], "nom": name.lstrip("✉ ").strip()}
        last = {}
        for k in pv:
            rows = self.store.channel(k)
            last[k] = max((m["recu"] for m in rows), default=datetime.datetime.min)
        for k in sorted(pv, key=lambda k: last[k], reverse=True):
            seen.add(k)
            entries.append({"key": k, "name": "✉ " + (pv[k].get("nom") or k[3:11]), "idx": None,
                            "orphan": False, "pv": pv[k].get("cle") or k[3:], "pv_nom": pv[k].get("nom") or ""})
        others = {}
        for name in self.cfg.get("canaux_connus", []):
            others.setdefault(safe_filename(name), name)
        for k, name in self.store.keys_names().items():
            if not k.startswith("pv_"):
                others.setdefault(k, name)
        for k, name in sorted(others.items(), key=lambda kv: kv[1].lower().lstrip("#")):
            if k not in seen:
                seen.add(k)
                entries.append({"key": k, "name": name, "idx": None,
                                "orphan": self.channels_loaded})
        # canaux vus à la radio mais absents du module (et non refusés)
        ignored = set(self.cfg.get("canaux_refuses", []))
        det = self.worker.scan.snapshot()
        for det_id, d in sorted(det.items(), key=lambda kv: (kv[1].get("nom") is None, kv[0].lower())):
            if det_id in ignored or (d.get("nom") and safe_filename(d["nom"]) in seen):
                continue
            if not self.cfg.get("afficher_detectes_nom", True) and d.get("nom"):
                continue
            if not self.cfg.get("afficher_detectes_inconnus", True) and not d.get("nom"):
                continue
            entries.append({"key": "det:" + det_id, "det": det_id, "idx": None, "orphan": False,
                            "name": d.get("nom") or f"Canal inconnu ‹{d['hash']}›",
                            "identified": bool(d.get("nom")), "nb": d.get("nb", 0)})
        self.entries = entries
        return entries

    def entry(self, key):
        return next((e for e in self.entries if e["key"] == key), None)

    def has_unread(self, key):
        return self.store.max_n(key) > self.cfg["lus"].get(key, 0)

    def entry_label(self, e):
        name = e["name"]
        if e.get("det"):
            return f"{name}  (détecté · {e['nb']} msg)"
        if e["orphan"]:
            name += "  (absent du module)"
        if self.has_unread(e["key"]):
            name = "● " + name
        return name

    def update_tray(self):
        unread = sum(len([m for m in self.store.received(e["key"])
                          if m["n"] > self.cfg["lus"].get(e["key"], 0)])
                     for e in self.entries)
        etat = "connecté" if self.connected else "déconnecté"
        title = f"TiltoCore — {etat}"
        if unread:
            title += f" — {unread} message(s) non lu(s)"
        self.tray.update(title, unread > 0)

    def on_unmap(self, event):
        if event.widget is self.root and self.root.state() == "iconic":
            self.root.after_idle(self.close_secondary)
        if (event.widget is self.root and self.tray.ok
                and self.cfg.get("reduire_dans_zone_notif", True)
                and self.root.state() == "iconic"):
            self.root.withdraw()

    def close_secondary(self):
        """Fenêtre principale réduite : fermer toutes les fenêtres secondaires (avec leur propre
        bouton de fermeture, pour qu'elles enregistrent ce qu'il faut, ex. une note)."""
        for top in [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel)]:
            try:
                for sub in [x for x in top.winfo_children() if isinstance(x, tk.Toplevel)]:
                    self._close_top(sub)
                self._close_top(top)
            except Exception:
                log.exception("Fermeture d'une fenêtre secondaire")

    @staticmethod
    def _close_top(top):
        if not top.winfo_exists():
            return
        cmd = top.protocol("WM_DELETE_WINDOW")
        if cmd:
            top.tk.call(cmd)
        if top.winfo_exists():
            top.destroy()

    # ------------------------------------------------ notifications
    def maybe_notify(self, n):
        """Notifie un message reçu si la fenêtre est réduite (regroupe les arrivées rapprochées)."""
        mode = str(self.cfg.get("notifications", "tous")).lower()
        if mode in ("non", "aucune", "false", "0"):
            return
        hidden = self.root.state() in ("withdrawn", "iconic")
        if not hidden:
            if self.cfg.get("notif_quand", "sans_focus") != "sans_focus":
                return
            try:
                active = self.root.focus_displayof() is not None   # une fenêtre de TiltoCore est active
            except Exception:
                active = True
            if active:
                return
        m = self.store.get(n)
        if not m or m["sortant"]:
            return
        if mode.startswith("mention") and not m["key"].startswith("pv_"):
            me = (self.my_name or "").lower()
            if not me or f"@[{me}]" not in m["texte"].lower():
                return
        self._notif_queue = getattr(self, "_notif_queue", [])
        self._notif_queue.append(m)
        if len(self._notif_queue) == 1:
            self.root.after(3000, self._flush_notifs)     # attend 3 s pour regrouper

    def _flush_notifs(self):
        q, self._notif_queue = getattr(self, "_notif_queue", []), []
        if not q:
            return
        self.notif_key = q[-1]["key"]          # canal ouvert si on clique la notification
        if len(q) == 1:
            m = q[0]
            title = f"{m['canal']} — {m['de']}"
            text = m["texte"]
        else:
            canaux = sorted({m["canal"] for m in q})
            title = f"TiltoCore — {len(q)} nouveaux messages"
            text = "\n".join(f"{m['canal']} · {m['de']} : {m['texte'][:60]}" for m in q[-4:])
            if len(canaux) > 1 and len(q) > 4:
                text += f"\n… sur {', '.join(canaux)}"
        self.tray.notify(title, text)

    def show_window(self):
        self.root.deiconify()
        self.root.state("normal")
        self.root.lift()
        # Windows refuse parfois de passer une fenêtre devant : astuce "toujours au-dessus"
        self.root.attributes("-topmost", True)
        self.root.after(300, lambda: self.root.attributes("-topmost", False))
        self.root.focus_force()

    def redraw_list(self):
        self.build_entries()
        self.update_tray()
        self.lst.delete(0, "end")
        for i, e in enumerate(self.entries):
            self.lst.insert("end", self.entry_label(e))
            if e["orphan"]:
                self.lst.itemconfig(i, foreground="#999999", selectforeground="#dddddd")
            elif e.get("det"):
                self.lst.itemconfig(i, foreground="#6a3fb5" if e["identified"] else "#b06a00")
            elif e.get("pv"):
                self.lst.itemconfig(i, foreground="#0a5bd6")
            if e["key"] == self.cur:
                self.lst.selection_set(i)
                self.lst.see(i)

    def current_key(self):
        return self.cur

    def update_buttons(self):
        e = self.entry(self.cur) if self.cur else None
        on_module = bool(e and (e["idx"] is not None or e.get("pv")))
        self.btn_send.configure(state="normal" if (self.connected and on_module) else "disabled")
        self.btn_add.configure(state="normal" if self.connected else "disabled")
        self.update_hint(e)

    def update_hint(self, e):
        """Explique pourquoi on ne peut pas émettre sur le canal affiché."""
        text, link = "", False
        if e and e.get("det"):
            text = "Canal détecté à la radio : installe-le sur le module pour pouvoir y émettre."
            link = self.connected
            if not self.connected:
                text += " (module non connecté)"
        elif e and e.get("orphan"):
            text = "Ce canal n'est plus sur le module : réinstalle-le pour pouvoir y émettre."
        if text:
            self.hint_var.set(text)
            if link:
                self.hint_link.pack(side="left", padx=(4, 6))
            else:
                self.hint_link.pack_forget()
            self.hint_bar.pack(fill="x", pady=(4, 0), before=self.bottom_bar)
        else:
            self.hint_bar.pack_forget()

    def hint_add(self):
        e = self.entry(self.cur) if self.cur else None
        if e and e.get("det"):
            AddChannelDialog(self, e["name"] if e["identified"] else "", select=e["det"])

    def mark_read(self, key):
        top = self.store.max_n(key)
        if top > self.cfg["lus"].get(key, 0):
            self.cfg["lus"][key] = top
            save_config(self.cfg)

    def render(self):
        key = self.current_key()
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.msg_texts = []
        for t in list(self.link_urls):
            self.txt.tag_delete(t)
        self.link_urls = {}
        if key and key.startswith("det:"):
            msgs = self.detected_messages(key[4:])
        elif key:
            msgs = self.store.channel(key)
        else:
            msgs = None
        if msgs is not None:
            if self.tri_var.get():
                msgs.sort(key=lambda m: (m["envoi"], m["recu"]))
            else:
                msgs.sort(key=lambda m: (m["recu"], m["envoi"]))
            msgs = msgs[-2000:]
            last_day = None
            for m in msgs:
                when = m["envoi"] if self.tri_var.get() else m["recu"]
                if when.date() != last_day:
                    last_day = when.date()
                    self.txt.insert("end", f"— {JOURS[when.weekday()]} {when:%d/%m/%Y} —\n", "day")
                start = self.txt.index("end-1c")
                self.txt.insert("end", f"{when:%H:%M} ", "time")
                if m["sortant"]:
                    self.txt.insert("end", f"{m['de']} : ", "me")
                else:
                    # nom cliquable : insère @[nom] dans la zone de saisie
                    tag = f"nk{len(self.link_urls)}"
                    self.link_urls[tag] = m["de"]
                    self.txt.insert("end", m["de"], ("sender", "nick", tag))
                    self.txt.tag_bind(tag, "<Button-1>", lambda ev, n=m["de"]: self.mention(n) or "break")
                    self.txt.tag_bind(tag, "<Button-3>", lambda ev, n=m["de"]: self.nick_menu(ev, n) or "break")
                    self.txt.insert("end", " : ", "sender")
                start = self.txt.index("end-1c")
                self.insert_rich(m["texte"])
                self.msg_texts.append((start, self.txt.index("end-1c"), m["texte"]))
                if m["sortant"] and m.get("statut"):
                    self.txt.insert("end", "   " + PV_STATUS.get(m["statut"], m["statut"]),
                                    "pv_ok" if m["statut"] == "recu" else
                                    "pv_ko" if m["statut"] in ("sans_accuse", "interrompu") else "meta")
                    if m["statut"] in ("sans_accuse", "interrompu"):
                        tag = f"rs{len(self.link_urls)}"
                        self.link_urls[tag] = m
                        self.txt.insert("end", "  ")
                        self.txt.insert("end", "↻ renvoyer", ("pv_resend", tag))
                        self.txt.tag_bind(tag, "<Button-1>",
                                          lambda ev, mm=m: self.resend(mm) or "break")
                if not m["sortant"]:
                    first = True
                    if m.get("sauts") is not None:
                        lbl = "direct" if m["sauts"] == 0 else f"{m['sauts']} saut{'s' if m['sauts'] > 1 else ''}"
                        self.txt.insert("end", "   ", "meta")
                        first = False
                        if m.get("chemin"):
                            tag = f"hp{len(self.link_urls)}"
                            self.link_urls[tag] = m
                            self.txt.insert("end", lbl, ("meta", "hops", tag))
                            self.txt.tag_bind(tag, "<Button-1>", lambda ev, mm=m: self.show_path(mm) or "break")
                        else:
                            self.txt.insert("end", lbl, "meta")
                    for part in ((f"SNR {m['snr']:g} dB" if m.get("snr") is not None else None),
                                 (f"RSSI {m['rssi']} dBm" if m.get("rssi") is not None else None)):
                        if part:
                            self.txt.insert("end", ("   " if first else " · ") + part, "meta")
                            first = False
                self.txt.insert("end", "\n")
                if m["sortant"]:
                    self.txt.tag_add("out_line", start, "end-1c")
                elif m["n"] and m["n"] > self.new_floor:
                    self.txt.tag_add("new_line", start, "end-1c")
        self.txt.configure(state="disabled")
        self.txt.see("end")

    def insert_rich(self, text):
        """Insère le texte en rendant cliquables les liens web, positions GPS et canaux #nom."""
        pos = 0
        links = [(a, b, url, False) for a, b, url in find_links(text, self.cfg.get("carte", "google"))]
        for mo in HASHTAG_RE.finditer(text):
            a, b = mo.span()
            while b > a + 1 and text[b - 1] in ".,;:!?)-":
                b -= 1
            if b - a < 3 or text[a + 1:b].isdigit() or any(a < lb and b > la for la, lb, _, _ in links):
                continue
            links.append((a, b, text[a:b], True))
        for a, b, url, is_chan in sorted(links):
            if a < pos:
                continue
            if a > pos:
                self.txt.insert("end", text[pos:a])
            tag = f"lk{len(self.link_urls)}"
            self.link_urls[tag] = url
            if is_chan:
                self.txt.insert("end", text[a:b], ("chanlink", tag))
                self.txt.tag_bind(tag, "<Button-1>", lambda e, n=url: self.goto_channel(n) or "break")
            else:
                self.txt.insert("end", text[a:b], ("link", tag))
                self.txt.tag_bind(tag, "<Button-1>", lambda e, u=url: self.open_url(u))
            pos = b
        if pos < len(text):
            self.txt.insert("end", text[pos:])

    def show_path(self, m):
        PathWindow(self, m)

    def goto_channel(self, name):
        """Clic sur un #canal cité dans un message : l'afficher s'il est installé ou détecté
        (et visible), sinon ouvrir l'ajout de canal avec ce nom."""
        low = name.lower().lstrip("#")
        self.build_entries()
        e = next((e for e in self.entries if (e.get("name") or "").lower().lstrip("#") == low
                  and (not e.get("det") or e.get("identified"))), None)
        if e:
            self.show_channel(e["key"])
            return
        if not self.connected:
            messagebox.showinfo("TiltoCore", f"Le canal {name} n'est pas installé. Connecte le module pour "
                                             "pouvoir l'ajouter.", parent=self.root)
            return
        det = next((k for k, d in self.worker.scan.snapshot().items()
                    if (d.get("nom") or "").lower().lstrip("#") == low), None)
        AddChannelDialog(self, name, select=det)

    def copy_selection(self, _e=None):
        try:
            txt = self.txt.get("sel.first", "sel.last")
        except tk.TclError:
            return "break"
        self.root.clipboard_clear()
        self.root.clipboard_append(txt)
        return "break"

    def txt_menu(self, ev):
        """Clic droit dans la conversation (hors nom d'émetteur) : copier."""
        idx = self.txt.index(f"@{ev.x},{ev.y}")
        if any(t.startswith("nk") for t in self.txt.tag_names(idx)):
            return                                  # menu propre au nom de l'émetteur
        msg = next((t for a, b, t in self.msg_texts
                    if self.txt.compare(a, "<=", idx) and self.txt.compare(idx, "<=", b)), None)
        if msg is None:                              # clic ailleurs sur la ligne du message
            line = idx.split(".")[0]
            msg = next((t for a, b, t in self.msg_texts if a.split(".")[0] == line), None)
        mnu = tk.Menu(self.root, tearoff=0)
        if self.txt.tag_ranges("sel"):
            mnu.add_command(label="Copier la sélection", command=self.copy_selection)
        if msg is not None:
            mnu.add_command(label="Copier ce message",
                            command=lambda: (self.root.clipboard_clear(), self.root.clipboard_append(msg)))
            mnu.add_command(label="Recopier dans la zone de saisie",
                            command=lambda: (self.entry_box.delete(0, "end"), self.entry_box.insert(0, msg),
                                             self.entry_box.focus_set()))
        e = self.entry(self.cur) if self.cur else None
        if e and e.get("pv"):                        # conversation privée : fiche du contact
            if mnu.index("end") is not None:
                mnu.add_separator()
            mnu.add_command(label=f"Infos sur {e['pv_nom'] or 'le contact'}… (fiche, note)",
                            command=lambda: self.contact_info(e))
        if mnu.index("end") is not None:
            mnu.tk_popup(ev.x_root, ev.y_root)
        return "break"

    def nick_menu(self, ev, name):
        mnu = tk.Menu(self.root, tearoff=0)
        mnu.add_command(label="Infos… (fiche, note)", command=lambda: node_info_by_name(self, name))
        mnu.add_command(label=f"Mentionner @[{name}]", command=lambda: self.mention(name))
        mnu.add_command(label="Message privé…", command=lambda: self.open_private_by_name(name))
        mnu.add_command(label="Relais d'où il émet le plus souvent…",
                        command=lambda: open_sender_relays(self, name))
        mnu.tk_popup(ev.x_root, ev.y_root)

    def ask_ble_pin(self, target):
        """Linux : module pas encore appairé et pas de code PIN dans les réglages."""
        from tkinter import simpledialog
        self.status_var.set("Code PIN Bluetooth nécessaire pour le premier appairage")
        pin = simpledialog.askstring(
            "TiltoCore — appairage Bluetooth",
            f"Le module {target} n'est pas encore appairé avec ce PC.\n\n"
            "Code PIN Bluetooth du module (affiché sur son écran, ou 123456 par défaut) :",
            initialvalue="123456", parent=self.root)
        pin = (pin or "").strip()
        if not pin:
            self.status_var.set("Connexion annulée (pas de code PIN)")
            return
        if not re.fullmatch(r"[0-9]{1,6}", pin):
            messagebox.showwarning("TiltoCore", "Le code PIN doit faire 1 à 6 chiffres.")
            return self.ask_ble_pin(target)
        self.cfg["pin_ble"] = pin
        save_config(self.cfg)
        log.info("Code PIN Bluetooth enregistré, nouvel essai de connexion")
        self.worker.submit(self.worker.start_auto(target))

    def contact_info(self, e):
        """Fiche du contact d'une conversation privée."""
        cle = e.get("pv") or ""
        nodes = self.worker.nb.snapshot()[0]
        k = next((k for k, n in nodes.items() if n.get("cle", "").startswith(cle[:12])), None)
        if k:
            NodeInfoWindow(self, k)
        else:
            node_info_by_name(self, e.get("pv_nom") or cle[:8])

    def resend(self, m):
        if not self.connected:
            messagebox.showinfo("TiltoCore", "Module non connecté.")
            return
        self.worker.submit(self.worker.resend_private(m))

    def add_contact_dialog(self, preset=""):
        """« + Contact » : lien meshcore://contact/add?…, carte de visite meshcore://…, ou clé publique."""
        d = tk.Toplevel(self.root)
        d.title("TiltoCore — ajouter un contact")
        d.transient(self.root)
        f = ttk.Frame(d, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=560, justify="left", text=(
            "Colle le lien du contact (meshcore://contact/add?name=…&public_key=…), sa carte de visite "
            "(meshcore://…) ou sa clé publique (64 caractères hexadécimaux) :")).pack(anchor="w")
        var = tk.StringVar(value=preset)
        ent = ttk.Entry(f, textvariable=var, width=80)
        ent.pack(fill="x", pady=(4, 2))
        nm_f = ttk.Frame(f)
        nm_f.pack(fill="x", pady=(4, 0))
        ttk.Label(nm_f, text="Nom :").pack(side="left")
        nvar = tk.StringVar()
        ttk.Entry(nm_f, textvariable=nvar, width=40).pack(side="left", padx=4)
        hint = ttk.Label(f, foreground="#555", wraplength=560, justify="left")
        hint.pack(anchor="w", pady=(6, 0))
        pv = tk.BooleanVar(value=True)
        ttk.Checkbutton(f, text="Ouvrir ensuite la conversation privée", variable=pv).pack(anchor="w", pady=(6, 0))
        st = {"info": None}

        def parse(*_):
            t = var.get().strip()
            try:
                chan = parse_channel_url(t) if t.lower().startswith("meshcore://") else None
            except ValueError:
                chan = None
            if chan:                           # un lien de CANAL : on passe à l'ajout de canal
                st["info"] = {"canal": t}
                hint.configure(text=f"C'est un lien de CANAL ({chan[0]}) : « Ajouter » ouvre l'ajout de canal.",
                               foreground="#a15c00")
                btn.configure(state="normal", text="Ajouter le canal")
                return
            btn.configure(text="Ajouter au module")
            try:
                info = parse_contact_link(t)
                if info is None and re.fullmatch(r"[0-9a-fA-F]{64}", t):
                    info = {"name": "", "key": t.lower(), "type": 1}
                if info is None and t:
                    raise ValueError("ce n'est ni un lien de contact meshcore://, ni une clé publique")
            except ValueError as e:
                st["info"] = None
                hint.configure(text=f"✖ {e}", foreground="#c00000")
                btn.configure(state="disabled")
                return
            st["info"] = info
            if not info:
                hint.configure(text="", foreground="#555")
                btn.configure(state="disabled")
                return
            if info.get("name") and not nvar.get():
                nvar.set(info["name"])
            known = self.worker.nb.nodes.get(info["key"])
            if known and not nvar.get():
                nvar.set(known.get("nom") or "")
            typ = {1: "compagnon", 2: "répéteur", 3: "room server", 4: "capteur"}.get(info.get("type"), "?")
            hint.configure(foreground="#1a7f37", text=f"✔ {typ}, clé {info['key'][:12]}…"
                                                      + (" — déjà connu de TiltoCore" if known else ""))
            btn.configure(state="normal" if self.connected else "disabled")
            if not self.connected:
                hint.configure(text=hint.cget("text") + " (module non connecté)", foreground="#a15c00")

        def ok():
            info = dict(st["info"] or {})
            if not info:
                return
            if info.get("canal"):
                d.destroy()
                AddChannelDialog(self, preset=info["canal"])
                return
            info["name"] = nvar.get().strip() or info.get("name") or info["key"][:8]
            btn.configure(state="disabled")
            hint.configure(text="Ajout au module…", foreground="#555")
            fut = self.worker.submit(self.worker.add_contact_link(info))

            def done(fu):
                try:
                    res, err = fu.result(), None
                except Exception as e:
                    res, err = None, str(e)

                def show():
                    if err:
                        try:
                            hint.configure(text=f"✖ {err}", foreground="#c00000")
                            btn.configure(state="normal")
                        except tk.TclError:
                            pass
                        return
                    try:
                        d.destroy()
                    except tk.TclError:
                        pass
                    self.status_var.set(f"Contact {info['name']} : {res}")
                    if pv.get():
                        self.open_private(info["key"], info["name"])
                self.ui_queue.put(("call", {"fn": show}))
            fut.add_done_callback(done)
        b = ttk.Frame(f)
        b.pack(anchor="w", pady=(8, 0))
        btn = ttk.Button(b, text="Ajouter au module", command=ok, state="disabled")
        btn.pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=4)
        var.trace_add("write", parse)
        ent.bind("<Return>", lambda e: ok())
        parse()
        ent.focus_set()

    def open_private(self, cle, name):
        """Ouvre (ou crée) la conversation privée avec ce nœud."""
        key = self.worker.remember_private(cle, name)
        self.redraw_list()
        self.show_channel(key)
        try:
            self.show_window()
        except Exception:
            pass

    def open_private_by_name(self, name):
        nodes = self.worker.nb.snapshot()[0]
        alias = {}
        try:
            alias = self.worker.nb.alias_map()
        except Exception:
            pass
        target = alias.get(name, name)
        cands = [n for n in nodes.values() if n.get("cle") and
                 (n.get("nom") == target or name in (n.get("anciens_noms") or []))]
        cands = [n for n in cands if n.get("type") in (None, 1, 3)] or cands
        if not cands:
            messagebox.showinfo("TiltoCore", f"Clé de {name} inconnue : impossible de lui écrire en privé.\n\n"
                                "Il faut avoir reçu au moins une de ses annonces (ou l'avoir dans les "
                                "contacts du module).")
            return
        n = max(cands, key=lambda n: n.get("derniere") or "")
        self.open_private(n["cle"], n.get("nom") or name)

    def mention(self, name):
        """Ajoute @[nom] dans la zone de saisie, à l'endroit du curseur."""
        if not name or name == "?":
            return
        box = self.entry_box
        pos = box.index("insert")
        before = box.get()[:pos]
        txt = ("" if not before or before.endswith(" ") else " ") + f"@[{name}] "
        box.insert(pos, txt)
        end = pos + len(txt)

        def focus():
            # après le traitement du clic par la zone des messages (qui reprend le focus)
            box.focus_force()
            box.icursor(end)
            box.selection_clear()
            box.xview_moveto(1.0)
        self.root.after(1, focus)
        self.root.after(60, focus)

    def open_url(self, url):
        log.info("Ouverture %s", url)
        try:
            webbrowser.open(url, new=2)
        except Exception:
            log.exception("Navigateur")

    def detected_messages(self, det_id):
        d = self.worker.scan.snapshot().get(det_id) or {}
        out = []
        for j in d.get("messages", []):
            envoi = _pdt(j.get("date_envoi", ""))
            if envoi:
                out.append({"n": None, "key": "det:" + det_id, "envoi": envoi,
                            "recu": _pdt(j.get("date_reception", "")) or envoi, "sortant": False,
                            "de": j.get("expediteur", "?"), "texte": j.get("texte", ""),
                            "snr": j.get("snr"), "rssi": j.get("rssi"), "sauts": j.get("sauts"),
                            "chemin": j.get("chemin")})
        return out

    def show_channel(self, key):
        self.build_entries()
        e = self.entry(key)
        if e is None:
            return
        self.cur = key
        if e.get("det"):
            self.title_var.set(e["name"] + ("  — détecté à la radio, pas sur le module" if e["identified"]
                                            else "  — canal privé ou nom inconnu (clic droit pour le configurer)"))
        elif e.get("pv"):
            self.title_var.set(e["name"] + "  — conversation privée")
        else:
            self.title_var.set(e["name"] + ("  (absent du module)" if e["orphan"] else ""))
        self.new_floor = self.cfg["lus"].get(key, 0)
        if self.cfg.get("canal") != key:
            self.cfg["canal"] = key
            save_config(self.cfg)
        self.mark_read(key)
        self.render()
        self.redraw_list()
        self.update_buttons()
        self.entry_box.focus_set()

    def pick_default(self):
        ents = self.build_entries()
        if not ents:
            return None
        for k in (self.pending_select, self.cur, self.cfg.get("canal")):
            if k and self.entry(k):
                return k
        return next((e["key"] for e in ents if not e["orphan"]), ents[0]["key"])

    def initial_view(self):
        """Affiche l'historique dès le lancement, avant même la connexion."""
        k = self.pick_default()
        if k:
            self.show_channel(k)
        else:
            self.redraw_list()

    def on_tri(self):
        self.cfg["tri_envoi"] = bool(self.tri_var.get())
        save_config(self.cfg)
        self.render()

    def set_conn_buttons(self, auto_on):
        """Connecté (ou en cours de connexion) : seul « Déconnecter » est affiché."""
        for b in (self.btn_scan, self.btn_connect, self.btn_disconnect):
            b.pack_forget()
        shown = (self.btn_disconnect,) if auto_on else (self.btn_scan, self.btn_connect)
        for b in shown:
            b.configure(state="normal")
            b.pack(side="left", padx=2)

    # ------------------------------------------------------------ actions
    def on_scan(self):
        self.btn_scan.configure(state="disabled")
        self.btn_connect.configure(state="disabled")
        self.worker.submit(self.worker.ble_scan())

    def choose_device(self, found):
        if not self.worker.want:
            self.btn_scan.configure(state="normal")
            self.btn_connect.configure(state="normal")
        if found is None:          # recherche impossible : le message d'erreur est déjà affiché
            return
        likely = [f for f in found if f.get("type", "meshcore") != "autre"]
        if not found:
            messagebox.showwarning("TiltoCore",
                                   "Aucun appareil Bluetooth trouvé.\n\n"
                                   "- Vérifie que le module est allumé et proche du PC.\n"
                                   "- Déconnecte-le du téléphone (coupe le Bluetooth du téléphone) : "
                                   "un module déjà connecté n'est plus visible.\n"
                                   "- Vérifie que le Bluetooth du PC est activé.")
            return
        win = tk.Toplevel(self.root)
        win.title("Choisir le module")
        win.transient(self.root)
        win.grab_set()
        head = ttk.Label(win, padding=6, justify="left", wraplength=520)
        head.pack(anchor="w")
        lb = tk.Listbox(win, width=72, height=10, font=(UI_FONT, 10))
        lb.pack(fill="both", expand=True, padx=6)
        show_all = tk.BooleanVar(value=not likely)
        shown = []
        tags = {"meshcore": "", "uart": "  (service MeshCore)", "puce": "  (nom de puce : MeshCore ?)",
                "autre": ""}

        def fill(*_):
            lst = found if show_all.get() else likely
            shown[:] = sorted(lst, key=lambda x: (x.get("type") == "autre", -(x["rssi"] or -999)))
            lb.delete(0, "end")
            for f in shown:
                lb.insert("end", f"{f['nom'] or '(sans nom)'}{tags.get(f.get('type'), '')}   "
                                 f"[{f['adresse']}]   signal {f['rssi']} dBm")
                if f.get("type") == "autre":
                    lb.itemconfig("end", foreground="#888888")
            if shown:
                lb.selection_set(0)
            head.configure(text=("Modules MeshCore possibles :" if likely and not show_all.get() else
                                 "Aucun appareil nommé « MeshCore » : un module dont le nom Bluetooth n'a pas "
                                 "été réglé peut s'afficher sous un autre nom (souvent « ESP32 »). Choisis-le "
                                 "dans la liste ; si ce n'est pas un module MeshCore, la connexion échouera "
                                 "simplement." if not likely else
                                 "Tous les appareils Bluetooth à portée (en gris : sans lien apparent avec "
                                 "MeshCore) :"))
        ttk.Checkbutton(win, text="Afficher tous les appareils Bluetooth", variable=show_all,
                        command=fill).pack(anchor="w", padx=6, pady=(4, 0))
        fill()

        def ok(*_):
            sel = lb.curselection()
            if sel:
                f = shown[sel[0]]
                self.cfg["appareil"] = f["nom"] or f["adresse"]
                self.cfg["adresse"] = f["adresse"]
                save_config(self.cfg)
                self.dev_var.set(self.device_label())
            win.destroy()
            if sel:
                self.on_connect()

        lb.bind("<Double-Button-1>", ok)
        ttk.Button(win, text="Connecter", command=ok).pack(pady=6)

    def on_connect(self):
        target = self.cfg.get("adresse")
        if not target:
            self.on_scan()
            return
        self.worker.submit(self.worker.start_auto(target))

    def on_disconnect(self):
        self.worker.submit(self.worker.stop_auto())

    def on_select(self, _evt):
        sel = self.lst.curselection()
        if sel and sel[0] < len(self.entries):
            k = self.entries[sel[0]]["key"]
            if k != self.cur:
                self.show_channel(k)

    def on_right_click(self, event):
        i = self.lst.nearest(event.y)
        if i < 0 or i >= len(self.entries):
            return
        e = self.entries[i]
        self.show_channel(e["key"])
        self.menu.delete(0, "end")
        if e.get("det"):
            self.menu.add_command(label="Ajouter…", command=lambda: AddChannelDialog(
                self, e["name"] if e["identified"] else "", select=e["det"]))
            self.menu.add_command(label="Infos…", command=lambda: DetectedInfoWindow(self, e))
            self.menu.add_separator()
            self.menu.add_command(label="Ignorer (reviendra au prochain message)",
                                  command=lambda: self.ignore(e))
            self.menu.add_command(label="Refuser (ne plus le proposer)", command=lambda: self.refuse(e))
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
            return
        if e.get("pv"):
            self.menu.add_command(label="Infos sur le contact…", command=lambda: self.contact_info(e))
            self.menu.add_separator()
            self.menu.add_command(label="Fermer la conversation (archiver l'historique)",
                                  command=lambda: self.forget(e))
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
            return
        self.menu.add_command(label="Infos…", command=lambda: InfoWindow(self, e))
        self.menu.add_separator()
        if e["idx"] is None:
            can_restore = self.connected and e["name"].startswith("#")
            self.menu.add_command(label="Remettre sur le module", command=lambda: self.restore(e),
                                  state="normal" if can_restore else "disabled")
            self.menu.add_command(label="Retirer du logiciel (archiver l'historique)",
                                  command=lambda: self.forget(e))
        else:
            self.menu.add_command(label="Supprimer du module", command=self.on_del,
                                  state="normal" if self.connected else "disabled")
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            self.menu.grab_release()

    def install_detected(self, e):
        self.install_channel(e["name"])

    def install_channel(self, name, secret_hex=None, region=None):
        """Installe un canal sur le module (nom #…, ou nom + clé d'un lien de partage)."""
        if not self.connected:
            messagebox.showinfo("TiltoCore", "Le module n'est pas connecté.")
            return False
        slot = self.free_slot()
        if slot is None:
            messagebox.showwarning("TiltoCore", "Plus d'emplacement de canal libre sur le module.")
            return False
        key = safe_filename(name)
        # reprend dans l'historique les messages vus pendant la détection
        d = self.worker.scan.snapshot().get(name)
        if d:
            for j in d.get("messages", []):
                envoi = _pdt(j.get("date_envoi", ""))
                if envoi:
                    self.store.add(key, name, envoi, _pdt(j.get("date_reception", "")) or envoi, False,
                                   j.get("expediteur", "?"), j.get("texte", ""), j.get("snr"), j.get("sauts"),
                                   j.get("chemin"), j.get("rssi"))
            self.cfg["lus"][key] = self.store.max_n(key)
        ign = self.cfg.get("canaux_refuses", [])
        if name in ign:
            ign.remove(name)
        if region:
            self.cfg.setdefault("regions", {})[key] = region
        save_config(self.cfg)
        self.pending_select = key
        derived = hashlib.sha256(name.encode("utf-8")).digest()[:16].hex()
        if secret_hex and secret_hex.lower() != derived:
            self.worker.submit(self.worker.add_channel_secret(name, slot, secret_hex))
        else:
            self.worker.submit(self.worker.add_channel(name, slot))
        return True

    def identify(self, e):
        name = simpledialog.askstring("Identifier le canal",
                                      f"{e['name']} : nom supposé du canal (ex. #namur) ?\n"
                                      "TiltoCore vérifie s'il correspond aux messages reçus.",
                                      parent=self.root)
        if not name:
            return
        if self.worker.scan.try_name(e["det"], name):
            n = name if name.startswith("#") else "#" + name
            messagebox.showinfo("TiltoCore", f"Trouvé : c'est bien {n}. Ses messages sont maintenant lisibles.")
            self.cur = "det:" + n
            self.redraw_list()
            self.show_channel(self.cur)
        else:
            messagebox.showinfo("TiltoCore", "Ce n'est pas ce nom-là (ou c'est un canal privé, "
                                             "qu'on ne peut installer qu'avec son lien).")

    def ignore(self, e):
        """Retire le canal détecté de la liste sans rien mémoriser."""
        self.worker.scan.forget(e["det"])
        self._after_remove(e)

    def refuse(self, e):
        """Ajoute le canal à la liste des refusés : il n'est plus proposé et ses messages sont effacés."""
        ref = self.cfg.setdefault("canaux_refuses", [])
        if e["det"] not in ref:
            ref.append(e["det"])
        save_config(self.cfg)
        self.worker.scan.refused = set(ref)
        n = self.worker.scan.drop_messages(e["det"])
        log.info("Canal %s refusé : %d message(s)/paquet(s) effacé(s)", e["name"], n)
        self._after_remove(e)

    def _after_remove(self, e):
        if self.cur == e["key"]:
            self.cur = None
        self.redraw_list()
        k = self.pick_default()
        if k:
            self.show_channel(k)

    def free_slot(self):
        free = [c["idx"] for c in self.channels if c["empty"] and c["idx"] != 0]
        return free[0] if free else None

    def restore(self, e):
        if not e["name"].startswith("#"):
            messagebox.showinfo("TiltoCore", "Seuls les canaux # peuvent être remis automatiquement "
                                             "(la clé des canaux privés n'est pas connue).")
            return
        slot = self.free_slot()
        if slot is None:
            messagebox.showwarning("TiltoCore", "Plus d'emplacement de canal libre sur le module.")
            return
        self.pending_select = e["key"]
        self.worker.submit(self.worker.add_channel(e["name"], slot))

    def forget(self, e):
        if not messagebox.askyesno("TiltoCore",
                                   f"Retirer {e['name']} du logiciel ?\n\n"
                                   "Son historique sera déplacé dans historique\\archive "
                                   "(rien n'est effacé)."):
            return
        try:
            self.store.archive(e["key"])
        except Exception as ex:
            log.exception("Archivage")
            messagebox.showerror("TiltoCore", f"Archivage impossible : {ex}")
            return
        self.cfg["canaux_connus"] = [n for n in self.cfg.get("canaux_connus", [])
                                     if safe_filename(n) != e["key"]]
        (self.cfg.get("privees") or {}).pop(e["key"], None)
        self.cfg["lus"].pop(e["key"], None)
        if self.cfg.get("canal") == e["key"]:
            self.cfg["canal"] = ""
        save_config(self.cfg)
        self.cur = None
        self.redraw_list()
        k = self.pick_default()
        if k:
            self.show_channel(k)
        else:
            self.title_var.set("")
            self.render()

    def on_add(self):
        AddChannelDialog(self)

    def on_del(self):
        e = self.entry(self.cur) if self.cur else None
        if not e or e["idx"] is None:
            return
        if e["idx"] == 0:
            messagebox.showinfo("TiltoCore", "Le canal 0 (Public) ne peut pas être supprimé ici.")
            return
        if not messagebox.askyesno("TiltoCore", f"Retirer {e['name']} du module ?\n\n"
                                                "Son historique reste dans le logiciel "
                                                "(affiché en gris, « absent du module »)."):
            return
        self.worker.submit(self.worker.remove_channel(e["idx"]))

    def on_send(self):
        text = self.msg_var.get().strip()
        e = self.entry(self.cur) if self.cur else None
        if not text or not e or not self.connected:
            return
        if e.get("pv"):
            if len(text.encode("utf-8")) > 150 and not messagebox.askyesno(
                    "TiltoCore", "Message long (> 150 octets), il risque d'être tronqué. Envoyer quand même ?"):
                return
            self.msg_var.set("")
            self.worker.submit(self.worker.send_private(e["pv"], e["pv_nom"], text))
            return
        if e["idx"] is None:
            return
        if len(text.encode("utf-8")) > 140:
            if not messagebox.askyesno("TiltoCore",
                                       "Message long (> 140 octets), il risque d'être tronqué. Envoyer quand même ?"):
                return
        self.msg_var.set("")
        self.worker.submit(self.worker.send(e["idx"], text))

    # ------------------------------------------------ mises à jour
    def update_upd_label(self):
        found = [f for f in (self.cfg.get("maj_disponibles") or []) if f.get("nom") != "python"]
        if found != (self.cfg.get("maj_disponibles") or []):
            self.cfg["maj_disponibles"] = found
            save_config(self.cfg)
        if found:
            self.upd_var.set(f"ℹ librairies : {len(found)} nouvelle(s) version(s)")
            self.upd_label.pack(side="right", padx=8)
        else:
            self.upd_var.set("")
            self.upd_label.pack_forget()

    def maybe_check_updates(self, force=False):
        try:
            days = float(self.cfg.get("verif_maj_jours", 7) or 0)
        except (TypeError, ValueError):
            days = 7
        last = _pdt(self.cfg.get("derniere_verif_maj") or "")
        if not force and (days <= 0 or (last and (datetime.datetime.now() - last).days < days)):
            return

        def run():
            found = check_updates()
            self.ui_queue.put(("upd_result", {"found": found}))
        threading.Thread(target=run, daemon=True).start()

    # ---------------------------------------------------------- liste commune des noms de canaux
    def names_sync_tick(self):
        """Au démarrage puis toutes les 24 h : ajoute au fichier local les noms de la liste commune (GitHub)."""
        self.root.after(24 * 3600 * 1000, self.names_sync_tick)
        if not self.cfg.get("canaux_communs", True):
            return

        threading.Thread(target=self._names_sync, daemon=True).start()

    def _names_sync(self):
        n = sync_common_names()
        if n is None:
            res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — impossible (pas d'accès à GitHub ?)"
        else:
            res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {n} nom(s) ajouté(s)"
            if n:
                sc = self.worker.scan
                if sc.reload_names_if_changed():
                    sc.retry_unknown()
                    sc.save(force=True)
        self.cfg["canaux_communs_dernier"] = res
        save_config(self.cfg)
        return res

    def map_keys_tick(self):
        """Toutes les 6 h : si la dernière recherche des clés sur la carte publique date de plus de 3 jours."""
        self.root.after(6 * 3600 * 1000, self.map_keys_tick)
        if not self.cfg.get("cles_carte", True):
            return
        last = self.cfg.get("cles_carte_date") or ""
        lim = (datetime.datetime.now() - datetime.timedelta(days=3)).strftime(DT_FMT)
        if last and last > lim:
            return
        self.map_keys_now()

    def map_publish_tick(self):
        """Toutes les 6 h : publication de mes modules sur la carte si la dernière date de plus d'un jour."""
        self.root.after(6 * 3600 * 1000, self.map_publish_tick)
        if not self.cfg.get("carte_publier") or (not self.connected and not priv_keys_load()):
            return
        lim = (datetime.datetime.now() - datetime.timedelta(days=1)).strftime(DT_FMT)
        if (self.cfg.get("carte_publier_date") or "") > lim:
            return
        self.map_publish_now()

    @staticmethod
    def render_publish(fr, cfg):
        """Résultat de la dernière publication : un lien vers la carte pour chaque module accepté."""
        try:
            for w in fr.winfo_children():
                w.destroy()
        except tk.TclError:
            return
        lst = cfg.get("carte_publier_liste") or []
        head = cfg.get("carte_publier_dernier") or "jamais"
        if lst:
            head = head.split(" : ")[0]
        ttk.Label(fr, text=head, foreground="#555").pack(anchor="w")
        for name, key, res in lst:
            row = ttk.Frame(fr)
            row.pack(anchor="w")
            if res.startswith(("publié", "déjà à jour")) and key:
                lk = tk.Label(row, text=name, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
                lk.bind("<Button-1>", lambda e, k=key: webbrowser.open(f"https://map.meshcore.io/?public_key={k}"))
                lk.pack(side="left")
                ttk.Label(row, text=f" — {res}", foreground="#1a7f37").pack(side="left")
            else:
                ttk.Label(row, text=f"{name} — {res}", foreground="#c00000", wraplength=520).pack(side="left")

    def map_publish_now(self, lbl=None):
        """Publie ce compagnon et mes répéteurs sur la carte publique MeshCore."""
        def say(t):
            def show():
                try:
                    if lbl is not None:
                        if t is None:
                            self.render_publish(lbl, self.cfg)
                        else:
                            for w in lbl.winfo_children():
                                w.destroy()
                            ttk.Label(lbl, text=t, foreground="#555").pack(anchor="w")
                except tk.TclError:
                    pass
            self.ui_queue.put(("call", {"fn": show}))
        if not self.connected and not priv_keys_load():
            say("module non connecté")
            return
        say("publication…")
        reps = dict(self.cfg.get("mes_repeteurs") or {})
        fut = self.worker.submit(self.worker.publish_to_map(reps))

        def done(f):
            try:
                out = f.result()
                ok = sum(1 for _, _, r in out if r.startswith(("publié", "déjà à jour")))
                res = (f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {ok}/{len(out)} sur la carte : "
                       + " ; ".join(f"{n} : {r}" for n, _, r in out))
                self.cfg["carte_publier_liste"] = [list(x) for x in out]
            except Exception as e:
                res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — impossible ({e})"
                self.cfg["carte_publier_liste"] = []
            self.cfg["carte_publier_dernier"] = res
            self.cfg["carte_publier_date"] = datetime.datetime.now().strftime(DT_FMT)
            save_config(self.cfg)
            say(None)
        fut.add_done_callback(done)

    def map_keys_now(self, lbl=None):
        """Recherche des clés manquantes sur la carte publique MeshCore (en arrière-plan)."""
        if getattr(self, "_map_busy", False):
            return
        self._map_busy = True

        def say(t):
            def show():
                try:
                    if lbl:
                        lbl.configure(text=t)
                except tk.TclError:
                    pass
            self.ui_queue.put(("call", {"fn": show}))
        say("téléchargement de la carte publique…")

        def run():
            try:
                nb = self.worker.nb
                ref = None
                try:
                    ref = reference_position(self, nb.snapshot()[0], None)[0]
                except Exception:
                    pass
                ok, n, total = sync_map_keys(nb, ref, progress=lambda b: say(f"lecture de la carte… {b >> 20} Mo"))
                res = (f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {ok} clé(s) trouvée(s) pour {n} fiche(s) "
                       f"sans clé ({total >> 20} Mo lus)")
            except Exception as e:
                log.warning("Carte MeshCore : %s", e)
                res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — impossible ({e})"
            self.cfg["cles_carte_dernier"] = res
            self.cfg["cles_carte_date"] = datetime.datetime.now().strftime(DT_FMT)
            save_config(self.cfg)
            self._map_busy = False
            say(res)
        threading.Thread(target=run, daemon=True).start()

    def names_sync_now(self, lbl=None):
        """Bouton des Réglages : synchronisation immédiate de la liste commune des canaux."""
        if lbl:
            lbl.configure(text="synchronisation…")

        def run():
            res = self._names_sync()

            def show():
                try:
                    if lbl:
                        lbl.configure(text=res)
                except tk.TclError:
                    pass
            self.ui_queue.put(("call", {"fn": show}))
        threading.Thread(target=run, daemon=True).start()

    def localites_refresh(self, lbl=None):
        """Bouton des Réglages : retélécharge la table des localités depuis GitHub."""
        if lbl:
            lbl.configure(text="téléchargement…")

        def run():
            global LOCALITES
            _FETCHED.discard("localites.json.gz")
            ok = fetch_data_file("localites.json.gz")
            LOCALITES = None
            txt = (f"retéléchargée ({len(localites()[0])} localités)" if ok else
                   "échec du téléchargement (table actuelle gardée)")

            def show():
                try:
                    if lbl:
                        lbl.configure(text=txt)
                except tk.TclError:
                    pass
            self.ui_queue.put(("call", {"fn": show}))
        threading.Thread(target=run, daemon=True).start()

    # ---------------------------------------------------------- mise à jour de TiltoCore (GitHub Releases)
    def app_update_tick(self, force=False):
        """Au démarrage puis toutes les 24 h : nouvelle version de TiltoCore publiée sur GitHub ?"""
        if not force:
            self.root.after(24 * 3600 * 1000, self.app_update_tick)
            if not self.cfg.get("maj_app_auto", True):
                return
        repo = self.cfg.get("depot_github") or "Tilto/TiltoCore"

        def run():
            try:
                info = check_app_release(repo)
            except Exception as e:
                log.info("Vérif. version de TiltoCore (GitHub) : %s", e)
                info, err = None, str(e)
                if force:
                    self.ui_queue.put(("call", {"fn": lambda: messagebox.showwarning(
                        "TiltoCore", f"Vérification impossible : {err}")}))
                    return
            self.ui_queue.put(("call", {"fn": lambda: self.app_update_found(info, force)}))
        threading.Thread(target=run, daemon=True).start()

    def app_update_found(self, info, force=False):
        self.app_upd = info
        if not info:
            self.app_upd_var.set("")
            self.app_upd_label.pack_forget()
            if force:
                messagebox.showinfo("TiltoCore", f"TiltoCore {VERSION} est la dernière version.")
            return
        log.info("Nouvelle version de TiltoCore disponible : %s", info["version"])
        self.app_upd_var.set(f"⬆ TiltoCore {info['version']} disponible")
        self.app_upd_label.pack(side="right", padx=8)
        if force:
            self.show_app_update()
        elif self.cfg.get("maj_app_ignoree") != info["version"]:
            try:
                self.tray.notify("TiltoCore — mise à jour",
                                 f"La version {info['version']} est disponible. Clique sur « ⬆ TiltoCore "
                                 f"{info['version']} disponible » en bas de la fenêtre pour l'installer.")
            except Exception:
                pass

    def show_app_update(self):
        info = self.app_upd
        if not info:
            return
        d = tk.Toplevel(self.root)
        d.title("TiltoCore — nouvelle version")
        d.transient(self.root)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"{info['titre']}   (tu as la version {VERSION})",
                  font=(UI_FONT, 11, "bold")).pack(anchor="w")
        t = tk.Text(f, width=80, height=14, wrap="word", font=(UI_FONT, 9))
        t.pack(fill="both", expand=True, pady=8)
        t.insert("1.0", re.sub(r"\*\*(.+?)\*\*", r"\1", info["notes"]) or "(pas de notes)")
        t.configure(state="disabled")
        ttk.Label(f, foreground="#555", wraplength=560, justify="left", text=(
            "La mise à jour télécharge le zip publié sur GitHub, vérifie son empreinte, sauvegarde la version "
            "actuelle (dossier « sauvegardes »), remplace les fichiers du programme puis redémarre TiltoCore. "
            "Tes données (réglages, modules, notes, historique) ne sont pas touchées ; tes noms de canaux "
            "sont gardés et complétés.")).pack(anchor="w")
        self.app_upd_status = ttk.Label(f, text="", foreground="#1a7f37")
        self.app_upd_status.pack(anchor="w", pady=(6, 0))
        bf = ttk.Frame(f)
        bf.pack(anchor="e", pady=(8, 0))
        b_go = ttk.Button(bf, text="Mettre à jour et redémarrer", default="active",
                          command=lambda: self.run_app_update(info, d, b_go))
        b_go.pack(side="left", padx=4)
        ttk.Button(bf, text="Plus tard", command=d.destroy).pack(side="left", padx=4)

        def ignore():
            self.cfg["maj_app_ignoree"] = info["version"]
            save_config(self.cfg)
            d.destroy()
        ttk.Button(bf, text="Ignorer cette version", command=ignore).pack(side="left", padx=4)
        if info.get("page"):
            ttk.Button(bf, text="Voir sur GitHub", command=lambda: webbrowser.open(info["page"])).pack(
                side="left", padx=4)

    def run_app_update(self, info, dlg, btn):
        btn.configure(state="disabled")

        def prog(t):
            self.ui_queue.put(("call", {"fn": lambda: self.app_upd_status.configure(text=t)}))

        def work():
            try:
                msg, ok = install_app_update(info, prog), True
            except Exception as e:
                log.exception("Mise à jour de l'application")
                msg, ok = f"La mise à jour a échoué : {e}\n\nRien n'a été remplacé si l'erreur est survenue avant " \
                          "l'installation des fichiers ; sinon l'ancienne version est dans le dossier « sauvegardes ».", False

            def done():
                try:
                    dlg.destroy()
                except tk.TclError:
                    pass
                if ok:
                    messagebox.showinfo("TiltoCore", msg + "\n\nTiltoCore va redémarrer.")
                    self.restart_app()
                else:
                    messagebox.showerror("TiltoCore", msg)
            self.ui_queue.put(("call", {"fn": done}))
        threading.Thread(target=work, daemon=True).start()

    def show_updates(self):
        """Avis « librairies » : détail, mise à jour (puis redémarrage) ou retour aux versions testées."""
        found = self.cfg.get("maj_disponibles") or []
        libs = [f for f in found if not f["nom"].startswith("python")]
        py = [f for f in found if f["nom"].startswith("python")]
        d = tk.Toplevel(self.root)
        d.title("TiltoCore — librairies Python")
        d.transient(self.root)
        d.resizable(False, False)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text="Composants techniques de TiltoCore", font=(UI_FONT, 11, "bold")).pack(anchor="w")
        if found:
            for x in found:
                ttk.Label(f, text=f"•  {x['nom']} : {x['installe']}  →  {x['dispo']}").pack(anchor="w", padx=8)
        else:
            ttk.Label(f, text="Rien de nouveau.", foreground="#555").pack(anchor="w", padx=8)
        ttk.Label(f, foreground="#777", text=f"Dernière vérification : {str(self.cfg.get('derniere_verif_maj', ''))[:16]}"
                  ).pack(anchor="w", pady=(4, 8))
        if libs:
            ttk.Label(f, wraplength=520, justify="left", foreground="#a15c00", text=(
                "Ces versions n'ont pas encore été testées avec TiltoCore. Tant que tout fonctionne, tu peux les "
                "ignorer. Si tu les installes, TiltoCore se ferme, une fenêtre montre l'installation, puis "
                "TiltoCore redémarre. En cas de problème : « Revenir aux versions testées »."
            )).pack(anchor="w")
        if py:
            ttk.Label(f, wraplength=520, justify="left", foreground="#c00000", text=(
                "Python : la branche installée n'est plus supportée. Il faudra installer une version plus récente "
                f"de Python puis relancer {INSTALLER} (cela ne se fait pas d'ici).")).pack(anchor="w", pady=(6, 0))
        bf = ttk.Frame(f)
        bf.pack(anchor="e", pady=(12, 0))
        if libs:
            ttk.Button(bf, text="Mettre à jour les librairies et redémarrer", default="active",
                       command=lambda: (d.destroy(), self.run_lib_update([x["nom"] for x in libs]))).pack(
                side="left", padx=3)
        ttk.Button(bf, text="Revenir aux versions testées et redémarrer",
                   command=lambda: (d.destroy(), self.run_lib_update(None))).pack(side="left", padx=3)

        def recheck():
            d.destroy()
            self.upd_var.set("vérification…")
            self.maybe_check_updates(force=True)
        ttk.Button(bf, text="Revérifier", command=recheck).pack(side="left", padx=3)
        ttk.Button(bf, text="Fermer", command=d.destroy).pack(side="left", padx=3)

    def run_lib_update(self, packages):
        """Ferme TiltoCore, met à jour les librairies (packages = liste, ou None = versions testées de
        requirements.txt) dans une fenêtre de commande, puis relance TiltoCore. Les fichiers des librairies
        étant utilisés tant que TiltoCore tourne, la mise à jour se fait après sa fermeture."""
        import subprocess
        import tempfile
        if not (IS_WIN or IS_LINUX):
            messagebox.showinfo("TiltoCore", "Pas disponible sur ce système.")
            return
        what = ("les librairies : " + ", ".join(packages)) if packages else \
            "les versions testées des librairies (requirements.txt)"
        if not messagebox.askyesno("TiltoCore", f"TiltoCore va se fermer pour installer {what}, puis redémarrer.\n\n"
                                                "Continuer ?"):
            return
        py, pyw = venv_python(), venv_python(gui=True)
        script = os.path.abspath(sys.argv[0])
        bak = os.path.join(APP_DIR, "sauvegardes")
        os.makedirs(bak, exist_ok=True)
        freeze = os.path.join(bak, f"librairies_avant_{datetime.datetime.now():%Y-%m-%d_%H%M}.txt")
        pip_args = ("--upgrade " + " ".join(packages)) if packages else \
            f'-r "{os.path.join(APP_DIR, "requirements.txt")}"'
        if IS_LINUX:
            self.run_lib_update_linux(py, script, freeze, pip_args, what)
            return
        bat = os.path.join(tempfile.gettempdir(), "tiltocore_maj_librairies.bat")
        lines = [
            "@echo off", "chcp 65001 >nul", f'cd /d "{APP_DIR}"',
            "title TiltoCore - mise a jour des librairies",
            "echo Mise a jour des librairies de TiltoCore...", "echo.",
            "echo Attente de la fermeture de TiltoCore...", "timeout /t 5 /nobreak >nul",
            f'"{py}" -m pip freeze > "{freeze}"',
            f'"{py}" -m pip install {pip_args}',
            "if errorlevel 1 (",
            "  echo.", "  echo ECHEC de la mise a jour. Relance Installer.bat pour revenir aux versions testees.",
            "  pause", ")",
            "echo.", "echo Redemarrage de TiltoCore...",
            f'start "" "{pyw}" "{script}" --redemarrage',
            "timeout /t 3 >nul",
        ]
        with open(bat, "w", encoding="utf-8") as fh:
            fh.write("\r\n".join(lines) + "\r\n")
        log.info("Mise à jour des librairies demandée : %s (liste avant : %s)", what, freeze)
        self.cfg["derniere_verif_maj"] = ""              # revérifier au prochain démarrage
        self.cfg["maj_disponibles"] = []
        save_config(self.cfg)
        try:
            subprocess.Popen(["cmd", "/c", bat], cwd=APP_DIR,
                             creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        except Exception as e:
            log.exception("Lancement de la mise à jour des librairies")
            messagebox.showerror("TiltoCore", f"Impossible de lancer la mise à jour : {e}")
            return
        self.on_close()

    def run_lib_update_linux(self, py, script, freeze, pip_args, what):
        """Linux : même principe avec un script shell, dans un terminal s'il y en a un
        (sinon en arrière-plan, journal dans sauvegardes/maj_librairies.log)."""
        import shlex
        import subprocess
        import tempfile
        logf = os.path.join(APP_DIR, "sauvegardes", "maj_librairies.log")
        sh = os.path.join(tempfile.gettempdir(), "tiltocore_maj_librairies.sh")
        q = shlex.quote
        lines = [
            "#!/bin/sh", f"cd {q(APP_DIR)}",
            "echo 'Mise à jour des librairies de TiltoCore...'", "echo 'Attente de la fermeture de TiltoCore...'",
            "sleep 5",
            f"{q(py)} -m pip freeze > {q(freeze)}",
            f"if ! {q(py)} -m pip install {pip_args}; then",
            "  echo; echo \"ÉCHEC de la mise à jour. Relance installer.sh pour revenir aux versions testées.\"",
            "  printf 'Appuie sur Entrée…'; read r",
            "fi",
            "echo 'Redémarrage de TiltoCore...'",
            f"nohup {q(py)} {q(script)} --redemarrage >/dev/null 2>&1 &",
            "sleep 2",
        ]
        with open(sh, "w", encoding="utf-8") as fh:
            fh.write("\n".join(lines) + "\n")
        os.chmod(sh, 0o755)
        log.info("Mise à jour des librairies demandée : %s (liste avant : %s)", what, freeze)
        self.cfg["derniere_verif_maj"] = ""
        self.cfg["maj_disponibles"] = []
        save_config(self.cfg)
        term = next((t for t in ("x-terminal-emulator", "gnome-terminal", "konsole", "xfce4-terminal",
                                 "lxterminal", "mate-terminal", "xterm") if shutil.which(t)), None)
        try:
            if term == "gnome-terminal":
                cmd = [term, "--", "sh", sh]
            elif term:
                cmd = [term, "-e", f"sh {q(sh)}"] if term in ("xfce4-terminal", "lxterminal", "mate-terminal") \
                    else [term, "-e", "sh", sh]
            else:
                cmd = ["sh", "-c", f"sh {q(sh)} > {q(logf)} 2>&1"]
            subprocess.Popen(cmd, cwd=APP_DIR, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        except Exception as e:
            log.exception("Lancement de la mise à jour des librairies")
            messagebox.showerror("TiltoCore", f"Impossible de lancer la mise à jour : {e}")
            return
        self.on_close()

    def open_node(self):
        if self.node_win:
            self.node_win.win.deiconify()
            self.node_win.win.lift()
            self.node_win.refresh()
            return
        self.node_win = MyNodeWindow(self)

    def open_settings(self):
        if self.settings_win and self.settings_win.win.winfo_exists():
            self.settings_win.win.deiconify()
            self.settings_win.win.lift()
            return
        self.settings_win = SettingsWindow(self)

    def open_radio(self):
        if self.radio_win:
            self.radio_win.win.deiconify()
            self.radio_win.win.lift()
            return
        self.radio_win = RadioWindow(self)

    def open_nb(self):
        if self.nb_win:
            self.nb_win.win.deiconify()
            self.nb_win.win.lift()
            return
        self.nb_win = NeighboursWindow(self)

    def open_macros(self):
        if self.macros_win:
            self.macros_win.win.deiconify()
            self.macros_win.win.lift()
            self.macros_win.refresh()
            return
        self.macros_win = MacrosWindow(self)

    def archive_tick(self):
        """Toutes les heures : nettoyage automatique des archives s'il est dû."""
        try:
            days = float(self.cfg.get("arch_nettoyage_jours") or 0)
            last = _pdt(self.cfg.get("arch_dernier_nettoyage") or "")
            if days > 0 and (last is None or datetime.datetime.now() - last >= datetime.timedelta(days=days)):
                self.run_cleanup()
        finally:
            self.root.after(3600 * 1000, self.archive_tick)

    def link_tick(self, again=True):
        """Toutes les 10 min : relie les nœuds inconnus ici (sans clé) à ceux connus par les autres
        modules ou les journaux radio."""
        try:
            n = self.worker.nb.auto_link()
            if n:
                self.status_var.set(f"{n} nœud(s) inconnu(s) relié(s) grâce aux autres modules / journaux radio")
        except Exception:
            log.exception("Jonction automatique")
        finally:
            if again:
                self.root.after(600 * 1000, self.link_tick)

    def run_cleanup(self):
        self.cfg["arch_dernier_nettoyage"] = datetime.datetime.now().strftime(DT_FMT)
        save_config(self.cfg)
        self.worker.submit(self.worker.cleanup(dict(self.cfg)))

    def start_tcp(self):
        """(Re)démarre le serveur TCP selon les réglages (arrêté si la case est décochée)."""
        c = self.cfg
        self.worker.submit(self.worker.start_tcp(c.get("tcp_ecoute", "127.0.0.1"),
                                                 c.get("tcp_port", 868) if c.get("tcp_actif") else 0,
                                                 c.get("tcp_motdepasse", "")))

    def ask_close(self):
        """Croix de la fenêtre : demander s'il faut réduire (choix par défaut) ou quitter."""
        if getattr(self, "close_dlg", None) and self.close_dlg.winfo_exists():
            self.close_dlg.lift()
            return
        d = self.close_dlg = tk.Toplevel(self.root)
        d.title("TiltoCore")
        d.transient(self.root)
        d.resizable(False, False)
        where = ("dans la zone de notification (près de l'horloge)"
                 if self.tray.ok and self.cfg.get("reduire_dans_zone_notif", True) else "dans la barre des tâches")
        ttk.Label(d, padding=(16, 14, 16, 6), justify="left", wraplength=380, text=(
            f"Réduire TiltoCore {where} ? Il reste connecté et continue de recevoir les messages.\n\n"
            "Ou quitter complètement l'application ?")).pack()
        bf = ttk.Frame(d, padding=(16, 6, 16, 14))
        bf.pack(fill="x")

        def reduce_(*_):
            d.destroy()
            self.root.iconify()          # on_unmap range dans la zone de notification si activé

        def quit_(*_):
            d.destroy()
            self.on_close()
        b_red = ttk.Button(bf, text="Réduire", command=reduce_, default="active")
        b_red.pack(side="left")
        ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="left", padx=8)
        ttk.Button(bf, text="Quitter", command=quit_).pack(side="right")
        d.bind("<Return>", reduce_)
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        x = self.root.winfo_rootx() + (self.root.winfo_width() - d.winfo_reqwidth()) // 2
        y = self.root.winfo_rooty() + (self.root.winfo_height() - d.winfo_reqheight()) // 3
        d.geometry(f"+{max(0, x)}+{max(0, y)}")
        d.grab_set()
        b_red.focus_set()

    def restart_app(self):
        """Ferme proprement TiltoCore puis le relance (le nouveau processus attend que l'ancien soit fermé)."""
        log.info("Redémarrage de l'application demandé")
        self.root._tilto_restart = True
        self.on_close()

    def on_close(self):
        try:
            fut = self.worker.submit(self.worker.stop_auto())
            fut.result(timeout=5)
        except Exception:
            pass
        self.tray.stop()
        self.root.destroy()

    # ---------------------------------------------------------- file UI
    def poll_queue(self):
        try:                                     # TiltoCore au premier plan ? (pour le clic sur l'icône)
            if self.root.focus_displayof() is not None:
                self._last_active = time.time()
        except Exception:
            pass
        try:
            while True:
                kind, d = self.ui_queue.get_nowait()
                self.handle(kind, d)
        except queue.Empty:
            pass
        self.root.after(100, self.poll_queue)

    def handle(self, kind, d):
        if kind == "call":                       # fonction à exécuter dans le fil de l'interface
            try:
                d["fn"]()
            except Exception:
                log.exception("Appel interface")
            return
        if kind == "scan_update":
            self.redraw_list()
            if self.cur and self.cur.startswith("det:"):
                self.render()
        elif kind == "node_info":
            if self.node_win:
                self.node_win.show_info(d["info"])
        elif kind == "node_console":
            if self.node_win:
                self.node_win.show_result(d["text"], d["cmd"])
        elif kind == "upd_check":
            self.maybe_check_updates(force=True)
        elif kind == "upd_result":
            self.cfg["maj_disponibles"] = d["found"]
            self.cfg["derniere_verif_maj"] = datetime.datetime.now().strftime(DT_FMT)
            save_config(self.cfg)
            log.info("Mises à jour disponibles : %s", d["found"] or "aucune")
            self.update_upd_label()
        elif kind == "nb_update":
            if self.nb_win:
                self.nb_win.refresh()
        elif kind == "obs_state":
            self.obs_var.set(d["text"])
            if (self.cfg.get("observateur") or {}).get("actif"):
                self.obs_sep.pack(side="left")
                self.obs_lbl.pack(side="left")
            else:
                self.obs_sep.pack_forget()
                self.obs_lbl.pack_forget()
            if self.settings_win and self.settings_win.win.winfo_exists():
                self.settings_win.obs_state.configure(text=d["text"])
        elif kind == "module_switched":
            self.close_secondary()
            self.store = d["store"]
            self.cur = None
            self.redraw_list()
            k = self.pick_default()
            if k:
                self.show_channel(k)
            self.status_var.set(f"Données du module {d['name']} (dossier modules\\{d['mid']})")
            self.root.after(3000, lambda: self.link_tick(again=False))
        elif kind == "archives_done":
            self.status_var.set("Nettoyage des archives : " + d["text"])
            if d.get("changed"):
                self.redraw_list()
                self.render()
                if self.radio_win:
                    self.radio_win.reload()
            if self.settings_win and self.settings_win.win.winfo_exists():
                self.settings_win.arch_state.configure(text=self.settings_win.arch_text())
        elif kind == "radio":
            if self.radio_win:
                self.radio_win.add(d["rec"])
        elif kind == "macro_meteo":
            if self.macros_win:
                self.macros_win.show_meteo(d["text"])
        elif kind == "tray_show":
            self.show_window()
        elif kind == "tray_toggle":
            # au premier plan juste avant le clic → réduire ; caché derrière une autre fenêtre → premier plan
            active = time.time() - getattr(self, "_last_active", 0) < 1.0
            if self.root.state() == "normal" and active:
                self.root.iconify()          # réduit (zone de notification) et ferme les fenêtres secondaires
            else:
                self.show_window()
        elif kind == "notif_click":
            self.show_window()
            key = getattr(self, "notif_key", None)
            if key and self.entry(key):
                self.show_channel(key)
        elif kind == "tray_quit":
            self.on_close()
        elif kind == "tray_restart":
            self.restart_app()
        elif kind == "need_pin":
            self.ask_ble_pin(d["target"])
        elif kind == "tcp":
            self.tcp_var.set(d["text"])
        elif kind == "scan":
            self.choose_device(d["found"])
        elif kind == "status":
            self.status_var.set(d["text"])
        elif kind == "notify":
            if self.root.state() in ("withdrawn", "iconic"):
                self.tray.notify(d["title"], d["text"])
        elif kind == "error":
            log.error(d["text"])
            if not self.worker.want:
                self.btn_connect.configure(state="normal")
                self.btn_scan.configure(state="normal")
            if self.root.state() != "withdrawn":
                messagebox.showerror("TiltoCore", d["text"])
        elif kind == "auto":
            self.set_conn_buttons(d["on"])
        elif kind == "link":
            up = d["up"]
            if up:
                self.my_name = d.get("name", self.my_name)
                if self.cfg.get("mon_nom") != self.my_name:
                    self.cfg["mon_nom"] = self.my_name
                    save_config(self.cfg)
            self.connected = up
            self.update_buttons()
            mid = MODULE_INFO.get("id")
            if up and d.get("renamed"):
                self.status_var.set(f"Connecté à {self.my_name} — {datetime.datetime.now():%H:%M:%S}")
            self.root.title(f"TiltoCore {VERSION}" + (f" — {self.my_name}" if up else " — déconnecté")
                            + (f"  [{mid}]" if mid else ""))
            self.update_tray()
        elif kind == "channels":
            self.channels = d["channels"]
            self.channels_loaded = True
            connus = self.cfg.setdefault("canaux_connus", [])
            added = False
            for c in self.visible_channels():
                if c["name"] and c["name"] not in connus:
                    connus.append(c["name"])
                    added = True
            if added:
                save_config(self.cfg)
            k = self.pick_default()
            self.pending_select = None
            if k:
                self.show_channel(k)
            else:
                self.redraw_list()
        elif kind == "message":
            if d["key"] == self.current_key():
                self.mark_read(d["key"])     # lu, mais reste surligné jusqu'au prochain affichage
                self.render()
            else:
                self.redraw_list()
            if d.get("n"):
                self.maybe_notify(d["n"])


APP_ID = "Ditc.TiltoCore"
ICON_FILE = os.path.join(APP_DIR, "tiltocore.ico")


def windows_identity():
    """Se présente à Windows comme « TiltoCore » (et non Python) : nom et icône
    des notifications et de la barre des tâches. Sous Linux : icône PNG (raccourci, notifications)."""
    if not IS_WIN:
        try:
            png = os.path.join(APP_DIR, "tiltocore.png")
            if not os.path.exists(png) and pystray is not None:
                _tray_image(False).resize((128, 128)).save(png)
        except Exception as e:
            log.info("Icône PNG non créée : %s", e)
        return
    try:
        if not os.path.exists(ICON_FILE):
            _tray_image(False).save(ICON_FILE, sizes=[(16, 16), (24, 24), (32, 32), (48, 48), (64, 64)])
    except Exception as e:
        log.info("Icône non créée : %s", e)
    try:
        import winreg
        k = winreg.CreateKey(winreg.HKEY_CURRENT_USER, rf"Software\Classes\AppUserModelId\{APP_ID}")
        winreg.SetValueEx(k, "DisplayName", 0, winreg.REG_SZ, "TiltoCore")
        if os.path.exists(ICON_FILE):
            winreg.SetValueEx(k, "IconUri", 0, winreg.REG_SZ, ICON_FILE)
        winreg.CloseKey(k)
    except Exception as e:
        log.info("Enregistrement du nom pour les notifications impossible : %s", e)
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception as e:
        log.info("Identité Windows non définie : %s", e)


def instance_running():
    """Une instance écoute-t-elle encore sur le port local ? (sans lui demander de s'afficher)"""
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=0.5):
            return True
    except OSError:
        return False


def relaunch():
    """Relance TiltoCore dans un nouveau processus (après la fermeture de celui-ci)."""
    import subprocess
    script = os.path.abspath(sys.argv[0])
    args = [sys.executable, script, "--redemarrage"]
    try:
        if IS_WIN:
            flags = getattr(subprocess, "DETACHED_PROCESS", 0) | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
            subprocess.Popen(args, cwd=os.path.dirname(script), creationflags=flags, close_fds=True)
        else:
            subprocess.Popen(args, cwd=os.path.dirname(script), start_new_session=True, close_fds=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        log.info("Nouveau processus lancé pour le redémarrage")
    except Exception:
        log.exception("Redémarrage impossible")


def main():
    restarting = "--redemarrage" in sys.argv
    if restarting:                           # relancé par « Redémarrer » : attendre la fin de l'ancien processus
        sys.argv.remove("--redemarrage")
        t_end = time.time() + 20
        while instance_running() and time.time() < t_end:
            time.sleep(0.3)
        time.sleep(1)                       # laisse le Bluetooth se libérer
    if not restarting and wake_other_instance():
        return                      # TiltoCore tourne déjà : sa fenêtre vient d'être affichée
    windows_identity()
    root = tk.Tk()
    try:                            # icône T bleue à la place de la plume de Python
        from PIL import ImageTk as _itk
        root._icon = _itk.PhotoImage(_tray_image(False))
        root.iconphoto(True, root._icon)
    except Exception:
        pass
    def report(*a):
        if isinstance(a[1], tk.TclError) and "application has been destroyed" in str(a[1]):
            return                  # message arrivé pendant la fermeture : sans importance
        log.error("Erreur interface", exc_info=a)
    root.report_callback_exception = report
    install_copy_menu(root)
    try:
        ttk.Style().theme_use("vista" if IS_WIN else "aqua" if IS_MAC else "clam")
    except Exception:
        pass
    App(root)
    root.mainloop()
    if getattr(root, "_tilto_restart", False):
        relaunch()


if __name__ == "__main__":
    main()
