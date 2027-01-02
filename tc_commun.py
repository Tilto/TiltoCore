"""TiltoCore — base commune des modules séparés (tc_*.py) : librairies et constantes.

Mêmes valeurs que dans tiltocore.pyw (le fichier à lancer). Chaque module tc_*.py fait
« from tc_commun import * » ; les fonctions et classes de tiltocore.pyw (fenêtres, worker,
config…) y sont reliées au démarrage par tiltocore.pyw (relier_modules).
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
import asyncio  # noqa: F401
import collections  # noqa: F401
import datetime  # noqa: F401
import hashlib  # noqa: F401
import json  # noqa: F401
import logging
import math  # noqa: F401
import os
import queue  # noqa: F401
import re  # noqa: F401
import shutil  # noqa: F401
import socket  # noqa: F401
import sys
import threading  # noqa: F401
import time  # noqa: F401
import urllib.error  # noqa: F401
import urllib.parse  # noqa: F401
import urllib.request  # noqa: F401
import weakref  # noqa: F401
import webbrowser  # noqa: F401
import tkinter as tk  # noqa: F401
from tkinter import ttk, messagebox, simpledialog  # noqa: F401

APP_DIR = os.path.dirname(os.path.abspath(__file__))
IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
UI_FONT = "Segoe UI" if IS_WIN else "Helvetica Neue" if IS_MAC else "DejaVu Sans"
MONO_FONT = "Consolas" if IS_WIN else "Menlo" if IS_MAC else "DejaVu Sans Mono"
DT_FMT = "%Y-%m-%d %H:%M:%S"
ECHELLE = [1.0, 0, 0]              # agrandissement des tailles en pixels, largeur et hauteur de l'écran


def regler_echelle(root):
    """Linux et macOS : la police du système peut être bien plus grande que celle de Windows (écran agrandi à 150 ou 200 %, option
    « Grands textes »), alors que les colonnes et les fenêtres sont prévues en pixels. Mesure la police, règle l'agrandissement
    et la hauteur des lignes de tous les tableaux."""
    from tkinter import font as tkfont
    ECHELLE[1:] = [root.winfo_screenwidth(), root.winfo_screenheight()]
    if IS_WIN:                      # Windows agrandit lui-même la fenêtre
        return
    try:
        st = ttk.Style()
        haut = 0
        for nom in {str(st.lookup("Treeview", "font") or "TkDefaultFont"), "TkDefaultFont"}:
            try:
                p = tkfont.nametofont(nom)
            except tk.TclError:
                p = tkfont.Font(font=nom)
            ECHELLE[0] = min(4.0, max(ECHELLE[0], p.measure("0123456789") / 65))
            haut = max(haut, p.metrics("linespace"))
        st.configure("Treeview", rowheight=max(20, haut + 4))
        logging.getLogger("app").info("Affichage : écran %sx%s, échelle %.2f, lignes de %s pixels", ECHELLE[1], ECHELLE[2],
                                      ECHELLE[0], max(20, haut + 4))
    except Exception:
        logging.getLogger("app").exception("Échelle de l'affichage")


_A_LIBERER = collections.deque()          # variables et images Tk à effacer par le fil principal


def proteger_tk(root):
    """Après la fermeture d'une fenêtre, Python efface ses variables et images quand il fait le ménage, parfois depuis un
    fil de fond (téléchargement, Bluetooth). Tk ne le supporte pas : TiltoCore pouvait planter. L'effacement est alors
    gardé pour le fil principal."""
    from tkinter import font as tkfont
    classes = [tk.Variable, tk.Image, tkfont.Font]
    try:
        from PIL import ImageTk                      # QR codes
        classes += [ImageTk.PhotoImage, ImageTk.BitmapImage]
    except Exception:
        pass
    for classe in classes:
        orig = classe.__del__
        if getattr(orig, "protege", False):
            continue

        def efface(self, orig=orig):
            if threading.current_thread() is threading.main_thread():
                orig(self)
            else:
                _A_LIBERER.append((orig, self))
        efface.protege = True
        classe.__del__ = efface

    def vider():
        while _A_LIBERER:
            orig, objet = _A_LIBERER.popleft()
            try:
                orig(objet)
            except Exception:
                pass
        root.after(2000, vider)
    root.after(2000, vider)


class Vigie:
    """Surveille la fenêtre depuis un fil à part. Si elle ne répond plus : le journal reçoit l'endroit où chaque fil est
    arrêté, et « Quitter » ou « Redémarrer » de l'icône ferment TiltoCore de force. N'utilise pas `logging` : son
    verrou peut être tenu par le fil bloqué. Compte ses propres tours, pour ignorer une mise en veille du PC."""
    FIGE = 30                              # secondes sans réponse avant d'écrire dans le journal
    FORCE = 12                             # secondes sans réponse après « Quitter » avant de forcer

    def __init__(self, root, journal, relancer=None):
        self.root, self.journal, self.relancer = root, journal, relancer
        self.bat, self.fini, self.demande, self.attente = 0, False, None, 0
        self._battre()
        threading.Thread(target=self._veiller, daemon=True, name="vigie").start()

    def _battre(self):                     # fil de la fenêtre ; continue pendant les boîtes de dialogue
        self.bat += 1
        self.root.after(1000, self._battre)

    def quitter(self, relance=False):
        """« Quitter » ou « Redémarrer » choisi dans l'icône (la demande normale est envoyée à part)."""
        self.demande, self.attente = ("relance" if relance else "quitte"), 0

    def _ecrire(self, texte, niveau="WARNING"):
        try:
            with open(self.journal, "a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d %H:%M:%S')},000 {niveau} vigie: {texte}\n")
        except OSError:
            pass

    def fils(self):
        """Où en est chaque fil : nom, puis fichier:ligne fonction (sans les dossiers), du plus récent au plus ancien."""
        noms, r = {t.ident: t.name for t in threading.enumerate()}, []
        for ident, cadre in sys._current_frames().items():
            if ident == threading.get_ident():
                continue
            pile = []
            while cadre is not None and len(pile) < 25:
                c = cadre.f_code
                pile.append(f"{os.path.basename(c.co_filename)}:{cadre.f_lineno} {c.co_name}")
                cadre = cadre.f_back
            r.append(f"  [{noms.get(ident, ident)}] " + " < ".join(pile))
        return "\n".join(r)

    def _veiller(self):
        vu, muet, signale = self.bat, 0, False
        while not self.fini:
            time.sleep(1)
            if self.fini:
                return
            if self.bat != vu:
                vu = self.bat
                if signale:
                    self._ecrire(f"La fenêtre répond à nouveau (arrêt d'environ {muet} s)", "INFO")
                muet, signale, self.attente = 0, False, 0
                continue
            muet += 1
            if muet >= self.FIGE and not signale:
                signale = True
                self._ecrire(f"La fenêtre ne répond plus depuis {muet} s. État des fils :\n{self.fils()}")
            if self.demande:
                self.attente += 1
                if self.attente >= self.FORCE:
                    self._forcer(signale)

    def _forcer(self, signale):
        self._ecrire(f"Fermeture forcée : la fenêtre ne répond pas à « {'Redémarrer' if self.demande == 'relance' else 'Quitter'} »"
                     + ("" if signale else ". État des fils :\n" + self.fils()))
        _ECRITURE.acquire(timeout=3)       # laisse finir un enregistrement en cours
        if self.demande == "relance" and self.relancer:
            t = threading.Thread(target=self.relancer, daemon=True)
            t.start()
            t.join(5)
        os._exit(1)


