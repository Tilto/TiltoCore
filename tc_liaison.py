"""TiltoCore — fenêtre « Liaison module » : profils des modules déjà utilisés sur ce PC, connexion et
déconnexion, ajout d'un module (recherche Bluetooth et USB).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.13.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


def liaison_label(cx):
    """Texte court d'une liaison {"adresse", "appareil"} : « Bluetooth … » ou « USB COM5 »."""
    if not cx or not cx.get("adresse"):
        return "—"
    a = str(cx["adresse"])
    if a.startswith("serial:"):
        return "USB " + a[len("serial:"):]
    return "Bluetooth " + a


class LiaisonWindow:
    """Liste des modules (profils) connus sur ce PC. Clic sur un module : on bascule sur son profil et
    TiltoCore s'y connecte (reconnexion automatique comme avant). « Ajouter un module » cherche en
    Bluetooth et en USB ; à la première connexion réussie, son profil (dossier modules/xxxx) est créé et
    la façon de le joindre y est mémorisée. Aucune boîte bloquante : les messages s'affichent ici."""

    COLS = (("nom", "Compagnon", 230), ("id", "Profil", 70), ("liaison", "Liaison", 200),
            ("etat", "État", 120), ("dernier", "Dernier message", 130))

    @classmethod
    def open(cls, app, scan=False):
        w = getattr(app, "liaison_win", None)
        try:
            if w is not None and w.win.winfo_exists():
                w.win.deiconify()
                w.win.lift()
                w.refresh()
                if scan:
                    w.add_module()
                return w
        except tk.TclError:
            pass
        app.liaison_win = cls(app)
        if scan:
            app.liaison_win.add_module()
        return app.liaison_win

    def __init__(self, app):
        self.app = app
        self.found = []
        self.reprise = False             # liaison coupée pour la recherche : à reprendre si on n'en choisit pas d'autre
        self.attendu = None              # adresse dont la connexion a été lancée d'ici : établie, la fenêtre se ferme
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — liaison compagnon")
        w.geometry(taille(820, 560))
        w.transient(app.root)
        corps = corps_defilant(w)
        ttk.Label(corps, padding=(10, 10, 10, 4), wraplength=ech(790), justify="left", text=(
            "Compagnons déjà utilisés sur ce PC (un profil chacun : historique, voisins, réglages). Double-clic "
            "ou « Utiliser ce compagnon » : TiltoCore affiche ses données et s'y connecte (reconnexion "
            "automatique). Tant qu'il n'est pas connecté, ses messages restent lisibles.")).pack(anchor="w")
        ttk.Label(corps, padding=(10, 0, 10, 6), wraplength=ech(790), justify="left", foreground="#b26b00", text=(
            "⚠ En Bluetooth, un compagnon ne parle qu'à UN appareil à la fois : ferme d'abord MeshCore sur le téléphone "
            "(ou coupe son Bluetooth), sinon le PC ne peut pas s'y connecter.")).pack(anchor="w")
        f = ttk.Frame(corps, padding=(10, 0, 10, 0))
        f.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(f, columns=[c[0] for c in self.COLS], show="headings", height=7,
                                 selectmode="browse")
        for c, t, wd in self.COLS:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=ech(wd), anchor="w" if c in ("nom", "liaison") else "center")
        self.tree.tag_configure("cur", font=(UI_FONT, 9, "bold"))
        self.tree.tag_configure("on", foreground="#1a7f37")
        sb = ttk.Scrollbar(f, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", lambda e: self.use())
        self.tree.bind("<<TreeviewSelect>>", lambda e: self.update_buttons())
        self.tree.bind("<Button-3>", self.row_menu)

        bf = ttk.Frame(corps, padding=(10, 6, 10, 0))
        bf.pack(fill="x")
        self.btn_use = ttk.Button(bf, text="Utiliser ce compagnon", command=self.use)
        self.btn_use.pack(side="left")
        Tooltip(self.btn_use, "Affiche les données de ce compagnon et s'y connecte.")
        self.btn_cx = ttk.Button(bf, text="Se connecter au compagnon", command=self.toggle)
        self.btn_cx.pack(side="left", padx=6)
        Tooltip(self.btn_cx, "Connexion / déconnexion physique du compagnon affiché (son profil reste chargé).")
        ttk.Separator(bf, orient="vertical").pack(side="left", fill="y", padx=6)
        self.btn_add = ttk.Button(bf, text="Ajouter un compagnon…", command=self.add_module)
        self.btn_add.pack(side="left")
        Tooltip(self.btn_add, "Cherche les compagnons MeshCore en Bluetooth (8 s) et les ports USB.\n"
                              "À la première connexion réussie, son profil est créé.")
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="right")
        self.info = ttk.Label(corps, padding=(10, 4, 10, 0), text="", wraplength=ech(790), justify="left")
        self.info.pack(anchor="w")

        # résultats de la recherche (cachés tant qu'on n'a pas cherché)
        self.ff = ttk.LabelFrame(corps, text="Compagnons trouvés", padding=6)
        self.ftree = ttk.Treeview(self.ff, columns=("nom", "liaison", "signal"), show="headings", height=5,
                                  selectmode="browse")
        for c, t, wd in (("nom", "Nom", 330), ("liaison", "Liaison", 260), ("signal", "Signal", 90)):
            self.ftree.heading(c, text=t)
            self.ftree.column(c, width=ech(wd), anchor="w" if c != "signal" else "center")
        self.ftree.tag_configure("autre", foreground="#888")
        self.ftree.pack(fill="both", expand=True)
        self.ftree.bind("<Double-1>", lambda e: self.connect_found())
        fb = ttk.Frame(self.ff)
        fb.pack(fill="x", pady=(4, 0))
        w.bind("<Destroy>", self._ferme, add="+")
        self.show_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(fb, text="Afficher tous les appareils Bluetooth", variable=self.show_all,
                        command=self.fill_found).pack(side="left")
        ttk.Button(fb, text="Connecter ce compagnon", command=self.connect_found).pack(side="right")
        self.refresh()

    def _ferme(self, ev):
        """Fenêtre fermée après une recherche sans rien choisir : on se reconnecte au compagnon d'avant."""
        if ev.widget is not self.win or not self.reprise:
            return
        self.reprise = False
        try:                                # TiltoCore qui se ferme : la fenêtre principale n'existe plus, rien à faire
            self.app.root.after(300, self._reprendre)
        except tk.TclError:
            pass

    def _reprendre(self):
        if not (self.app.connected or self.app.worker.want):
            self.connect_current()

    def connexion_etablie(self):
        """Connexion lancée depuis cette fenêtre et établie : elle n'a plus rien à dire, elle se ferme. Une reconnexion
        automatique, elle, ne ferme pas la fenêtre."""
        if self.attendu and str(self.app.worker.target) == self.attendu:
            self.attendu, self.reprise = None, False
            self.win.destroy()

    # ------------------------------------------------------------ affichage
    def say(self, text, color="#555"):
        try:
            self.info.configure(text=text, foreground=color)
        except tk.TclError:
            pass

    def refresh(self):
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:
            return
        sel = self.tree.selection()
        cur = MODULE_INFO.get("id")
        self.tree.delete(*self.tree.get_children())
        app = self.app
        for p in list_module_profiles():
            mj = read_module_json(os.path.join(MODULES_DIR, p["id"]))
            cx = MODULE_INFO.get("connexion") if p["id"] == cur else mj.get("connexion")
            etat = ""
            tags = []
            if p["id"] == cur:
                tags.append("cur")
                if app.connected:
                    etat = "● connecté"
                    tags.append("on")
                elif app.worker.want:
                    etat = "connexion…"
                else:
                    etat = "affiché"
            last = datetime.datetime.fromtimestamp(p["dernier"]).strftime("%d/%m/%Y %H:%M") if p["dernier"] else "—"
            self.tree.insert("", "end", iid=p["id"], tags=tags,
                             values=(p["nom"], p["id"], liaison_label(cx), etat, last))
        keep = [i for i in sel if self.tree.exists(i)]
        if keep:
            self.tree.selection_set(keep)
        elif cur and self.tree.exists(cur):
            self.tree.selection_set(cur)
        if not self.tree.get_children():
            self.say("Aucun compagnon encore : clique sur « Ajouter un compagnon… » (compagnon allumé, proche du PC, "
                     "déconnecté du téléphone — ou branché en USB).")
        self.update_buttons()

    def update_buttons(self):
        app = self.app
        busy = app.connected or app.worker.want
        try:
            self.btn_cx.configure(text="Se déconnecter du compagnon" if busy else "Se connecter au compagnon")
            sel = self.tree.selection()
            self.btn_use.configure(state="normal" if sel and (sel[0] != MODULE_INFO.get("id") or not busy)
                                   else "disabled")
        except tk.TclError:
            pass

    # ------------------------------------------------------------ actions
    def use(self):
        sel = self.tree.selection()
        if not sel:
            return
        mid = sel[0]
        app, wk = self.app, self.app.worker
        self.reprise = False
        if mid == MODULE_INFO.get("id"):
            if not (app.connected or wk.want):
                self.connect_current()
            return
        mj = read_module_json(os.path.join(MODULES_DIR, mid))
        cx = mj.get("connexion") or {}
        target = cx.get("adresse")
        self.attendu = str(target) if target else None
        if target:
            app.cfg["adresse"] = target
            app.cfg["appareil"] = cx.get("appareil") or target
            save_config(app.cfg)
        self.say(f"Bascule sur {mj.get('nom') or mid}" + (f" et connexion ({liaison_label(cx)})…" if target else
                 " — liaison pas encore mémorisée : recherche du compagnon (Bluetooth et USB)…"),
                 "#555" if target else "#b26b00")
        self._prefer = None if target else (mj.get("nom") or "")

        async def seq():
            if wk.want or wk.is_connected():
                await wk.stop_auto()
            await wk.view_module(mid)
            if target:
                wk.expect_mid = mid           # si un autre module répond, on ne bascule pas sur lui
                await wk.start_auto(target)
            else:                       # ancien profil : on le cherche, son nom Bluetooth contient son nom
                await wk.scan_all()
        wk.submit(seq())

    def row_menu(self, ev):
        """Clic droit sur un module : Utiliser (comme le double-clic), Se déconnecter, Supprimer."""
        row = self.tree.identify_row(ev.y)
        if not row:
            return "break"
        self.tree.selection_set(row)
        self.tree.focus(row)
        self.update_buttons()
        app = self.app
        cur = row == MODULE_INFO.get("id")
        busy = app.connected or app.worker.want
        m = tk.Menu(self.win, tearoff=0)
        m.add_command(label="Utiliser ce compagnon", command=self.use,
                      state="normal" if not (cur and busy) else "disabled")
        m.add_command(label="Se déconnecter du compagnon", command=self.toggle,
                      state="normal" if cur and busy else "disabled")
        m.add_separator()
        m.add_command(label="Supprimer ce profil…", command=lambda: self.delete_profile(row),
                      state="disabled" if cur else "normal")
        m.tk_popup(ev.x_root, ev.y_root)
        return "break"

    def delete_profile(self, mid):
        """Retire un profil de la liste : son dossier modules/<id> est déplacé dans modules_supprimes/
        (rien n'est effacé ; on peut le remettre dans modules/ à la main)."""
        if mid == MODULE_INFO.get("id"):
            self.say("Ce profil est affiché : bascule d'abord sur un autre compagnon pour le supprimer.", "#b26b00")
            return
        src = os.path.join(MODULES_DIR, mid)
        nom = read_module_json(src).get("nom") or mid
        if not messagebox.askyesno("TiltoCore", f"Supprimer le profil « {nom} » ({mid}) ?\n\n"
                                   "Son historique, ses voisins et ses réglages sont déplacés dans le dossier "
                                   "modules_supprimes (rien n'est effacé définitivement).", parent=self.win):
            return
        dst_dir = os.path.join(APP_DIR, "modules_supprimes")
        dst = os.path.join(dst_dir, f"{mid}_{datetime.datetime.now():%Y%m%d-%H%M%S}")
        try:
            os.makedirs(dst_dir, exist_ok=True)
            shutil.move(src, dst)
        except OSError as e:
            self.say(f"Impossible de supprimer le profil {mid} : {e}", "#c62828")
            return
        log.info("Profil %s (%s) déplacé dans %s", mid, nom, dst)
        self.say(f"Profil « {nom} » supprimé (déplacé dans modules_supprimes).")
        self.refresh()

    def connect_current(self):
        cx = MODULE_INFO.get("connexion") or {}
        target = cx.get("adresse") or self.app.cfg.get("adresse")
        if not target:
            self.say("Ce profil ne sait pas encore comment joindre son compagnon : « Ajouter un compagnon… ».",
                     "#b26b00")
            return
        self.attendu = str(target)
        self.app.cfg["adresse"] = target
        self.app.cfg["appareil"] = cx.get("appareil") or self.app.cfg.get("appareil") or target
        save_config(self.app.cfg)
        self.say(f"Connexion à {MODULE_INFO.get('nom') or target} ({liaison_label({'adresse': target})})…")
        self.app.worker.expect_mid = MODULE_INFO.get("id")
        self.app.worker.submit(self.app.worker.start_auto(target))

    def toggle(self):
        if self.app.connected or self.app.worker.want:
            self.say("Déconnexion du compagnon (son profil reste affiché)…")
            self.reprise, self.attendu = False, None
            self.app.on_disconnect()
            # le bouton devient « Se connecter » : bloqué un instant, sinon un 2e clic reconnecte aussitôt
            self.btn_cx.configure(state="disabled")
            self.win.after(2500, self._debloque)
        else:
            self.reprise = False
            self.connect_current()

    def _debloque(self):
        try:
            self.btn_cx.configure(state="normal")
        except tk.TclError:
            pass

    def add_module(self):
        coupe = self.app.connected or self.app.worker.want
        self.reprise, self.attendu = self.reprise or coupe, None
        self.say((f"{MODULE_INFO.get('nom') or 'Le compagnon actuel'} est déconnecté pendant la recherche. " if coupe
                  else "") + "Recherche des compagnons : Bluetooth (8 s) et ports USB… Le téléphone doit être "
                 "déconnecté du compagnon.")
        self.btn_add.configure(state="disabled")
        self._prefer = None
        self.app.worker.submit(self.app.worker.scan_all())

    def show_found(self, found):
        try:
            self.btn_add.configure(state="normal")
        except tk.TclError:
            return
        self.found = found or []
        if not self.found:
            self.say("Aucun compagnon trouvé. Vérifie qu'il est allumé et proche du PC, déconnecté du téléphone "
                     "(coupe le Bluetooth du téléphone), que le Bluetooth du PC est activé — ou branche-le en "
                     "USB puis recommence." + self._texte_reprise(), "#c00000")
            self.ff.pack_forget()
            return
        likely = [x for x in self.found if x.get("type", "meshcore") != "autre"]
        self.show_all.set(not likely)
        self.ff.pack(fill="both", expand=True, padx=10, pady=(6, 10))
        self.fill_found()
        self.say(f"{len(likely)} compagnon(s) MeshCore possible(s). Double-clic ou « Connecter ce compagnon » : "
                 "à la première connexion, son profil est créé." + self._texte_reprise(),
                 "#1a7f37" if likely else "#b26b00")

    def _texte_reprise(self):
        if not self.reprise:
            return ""
        return f" Pour revenir à {MODULE_INFO.get('nom') or 'ton compagnon'} : ferme cette fenêtre."

    def fill_found(self):
        self.ftree.delete(*self.ftree.get_children())
        lst = self.found if self.show_all.get() else [x for x in self.found if x.get("type") != "autre"]
        lst = sorted(lst, key=lambda x: (x.get("type") == "usb", x.get("type") == "autre", -(x.get("rssi") or -999)))
        tags = {"uart": "  (service MeshCore)", "puce": "  (nom de puce : MeshCore ?)"}
        for i, x in enumerate(lst):
            self.ftree.insert("", "end", iid=str(i), tags=("autre",) if x.get("type") == "autre" else (),
                              values=((x.get("nom") or "(sans nom)") + tags.get(x.get("type"), ""),
                                      liaison_label({"adresse": x["adresse"]}),
                                      f"{x['rssi']} dBm" if x.get("rssi") is not None else "—"))
        self._shown = lst
        if lst:
            pick = "0"
            pref = "".join(ch for ch in (getattr(self, "_prefer", None) or "") if ch.isalnum()).lower()
            if pref:                    # profil cherché : présélectionner l'appareil qui porte son nom
                for i, x in enumerate(lst):
                    if pref and pref in "".join(ch for ch in (x.get("nom") or "") if ch.isalnum()).lower():
                        pick = str(i)
                        break
            self.ftree.selection_set(pick)
            self.ftree.see(pick)

    def connect_found(self):
        sel = self.ftree.selection()
        if not sel:
            return
        x = self._shown[int(sel[0])]
        self.reprise = False
        app, wk = self.app, self.app.worker
        target = x["adresse"]
        self.attendu = str(target)
        app.cfg["adresse"] = target
        app.cfg["appareil"] = x.get("nom") or target
        save_config(app.cfg)
        self.say(f"Connexion à {x.get('nom') or target} ({liaison_label({'adresse': target})})… "
                 "Son profil apparaîtra dans la liste dès que le compagnon répond."
                 + ("" if str(target).startswith("serial:") else " La première fois, TiltoCore demande son code PIN "
                    "(affiché sur son écran, ou 123456)."))

        async def seq():
            if wk.want or wk.is_connected():
                await wk.stop_auto()
            wk.expect_mid = None              # nouveau module : son profil sera créé / repris
            await wk.start_auto(target)
        wk.submit(seq())
