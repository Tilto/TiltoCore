# -*- coding: utf-8 -*-
"""
TiltoCore 1.12.1 — messages des canaux # et conversations privées d'un module MeshCore Companion
en Bluetooth (BLE), depuis Windows, Linux ou macOS.

Fichier à lancer : Lancer.bat (Windows), lancer.sh (Linux) ou l'application TiltoCore (macOS).
Il va avec les modules séparés tc_*.py du même dossier et de la même version (liste : MODULES_SEPARES
dans tc_commun.py). Dépendances : requirements.txt (meshcore, bleak…), installées par Installer.bat
(Windows), installer.sh (Linux) ou installer_mac.command (macOS).
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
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
    """Journal trop gros (réglage Archives) : il devient tiltocore-old.log (l'ancien est écrasé)."""
    path = os.path.join(APP_DIR, "tiltocore.log")
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as f:
            mo = float(json.load(f).get("arch_journal_mo", 5) or 0)
    except Exception:
        mo = 5
    try:
        if mo > 0 and os.path.getsize(path) > mo * 1024 * 1024:
            os.replace(path, os.path.join(APP_DIR, "tiltocore-old.log"))
    except OSError:
        pass


def rotate_log_running(mo):
    """Pendant que TiltoCore tourne (nettoyage automatique ou « Nettoyer maintenant ») : même rotation
    qu'au démarrage si tiltocore.log dépasse `mo` Mo. Le fichier ouvert est fermé le temps du renommage
    (obligatoire sous Windows) ; le journal se rouvre tout seul à la ligne suivante."""
    path = os.path.join(APP_DIR, "tiltocore.log")
    try:
        mo = float(mo or 0)
        if mo <= 0 or os.path.getsize(path) <= mo * 1024 * 1024:
            return False
    except (OSError, ValueError, TypeError):
        return False
    hs = [h for h in logging.getLogger().handlers if isinstance(h, logging.FileHandler)
          and os.path.normcase(os.path.abspath(h.baseFilename)) == os.path.normcase(os.path.abspath(path))]
    for h in hs:
        h.acquire()
    try:
        for h in hs:
            h.close()                     # FileHandler rouvre le fichier (mode « a ») au prochain message
        os.replace(path, os.path.join(APP_DIR, "tiltocore-old.log"))
        done = True
    except OSError:
        done = False
    finally:
        for h in hs:
            h.release()
    if done:
        log.info("Journal trop gros (> %s Mo) : archivé en tiltocore-old.log, nouveau journal", mo)
    return done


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
# modules séparés (même dossier) : voir aussi tc_commun.relier_modules en fin de fichier
import tc_commun  # noqa: E402
from tc_carte import (priv_keys_load, priv_key_garder, priv_keys_carte, map_upload, map_node, make_advert, sync_map_keys,  # noqa: E402
                      iso_epoch, MAP_UPLOAD_API)
from tc_localites import localites  # noqa: E402
from tc_mqtt import MqttObserver  # noqa: E402
from tc_fiches import (NodeInfoWindow, NeighboursWindow, MyNodeWindow, node_info_by_name,  # noqa: E402
                       open_sender_relays, open_repeater_senders, liens_fiches)
from tc_reglages import SettingsWindow  # noqa: E402
from tc_outils import ToolsWindow  # noqa: E402
from tc_repeteur import regions_repeteurs, sync_modeles_communs, modeles_communs, modeles_perso  # noqa: E402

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
    "arch_journal_mo": 5,          # tiltocore.log : archivé en tiltocore-old.log au-delà de N Mo
    "arch_nettoyage_jours": 7,     # nettoyage automatique tous les N jours
    "arch_dernier_nettoyage": "",
    "derniere_verif_maj": "",
    "maj_disponibles": [],
    "pin_ble": "",                 # Linux : code PIN d'appairage Bluetooth du module (souvent 123456)
    "heure_auto": True,            # met à l'heure du PC le compagnon et les répéteurs où on se connecte
    "maj_app_auto": True,          # vérifie les nouvelles versions de TiltoCore sur GitHub (au démarrage + 1×/jour)
    "depot_github": "Tilto/TiltoCore",
    "maj_app_ignoree": "",         # version que l'utilisateur a choisi d'ignorer
    "canaux_communs": True,        # ajoute aux fichiers locaux les noms de canaux et de régions communs (GitHub), 1×/jour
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
VERSION = "1.12.3"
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
    for m in tc_commun.MODULES_SEPARES:          # les modules séparés gardent les mêmes chemins
        if m in sys.modules:
            for k in ("DATA_DIR", "LOG_DIR", "NB_FILE", "SCAN_FILE", "RADIO_FILE"):
                setattr(sys.modules[m], k, globals()[k])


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
    en_clair = False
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
        en_clair = any(v and not str(v).startswith(tc_commun.BROUILLE_PREFIXE)
                       for v in (saved.get("tcp_motdepasse"), (saved.get("observateur") or {}).get("motdepasse")))
        saved = secrets_fichier(saved, tc_commun.debrouiller)      # mots de passe brouillés dans le fichier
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
        if mj.get("connexion"):
            MODULE_INFO["connexion"] = mj["connexion"]
        elif cfg.get("adresse") and not cfg.get("liaison_reprise"):
            # profil d'avant 1.10 (une seule fois) : la dernière liaison est la sienne
            MODULE_INFO["connexion"] = {"adresse": cfg["adresse"], "appareil": cfg.get("appareil", "")}
        cfg["liaison_reprise"] = True
        reg = mj.get("reglages", {})
        en_clair = en_clair or bool((reg.get("observateur") or {}).get("motdepasse", "")) and not str(
            reg["observateur"]["motdepasse"]).startswith(tc_commun.BROUILLE_PREFIXE)
        reg = secrets_fichier(reg, tc_commun.debrouiller)
        for k in MODULE_KEYS:
            v = reg.get(k, DEFAULT_CONFIG.get(k))
            if v is None:
                cfg.pop(k, None)
            else:
                cfg[k] = v
        cfg.setdefault("lus", {})
    if en_clair:                           # ancien fichier : mots de passe en clair -> brouillés tout de suite
        save_config(cfg)
        log.info("Mots de passe brouillés dans config.json / module.json")
    return cfg


def secrets_fichier(cfg, fn):
    """Copie de la config avec les mots de passe (TCP, MQTT) passés par `fn` (brouiller / debrouiller)."""
    out = dict(cfg)
    if out.get("tcp_motdepasse"):
        out["tcp_motdepasse"] = fn(out["tcp_motdepasse"])
    obs = out.get("observateur")
    if isinstance(obs, dict) and obs.get("motdepasse"):
        out["observateur"] = dict(obs, motdepasse=fn(obs["motdepasse"]))
    return out


def save_config(cfg):
    """config.json = réglages communs ; modules/<id>/module.json = réglages du module chargé."""
    mf = module_file()
    try:
        common = {k: v for k, v in cfg.items() if not (mf and k in MODULE_KEYS)}
        common = secrets_fichier(common, tc_commun.brouiller)        # mots de passe brouillés dans le fichier
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(common, f, indent=2, ensure_ascii=False)
        if mf:
            data = {"nom": MODULE_INFO.get("nom", ""), "cle": MODULE_INFO.get("cle", ""),
                    "reglages": secrets_fichier({k: cfg[k] for k in MODULE_KEYS if k in cfg}, tc_commun.brouiller)}
            if MODULE_INFO.get("connexion"):          # comment joindre ce module (Bluetooth ou USB)
                data["connexion"] = MODULE_INFO["connexion"]
            tmp = mf + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2, ensure_ascii=False)
            os.replace(tmp, mf)
    except Exception:
        log.exception("Enregistrement de la configuration")


class WrongModule(Exception):
    """Connexion demandée pour un profil, mais c'est un autre module qui a répondu."""


def forget_liaison(mid, address):
    """Oublie la liaison `address` mémorisée dans le profil `mid` (module.json, et en mémoire si affiché)."""
    if MODULE_INFO.get("id") == mid and (MODULE_INFO.get("connexion") or {}).get("adresse") == address:
        MODULE_INFO.pop("connexion", None)
    path = os.path.join(MODULES_DIR, mid, "module.json")
    try:
        with open(path, encoding="utf-8") as f:
            mj = json.load(f)
        if (mj.get("connexion") or {}).get("adresse") == address:
            mj.pop("connexion", None)
            tmp = path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(mj, f, ensure_ascii=False, indent=1)
            os.replace(tmp, path)
            log.info("Profil %s : liaison %s oubliée", mid, address)
    except (OSError, ValueError):
        pass


def forget_liaison_ailleurs(mid, address):
    """Une liaison (adresse Bluetooth / port USB) appartient au module qui y a répondu : on la retire des
    autres profils (ex. ancienne adresse reprise par erreur pour un autre profil)."""
    try:
        ids = os.listdir(MODULES_DIR)
    except OSError:
        return
    for other in ids:
        if other != mid and os.path.isfile(os.path.join(MODULES_DIR, other, "module.json")):
            forget_liaison(other, address)


def list_module_profiles():
    """Profils enregistrés (modules/<id>) : [{"id", "nom", "cle", "dernier"}], le plus récent d'abord ;
    « dernier » = date du dernier fichier d'historique modifié."""
    out = []
    try:
        ids = sorted(os.listdir(MODULES_DIR))
    except OSError:
        return out
    for mid in ids:
        path = os.path.join(MODULES_DIR, mid)
        if not os.path.isdir(path):
            continue
        mj = read_module_json(path)
        last = 0
        try:
            hist = os.path.join(path, "historique")
            for f in os.listdir(hist):
                last = max(last, os.path.getmtime(os.path.join(hist, f)))
        except OSError:
            pass
        if not mj and not last:
            continue
        out.append({"id": mid, "nom": mj.get("nom", "") or mid, "cle": mj.get("cle", ""), "dernier": last})
    out.sort(key=lambda m: -m["dernier"])
    return out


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
    ("moi", "nom de mon compagnon"),
    ("gps", "position de mon compagnon (latitude,longitude), ex. 50.838141,4.349876"),
    ("user", "auteur du dernier message reçu sur ce canal"),
    ("mention", "@[auteur du dernier message reçu] : le notifie dans son appli"),
    ("message", "texte du dernier message reçu sur ce canal"),
    ("snr", "SNR (dB) du dernier message reçu sur ce canal"),
    ("sauts", "nombre de sauts du dernier message reçu sur ce canal"),
    ("pong", "réponse à un ping : « Ack with X hops, SNR xx dB, RSSI xxx dBm » (dernier message reçu sur ce canal)"),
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
APP_FILES_KEEP = {"noms_canaux.json", "noms_regions.json"}   # fichiers partagés : fusionnés, jamais écrasés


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
    remplace. noms_canaux.json et noms_regions.json sont fusionnés (les noms ajoutés par l'utilisateur sont gardés).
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
                    ret = {str(x).lower() for x in mine.get("retires") or []}     # noms effacés exprès
                    added = [x for x in theirs.get("noms", []) if x not in names and str(x).lower() not in ret]
                    plus = False
                    for bloc in ("descriptions", "parents"):     # régions : on ajoute ce qui manque
                        dn = theirs.get(bloc) if isinstance(theirs.get(bloc), dict) else {}
                        dn = {k: v for k, v in dn.items() if k.lower() not in ret}
                        dm = mine.get(bloc) if isinstance(mine.get(bloc), dict) else {}
                        if set(dn) - set(dm):
                            mine[bloc], plus = {**dn, **dm}, True
                    if added or plus:
                        mine["noms"] = sorted(names + added, key=str.lower)
                        with open(cur + ".tmp", "w", encoding="utf-8") as fh:
                            json.dump(mine, fh, ensure_ascii=False, indent=1)
                        os.replace(cur + ".tmp", cur)
                except Exception:
                    log.exception("Fusion %s", f)
                continue
            shutil.copy2(new, cur + ".maj")
            os.replace(cur + ".maj", cur)
            if not IS_WIN and f.endswith((".sh", ".command")):   # le zip ne garde pas le droit d'exécution
                try:
                    os.chmod(cur, 0o755)
                except OSError:
                    pass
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
            return "position inconnue (compagnon non connecté)"
        if not lat and not lon:
            return "position non réglée sur le compagnon"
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
            "pong": self.pong(last),
        }

    @staticmethod
    def pong(m):
        """Accusé de réception d'un ping : sauts, SNR et RSSI du message reçu `m` (valeurs inconnues omises)."""
        if not m:
            return ""
        h, snr, rssi = m.get("sauts"), m.get("snr"), m.get("rssi")
        parts = [None if h is None else f"{h} hop{'' if h == 1 else 's'}",
                 None if snr is None else f"SNR {snr:g} dB", None if rssi is None else f"RSSI {rssi} dBm"]
        parts = [x for x in parts if x]
        return "Ack" + (" with " + ", ".join(parts) if parts else "")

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


# Détection des canaux, noms de canaux et de régions, journal radio : voir tc_radio.py.
# La liste par défaut des canaux reste ici (DEFAULT_NAMES).
DEFAULT_NAMES = [
    # Canaux actifs (module + détectés)
    "#public", "#lghs", "#liege", "#bruxelles", "#bemesh", "#befr", "#wallonie-fr",
    "#todayinliege",
    # Canaux belges connus (Radio-Actief, LoraMesh, Meshpot)
    "#radio-actief", "#brussels", "#namur", "#charleroi", "#hainaut", "#bw",
    "#antwerpen", "#gent", "#brugge", "#limburg", "#leuven",
]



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
           else "Le Bluetooth du Mac est désactivé : active-le dans Réglages Système > Bluetooth." if IS_MAC
           else "Le Bluetooth du PC est désactivé : active-le (paramètres du bureau, ou « bluetoothctl power on »).",
    "absent": "Aucun adaptateur Bluetooth trouvé sur ce PC (ou il est désactivé dans le Gestionnaire "
              "de périphériques)." if IS_WIN else
              "Aucun adaptateur Bluetooth trouvé (ou service bluetooth arrêté : « sudo systemctl start bluetooth »).",
    "no_le": "L'adaptateur Bluetooth de ce PC ne gère pas le Bluetooth Low Energy (BLE) nécessaire "
             "aux compagnons MeshCore.",
    "denied": ("macOS refuse l'accès au Bluetooth : Réglages Système > Confidentialité et sécurité > Bluetooth, "
               "autorise TiltoCore (ou Terminal s'il est lancé depuis le Terminal), puis relance TiltoCore.")
              if IS_MAC else "Windows refuse l'accès au Bluetooth à TiltoCore (Paramètres > Confidentialité > Radios).",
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