_ZONES = {"t": 0.0, "v": []}


def _ecrans_linux():
    """Écrans (x, y, largeur, hauteur) sous Linux : Tk ne connaît que la surface totale. Relu au plus toutes les 10 s."""
    if time.time() - _ZONES["t"] < 10:
        return _ZONES["v"]
    _ZONES.update(t=time.time(), v=[])
    try:
        from Xlib import display
        from Xlib.ext import randr  # noqa: F401
        d = display.Display()
        try:
            r = d.screen().root
            _ZONES["v"] = [(m.x, m.y, m.width_in_pixels, m.height_in_pixels) for m in r.xrandr_get_monitors().monitors]
            p = r.get_full_property(d.intern_atom("_NET_WORKAREA"), 0)      # sans les barres du bureau
            if p and len(p.value) >= 4:
                ax, ay, al, ah = list(p.value)[:4]
                _ZONES["v"] = [z for z in ((max(x, ax), max(y, ay), min(x + l, ax + al) - max(x, ax),
                                            min(y + h, ay + ah) - max(y, ay)) for x, y, l, h in _ZONES["v"])
                               if z[2] > 300 and z[3] > 200]
        finally:
            d.close()
    except Exception as e:
        logging.getLogger("app").debug("Écrans : %s", e)
    return _ZONES["v"]


