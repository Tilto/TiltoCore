"""TiltoCore — base commune des modules séparés (tc_*.py) : librairies et constantes.

Mêmes valeurs que dans tiltocore.pyw (le fichier à lancer). Chaque module tc_*.py fait
« from tc_commun import * » ; les fonctions et classes de tiltocore.pyw (fenêtres, worker,
config…) y sont reliées au démarrage par tiltocore.pyw (relier_modules).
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
log = logging.getLogger("app")

try:
    from bleak import BleakScanner  # noqa: F401
except Exception:                       # pragma: no cover
    BleakScanner = None
try:
    from meshcore import EventType  # noqa: F401
except Exception:                       # pragma: no cover
    EventType = None

MODULES_SEPARES = ("tc_carte", "tc_mqtt", "tc_firmware", "tc_localites", "tc_repeteur", "tc_reglages", "tc_fiches", "tc_outils")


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