# ---------------------------------------------------------------- appairage Bluetooth sous Windows
class _AuthLog(logging.Handler):
    """Repère dans le journal de la librairie meshcore un refus faute d'appairage (« Insufficient Authentication ») :
    elle ne le signale pas autrement."""
    def __init__(self):
        super().__init__(logging.WARNING)
        self.vu = False

    def emit(self, rec):
        try:
            if re.search(r"Insufficient (Authentication|Encryption|Authorization)", rec.getMessage(), re.I):
                self.vu = True
        except Exception:
            pass


AUTH_LOG = _AuthLog()
logging.getLogger("meshcore").addHandler(AUTH_LOG)


async def _win_ble_infos(address, random_addr=None):
    """(appareil, informations d'appairage) Windows de cette adresse, ou (None, None). L'appareil est à fermer."""
    from winrt.windows.devices.bluetooth import BluetoothAddressType, BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation
    n = int(address.replace(":", ""), 16)
    if random_addr is None:
        dev = await BluetoothLEDevice.from_bluetooth_address_async(n)
    else:
        typ = BluetoothAddressType.RANDOM if random_addr else BluetoothAddressType.PUBLIC
        f = getattr(BluetoothLEDevice, "from_bluetooth_address_with_bluetooth_address_type_async", None)
        dev = await (f or BluetoothLEDevice.from_bluetooth_address_async)(n, typ)
    if dev is None:
        return None, None
    # infos relues : celles de l'objet ne sont pas mises à jour après un appairage
    return dev, await DeviceInformation.create_from_id_async(dev.device_information.id)


async def win_ble_appaire_etat(address, random_addr=None):
    """Windows : ce compagnon est-il appairé ? True / False / None (inconnu)."""
    dev = None
    try:
        dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=8)
        return None if info is None else bool(info.pairing.is_paired)
    except Exception as e:
        log.info("Appairage Windows non vérifiable : %s (%s)", e, type(e).__name__)
        return None
    finally:
        if dev is not None:
            dev.close()


async def win_ble_appairer(address, pin, random_addr=None):
    """Windows : appaire le compagnon avec son code PIN, sans passer par les Paramètres. Un ancien appairage (module
    reflashé…) est d'abord oublié. Renvoie (réussi, explication)."""
    dev = None
    try:
        from winrt.windows.devices.enumeration import (DevicePairingKinds, DevicePairingProtectionLevel,
                                                       DevicePairingResultStatus)
        dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=15)
        if info is None:
            return False, "Windows ne voit plus ce compagnon (éteint, trop loin, ou déjà connecté à un téléphone)."
        if info.pairing.is_paired:
            log.info("Ancien appairage Windows de %s oublié", address)
            await asyncio.wait_for(info.pairing.unpair_async(), timeout=15)
            dev.close()
            await asyncio.sleep(1)
            dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=15)
            if info is None:
                return False, "Windows ne voit plus ce compagnon : réessaie."
        custom = info.pairing.custom

        def handler(_sender, args):              # appelé par Windows, dans un autre fil
            try:
                if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
                    try:
                        args.accept(pin)
                    except TypeError:            # anciennes versions de la librairie
                        args.accept_with_pin(pin)
                else:
                    args.accept()
            except Exception:
                log.exception("Réponse à la demande d'appairage")
        token = custom.add_pairing_requested(handler)
        try:
            args = (DevicePairingKinds.PROVIDE_PIN, DevicePairingProtectionLevel.ENCRYPTION_AND_AUTHENTICATION)
            r = await asyncio.wait_for(custom.pair_with_protection_level_async(*args), timeout=45)
        finally:
            custom.remove_pairing_requested(token)
        st = r.status
        log.info("Appairage Windows de %s : %s", address, getattr(st, "name", st))
        S = DevicePairingResultStatus
        if st in (S.PAIRED, S.ALREADY_PAIRED):
            return True, ""
        if st in (S.AUTHENTICATION_FAILURE, S.AUTHENTICATION_TIMEOUT, S.INVALID_CEREMONY_DATA, S.NOT_PAIRED):
            return False, "Code PIN refusé."
        return False, (f"Windows n'a pas pu faire l'appairage ({getattr(st, 'name', st)}). Si ça se répète : Paramètres "
                       "Windows > Bluetooth > Ajouter un appareil.")
    except asyncio.TimeoutError:
        return False, "Pas de réponse du compagnon pendant l'appairage."
    except Exception as e:
        log.exception("Appairage Windows")
        return False, f"L'appairage a échoué ({e or type(e).__name__})."
    finally:
        if dev is not None:
            try:
                dev.close()
            except Exception:
                pass