def zone_ecran(w):
    """Place utilisable (x, y, largeur, hauteur) de l'écran où se trouve la fenêtre w, sans la barre des tâches."""
    mx, my = w.winfo_rootx() + w.winfo_width() // 2, w.winfo_rooty() + min(20, w.winfo_height() // 2)
    try:
        if IS_WIN:
            import ctypes
            from ctypes import wintypes

            class Info(ctypes.Structure):
                _fields_ = [("taille", wintypes.DWORD), ("ecran", wintypes.RECT), ("libre", wintypes.RECT), ("d", wintypes.DWORD)]
            u = ctypes.WinDLL("user32")
            u.MonitorFromPoint.argtypes, u.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], ctypes.c_void_p
            u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.POINTER(Info)]
            i = Info()
            i.taille = ctypes.sizeof(Info)
            if u.GetMonitorInfoW(u.MonitorFromPoint(wintypes.POINT(mx, my), 2), ctypes.byref(i)):      # 2 : le plus proche
                r = i.libre
                return r.left, r.top, r.right - r.left, r.bottom - r.top
        elif IS_MAC:
            from AppKit import NSScreen
            ecrans = list(NSScreen.screens())
            haut = ecrans[0].frame().size.height            # macOS compte depuis le bas de l'écran principal
            zones = []
            for s in ecrans:
                v = s.visibleFrame()
                zones.append((int(v.origin.x), int(haut - v.origin.y - v.size.height), int(v.size.width), int(v.size.height)))
            return _plus_proche(zones, mx, my)
        elif _ecrans_linux():
            return _plus_proche(_ecrans_linux(), mx, my)
    except Exception as e:
        logging.getLogger("app").debug("Zone de l'écran : %s", e)
    return 0, 25 if IS_MAC else 0, w.winfo_screenwidth(), w.winfo_screenheight() - (100 if IS_MAC else 60)


def _plus_proche(zones, x, y):
    return min(zones, key=lambda z: max(z[0] - x, 0, x - z[0] - z[2]) + max(z[1] - y, 0, y - z[1] - z[3]))


def garder_visible(w):
    """Ramène la fenêtre w entièrement dans son écran ; plus grande que l'écran, elle est réduite à sa taille."""
    try:
        if not w.winfo_viewable() or w.overrideredirect() or w.state() != "normal":
            return
        if w.attributes("-fullscreen") if not IS_LINUX else False:
            return
        zx, zy, zl, zh = zone_ecran(w)
        x, y, l, h = w.winfo_x(), w.winfo_y(), w.winfo_width(), w.winfo_height()
        bord, titre = max(0, w.winfo_rootx() - x), max(0, w.winfo_rooty() - y)
        if not 0 < titre < 120:
            titre = 0 if IS_MAC else 37
        nl, nh = min(l, zl), min(h, zh - titre)
        nx = max(zx - bord, min(x, zx + zl - nl - bord))
        ny = max(zy, min(y, zy + zh - nh - titre))
        if (nl, nh) != (l, h):
            ml, mh = w.minsize()
            w.minsize(min(ml, nl), min(mh, nh))
            w.geometry(f"{nl}x{nh}+{nx}+{ny}")
        elif (nx, ny) != (x, y):
            w.geometry(f"+{nx}+{ny}")               # position seule : la fenêtre continue de suivre son contenu
    except (tk.TclError, ValueError):
        pass


