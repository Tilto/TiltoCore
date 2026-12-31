"""TiltoCore — Mises à jour : nouvelle version de TiltoCore sur GitHub (téléchargement, contrôle, sauvegarde,
remplacement) et versions des librairies Python.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.13.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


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


def check_app_depot(repo):
    """État actuel des fichiers du programme sur GitHub (branche main), même si le numéro de version n'a pas changé : une
    correction à faire tester y est mise sans publier de version. L'adresse vise un état précis (commit), pas « le dernier »."""
    def lire(url, accept="*/*"):
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "TiltoCore", "Accept": accept}),
                                    timeout=15) as r:
            return r.read().decode("utf-8")
    c = json.loads(lire(f"https://api.github.com/repos/{repo}/commits/main", "application/vnd.github+json"))
    sha = c["sha"]
    m = re.search(r'^VERSION = "([^"]+)"', lire(f"https://raw.githubusercontent.com/{repo}/{sha}/tiltocore.pyw"), re.M)
    if not m:
        raise RuntimeError("numéro de version introuvable sur GitHub")
    q = datetime.datetime.strptime(c["commit"]["committer"]["date"], "%Y-%m-%dT%H:%M:%SZ")
    q = q.replace(tzinfo=datetime.timezone.utc).astimezone().strftime(DT_FMT)
    return {"version": m.group(1), "titre": f"TiltoCore {m.group(1)}, fichiers du {date_fr(q)}", "date": q, "commit": sha,
            "notes": "Dernière modification sur GitHub :\n" + (c["commit"].get("message") or ""),
            "url": f"https://github.com/{repo}/archive/{sha}.zip", "sha256": "",
            "page": f"https://github.com/{repo}/commits/main"}


DEPOT_IGNORES = {"readme.md", "tiltocore.png"}       # présentation du dépôt : pas pour le dossier du programme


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
        if info.get("commit"):                       # zip du dépôt, sans empreinte : programme contrôlé avant de remplacer
            files = [f for f in files if not f.startswith(".") and f.lower() not in DEPOT_IGNORES]
            for f in files:
                if f.endswith((".py", ".pyw")):
                    with open(os.path.join(src, f), encoding="utf-8") as fh:
                        texte = fh.read()
                    try:
                        compile(texte, f, "exec", dont_inherit=True)
                    except (SyntaxError, ValueError) as e:
                        raise RuntimeError(f"{f} est incomplet ou abîmé sur GitHub ({e}) : rien n'a été remplacé") from e
        progress("sauvegarde de la version actuelle…")
        bak = os.path.join(APP_DIR, "sauvegardes", f"avant_{info['version']}_(version_{VERSION})"
                           + (f"_{datetime.datetime.now():%Y-%m-%d_%Hh%M%S}" if info.get("commit") else ""))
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
                        ecrire_json(cur, mine)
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
    msg = (f"TiltoCore {info['version']} installé"
           + (f" (fichiers de GitHub du {date_fr(info['date'])}, {info['commit'][:7]})" if info.get("commit") else "")
           + f" (ancienne version sauvegardée dans {bak}).")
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


