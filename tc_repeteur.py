"""TiltoCore — Administration d'un répéteur à distance : connexion, commandes, renommage, accès par clés (ACL).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.13.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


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
        w.geometry(taille(780, 460))
        f = ttk.Frame(w, padding=8)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=ech(740), justify="left", foreground="#555", text=(
            "Compagnons autorisés sur ce répéteur (clé publique, droit). Un compagnon qui s'est connecté avec le "
            "mot de passe admin y est ajouté automatiquement. Droits : Invité, Lecture seule, Lecture-écriture "
            "(room server : peut poster), Administrateur (configuration à distance).")).pack(anchor="w")
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True, pady=6)
        cols = ("cle", "nom", "droit")
        self.t = ttk.Treeview(tf, columns=cols, show="headings", height=12, selectmode="browse")
        for c, txt, wd in (("cle", "Clé (début)", 130), ("nom", "Nom", 360), ("droit", "Droit", 180)):
            self.t.heading(c, text=txt)
            self.t.column(c, width=ech(wd), anchor="w")
        sb = ttk.Scrollbar(tf, command=self.t.yview)
        self.t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.t.pack(side="left", fill="both", expand=True)
        self.t.bind("<Double-1>", lambda e: self.change())
        self.t.bind("<Button-3>", self.popup)
        bf = ttk.Frame(f)
        bf.pack(fill="x")
        ttk.Button(bf, text="Actualiser", command=self.refresh).pack(side="left")      # actions générales
        ttk.Button(bf, text="Ajouter…", command=self.add).pack(side="left", padx=4)
        ttk.Separator(bf, orient="vertical").pack(side="left", fill="y", padx=10, pady=2)
        self.row_btns = [ttk.Button(bf, text="Changer le droit…", command=self.change),   # ligne choisie
                         ttk.Button(bf, text="Retirer", command=self.remove)]
        self.row_btns[0].pack(side="left")
        self.row_btns[1].pack(side="left", padx=4)
        self.btn_info = ttk.Button(bf, text="Info", command=self.node_info)
        self.btn_info.pack(side="left")
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="right")
        self.row_btns.append(self.btn_info)
        self.t.bind("<<TreeviewSelect>>", lambda e: self.sel_changed())
        self.sel_changed()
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
        nb = self.app.worker.nb
        hits = sorted((n for k, n in list(nb.nodes.items()) if (n.get("cle") or k).lower().startswith(prefix)), key=nb.rang)
        return " / ".join(list(dict.fromkeys(n.get("nom") or "?" for n in hits))[:3]) if hits else "(inconnu)"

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
        self.info.configure(text=f"{len(res)} clé(s) — double-clic pour changer le droit, clic droit : menu.", foreground="#1a7f37")
        self.sel_changed()

    def sel_changed(self):
        st = "normal" if self.t.selection() else "disabled"
        for b in self.row_btns:
            b.configure(state=st)

    def popup(self, e):
        """Clic droit sur une ligne : fiche du compagnon, changer son droit."""
        iid = self.t.identify_row(e.y)
        if not iid:
            return
        self.t.selection_set(iid)
        mnu = tk.Menu(self.win, tearoff=0)
        mnu.add_command(label="Infos…", command=self.node_info)
        mnu.add_command(label="Changer le droit…", command=self.change)
        mnu.tk_popup(e.x_root, e.y_root)

    def node_info(self):
        """Fiche du compagnon de la ligne choisie (si TiltoCore le connaît)."""
        e = self.selected()
        if not e:
            return
        k = self.full_key(e["key"])
        if len(k) == 64:
            NodeInfoWindow(self.app, k, refresh=True)
        else:
            messagebox.showinfo("TiltoCore", f"La clé {e['key']}… ne correspond à aucun nœud connu de TiltoCore "
                                "(ni annonce, ni contact) : pas de fiche à ouvrir.", parent=self.win)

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


class ArretWindow:
    """« Désactiver le module… » : pause du relais (réversible à distance), redémarrage, arrêt total (extinction)."""
    ATTENTE = 25                           # secondes laissées au module pour redémarrer
    DELAI = 12                             # secondes d'attente d'une réponse après l'arrêt total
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
        self.adm, self.app, self.occupe = adm, adm.app, False
        w = self.win = tk.Toplevel(adm.win)
        w.title(f"TiltoCore — désactiver {adm.name}")
        w.geometry(taille(640, 620))
        f = ttk.Frame(corps_defilant(w), padding=10)
        f.pack(fill="both", expand=True)

        def bloc(titre, texte, couleur="#0b57d0"):
            lf = ttk.LabelFrame(f, labelwidget=ttk.Label(f, text=titre, font=(UI_FONT, 10, "bold"), foreground=couleur),
                                padding=8)
            lf.pack(fill="x", pady=(0, 10))
            ttk.Label(lf, text=texte, wraplength=ech(580), justify="left").pack(anchor="w")
            b = ttk.Frame(lf)
            b.pack(fill="x", pady=(8, 0))
            return b
        b = bloc("Mettre en pause", (
            "Le module ne relaie plus les messages des autres. Sa radio reste allumée : il écoute, répond à ta "
            "configuration et continue ses annonces. C'est ce qui permet de le réactiver à distance.\n"
            "La pause est enregistrée : elle reste après un redémarrage ou une coupure de courant, jusqu'à "
            "« Réactiver ».\n"
            "Attention : si tu joins d'autres répéteurs en passant par lui, ils ne répondront plus par ce chemin."))
        self.b_pause = ttk.Button(b, text="Mettre en pause", command=lambda: self.relais(False))
        self.b_pause.pack(side="left")
        self.b_actif = ttk.Button(b, text="Réactiver", command=lambda: self.relais(True))
        self.b_actif.pack(side="left", padx=6)
        self.etat = ttk.Label(b, text="État : lecture…", foreground="#555")
        self.etat.pack(side="left", padx=6)
        b = bloc("Redémarrer", (
            "Le module s'éteint et se rallume tout seul en moins d'une minute, avec les mêmes réglages. S'il était en "
            "pause, il y reste. Sur beaucoup de modules l'horloge est perdue : elle est vérifiée au retour."))
        self.b_reb = ttk.Button(b, text="Redémarrer", command=self.redemarrer)
        self.b_reb.pack(side="left")
        b = bloc("Arrêt total", (
            "Pour le stockage ou le transport. Le module s'éteint, radio comprise.\n"
            "IMPOSSIBLE de le rallumer à distance : il faut aller sur place et appuyer sur reset, ou couper puis "
            "remettre l'alimentation (batterie comprise). Certains modules se réveillent aussi avec leur bouton ou en "
            "branchant l'USB. En général, le retour du soleil sur un panneau ne le rallume pas.\n"
            "Ancien firmware : la commande peut ne pas exister, TiltoCore te le dira."), "#c00000")
        self.acces = tk.BooleanVar(master=w, value=False)
        ttk.Checkbutton(b, text="Je peux aller sur place pour le rallumer", variable=self.acces,
                        command=self.boutons).pack(side="left")
        self.b_off = ttk.Button(b, text="Éteindre le module…", command=self.eteindre)
        self.b_off.pack(side="left", padx=10)
        self.info = ttk.Label(f, text="", wraplength=ech(600), justify="left")
        self.info.pack(anchor="w", fill="x")
        ttk.Button(f, text="Fermer", command=w.destroy).pack(anchor="e", pady=(6, 0))
        w.bind("<Escape>", lambda e: w.destroy())
        self.boutons()
        self.lancer(self._lire, "")

    # ---------------------------------------------------------------- outils
    def boutons(self):
        try:
            st = "disabled" if self.occupe else "normal"
            for b in (self.b_pause, self.b_actif, self.b_reb):
                b.configure(state=st)
            self.b_off.configure(state=st if self.acces.get() else "disabled")
        except tk.TclError:                          # fenêtre fermée
            pass

    def dire(self, txt, couleur="#555", terminal=True):
        """Résultat dans cette fenêtre et dans le terminal (appelable depuis le fil du compagnon)."""
        def fait():
            if terminal:
                self.adm.write(txt + "\n\n", "err" if couleur == "#c00000" else "info")
            try:
                self.info.configure(text=txt, foreground=couleur)
            except tk.TclError:
                pass
        if terminal:
            log.info("Administration %s : %s", self.adm.name, txt)
        self.adm.ui(fait)

    def montrer(self, actif):
        def fait():
            try:
                self.etat.configure(text="État : inconnu" if actif is None else "État : il relaie" if actif else "État : EN PAUSE",
                                    foreground="#555" if actif is None else "#1a7f37" if actif else "#a15c00")
            except tk.TclError:
                pass
        self.adm.ui(fait)

    def lancer(self, travail, cmd):
        """Une action à la fois ; les boutons sont grisés pendant ce temps."""
        a = self.adm
        if self.occupe:
            return False
        if not self.app.connected or not a.admin:
            self.dire("Compagnon non connecté, ou pas connecté au module en administrateur.", "#c00000", terminal=bool(cmd))
            return False
        if getattr(a, "_extrait", False) or getattr(a, "seq_nb", 0) > 0:
            self.dire("Une extraction ou un envoi est en cours : attends la fin, ou « Stop ».", "#c00000", terminal=bool(cmd))
            return False
        self.occupe = True
        a.seq_nb = getattr(a, "seq_nb", 0) + 1
        self.boutons()
        if cmd:
            a.write(f"> {cmd}\n", "cmd")

        def fini():
            a.seq_nb -= 1
            self.occupe = False
            self.boutons()

        async def seq():
            try:
                await travail()
            except Exception as e:
                log.exception("Arrêt du module")
                self.dire(f"Erreur : {e}", "#c00000")
            finally:
                a.ui(fini)
        self.app.worker.submit(seq())
        return True

    async def _repeat(self):
        """Vrai : relaie ; faux : en pause ; None : pas de réponse claire."""
        m = re.search(r"\b(on|off)\b", await self.adm.cmd_sure("get repeat"), re.I)
        return None if m is None else m.group(1).lower() == "on"

    async def _lire(self):
        self.montrer(await self._repeat())

    # ---------------------------------------------------------------- actions
    def relais(self, actif):
        if not actif and not messagebox.askyesno(
                "TiltoCore", f"Mettre {self.adm.name} en pause ?\n\nIl ne relaiera plus rien jusqu'à « Réactiver ».",
                parent=self.win):
            return
        cmd = f"set repeat {'on' if actif else 'off'}"

        async def travail():
            self.dire("Envoi…", terminal=False)
            res = await self.adm.cmd_sure(cmd)
            vu = await self._repeat()                # relu : la réponse a pu se perdre
            self.montrer(vu)
            if vu is actif:
                self.dire("Le module relaie à nouveau." if actif else
                          "Module en pause : il ne relaie plus. « Réactiver » le remet en service.", "#1a7f37")
            elif vu is None:
                self.dire(f"Pas de confirmation du module ({res}). Vérifie plus tard en rouvrant cette fenêtre.", "#c00000")
            else:
                self.dire(f"Le module n'a pas changé d'état ({res}).", "#c00000")
        self.lancer(travail, cmd)

    async def _envoi(self, cmd):
        a = self.adm
        if await self.app.worker.admin_envoi(a.key, cmd, a.name, a.typ):
            return True
        self.dire("Le compagnon n'a pas pu envoyer la commande.", "#c00000")
        return False

    def redemarrer(self):
        if not messagebox.askyesno("TiltoCore", f"Redémarrer {self.adm.name} ?", parent=self.win):
            return

        async def travail():
            if not await self._envoi("reboot"):
                return
            self.dire(f"Commande envoyée, le module redémarre. Vérification dans {self.ATTENTE} s…", terminal=False)
            await asyncio.sleep(self.ATTENTE)
            res = await self.adm.cmd_sure("clock")
            if res.startswith("Erreur"):
                self.dire("Pas encore de réponse du module. Attends une minute, puis « Lire l'heure » dans sa "
                          "configuration, ou reconnecte-toi.", "#c00000")
                return
            self.dire(f"Le module répond. Son heure : {res}", "#1a7f37")
            self.adm.ui(lambda: self.adm.learn("clock", res))      # remise à l'heure si elle retarde
        self.lancer(travail, "reboot")

    def eteindre(self):
        a = self.adm
        if not self.acces.get() or not messagebox.askyesno(
                "TiltoCore — arrêt total", f"Éteindre complètement {a.name} ?\n\nIl ne relaiera plus et ne répondra plus. "
                "Pour le rallumer, il faudra aller sur place : reset, ou couper et remettre l'alimentation.",
                parent=self.win, icon="warning", default="no"):
            return

        async def demande(cmd, etiq):
            return await self.app.worker.admin_cmd(a.key, cmd, a.name, a.typ, delai=self.DELAI, etiq=etiq)

        async def travail():
            self.dire("Commande envoyée, vérification que le module est bien éteint…", terminal=False)
            res = await demande("poweroff", "98")
            if "pas pu envoyer" in res or "non connecté" in res:
                self.dire(res, "#c00000")
                return
            if not res.startswith("Erreur"):         # éteint, il ne répond pas : une réponse est donc un refus
                self.dire(f"Le module n'est PAS éteint, il a répondu : {res}\nSon firmware ne connaît sans doute pas cette "
                          "commande : mets-le à jour, ou utilise la pause.", "#c00000")
                return
            for _ in range(2):
                if not (await demande("ver", "99")).startswith("Erreur"):
                    self.dire("Le module répond encore, il n'est PAS éteint : la commande s'est sans doute perdue. "
                              "Réessaie.", "#c00000")
                    return
            if not self.app.connected:
                self.dire("Compagnon déconnecté pendant la vérification : impossible de dire si le module est éteint.", "#c00000")
                return
            self.dire("Le module ne répond plus : il est très probablement éteint. Pour le rallumer : reset, ou couper et "
                      "remettre son alimentation.", "#1a7f37")
            self.montrer(None)
        self.lancer(travail, "poweroff")


class RepeaterAdminWindow:
    """Configuration à distance d'un répéteur : connexion admin, terminal CLI, raccourcis."""
    PASSWORDS = {}                 # mots de passe gardés en mémoire seulement (jamais écrits sur disque)

    def __init__(self, app, key, name, typ=2):
        self.app, self.key, self.name, self.typ = app, key, name, typ
        self.history, self.hpos = [], 0
        self.logged = False
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — configuration de {name}")
        w.geometry(taille(960, 720))
        w.protocol("WM_DELETE_WINDOW", self.close)
        corps = corps_defilant(w)
        top = ttk.Frame(corps, padding=8)
        top.pack(fill="x")
        self.title_lbl = ttk.Label(top, text=f"{name}   ({key[:8]})", font=(UI_FONT, 10, "bold underline"),
                                   foreground="#0b57d0", cursor="hand2")
        self.title_lbl.pack(side="left")
        self.title_lbl.bind("<Button-1>", lambda e: NodeInfoWindow(self.app, self.key, refresh=True))
        Tooltip(self.title_lbl, "Fiche du répéteur (remise à jour avec les dernières infos lues)")
        lf = ttk.LabelFrame(corps, text="Connexion", padding=6)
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

        qf = ttk.LabelFrame(corps, text="Actions", padding=6)
        qf.pack(fill="x", padx=8, pady=(6, 0))
        lignes = [                             # une liste par ligne de boutons (5 au maximum)
            [("Firmware…", None, "fw"),
             ("Envoyer toute la configuration…", None, "conf"),
             ("M'annoncer", "@annonces", None),
             ("Extraire la config", "@extraire", None)],
            [("Modèle de région…", None, None),
             ("Lire les régions", "@regions", None),
             ("Voisins…", None, "nb"),
             ("Synchroniser l'heure (PC)", "@heure_pc", None),
             ("Lire l'heure", "clock", None)],
            [("Hash 2 octets", "set path.hash.mode 1",
              "Forcer le hash des chemins sur 2 octets (path.hash.mode 1) ?\n\n"
              "Il doit correspondre à celui utilisé par le réseau. Firmware 1.14 ou plus récent."),
             ("Lire le hash", "get path.hash.mode", None),
             ("Version", "ver", None),
             ("Redémarrer", "reboot", "Redémarrer le répéteur ?"),
             ("Désactiver le module…", "@arret", None)]]
        acts = [(li, co, *a) for li, lg in enumerate(lignes) for co, a in enumerate(lg)]
        self.need_admin, self.need_login = [], []      # boutons grisés tant que pas connecté (admin / invité)
        for li, co, lbl, cmd, conf in acts:
            if cmd is None and conf == "fw":
                b = ttk.Button(qf, text=lbl, command=lambda: FirmwareWindow.open(
                    self.app, {}, role="room_server" if self.typ == 3 else "repeater",
                    repeater={"key": self.key, "name": self.name, "typ": self.typ}))
            elif cmd is None and conf == "nb":
                b = ttk.Button(qf, text=lbl, command=lambda: RepeaterNeighboursWindow(
                    self.app, self.key, self.name, self.typ))
            elif cmd is None:
                b = ttk.Button(qf, text=lbl, command=self.config_model if conf == "conf" else self.region_model)
            else:
                b = ttk.Button(qf, text=lbl, command=lambda c=cmd, q=conf: self.run(c, q))
            b.grid(row=li, column=co, padx=2, pady=2, sticky="we")
            if cmd == "@arret":
                Tooltip(b, "Pause du relais, redémarrage ou arrêt total, avec les explications.")
            if cmd == "@annonces":
                Tooltip(b, "C'est ce répéteur qui s'annonce (pas ton compagnon) : 0 saut, puis flood 3 s après.")
            if conf == "nb":
                self.need_login.append(b)              # demande binaire : invité suffit
            elif conf != "fw":
                self.need_admin.append(b)              # commandes CLI : administrateur
        for c in range(5):
            qf.columnconfigure(c, weight=1)
        row0 = len(lignes)                     # lignes sous les boutons (leur nombre peut changer)
        lp = ttk.Frame(qf)
        lp.grid(row=row0, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(lp, text="Détection de boucle :").pack(side="left")
        self.loop = tk.StringVar(value=self.app.cfg.get("loop_detect") or "moderate")
        self.loop_menu = tk.OptionMenu(lp, self.loop, "off", "minimal", "moderate", "strict",
                                       command=lambda v: self.mark(self.loop_menu, True))
        self.loop_menu.configure(width=9, relief="solid", bd=1, highlightthickness=0, anchor="w")
        self.loop_menu.pack(side="left", padx=4)
        for t, c, px in (("Appliquer", self.set_loop, 0), ("Lire", lambda: self.run("get loop.detect"), 4)):
            b = ttk.Button(lp, text=t, command=c)
            b.pack(side="left", padx=px)
            self.need_admin.append(b)
        ttk.Label(lp, foreground="#888", text="(firmware 1.14+ ; jette les floods où son ID "
                                              "revient trop dans le chemin)").pack(side="left", padx=4)
        gp = ttk.Frame(qf)
        gp.grid(row=row0 + 1, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(gp, text="Position GPS :").pack(side="left")
        self.gps = tk.Entry(gp, width=28, relief="solid", bd=1)
        self.gps.pack(side="left", padx=4)
        self.gps.bind("<Return>", lambda e: self.set_position())
        for t, c, px in (("Forcer la position", self.set_position, 0), ("Lire", self.get_position, 4)):
            b = ttk.Button(gp, text=t, command=c)
            b.pack(side="left", padx=px)
            self.need_admin.append(b)
        ttk.Label(gp, foreground="#888", text="(lat, lon — vide = position du PC)").pack(side="left", padx=4)
        npf = ttk.Frame(qf)
        npf.grid(row=row0 + 2, column=0, columnspan=5, sticky="w", pady=(4, 0))
        ttk.Label(npf, text="Nom :").pack(side="left")
        self.new_name = tk.Entry(npf, width=34, relief="solid", bd=1)
        self.new_name.pack(side="left", padx=4)
        self.new_name.insert(0, self.name)
        self.new_name.bind("<Return>", lambda e: self.rename())
        self.new_name.bind("<KeyRelease>", lambda e: self.show_lieu())
        b = ttk.Button(npf, text="Générer…", command=self.generer_nom)
        b.pack(side="left", padx=(0, 4))
        self.need_admin.append(b)
        Tooltip(b, "Propose un nom selon la règle du réseau (tchiniss.net) et le met dans le champ.")
        self.btn_rename = ttk.Button(npf, text="Renommer", command=self.rename)
        self.btn_rename.pack(side="left")
        b = ttk.Button(npf, text="Lire", command=lambda: self.run("get name"))
        b.pack(side="left", padx=4)
        self.need_admin.append(b)
        self.lieu_lbl = ttk.Label(npf, foreground="#888")
        self.lieu_lbl.pack(side="left", padx=4)
        self.pending_advert = False
        self.show_lieu()

        of = ttk.LabelFrame(corps, text="Propriétaire (owner info)", padding=6)
        of.pack(fill="x", padx=8, pady=(6, 0))
        ttk.Label(of, text="Texte :").pack(side="left")
        self.owner = tk.Entry(of, width=50, relief="solid", bd=1)
        self.owner.pack(side="left", padx=4, fill="x", expand=True)
        # vide tant que le répéteur n'a pas été lu (pas de valeur inventée)
        self.owner.bind("<Return>", lambda e: self.set_owner())
        b = ttk.Button(of, text="Enregistrer sur le répéteur", command=self.set_owner)
        b.pack(side="left", padx=4)
        self.need_admin.append(b)
        ttk.Button(of, text="Lire", command=self.read_owner).pack(side="left")   # marche aussi sans connexion
        ttk.Label(of, text="| = retour à la ligne", foreground="#888").pack(side="left", padx=6)

        tf = ttk.LabelFrame(corps, text="Terminal (commandes CLI du répéteur)", padding=6)
        tf.pack(fill="both", expand=True, padx=8, pady=6)
        self.avf = ttk.Frame(tf)                 # avancement de « Extraire la config », caché sinon
        self.avb = ttk.Progressbar(self.avf, mode="determinate", length=260)
        self.avb.pack(side="left", fill="x", expand=True)
        self.avl = ttk.Label(self.avf, width=38, anchor="w")
        self.avl.pack(side="left", padx=(8, 0))
        w.esc_busy = lambda: getattr(self, "seq_nb", 0) > 0 or getattr(self, "_extrait", False)     # Échap ignoré pendant ce temps
        self.btn_stop = ttk.Button(self.avf, text="Stop", width=7, command=self.stop_extraction)
        self.btn_stop.pack(side="right", padx=(6, 0), before=self.avb)
        Tooltip(self.btn_stop, "Arrête la lecture ou l'envoi en cours. Extraction : ce qui est lu est gardé, « Extraire la config » "
                               "reprendra par ce qui manque.")
        fr = ttk.Frame(tf)
        fr.pack(fill="both", expand=True)
        self.out = tk.Text(fr, bg="#0d1117", fg="#d0d7de", insertbackground="white", font=(MONO_FONT, 10),
                           wrap="word", state="disabled", height=6)
        sb = ttk.Scrollbar(fr, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.out.pack(side="left", fill="both", expand=True)
        self.out.tag_configure("cmd", foreground="#7ee787")
        self.out.tag_configure("err", foreground="#ff7b72")
        self.out.tag_configure("info", foreground="#8b949e")
        self.out.tag_configure("tip", foreground="#ffd54f")
        self.out.tag_configure("lien", foreground="#79c0ff", underline=True)
        self.out.tag_bind("lien", "<ButtonRelease-1>", lambda e: self.voir_extraits())
        self.out.tag_bind("lien", "<Enter>", lambda e: self.out.configure(cursor="hand2"))
        self.out.tag_bind("lien", "<Leave>", lambda e: self.out.configure(cursor=""))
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

    def region_attendue(self):
        return str(self.app.cfg.get("region_attendue", "be") or "be").lstrip("#").lower()

    def default_model(self):
        """Modèle conseillé : le premier modèle commun fait pour la région attendue (region default <région>),
        sinon le premier modèle commun avec {region}."""
        com = modeles_communs()
        reg = self.region_attendue()
        name = next((n for n in com if not any("{region}" in c for c in com[n])
                     and f"region default {reg}" in com[n]), None) or \
            next((n for n in com if any("{region}" in c for c in com[n])), None) or next(iter(com))
        return modele_cmds(com[name], reg)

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

    def avance(self, fait, total=1, texte=""):
        """Barre d'avancement sous le terminal (nombre de commandes faites) ; fait = None : l'enlève."""
        try:
            if fait is None:
                self.avf.pack_forget()
                return
            if not self.avf.winfo_manager():
                self.avf.pack(fill="x", pady=(4, 0), before=self.out.master)
            self.avb.configure(maximum=max(1, total), value=fait)
            self.avl.configure(text=f"{fait}/{total}  {texte}" if texte else f"{fait}/{total}")
        except (tk.TclError, AttributeError):    # fenêtre fermée entre-temps
            pass

    def stop_extraction(self):
        fut = getattr(self, "_extr_fut", None)
        if fut is not None and not fut.done():
            self.btn_stop.configure(state="disabled")
            fut.cancel()

    def not_connected(self):
        """Module non connecté : message en rouge dans le terminal (pas de boîte bloquante)."""
        self.write("Compagnon non connecté : « Liaison compagnon… » (fenêtre principale) pour le connecter.\n", "err")
        self.app.warn("Compagnon non connecté : « Liaison compagnon… » pour le connecter.")

    def login(self):
        if not self.app.connected:
            self.not_connected()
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
        if self.admin:                         # lecture discrète des régions relayées (listes « Région »)
            w = self.app.worker

            async def quiet():
                ecart = w.ecart_heure.pop(self.key, None)
                if not self.__dict__.pop("heure_vue", False):
                    await self.heure_auto(ecart)
                for c in REGION_READ + ("get owner.info",):
                    self.ui(lambda c=c, res=await self.cmd_sure(c, discret=True): self.learn(c, res, quiet=True))
            w.submit(quiet())

    async def cmd_sure(self, c, discret=False, dire=None):
        """Commande redemandée si sa réponse se perd (seulement celles qu'on peut répéter sans risque). discret : travail
        automatique, qui laisse toujours passer d'abord ce que l'utilisateur a demandé. « time » : heure du PC à l'envoi."""
        sur = c == "time" or re.match(r"(get|set|ver|board|clock)\b|region( (put|allowf|denyf|home|default|save|list|get)\b.*)?$", c)
        self._etiq = (getattr(self, "_etiq", 0) + 1) % 100
        etiq, res = f"{self._etiq:02d}", "Erreur : pas de réponse"
        for essai, delai in enumerate(EXTRAIT_ESSAIS if sur else (45,), 1):
            while discret and (getattr(self, "seq_nb", 0) > 0 or getattr(self, "_extrait", False)):
                await asyncio.sleep(1)
            if dire:
                dire(essai)
            try:
                res = await self.app.worker.admin_cmd(self.key, f"time {int(time.time())}" if c == "time" else c, self.name,
                                                      self.typ, delai=delai, etiq=etiq if sur else "")
            except Exception as e:
                res = f"Erreur : {str(e) or 'pas de réponse'}"
            if not res.startswith("Erreur :") or not self.app.connected:
                break
        return res

    async def heure_auto(self, ecart=None):
        """Connexion admin ou « Lire l'heure » : si l'horloge du répéteur retarde, la régler sur celle du PC (si c'est
        autorisé dans les réglages). `ecart` en secondes (négatif = retard) ; None : à demander au répéteur."""
        w = self.app.worker

        def dire(txt, tag="info"):
            log.info("Administration %s : %s", self.name, txt)
            self.ui(lambda: self.write(txt + "\n\n", tag))

        async def cmd(c):
            return await self.cmd_sure(c, discret=True)
        if ecart is None:                            # ancien firmware : l'heure n'est pas donnée à la connexion
            ecart = lire_horloge(await cmd("clock"))
            if ecart is None:
                return
        if abs(ecart) <= 60:
            dire("Horloge du répéteur à l'heure.")
            return
        d = duree_texte(ecart)
        if ecart > 0:
            dire(f"Horloge du répéteur en AVANCE de {d} : MeshCore refuse de la reculer sans redémarrage.", "err")
            if self.app.cfg.get("heure_auto", True):
                self.ui(lambda: self.proposer_remise(ecart))
            return
        if not self.app.cfg.get("heure_auto", True):
            dire(f"Horloge du répéteur en retard de {d}. Mise à l'heure automatique décochée (Réglages > MeshCore) : "
                 "bouton « Synchroniser l'heure (PC) » pour la corriger.")
            return
        res = await cmd("time")
        if "clock set" in res.lower():
            dire(f"Horloge du répéteur en retard de {d} : mise à l'heure du PC, faite.")
        else:
            dire(f"Horloge du répéteur en retard de {d} : mise à l'heure pas faite ({res}).", "err")

    def proposer_remise(self, ecart):
        """Horloge en avance : proposer de redémarrer le répéteur (horloge à zéro) puis de le remettre à l'heure."""
        if getattr(self, "remise", False) or not self.win.winfo_exists():
            return
        self.remise = True
        now = datetime.datetime.now()
        if not messagebox.askyesno(
                "TiltoCore — horloge en avance",
                f"L'horloge de {self.name} est en avance de {duree_texte(ecart)} ({ecart} s).\n\n"
                f"Heure du répéteur : {now + datetime.timedelta(seconds=ecart):%d/%m/%Y %H:%M:%S}\n"
                f"Heure du PC : {now:%d/%m/%Y %H:%M:%S}\n\n"
                "MeshCore ne recule jamais une horloge : il faut redémarrer le répéteur en la remettant à zéro, puis "
                "la régler à son retour. Il ne relaie rien pendant ce temps (environ une minute).\n\n"
                "Redémarrer et synchroniser maintenant ?", parent=self.win):
            self.remise = False
            self.write("Redémarrage refusé : l'horloge reste en avance.\n\n", "info")
            return
        self.logged = self.admin = False
        self.admin_ui()
        self.state.configure(text="redémarrage du répéteur…", foreground="#a15c00")
        self.btn_login.configure(state="disabled")
        self.app.worker.submit(self.remettre_heure(self.PASSWORDS.get(self.key, "")))

    async def remettre_heure(self, pwd):
        """« clkreboot », attente du retour, reconnexion, puis heure du PC (va au bout même si la fenêtre est fermée)."""
        w = self.app.worker

        def dire(txt, tag="info"):
            log.info("Administration %s : %s", self.name, txt)
            self.ui(lambda: self.write(txt + "\n", tag))
        ok, txt = False, "Pas de réponse du répéteur après le redémarrage."
        try:
            dire("> clkreboot (horloge à zéro et redémarrage)", "cmd")
            if not await w.admin_envoi(self.key, "clkreboot", self.name, self.typ):
                raise RuntimeError("le compagnon n'a pas pu envoyer la commande")
            dire("Attente du retour du répéteur (20 s), puis reconnexion…")
            n = w.nb.nodes.get(self.key, {})
            for essai in range(4):
                await asyncio.sleep(20 if essai == 0 else 10)
                w.ecart_heure.pop(self.key, None)
                ok, txt = await w.admin_login(self.key, self.name, pwd, self.typ, n.get("lat"), n.get("lon"))
                if ok or "refusée" in txt:
                    break
                dire(f"Essai {essai + 1}/4 : {txt}")
            if not ok:
                dire("Répéteur pas encore revenu : son horloge est peut-être à zéro. Reconnecte-toi plus tard, elle sera "
                     "mise à l'heure.", "err")
            else:
                ecart = w.ecart_heure.pop(self.key, None)
                if ecart is not None and ecart > 60:
                    dire(f"L'horloge est toujours en avance de {duree_texte(ecart)} : le répéteur n'a sans doute pas "
                         "reçu la commande. Réessaie avec « Lire l'heure ».", "err")
                else:
                    res = await w.admin_cmd(self.key, f"time {int(time.time())}", self.name, self.typ)
                    fait = "clock set" in res.lower()
                    dire("Horloge du répéteur remise à l'heure du PC." if fait else
                         f"Mise à l'heure pas faite ({res}) : bouton « Synchroniser l'heure (PC) ».",
                         "info" if fait else "err")
        except Exception as e:
            log.exception("Remise à l'heure de %s", self.name)
            dire(f"Échec de la remise à l'heure : {str(e) or 'pas de réponse'}", "err")
        self.heure_vue = ok                       # déjà traitée : pas de nouvelle vérification à cette connexion

        def fini():
            self.remise = False
            self.logged_in(ok, txt, pwd)
        self.ui(fini)

    def run(self, cmd, confirm=None):
        if cmd == "@extraire":                 # toute la configuration, gardée sur le PC
            self.extraire()
            return
        if cmd == "@arret":                    # pause, redémarrage, arrêt total
            ArretWindow.open(self)
            return
        if cmd == "@annonces":                 # annonce 0 saut, 3 s, puis annonce flood
            self.adverts()
            return
        if cmd == "@regions":                  # régions + limite des messages sans région
            self.read_regions()
            return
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
            self.not_connected()
            return
        if not self.radio_permise([line]):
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
        self.write(f"> position du PC (localisation {'Windows' if IS_WIN else 'macOS' if IS_MAC else 'GeoClue'})…\n", "cmd")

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

    def learn(self, cmd, res, quiet=False):
        """Réponse d'un get/set name, lat, lon : met à jour le nœud dans TiltoCore (voisins.json)."""
        if not res or res.startswith("Erreur"):
            return
        low = " ".join(cmd.strip().lower().split())
        if low == "clock":                            # « Lire l'heure » : corrigée tout de suite si elle retarde
            ecart = lire_horloge(res)
            if ecart is not None and self.admin:
                self.app.worker.submit(self.heure_auto(ecart))
            return
        if low in ("get flood.max.unscoped", ) or low.startswith("set flood.max.unscoped "):
            v = res.strip().lstrip(">").strip() if low.startswith("get") else (
                low.split()[-1] if res.strip().upper().startswith("OK") else "")
            if v.isdigit():
                allr = self.app.cfg.setdefault("regions_repeteurs", {})
                ent = allr.setdefault(self.key, {"nom": self.name})
                ent["max_sans_region"] = int(v)
                save_config(self.app.cfg)
                if not quiet:
                    self.write(f"  → messages sans région : {max_unscoped_text(v)}\n", "info")
            return
        if low in ("region default", "region home"):
            v = parse_scope_reply(res, "default scope is" if low.endswith("default") else "home is")
            if v is not None:
                allr = self.app.cfg.setdefault("regions_repeteurs", {})
                ent = allr.setdefault(self.key, {"nom": self.name})
                ent["defaut" if low.endswith("default") else "maison"] = v
                save_config(self.app.cfg)
            return
        if cmd.strip().lower() == "region":                  # régions relayées par ce répéteur
            regs = parse_regions(res)
            if regs:
                allr = self.app.cfg.setdefault("regions_repeteurs", {})
                old = (allr.get(self.key) or {}).get("regions")
                ent = allr.setdefault(self.key, {})
                ent.update({"nom": self.name, "regions": regs,
                            "date": datetime.datetime.now().strftime(DT_FMT), "source": "admin"})
                home = parse_home(res)
                if home:
                    ent["maison"] = home
                save_config(self.app.cfg)
                add_region_names(regs)
                if old != regs:
                    log.info("Répéteur %s : régions relayées %s", self.name, ", ".join(regs))
                try:
                    self.app.region_refresh()
                except Exception:
                    pass
            return
        parts = cmd.strip().split(None, 2)
        if len(parts) < 2 or parts[0].lower() not in ("get", "set"):
            return
        what = parts[1].lower()
        if parts[0].lower() == "get" and what in ("owner.info", "loop.detect", "lat", "lon"):
            v = res.strip()
            if v.startswith(">"):
                v = v[1:].strip()
            if what == "owner.info" and (not v or v.upper() == "OK" or v == "(réponse vide)"):   # vide
                try:
                    self.app.worker.store_owner(self.key, "")
                    self.owner.delete(0, "end")
                    self.mark(self.owner, True)
                    self.owner_tip()
                except tk.TclError:
                    pass
                return
            if v and not v.upper().startswith(("ERR", "UNKNOWN")) and v.upper() != "OK":
                try:
                    if what == "owner.info":          # retours à la ligne -> | (format de set owner.info)
                        self.app.worker.store_owner(self.key, "\n".join(x.strip() for x in v.splitlines()
                                                                           if x.strip()))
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
            for b in getattr(self, "need_admin", []):
                b.configure(state="normal" if self.admin else "disabled")
            for b in getattr(self, "need_login", []):
                b.configure(state="normal" if self.logged else "disabled")
        except (tk.TclError, AttributeError):
            pass
        try:
            st = "normal" if self.admin else "disabled"
            self.btn_rename.configure(state=st)
            self.new_name.configure(state="normal" if self.admin else "readonly")
        except (tk.TclError, AttributeError):
            pass

    def generer_nom(self):
        def mettre(nom):
            try:
                self.new_name.delete(0, "end")
                self.new_name.insert(0, nom)
                self.show_lieu()
            except tk.TclError:                  # fenêtre fermée entre-temps
                pass
        nd = self.app.worker.nb.snapshot()[0].get(self.key) or {}
        pos = (nd["lat"], nd["lon"]) if nd.get("lat") and nd.get("lon") else ma_pos(self.app)
        NomWindow(self.app, self.win, "repeteur", self.new_name.get().strip(), mettre, pos)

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

    def read_owner(self):
        """Lire l'info propriétaire : en admin par « get owner.info » ; sinon demande connectée (invité) ou
        anonyme (voisin direct, sans connexion). Mémorisée dans la fiche du répéteur."""
        if not self.app.connected:
            self.not_connected()
            return
        if self.admin:
            self.run("get owner.info")
            return
        self.write("> lecture de l'info propriétaire " + ("(connecté en invité)" if self.logged else
                                                           "(sans connexion : demande anonyme, voisin direct)")
                   + "\n", "cmd")
        fut = self.app.worker.submit(self.app.worker.read_owner(self.key, self.name, self.typ, self.logged))

        def done(f):
            try:
                ow = f.result()
            except Exception as e:
                ow = e
            self.ui(lambda: self.show_owner(ow))
        fut.add_done_callback(done)

    def show_owner(self, ow):
        if isinstance(ow, Exception) or ow is None:
            self.write(("Pas de réponse" if ow is None else f"Erreur : {ow}") + (
                " — sans connexion, seul un voisin direct répond (et pas trop souvent)." if not self.logged else "")
                + "\n\n", "err")
            return
        self.write((ow or "(vide)") + "\n\n")
        try:
            self.owner.delete(0, "end")
            self.owner.insert(0, "|".join(x.strip() for x in ow.splitlines() if x.strip()))
            self.mark(self.owner, True)
        except tk.TclError:
            pass
        if not ow.strip():
            self.owner_tip()

    def owner_tip(self):
        """Propriétaire vide : conseil dans le terminal."""
        self.write("ℹ Le propriétaire (owner info) de ce répéteur est vide. C'est mieux d'y mettre de quoi être "
                   "contacté : par exemple le site du groupe (ex. tchiniss.net) et ton pseudo. Tape le texte "
                   "dans « Texte » puis « Enregistrer sur le répéteur » (| = retour à la ligne ; connexion admin "
                   "nécessaire).\n\n", "tip")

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
        """Modèles de région : communs (GitHub, remplacés par leur nouvelle version) et perso (jamais touchés)."""
        def apply(label, key, cmds):
            if not cmds:                       # « Aucun »
                self.write("Modèle de région « Aucun » : rien n'a été envoyé, les régions du répéteur restent.\n\n",
                           "info")
                return
            if key.startswith("a:"):           # commandes tapées sous « Aucun », pas enregistrées
                self.run_sequence(cmds)
                return
            self.app.cfg["modele_region_choisi"] = key
            self.app.cfg["modele_region"] = cmds
            save_config(self.app.cfg)
            self.run_sequence(cmds)
        region_model_dialog(self.app, self.win, ("modele_region", self.key), self.region_attendue(),
                            self.app.cfg.get("modele_region_choisi"), self.default_model(), apply,
                            "Appliquer au répéteur")

    def config_model(self):
        """Modèle de configuration (la même boîte que « Installer un module »), puis son modèle de région."""
        if fw_zeph((self.app.worker.nb.nodes.get(self.key) or {}).get("firmware")):
            messagebox.showinfo("TiltoCore", ZEPH_CONF, parent=self.win)
            return
        reg = self.region_attendue()
        regions = {n.replace("{region}", reg): modele_cmds(c, reg) for n, c in modeles_communs().items()}
        regions.update({f"{n} (perso)": modele_cmds(c, reg) for n, c in modeles_perso(self.app).items()})

        def apply(label, cmds, region):
            rcmds = regions.get(region) or []
            todo = cmds + rcmds
            if not todo:
                return
            if not self.app.connected:
                self.not_connected()
                return
            radio = next((c for c in cmds if re.match(r"set\s+radio\s", c)), None)
            msg = (f"Appliquer « {label} » à {self.name} ?\n\n" + "\n".join(cmds[:22])
                   + (f"\n… et {len(cmds) - 22} autres" if len(cmds) > 22 else "")
                   + (f"\n\n+ modèle de région « {region} » ({len(rcmds)} commandes)" if rcmds else "")
                   + "\n\nLes commandes passent par la radio, une à la fois : compte quelques minutes au plus.")
            warn = (self.radio_differs(radio) if radio else "") + alerte_radio(self.app, cmds, radio_compagnon(self.app, False))
            if not messagebox.askyesno("TiltoCore — modèle de configuration", msg + warn, parent=self.win,
                                       icon="warning" if warn else "question",
                                       default="no" if warn else "yes"):
                return
            if not label.startswith("Copie de "):     # une copie se choisit à chaque fois, jamais proposée d'office
                self.app.cfg["modele_config_choisi"] = label
                save_config(self.app.cfg)

            def end(bad):
                if bad:
                    self.write(f"{len(bad)} commande(s) sur {len(todo)} sans confirmation du répéteur : "
                               + " ; ".join(bad) + "\n", "err")
                else:
                    self.write(f"Les {len(todo)} commandes sont acceptées.\n", "info")
                if radio and radio not in bad:
                    self.write("Les réglages radio ne prennent effet qu'au redémarrage du répéteur (bouton "
                               "« Redémarrer »).\n", "info")
            self.run_sequence(todo, title=f"configuration « {label} »", on_end=end, verifie=False)
        # ce répéteur est joint par la radio du compagnon : il est donc dans la même bande que lui
        mc = self.app.worker.mc
        bande = bande_freq(((mc.self_info or {}) if mc else {}).get("radio_freq"))
        sel = conf_pour_bande(modeles_config(), "repeteur", bande, self.app.cfg.get("modele_config_choisi"))
        config_model_dialog(self.app, self.win, sel, "repeteur", sorted(regions),
                            apply, wkey=("modele_config", self.key), apply_label="Appliquer au répéteur")

    def radio_differs(self, cmd):
        """Avertissement si « set radio … » ne correspond pas à la radio de mon compagnon ("" sinon) : après son
        redémarrage, le répéteur ne serait plus joignable."""
        mc = self.app.worker.mc
        si = (mc.self_info or {}) if mc else {}
        try:
            want = [float(x) for x in re.split(r"[,\s]+", cmd.split(None, 2)[2].strip())[:4]]
            mine = [float(si[k]) for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")]
        except (KeyError, IndexError, TypeError, ValueError):
            return ("\n\nATTENTION : impossible de comparer les réglages radio du modèle à ceux de ton compagnon. "
                    "S'ils sont différents, le répéteur ne sera plus joignable après son redémarrage.")
        if len(want) == 4 and all(abs(a - b) < 0.001 for a, b in zip(want[:3], mine[:3])):
            return ""                          # le CR peut différer : chaque paquet annonce le sien
        return (f"\n\nATTENTION : ton compagnon est réglé sur {', '.join(f'{x:g}' for x in mine)}, pas comme le "
                "modèle. Après son redémarrage, le répéteur ne sera plus joignable depuis ce compagnon.")

    def read_regions(self):
        """Affiche l'arbre des régions du répéteur, avec flood.max.unscoped sur la ligne « * »."""
        if not self.app.connected:
            self.not_connected()
            return
        self.write("> region\n", "cmd")
        w = self.app.worker

        async def seq():
            res = {}
            for c in REGION_READ:
                res[c] = await w.admin_cmd(self.key, c, self.name, self.typ)
            self.ui(lambda: self.show_regions(res))
        w.submit(seq())

    def show_regions(self, res):
        for c, r in res.items():
            self.learn(c, r, quiet=True)
        mx, rg = res.get("get flood.max.unscoped", ""), res.get("region", "")
        dft = parse_scope_reply(res.get("region default", ""), "default scope is")
        home = parse_scope_reply(res.get("region home", ""), "home is")
        v = mx.strip().lstrip(">").strip()
        v = v if v.isdigit() else "?"
        if rg.startswith("Erreur"):
            self.write(rg + "\n\n", "err")
            return
        out, done = [], False
        for line in rg.strip("\n").splitlines():
            t = (line[2:] if line.startswith("> ") else line.lstrip(">")).rstrip()
            if not done and t.strip().startswith("*"):
                t += f" ( .unscoped = {v} )"
                done = True
            out.append(t)
        if not done:
            out.insert(0, f"( .unscoped = {v} )")
        out.append(f"region default {dft if dft else '<null>' if dft == '' else '?'}")
        out.append(f"region home {home or '?'}")
        self.write("\n".join(out) + "\n\n")

    def extraire(self):
        """Lit la configuration par la radio (d'abord ce qui manque) et la garde, élément par élément, dans modules_extraits.json."""
        if not self.app.connected:
            self.not_connected()
            return
        if getattr(self, "_extrait", False):
            return
        if getattr(self, "seq_nb", 0) > 0:
            self.write("Un envoi est en cours : attends la fin, ou « Stop ».\n\n", "err")
            return
        self._extrait = True
        self.write("> extraction de la configuration par la radio (quelques minutes ; reprend par ce qui n'a pas encore été lu)\n",
                   "cmd")
        w = self.app.worker
        self.btn_stop.configure(state="normal")
        self.avance(0, 1, "")

        def dire(fait, total, cmd, essai):
            self.ui(lambda: self.avance(fait, total, cmd + (f"  (essai {essai})" if essai > 1 else "")))

        debut = datetime.datetime.now().strftime(DT_FMT)

        def lus_ici():
            x = extraits_lire().get(self.key.lower()) or {}
            return [k for k, v in dates_de(x).items() if x.get("dates") and v[0] >= debut and v[1] == "radio"]

        async def seq():
            try:
                x, manque, arret = await extraire_radio(self.app, self.key, self.name, self.typ, dire)
                txt = ((f"Lecture INCOMPLÈTE : {arret}. « Extraire la config » reprendra par ce qui manque.\n" if arret else "")
                       + f"Enregistré dans « Modules extraits… » (menu Outils) : {len(x['reglages'])} réglages, "
                       f"{max(0, len(x['regions']) - 1)} région(s), {len(x['acces'])} droit(s) d'accès."
                       + (f" Pas encore lu : {', '.join(manque)}." if manque else "")
                       + "\nLa clé privée ne se lit qu'en USB."), "err" if arret else None
            except asyncio.CancelledError:       # bouton « Stop »
                log.info("Extraction de %s arrêtée", self.name)
                lus = lus_ici()
                txt = ("Extraction arrêtée. " + (
                    f"Gardé dans « Modules extraits… » : {len(lus)} élément(s) lu(s) cette fois. « Extraire la config » reprendra "
                    "par ce qui manque." if lus else "Rien n'a été lu.")), "info"
            except Exception as e:
                log.warning("Extraction de %s : %s", self.name, e)
                txt = f"Extraction interrompue : {e or 'pas de réponse'}." + (" Ce qui a été lu est gardé." if lus_ici() else " Rien n'a été enregistré."), "err"
            self._extrait = False
            self.ui(lambda: self.avance(None))

            def montrer():                       # « Modules extraits… » est un lien vers la fenêtre
                a, lien, b = txt[0].partition("Modules extraits…")
                self.write(a, txt[1])
                self.write(lien, "lien")
                self.write(b + "\n\n", txt[1])
            self.ui(montrer)
            self.ui(lambda: (self.app.__dict__.get("extraits_win") or None) and self.app.extraits_win.refresh())
        self._extr_fut = w.submit(seq())

    def voir_extraits(self):
        """Fenêtre « Modules extraits », sur la ligne de ce répéteur."""
        t = ExtraitsWindow.open(self.app).t
        k = self.key.lower()
        if t.exists(k):
            t.selection_set(k)
            t.see(k)

    def adverts(self):
        """Annonces du répéteur : 0 saut (voisins directs), puis 3 s après, flood (tout le réseau)."""
        if not self.app.connected:
            self.not_connected()
            return
        self.write("> annonces (0 saut, puis flood)\n", "cmd")
        w = self.app.worker

        async def seq():
            for i, c in enumerate(("advert.zerohop", "advert")):
                if i:
                    await asyncio.sleep(3)
                res = await w.admin_cmd(self.key, c, self.name, self.typ)
                self.ui(lambda c=c, res=res: self.write(f"  {c}  →  {res}\n",
                                                        "err" if res.startswith("Erreur") else None))
            self.ui(lambda: self.write("\n"))
        w.submit(seq())
        log.info("Annonces 0 saut puis flood demandées au répéteur %s", self.name)

    def radio_permise(self, cmds):
        """Demande confirmation si ces commandes mettent la radio hors des règles du pays. Vrai si on peut envoyer."""
        al = alerte_radio(self.app, cmds, radio_compagnon(self.app, False))
        return not al or messagebox.askyesno("TiltoCore", f"Envoyer quand même à {self.name} ?" + al, parent=self.win,
                                             icon="warning", default="no")

    def run_sequence(self, cmds, title="modèle de région", on_end=None, verifie=True):
        """Envoie plusieurs commandes l'une après l'autre (attend chaque réponse) ; à la fin, on_end(liste des
        commandes refusées ou sans réponse)."""
        if not self.app.connected:
            self.not_connected()
            return
        if getattr(self, "_extrait", False) or getattr(self, "seq_nb", 0) > 0:
            self.write("Une extraction ou un envoi est en cours : attends la fin, ou « Stop ».\n\n", "err")
            return
        if verifie and not self.radio_permise(cmds):
            return
        self.write(f"> {title} ({len(cmds)} commandes)\n", "cmd")
        log.info("Administration %s : envoi « %s » (%d commandes)", self.name, title, len(cmds))
        w = self.app.worker
        self.btn_stop.configure(state="normal")
        self.avance(0, len(cmds), "")
        self.seq_nb = getattr(self, "seq_nb", 0) + 1

        def fini():
            self.seq_nb -= 1
            self.avance(None)

        async def seq():
            bad, muet, fait, fin = [], 0, 0, ""
            for i, c in enumerate(cmds):
                try:
                    res = await self.cmd_sure(c, dire=lambda n, i=i, c=c: self.ui(
                        lambda: self.avance(i, len(cmds), c[:30] + (f"  (essai {n})" if n > 1 else ""))))
                except asyncio.CancelledError:       # bouton « Stop »
                    fin = "Envoi arrêté"
                    break
                fait = i + 1
                muet = muet + 1 if res.startswith("Erreur :") else 0
                if re.search(r"\berr|unknown|invalid", res, re.I):
                    bad.append(c)
                self.ui(lambda c=c, res=res: (self.write(f"  {c}  →  {res}\n",
                                                          "err" if res.startswith("Erreur") else None),
                                               self.learn(c, res)))
                if muet and (muet >= 2 or i == 0):
                    fin = "Le répéteur ne répond plus, envoi arrêté"
                    break
            reste = cmds[fait:]
            if fin:
                self.ui(lambda: self.write(f"{fin} : {len(reste)} commande(s) sur {len(cmds)} pas envoyée(s). Relance le même "
                                           "envoi plus tard, le refaire en entier est sans risque.\n", "err"))
            bad += reste
            log.info("Administration %s : « %s » %s, %d commande(s) sans confirmation sur %d", self.name, title,
                     fin or "terminé", len(bad), len(cmds))
            self.ui(fini)
            if on_end:
                self.ui(lambda: on_end(bad))
            self.ui(lambda: self.write("\n"))
        self._extr_fut = w.submit(seq())

    def close(self):
        self.app.detail_wins.pop(("admin", self.key), None)
        self.win.destroy()


def parse_regions(res):
    """Réponse de la commande « region » d'un répéteur -> régions où il relaie les messages (flood autorisé),
    dans l'ordre de sa liste (parents avant enfants). Lignes : un espace par niveau, nom, ^ = maison, F = flood."""
    out = []
    for line in (res or "").splitlines():
        t = line.strip()
        if t.startswith(">"):
            t = t[1:].strip()
        if not t.endswith(" F"):
            continue
        name = t[:-2].strip().rstrip("^").strip().lstrip("#")
        if name and name != "*" and " " not in name and name not in out:
            out.append(name)
    return out


MODELES_FILE = os.path.join(APP_DIR, "modeles_region.json")              # communs : repris de GitHub
MODELES_PERSO_FILE = os.path.join(APP_DIR, "modeles_region_perso.json")  # les miens : jamais écrasés
MODELE_BE = ["region put eu *", "region put bx eu", "region put be bx", "region put lu bx", "region put fr eu",
             "region put be-wal be", "region put be-vlg be",
             "region allowf *", "region allowf eu", "region allowf bx", "region allowf be", "region allowf lu",
             "region allowf fr", "region allowf be-wal", "region allowf be-vlg",
             "region default be", "region home be", "set flood.max.unscoped 3", "region save"]
MODELE_UNIQUE = ["region put {region}", "region allowf *", "region allowf {region}", "region default {region}",
                 "region home {region}", "set flood.max.unscoped 3", "region save"]
MODELES_INTEGRES = {"Belgique Tchiniss.net": MODELE_BE, "Région unique ({region})": MODELE_UNIQUE}
def region_model_dialog(app, parent, wkey, reg, select, default_cmds, on_apply, apply_label):
    """Boîte « Modèle de région » : choisir, modifier, enregistrer comme modèle perso, supprimer ; le bouton
    `apply_label` appelle on_apply(libellé, "c:nom", "p:nom" ou "a:Aucun", commandes avec la région remplacée).
    Utilisée par l'administration d'un répéteur et par « Installer un module »."""
    if reuse_window(app, wkey):
        return
    d = tk.Toplevel(parent)
    register_window(app, wkey, d)
    d.title("Modèle de région")
    d.transient(parent)
    f = ttk.Frame(d, padding=10)
    f.pack(fill="both", expand=True)
    ttk.Label(f, wraplength=ech(480), justify="left", text=(
        "Commandes envoyées au répéteur, une par ligne, dans l'ordre. Les modèles communs viennent de "
        "GitHub (mis à jour avec les noms de canaux) ; tes modifications s'enregistrent comme modèle "
        "perso.")).pack(anchor="w")
    top = ttk.Frame(f)
    top.pack(fill="x", pady=(6, 0))
    ttk.Label(top, text="Modèle :").pack(side="left")
    var = tk.StringVar()
    cb = ttk.Combobox(top, textvariable=var, state="readonly", width=40)
    cb.pack(side="left", padx=4)
    kind = ttk.Label(f, foreground="#888")
    kind.pack(anchor="w")
    t = tk.Text(f, width=56, height=17, font=(MONO_FONT, 10))
    t.pack(fill="both", expand=True, pady=6)
    st = {"labels": {}, "cur": None}

    def load_list(select=None):
        com, per = modeles_communs(), modeles_perso(app)
        labels = {"Aucun": ("a", "Aucun", [], [])}       # aucune commande de région
        for n, c in com.items():
            labels[n.replace("{region}", reg)] = ("c", n, modele_cmds(c, reg), c)
        for n, c in per.items():
            labels[f"{n} (perso)"] = ("p", n, modele_cmds(c, reg), c)
        st["labels"] = labels
        cb.configure(values=list(labels))
        want = select
        lab = next((k for k, v in labels.items() if f"{v[0]}:{v[1]}" == want), None)
        if lab is None and want == "c:Belgique (be)":        # ancien nom du modèle belge
            lab = next((k for k, v in labels.items() if v[0] == "c" and v[3] == MODELE_BE), None)
        if lab is None:                    # par défaut : le modèle conseillé
            lab = next((k for k, v in labels.items() if v[2] == default_cmds), None) or \
                next((k for k, v in labels.items() if v[0] == "c"), "Aucun")
        var.set(lab)
        show(lab)

    def show(lab):
        k, n, cmds, _raw = st["labels"][lab]
        st["cur"] = lab
        t.delete("1.0", "end")
        t.insert("1.0", "\n".join(cmds))
        st["shown"] = text_cmds()
        kind.configure(text="Aucune commande de région : les régions déjà réglées sur le répéteur restent."
                       if k == "a" else "Modèle commun (GitHub) : une nouvelle version publiée le remplace."
                       if k == "c" else "Modèle perso (modeles_region_perso.json) : jamais remplacé.")
        btn_del.configure(state="normal" if k == "p" else "disabled")

    def text_cmds():
        return [x.strip() for x in t.get("1.0", "end").splitlines() if x.strip()]

    def save_perso(cmds, name=None):
        if not cmds:
            return None
        k, n, _, raw = st["labels"][st["cur"]]
        if name is None:
            name = simpledialog.askstring("TiltoCore — modèle perso", "Nom du modèle perso :",
                                          initialvalue="Mon modèle" if k == "a" else n if k == "p" else f"{n.replace('{region}', reg)} — moi",
                                          parent=d)
            name = (name or "").strip()
            if not name:
                return None
        per = modeles_perso(app)
        if any("{region}" in c for c in raw):   # modèle générique : garder {region}
            rx = re.compile(r"(?<![\w-])" + re.escape(reg) + r"(?![\w-])")
            cmds = [rx.sub("{region}", c) for c in cmds]
        per[name] = cmds
        save_modeles_perso(per)
        load_list(select=f"p:{name}")
        return name

    def delete():
        k, n, _, _r = st["labels"][st["cur"]]
        if k != "p" or not messagebox.askyesno("TiltoCore", f"Supprimer le modèle perso « {n} » ?", parent=d):
            return
        per = modeles_perso(app)
        per.pop(n, None)
        save_modeles_perso(per)
        load_list()

    def apply():
        cmds = text_cmds()
        k, n, orig, _r = st["labels"][st["cur"]]
        if not cmds and k != "a":
            return
        if cmds != orig:                   # modifié : à garder comme modèle perso
            if k == "p":
                save_perso(cmds, name=n)
            elif messagebox.askyesno("TiltoCore", "Enregistrer ces commandes comme modèle perso (pour les "
                                     "retrouver) ?" if k == "a" else
                                     f"Tu as modifié le modèle commun « {st['cur']} ».\n\n"
                                     "L'enregistrer comme modèle perso (pour le retrouver tel quel) ?",
                                     parent=d):
                if save_perso(cmds) is None:
                    return
        k, n, _, _r = st["labels"][st["cur"]]
        lab = "Commandes libres" if k == "a" and cmds else st["cur"]
        d.destroy()
        on_apply(lab, f"{k}:{n}", cmds)

    bf = ttk.Frame(f)
    bf.pack(fill="x")
    ttk.Button(bf, text="Enregistrer comme modèle perso…", command=lambda: save_perso(text_cmds())).pack(
        side="left")
    btn_del = ttk.Button(bf, text="Supprimer", command=delete)
    btn_del.pack(side="left", padx=4)
    ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="right")
    ttk.Button(bf, text=apply_label, command=apply).pack(side="right", padx=6)
    cb.bind("<<ComboboxSelected>>", lambda e: show(var.get()))
    load_list()
    d.esc_dirty = lambda: text_cmds() != st.get("shown")
    d.grab_set()
    d.focus_force()                            # sinon le clavier (Échap…) reste dans la fenêtre d'avant


def _lire_modeles(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    mods = data.get("modeles", {}) if isinstance(data, dict) else {}
    return {str(k): [str(c).strip() for c in v if str(c).strip()] for k, v in mods.items()
            if isinstance(v, list) and v}


def modeles_communs():
    """Modèles communs (modeles_region.json, repris de GitHub s'il manque) ; sinon ceux du programme."""
    if not os.path.exists(MODELES_FILE):
        fetch_data_file("modeles_region.json")
    try:
        mods = _lire_modeles(MODELES_FILE)
        if mods:
            return mods
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_region.json (modèles du programme utilisés)")
    return dict(MODELES_INTEGRES)


def modeles_perso(app=None):
    """Mes modèles (modeles_region_perso.json). Première fois : reprend le modèle modifié de config.json."""
    if not os.path.exists(MODELES_PERSO_FILE):
        old = (app.cfg.get("modele_region") if app else None) or []
        if old and old not in (ANCIEN_MODELE_BE, ANCIEN_MODELE_BE2, MODELE_BE):
            save_modeles_perso({"Mon modèle": old})
            log.info("Modèle de région de config.json repris comme modèle perso « Mon modèle »")
        else:
            return {}
    try:
        return _lire_modeles(MODELES_PERSO_FILE)
    except Exception:
        log.exception("Lecture de modeles_region_perso.json")
        return {}


def save_modeles_perso(mods):
    ecrire_json(MODELES_PERSO_FILE, {
        "_info": "Mes modèles de régions (TiltoCore ne remplace jamais ce fichier). "
                 "{region} = région attendue des réglages.", "modeles": mods})


def sync_modeles_communs(timeout=15):
    """Remplace modeles_region.json par la version du dépôt GitHub (les modèles communs écrasent leur ancienne
    version ; les modèles perso ne sont pas touchés). Renvoie le nombre de modèles, ou None."""
    repo = app_repo()
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{repo}/main/modeles_region.json",
                                     headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8"))
        mods = data.get("modeles") if isinstance(data, dict) else None
        if not isinstance(mods, dict) or not mods:
            raise ValueError("pas de modèles dans le fichier")
    except Exception as e:
        log.info("Modèles de région communs (GitHub) : %s", e)
        return None
    try:
        with open(MODELES_FILE, "rb") as fh:
            same = fh.read() == raw
    except OSError:
        same = False
    if not same:
        ecrire_octets(MODELES_FILE, raw)
        log.info("modeles_region.json mis à jour depuis GitHub : %s", ", ".join(mods))
    return len(mods)


def app_repo():
    try:
        with open(os.path.join(APP_DIR, "config.json"), encoding="utf-8") as fh:
            return json.load(fh).get("depot_github") or "Tilto/TiltoCore"
    except (OSError, ValueError, AttributeError):
        return "Tilto/TiltoCore"


def modele_cmds(cmds, region):
    return [c.replace("{region}", region) for c in cmds]


# avant l'ajout de bx (Benelux) : à ne pas prendre pour un modèle modifié par l'utilisateur
ANCIEN_MODELE_BE2 = ["region put eu *", "region put be eu", "region put fr eu", "region put lu eu",
                     "region put be-wal be", "region put be-vlg be",
                     "region allowf *", "region allowf eu", "region allowf be", "region allowf fr",
                     "region allowf lu", "region allowf be-wal", "region allowf be-vlg",
                     "region default be", "region home be", "set flood.max.unscoped 3", "region save"]
ANCIEN_MODELE_BE = ["region put eu *", "region put be eu", "region put be-wal be", "region put be-vlg be",
                    "region allowf *", "region allowf eu", "region allowf be", "region allowf be-wal",
                    "region allowf be-vlg", "region default be", "region home be",
                    "set flood.max.unscoped 3", "region save"]


REGION_READ = ("get flood.max.unscoped", "region default", "region home", "region")


def parse_scope_reply(res, marker):
    """« default scope is be » / « home is be » -> "be" ; "" pour <null> ; None si réponse non comprise."""
    t = (res or "").strip().lstrip(">").strip()
    if marker not in t:
        return None
    v = t.split(marker, 1)[1].strip().lstrip("#")
    return "" if v in ("<null>", "") else v


def parse_home(res):
    """Région « maison » (marquée ^) dans la réponse de « region », ou None."""
    for line in (res or "").splitlines():
        t = line.strip().lstrip(">").strip()
        if t.endswith(" F"):
            t = t[:-2].strip()
        if t.endswith("^"):
            return t[:-1].strip().lstrip("#") or None
    return None


def max_unscoped_text(v):
    """Explication de flood.max.unscoped (nombre de sauts des messages sans région)."""
    try:
        v = int(v)
    except (TypeError, ValueError):
        return "inconnu"
    if v >= 64:
        return f"{v} (réglage d'usine : les messages sans région sont relayés sans limite)"
    if v == 0:
        return "0 (les messages sans région ne sont plus relayés du tout)"
    return f"{v} (les messages sans région sont relayés jusqu'à {v} saut(s), au-delà seulement avec une région)"


def regions_repeteurs(app):
    """Régions relayées par les répéteurs dont on a lu la liste (les miens d'abord), sans doublon."""
    known = app.cfg.get("regions_repeteurs") or {}
    mine = app.cfg.get("mes_repeteurs") or {}
    keys = [k for k in known if k in mine] + [k for k in known if k not in mine]
    out = []
    for k in keys:
        for r in (known[k] or {}).get("regions") or []:
            if r not in out:
                out.append(r)
    return out


class RepeaterNeighboursWindow:
    """Voisins d'un répéteur : les nœuds qu'il entend en direct (0 saut), lus par la radio
    (demande « neighbours », connexion au répéteur nécessaire)."""
    COLS = (("nom", "Nom", 240), ("id", "ID", 110), ("vu", "Entendu il y a", 120), ("snr", "SNR dB", 70),
            ("type", "Type", 90))

    def __init__(self, app, key, name, typ=2):
        if reuse_window(app, ("voisins_rep", key)):
            return
        self.app, self.key, self.name, self.typ = app, key, name, typ
        self.keys = {}
        w = self.win = tk.Toplevel(app.root)
        register_window(app, ("voisins_rep", key), w)
        w.title(f"TiltoCore — voisins de {name}")
        w.geometry(taille(700, 420))
        top = ttk.Frame(w, padding=(8, 8, 8, 0))
        top.pack(fill="x")
        self.info = ttk.Label(top, foreground="#555", text="")
        self.info.pack(side="left", fill="x", expand=True)
        ttk.Button(top, text="Fermer", command=w.destroy).pack(side="right")
        self.btn = ttk.Button(top, text="Actualiser", command=self.load)
        self.btn.pack(side="right", padx=4)
        self.btn_adv = ttk.Button(top, text="M'annoncer", command=self.adverts)
        Tooltip(self.btn_adv, "C'est ce répéteur qui s'annonce (pas ton compagnon) : 0 saut, puis flood 3 s après.")
        self.btn_adv.pack(side="right", padx=4)
        Tooltip(self.btn_adv, "Le répéteur s'annonce : d'abord à ses voisins directs (0 saut), puis 3 s après "
                              "à tout le réseau (flood).\nConnexion administrateur au répéteur nécessaire. "
                              "« Actualiser » ensuite pour voir les voisins qui répondent.")
        f = ttk.Frame(w, padding=8)
        f.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(f, columns=[c[0] for c in self.COLS], show="headings")
        for c, t, wd in self.COLS:
            self.tree.heading(c, text=t)
            self.tree.column(c, width=ech(wd), anchor="w" if c in ("nom", "id", "type") else "center")
        sb = ttk.Scrollbar(f, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.bind("<Double-1>", self.open_node)
        self.tree.bind("<Button-3>", self.popup)
        self.menu = tk.Menu(w, tearoff=0)
        ttk.Label(w, foreground="#777", padding=(8, 0, 8, 6), wraplength=ech(660), justify="left", text=(
            "Nœuds que ce répéteur entend en direct (sans relais), du plus récent au plus ancien, avec le SNR "
            "de leur dernier paquet reçu par le répéteur. Double-clic : fiche du nœud ; clic droit : "
            "autres actions.")).pack(anchor="w")
        self.load()

    def adverts(self):
        """Comme le bouton « M'annoncer » de la configuration : advert.zerohop, 3 s, advert (flood)."""
        if not self.app.connected:
            self.info.configure(text="Compagnon non connecté.", foreground="#c00000")
            return
        adm = (self.app.__dict__.get("detail_wins") or {}).get(("admin", self.key))
        try:
            if adm is not None and adm.win.winfo_exists():   # fenêtre de configuration ouverte : même action
                adm.adverts()                                  # (réponses dans son terminal)
        except (tk.TclError, AttributeError):
            adm = None
        self.btn_adv.configure(state="disabled")
        self.info.configure(text="Annonces : 0 saut…", foreground="#555")
        w = self.app.worker

        async def seq():
            res = []
            for i, c in enumerate(("advert.zerohop", "advert")):
                if i:
                    await asyncio.sleep(3)
                    self.app.ui_queue.put(("call", {"fn": lambda: self._adv_state("Annonces : flood…")}))
                res.append(await w.admin_cmd(self.key, c, self.name, self.typ))
            return res
        if adm is not None:                       # la fenêtre de configuration envoie déjà les commandes
            self.win.after(3500, lambda: self._adv_done(None))
            return
        fut = w.submit(seq())
        fut.add_done_callback(lambda f: self.app.ui_queue.put(
            ("call", {"fn": lambda: self._adv_done(f.result() if not f.exception() else [f"Erreur : {f.exception()}"])})))
        log.info("Annonces 0 saut puis flood demandées au répéteur %s (fenêtre Voisins)", self.name)

    def _adv_state(self, txt):
        try:
            self.info.configure(text=txt, foreground="#555")
        except tk.TclError:
            pass

    def _adv_done(self, res):
        try:
            self.btn_adv.configure(state="normal")
            if res is None:
                self.info.configure(text="Annonces envoyées (réponses dans le terminal de la configuration). "
                                         "Actualise dans quelques secondes.", foreground="#1a7f37")
            elif any(str(r).startswith("Erreur") for r in res):
                self.info.configure(text="Annonces : " + next(str(r) for r in res if str(r).startswith("Erreur")),
                                    foreground="#c00000")
            else:
                self.info.configure(text="Annonces envoyées (0 saut puis flood). Actualise dans quelques secondes.",
                                    foreground="#1a7f37")
        except tk.TclError:
            pass

    def load(self):
        if not self.app.connected:
            self.info.configure(text="Compagnon non connecté.", foreground="#c00000")
            return
        self.btn.configure(state="disabled")
        self.t0 = time.time()
        self._tick()
        w = self.app.worker

        async def get():
            return await w.rep_neighbours(self.key, self.name, self.typ)
        fut = w.submit(get())

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("call", {"fn": lambda: self.show(res)}))   # retour dans le fil de l'interface
        fut.add_done_callback(done)

    def _tick(self):
        if str(self.btn.cget("state")) != "disabled":
            return
        try:
            self.info.configure(text=f"⏳ Demande des voisins au répéteur par la radio… {int(time.time() - self.t0)} s",
                                foreground="#a15c00")
            self.win.after(1000, self._tick)
        except tk.TclError:
            pass

    def show(self, res):
        try:
            self.btn.configure(state="normal")
        except tk.TclError:
            return
        if isinstance(res, str):
            self.info.configure(text=f"✖ {res}", foreground="#c00000")
            return
        self.tree.delete(*self.tree.get_children())
        self.keys = {}
        nodes = self.app.worker.nb.snapshot()[0]
        odd = False
        for i, n in enumerate(sorted(res, key=lambda n: n.get("secs_ago", 0))):
            pre = str(n.get("pubkey", "")).lower()
            match = [(k, v) for k, v in nodes.items() if (v.get("cle") or "").lower().startswith(pre)]
            nom, typ = "?", ""
            if len(match) == 1:
                k, v = match[0]
                nom = v.get("nom") or "?"
                typ = {1: "compagnon", 2: "répéteur", 3: "room server", 4: "capteur"}.get(v.get("type"), "")
                self.keys[str(i)] = v.get("cle") or k
            sa = int(n.get("secs_ago") or 0)
            vu = (f"{sa} s" if sa < 120 else f"{sa // 60} min" if sa < 7200 else
                  f"{sa // 3600} h" if sa < 172800 else f"{sa // 86400} j" if sa < 60 * 86400 else
                  "avant mise à l'heure")         # entendu quand l'horloge du répéteur était fausse
            odd = odd or (sa >= 60 * 86400 or sa < 0)
            snr = n.get("snr")
            self.tree.insert("", "end", iid=str(i), values=(nom, pre, vu, f"{snr:g}" if snr is not None else "",
                                                            typ))
        self.info.configure(text=f"✔ {len(res)} voisin(s) direct(s) — lu à {datetime.datetime.now():%H:%M:%S} "
                                 f"({int(time.time() - self.t0)} s)"
                                 + ("  —  « avant mise à l'heure » : entendus quand l'horloge du répéteur était "
                                    "fausse (après un redémarrage), date inconnue" if odd else ""),
                            foreground="#1a7f37" if not odd else "#a15c00")

    def open_node(self, _e=None):
        sel = self.tree.selection()
        if sel:
            self.fiche(sel[0])

    def fiche(self, iid):
        """Fiche du nœud ; nœud inconnu de TiltoCore : fiche d'après son identifiant."""
        k = self.keys.get(iid)
        NodeInfoWindow(self.app, k, None if k else str(self.tree.set(iid, "id"))[:2 * self.app.worker.nb.hb])

    def popup(self, event):
        """Clic droit : fiche, émetteurs passés par ce relais, ping."""
        iid = self.tree.identify_row(event.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        app, m, k = self.app, self.menu, self.keys.get(iid)
        n = app.worker.nb.snapshot()[0].get(k, {}) if k else {}
        rid = k or str(self.tree.set(iid, "id"))
        name = n.get("nom") or rid[:12]
        m.delete(0, "end")
        m.add_command(label="Infos…", command=lambda: self.fiche(iid))
        if n.get("type") not in (1, 4):          # pas pour un compagnon ou un capteur
            m.add_command(label="Émetteurs partis par ce relais…", command=lambda: open_repeater_senders(app, rid, name))
            m.add_command(label="Ping (trace)…", command=lambda: open_ping(app, rid, name))
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
                m.grab_release()


def open_own_firmware(app):
    """Fenêtre firmware du compagnon actif, avec ses infos lues sur le module si possible."""
    win = getattr(app, "node_win", None)
    dev = getattr(win, "dev", None) if win else None
    FirmwareWindow.open(app, dict(dev or {}))      # sans infos : la fenêtre les lit elle-même (ligne d'état)
