"""TiltoCore — Liens meshcore:// cliqués dans le navigateur : association avec TiltoCore (registre de l'utilisateur sous
Windows, xdg-mime sous Linux ; rien sous macOS) et ouverture de la fenêtre d'ajout de canal ou de contact.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
import subprocess

from tc_commun import *  # noqa: F401,F403


LIENS_CLE = r"Software\Classes\meshcore"
LIENS_AVANT = "TiltoCoreAvant"            # commande de l'application remplacée (remise si on décoche)
LIENS_DESKTOP = "tiltocore-liens.desktop"
LIENS_MIME = "x-scheme-handler/meshcore"
LIEN_MAX = 4096


def lien_propre(t):
    """Lien meshcore:// sur une seule ligne, ou "" si ce n'en est pas un."""
    t = (t or "").strip()
    return t if t.lower().startswith("meshcore://") and len(t) <= LIEN_MAX and t.isprintable() else ""


def lien_argument():
    """Lien donné au lancement par le navigateur, ou ""."""
    return next((x for x in map(lien_propre, sys.argv[1:]) if x), "")


def liens_commande():
    args = [venv_python(gui=True), os.path.join(APP_DIR, "tiltocore.pyw")]
    if IS_WIN:
        return f'"{args[0]}" "{args[1]}" "%1"'
    # guillemets seulement si nécessaire : xdg-mime ne reconnaît pas un programme écrit entre guillemets
    return " ".join(a if re.fullmatch(r"[\w./+-]+", a) else f'"{a}"' for a in args) + " %u"


def _xdg(*args):
    r = subprocess.run(["xdg-mime", *args], capture_output=True, text=True, timeout=10)
    return r.stdout.strip()


def _dossier_desktop():
    return os.path.join(os.path.expanduser("~"), ".local", "share", "applications")


def _mimeapps():
    """Fichiers où Linux note l'application choisie pour chaque type de lien."""
    return [os.path.join(d, "mimeapps.list") for d in (
        os.environ.get("XDG_CONFIG_HOME") or os.path.join(os.path.expanduser("~"), ".config"), _dossier_desktop())]


def liens_get():
    """Commande (Windows) ou raccourci (Linux) qui ouvre les liens meshcore://, "" si personne, None si non géré."""
    if IS_WIN:
        import winreg
        try:                                      # vue fusionnée : utilisateur puis machine
            with winreg.OpenKey(winreg.HKEY_CLASSES_ROOT, r"meshcore\shell\open\command") as k:
                return winreg.QueryValueEx(k, "")[0] or ""
        except OSError:
            return ""
    if IS_LINUX and shutil.which("xdg-mime"):
        try:
            with open(_mimeapps()[0], encoding="utf-8") as fh:
                if re.search(rf"^{re.escape(LIENS_MIME)}={re.escape(LIENS_DESKTOP)}", fh.read(), re.M):
                    return LIENS_DESKTOP
        except OSError:
            pass
        try:
            return _xdg("query", "default", LIENS_MIME)
        except Exception:
            return None
    return None


def liens_a_nous(cur):
    return "tiltocore.pyw" in (cur or "").lower() or cur == LIENS_DESKTOP


def liens_set(on):
    """Associe les liens meshcore:// à TiltoCore, ou remet comme avant."""
    cur = liens_get()
    if cur is None or (not on and not liens_a_nous(cur)):
        return
    (_liens_windows if IS_WIN else _liens_linux)(on, cur)
    log.info("Liens meshcore:// : %s", "ouverts par TiltoCore" if on else "association retirée")