def surveiller_fenetres(root):
    """Toutes les fenêtres : ramenées dans l'écran à l'ouverture, et quand leur contenu les agrandit. Déplacées ou
    agrandies à la souris, elles restent où l'utilisateur les met."""
    vues = weakref.WeakKeyDictionary()

    def ouverte(e):
        if isinstance(e.widget, (tk.Toplevel, tk.Tk)) and e.widget not in vues:
            vues[e.widget] = (e.widget.winfo_width(), e.widget.winfo_height())
            e.widget.after_idle(garder_visible, e.widget)

    def change(e):
        w = e.widget
        if w not in vues or (e.width, e.height) == vues[w]:
            return
        plus, vues[w] = e.width > vues[w][0] or e.height > vues[w][1], (e.width, e.height)
        if plus and (e.width, e.height) == (w.winfo_reqwidth(), w.winfo_reqheight()):
            w.after_idle(garder_visible, w)
    for classe in ("Toplevel", root.winfo_class()):
        root.bind_class(classe, "<Map>", ouverte, add="+")
        root.bind_class(classe, "<Configure>", change, add="+")


def corps_defilant(w):
    """Cadre où construire le contenu de la fenêtre w. Il remplit la fenêtre ; si elle est trop basse pour tout montrer (petit
    écran, grande police), un ascenseur apparaît à droite et la molette défile."""
    cv = tk.Canvas(w, highlightthickness=0, bd=0, background=ttk.Style().lookup("TFrame", "background") or w.cget("background"))
    sb = ttk.Scrollbar(w, orient="vertical", command=cv.yview)
    f = ttk.Frame(cv)
    it = cv.create_window(0, 0, window=f, anchor="nw")
    cv.configure(yscrollcommand=sb.set)
    cv.pack(side="left", fill="both", expand=True)
    vu = {}

    def ajuste(_e=None):
        rl, rh = f.winfo_reqwidth(), f.winfo_reqheight()
        if vu.get("req") != (rl, rh) and rl > 1:             # taille souhaitée de la fenêtre, si elle n'est pas fixée
            vu["req"] = (rl, rh)
            cv.configure(width=rl, height=min(rh, zone_ecran(w)[3] - 45))
        lx, hx = cv.winfo_width(), cv.winfo_height()
        if hx <= 1:
            return
        trop = rh > hx + 1
        if trop != bool(sb.winfo_manager()):
            if trop:
                sb.pack(side="right", fill="y", before=cv)
            else:
                sb.pack_forget()
                cv.yview_moveto(0)
        cv.itemconfigure(it, width=lx, height=max(hx, rh))
        cv.configure(scrollregion=(0, 0, lx, max(hx, rh)))

    def suivre():
        try:
            if not cv.winfo_exists():
                return
            ajuste()
            cv.after(250, suivre)
        except tk.TclError:
            pass

    def molette(e):
        try:
            if not cv.winfo_exists() or not sb.winfo_manager() or e.widget.winfo_class() in (
                    "Text", "Treeview", "Listbox", "TCombobox", "TSpinbox", "Spinbox", "TScrollbar", "Scrollbar") or (
                    e.widget.winfo_class() == "Canvas" and e.widget is not cv):
                return
        except (AttributeError, tk.TclError):
            return
        haut = e.num == 4 or (e.num != 5 and e.delta > 0)
        cv.yview_scroll(-3 if haut else 3, "units")
    cv.configure(yscrollincrement=20)
    for ev in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
        w.bind(ev, molette, add="+")
    cv.bind("<Configure>", ajuste)
    f.ajuste = ajuste

    def debut():
        """Avant l'affichage : contenu mesuré tout de suite. Sinon la fenêtre s'ouvre en 1 x 1 pixel, et Ubuntu (Wayland)
        peut la laisser ainsi : une simple barre verticale."""
        try:
            f.update_idletasks()
        except tk.TclError:
            return
        suivre()
    cv.after_idle(debut)
    return f


