# -*- coding: utf-8 -*-
"""
TiltoCore — messages des canaux # et conversations privées d'un module MeshCore Companion
en Bluetooth (BLE), depuis Windows, Linux ou macOS.

Fichier à lancer : Lancer.bat (Windows), lancer.sh (Linux) ou l'application TiltoCore (macOS).
Il va avec les modules séparés tc_*.py du même dossier et de la même version (liste : MODULES_SEPARES
dans tc_commun.py). Dépendances : requirements.txt (meshcore, bleak…), installées par Installer.bat
(Windows), installer.sh (Linux) ou installer_mac.command (macOS).
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
import asyncio
import datetime
import hashlib
import json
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

# modules séparés (même dossier) : voir aussi tc_commun.relier_modules en fin de fichier
import tc_commun  # noqa: E402
from tc_carte import priv_keys_carte, sync_map_keys  # noqa: E402
from tc_localites import localites  # noqa: E402
from tc_maj import MajApp  # noqa: E402
from tc_moteur import MeshWorker  # noqa: E402
from tc_voisins import Neighbours  # noqa: E402
from tc_fiches import (NodeInfoWindow, NeighboursWindow, MyNodeWindow, node_info_by_name,  # noqa: E402
                       open_sender_relays)
from tc_reglages import SettingsWindow  # noqa: E402
from tc_outils import ToolsWindow, BienvenueWindow  # noqa: E402
from tc_repeteur import regions_repeteurs, sync_modeles_communs  # noqa: E402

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
    "appareil": "",                # nom de la dernière liaison (rempli à la première connexion)
    "adresse": "",
    "tcp_actif": False,            # serveur de commandes TCP (désactivé par défaut)
    "demarrage_windows": False,    # reflet de la clé « Run » du registre (la vraie référence)
    "liens_meshcore": False,       # liens meshcore:// du navigateur ouverts par TiltoCore (Windows, Linux)
    "demarrage_reduit": True,      # au démarrage de Windows : directement près de l'horloge
    "tcp_port": 8868,              # au-dessus de 1024 : en dessous, Linux demande les droits administrateur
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
    "region_defaut": "",           # région choisie dans « Bienvenue » : celle des compagnons pas encore connus
    "bienvenue": False,            # fenêtre de bienvenue à montrer (vrai au tout premier lancement)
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
    "arch_directs_jours": 30,      # voisins directs non entendus depuis N jours retirés (restent dans les nœuds entendus)
    "arch_voisins_jours": 0,       # nœuds non entendus depuis N jours : plus affichés dans « Voisins » (fiche gardée)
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
    "localites_etag": "",          # version de la table des localités sur GitHub
    "canaux_communs": True,        # ajoute aux fichiers locaux les noms de canaux et de régions communs (GitHub), 1×/jour
    "canaux_communs_dernier": "",  # résultat de la dernière synchronisation
    "relais_on8ar": True,          # relais inconnus des chemins cherchés sur analyzer.on8ar.eu
    "relais_on8ar_date": "",       # dernière recherche groupée (AAAA-MM-JJ HH:MM:SS)
    "relais_on8ar_dernier": "",    # son résultat
    "source_compagnons": True,     # nœuds inconnus repris des autres compagnons et journaux radio de ce PC
    "cles_carte": True,            # clés manquantes cherchées sur la carte publique MeshCore (tous les 3 jours)
    "cles_carte_dernier": "",      # résultat de la dernière recherche
    "cles_carte_date": "",         # date de la dernière recherche (AAAA-MM-JJ HH:MM:SS)
    "carte_publier": False,        # publie mes modules sur la carte publique MeshCore (1×/jour)
    "carte_publier_dernier": "",
    "carte_publier_date": "",
    "mes_repeteurs": {},           # répéteurs où je me suis connecté en admin : {clé: nom} (publiés sur la carte)
}
PUBLIC_KEY = "8b3387e9c5cdea6ac9e5edbaa115cd72"
VERSION = "1.14.0"
LICENCE = "Creative Commons BY-NC-SA 4.0"
LICENCE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/deed.fr"
AUTEUR = "Tilto / Pascal Duc"
PROJET_URL = "https://tchiniss.net/"
INSTANCE_PORT = 48868              # port local (127.0.0.1) utilisé pour éviter une 2e instance


def wake_other_instance(lien=""):
    """Si TiltoCore tourne déjà, lui demande de se montrer (et d'ouvrir ce lien meshcore://). Retourne True dans ce cas."""
    try:
        with socket.create_connection(("127.0.0.1", INSTANCE_PORT), timeout=1.5) as s:
            s.sendall(f"TILTOCORE SHOW {lien}".strip().encode("utf-8") + b"\n")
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
                    data = b""
                    while not data.endswith(b"\n") and len(data) < 20000:
                        bloc = conn.recv(4096)
                        if not bloc:
                            break
                        data += bloc
                    if data.startswith(b"TILTOCORE SHOW"):
                        lien = lien_propre(data[14:].decode("utf-8", "replace"))
                        conn.sendall(b"OK\n")
                        log.info("Nouvelle instance refusée : fenêtre existante affichée")
                        ui_queue.put(("lien", {"lien": lien}) if lien else ("tray_show", {}))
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


def defaut_module(cfg, k):
    """Valeur de départ d'un réglage propre au compagnon, pour un profil qui ne l'a pas encore."""
    return (cfg.get("region_defaut") if k == "region_attendue" else None) or DEFAULT_CONFIG.get(k)


def load_config():
    cfg = dict(DEFAULT_CONFIG)
    if not os.path.exists(CONFIG_FILE) and not os.path.isdir(MODULES_DIR):      # tout premier lancement
        cfg["bienvenue"] = True
    en_clair = False
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if "tcp_actif" not in saved:       # config d'avant la case à cocher : un port non nul = actif
            saved["tcp_actif"] = bool(saved.get("tcp_port", 0))
            if not saved.get("tcp_port"):
                saved.pop("tcp_port", None)
        if saved.get("tcp_port") == 868 and not saved.get("tcp_actif"):      # ancien port par défaut, pas utilisé
            saved["tcp_port"] = DEFAULT_CONFIG["tcp_port"]
        if saved.get("appareil") == "Tilto-mobil" and not saved.get("adresse"):      # ancien nom par défaut
            saved["appareil"] = ""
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
            v = reg.get(k, defaut_module(cfg, k))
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
        tc_commun.ecrire_json(CONFIG_FILE, common, indent=2, coupure=True)
        if mf:
            data = {"nom": MODULE_INFO.get("nom", ""), "cle": MODULE_INFO.get("cle", ""),
                    "reglages": secrets_fichier({k: cfg[k] for k in MODULE_KEYS if k in cfg}, tc_commun.brouiller)}
            if MODULE_INFO.get("connexion"):          # comment joindre ce module (Bluetooth ou USB)
                data["connexion"] = MODULE_INFO["connexion"]
            tc_commun.ecrire_json(mf, data, indent=2, coupure=True)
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
            tc_commun.ecrire_json(path, mj)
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
                    tc_commun.ecrire_json(self._path(key), {"canal": canals[key], "cle": key, "messages": []}, indent=None)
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
        tc_commun.ecrire_json(self._path(key), data)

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

    def __init__(self, ui_queue, vigie=None):
        def sortir(relance):
            if vigie is not None:                    # fenêtre figée : la vigie ferme de force
                vigie.quitter(relance)
            ui_queue.put(("tray_restart" if relance else "tray_quit", {}))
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
            pystray.MenuItem("Redémarrer l'application", lambda *a: sortir(True)),
            pystray.MenuItem("Quitter", lambda *a: sortir(False)),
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


# Ailleurs : tc_moteur.py (MeshWorker : liaison avec le compagnon, serveur TCP), tc_voisins.py (Neighbours),
# tc_maj.py (MajApp : mises à jour), tc_fenetres.py (macros, infos et ajout de canal, chemins, paquets radio, notes…)


class App(MajApp):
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
        try:
            Neighbours.JOURS_DIRECTS = int(self.cfg.get("arch_directs_jours", 30) or 0)
        except (TypeError, ValueError):
            pass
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
        root.geometry(taille(1050, 600))
        root.minsize(650, 400)
        proteger_tk(root)
        surveiller_fenetres(root)              # toutes les fenêtres s'ouvrent entièrement dans l'écran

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
        self.conn_heure = ""                   # heure de la connexion en cours (barre du bas)
        self._status_job = None
        self.status_var.trace_add("write", self.status_passager)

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
        self.txt.tag_configure("time_faux", foreground="#e57373")      # heure d'envoi dans le futur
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
        regler_sources(self.cfg)
        self.vigie = tc_commun.Vigie(root, os.path.join(APP_DIR, "tiltocore.log"), relaunch)
        self.tray = Tray(self.ui_queue, self.vigie)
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
        if self.cfg.get("bienvenue"):              # premier lancement (jusqu'à « Terminer ») : quelques questions simples
            root.after(600, lambda: BienvenueWindow.open(self))
        if self.cfg.get("adresse"):
            # reprend automatiquement la dernière liaison qui a fonctionné
            root.after(300, self.on_connect)
        elif not self.cfg.get("bienvenue") and not list_module_profiles():           # premier lancement : choisir / ajouter un module
            root.after(600, lambda: LiaisonWindow.open(self))
        liens_demarrage(self)
        if lien_argument():                 # lancé par un clic sur un lien meshcore://
            root.after(1200, lambda: ouvrir_lien(self, lien_argument()))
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
    def status_passager(self, *_):
        """Barre du bas : un message de passage (mise à l'heure…) laisse la place à « Connecté à … » après 10 s."""
        if self._status_job:
            self.root.after_cancel(self._status_job)

        def retour():
            self._status_job = None
            if self.connected and not self.status_var.get().startswith("Connecté à "):
                self.status_var.set(f"Connecté à {self.my_name} — {self.conn_heure}")
        self._status_job = self.root.after(10000, retour)

    def device_label(self):
        if self.cfg.get("adresse"):
            return f"{self.cfg['appareil']}  ({self.cfg['adresse']})"
        return "(clique sur Rechercher…)"

    def update_count(self):
        n = len(self.msg_var.get().encode("utf-8", "replace"))       # Windows donne un emoji en deux moitiés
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
                # envoyé « après » sa réception : l'horloge de l'expéditeur avance (1 min tolérée)
                self.txt.insert("end", f"{when:%H:%M} ",
                                "time_faux" if when - m["recu"] > datetime.timedelta(minutes=1) else "time")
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

    def ask_ble_pin(self, target, motif="", perime=False):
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
            return self.ask_ble_pin(target, motif, perime)
        if IS_WIN:                             # Windows retient l'appairage : le PIN ne sert qu'une fois
            self.worker.pins[target] = pin.zfill(6)
        else:
            self.cfg["pin_ble"] = pin
            save_config(self.cfg)
            if perime:                         # ancien appairage à oublier avant le prochain essai
                self.worker.a_desappairer = target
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
        ttk.Label(f, wraplength=ech(560), justify="left", text=(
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
        hint = ttk.Label(f, foreground="#555", wraplength=ech(560), justify="left")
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
            info["manuel"] = True                          # ajouté à la main : jamais oublié des nœuds entendus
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

        def suivre(avant):                     # compagnon connecté ou perdu pendant que la fenêtre est ouverte
            if d.winfo_exists():
                if self.connected != avant:
                    parse()
                d.after(1000, suivre, self.connected)
        suivre(self.connected)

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
        ttk.Label(w, padding=(10, 10, 10, 4), wraplength=ech(520), justify="left", text=(
            "Relire les messages d'un compagnon sans le connecter. Chaque compagnon a ses propres données "
            "(historique, voisins, radio…). À la connexion d'un compagnon, TiltoCore reprend automatiquement "
            "ses données à lui.")).pack(anchor="w")
        f = ttk.Frame(w, padding=(10, 0, 10, 0))
        f.pack(fill="both", expand=True)
        t = ttk.Treeview(f, columns=("nom", "id", "dernier"), show="headings", height=min(10, len(profs)),
                         selectmode="browse")
        for c, txt, wd in (("nom", "Compagnon", 240), ("id", "Dossier", 80), ("dernier", "Dernier message", 150)):
            t.heading(c, text=txt)
            t.column(c, width=ech(wd), anchor="w" if c == "nom" else "center")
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
                if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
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
                if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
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
            if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
                self.menu.grab_release()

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

    def suppr_contact(self, cle, name):
        """Supprime un contact du compagnon, après confirmation ; sa conversation est archivée et fermée."""
        e = self.entry(pv_key(cle))
        if not messagebox.askyesno("TiltoCore", f"Supprimer {name} des contacts de ton compagnon ?\n\n"
                                   + ("Sa conversation sera fermée (historique gardé dans historique\\archive).\n\n" if e else "")
                                   + "S'il est à portée, il peut revenir tout seul à sa prochaine annonce.",
                                   parent=self.root):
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
        loc = sync_localites(self.cfg)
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
            if loc is not None:
                res += f" · localités : {loc}"
        res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {res}"
        self.cfg["canaux_communs_dernier"] = res
        save_config(self.cfg)
        return res

    def map_keys_tick(self):
        """Toutes les 6 h : si la dernière recherche des clés sur la carte publique date de plus de 3 jours."""
        self.root.after(6 * 3600 * 1000, self.map_keys_tick)
        if self.cfg.get("bienvenue") or not self.cfg.get("cles_carte", True):      # pas avant la réponse à « Bienvenue »
            return
        last = self.cfg.get("cles_carte_date") or ""
        lim = (datetime.datetime.now() - datetime.timedelta(days=3)).strftime(DT_FMT)
        if last and last > lim and carte_relais_age() is not None:      # pas encore de copie des relais : tout de suite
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
                ttk.Label(row, text=f"{name} — {res}", foreground="#c00000", wraplength=ech(520)).pack(side="left")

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
        chemins = self.chemins_recents()

        def run():
            lu = False
            try:
                nb = self.worker.nb
                ref = None
                try:
                    ref = reference_position(self, nb.snapshot()[0], None)[0]
                except Exception:
                    pass
                ok, n, total = sync_map_keys(nb, ref, progress=lambda b: say(f"lecture de la carte… {b >> 20} Mo"),
                                              chemins=chemins)
                lu = True
                res = (f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {ok} nœud(s) trouvé(s) sur {n} cherché(s) "
                       f"({total >> 20} Mo lus)")
            except Exception as e:
                log.warning("Carte MeshCore : %s", e)
                res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — impossible ({e})"
            self.cfg["cles_carte_dernier"] = res
            if lu:                               # échec (pas d'Internet) : nouvel essai dans 6 h, pas dans 3 jours
                self.cfg["cles_carte_date"] = datetime.datetime.now().strftime(DT_FMT)
            save_config(self.cfg)
            self._map_busy = False
            say(res)
        threading.Thread(target=run, daemon=True).start()

    def names_sync_now(self, lbl=None):
        """Bouton des Réglages : synchronisation immédiate des données du projet."""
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
            self.worker.nb.purge_directs()
            n = self.worker.nb.auto_link()
            if n:
                self.status_var.set(f"{n} nœud(s) inconnu(s) relié(s) grâce aux autres compagnons / journaux radio")
        except Exception:
            log.exception("Jonction automatique")
        try:
            self.relais_tick()
        except Exception:
            log.exception("Relais inconnus")
        finally:
            if again:
                self.root.after(600 * 1000, self.link_tick)

    def chemins_recents(self, jours=14):
        """Chemins différents des messages reçus ces derniers jours, les plus récents d'abord."""
        lim = datetime.datetime.now() - datetime.timedelta(days=jours)
        st = self.worker.store
        with st.lock:
            return list(dict.fromkeys(tuple(m["chemin"]) for m in reversed(st.msgs) if m.get("chemin") and m["recu"] >= lim))

    def relais_tick(self, lbl=None):
        """Une fois par jour (ou bouton des Réglages : `lbl`) : tous les relais inconnus des chemins récents, demandés
        ensemble à analyzer.on8ar.eu."""
        if getattr(self, "_relais_busy", False) or (lbl is None and self.cfg.get("bienvenue")):
            return
        last = self.cfg.get("relais_on8ar_date") or ""
        carte = self.cfg.get("cles_carte", True)
        if lbl is None and (not (self.cfg.get("relais_on8ar", True) or carte) or last > (
                datetime.datetime.now() - datetime.timedelta(days=1)).strftime(DT_FMT)):
            return
        self._relais_busy = True
        if lbl:
            lbl.configure(text="recherche…")
        nb, chemins = self.worker.nb, self.chemins_recents()

        def run():
            ok = None
            try:
                n = len(relais_inconnus(nb, chemins))
                ok, poss, pannes = chercher_relais(nb, chemins, on8ar=bool(lbl) or self.cfg.get("relais_on8ar", True),
                                                   carte=carte)
                if pannes:
                    raise OSError("pas de réponse")  # pas d'Internet : nouvel essai dans 10 min
                res = f"{len(ok)} relais trouvé(s) sur {n} inconnu(s)" + (f", {len(poss)} à vérifier" if poss else "")
                log.info("Relais inconnus : %d trouvé(s) sur %d, %d à vérifier", len(ok), n, len(poss))
            except Exception as e:
                ok = None
                log.info("Relais inconnus : analyzer.on8ar.eu ne répond pas (%s)", e)
                res = "analyzer.on8ar.eu ne répond pas"
            res = f"{datetime.datetime.now():%d/%m/%Y %H:%M} — {res}"

            def fini():
                self._relais_busy = False
                self.cfg["relais_on8ar_dernier"] = res
                try:
                    if lbl:
                        lbl.configure(text=res)
                except tk.TclError:                  # réglages fermés entre-temps
                    pass
                if ok is not None:
                    self.cfg["relais_on8ar_date"] = datetime.datetime.now().strftime(DT_FMT)
                    save_config(self.cfg)
                    if ok:
                        self.status_var.set(f"{len(ok)} relais inconnu(s) trouvé(s)")
            self.ui_queue.put(("call", {"fn": fini}))
        threading.Thread(target=run, daemon=True).start()

    def run_cleanup(self):
        self.cfg["arch_dernier_nettoyage"] = datetime.datetime.now().strftime(DT_FMT)
        save_config(self.cfg)
        rotate_log_running(self.cfg.get("arch_journal_mo", 5))
        self.worker.submit(self.worker.cleanup(dict(self.cfg)))

    def start_tcp(self):
        """(Re)démarre le serveur TCP selon les réglages (arrêté si la case est décochée)."""
        c = self.cfg
        self.worker.submit(self.worker.start_tcp(c.get("tcp_ecoute", "127.0.0.1"),
                                                 c.get("tcp_port", DEFAULT_CONFIG["tcp_port"]) if c.get("tcp_actif") else 0,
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
        ttk.Label(d, padding=(16, 14, 16, 6), justify="left", wraplength=ech(380), text=(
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
        sw = getattr(self, "settings_win", None)
        try:                                     # réglages ouverts et modifiés : enregistrés aussi en quittant
            if sw is not None and sw.win.winfo_exists() and sw.values() != sw.saved:
                sw.save()
        except Exception:
            log.exception("Réglages en quittant")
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
            except Exception as e:
                if isinstance(e, tk.TclError) and "invalid command name" in str(e):
                    # le résultat d'une tâche arrive après la fermeture de sa fenêtre : normal, rien n'est perdu
                    tb = e.__traceback__
                    while tb.tb_next and "tkinter" not in tb.tb_next.tb_frame.f_code.co_filename:
                        tb = tb.tb_next
                    c = tb.tb_frame.f_code
                    log.info("Fenêtre fermée pendant une tâche en cours (%s, %s) : résultat ignoré, sans gravité",
                             os.path.basename(c.co_filename), c.co_name)
                else:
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
        elif kind == "lien":                       # lien meshcore:// cliqué dans le navigateur
            ouvrir_lien(self, d["lien"])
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
            self.ask_ble_pin(d["target"], d.get("motif") or "", **({"perime": True} if d.get("perime") else {}))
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
            if up and not (self.connected and self.conn_heure):
                self.conn_heure = f"{datetime.datetime.now():%H:%M:%S}"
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
            if up and self.liaison_win is not None:
                try:
                    self.liaison_win.connexion_etablie()
                except tk.TclError:                  # fenêtre déjà fermée
                    self.liaison_win = None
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
# Chaque sujet a son fichier (même dossier, liste dans tc_commun.MODULES_SEPARES).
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
    if not restarting and wake_other_instance(lien_argument()):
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
    regler_echelle(root)
    app = App(root)
    if IS_MAC:                      # macOS : Cmd+Q / menu « Quitter » et clic sur l'icône du Dock
        try:
            root.createcommand("tk::mac::Quit", app.on_close)
            root.createcommand("tk::mac::ReopenApplication", app.show_window)
            root.createcommand("tk::mac::ShowPreferences", app.open_settings)
        except Exception:
            log.exception("Commandes macOS")
    root.mainloop()
    app.vigie.fini = True
    if getattr(root, "_tilto_restart", False):
        relaunch()


if __name__ == "__main__":
    main()