def bt_code_from_error(exc):
    """Traduit une erreur de bleak « Bluetooth indisponible » en code d'état."""
    if BleakBluetoothNotAvailableError is None or not isinstance(exc, BleakBluetoothNotAvailableError):
        return None
    name = getattr(getattr(exc, "reason", None), "name", "")
    return {"NO_BLUETOOTH": "absent", "NO_BLE_CENTRAL_ROLE": "no_le", "POWERED_OFF": "off",
            "DENIED_BY_USER": "denied"}.get(name, "off")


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
        self.ecart_heure = {}           # clé d'un répéteur -> écart de son horloge avec le PC à la connexion (s)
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
        self.fw_compagnon = ""                 # version du firmware annoncée à la connexion
        self.essai = None                      # essai de connexion en cours (tâche)
        self.essais_rapides = 0                # essais rapprochés restants après une coupure
        self.coupure = None                    # moment de la dernière coupure non demandée
        self.pins = {}                         # Windows : code PIN tapé, pour un seul essai (jamais enregistré)
        self.adresses_random = {}              # adresse Bluetooth -> adresse « random » (nRF52) ou publique (ESP32)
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
        usb = self.__dict__.pop("_usb_found", [])         # ports USB trouvés par scan_all
        st = await bt_state()
        if st in BT_MESSAGES:
            log.info("Recherche impossible : Bluetooth %s", st)
            self.post("status", text="Bluetooth indisponible — " + BT_MESSAGES[st].split(" :")[0].split(" (")[0])
            self.post("error", text=BT_MESSAGES[st])
            self.post("scan", found=usb or None)
            return
        self.post("status", text="Recherche des compagnons Bluetooth (8 s)…")
        found = []
        try:
            for essai in range(6):
                try:
                    res = await BleakScanner.discover(timeout=8.0, return_adv=True)
                    break
                except Exception as e:
                    # BlueZ (Linux) : une connexion ou une recherche se termine encore
                    if "InProgress" not in str(e) or essai == 5:
                        raise
                    log.info("Recherche : Bluetooth encore occupé, nouvel essai dans 2 s")
                    self.post("status", text="Bluetooth encore occupé — la recherche démarre dans un instant…")
                    await asyncio.sleep(2)
            for addr, (dev, adv) in res.items():
                name = adv.local_name or dev.name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                log.info("Scan: %s %r rssi=%s uuids=%s", addr, name, adv.rssi, uuids)
                if IS_WIN:                 # type d'adresse, utile pour l'appairage
                    brut = getattr(dev.details, "adv", None) or getattr(dev.details, "scan", None)
                    typ = getattr(brut, "bluetooth_address_type", None)
                    if typ is not None and int(typ) in (0, 1):
                        self.adresses_random[addr] = int(typ) == 1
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
            self.post("scan", found=usb or None)
            return
        self.post("scan", found=found + usb)
        n = sum(1 for f in found if f["type"] != "autre")
        self.post("status", text=f"{n} compagnon(s) MeshCore possible(s) trouvé(s)")

    async def usb_scan(self):
        """Ports série USB (modules MeshCore branchés au PC, firmware compagnon USB)."""
        found = []
        try:
            from serial.tools import list_ports
            for pinfo in list_ports.comports():
                if pinfo.vid is None and not IS_MAC:          # ports non USB (série intégrée, Bluetooth…)
                    continue
                if IS_MAC and not pinfo.device.startswith("/dev/cu."):
                    continue
                desc = pinfo.description if pinfo.description and pinfo.description != "n/a" else pinfo.device
                found.append({"adresse": "serial:" + pinfo.device, "nom": f"USB {pinfo.device} — {desc}",
                              "rssi": None, "type": "usb"})
        except Exception as e:
            log.info("Liste des ports USB : %s", e)
        return found

    async def scan_all(self):
        """« Ajouter un module » : modules Bluetooth à portée + ports USB. La liaison en cours est arrêtée d'abord :
        sinon la reconnexion automatique occupe le Bluetooth et la recherche ne trouve rien."""
        if self.want or self.is_connected():
            await self.stop_auto()
            await asyncio.sleep(1)
        usb = await self.usb_scan()
        self._usb_found = usb
        await self.ble_scan()

    # ------------------------------------------------ reconnexion automatique
    RETRY_SECONDS = 60
    RETRY_FAST = 5              # après une coupure : essais rapprochés, toutes les 5 s...
    RETRY_FAST_N = 6            # ... 6 fois, puis toutes les minutes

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
        self.coupure = None
        self.essais_rapides = self.RETRY_FAST_N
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
        if self.essai is not None and not self.essai.done():
            # un essai en cours garderait le Bluetooth occupé (jusqu'à 90 s) : on l'interrompt
            self.essai.cancel()
            await asyncio.wait({self.essai}, timeout=12)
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
                st = "ok" if str(self.target).startswith("serial:") else await bt_state()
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
                    self.essais_rapides = max(0, self.essais_rapides - 1)
                    self.essai = asyncio.ensure_future(self._try_connect(self.target))
                    await asyncio.wait({self.essai})       # stop_auto peut l'interrompre
                    ok = False
                    if self.essai.cancelled():
                        log.info("Essai de connexion interrompu")
                    elif self.essai.exception() is not None:
                        log.error("Essai de connexion", exc_info=self.essai.exception())
                    else:
                        ok = self.essai.result()
                    if self.retry_soon and self.want:
                        delay = 5
                    elif not ok and self.want and self.coupure is not None and self.essais_rapides:
                        delay = self.RETRY_FAST
                        self.post("status", text=f"Connexion perdue — nouvel essai dans {delay} s")
                    elif not ok and self.want:
                        nxt = datetime.datetime.now() + datetime.timedelta(seconds=self.RETRY_SECONDS)
                        self.post("status", text=f"Compagnon occupé (téléphone connecté ?) ou hors de portée — "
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
            self.obs.set_state("en attente du compagnon")
        log.info("Déconnexion : %s", getattr(event, "payload", None))
        self.post("link", up=False)
        if self.want:
            self.post("status", text=f"Connexion perdue — nouvel essai dans {self.RETRY_FAST} s")
            if (getattr(event, "payload", None) or {}).get("reason") != "manual_disconnect":
                self.coupure = time.monotonic()
                self.essais_rapides = self.RETRY_FAST_N
                asyncio.get_running_loop().call_later(self.RETRY_FAST, self._essai_rapide)

    def _essai_rapide(self):
        """Quelques secondes après une coupure : réveille la reconnexion sans attendre la minute."""
        if self.want and self.wake and not self.is_connected():
            self.wake.set()

    async def bilan_coupure(self):
        """Après une coupure non demandée : note dans le journal si le compagnon a redémarré entre-temps (batterie,
        plantage) ou si seul le lien Bluetooth était tombé."""
        t0, self.coupure = self.coupure, None
        if t0 is None:
            return
        absent = time.monotonic() - t0
        await asyncio.sleep(4)                    # laisse finir les lectures de la connexion
        try:
            core = await self._q(self.mc.commands.get_stats_core()) or {}
        except Exception:
            core = {}
        if "uptime_secs" not in core:
            log.info("Reconnecté après une coupure de %d s", absent)
            return
        up, mv = int(core["uptime_secs"]), core.get("battery_mv")
        # allumé depuis moins longtemps que le début de la coupure : il a redémarré
        redem = up < time.monotonic() - t0 + 5
        log.info("Reconnecté après une coupure de %d s : %s (allumé depuis %d s, batterie %s mV)", absent,
                 "LE COMPAGNON A REDÉMARRÉ" if redem else "lien perdu, le compagnon n'a pas redémarré", up, mv)
        if redem:
            self.post("status", text="Reconnecté — le compagnon avait redémarré (batterie, câble ?)")

    async def switch_module(self, info, address):
        """Données par module : charge le dossier modules/<id> du module qui vient de se connecter
        (le crée si besoin ; y déplace les anciennes données la première fois)."""
        pub = (info.get("public_key") or "").lower()
        if not pub:
            return
        name = info.get("name", "")
        mid, path = module_dir_for(pub)
        liaison = {"adresse": address, "appareil": (self.cfg or {}).get("appareil", "") or address}
        expect, self.expect_mid = getattr(self, "expect_mid", None), None
        if expect and expect != mid:
            # la liaison mémorisée pour le profil « expect » mène à un autre module : on l'oublie
            forget_liaison(expect, address)
            if (self.cfg or {}).get("adresse") == address:
                self.cfg["adresse"] = ""
                save_config(self.cfg)
            other = read_module_json(path).get("nom") or name or mid
            log.warning("Liaison %s du profil %s : c'est le module %s (%s) qui répond — liaison oubliée",
                        address, expect, name, mid)
            raise WrongModule(f"La liaison mémorisée pour ce profil ({address}) mène au compagnon {other} "
                              f"[{mid}], pas à celui-ci : elle est oubliée. Utilise « Ajouter un compagnon… » "
                              f"pour retrouver le bon.")
        forget_liaison_ailleurs(mid, address)      # une même liaison ne peut appartenir qu'à un profil
        if os.path.normcase(path) == os.path.normcase(DATA_DIR):
            if MODULE_INFO.get("connexion") != liaison:
                MODULE_INFO["connexion"] = liaison
                save_config(self.cfg)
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
            reglages = secrets_fichier(mj.get("reglages", {}), tc_commun.debrouiller)
        for k in MODULE_KEYS:
            v = reglages.get(k, DEFAULT_CONFIG.get(k))
            cfg[k] = json.loads(json.dumps(v)) if v is not None else None
            if v is None:
                cfg.pop(k, None)
        set_data_dir(path)
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": name, "cle": pub, "connexion": liaison})
        cfg["module_courant"] = mid
        if migrate:
            cfg.pop("donnees_anciennes_adresse", None)
            cfg.pop("donnees_anciennes_reglages", None)
        if not isinstance(cfg.get("lus"), dict):
            cfg["lus"] = {}
        if name and name not in cfg.setdefault("noms_utilises", []):
            cfg["noms_utilises"].append(name)
        save_config(cfg)
        self._reload_module_data(mid, name, pub, " (anciennes données reprises)" if migrate else "")

    def _reload_module_data(self, mid, name, pub, note="", view=False):
        """4. recharger les données du module dont le dossier vient d'être choisi."""
        store = Store(LOG_DIR)
        store.load(name)
        self.store = store
        self.nb = Neighbours(self.cfg.get("hash_octets", 2))
        self.scan = ChannelScanner()
        self.scan.refused = set(self.cfg.get("canaux_refuses", []))
        self.radio = RadioLog(self)
        log.info("Module %s (%s) : données de modules\\%s%s%s", name, (pub or "")[:8], mid, note,
                 " — consultation (non connecté)" if view else "")
        self.post("module_switched", store=store, mid=mid, name=name, view=view)

    async def view_module(self, mid):
        """Consultation sans connexion : charge les données d'un autre profil (modules/<mid>) pour relire
        ses messages. Refusé si un module est connecté (ses données doivent rester les siennes)."""
        if self.is_connected():                   # pendant une recherche (module introuvable) : permis
            self.post("status", text="Déconnecte d'abord le compagnon pour consulter un autre profil.")
            return
        path = os.path.join(MODULES_DIR, mid)
        if not os.path.isdir(path):
            return
        if os.path.normcase(path) == os.path.normcase(DATA_DIR):
            self.post("module_switched", store=self.store, mid=mid, name=MODULE_INFO.get("nom", ""), view=True)
            return
        cfg = self.cfg
        self.nb.save(force=True)                  # données du profil affiché jusqu'ici
        self.scan.save(force=True)
        self.radio.save(force=True)
        save_config(cfg)
        mj = read_module_json(path)
        reglages = secrets_fichier(mj.get("reglages", {}), tc_commun.debrouiller)
        for k in MODULE_KEYS:
            v = reglages.get(k, DEFAULT_CONFIG.get(k))
            cfg[k] = json.loads(json.dumps(v)) if v is not None else None
            if v is None:
                cfg.pop(k, None)
        if not isinstance(cfg.get("lus"), dict):
            cfg["lus"] = {}
        set_data_dir(path)
        name, pub = mj.get("nom", "") or mid, mj.get("cle", "")
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": name, "cle": pub})
        if mj.get("connexion"):
            MODULE_INFO["connexion"] = mj["connexion"]
        cfg["module_courant"] = mid
        save_config(cfg)
        self._reload_module_data(mid, name, pub, view=True)

    async def _try_connect(self, target):
        await self._close_mc()
        if str(target).startswith("serial:"):
            return await self._try_connect_serial(target)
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
        if IS_WIN and not await self._appairage_windows(target):
            return False
        self.post("status", text=f"Connexion à {target}…")
        AUTH_LOG.vu = False
        log.info("Connexion à %r%s", target, " (appairage avec code PIN)" if pin else "")
        try:
            mc = await asyncio.wait_for(
                MeshCore.create_ble(target, auto_reconnect=False, pin=pin),
                timeout=90 if pin else 40)
        except asyncio.TimeoutError:
            log.warning("Délai de connexion dépassé")
            if IS_LINUX and self.essais_rapides:  # quelques essais rapprochés, puis toutes les minutes
                self.retry_soon = True
            return False
        except Exception as e:
            log.warning("Connexion impossible : %s (%s)", e, type(e).__name__)
            if IS_LINUX and ("pair" in str(e).lower() or "auth" in str(e).lower()
                             or type(e).__name__ == "BlePairingError"):
                if await bt_bonded_linux(target) is False:     # autre compagnon, autre PIN : on le redemande ici
                    self._demander_pin(target, "Appairage refusé : code PIN incorrect, ou demande annulée.")
                else:
                    self.post("error", text="Appairage Bluetooth refusé : vérifie le code PIN du compagnon "
                                            "(Réglages > MeshCore > Code PIN Bluetooth).")
            elif IS_LINUX and self.essais_rapides:
                self.retry_soon = True             # souvent : appairage du bureau qui vient de finir
            return False
        if mc is None:
            log.warning("Module introuvable ou pas de réponse")
            if IS_WIN and AUTH_LOG.vu:           # le compagnon répond, mais refuse : appairage absent ou périmé
                self._demander_pin(target, "Le compagnon refuse la connexion : il n'est pas (ou plus) appairé avec ce PC.")
            return False
        if not self.want:            # arrêt demandé pendant la connexion
            try:
                await mc.disconnect()
            except Exception:
                pass
            return False
        return await self._after_connect(mc, target)

    def _demander_pin(self, target, motif=""):
        """Arrête les essais et demande le code PIN dans TiltoCore."""
        self.want = False
        self.post("auto", on=False)
        self.post("need_pin", target=target, motif=motif)

    async def _appairage_windows(self, target):
        """Avant une connexion Bluetooth sous Windows : appaire avec le code PIN qu'on vient de taper, ou le demande pour
        un compagnon jamais utilisé et pas encore appairé. False : ne pas se connecter maintenant."""
        rnd = self.adresses_random.get(target)
        pin = self.pins.pop(target, None)
        if pin:
            self.post("status", text=f"Appairage Bluetooth de {target}…")
            ok, txt = await win_ble_appairer(target, pin, rnd)
            if not ok:
                self._demander_pin(target, txt)
            return ok and self.want
        if await win_ble_appaire_etat(target, rnd) is False:
            connu = any(((read_module_json(os.path.join(MODULES_DIR, p["id"])).get("connexion") or {}).get("adresse")
                         == target) for p in list_module_profiles())
            log.info("Compagnon %s pas appairé dans Windows (%s)", target, "déjà utilisé" if connu else "nouveau")
            if not connu:
                self._demander_pin(target)
                return False
        return True

    async def _after_connect(self, mc, target):
        """Suite commune après ouverture du lien (Bluetooth ou USB)."""
        self.mc = mc
        try:
            await self.switch_module(mc.self_info or {}, target)
        except WrongModule as e:
            # liaison choisie pour un profil, mais c'est un AUTRE module qui a répondu : on n'y bascule pas
            self.mc = None
            try:
                await mc.disconnect()
            except Exception:
                pass
            self.want = False
            self.post("auto", on=False)
            self.post("link", up=False)
            self.post("liaison_wrong", text=str(e))
            return False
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
        self.fw_compagnon = ""
        try:
            r = await mc.commands.send_device_query()
            if r.type != EventType.ERROR:
                self.max_channels = int(r.payload.get("max_channels", 8) or 8)
                self.fw_compagnon = str(r.payload.get("ver") or "")
                log.info("Firmware du compagnon : %s, modèle %s", fw_label(self.fw_compagnon), r.payload.get("model"))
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
        asyncio.ensure_future(self.heure_compagnon())
        asyncio.ensure_future(self.bilan_coupure())
        asyncio.ensure_future(self.resend_interrupted())
        asyncio.ensure_future(self.regions_voisins_loop())
        self.post("status", text=f"Connecté à {name} — {datetime.datetime.now():%H:%M:%S}")
        return True

    async def _try_connect_serial(self, target):
        """Module branché en USB (port série) : même suite que pour le Bluetooth une fois ouvert."""
        port = target[len("serial:"):]
        self.post("status", text=f"Connexion USB à {port}…")
        log.info("Connexion USB à %s", port)
        try:
            mc = await asyncio.wait_for(MeshCore.create_serial(port, 115200, auto_reconnect=False), timeout=25)
        except asyncio.TimeoutError:
            log.warning("Délai de connexion USB dépassé (%s)", port)
            return False
        except Exception as e:
            log.warning("Connexion USB impossible : %s (%s)", e, type(e).__name__)
            self.post("status", text=f"Connexion USB impossible ({port}) : {e}")
            return False
        if mc is None or not (getattr(mc, "self_info", None) or {}).get("public_key"):
            log.warning("Port %s : pas de réponse d'un module MeshCore compagnon", port)
            self.post("status", text=f"{port} : pas de réponse d'un compagnon MeshCore (firmware compagnon USB ?)")
            try:
                if mc is not None:
                    await mc.disconnect()
            except Exception:
                pass
            return False
        return await self._after_connect(mc, target)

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
            self.post("error", text="Message non envoyé : pas connecté au compagnon")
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
            self.post("error", text="Pas connecté au compagnon : renvoi impossible pour l'instant.")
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
            self.post("error", text=f"Renvoi impossible : {name} n'est pas dans les contacts du compagnon.")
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
            return False, "pas connecté au compagnon"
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

    # ------------------------------------------------------ mon compagnon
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
    def contact_connu(self, key):
        """Vrai si cette clé est dans les contacts du compagnon connecté."""
        mc = self.mc
        return bool(key and mc is not None and key in (getattr(mc, "contacts", None) or {}))

    async def remove_contact(self, key):
        """Supprime un contact du compagnon (sa fiche TiltoCore reste s'il a été entendu autrement)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        mc = self.mc
        r = await asyncio.wait_for(mc.commands.remove_contact(key), timeout=10)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError("le compagnon a refusé (contact déjà supprimé ?)")
        (getattr(mc, "contacts", None) or {}).pop(key, None)
        with self.nb.lock:
            n = self.nb.nodes.get(key)
            if n is not None:
                n["sources"] = [s for s in n.get("sources", []) if s != "contact"]
                if not n["sources"] and not n.get("paquets") and not n.get("note"):
                    self.nb.nodes.pop(key, None)            # connu seulement par ce contact
        self.nb.save(force=True)
        log.info("Contact supprimé du compagnon : %s", key[:8])

    async def add_contact_link(self, info):
        """Ajoute un contact au module depuis un lien (meshcore://contact/add… ou carte de visite)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        mc = self.mc
        key = info["key"]
        if mc.get_contact_by_key_prefix(key[:12]):
            return "déjà dans les contacts du compagnon"
        if info.get("advert"):
            r = await asyncio.wait_for(mc.commands.import_contact(info["advert"][2:]
                                                                  if info["advert"][:1] == b"\x11" else info["advert"]),
                                       timeout=10)
            if r is None or r.type == EventType.ERROR:
                r = await asyncio.wait_for(mc.commands.import_contact(info["advert"]), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le compagnon refuse cette carte de visite")
        else:
            ct = {"public_key": key, "type": int(info.get("type") or 1), "flags": 0, "out_path_len": -1,
                  "out_path": "", "out_path_hash_mode": 0, "adv_name": (info.get("name") or key[:8])[:31],
                  "last_advert": int(time.time()), "adv_lat": float(info.get("lat") or 0), "adv_lon": float(info.get("lon") or 0)}
            r = await asyncio.wait_for(mc.commands.add_contact(ct), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le compagnon refuse d'ajouter ce contact (liste pleine ?)")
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
        return "ajouté aux contacts du compagnon"

    async def read_owner(self, key, name="", typ=2, logged=False):
        """Infos propriétaire d'un répéteur (owner.info). Connecté (invité ou admin) : demande binaire, passe par
        les relais ; sinon demande anonyme (voisin direct seulement). Renvoie le texte ("" si vide) ou None."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        cmds = self.mc.commands
        res = None
        if logged and getattr(cmds, "req_owner_info_sync", None):
            ct = await self.admin_contact(key, name, typ)
            try:
                res = await asyncio.wait_for(cmds.req_owner_info_sync(ct, min_timeout=10), timeout=60)
            except Exception as e:
                log.info("Propriétaire de %s (demande connectée) : %s", name, e)
        if res is None and getattr(cmds, "req_owner_sync", None):
            res = await asyncio.wait_for(cmds.req_owner_sync(key, min_timeout=8), timeout=45)
        if res is None:
            return None
        self.note_firmware(key, res.get("firmware_version"))
        owner = str(res.get("owner") or "").strip("\x00").strip()
        if name and owner.split("\n", 1)[0].endswith(name):     # octets d'horloge contenant un \n : on recoupe
            owner = owner.split("\n", 1)[1] if "\n" in owner else ""
        self.store_owner(key, owner)
        return owner

    def store_owner(self, key, owner):
        """Mémorise l'info propriétaire dans la fiche du nœud (voisins.json)."""
        with self.nb.lock:
            n = self.nb.nodes.get(key) or self.nb._node(key)
            n["proprio"] = owner
            n["proprio_date"] = datetime.datetime.now().strftime(DT_FMT)
        self.nb.save(force=True)

    async def trace(self, aller):
        """Ping : trace par les répéteurs `aller` (identifiants hex, de moi vers la cible) et retour par le même
        chemin. Renvoie {"ms", "path": [{"hash", "snr"}…, {"snr"}]} ou None si pas de réponse."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        chemin = list(aller) + list(aller[-2::-1] if len(aller) > 1 else [])
        tag = int.from_bytes(os.urandom(4), "little") or 1
        attente = asyncio.ensure_future(self.mc.wait_for_event(
            EventType.TRACE_DATA, attribute_filters={"tag": tag}, timeout=90))
        try:
            await asyncio.sleep(0)                     # à l'écoute avant l'envoi
            t0 = time.monotonic()
            try:
                r = await asyncio.wait_for(self.mc.commands.send_trace(auth_code=0, tag=tag, path=",".join(chemin)),
                                           timeout=15)
            except asyncio.TimeoutError:
                raise RuntimeError("le compagnon ne répond pas") from None
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError(f"le compagnon refuse la trace ({getattr(r, 'payload', None)})")
            est = float((r.payload or {}).get("suggested_timeout") or 0) / 1000
            ev = await asyncio.wait_for(attente, timeout=min(60, max(est * 1.5, 4 + 2 * len(chemin))))
        except asyncio.TimeoutError:
            return None
        finally:
            attente.cancel()
        if ev is None:
            return None
        if not ev.payload.get("path"):
            raise RuntimeError("réponse reçue, mais illisible")
        return {"ms": int((time.monotonic() - t0) * 1000), "path": ev.payload["path"]}

    async def rep_neighbours(self, key, name="", typ=2):
        """Voisins directs d'un répéteur : [{pubkey (préfixe hex), secs_ago, snr}]. Demande binaire
        « neighbours » (liste complète) ; sinon commande texte « neighbors » (limitée à ~7 voisins)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        ct = await self.admin_contact(key, name, typ)
        fn = getattr(self.mc.commands, "fetch_all_neighbours", None)
        if fn:
            try:
                res = await asyncio.wait_for(fn(ct, pubkey_prefix_length=6, min_timeout=12), timeout=120)
                if res is not None:
                    return list(res.get("neighbours") or [])
            except Exception as e:
                log.info("Voisins de %s (demande binaire) : %s", name, e)
        txt = await self.admin_cmd(key, "neighbors", name, typ)
        if txt.startswith("Erreur"):
            raise RuntimeError(txt[len("Erreur : "):] if txt.startswith("Erreur : ") else txt)
        out = []
        for line in txt.replace(">", " ").split():
            p = line.split(":")
            if len(p) == 3 and all(p):
                try:
                    out.append({"pubkey": p[0].lower(), "secs_ago": int(p[1]), "snr": int(p[2]) / 4})
                except ValueError:
                    pass
        if not out and "-none-" not in txt:
            raise RuntimeError(f"réponse non comprise : {txt[:80]}")
        return out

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
            raise RuntimeError("le compagnon refuse d'ajouter ce répéteur à ses contacts (liste pleine ?)")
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
        privs = priv_keys_carte()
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
                raise RuntimeError("compagnon non connecté")
            return out
        pub = (si.get("public_key") or "").lower()
        own = [] if pub in privs else [(None, si.get("name") or self.my_name or "ce compagnon")]
        for key, name in own + list(rep_keys.items()):
            try:
                ev = await self.mc.commands.export_contact(key) if key else await self.mc.commands.export_contact()
                if ev.type != EventType.CONTACT_URI:
                    out.append((name, key or pub, "annonce indisponible (pas dans les contacts du compagnon ?)"))
                    continue
                data = json.dumps({"params": params, "links": [ev.payload["uri"]]}, separators=(",", ":"))
                sig = await self.mc.commands.sign(hashlib.sha256(data.encode("utf-8")).digest(), timeout=15)
                if sig.type != EventType.SIGNATURE:
                    out.append((name, key or pub, f"signature refusée par le compagnon ({sig.payload})"))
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
                    if res.get("code") == "ERR_COORDS_MISSING":
                        why = ("pas de position dans son annonce" + (
                            " : règle sa position (set lat, set lon), vérifie « get advert.loc » (pas none), puis "
                            "attends sa prochaine annonce" if key else
                            " : bouton « partager position » dans Mon compagnon"
                            if si.get("adv_loc_policy") == 0 else " : règle-la avec « position du PC »"))
                    else:
                        why = f"refusé : {res.get('error', '?')} ({res.get('code', code)})"
                    out.append((name, key or pub, why))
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
            return False, "Compagnon non connecté."
        mc = self.mc
        ct = await self.admin_contact(key, name, typ, lat, lon)
        flt = {"pubkey_prefix": key[:12]}
        ok_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_SUCCESS, flt, timeout=40))
        ko_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_FAILED, flt, timeout=40))
        try:
            r = await asyncio.wait_for(mc.commands.send_login(ct, pwd or ""), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return False, "Le compagnon n'a pas pu envoyer la demande de connexion."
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
            ts = (ev.payload or {}).get("server_timestamp")      # horloge du répéteur, donnée avec la connexion
            self.ecart_heure[key] = int(ts - time.time()) if ts else None
            return True, "Connecté " + ("en administrateur." if adm else "en invité (lecture seule).")
        finally:
            ok_t.cancel()
            ko_t.cancel()

    async def read_regions(self, key, timeout=12):
        """Demande anonyme (sans connexion admin) des régions relayées par un répéteur voisin direct.
        Renvoie la liste des régions (sans « * »), [] s'il ne relaie que les messages sans région, None sans réponse."""
        fn = getattr(self.mc.commands, "req_regions_sync", None) if self.mc else None
        if not fn:
            return None
        res = await asyncio.wait_for(fn(key, timeout=timeout, min_timeout=5), timeout=timeout + 15)
        if res is None:
            return None
        return [x for x in dict.fromkeys(t.strip().lstrip("#") for t in str(res).replace("\n", ",").split(","))
                if x and x != "*" and " " not in x]

    def store_regions(self, key, name, regs, source):
        """Mémorise (dans le fil de l'interface) les régions relayées par un répéteur."""
        def apply():
            allr = self.cfg.setdefault("regions_repeteurs", {})
            old = (allr.get(key) or {}).get("regions")
            ent = allr.setdefault(key, {})          # garde ce qui a été lu en admin (limite sans région…)
            ent.update({"nom": name, "regions": regs, "date": datetime.datetime.now().strftime(DT_FMT),
                        "source": source})
            save_config(self.cfg)
            if regs:
                add_region_names(regs)
            if old != regs:
                log.info("Répéteur %s : régions relayées %s (%s)", name, ", ".join(regs) or "aucune", source)
            app = getattr(self, "app", None)
            if app is not None:
                app.region_refresh()
        self.post("call", fn=apply)

    async def regions_voisins_loop(self):
        """Tant que le module est connecté : demande leurs régions aux répéteurs entendus en direct (et aux miens),
        au plus une fois par jour chacun, une demande à la fois (peu de temps radio)."""
        gen = self._reg_gen = getattr(self, "_reg_gen", 0) + 1
        fails = getattr(self, "_reg_fail", {})
        self._reg_fail = fails
        await asyncio.sleep(90)                  # laisse finir la lecture des contacts
        while self.is_connected() and self._reg_gen == gen:
            try:
                nodes, direct, _, _ = self.nb.snapshot()
                cutoff = (datetime.datetime.now() - datetime.timedelta(hours=48)).strftime(DT_FMT)
                cands = {}
                for pre, d in direct.items():
                    if (d.get("derniere") or "") < cutoff:
                        continue
                    for k, n in nodes.items():
                        if n.get("type") in (2, 3) and (n.get("cle") or "").startswith(pre.lower()):
                            cands[n["cle"]] = n.get("nom") or n["cle"][:8]
                for k, nm in (self.cfg.get("mes_repeteurs") or {}).items():
                    cands.setdefault(k, nm)
                known = self.cfg.get("regions_repeteurs") or {}
                day = (datetime.datetime.now() - datetime.timedelta(hours=24)).strftime(DT_FMT)
                for k, nm in cands.items():
                    if not self.is_connected() or self._reg_gen != gen:
                        return
                    if (known.get(k) or {}).get("date", "") > day or time.time() - fails.get(k, 0) < 6 * 3600:
                        continue
                    while getattr(self, "_extraction", False):     # la radio est prise par « Extraire la config »
                        await asyncio.sleep(5)
                    try:
                        regs = await self.read_regions(k)
                    except Exception as e:
                        log.info("Régions de %s : %s", nm, e)
                        regs = None
                    if regs is None:
                        fails[k] = time.time()
                        log.info("Régions de %s : pas de réponse (pas à portée directe ?)", nm)
                    else:
                        self.store_regions(k, nm, regs, "voisin")
                    await asyncio.sleep(20)
                    week = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime(DT_FMT)
                    if regs is not None and (nodes.get(k) or {}).get("proprio_date", "") < week:
                        try:                       # infos propriétaire (demande anonyme), une fois par semaine
                            ow = await self.read_owner(k, nm)
                            if ow is not None:
                                log.info("Propriétaire de %s : %s", nm, ow.replace("\n", " | ") or "(vide)")
                        except Exception as e:
                            log.info("Propriétaire de %s : %s", nm, e)
                        await asyncio.sleep(20)
            except Exception:
                log.exception("Lecture des régions des répéteurs voisins")
            await asyncio.sleep(3600)

    async def admin_cmd(self, key, cmd, name="", typ=2, delai=45, etiq=""):
        """Commande CLI envoyée au répéteur ; renvoie sa réponse (texte). delai : attente de la réponse ; etiq : voir
        _admin_cmd1."""
        if not self.is_connected():
            return "Erreur : compagnon non connecté."
        locks = self.__dict__.setdefault("_admin_locks", {})
        lock = locks.setdefault(key, asyncio.Lock())
        async with lock:                       # une commande à la fois par répéteur (sinon réponses mélangées)
            rep = await (self._admin_cmd1(key, cmd, name, typ, delai, etiq) if etiq else self._admin_cmd1(key, cmd, name, typ))
        if cmd.strip() == "ver":
            self.note_firmware(key, rep)
        return rep

    def note_firmware(self, key, v):
        """Version de firmware donnée par un nœud : retenue pour sa fiche."""
        v = str(v or "").lstrip("> ").strip()
        if not re.match(r"v?\d+\.\d+", v):
            return
        with self.nb.lock:
            n = self.nb.nodes.get(key)
            if n is not None:
                n["firmware"], n["firmware_src"] = v[:60], "ver"
                n["firmware_date"] = datetime.datetime.now().strftime(DT_FMT)
        self.nb.save(force=True)
        self.post("fiche_fw", cle=key)

    async def _admin_cmd1(self, key, cmd, name="", typ=2, delai=45, etiq=""):
        """etiq (2 caractères) : MeshCore et ZephCore la renvoient devant la réponse (« 07|… ») ; une réponse en retard à une
        autre commande est alors reconnue et ignorée."""
        mc = self.mc
        ct = await self.admin_contact(key, name, typ)
        envois = self.__dict__.setdefault("_admin_envois", {})
        while int(time.time()) == envois.get(key):   # deux commandes dans la même seconde : le répéteur ignore la 2e
            await asyncio.sleep(0.05)
        fin = time.time() + delai

        def attente():
            return asyncio.ensure_future(mc.dispatcher.wait_for_event(
                EventType.CONTACT_MSG_RECV, {"pubkey_prefix": key[:12]}, timeout=max(0.1, fin - time.time())))
        waiter = attente()
        try:
            envois[key] = int(time.time())
            if etiq:
                cmd = f"{etiq}|{cmd}"
            r = await asyncio.wait_for(mc.commands.send_cmd(ct, cmd), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return "Erreur : le compagnon n'a pas pu envoyer la commande."
            while True:
                ev = await waiter
                if ev is None:
                    return "Erreur : pas de réponse du répéteur (hors de portée, ou pas connecté en admin)."
                txt = (ev.payload or {}).get("text", "")
                if etiq and re.match(r"\d\d\|", txt):
                    if txt[:2] != etiq:              # réponse tardive à une commande d'avant
                        waiter = attente()
                        continue
                    txt = txt[3:]
                return txt.strip() or "(réponse vide)"
        finally:
            waiter.cancel()

    async def admin_envoi(self, key, cmd, name="", typ=2):
        """Commande CLI sans réponse attendue (« clkreboot » : le répéteur redémarre aussitôt). Vrai si envoyée."""
        if not self.is_connected():
            return False
        lock = self.__dict__.setdefault("_admin_locks", {}).setdefault(key, asyncio.Lock())
        async with lock:
            ct = await self.admin_contact(key, name, typ)
            r = await asyncio.wait_for(self.mc.commands.send_cmd(ct, cmd), timeout=10)
            return r is not None and r.type != EventType.ERROR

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

    async def heure_compagnon(self):
        """À chaque connexion et lecture de « Mon compagnon » : horloge du compagnon réglée sur celle du PC si elle
        retarde (jamais reculée : MeshCore le refuse). Ne passe pas par la radio. Renvoie le texte du résultat, ou ""."""
        mc = self.mc
        if mc is None or not (self.cfg or {}).get("heure_auto", True):
            return ""
        t = (await self._q(mc.commands.get_time()) or {}).get("time")
        if not t:
            return ""
        ecart = int(t - time.time())
        txt = ""
        if ecart > 5:
            txt = f"Horloge du compagnon en avance de {tc_commun.duree_texte(ecart)} : MeshCore refuse de la reculer"
        elif ecart < -1:
            ok = await self._q(mc.commands.set_time(int(time.time()))) is not None
            txt = (f"Horloge du compagnon mise à l'heure du PC (elle retardait de {tc_commun.duree_texte(ecart)})" if ok
                   else "Horloge du compagnon : mise à l'heure refusée")
        log.info("%s", txt or f"Horloge du compagnon à l'heure (écart {ecart:+d} s)")
        if txt and abs(ecart) > 60:
            self.post("status", text=txt)
        return txt

    async def node_info(self):
        """Rassemble toutes les informations disponibles sur le module connecté."""
        if not self.is_connected():
            return None
        mc = self.mc
        info = {"self": dict(mc.self_info or {})}
        info["device"] = await self._q(mc.commands.send_device_query())
        info["bat"] = await self._q(mc.commands.get_bat())
        info["time"] = await self._q(mc.commands.get_time())
        t = (info["time"] or {}).get("time")
        if t and t - time.time() < -5 and (self.cfg or {}).get("heure_auto", True):     # elle retarde : corrigée
            info["heure_msg"] = await self.heure_compagnon()
            info["time"] = await self._q(mc.commands.get_time())
        for k, fn in (("core", "get_stats_core"), ("radio", "get_stats_radio"),
                      ("packets", "get_stats_packets")):
            f = getattr(mc.commands, fn, None)
            info[k] = await self._q(f()) if f else None
        tel = await self._q(mc.commands.get_self_telemetry())
        info["telemetry"] = (tel or {}).get("lpp") if tel else None
        info["scope"] = self.default_scope
        info["gps"] = await self.gps_etat(info["telemetry"])
        if (info["gps"] or {}).get("fix"):       # position tenue à jour par le GPS : plus récente que self_info
            info["self"].update(adv_lat=info["gps"]["lat"], adv_lon=info["gps"]["lon"])
        return info

    async def gps_etat(self, tel=None):
        """Puce GPS du compagnon : {"on", "fix", "lat", "lon", "alt"}, ou None si le firmware n'en a pas détecté
        (il ne propose le réglage « gps » que s'il a trouvé la puce au démarrage)."""
        v = await self._q(self.mc.commands.get_custom_vars())
        if not v or "gps" not in v:
            return None
        g = {"on": v["gps"] == "1", "fix": False, "lat": None, "lon": None, "alt": None}
        pos = next((x.get("value") for x in tel or [] if isinstance(x, dict) and x.get("type") == "gps"), None)
        if g["on"] and isinstance(pos, dict):
            g.update(lat=pos.get("latitude"), lon=pos.get("longitude"), alt=pos.get("altitude"))
            g["fix"] = bool(g["alt"] and (g["lat"] or g["lon"]))   # altitude à 0 : ancienne position, pas encore de calcul
        return g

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
        "  partage <oui|non>        mettre la position dans les annonces (nécessaire pour la carte MeshCore)",
        "  gps <oui|non>            allumer ou éteindre la puce GPS (si le compagnon en a une)",
        "  region <nom>             région par défaut (ex. region be ; region aucune)",
        "  hash <1|2|3>             taille des identifiants de nœud dans les chemins (octets)",
        "  contacts [n]             derniers contacts (n = nombre, 20 par défaut)",
        "  channels                 canaux du compagnon",
        "  reboot                   redémarrer le compagnon",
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
            return "Erreur : compagnon non connecté."
        mc = self.mc
        c = mc.commands

        def ok(r, msg):
            return msg if r is not None else "Erreur : commande refusée par le compagnon."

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
            return "Paramètres radio modifiés (un redémarrage du compagnon peut être nécessaire)."
        if cmd == "coords":
            if len(args) != 2:
                return "Usage : coords <latitude> <longitude>   (ex. coords 50.61 5.49)"
            r = await self._q(c.set_coords(float(args[0].rstrip(",")), float(args[1])))
            if r is None:
                return "Erreur : position refusée."
            await self._q(c.send_appstart())
            return f"Position réglée sur {args[0].rstrip(',')}, {args[1]}." + (
                "\nAttention : elle n'est pas dans tes annonces (donc pas sur les cartes). Pour l'y mettre : partage oui"
                if (mc.self_info or {}).get("adv_loc_policy") == 0 else "")
        if cmd == "gps":
            g = await self.gps_etat()
            if g is None:
                return "Pas de puce GPS détectée sur ce compagnon."
            if len(args) != 1 or args[0].lower() not in ("oui", "non"):
                return f"Puce GPS : {'allumée' if g['on'] else 'éteinte'}\nUsage : gps <oui|non>"
            oui = args[0].lower() == "oui"
            if await self._q(c.set_custom_var("gps", "1" if oui else "0")) is None:
                return "Erreur : réglage refusé par le compagnon."
            return "Puce GPS allumée : elle cherche les satellites (plusieurs minutes parfois)." if oui else \
                "Puce GPS éteinte."
        if cmd == "partage":
            cur = (mc.self_info or {}).get("adv_loc_policy")
            if len(args) != 1 or args[0].lower() not in ("oui", "non"):
                return ("Position dans les annonces : " + ("?" if cur is None else "oui" if cur else "non")
                        + "\nUsage : partage <oui|non>")
            oui = args[0].lower() == "oui"
            if cur is None or bool(cur) != oui:
                r = await self._q(c.set_advert_loc_policy(1 if oui else 0))
                if r is None:
                    return "Erreur : réglage refusé par le compagnon."
                await self._q(c.send_appstart())
            return "La position est maintenant dans tes annonces." if oui else \
                "La position n'est plus dans tes annonces."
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
                return (f"Région par défaut du compagnon : {self.default_scope or 'aucune'}\n"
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
    "STATUS                 etat de la liaison avec le compagnon",
    "CHANNELS               liste des canaux du compagnon (index<TAB>nom)",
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
AUTOSTART_PLIST = os.path.join(os.path.expanduser("~"), "Library", "LaunchAgents", "net.tchiniss.tiltocore.plist")


def _plist_args(cmd):
    """« "python" "script" --reduit » -> liste d'arguments."""
    import shlex
    return shlex.split(cmd)


MAC_APP = os.path.join(os.path.expanduser("~"), "Applications", "TiltoCore.app")


def autostart_command(reduced=True):
    """Commande lancée à l'ouverture de session (pythonw du venv sous Windows, sans console ; sous macOS
    l'application TiltoCore créée par installer_mac.command, qui a l'autorisation Bluetooth)."""
    if IS_MAC and os.path.isdir(MAC_APP):
        return f'"/usr/bin/open" "{MAC_APP}"' + (" --args --reduit" if reduced else "")
    return f'"{venv_python(gui=True)}" "{os.path.abspath(__file__)}"' + (" --reduit" if reduced else "")


def desktop_entry(cmd, autostart=False):
    """Fichier .desktop (Linux) : raccourci du menu des applications ou démarrage automatique."""
    icon = os.path.join(APP_DIR, "tiltocore.png")
    return ("[Desktop Entry]\nType=Application\nName=TiltoCore\nComment=Client MeshCore (Bluetooth)\n"
            f"Exec={cmd}\nPath={APP_DIR}\nIcon={icon}\nTerminal=false\nCategories=Network;HamRadio;\n"
            + ("X-GNOME-Autostart-enabled=true\n" if autostart else "StartupWMClass=Tk\n"))


def autostart_get():
    """Commande enregistrée pour le démarrage de session (registre Run sous Windows,
    ~/.config/autostart sous Linux, ~/Library/LaunchAgents sous macOS), ou None."""
    if IS_MAC:
        try:
            import plistlib
            with open(AUTOSTART_PLIST, "rb") as f:
                args = plistlib.load(f).get("ProgramArguments") or []
            if len(args) < 2:
                return None
            return f'"{args[0]}" "{args[1]}"' + "".join(" " + a for a in args[2:])   # même forme que autostart_command
        except Exception:
            return None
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
    if IS_MAC:
        import plistlib
        if on:
            os.makedirs(os.path.dirname(AUTOSTART_PLIST), exist_ok=True)
            with open(AUTOSTART_PLIST, "wb") as f:
                plistlib.dump({"Label": "net.tchiniss.tiltocore", "ProgramArguments": _plist_args(autostart_command(reduced)),
                               "WorkingDirectory": APP_DIR, "RunAtLoad": True, "ProcessType": "Interactive"}, f)
        else:
            try:
                os.remove(AUTOSTART_PLIST)
            except FileNotFoundError:
                pass
        log.info("Démarrage avec la session macOS : %s", autostart_command(reduced) if on else "désactivé")
        return True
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
        # macOS : pystray exige le fil principal, déjà occupé par tkinter -> pas d'icône dans la barre des
        # menus ; la fenêtre se réduit dans le Dock et les notifications passent par osascript.
        self.ok = pystray is not None and not IS_MAC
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
        except Exception as e:
            if getattr(self, "arret", False):    # pystray (Linux) : notification déjà disparue à la fermeture
                log.info("Icône de notification fermée (%s)", e)
            else:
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
        """Notification : bulle Windows, notification du bureau sous Linux (notify-send), centre de
        notifications sous macOS (osascript)."""
        if IS_MAC:
            try:
                import subprocess

                def q(t):
                    return '"' + str(t).replace("\\", "\\\\").replace('"', '\\"') + '"'
                subprocess.Popen(["osascript", "-e", f"display notification {q(text[:250])} with title "
                                  f"{q('TiltoCore')} subtitle {q(title[:60])}"],
                                 stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                return True
            except Exception as e:
                log.info("Notification macOS : %s", e)
                return False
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
        self.arret = True
        if self.ok:
            try:
                self.icon.stop()
            except Exception:
                pass


# Fenêtres secondaires (macros, infos et ajout de canal, chemins, paquets radio, notes…) : voir tc_fenetres.py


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
        if self.cfg.get("regions_connues"):       # ancien emplacement : maintenant dans noms_regions.json
            add_region_names(self.cfg.pop("regions_connues"))
            save_config(self.cfg)
        if import_old_automations(self.cfg):
            save_config(self.cfg)
        self.worker.cfg = self.cfg
        self.worker.app = self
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
        self.dev_var = tk.StringVar(value=self.device_label())
        self.liaison_win = None
        self.btn_liaison = ttk.Button(top, text="Liaison compagnon…", command=lambda: LiaisonWindow.open(self))
        self.btn_liaison.pack(side="left")
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=(8, 2))
        Tooltip(self.btn_liaison, "Compagnons (profils) de ce PC : choisir, connecter, déconnecter, ajouter.\n"
                                  "Le compagnon affiché est dans le titre et en bas à gauche.")
        self.conn_frame = ttk.Frame(top)          # anciens boutons de connexion (gardés, non affichés)
        self.btn_scan = ttk.Button(self.conn_frame, text="Rechercher…", command=self.on_scan)
        self.btn_connect = ttk.Button(self.conn_frame, text="Connecter", command=self.on_connect)
        self.btn_disconnect = ttk.Button(self.conn_frame, text="Déconnecter", command=self.on_disconnect)
        self.btn_view = ttk.Button(self.conn_frame, text="Consulter…", command=self.open_profiles)
        Tooltip(self.btn_view, "Sans compagnon connecté : relire les messages d'un autre compagnon (profil).\n"
                               "Chaque compagnon a ses propres données (dossier modules\\xxxx).")
        self.viewing = False
        self.set_conn_buttons(False)
        ttk.Button(top, text="Voisins…", command=self.open_nb).pack(side="left", padx=(8, 2))
        ttk.Button(top, text="Radio…", command=self.open_radio).pack(side="left", padx=2)
        ttk.Button(top, text="Mon compagnon…", command=self.open_node).pack(side="left", padx=2)
        ttk.Button(top, text="Outils…", command=lambda: ToolsWindow(self)).pack(side="left", padx=2)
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
        self.status_lbl = ttk.Label(bottombar, textvariable=self.status_var, foreground="#555")
        self.status_lbl.pack(side="left")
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
        btns = ttk.Frame(left)
        btns.pack(side="bottom", fill="x", pady=4)        # d'abord : toujours visibles
        lf = ttk.Frame(left)
        lf.pack(fill="both", expand=True)
        self.lst = tk.Listbox(lf, exportselection=False, font=(UI_FONT, 11))
        lsb = ttk.Scrollbar(lf, command=self.lst.yview)
        self.lst.configure(yscrollcommand=lsb.set)
        lsb.pack(side="right", fill="y")
        self.lst.pack(side="left", fill="both", expand=True)
        self.lst.bind("<<ListboxSelect>>", self.on_select)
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
        self.title_var = tk.StringVar(value="Connecte-toi au compagnon pour commencer")
        ttk.Label(head, textvariable=self.title_var, font=(UI_FONT, 12, "bold")).pack(side="left")
        self.tri_var = tk.BooleanVar(value=bool(self.cfg.get("tri_envoi", True)))
        ttk.Checkbutton(head, text="Trier par heure d'envoi", variable=self.tri_var,
                        command=self.on_tri).pack(side="right")
        legend = ttk.Frame(right)
        legend.pack(fill="x", pady=(0, 2))
        for txt, bg in (("reçu", "#ffffff"), ("émis", "#e3eefc"), ("nouveau", "#fff1a8"),
                        ("on te cite", "#e2f6e2")):
            tk.Label(legend, text=f" {txt} ", bg=bg, relief="solid", bd=1,
                     font=(UI_FONT, 8)).pack(side="left", padx=(0, 4))
        self.reg_lbl = ttk.Label(legend, text="Région :", font=(UI_FONT, 8))
        self.reg_lbl.pack(side="left", padx=(10, 2))
        self.reg_var = tk.StringVar()
        self.reg_cb = ttk.Combobox(legend, textvariable=self.reg_var, width=30, state="disabled",
                                   font=(UI_FONT, 8), postcommand=self.region_choices)
        self.reg_cb.pack(side="left")
        self.reg_cb.bind("<<ComboboxSelected>>", self.on_region_pick)
        Tooltip(self.reg_cb, "Région des messages que tu envoies sur ce canal (mémorisée par canal).\n"
                             "« Par défaut » = région par défaut du compagnon ; « Aucune région » = message relayé "
                             "partout.\nLes répéteurs ne relaient un message avec région que s'ils ont cette région.\n"
                             "En haut : les régions relayées par tes répéteurs (lues dans leur configuration).")
        txt_frame = self.txt_frame = ttk.Frame(right)
        txt_frame.pack(fill="both", expand=True)
        self.txt = tk.Text(txt_frame, wrap="word", state="disabled", font=(UI_FONT, 10), height=8)
        sb = ttk.Scrollbar(txt_frame, command=self.txt.yview)
        self._txt_at_end = True

        def txt_scroll(first, last, sb=sb):
            sb.set(first, last)
            self._txt_at_end = float(last) >= 0.999
        self.txt.configure(yscrollcommand=txt_scroll)
        # fenêtre rapetissée : si on était sur les derniers messages, on y reste
        self.txt.bind("<Configure>", lambda e: self._txt_at_end and self.txt.see("end"), add="+")
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.txt.pack(side="left", fill="both", expand=True)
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
        self.txt.tag_configure("cite_line", background="#e2f6e2")       # on m'interpelle : @[mon nom]
        self.txt.tag_raise("cite_line")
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
        # placée avant la zone des messages : c'est elle qui rapetisse, la saisie reste visible
        bottom.pack(side="bottom", fill="x", pady=(4, 0), before=txt_frame)
        self.msg_var = tk.StringVar()
        self.entry_box = ttk.Entry(bottom, textvariable=self.msg_var, font=(UI_FONT, 11))
        self.entry_box.pack(side="left", fill="x", expand=True)
        self.entry_box.bind("<Return>", lambda e: self.on_send())
        self.count_var = tk.StringVar(value="")
        ttk.Label(bottom, textvariable=self.count_var, width=8).pack(side="left")
        ttk.Button(bottom, text="Macros…", command=self.open_macros).pack(side="left", padx=(0, 4))
        self.btn_send = ttk.Button(bottom, text="Envoyer", command=self.on_send, state="disabled")
        self.btn_send.pack(side="left")
        self.msg_var.trace_add("write", lambda *a: self.update_count())
        body.add(right, weight=4)

        root.protocol("WM_DELETE_WINDOW", self.ask_close)
        self._esc = [False, 0.0]               # [touche tenue, instant du dernier appui]
        self._esc_ferme = 0.0                  # instant où Échap a fermé une fenêtre secondaire
        root.bind_all("<Escape>", self.on_escape, add="+")
        root.bind_all("<KeyRelease-Escape>", lambda e: self._esc.__setitem__(0, False), add="+")
        listen_for_instances(self.ui_queue)
        self.tray = Tray(self.ui_queue)
        root.bind("<Unmap>", self.on_unmap)
        root.after(50, self.initial_view)
        root.after(100, self.update_upd_label)
        root.after(20000, self.maybe_check_updates)
        self._maj_app_after = None             # prochaine vérification programmée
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
        elif not list_module_profiles():           # premier lancement : choisir / ajouter un module
            root.after(600, lambda: LiaisonWindow.open(self))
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
            if not rows and self.est_relais(pv[k].get("cle")):      # répéteur ajouté en contact : pas une conversation
                (self.cfg.get("privees") or {}).pop(k, None)
                del last[k]
        for k in sorted(last, key=lambda k: last[k], reverse=True):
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
            name += "  (absent du compagnon)"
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

    # ------------------------------------------------ touche Échap
    # Une fenêtre peut porter deux fonctions : esc_busy() = opération en cours (Échap ignoré) et
    # esc_dirty() = saisie non enregistrée (confirmation demandée) ; esc_attend() = pareil, mais sa croix pose
    # déjà la question (réglages).
    @staticmethod
    def _esc_state(top, name):
        fn = getattr(top, name, None)
        try:
            return bool(fn and fn())
        except Exception:
            return False

    def on_escape(self, ev):
        """Échap : ferme la fenêtre active comme sa croix. Dans la fenêtre principale : ferme d'abord la fenêtre
        secondaire du dessus s'il y en a une ; sinon la réduit."""
        now = time.time()
        held, last = self._esc
        self._esc = [True, now]
        if held and now - last < 1.2:          # touche restée enfoncée : ne pas fermer les fenêtres en cascade
            return
        w = ev.widget
        if isinstance(w, (str, tk.Menu)):      # liste déroulante ouverte, boîte système, fenêtre déjà fermée
            return
        try:
            if not w.winfo_exists():
                return
            top = w.winfo_toplevel()
            if top is self.root:
                if now - self._esc_ferme < 0.7:    # une fenêtre vient de se fermer : même geste, on s'arrête là
                    return
                top = self._secondaire_du_dessus() or self.root
            else:                              # boîte ouverte depuis cette fenêtre, sans avoir pris le clavier :
                top = self._boite_de(top) or top       # c'est elle qu'on ferme, pas la fenêtre derrière
            if top is self.root:
                self.root.iconify()            # on_unmap : ferme ou réduit les autres, range près de l'horloge
            elif top.overrideredirect():       # bulle d'aide, liste de suggestions
                return
            elif self._esc_state(top, "esc_busy"):
                return
            elif not self._esc_state(top, "esc_dirty") or messagebox.askyesno(
                    "TiltoCore", "Fermer sans garder ce que tu as modifié ?", parent=top, icon="warning",
                    default="no"):
                cmd = top.protocol("WM_DELETE_WINDOW")
                if cmd:
                    top.tk.call(cmd)
                else:
                    top.destroy()
                self._esc[1] = self._esc_ferme = time.time()     # après la fermeture (elle peut être lente)
        except tk.TclError:
            pass

    def _boite_de(self, top):
        """Boîte visible ouverte depuis la fenêtre `top` (la plus en avant s'il y en a plusieurs), ou None."""
        subs = [x for x in self._sous_fenetres(top) if x.winfo_viewable() and not x.overrideredirect()]
        if len(subs) < 2:
            return subs[0] if subs else None
        try:
            pile = [str(x) for x in self.root.tk.splitlist(self.root.tk.call("wm", "stackorder", "."))]
            return max(subs, key=lambda x: pile.index(str(x)) if str(x) in pile else -1)
        except tk.TclError:
            return subs[-1]

    def _secondaire_du_dessus(self):
        """Fenêtre secondaire visible la plus en avant, ou None (bulles d'aide ignorées)."""
        try:
            pile = self.root.tk.splitlist(self.root.tk.call("wm", "stackorder", "."))
        except tk.TclError:
            return None
        for nom in reversed(pile):
            try:
                x = self.root.nametowidget(nom)
                if x is not self.root and isinstance(x, tk.Toplevel) and x.winfo_viewable() \
                        and not x.overrideredirect():
                    return x
            except (KeyError, tk.TclError):
                continue
        return None

    def on_unmap(self, event):
        if event.widget is self.root and self.root.state() == "iconic":
            self.root.after_idle(self.close_secondary)
        if (event.widget is self.root and self.tray.ok
                and self.cfg.get("reduire_dans_zone_notif", True)
                and self.root.state() == "iconic"):
            self.root.withdraw()

    @staticmethod
    def _sous_fenetres(w):
        """Toutes les fenêtres (Toplevel) ouvertes depuis `w`, à tous les niveaux."""
        for x in w.winfo_children():
            if isinstance(x, tk.Toplevel):
                yield x
            yield from App._sous_fenetres(x)

    def close_secondary(self, keep_liaison=False, demander=False):
        """Fenêtre principale réduite : fermer les fenêtres secondaires (avec leur propre bouton de fermeture, pour
        qu'elles enregistrent ce qu'il faut, ex. une note), SAUF celles où une opération est en cours (flash…) ou
        une saisie n'est pas enregistrée : elles sont seulement réduites.
        demander=True (« Fermer les boîtes ») : la croix des réglages pose sa question, et son refus est respecté."""
        lw = getattr(self.liaison_win, "win", None) if keep_liaison and self.liaison_win else None
        # changement de profil (keep_liaison) : rien ne doit rester avec les données du compagnon précédent
        garder = ("esc_busy",) if keep_liaison else ("esc_busy", "esc_dirty") if demander else \
            ("esc_busy", "esc_dirty", "esc_attend")
        for top in [w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel) and w is not lw]:
            try:
                if not top.winfo_exists():
                    continue
                subs = list(self._sous_fenetres(top))
                if any(self._esc_state(t, k) for t in [top] + subs for k in garder):
                    try:
                        top.iconify()
                    except tk.TclError:        # liée à la fenêtre principale : disparaît et revient avec elle
                        pass
                    continue
                for sub in reversed(subs):
                    self._close_top(sub)
                self._close_top(top, force=keep_liaison or not self._esc_state(top, "esc_attend"))
            except Exception:
                log.exception("Fermeture d'une fenêtre secondaire")

    @staticmethod
    def _close_top(top, force=True):
        if not top.winfo_exists():
            return
        cmd = top.protocol("WM_DELETE_WINDOW")
        if cmd:
            top.tk.call(cmd)
        if force and top.winfo_exists():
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
            if not self.cite_moi(m["texte"], [self.my_name]):
                return
        self._notif_queue = getattr(self, "_notif_queue", [])
        self._notif_queue.append(m)
        if len(self._notif_queue) == 1:
            self.root.after(3000, self._flush_notifs)     # attend 3 s pour regrouper

    @staticmethod
    def cite_moi(text, noms):
        """Le texte contient-il @[un de mes noms] ? (majuscules, espaces et variantes d'emoji ignorés)"""
        def norm(t):
            return re.sub(r"[\s\ufe0e\ufe0f]+", "", t or "").casefold()
        t = norm(text)
        return any(n and f"@[{n}]" in t for n in map(norm, noms))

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
        if hasattr(self, "btn_view"):
            self.btn_view.configure(state="disabled" if self.connected else "normal")
        self.update_hint(e)

    def update_hint(self, e):
        """Explique pourquoi on ne peut pas émettre sur le canal affiché."""
        text, link = "", False
        if e and e.get("det"):
            text = "Canal détecté à la radio : installe-le sur le compagnon pour pouvoir y émettre."
            link = self.connected
            if not self.connected:
                text += " (compagnon non connecté)"
        elif e and e.get("orphan"):
            text = "Ce canal n'est plus sur le compagnon : réinstalle-le pour pouvoir y émettre."
        if text:
            self.hint_var.set(text)
            if link:
                self.hint_link.pack(side="left", padx=(4, 6))
            else:
                self.hint_link.pack_forget()
            self.hint_bar.pack(side="bottom", fill="x", pady=(4, 0), before=self.txt_frame)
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
            my_names = {self.my_name} | {m["de"] for m in msgs if m["sortant"]}      # nom actuel et anciens
            last_day = None
            for m in msgs:
                when = m["envoi"] if self.tri_var.get() else m["recu"]
                if when.date() != last_day:
                    last_day = when.date()
                    self.txt.insert("end", f"— {JOURS[when.weekday()]} {when:%d/%m/%Y} —\n", "day")
                line = self.txt.index("end-1c")
                self.txt.insert("end", f"{when:%H:%M} ", "time")
                if m["sortant"]:
                    tag = f"nk{len(self.link_urls)}"            # moi : clic droit = mon compagnon, paquet relayé
                    self.link_urls[tag] = m["de"]
                    self.txt.insert("end", m["de"], ("me", tag))
                    self.txt.tag_bind(tag, "<Button-3>", lambda ev, mm=m: self.my_menu(ev, mm) or "break")
                    self.txt.insert("end", " : ", "me")
                else:
                    # nom cliquable : insère @[nom] dans la zone de saisie
                    tag = f"nk{len(self.link_urls)}"
                    self.link_urls[tag] = m["de"]
                    self.txt.insert("end", m["de"], ("sender", "nick", tag))
                    self.txt.tag_bind(tag, "<Button-1>", lambda ev, n=m["de"]: self.mention(n) or "break")
                    self.txt.tag_bind(tag, "<Button-3>", lambda ev, mm=m: self.nick_menu(ev, mm["de"], mm) or "break")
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
                else:
                    new = m["n"] and m["n"] > self.new_floor
                    if self.cite_moi(m["texte"], my_names):       # vert ; nouveau : heure et nom en jaune
                        self.txt.tag_add("cite_line", start, "end-1c")
                        if new:
                            self.txt.tag_add("new_line", line, start)
                    elif new:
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
            messagebox.showinfo("TiltoCore", f"Le canal {name} n'est pas installé. Connecte le compagnon pour "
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

    def nick_menu(self, ev, name, m=None):
        mnu = tk.Menu(self.root, tearoff=0)
        mnu.add_command(label="Infos… (fiche, note)", command=lambda: node_info_by_name(self, name))
        mnu.add_command(label=f"Mentionner @[{name}]", command=lambda: self.mention(name))
        if m:                                  # valeurs de CE message (pas du dernier reçu, comme &pong)
            ack = self.worker.macros.pong(m)
            mnu.add_command(label=f"Répondre au ping ({ack})", command=lambda: self.mention(name, ack + " "))
        mnu.add_command(label="Message privé…", command=lambda: self.open_private_by_name(name))
        mnu.add_command(label="Relais d'où il émet le plus souvent…",
                        command=lambda: open_sender_relays(self, name))
        if m:
            pk = paquets_du_message(self.worker, m)
            mnu.add_separator()
            if pk:
                reg = region_paquet(self.worker, pk[0])
                reg = "sans région" if not reg else "région inconnue" if reg == "?" else f"région : {reg}"
                mnu.add_command(label=f"Voir le paquet radio… ({reg})", command=lambda: PacketWindow(self, pk[0], pk))
            else:
                mnu.add_command(label="Paquet radio : pas dans le journal", state="disabled")
        mnu.tk_popup(ev.x_root, ev.y_root)

    def my_menu(self, ev, m):
        """Clic droit sur mon nom (message que j'ai envoyé) : mon compagnon et le paquet tel que relayé."""
        mnu = tk.Menu(self.root, tearoff=0)
        mnu.add_command(label="Mon compagnon… (infos, console)", command=self.open_node)
        if not (self.entry(self.cur) or {}).get("pv"):
            pk = paquets_du_message(self.worker, m)
            mnu.add_separator()
            if pk:
                reg = region_paquet(self.worker, pk[0])
                reg = "sans région" if not reg else "région inconnue" if reg == "?" else f"région : {reg}"
                mnu.add_command(label=f"Voir le paquet radio… (entendu relayé {len(pk)} fois, {reg})",
                                command=lambda: PacketWindow(self, pk[0], pk))
            else:
                mnu.add_command(label="Paquet radio : pas entendu relayé (aucun répéteur ne l'a renvoyé "
                                      "à portée)", state="disabled")
        mnu.tk_popup(ev.x_root, ev.y_root)

    def ask_ble_pin(self, target, motif=""):
        """Compagnon pas encore appairé avec ce PC (Windows, Linux) : demande son code PIN Bluetooth, puis réessaie."""
        from tkinter import simpledialog
        self.status_var.set("Code PIN Bluetooth nécessaire pour le premier appairage")
        parent = self.root
        try:
            if self.liaison_win and self.liaison_win.win.winfo_exists():
                parent = self.liaison_win.win
        except tk.TclError:
            pass
        pin = simpledialog.askstring(
            "TiltoCore — appairage Bluetooth",
            (motif or f"Le compagnon {self.cfg.get('appareil') if self.cfg.get('adresse') == target else target} n'est "
             "pas encore appairé avec ce PC.") + "\n\n"
            "Ferme d'abord MeshCore sur le téléphone : un compagnon ne parle qu'à un seul appareil à la fois.\n\n"
            "Code PIN Bluetooth du compagnon (affiché sur son écran, ou 123456 par défaut) :",
            initialvalue="123456", parent=parent)
        pin = (pin or "").strip()
        if not pin:
            self.status_var.set("Connexion annulée (pas de code PIN)")
            return
        if not re.fullmatch(r"[0-9]{1,6}", pin):
            messagebox.showwarning("TiltoCore", "Le code PIN doit faire 1 à 6 chiffres.")
            return self.ask_ble_pin(target, motif)
        if IS_WIN:                             # Windows retient l'appairage : le PIN ne sert qu'une fois
            self.worker.pins[target] = pin.zfill(6)
        else:
            self.cfg["pin_ble"] = pin
            save_config(self.cfg)
        log.info("Code PIN Bluetooth reçu, nouvel essai de connexion")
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
            self.warn("Compagnon non connecté : « Liaison compagnon… » pour le connecter.")
            return
        self.worker.submit(self.worker.resend_private(m))

    def add_contact_dialog(self, preset=""):
        """« + Contact » : lien meshcore://contact/add?…, carte de visite meshcore://…, ou clé publique."""
        if reuse_window(self, ("ajout_contact", preset)):
            return
        d = tk.Toplevel(self.root)
        register_window(self, ("ajout_contact", preset), d)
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
        chk_pv = ttk.Checkbutton(f, text="Ouvrir ensuite la conversation privée", variable=pv)
        chk_pv.pack(anchor="w", pady=(6, 0))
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
            btn.configure(text="Ajouter au compagnon")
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
            parle = info.get("type") not in (2, 4)     # on n'écrit pas à un répéteur ni à un capteur
            pv.set(parle)
            chk_pv.configure(state="normal" if parle else "disabled")
            hint.configure(foreground="#1a7f37", text=f"✔ {typ}, clé {info['key'][:12]}…"
                                                      + (" — déjà connu de TiltoCore" if known else ""))
            btn.configure(state="normal" if self.connected else "disabled")
            if not self.connected:
                hint.configure(text=hint.cget("text") + " (compagnon non connecté)", foreground="#a15c00")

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
            hint.configure(text="Ajout au compagnon…", foreground="#555")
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
        btn = ttk.Button(b, text="Ajouter au compagnon", command=ok, state="disabled")
        btn.pack(side="left")
        ttk.Button(b, text="Annuler", command=d.destroy).pack(side="left", padx=4)
        var.trace_add("write", parse)
        ent.bind("<Return>", lambda e: ok())
        parse()
        ent.focus_set()

    def est_relais(self, cle):
        """Vrai pour un répéteur ou un capteur : on ne lui écrit pas."""
        return (self.worker.nb.nodes.get((cle or "").lower()) or {}).get("type") in (2, 4)

    def open_private(self, cle, name):
        """Ouvre (ou crée) la conversation privée avec ce nœud."""
        if self.est_relais(cle):
            messagebox.showinfo("TiltoCore", f"{name} est un répéteur ou un capteur, pas une personne : on ne peut pas lui "
                                "écrire en privé.\n\nSa fiche va s'ouvrir.")
            NodeInfoWindow(self, cle.lower())
            return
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
                                "contacts du compagnon).")
            return
        n = max(cands, key=lambda n: n.get("derniere") or "")
        self.open_private(n["cle"], n.get("nom") or name)

    def mention(self, name, suite=""):
        """Ajoute @[nom] (et `suite`) dans la zone de saisie, à l'endroit du curseur."""
        if not name or name == "?":
            return
        box = self.entry_box
        pos = box.index("insert")
        before = box.get()[:pos]
        txt = ("" if not before or before.endswith(" ") else " ") + f"@[{name}] " + suite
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

    REG_AUCUNE, REG_AUTRE = "Aucune région", "Autre région…"

    def region_default_label(self):
        ds = str(self.worker.default_scope or "").strip().lstrip("#")
        return f"Par défaut ({ds or 'aucune'})"

    REG_SEP = "──────────────"

    def region_values(self):
        """Choix des listes « Région » : défaut du module, régions relayées par les répéteurs connus,
        séparateur, toutes les régions connues (ordre alphabétique), autre…, aucune."""
        rel = regions_repeteurs(self)
        names = sorted(dict.fromkeys(n for n in regions_a_essayer(self.worker) if n not in rel), key=str.lower)
        rel, names = [region_texte(n) for n in rel], [region_texte(n) for n in names]
        return ([self.region_default_label()] + rel + ([self.REG_SEP] if rel else [])
                + names + [self.REG_AUTRE, self.REG_AUCUNE])    # « aucune » en dernier : à éviter

    def region_values_prog(self):
        """Choix de la région du programme (Réglages) : régions relayées par les répéteurs connus,
        séparateur, toutes les régions connues (ordre alphabétique), autre…"""
        rel = regions_repeteurs(self)
        names = sorted(dict.fromkeys(n for n in regions_a_essayer(self.worker) if n not in rel), key=str.lower)
        rel, names = [region_texte(n) for n in rel], [region_texte(n) for n in names]
        return rel + ([self.REG_SEP] if rel else []) + names + [self.REG_AUTRE]

    def region_label(self, reg):
        """Valeur mémorisée ("" = défaut, "*" = aucune, nom) -> texte affiché dans la liste."""
        reg = str(reg or "").strip()
        return self.region_default_label() if not reg else self.REG_AUCUNE if reg == "*" \
            else region_texte(reg.lstrip("#"))

    def region_from_label(self, v, parent=None):
        """Texte choisi -> valeur à mémoriser ; None si « Autre région… » est annulé (ou séparateur)."""
        if v == self.REG_SEP:
            return None
        if v == self.REG_AUTRE:
            v = simpledialog.askstring("TiltoCore — région", "Nom de la région (ex. be-lg) :",
                                       parent=parent or self.root)
            v = (v or "").strip().lstrip("#")
            if not v:
                return None
            add_region_names([v], force=True)
        return "" if v.startswith("Par défaut") else "*" if v == self.REG_AUCUNE else v.split(" — ")[0].strip()

    def region_set(self, key, reg):
        """Mémorise la région d'un canal et met à jour la liste de la fenêtre principale et la fiche du canal."""
        regs = self.cfg.setdefault("regions", {})
        if regs.get(key, "") != reg:
            if reg:
                regs[key] = reg
            else:
                regs.pop(key, None)
            save_config(self.cfg)
            log.info("Canal %s : région %s", key, reg or "par défaut")
        self.region_refresh()
        w = (self.__dict__.get("detail_wins") or {}).get(("canal", key))
        info = getattr(w, "info_obj", None)
        try:
            if info and w.winfo_exists():
                info.region_sync()
        except tk.TclError:
            pass

    def region_choices(self):
        self.reg_cb.configure(values=self.region_values())
        if self.reg_var.get().startswith("Par défaut"):          # région du module changée entre-temps
            self.reg_var.set(self.region_default_label())

    def region_refresh(self):
        """Affiche la région mémorisée du canal courant (canaux du module seulement)."""
        e = self.entry(self.cur) if self.cur else None
        if not e or e.get("det") or e.get("pv"):
            self.reg_var.set("")
            self.reg_cb.configure(state="disabled")
            return
        self.reg_cb.configure(state="readonly")
        self.region_choices()
        self.reg_var.set(self.region_label((self.cfg.get("regions") or {}).get(e["key"], "")))

    def on_region_pick(self, _e=None):
        e = self.entry(self.cur) if self.cur else None
        if not e:
            return
        reg = self.region_from_label(self.reg_var.get())
        if reg is None:
            self.region_refresh()
            return
        self.region_set(e["key"], reg)
        self.reg_cb.selection_clear()
        self.entry_box.focus_set()

    def show_channel(self, key):
        self.build_entries()
        e = self.entry(key)
        if e is None:
            return
        self.cur = key
        if e.get("det"):
            self.title_var.set(e["name"] + ("  — détecté à la radio, pas sur le compagnon" if e["identified"]
                                            else "  — canal privé ou nom inconnu (clic droit pour le configurer)"))
        elif e.get("pv"):
            self.title_var.set(e["name"] + "  — conversation privée")
        else:
            self.title_var.set(e["name"] + ("  (absent du compagnon)" if e["orphan"] else ""))
        self.new_floor = self.cfg["lus"].get(key, 0)
        if self.cfg.get("canal") != key:
            self.cfg["canal"] = key
            save_config(self.cfg)
        self.mark_read(key)
        self.render()
        self.redraw_list()
        self.update_buttons()
        self.region_refresh()
        self.focus_entry()

    def focus_entry(self):
        """Focus dans la zone de saisie, SAUF si une autre fenêtre de TiltoCore a le focus (« Mon compagnon »…) :
        sous Windows, donner le focus à la fenêtre principale la ferait repasser devant."""
        try:
            f = self.root.focus_get()
        except (KeyError, tk.TclError):
            f = None
        try:
            if f is not None and f.winfo_toplevel() is not self.root:
                return
        except tk.TclError:
            pass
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
        # « Consulter… » reste là pendant la recherche automatique (module introuvable : on relit ses messages)
        shown = (self.btn_disconnect, self.btn_view) if auto_on else (self.btn_scan, self.btn_connect, self.btn_view)
        for b in shown:
            b.configure(state="normal")
            b.pack(side="left", padx=2)
        self.btn_view.configure(state="disabled" if getattr(self, "connected", False) else "normal")

    # ------------------------------------------------------------ actions
    def on_scan(self):
        self.btn_scan.configure(state="disabled")
        self.btn_connect.configure(state="disabled")
        self.worker.submit(self.worker.ble_scan())

    def liaison_refresh(self):
        w = self.liaison_win
        if w is not None:
            try:
                w.refresh()
            except tk.TclError:
                self.liaison_win = None

    def warn(self, text):
        """Message d'erreur sans boîte bloquante : barre d'état en rouge pendant 10 s."""
        self.status_var.set(text)
        try:
            self.status_lbl.configure(foreground="#c00000")
            if getattr(self, "_warn_job", None):
                self.root.after_cancel(self._warn_job)
            self._warn_job = self.root.after(10000, lambda: self.status_lbl.configure(foreground="#555"))
        except (tk.TclError, AttributeError):
            pass

    def open_profiles(self):
        """Choix d'un profil (module) à consulter sans connexion."""
        if self.connected:
            messagebox.showinfo("TiltoCore", "Déconnecte d'abord le compagnon pour consulter un autre profil.",
                                parent=self.root)
            return
        profs = list_module_profiles()
        if not profs:
            messagebox.showinfo("TiltoCore", "Aucun profil enregistré pour l'instant.", parent=self.root)
            return
        if reuse_window(self, ("profils",)):
            return
        w = tk.Toplevel(self.root)
        register_window(self, ("profils",), w)
        w.title("TiltoCore — consulter un profil")
        w.transient(self.root)
        ttk.Label(w, padding=(10, 10, 10, 4), wraplength=520, justify="left", text=(
            "Relire les messages d'un compagnon sans le connecter. Chaque compagnon a ses propres données "
            "(historique, voisins, radio…). À la connexion d'un compagnon, TiltoCore reprend automatiquement "
            "ses données à lui.")).pack(anchor="w")
        f = ttk.Frame(w, padding=(10, 0, 10, 0))
        f.pack(fill="both", expand=True)
        t = ttk.Treeview(f, columns=("nom", "id", "dernier"), show="headings", height=min(10, len(profs)),
                         selectmode="browse")
        for c, txt, wd in (("nom", "Compagnon", 240), ("id", "Dossier", 80), ("dernier", "Dernier message", 150)):
            t.heading(c, text=txt)
            t.column(c, width=wd, anchor="w" if c == "nom" else "center")
        cur = MODULE_INFO.get("id")
        for p in profs:
            last = datetime.datetime.fromtimestamp(p["dernier"]).strftime("%d/%m/%Y %H:%M") if p["dernier"] else "—"
            t.insert("", "end", iid=p["id"], values=(p["nom"] + ("   (affiché)" if p["id"] == cur else ""),
                                                      p["id"], last))
        if cur in t.get_children():
            t.selection_set(cur)
        t.pack(fill="both", expand=True)

        def go(_e=None):
            sel = t.selection()
            if not sel:
                return
            w.destroy()
            self.status_var.set("Chargement du profil…")
            self.worker.submit(self.worker.view_module(sel[0]))
        t.bind("<Double-1>", go)
        bf = ttk.Frame(w, padding=10)
        bf.pack(fill="x")
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="right")
        ttk.Button(bf, text="Consulter", command=go).pack(side="right", padx=4)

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
                                   "- Vérifie que le compagnon est allumé et proche du PC.\n"
                                   "- Déconnecte-le du téléphone (coupe le Bluetooth du téléphone) : "
                                   "un compagnon déjà connecté n'est plus visible.\n"
                                   "- Vérifie que le Bluetooth du PC est activé.")
            return
        win = tk.Toplevel(self.root)
        win.title("Choisir le compagnon")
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
            head.configure(text=("Compagnons MeshCore possibles :" if likely and not show_all.get() else
                                 "Aucun appareil nommé « MeshCore » : un compagnon dont le nom Bluetooth n'a pas "
                                 "été réglé peut s'afficher sous un autre nom (souvent « ESP32 »). Choisis-le "
                                 "dans la liste ; si ce n'est pas un compagnon MeshCore, la connexion échouera "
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
            LiaisonWindow.open(self, scan=True)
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
            cle = ((self.cfg.get("privees") or {}).get(e["key"]) or {}).get("cle") or ""
            self.menu.add_command(label="Supprimer le contact du compagnon…",
                                  command=lambda: self.suppr_contact(cle, e["name"]),
                                  state="normal" if self.connected and self.worker.contact_connu(cle) else "disabled")
            try:
                self.menu.tk_popup(event.x_root, event.y_root)
            finally:
                self.menu.grab_release()
            return
        self.menu.add_command(label="Infos…", command=lambda: InfoWindow(self, e))
        self.menu.add_separator()
        if e["idx"] is None:
            can_restore = self.connected and e["name"].startswith("#")
            self.menu.add_command(label="Remettre sur le compagnon", command=lambda: self.restore(e),
                                  state="normal" if can_restore else "disabled")
            self.menu.add_command(label="Retirer du logiciel (archiver l'historique)",
                                  command=lambda: self.forget(e))
        else:
            self.menu.add_command(label="Supprimer du compagnon", command=self.on_del,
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
            self.warn("Compagnon non connecté : « Liaison compagnon… » pour le connecter.")
            return False
        slot = self.free_slot()
        if slot is None:
            messagebox.showwarning("TiltoCore", "Plus d'emplacement de canal libre sur le compagnon.")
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
            messagebox.showwarning("TiltoCore", "Plus d'emplacement de canal libre sur le compagnon.")
            return
        self.pending_select = e["key"]
        self.worker.submit(self.worker.add_channel(e["name"], slot))

    def suppr_contact(self, cle, name, parent=None, fini=None):
        """Supprime un contact du compagnon, après confirmation ; sa conversation est archivée et fermée."""
        e = self.entry(pv_key(cle))
        if not messagebox.askyesno("TiltoCore", f"Supprimer {name} des contacts de ton compagnon ?\n\n"
                                   + ("Sa conversation sera fermée (historique gardé dans historique\\archive).\n\n" if e else "")
                                   + "S'il est à portée, il peut revenir tout seul à sa prochaine annonce.",
                                   parent=parent or self.root):
            return
        fut = self.worker.submit(self.worker.remove_contact(cle))

        def done(fu):
            try:
                fu.result()
                err = None
            except Exception as ex:
                err = str(ex) or "pas de réponse du compagnon"

            def show():
                if err:
                    messagebox.showerror("TiltoCore", f"Contact pas supprimé : {err}", parent=self.root)
                    return
                self.status_var.set(f"Contact {name} supprimé du compagnon")
                if e:
                    self.forget(e, demander=False)
                if fini:
                    fini()
            self.ui_queue.put(("call", {"fn": show}))
        fut.add_done_callback(done)

    def forget(self, e, demander=True):
        if demander and not messagebox.askyesno("TiltoCore",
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
        if not messagebox.askyesno("TiltoCore", f"Retirer {e['name']} du compagnon ?\n\n"
                                                "Son historique reste dans le logiciel "
                                                "(affiché en gris, « absent du compagnon »)."):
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
        """Au démarrage puis toutes les 24 h : ajoute aux fichiers locaux les noms (canaux, régions) des listes communes (GitHub)."""
        self.root.after(24 * 3600 * 1000, self.names_sync_tick)
        if not self.cfg.get("canaux_communs", True):
            return

        threading.Thread(target=self._names_sync, daemon=True).start()

    def _names_sync(self):
        """Noms de canaux et de régions, modèles de région et de configuration, ensemble."""
        n, nr = sync_common_names(), sync_common_regions()
        nm, nc, nk = sync_modeles_communs(), sync_config_communs(), sync_canaux_communs()
        if n:
            sc = self.worker.scan
            if sc.reload_names_if_changed():
                sc.retry_unknown()
                sc.save(force=True)
        if n is None and nr is None:
            res = "impossible (pas d'accès à GitHub ?)"
        else:
            res = " · ".join(f"{t} : " + ("liste non disponible" if x is None else f"{x} ajouté(s)")
                             for t, x in (("canaux", n), ("régions", nr)))
            if nm is not None:
                res += f" · modèles de région : {nm}"
            if nc is not None:
                res += f" · modèles de configuration : {nc}"
            if nk is not None:
                res += f" · modèles de canaux : {nk}"
        res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {res}"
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
        if not self.cfg.get("carte_publier") or (not self.connected and not priv_keys_carte()):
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
        if not self.connected and not priv_keys_carte():
            say("compagnon non connecté")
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
        """Bouton des Réglages : synchronisation immédiate des listes communes (canaux et régions)."""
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
            import tc_localites
            _FETCHED.discard("localites.json.gz")
            ok = fetch_data_file("localites.json.gz")
            tc_localites.LOCALITES = None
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
        """Peu après le démarrage puis toutes les 24 h : nouvelle version de TiltoCore publiée sur GitHub ?
        Si la vérification échoue (pas encore de réseau…), nouvel essai toutes les 30 minutes."""
        def prochain(minutes):                 # une seule vérification programmée à la fois
            if self._maj_app_after:
                self.root.after_cancel(self._maj_app_after)
            self._maj_app_after = self.root.after(minutes * 60 * 1000, self.app_update_tick)
        if not force:
            prochain(24 * 60)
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
                else:
                    log.info("Vérif. version de TiltoCore : nouvel essai dans 30 minutes")
                    self.ui_queue.put(("call", {"fn": lambda: prochain(30)}))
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
        if reuse_window(self, ("maj_app",)):
            return
        d = tk.Toplevel(self.root)
        register_window(self, ("maj_app",), d)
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
        dlg.esc_busy = lambda: True            # téléchargement et installation : Échap ignoré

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
        if reuse_window(self, ("maj_librairies",)):
            return
        d = tk.Toplevel(self.root)
        register_window(self, ("maj_librairies",), d)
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
        ttk.Label(f, foreground="#777", text=f"Dernière vérification : {date_fr(self.cfg.get('derniere_verif_maj'))}"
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
        if not IS_WIN:                               # Linux et macOS : script shell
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
            '(goto) 2>nul & del "%~f0"',                 # le script s'efface lui-même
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
            self._maj_script = True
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
        sh = os.path.join(tempfile.gettempdir(), "tiltocore_maj_librairies" + (".command" if IS_MAC else ".sh"))
        q = shlex.quote
        lines = [
            "#!/bin/sh", f"cd {q(APP_DIR)}",
            "echo 'Mise à jour des librairies de TiltoCore...'", "echo 'Attente de la fermeture de TiltoCore...'",
            "sleep 5",
            f"{q(py)} -m pip freeze > {q(freeze)}",
            f"if ! {q(py)} -m pip install {pip_args}; then",
            "  echo; echo \"ÉCHEC de la mise à jour. Relance " + ("installer_mac.command" if IS_MAC else "installer.sh")
            + " pour revenir aux versions testées.\"",
            "  printf 'Appuie sur Entrée…'; read r",
            "fi",
            "echo 'Redémarrage de TiltoCore...'",
            f"nohup {q(py)} {q(script)} --redemarrage >/dev/null 2>&1 &",
            "sleep 2",
            'rm -f -- "$0"',                             # le script s'efface lui-même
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
            if IS_MAC:                                # macOS : le script .command s'ouvre dans le Terminal
                cmd = ["open", "-a", "Terminal", sh]
            elif term == "gnome-terminal":
                cmd = [term, "--", "sh", sh]
            elif term:
                cmd = [term, "-e", f"sh {q(sh)}"] if term in ("xfce4-terminal", "lxterminal", "mate-terminal") \
                    else [term, "-e", "sh", sh]
            else:
                cmd = ["sh", "-c", f"sh {q(sh)} > {q(logf)} 2>&1"]
            subprocess.Popen(cmd, cwd=APP_DIR, start_new_session=True,
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self._maj_script = True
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
            self.radio_win.win.focus_force()
            return
        self.radio_win = RadioWindow(self)

    def open_nb(self):
        if self.nb_win:
            self.nb_win.win.deiconify()
            self.nb_win.win.lift()
            self.nb_win.win.focus_force()
            return
        self.nb_win = NeighboursWindow(self)

    def open_macros(self):
        if self.macros_win:
            self.macros_win.win.deiconify()
            self.macros_win.win.lift()
            self.macros_win.win.focus_force()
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
                self.status_var.set(f"{n} nœud(s) inconnu(s) relié(s) grâce aux autres compagnons / journaux radio")
        except Exception:
            log.exception("Jonction automatique")
        finally:
            if again:
                self.root.after(600 * 1000, self.link_tick)

    def run_cleanup(self):
        self.cfg["arch_dernier_nettoyage"] = datetime.datetime.now().strftime(DT_FMT)
        save_config(self.cfg)
        rotate_log_running(self.cfg.get("arch_journal_mo", 5))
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
                 if self.tray.ok and self.cfg.get("reduire_dans_zone_notif", True)
                 else "dans le Dock" if IS_MAC else "dans la barre des tâches")
        ttk.Label(d, padding=(16, 14, 16, 6), justify="left", wraplength=380, text=(
            f"Réduire TiltoCore {where} ? Il reste connecté et continue de recevoir les messages.\n\n"
            "Ou quitter complètement l'application ?\n\n« Fermer les boîtes » ferme toutes les fenêtres "
            "secondaires et revient à la fenêtre principale.")).pack()
        bf = ttk.Frame(d, padding=(16, 6, 16, 14))
        bf.pack(fill="x")

        def reduce_(*_):
            d.destroy()
            self.root.iconify()          # on_unmap range dans la zone de notification si activé

        def quit_(*_):
            d.destroy()
            self.on_close()

        def boxes_(*_):                  # comme le clic sur l'icône : fermer les fenêtres secondaires
            d.destroy()
            self.close_secondary(demander=True)
            self.show_window()
        n_box = len([w for w in self.root.winfo_children() if isinstance(w, tk.Toplevel) and w is not d])
        ttk.Button(bf, text="Quitter", command=quit_).pack(side="left")
        # près de la croix (à droite) : Réduire, le choix habituel
        b_red = ttk.Button(bf, text="Réduire", command=reduce_, default="active")
        b_red.pack(side="right")
        ttk.Button(bf, text=f"Fermer les boîtes ({n_box})" if n_box else "Fermer les boîtes", command=boxes_,
                   state="normal" if n_box else "disabled").pack(side="right", padx=8)
        ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="right")
        d.bind("<Return>", reduce_)
        d.bind("<Escape>", lambda e: d.destroy())
        d.update_idletasks()
        # en haut à droite de la fenêtre principale, sous la croix : moins de trajet pour la souris
        x = self.root.winfo_rootx() + self.root.winfo_width() - d.winfo_reqwidth() - 8
        y = self.root.winfo_rooty() + 4
        sw = self.root.winfo_screenwidth()
        d.geometry(f"+{max(0, min(x, sw - d.winfo_reqwidth()))}+{max(0, y)}")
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
        # rien à nous dans TEMP (sauf le script de mise à jour des librairies en cours : il s'efface seul)
        tc_commun.temp_nettoie(scripts=not getattr(self, "_maj_script", False))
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
            for _ in range(2000):                # une erreur sur un message ne bloque jamais les suivants
                try:
                    kind, d = self.ui_queue.get_nowait()
                except queue.Empty:
                    break
                try:
                    self.handle(kind, d)
                except tk.TclError:
                    if not self._root_alive():          # fermeture / redémarrage en cours : on arrête
                        return
                    log.exception("Erreur interface (%s)", kind)
                except Exception:
                    log.exception("Erreur interface (%s)", kind)
        finally:
            if self._root_alive():
                self.root.after(100, self.poll_queue)

    def _root_alive(self):
        try:
            return bool(self.root.winfo_exists())
        except tk.TclError:
            return False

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
            self.close_secondary(keep_liaison=True)     # fenêtres du module précédent (pas « Liaison »)
            self.store = d["store"]
            self.cur = None
            self.viewing = bool(d.get("view"))
            if self.viewing:                      # consultation : rien du module précédent ne doit rester
                self.channels = []
                self.channels_loaded = False
                self.my_name = self.cfg.get("mon_nom") or d["name"]
            self.redraw_list()
            k = self.pick_default()
            if k:
                self.show_channel(k)
            if self.viewing:
                self.status_var.set(f"Consultation de {d['name']} (non connecté) — dossier modules\\{d['mid']}")
                self.root.title(f"TiltoCore {VERSION} — consultation de {d['name']} (non connecté)  [{d['mid']}]")
            else:
                self.status_var.set(f"Données du compagnon {d['name']} (dossier modules\\{d['mid']})")
            self.liaison_refresh()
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
        elif kind == "fiche_fw":
            fi, n = (self.__dict__.get("fiches_fw") or {}).get(d["cle"].lower()), self.worker.nb.nodes.get(d["cle"])
            if fi is not None and n:
                fi.maj_firmware(n)
        elif kind == "need_pin":
            self.ask_ble_pin(d["target"], d.get("motif") or "")
        elif kind == "tcp":
            self.tcp_var.set(d["text"])
        elif kind == "scan":
            LiaisonWindow.open(self).show_found(d["found"])
        elif kind == "liaison_wrong":
            self.warn(d["text"])
            w = LiaisonWindow.open(self)
            w.say(d["text"], "#c00000")
            w.refresh()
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
            self.liaison_refresh()
        elif kind == "link":
            up = d["up"]
            if up:
                self.my_name = d.get("name", self.my_name)
                if self.cfg.get("mon_nom") != self.my_name:
                    self.cfg["mon_nom"] = self.my_name
                    save_config(self.cfg)
            self.connected = up
            if up:
                self.viewing = False
            self.update_buttons()
            mid = MODULE_INFO.get("id")
            if up and d.get("renamed"):
                self.status_var.set(f"Connecté à {self.my_name} — {datetime.datetime.now():%H:%M:%S}")
            self.root.title(f"TiltoCore {VERSION}" + (f" — {self.my_name}" if up else " — déconnecté")
                            + (f"  [{mid}]" if mid else ""))
            self.update_tray()
            self.liaison_refresh()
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


# ---------------------------------------------------------------- modules séparés (tc_*.py)
# Firmware, carte MeshCore, MQTT et localités sont dans des fichiers à part (même dossier).
# Ils reçoivent ici les fonctions et classes de ce fichier, et ce fichier reçoit les leurs.
_MODS = tc_commun.relier_modules(globals())
for _m in [tc_commun] + _MODS:            # un fichier tc_*.py d'une autre version traîne-t-il dans le dossier ?
    _v = re.search(r"TiltoCore (\S+) — à garder", _m.__doc__ or "")
    if not _v or _v.group(1) != VERSION:
        log.warning("%s.py : version %s, différente de tiltocore.pyw (%s) — réinstalle tous les fichiers",
                    _m.__name__, _v.group(1) if _v else "inconnue", VERSION)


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
    try:                            # en tête de chaque session du journal : versions du programme et du système
        import platform
        from importlib import metadata as _md

        def _ver(p):
            try:
                return _md.version(p)
            except Exception:
                return "?"
        log.info("===== TiltoCore %s démarré%s — %s %s, Python %s, meshcore %s, bleak %s =====", VERSION,
                 " (redémarrage)" if restarting else "", OS_NAME, platform.release(),
                 platform.python_version(), _ver("meshcore"), _ver("bleak"))
    except Exception:
        log.exception("Versions au démarrage")
    tc_commun.temp_nettoie()        # reste éventuel d'un arrêt brutal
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
    app = App(root)
    if IS_MAC:                      # macOS : Cmd+Q / menu « Quitter » et clic sur l'icône du Dock
        try:
            root.createcommand("tk::mac::Quit", app.on_close)
            root.createcommand("tk::mac::ReopenApplication", app.show_window)
            root.createcommand("tk::mac::ShowPreferences", app.open_settings)
        except Exception:
            log.exception("Commandes macOS")
    root.mainloop()
    if getattr(root, "_tilto_restart", False):
        relaunch()


if __name__ == "__main__":
    main()