def _liens_windows(on, cur):
    import winreg
    hk, cmd = winreg.HKEY_CURRENT_USER, LIENS_CLE + r"\shell\open\command"

    def lire(cle, nom):
        try:
            with winreg.OpenKey(hk, cle) as k:
                return winreg.QueryValueEx(k, nom)[0]
        except OSError:
            return ""
    if on:
        avant = lire(cmd, "")                     # celle de l'utilisateur seulement : celle de la machine reste dessous
        with winreg.CreateKey(hk, LIENS_CLE) as k:
            if avant and not liens_a_nous(avant):
                winreg.SetValueEx(k, LIENS_AVANT, 0, winreg.REG_SZ, avant)
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, "URL:MeshCore")
            winreg.SetValueEx(k, "URL Protocol", 0, winreg.REG_SZ, "")
        with winreg.CreateKey(hk, cmd) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, liens_commande())
        return
    avant = lire(LIENS_CLE, LIENS_AVANT)
    if avant:
        with winreg.CreateKey(hk, cmd) as k:
            winreg.SetValueEx(k, "", 0, winreg.REG_SZ, avant)
        with winreg.CreateKey(hk, LIENS_CLE) as k:
            winreg.DeleteValue(k, LIENS_AVANT)
        return
    for x in (cmd, LIENS_CLE + r"\shell\open", LIENS_CLE + r"\shell", LIENS_CLE):
        winreg.DeleteKey(hk, x)


def _liens_linux(on, cur):
    path = os.path.join(_dossier_desktop(), LIENS_DESKTOP)
    try:
        with open(path, encoding="utf-8") as fh:
            m = re.search(r"^X-TiltoCore-Avant=(.+)$", fh.read(), re.M)
        avant = m.group(1).strip() if m else ""
    except OSError:
        avant = ""
    if on:
        avant = avant if liens_a_nous(cur) else cur
        os.makedirs(os.path.dirname(path), exist_ok=True)
        ecrire_octets(path, desktop_entry(liens_commande()).replace(
            "StartupWMClass=Tk\n", f"NoDisplay=true\nMimeType={LIENS_MIME};\n"
            + (f"X-TiltoCore-Avant={avant}\n" if avant else "")).encode("utf-8"))
        _xdg("default", LIENS_DESKTOP, LIENS_MIME)
    else:
        try:
            os.remove(path)
        except FileNotFoundError:
            pass
        for f in _mimeapps():
            try:
                with open(f, encoding="utf-8") as fh:
                    t = fh.read()
            except OSError:
                continue
            n = re.sub(rf"^{re.escape(LIENS_MIME)}={re.escape(LIENS_DESKTOP)};?\n?", "", t, flags=re.M)
            if n != t:
                ecrire_octets(f, n.encode("utf-8"))
        if avant:
            _xdg("default", avant, LIENS_MIME)
    if shutil.which("update-desktop-database"):
        subprocess.run(["update-desktop-database", _dossier_desktop()], capture_output=True, timeout=20)


def liens_demarrage(app):
    """Au lancement : seulement réparer l'association si le dossier de TiltoCore a été déplacé (elle se fait dans les réglages)."""
    if not app.cfg.get("liens_meshcore"):
        return

    def run():
        try:
            cur = liens_get()
            if liens_a_nous(cur) and (cur != liens_commande() if IS_WIN else not _desktop_a_jour()):
                liens_set(True)
        except Exception:
            log.exception("Liens meshcore://")
    threading.Thread(target=run, daemon=True).start()


def _desktop_a_jour():
    try:
        with open(os.path.join(_dossier_desktop(), LIENS_DESKTOP), encoding="utf-8") as fh:
            return f"Exec={liens_commande()}\n" in fh.read()
    except OSError:
        return False


def ouvrir_lien(app, lien):
    """Lien cliqué : fenêtre d'ajout remplie. Rien n'est ajouté sans un clic (toute page web peut contenir un lien)."""
    lien = lien_propre(lien)
    if not lien:
        return
    log.info("Lien meshcore:// reçu du navigateur (%s)", lien[11:].split("?")[0][:20])
    app.show_window()
    if lien.lower().startswith("meshcore://channel/"):
        w = AddChannelDialog(app, preset=lien).win
        if isinstance(w, tk.Toplevel):
            w.lift()
    else:
        app.add_contact_dialog(lien)