def ech(n):
    """Taille en pixels prévue pour Windows → taille pour cet écran."""
    return int(round(n * ECHELLE[0]))


def taille(larg, haut):
    """« LxH » agrandi pour cet écran, sans le dépasser."""
    lx, hx = ech(larg), ech(haut)
    if ECHELLE[1]:
        lx, hx = min(lx, ECHELLE[1] - 40), min(hx, ECHELLE[2] - 100)
    return f"{lx}x{hx}"
log = logging.getLogger("app")


def date_fr(t):
    """Date enregistrée « 2026-12-22 12:50:31 » -> affichage « 22/12/2026 12:50 » (texte rendu tel quel sinon).
    Pour l'affichage seulement : les fichiers et les tris gardent le format enregistré."""
    t = str(t or "")
    m = re.match(r"(\d{4})-(\d\d)-(\d\d) (\d\d:\d\d)", t)
    return f"{m.group(3)}/{m.group(2)}/{m.group(1)} {m.group(4)}" if m else t


def duree_texte(s):
    """Durée lisible : 45 s, 12 min, 5 h, 3 jours."""
    s = abs(int(s))
    return f"{s} s" if s < 120 else f"{s // 60} min" if s < 7200 else f"{s // 3600} h" if s < 172800 \
        else f"{s // 86400} jours"


def lire_horloge(res):
    """Réponse de la commande « clock » d'un répéteur (« 18:10 - 25/12/2026 UTC ») -> écart avec le PC en secondes
    (à une demi-minute près), ou None."""
    m = re.search(r"(\d\d):(\d\d) - (\d+)/(\d+)/(\d{4}) UTC", res or "")
    if not m:
        return None
    h, mi, j, mo, a = map(int, m.groups())
    try:
        t = datetime.datetime(a, mo, j, h, mi, 30, tzinfo=datetime.timezone.utc).timestamp()
    except ValueError:
        return None
    return int(t - time.time())


def date_courte(t):
    """Date enregistrée « 2026-12-22 12:50:31 » -> affichage « 22/12 12:50 » (texte rendu tel quel sinon)."""
    m = re.match(r"\d{4}-(\d\d)-(\d\d) (\d\d:\d\d)", t or "")
    return f"{m.group(2)}/{m.group(1)} {m.group(3)}" if m else (t or "")


if IS_MAC:
    # macOS : le clic droit est le bouton 2 (ou Ctrl+clic) et les raccourcis utilisent Cmd.
    # Toute liaison écrite pour Windows/Linux (<Button-3>, <Control-c>…) est doublée automatiquement.
    def _mac_variantes(seq):
        if not isinstance(seq, str):
            return []
        out = []
        if "<Button-3>" in seq:
            out += [seq.replace("<Button-3>", "<Button-2>"), seq.replace("<Button-3>", "<Control-Button-1>")]
        if "<Control-" in seq and "Button" not in seq:
            out.append(seq.replace("<Control-", "<Command-"))
        return out

    def _mac_patch(name):
        orig = getattr(tk.Misc, name)

        def wrapped(self, *args, **kw):
            r = orig(self, *args, **kw)
            seq_i = 1 if name == "bind_class" else 0          # bind_class(classe, séquence, …)
            if len(args) > seq_i and (len(args) > seq_i + 1 or kw.get("func")):
                for v in _mac_variantes(args[seq_i]):
                    a = list(args)
                    a[seq_i] = v
                    orig(self, *a, **kw)
            return r
        setattr(tk.Misc, name, wrapped)
    for _n in ("bind", "bind_class", "bind_all"):
        _mac_patch(_n)
    _orig_tag_bind = tk.Text.tag_bind

    def _tag_bind(self, tag, seq=None, func=None, add=None):
        r = _orig_tag_bind(self, tag, seq, func, add)
        if func is not None:
            for v in _mac_variantes(seq):
                _orig_tag_bind(self, tag, v, func, add)
        return r
    tk.Text.tag_bind = _tag_bind

try:
    from bleak import BleakScanner  # noqa: F401
except Exception:                       # pragma: no cover
    BleakScanner = None