class MajApp:
    """Partie « mises à jour » de la fenêtre principale : la classe App (tiltocore.pyw) en hérite."""

    # ---------------------------------------------------------- librairies Python : vérification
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

    def app_redownload(self, btn=None):
        """« Retélécharger la dernière version » : cherche l'état des fichiers sur GitHub, puis demande confirmation."""
        if btn is not None:
            btn.configure(state="disabled")
        repo = self.cfg.get("depot_github") or "Tilto/TiltoCore"

        def run():
            info, err = None, ""
            try:
                info = check_app_depot(repo)
            except Exception as e:
                log.info("Fichiers de TiltoCore (GitHub) : %s", e)
                err = str(e)

            def fini():
                try:
                    if btn is not None:
                        btn.configure(state="normal")
                except tk.TclError:              # réglages fermés entre-temps
                    pass
                if info:
                    self.show_app_update(info)
                else:
                    messagebox.showwarning("TiltoCore", f"Vérification impossible : {err}")
            self.ui_queue.put(("call", {"fn": fini}))
        threading.Thread(target=run, daemon=True).start()

    def show_app_update(self, info=None):
        info = info or self.app_upd
        if not info:
            return
        depot = bool(info.get("commit"))
        cle = ("maj_app", "depot" if depot else "")
        if reuse_window(self, cle):
            return
        d = tk.Toplevel(self.root)
        register_window(self, cle, d)
        d.title("TiltoCore — retélécharger la dernière version" if depot else "TiltoCore — nouvelle version")
        d.transient(self.root)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"{info['titre']}   (tu as la version {VERSION})",
                  font=(UI_FONT, 11, "bold")).pack(anchor="w")
        t = tk.Text(f, width=80, height=14, wrap="word", font=(UI_FONT, 9))
        t.pack(fill="both", expand=True, pady=8)
        t.insert("1.0", re.sub(r"\*\*(.+?)\*\*", r"\1", info["notes"]) or "(pas de notes)")
        t.configure(state="disabled")
        ttk.Label(f, foreground="#555", wraplength=ech(560), justify="left", text=(
            ("Ces fichiers peuvent contenir une correction en test, pas encore publiée comme version. TiltoCore les "
             "télécharge depuis GitHub, sauvegarde les fichiers actuels " if depot else
             "La mise à jour télécharge le zip publié sur GitHub, vérifie son empreinte, sauvegarde la version actuelle ") +
            "(dossier « sauvegardes »), remplace les fichiers du programme puis redémarre TiltoCore. "
            "Tes données (réglages, modules, notes, historique) ne sont pas touchées ; tes noms de canaux "
            "sont gardés et complétés.")).pack(anchor="w")
        d.etat = ttk.Label(f, text="", foreground="#1a7f37")
        d.etat.pack(anchor="w", pady=(6, 0))
        bf = ttk.Frame(f)
        bf.pack(anchor="e", pady=(8, 0))
        b_go = ttk.Button(bf, text="Retélécharger et redémarrer" if depot else "Mettre à jour et redémarrer", default="active",
                          command=lambda: self.run_app_update(info, d, b_go))
        b_go.pack(side="left", padx=4)
        ttk.Button(bf, text="Annuler" if depot else "Plus tard", command=d.destroy).pack(side="left", padx=4)

        def ignore():
            self.cfg["maj_app_ignoree"] = info["version"]
            save_config(self.cfg)
            d.destroy()
        if not depot:
            ttk.Button(bf, text="Ignorer cette version", command=ignore).pack(side="left", padx=4)
        if info.get("page"):
            ttk.Button(bf, text="Voir sur GitHub", command=lambda: webbrowser.open(info["page"])).pack(
                side="left", padx=4)

    def run_app_update(self, info, dlg, btn):
        btn.configure(state="disabled")
        dlg.esc_busy = lambda: True            # téléchargement et installation : Échap ignoré

        def prog(t):
            self.ui_queue.put(("call", {"fn": lambda: dlg.etat.configure(text=t) if dlg.winfo_exists() else None}))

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
                    if info.get("commit"):       # affiché dans Réglages > Mises à jour : quelle correction le testeur a
                        self.cfg["maj_depot"] = {k: info[k] for k in ("version", "commit", "date")}
                    else:
                        self.cfg.pop("maj_depot", None)
                    save_config(self.cfg)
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
            ttk.Label(f, wraplength=ech(520), justify="left", foreground="#a15c00", text=(
                "Ces versions n'ont pas encore été testées avec TiltoCore. Tant que tout fonctionne, tu peux les "
                "ignorer. Si tu les installes, TiltoCore se ferme, une fenêtre montre l'installation, puis "
                "TiltoCore redémarre. En cas de problème : « Revenir aux versions testées »."
            )).pack(anchor="w")
        if py:
            ttk.Label(f, wraplength=ech(520), justify="left", foreground="#c00000", text=(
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