try:
    from meshcore import EventType  # noqa: F401
except Exception:                       # pragma: no cover
    EventType = None

# ---------------------------------------------------------------- brouillage des secrets dans les fichiers
# Clés privées (cles_privees.json) et mots de passe TCP / MQTT (config.json) sont enregistrés « brouillés »
# avec une clé dérivée de la clé du canal Public (écrite dans le code). Ce n'est PAS un vrai chiffrement :
# le but est qu'on ne les lise pas en ouvrant ou en fouillant les fichiers (recherche de texte, copie, partage).
_BROUILLE_CLE = hashlib.sha256(b"TiltoCore-brouillage-v1" + bytes.fromhex("8b3387e9c5cdea6ac9e5edbaa115cd72")).digest()
BROUILLE_PREFIXE = "tc1:"


def _flux(nonce, n):
    out = bytearray()
    i = 0
    while len(out) < n:
        out += hashlib.sha256(_BROUILLE_CLE + nonce + i.to_bytes(4, "big")).digest()
        i += 1
    return bytes(out[:n])


def brouiller(texte):
    """Texte -> « tc1:… » (illisible dans le fichier). Vide reste vide ; déjà brouillé reste tel quel."""
    if not texte or str(texte).startswith(BROUILLE_PREFIXE):
        return texte or ""
    import base64
    import hmac
    data = str(texte).encode("utf-8")
    nonce = os.urandom(12)
    ct = bytes(a ^ b for a, b in zip(data, _flux(nonce, len(data))))
    tag = hmac.new(_BROUILLE_CLE, nonce + ct, "sha256").digest()[:8]
    return BROUILLE_PREFIXE + base64.urlsafe_b64encode(nonce + ct + tag).decode("ascii")


def debrouiller(texte):
    """« tc1:… » -> texte d'origine ; un texte non brouillé (ancien fichier) est rendu tel quel ;
    un texte abîmé donne "" (et un avertissement dans le journal)."""
    if not texte or not str(texte).startswith(BROUILLE_PREFIXE):
        return texte or ""
    import base64
    import hmac
    try:
        raw = base64.urlsafe_b64decode(str(texte)[len(BROUILLE_PREFIXE):].encode("ascii"))
        nonce, ct, tag = raw[:12], raw[12:-8], raw[-8:]
        if not hmac.compare_digest(tag, hmac.new(_BROUILLE_CLE, nonce + ct, "sha256").digest()[:8]):
            raise ValueError("contrôle incorrect")
        return bytes(a ^ b for a, b in zip(ct, _flux(nonce, len(ct)))).decode("utf-8")
    except Exception as e:
        log.warning("Secret illisible dans un fichier (%s) : ignoré", e)
        return ""


MODULES_SEPARES = ("tc_carte", "tc_mqtt", "tc_firmware", "tc_localites", "tc_repeteur", "tc_reglages", "tc_fiches",
                   "tc_outils", "tc_radio", "tc_fenetres", "tc_liaison",
                   "tc_preparation", "tc_extraits", "tc_moteur", "tc_voisins", "tc_maj", "tc_flash", "tc_modeles", "tc_liens")


# ---------------------------------------------------------------- enregistrement des fichiers
_ECRITURE = threading.RLock()          # un seul enregistrement à la fois (interface et fils de fond)


def ecrire_octets(path, data, coupure=False):
    """Écrit d'abord <fichier>.tmp puis le met à la place de l'ancien : si le programme s'arrête pendant l'écriture,
    l'ancien fichier reste entier. coupure : attend aussi que tout soit sur le disque (coupure de courant)."""
    tmp = path + ".tmp"
    with _ECRITURE:
        with open(tmp, "wb") as fh:
            fh.write(data)
            if coupure:
                fh.flush()
                os.fsync(fh.fileno())
        if not IS_WIN and os.path.exists(path):
            shutil.copymode(path, tmp)             # droits du fichier gardés
        for _ in range(10):
            try:
                os.replace(tmp, path)
                return
            except PermissionError:                # Windows : fichier ouvert un instant ailleurs (antivirus…)
                time.sleep(0.05)
        log.info("%s : remplacement refusé par Windows, écriture directe", os.path.basename(path))
        with open(path, "wb") as fh:               # dernier recours : mieux que de ne rien enregistrer
            fh.write(data)


def ecrire_json(path, data, indent=1, coupure=False, **options):
    """Enregistre `data` en JSON (UTF-8, accents lisibles), comme ecrire_octets. `options` : celles de json.dumps."""
    texte = json.dumps(data, indent=indent, **{"ensure_ascii": False, **options})
    ecrire_octets(path, texte.replace("\n", os.linesep).encode("utf-8"), coupure)


# ---------------------------------------------------------------- fichiers temporaires
# Tout va dans %TEMP%/TiltoCore : effacé dès que le fichier ne sert plus, à la fermeture, et au démarrage
# (reste d'un arrêt brutal).
def temp_dossier():
    import tempfile
    return os.path.join(tempfile.gettempdir(), "TiltoCore")


def temp_ecrit(nom, data):
    """Écrit un fichier temporaire et renvoie son chemin."""
    d = temp_dossier()
    os.makedirs(d, exist_ok=True)
    path = os.path.join(d, os.path.basename(nom))
    with open(path, "wb") as fh:
        fh.write(data)
    return path


def temp_efface(path):
    """Efface un fichier temporaire, et le dossier s'il est vide."""
    if not path:
        return
    try:
        os.remove(path)
    except FileNotFoundError:
        pass
    except OSError as e:
        logging.getLogger("app").info("Fichier temporaire pas encore effacé (%s) : %s", path, e)
    try:
        os.rmdir(temp_dossier())
    except OSError:
        pass


def temp_nettoie(scripts=False):
    """Vide le dossier temporaire de TiltoCore ; scripts=True : aussi un ancien script de mise à jour des librairies."""
    d = temp_dossier()
    if os.path.isdir(d) and not os.path.islink(d):
        shutil.rmtree(d, ignore_errors=True)
        if os.path.isdir(d):
            logging.getLogger("app").info("Dossier temporaire pas entièrement effacé : %s", d)
    if scripts:
        for ext in (".bat", ".sh", ".command"):
            try:
                os.remove(os.path.join(os.path.dirname(d), "tiltocore_maj_librairies" + ext))
            except OSError:
                pass


def reuse_window(app, key):
    """Une seule fenêtre par objet : si celle de `key` (type, identifiant…) est déjà ouverte, la remettre au
    premier plan et la renvoyer ; sinon None (l'appelant ouvre la sienne, puis register_window)."""
    w = app.__dict__.setdefault("detail_wins", {}).get(key)
    if w is None:
        return None
    win = getattr(w, "win", w)
    try:
        if win.winfo_exists():
            win.deiconify()
            win.lift()
            win.focus_force()
            return win
    except tk.TclError:
        pass
    app.detail_wins.pop(key, None)
    return None


def register_window(app, key, w):
    """Retient la fenêtre ouverte pour `key` (un Toplevel ou un objet avec .win) ; oublie les fenêtres fermées."""
    reg = app.__dict__.setdefault("detail_wins", {})
    for k, x in list(reg.items()):
        try:
            alive = getattr(x, "win", x).winfo_exists()
        except tk.TclError:
            alive = False
        if not alive:
            del reg[k]
    reg[key] = w


def relier_modules(ns):
    """Relie les modules séparés et le fichier principal (espace de noms `ns`) dans les deux sens :
    le principal reçoit les fonctions et classes des modules, chaque module reçoit celles du principal
    qu'il n'a pas lui-même (liaison au démarrage : aucune n'est redéfinie ensuite)."""
    import importlib
    mods = [importlib.import_module(m) for m in MODULES_SEPARES]
    for m in mods:
        for k, v in vars(m).items():
            if not k.startswith("__") and k not in ns:
                ns[k] = v
    for m in mods:
        for k, v in list(ns.items()):
            if not k.startswith("__") and k not in vars(m):
                setattr(m, k, v)
    return mods
