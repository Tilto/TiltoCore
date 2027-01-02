"""TiltoCore — fenêtres secondaires : macros, infos et ajout de canal, chemins et
paquets radio, notes, positions (PC, distances), bulles d'aide (Tooltip), liens de contact/canal.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


class MacrosWindow:
    """Liste des macros &xxx utilisables dans les messages (clic = insérer sa valeur)."""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Macros")
        w.transient(app.root)                    # reste devant la fenêtre principale après un clic
        w.geometry(taille(960, 500))
        w.protocol("WM_DELETE_WINDOW", self.close)
        ttk.Label(w, padding=(8, 8, 8, 2), justify="left", wraplength=ech(860), text=(
            "Écris une macro dans un message (ex. « Salut &user, météo : &meteo ») : elle est remplacée par "
            "sa valeur au moment de l'envoi, y compris pour les messages envoyés par le serveur TCP. "
            "Clic sur une macro ci-dessous : sa valeur actuelle est insérée directement dans la zone de saisie. "
            "Double-clic : pareil, et cette fenêtre se ferme.")).pack(anchor="w")
        fr = ttk.Frame(w, padding=(8, 4))
        fr.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(fr, columns=("m", "d", "v"), show="headings", height=13)
        for c, t, wd in (("m", "Macro", 90), ("d", "Description", 470), ("v", "Valeur maintenant", 280)):
            self.tree.heading(c, text=t, anchor="w")
            self.tree.column(c, width=ech(wd), anchor="w", stretch=(c != "m"))
        sb = ttk.Scrollbar(fr, orient="vertical", command=self.tree.yview)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.tree.pack(side="left", fill="both", expand=True)
        self.tree.configure(yscrollcommand=sb.set)
        self.meteo_txt = ""          # météo reçue (vide tant qu'elle n'est pas arrivée)
        self.tree.bind("<Button-1>", self.insert)
        self.tree.bind("<Double-Button-1>", self.insert_close)
        self.inseree = None          # macro insérée par le dernier clic (None : rien n'a été inséré)
        self.focus_job = None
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
        self.meteo_txt = ""
        vals["meteo"] = "(recherche en cours…)"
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
        self.meteo_txt = "" if txt.startswith("météo ") else txt     # « météo indisponible / non configurée »
        if self.win.winfo_exists() and self.tree.exists("meteo"):
            self.tree.set("meteo", "v", txt)

    def insert(self, evt):
        """Clic sur une macro : insère sa valeur du moment (canal affiché) dans la zone de saisie."""
        self.inseree = None
        name = self.tree.identify_row(evt.y)
        if not name or self.tree.identify_region(evt.x, evt.y) != "cell":
            return
        app = self.app
        e = app.entry(app.cur) if app.cur else None
        canal = e["name"] if e else ""
        if name == "meteo":
            val = self.meteo_txt
        else:
            val = app.worker.macros.values(app.cur if e and not e.get("det") else None, canal).get(name) or ""
            self.tree.set(name, "v", val or "—")
        val = " ".join(val.split())              # la zone de saisie n'a qu'une ligne
        if not val or (name == "gps" and val.startswith("position ")):
            self.ctx_var.set(f"&{name} : pas de valeur pour l'instant, rien n'a été inséré.")
            return
        self.ctx_var.set(f"Valeurs pour le canal affiché : {canal}" if canal else "Aucun canal affiché.")
        box = app.entry_box
        pos = box.index("insert")
        before = box.get()[:pos]
        txt = ("" if not before or before.endswith(" ") else " ") + val + " "
        box.insert(pos, txt)
        box.icursor(pos + len(txt))
        self.inseree = name
        # curseur dans la zone de saisie, après le délai d'un double-clic (sinon son 2e clic se perdrait)
        if self.focus_job:
            app.root.after_cancel(self.focus_job)
        self.focus_job = app.root.after(500, self.vers_saisie)

    def vers_saisie(self):
        self.focus_job = None
        self.app.entry_box.focus_force()
        self.app.entry_box.selection_clear()

    def insert_close(self, evt):
        """Double-clic : le 1er clic a déjà inséré la valeur ; on ferme. Rien d'inséré (pas de valeur) : reste ouverte."""
        if self.inseree and self.inseree == self.tree.identify_row(evt.y):
            if self.focus_job:
                self.app.root.after_cancel(self.focus_job)
            self.close()
            self.app.root.lift()
            self.vers_saisie()
        return "break"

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
        wkey = ("canal_detecte", e["det"])
        self.win = reuse_window(app, wkey)
        if self.win:                           # déjà ouverte pour le même objet
            return
        self.app, self.e = app, e
        d = app.worker.scan.snapshot().get(e["det"], {})
        nom = d.get("nom")
        cle = ChannelScanner.key_of(nom)[0].hex() if nom else ""
        w = self.win = tk.Toplevel(app.root)
        register_window(app, wkey, w)
        w.title(f"TiltoCore — {e['name']}")
        w.resizable(False, False)
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=e["name"], font=(UI_FONT, 14, "bold")).grid(row=0, column=0, columnspan=2,
                                                                          sticky="w", pady=(0, 8))
        msgs = d.get("messages") or []
        last = msgs[-1] if msgs else None
        rows = [
            ("Sur le compagnon", "non"),
            ("Hash du canal", f"{d.get('hash', '?')}  (identifiant visible dans les paquets radio)"),
            ("Messages captés", str(d.get("nb", 0))),
            ("Premier / dernier", f"{date_fr(d.get('premier')) or '—'}  →  {date_fr(d.get('dernier')) or '—'}"),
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
            SelLabel(f, text=v, wraplength=ech(420)).grid(row=r, column=1, sticky="nw", padx=6, pady=1)
        r += 1
        ttk.Label(f, foreground="#888", wraplength=ech(520), text=(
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
        wkey = ("canal", e["key"])
        self.win = reuse_window(app, wkey)
        if self.win:                           # déjà ouverte pour le même objet
            return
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
        register_window(app, wkey, w)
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
            ("Sur le compagnon", f"oui, emplacement {e['idx']}" if e["idx"] is not None else
             ("non (absent du compagnon)" if app.channels_loaded else "inconnu (liste des canaux pas encore lue)")),
            ("Clé (hex)", self.secret or "inconnue (canal privé absent du compagnon)"),
            ("Hash du canal", f"{chash}  (identifiant visible dans les paquets radio)"),
            ("Région du compagnon", scope or "aucune (non configurée ou non disponible)"),
            ("Messages", f"{len(msgs)}  ({len(recus)} reçus, {len(emis)} émis)"),
            ("Période", f"{dates[0]:%d/%m/%Y %H:%M}  →  {dates[-1]:%d/%m/%Y %H:%M}" if dates else "—"),
            ("Expéditeurs", str(len(senders))),
            ("Dernier reçu", f"{last['de']} le {last['recu']:%d/%m/%Y à %H:%M}" if last else "—"),
        ]
        for i, (k, v) in enumerate(rows):
            ttk.Label(left, text=k + " :", foreground="#555").grid(row=i, column=0, sticky="nw", pady=1)
            SelLabel(left, text=v, wraplength=ech(380)).grid(row=i, column=1, sticky="nw", padx=6, pady=1)
        r = len(rows)
        ttk.Label(left, text="Région du canal :", foreground="#555").grid(row=r, column=0, sticky="w", pady=(8, 1))
        rf = ttk.Frame(left)
        rf.grid(row=r, column=1, sticky="w", padx=6, pady=(8, 1))
        self.region = tk.StringVar(value=app.cfg.get("regions", {}).get(e["key"], ""))   # "", "*" ou un nom
        self.scope = (scope or "").lstrip("#")
        self.reg_show = tk.StringVar(value=app.region_label(self.region.get()))
        self.reg_cb = ttk.Combobox(rf, textvariable=self.reg_show, width=32, state="readonly",
                                   values=app.region_values(),
                                   postcommand=lambda: self.reg_cb.configure(values=app.region_values()))
        self.reg_cb.pack(side="left")
        self.reg_cb.bind("<<ComboboxSelected>>", self.on_region_pick)
        ttk.Label(rf, text="(mémorisée pour ce canal, aussi dans la fenêtre principale)",
                  foreground="#888").pack(side="left", padx=4)
        w.info_obj = self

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

    def on_region_pick(self, _e=None):
        reg = self.app.region_from_label(self.reg_show.get(), parent=self.win)
        if reg is not None:
            self.region.set(reg)
            self.app.region_set(self.e["key"], reg)      # mémorise + liste de la fenêtre principale
        self.region_sync()
        self.reg_cb.selection_clear()

    def region_sync(self):
        """Relit la région mémorisée (changée ici ou dans la fenêtre principale) et met le lien à jour."""
        self.region.set(str((self.app.cfg.get("regions") or {}).get(self.e["key"], "") or ""))
        self.reg_show.set(self.app.region_label(self.region.get()))
        self.update_link()

    def update_link(self, save=False):
        reg = self.region.get().strip()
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


def notes_du_noeud(k, n, autres=()):
    """{clé de note: texte} des notes d'un nœud (id k, infos n). Une note prise sous un nom que porte aussi un nœud de
    `autres` n'est pas comptée."""
    pris = {(o.get("nom") or "").lower() for o in autres}
    cles = ["cle:" + n["cle"].lower()] if n.get("cle") else ["id:" + k.lower()]
    cles += ["id:" + x.lower() for x in [n.get("nom")] + list(n.get("anciens_noms") or []) if x and x.lower() not in pris]
    notes = load_notes()
    return {c: notes[c].get("note") or "" for c in cles if c in notes}


def oublier_notes(cles):
    notes = load_notes()
    for c in cles:
        notes.pop(c, None)
    ecrire_json(NOTES_FILE, {"notes": notes})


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
    ecrire_json(NOTES_FILE, {"notes": notes})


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
    if _xcache.get("off"):                     # source décochée dans les réglages
        return []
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


def regler_sources(cfg):
    """Réglage « Tes autres compagnons et les journaux radio de ce PC »."""
    _xcache["off"] = not cfg.get("source_compagnons", True)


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


def pc_position(timeout=15):
    """Position du PC via le service de localisation de Windows (PowerShell, GeoCoordinateWatcher).
    Renvoie (lat, lon) ou lève RuntimeError avec un message clair."""
    if IS_LINUX:
        return pc_position_linux(timeout)
    if IS_MAC:
        return pc_position_mac(timeout)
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


def pc_position_mac(timeout=15):
    """macOS : position par CoreLocationCLI (brew install corelocationcli), si présent."""
    import subprocess
    tool = shutil.which("CoreLocationCLI") or next((p for p in ("/opt/homebrew/bin/CoreLocationCLI",
                                                                "/usr/local/bin/CoreLocationCLI") if os.path.exists(p)), None)
    if not tool:
        raise RuntimeError("position du Mac indisponible : installe CoreLocationCLI (brew install corelocationcli) "
                           "ou tape la position dans le champ")
    out = ""
    for fmt in (["--format", "%latitude %longitude"], ["-format", "%latitude %longitude"]):
        try:
            r = subprocess.run([tool, *fmt], capture_output=True, text=True, timeout=timeout + 10)
        except Exception as e:
            raise RuntimeError(f"localisation macOS impossible ({e})")
        out = (r.stdout or "") + (r.stderr or "")
        m = re.search(r"(-?\d+\.\d+)[ ,]+(-?\d+\.\d+)", r.stdout or "")
        if m:
            return float(m.group(1)), float(m.group(2))
    if "denied" in out.lower() or "not authorized" in out.lower():
        raise RuntimeError("localisation refusée : Réglages Système > Confidentialité et sécurité > Service de "
                           "localisation, autorise CoreLocationCLI / Terminal")
    raise RuntimeError("position du Mac inconnue (service de localisation désactivé ou sans réponse)")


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
                 wraplength=ech(360), font=(UI_FONT, 9), padx=6, pady=4).pack()

    def hide(self, _e=None):
        self.cancel()
        if self.tip:
            self.tip.destroy()
            self.tip = None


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
        wkey = ("ajout_canal", preset.lower(), select)
        self.win = reuse_window(app, wkey)
        if self.win:                           # déjà ouverte pour le même objet
            return
        self.app = app
        self.sel_det = None        # canal détecté sélectionné dans la liste
        w = self.win = tk.Toplevel(app.root)
        register_window(app, wkey, w)
        w.title("TiltoCore — ajouter un canal")
        w.transient(app.root)
        w.geometry(taille(620, 440))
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
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.lst.pack(side="left", fill="both", expand=True)
        self.lst.bind("<<ListboxSelect>>", self.on_pick)
        self.lst.bind("<Double-1>", lambda e: self.install())
        self.lst.bind("<Button-3>", self.list_menu)

        b = ttk.Frame(f)
        b.pack(fill="x", pady=(8, 0))
        self.btn_install = ttk.Button(b, text="Installer sur le compagnon", command=self.install, state="disabled")
        self.btn_install.pack(side="left")
        self.btn_list = ttk.Button(b, text="Ajouter à la liste", command=self.add_to_list, state="disabled")
        self.btn_list.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_list, "Ajoute ce nom # aux noms à essayer (noms_canaux.json) SANS l'installer sur le compagnon : "
                               "ses messages captés à la radio seront décodés. Les canaux inconnus déjà captés "
                               "sont revérifiés avec ce nom.")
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
            extra = f"{d.get('nb', 0)} msg, vu le {date_courte(d.get('dernier'))}" if d.get("nb") else ""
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
            self.lst.insert(0, "Déjà sur le compagnon : " + ", ".join(mine))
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

    def list_name(self):
        """Nom # à mettre dans noms_canaux.json pour le texte tapé, ou None (vide, lien de contact, canal privé)."""
        t = self.var.get().strip()
        if not t:
            return None
        try:
            if parse_contact_link(t):
                return None
        except ValueError:
            return None
        try:
            r = parse_channel_url(t)
        except ValueError:
            return None
        if r:
            return r[0].lower() if r[0].startswith("#") and not r[0].startswith("#public") else None
        name = (t if t.startswith("#") else "#" + t).lower()
        return name if len(name) > 1 and " " not in name and name != "#public" else None

    def add_to_list(self):
        """Ajoute le nom à noms_canaux.json (sans l'installer) et réessaie les canaux inconnus captés."""
        name = self.list_name()
        if not name:
            return
        sc = self.app.worker.scan
        before = sc.snapshot()
        unknown = {k: d for k, d in before.items() if not d.get("nom")}
        had = name in {n.lower() for n in load_candidate_names()}
        if not had:
            add_names_to_file([name], force=True)
        sc.reload_names_if_changed()
        sc.add_candidate(name)
        sc.retry_unknown()
        sc.save(force=True)
        after = sc.snapshot()
        found = [k for k in unknown if k not in after]          # canaux inconnus devenus identifiés
        d = after.get(name) or {}
        if found and d:
            res = (f"Bonne pioche : {name} correspond au canal inconnu ‹{d.get('hash', '?')}› capté à la radio. "
                   f"Ses messages sont maintenant décodés ({d.get('nb', 0)} message(s)).")
        elif d and before.get(name, {}).get("nom"):
            res = f"{name} était déjà reconnu parmi les canaux captés ({d.get('nb', 0)} message(s))."
        else:
            res = ((f"{name} ne correspond à aucun des {len(unknown)} canaux inconnus captés à la radio. "
                    if len(unknown) > 1 else f"{name} ne correspond pas au canal inconnu capté à la radio. "
                    if unknown else "Aucun canal inconnu capté en attente pour l'instant. ")
                   + "S'il est utilisé près de toi, ses messages seront décodés dès qu'ils seront captés.")
        res = (f"{name} était déjà dans la liste des noms (noms_canaux.json).\n\n" if had else
               f"{name} ajouté à la liste des noms (noms_canaux.json), sans l'installer sur le compagnon.\n\n") + res
        log.info("Ajouter à la liste : %s (%s)", name, "identifie " + ", ".join(found) if found else "aucun inconnu")
        self.app.redraw_list()
        self.fill()
        self.update_hint()
        messagebox.showinfo("TiltoCore — liste des noms", res, parent=self.win)

    def update_hint(self):
        t = self.var.get().strip()
        self.btn_install.configure(state="disabled")
        self.btn_list.configure(state="normal" if self.list_name() else "disabled")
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
            messagebox.showinfo("TiltoCore", f"{name} est déjà sur le compagnon.", parent=self.win)
            return
        if self.app.install_channel(name, secret, region):
            self.win.destroy()

    def list_menu(self, ev):
        """Clic droit sur une suggestion ou un canal détecté / inconnu : Supprimer."""
        i = self.lst.nearest(ev.y)
        if i < 0 or i >= len(self.items):
            return
        kind, det_id, d = self.items[i]
        if kind not in ("sug", "det"):
            return
        self.lst.selection_clear(0, "end")
        self.lst.selection_set(i)
        self.on_pick()
        m = tk.Menu(self.win, tearoff=0)
        if kind == "sug":
            m.add_command(label=f"Supprimer {det_id} de la liste des noms", command=lambda: self.del_sug(det_id))
        elif d.get("nom"):
            m.add_command(label=f"Supprimer {d['nom']} des canaux détectés (et ses messages)",
                          command=lambda: self.del_det(det_id, d))
        else:
            m.add_command(label=f"Supprimer le canal inconnu ‹{d.get('hash', '?')}› (ses paquets captés)",
                          command=lambda: self.del_det(det_id, d))
        m.tk_popup(ev.x_root, ev.y_root)

    def del_sug(self, name):
        if not retire_name(name):
            messagebox.showerror("TiltoCore", "Impossible de modifier noms_canaux.json (voir le journal).",
                                 parent=self.win)
            return
        sc = self.app.worker.scan
        with sc.lock:
            for n in {name, name.lower()}:
                sc.cands.pop(n, None)
            sc._names_mtime = sc.names_mtime()
        self.fill()
        self.hint.configure(foreground="#666", text=f"{name} retiré de la liste des noms (la liste commune ne le "
                                                    "remettra pas ; « Ajouter à la liste » le remet).")

    def del_det(self, det_id, d):
        what = d.get("nom") or f"le canal inconnu ‹{d.get('hash', '?')}›"
        if not messagebox.askyesno("TiltoCore", f"Supprimer {what} des canaux détectés ?\n\n"
                                   "Ses messages ou paquets captés sont effacés. S'il est encore utilisé, il "
                                   "réapparaîtra au prochain message capté.", parent=self.win):
            return
        self.app.worker.scan.forget(det_id)
        if self.app.cur == "det:" + det_id:     # il était affiché : on revient au premier canal
            ents = [e for e in self.app.build_entries() if e["key"] != self.app.cur]
            if ents:
                self.app.show_channel(ents[0]["key"])
        self.app.redraw_list()
        self.fill()
        self.var.set("")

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
        wkey = ("chemin", m["de"], m["envoi"], m["texte"], tuple(m["chemin"]))
        self.win = reuse_window(app, wkey)
        if self.win:                           # déjà ouverte pour le même objet
            return
        self.app, self.m, self.possibles = app, m, {}
        self.sender = m["de"]
        w = self.win = tk.Toplevel(app.root)
        register_window(app, wkey, w)
        w.title("TiltoCore — chemin du message")
        w.transient(app.root)
        self.f = None
        self.montrer()
        self.chercher(auto=True)

    def chercher(self, auto=False):
        """Relais inconnus de ce chemin : recherche en arrière-plan dans toutes les sources cochées. Par le bouton, la carte
        MeshCore est retéléchargée si sa copie a plus d'un jour."""
        app, ch, nb = self.app, self.m["chemin"], self.app.worker.nb
        on8ar, carte = app.cfg.get("relais_on8ar", True), app.cfg.get("cles_carte", True)
        vus = app.__dict__.setdefault("_relais_cherches", {})         # {id: (heure, (noms possibles, source) ou None)}
        inc = list(relais_inconnus(nb, [ch]))
        self.possibles.update({h: vus[h][1] for h in inc if h in vus and vus[h][1]})
        if auto:
            if self.possibles:
                self.montrer()
            inc = [h for h in inc if time.time() - vus.get(h, (0, 0))[0] > 6 * 3600] if on8ar or carte else []
        if not inc:
            return

        def dire(t):
            def fait():
                try:
                    self.etat.configure(text=t)
                except tk.TclError:                  # fenêtre fermée entre-temps
                    pass
            app.ui_queue.put(("call", {"fn": fait}))
        dire("Recherche des relais inconnus…")
        self.b_cherche.configure(state="disabled")

        def run():
            poss = {}
            try:
                ok, poss, pannes = chercher_relais(nb, [ch], on8ar=on8ar, carte=carte)
                age = carte_relais_age()
                if carte and not auto and (age is None or age > 24) and relais_inconnus(nb, [ch]):
                    dire("Téléchargement de la carte MeshCore…")
                    try:
                        sync_map_keys(nb, None, progress=lambda o: dire(f"Lecture de la carte MeshCore… {o >> 20} Mo"))
                        ok2, p2, _ = chercher_relais(nb, [ch], on8ar=False)
                        ok.update(ok2)
                        poss = {h: x for h, x in {**p2, **poss}.items() if h not in ok}
                    except Exception as e:
                        log.warning("Carte MeshCore : %s", e)
                        pannes.append("carte")
                if not pannes:                       # une source en panne : nouvel essai à la prochaine ouverture
                    for h in inc:
                        vus[h] = (time.time(), poss.get(h))
                lieux = ([] if _xcache.get("off") else ["tes autres compagnons"]) + [
                    SOURCES_WEB[s] for s, oui in (("carte", carte and carte_relais_age() is not None), ("on8ar", on8ar))
                    if oui and s not in pannes]
                reste = len(relais_inconnus(nb, [ch])) - len(poss)
                txt = [f"Trouvé : {', '.join(f'{n} ({s})' for n, s in ok.values())}."] if ok else []
                if poss:
                    txt.append("Pas assez sûr : voir « à vérifier ».")
                if reste > 0:
                    txt.append((f"Encore {reste} inconnu{'s' if reste > 1 else ''}" if ok or poss else "Rien trouvé")
                               + (f", cherché dans : {', '.join(lieux)}." if lieux else "."))
                if pannes:
                    txt.append(f"Pas de réponse de : {', '.join(SOURCES_WEB[s] for s in pannes)}.")
                txt = " ".join(txt)
            except Exception as e:
                log.exception("Relais inconnus")
                txt = f"Recherche impossible : {e}"

            def fini():
                try:
                    if self.win.winfo_exists():
                        self.possibles.update(poss)
                        self.montrer()
                        self.etat.configure(text=txt)
                except tk.TclError:
                    pass
            app.ui_queue.put(("call", {"fn": fini}))
        threading.Thread(target=run, daemon=True).start()

    def montrer(self):
        """(Re)construit le contenu de la fenêtre."""
        app, m, w = self.app, self.m, self.win
        nb = app.worker.nb
        nodes, _, _, _ = nb.snapshot()
        if self.f is not None:
            self.f.destroy()
        f = self.f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        when = m["envoi"].strftime("%d/%m %H:%M")
        ttk.Label(f, text=f"{m['de']} — {when}", font=(UI_FONT, 10, "bold")).pack(anchor="w")
        ttk.Label(f, text=m["texte"][:120], foreground="#555", wraplength=ech(520)).pack(anchor="w", pady=(0, 8))
        cols = (("n", "#", 30), ("id", "ID", 60), ("nom", "Nœud", 240), ("type", "Type", 80),
                ("dist", "Distance", 80), ("src", "Source", 150), ("info", "", 280))
        t = self.tree = ttk.Treeview(f, columns=[c[0] for c in cols], show="headings",
                                     height=min(12, len(m["chemin"]) + 2))
        for cid, title, width in cols:
            t.heading(cid, text=title)
            t.column(cid, width=ech(width), anchor="center" if cid in ("n", "id") else "w")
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
        rows = [("src", ("", "", f"{m['de']}  (expéditeur)", "", "", ""))]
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
                name = " / ".join(n.get("nom") or k[:8] for k, n in sorted(
                    cands, key=lambda c: app.worker.nb.rang(c[1])))
                typ = "plusieurs nœuds possibles"
            else:
                fn = foreign_names(hid)              # inconnu ici : connu par un autre module ?
                name, typ = (" / ".join(fn[:3]), "autre compagnon") if fn else ("(inconnu)", "")
                if not fn and self.possibles.get(hid.lower()):
                    name, typ = " / ".join(self.possibles[hid.lower()][0][:3]), "à vérifier"
            info = ""
            orig = origine(cands[0][1]) if len(cands) == 1 else (
                self.possibles[hid.lower()][1] if typ == "à vérifier" else "")
            if i == len(hops):
                info = "dernier saut → ton compagnon"
                if m.get("snr") is not None:
                    info += f" (SNR {m['snr']:g}" + (f", RSSI {m['rssi']}" if m.get("rssi") is not None else "") + ")"
            self.hop_names[str(i)] = name if name != "(inconnu)" else f"relais {hid}"
            rows.append((str(i), (i, hid, name, typ, orig, info)))
        si = (app.worker.mc.self_info or {}) if app.worker.mc else {}
        points.append((float(si["adv_lat"]), float(si["adv_lon"]))
                      if si.get("adv_lat") and si.get("adv_lon") else None)
        rows.append(("me", ("", "", f"{app.my_name}  (ton compagnon)", "", "", "")))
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
            lines.append(f"Expéditeur → ton compagnon en ligne droite : {fmt_km(distance_km(points[0], points[-1]))}")
        if not lines:
            lines.append("Distances : pas assez de positions connues (nœuds sans position publiée).")
        ttk.Label(f, text="\n".join(lines), font=(UI_FONT, 9, "bold")).pack(anchor="w", pady=(6, 0))
        t.bind("<Double-1>", self.open_node)
        t.bind("<Button-3>", self.popup)
        ttk.Label(f, foreground="#888", wraplength=ech(560), text=(
            "Ordre : du premier répéteur (près de l'expéditeur) au dernier (près de toi). "
            "Double-clic sur l'expéditeur, un répéteur connu ou ton compagnon : sa fiche. Clic droit : menu "
            "(infos, message privé, émetteurs partis par ce relais, même inconnu…).")).pack(anchor="w", pady=(6, 0))
        bas = ttk.Frame(f)
        bas.pack(fill="x", pady=(6, 0))
        ttk.Button(bas, text="Fermer", command=w.destroy).pack(side="right")
        self.b_cherche = ttk.Button(bas, text="Chercher les inconnus", command=self.chercher)
        Tooltip(self.b_cherche, "Cherche les relais inconnus de ce chemin dans toutes les sources cochées (Réglages >\n"
                                "Sources d'info). La carte MeshCore (60 Mo) est relue si sa copie a plus d'un jour.")
        if relais_inconnus(nb, [hops]):
            self.b_cherche.pack(side="left")
        self.etat = ttk.Label(bas, text="", foreground="#555", wraplength=ech(420), justify="left")
        self.etat.pack(side="left", padx=8)

    def open_node(self, e):
        self.show_info(self.tree.identify_row(e.y))

    def show_info(self, iid):
        """Fiche du nœud de la ligne : expéditeur, répéteur connu ou mon compagnon."""
        if iid == "me" or (iid == "src" and self.sender == self.app.my_name):
            self.app.open_node()
        elif iid == "src":
            node_info_by_name(self.app, self.sender)
        elif iid in self.keys:
            NodeInfoWindow(self.app, self.keys[iid])

    def popup(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        app = self.app
        mnu = tk.Menu(self.win, tearoff=0)
        if iid == "me" or (iid == "src" and self.sender == app.my_name):
            mnu.add_command(label="Mon compagnon… (infos, console)", command=lambda: self.show_info(iid))
        elif iid == "src":
            mnu.add_command(label="Infos… (fiche, note)", command=lambda: self.show_info(iid))
            mnu.add_command(label="Message privé…", command=lambda: app.open_private_by_name(self.sender))
            mnu.add_command(label="Relais d'où il émet le plus souvent…",
                            command=lambda: open_sender_relays(app, self.sender))
        else:
            if iid in self.keys:
                mnu.add_command(label="Infos…", command=lambda: self.show_info(iid))
            rid = self.keys.get(iid) or self.hop_ids[iid]
            mnu.add_command(label="Émetteurs partis par ce relais…",
                            command=lambda: open_repeater_senders(app, rid, self.hop_names[iid]))
            mnu.add_command(label="Ping (trace)…", command=lambda: open_ping(app, rid, self.hop_names[iid]))
        mnu.tk_popup(e.x_root, e.y_root)


def route_du_paquet(r, rid):
    """Route de moi vers le répéteur `rid` montrée par ce paquet « flood » (son chemin lu à l'envers), en
    identifiants de 1 ou 2 octets ; None si le paquet n'est pas passé par lui."""
    ch, hs = r.get("chemin") or [], r.get("hash_size") or 0
    if not str(r.get("route") or "").startswith("flood") or hs < 1 or len(rid) < 2 * hs:
        return None
    ids = [h.lower() for h in ch]
    cible = rid[:2 * hs]
    if cible in ids:                           # il a relayé ce paquet : moi <- dernier … <- lui
        route = ids[len(ids) - 1 - ids[::-1].index(cible):][::-1]
    elif str((r.get("champs") or {}).get("adv_key") or "").lower().startswith(rid):    # sa propre annonce
        route = ids[::-1] + [cible]
    else:
        return None
    if len(route) > 10:
        return None
    sz = 2 if hs >= 2 else 1                   # une trace accepte des identifiants de 1 ou 2 octets, pas 3
    return tuple(h[:2 * sz] for h in route)


def routes_vers(app, rid, maxi=5):
    """Chemins probables vers un répéteur, du plus sûr au moins sûr : [([ids de moi vers lui], explication)].
    Tirés des paquets « flood » captés (leur chemin, lu à l'envers, mène de moi au répéteur), puis de la route
    connue du compagnon ; à défaut, essai en direct."""
    rid = rid.lower()
    w = app.worker
    vus, date = collections.Counter(), {}
    with w.radio.lock:
        items = list(w.radio.items)
    for r in items:
        t = route_du_paquet(r, rid)
        if not t:
            continue
        vus[t] += 1
        date[t] = max(date.get(t, ""), str(r["heure"]))
    deux = [t for t in vus if len(t[0]) == 4]          # 2 octets : bien moins de confusions qu'avec 1
    out = [(list(t), f"chemin entendu {vus[t]} fois")
           for t in sorted(deux or vus, key=lambda t: (vus[t] / len(t), date[t]), reverse=True)[:maxi]]
    try:
        ct = w.mc.get_contact_by_key_prefix(rid[:12]) if w.mc and len(rid) >= 12 else None
    except Exception:
        ct = None
    if ct and 0 <= (ct.get("out_path_len") or 0) <= 9 and ct.get("out_path_len") is not None:
        hs = (ct.get("out_path_hash_mode") or 0) + 1
        p = str(ct.get("out_path") or "").lower()
        hops = [p[i:i + 2 * hs] for i in range(0, 2 * hs * ct["out_path_len"], 2 * hs)]
        sz = 1 if hops and hs == 1 else 2
        t = [h[:2 * sz] for h in hops] + [rid[:2 * sz]]
        if all(len(h) == 2 * sz for h in t) and t not in [x for x, _ in out]:
            out.append((t, "route connue du compagnon"))
    direct = [rid[:4]]
    if direct not in [x for x, _ in out]:
        out.append((direct, "essai en direct" if out else "chemin inconnu : essai en direct"))
    return out


def open_ping(app, rid, name):
    """Ping d'un répéteur par une trace MeshCore."""
    rid = (rid or "").lower()
    if not app.connected:
        app.warn("Compagnon non connecté : « Liaison compagnon… » pour le connecter.")
        return
    key = ("ping", rid[:4])
    if not reuse_window(app, key):
        register_window(app, key, PingWindow(app, rid, name))


class PingWindow:
    """Ping (trace) : le paquet passe par chaque répéteur du chemin et revient ; chacun ajoute le SNR auquel
    il l'a reçu."""

    def __init__(self, app, rid, name):
        self.app, self.rid, self.name = app, rid, name
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — ping {name}")
        w.geometry(taille(640, 480))
        w.minsize(420, 340)
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Ping (trace) — {name}", font=(UI_FONT, 10, "bold")).pack(anchor="w")
        bar = ttk.Frame(f)
        bar.pack(fill="x", pady=(8, 2))
        ttk.Label(bar, text="Chemin :").pack(side="left", anchor="n", pady=(3, 0))
        self.routes = routes_vers(app, rid)
        bb = ttk.Frame(bar)
        bb.pack(side="right", anchor="n")
        self.btn = ttk.Button(bb, text="Ping", command=self.ping)
        self.btn.pack(fill="x")
        mb = ttk.Menubutton(bb, text="Autres chemins")
        mnu = tk.Menu(mb, tearoff=0)
        for r, why in self.routes:
            mnu.add_command(label=f"{' > '.join(r)}   ({why})", command=lambda r=r: self.poser(r))
        mb.configure(menu=mnu)
        mb.pack(fill="x", pady=(4, 0))
        # un répéteur par ligne, avec son nom : rien ne dépasse de la fenêtre
        self.champ = tk.Text(bar, height=3, width=30, wrap="none", font=(MONO_FONT, 9), undo=True)
        self.champ.pack(side="left", fill="x", expand=True, padx=6)
        Tooltip(self.champ, "Répéteurs à traverser, de toi vers lui, un par ligne (le retour prend le même chemin).\n"
                            "Clic sur un nom : sa fiche. "
                            "Tu peux écrire ton propre chemin : les identifiants suffisent, ex. e409 > addb.")
        self.champ.bind("<<Modified>>", self.champ_change)
        self.champ.bind("<FocusOut>", lambda e: self.poser(self.lire_route()))      # ajoute les noms
        inf = ttk.Frame(f)
        inf.pack(fill="x")
        self.info = ttk.Label(inf, foreground="#777", justify="left", wraplength=ech(560))
        self.info.pack(side="left")
        self.lien = tk.Label(inf, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        self.lien.bind("<Button-1>", lambda e: self.voir_paquets())
        Tooltip(self.lien, "Ouvre la fenêtre des paquets radio avec seulement les paquets arrivés par ce chemin.")
        bot = ttk.Frame(f)
        bot.pack(side="bottom", fill="x", pady=(8, 0))
        ttk.Button(bot, text="Fermer", command=w.destroy).pack(side="right")
        ttk.Label(bot, foreground="#888", text="SNR : plus il est haut, mieux c'est ; vers -10 à -20 dB, la "
                                               "liaison est à la limite.").pack(side="left")
        fr = ttk.Frame(f)
        fr.pack(fill="both", expand=True, pady=(6, 0))
        self.txt = tk.Text(fr, wrap="word", font=(MONO_FONT, 9), state="disabled", height=10)
        sb = ttk.Scrollbar(fr, command=self.txt.yview)
        sb.pack(side="right", fill="y")
        self.txt.configure(yscrollcommand=sb.set)
        self.txt.pack(side="left", fill="both", expand=True)
        for tag, col in (("ok", "#1a7f37"), ("err", "#c62828")):
            self.txt.tag_configure(tag, foreground=col)
        self.poser(self.routes[0][0])
        self.ping()

    def nom(self, h):
        if self.rid.startswith(h):
            return self.name
        ns = self.app.worker.nb.names_for(h)
        return " / ".join(ns[:2]) + (" …" if len(ns) > 2 else "") if ns else f"‹{h}›"

    def poser(self, ids):
        """Écrit le chemin dans le champ : « identifiant  nom », un répéteur par ligne."""
        if not ids:                                      # chemin non valable : laissé tel quel
            return
        t = "\n".join(h if self.nom(h).startswith("‹") else f"{h}  {re.sub('[>,]+', ' ', self.nom(h)).strip()}"
                      for h in ids)
        if t != self.champ.get("1.0", "end").strip():
            self.champ.delete("1.0", "end")
            self.champ.insert("1.0", t)
        self.show_route()

    def lier_noms(self):
        """Noms du champ cliquables : fiche du répéteur (l'identifiant devant reste modifiable)."""
        for tag in self.champ.tag_names():
            if tag.startswith("fiche"):
                self.champ.tag_delete(tag)
        for i, ligne in enumerate(self.champ.get("1.0", "end-1c").split("\n"), 1):
            m = re.match(r"\s*([0-9a-fA-F]{2}|[0-9a-fA-F]{4})\s+(?![0-9a-fA-F\s]+$)([^\s>,][^>,]*?)\s*$", ligne)
            if not m:
                continue
            tag = f"fiche{i}"
            self.champ.tag_add(tag, f"{i}.{m.start(2)}", f"{i}.{m.end(2)}")
            self.champ.tag_configure(tag, foreground="#0645ad", underline=True)
            self.champ.tag_bind(tag, "<Button-1>", lambda e, h=m.group(1).lower(): (self.fiche(h), "break")[1])
            self.champ.tag_bind(tag, "<Enter>", lambda e: self.champ.configure(cursor="hand2"))
            self.champ.tag_bind(tag, "<Leave>", lambda e: self.champ.configure(cursor="xterm"))

    def fiche(self, h):
        """Fiche du répéteur ; plusieurs nœuds avec cet identifiant : un menu pour choisir."""
        nodes = self.app.worker.nb.snapshot()[0]
        pre = self.rid if self.rid.startswith(h) else h      # la cible : sa clé complète est connue
        cands = [(k, n.get("nom") or k[:12]) for k, n in nodes.items() if (n.get("cle") or "").startswith(pre)]
        if len(cands) <= 1:
            NodeInfoWindow(self.app, cands[0][0] if cands else None, h)
            return
        mnu = tk.Menu(self.win, tearoff=0)
        for k, nom in sorted(cands, key=lambda c: self.app.worker.nb.rang(nodes[c[0]])):
            mnu.add_command(label=nom, command=lambda k=k: NodeInfoWindow(self.app, k, h))
        mnu.tk_popup(self.win.winfo_pointerx(), self.win.winfo_pointery())

    def champ_change(self, _e=None):
        if self.champ.edit_modified():
            self.champ.edit_modified(False)
            self.show_route()

    def lire_route(self):
        """Texte du champ → liste d'identifiants (les noms sont ignorés), ou None s'il n'est pas valable."""
        t = self.champ.get("1.0", "end").strip().lower()
        if re.search(r"[>,\n]", t):
            ids = [x.split()[0] for x in re.split(r"[>,\n]+", t) if x.strip()]
        else:
            ids = t.split()
            if len(ids) > 1 and any(re.fullmatch(r"[0-9a-f]{2}|[0-9a-f]{4}", x) is None for x in ids):
                ids = ids[:1]                            # un seul répéteur, suivi de son nom
        if not 1 <= len(ids) <= 10 or len({len(x) for x in ids}) != 1 or len(ids[0]) not in (2, 4) \
                or any(re.fullmatch(r"[0-9a-f]+", x) is None for x in ids):
            return None
        return ids

    def show_route(self):
        self.champ.configure(height=max(1, min(10, int(self.champ.index("end-1c").split(".")[0]))))
        self.lier_noms()
        ids = self.lire_route()
        self.lien.pack_forget()
        if not ids:
            self.info.configure(foreground="#c62828", text="Chemin non valable : identifiants de 2 ou 4 caractères "
                                                           "(tous pareils), 10 au plus, ex. e409 > addb")
            return
        why = next((e for r, e in self.routes if r == ids), "chemin écrit à la main")
        vu = why.startswith("chemin entendu")            # compté dans les paquets radio : cliquable
        self.info.configure(foreground="#777", text=f"{len(ids)} répéteur(s) à l'aller — {'' if vu else why}")
        if vu:
            self.lien.configure(text=why)
            self.lien.pack(side="left")

    def voir_paquets(self):
        """Fenêtre des paquets radio, limitée à ceux arrivés par le chemin affiché."""
        ids = self.lire_route()
        if ids:
            self.app.open_radio()
            self.app.radio_win.filtrer_chemin(self.rid, ids, " > ".join(self.nom(h) for h in ids))

    def say(self, text, tag=None):
        self.txt.configure(state="normal")
        self.txt.insert("end", text + "\n", tag or ())
        self.txt.configure(state="disabled")
        self.txt.see("end")

    def ping(self):
        ids = self.lire_route()
        if not ids or str(self.btn.cget("state")) == "disabled":
            return
        if not self.app.connected:
            self.say("Compagnon non connecté.", "err")
            return
        self.poser(ids)
        self.btn.configure(state="disabled")
        self.say(f"{datetime.datetime.now():%d/%m/%Y %H:%M:%S}  ping par {' > '.join(ids)}…")
        fut = self.app.worker.submit(self.app.worker.trace(ids))
        fut.add_done_callback(lambda f: self.app.ui_queue.put(("call", {"fn": lambda: self.fini(f, ids)})))

    def fini(self, fut, ids):
        if not self.win.winfo_exists():
            return
        self.btn.configure(state="normal")
        try:
            res = fut.result()
        except Exception as e:
            log.info("Ping %s : %s", self.name, e)
            self.say(f"  Échec : {e}\n", "err")
            return
        if res is None:
            log.info("Ping %s par %s : pas de réponse", self.name, ">".join(ids))
            self.say("  Pas de réponse. Causes possibles : hors de portée, paquet perdu (réessaie), un répéteur du "
                     "chemin éteint ou son relais désactivé, ou un firmware trop ancien (avant la 1.11).\n", "err")
            return
        nodes = res["path"]
        self.say(f"  Réponse en {res['ms'] / 1000:.1f} s".replace(".", ","), "ok")
        for i, n in enumerate(nodes):
            de = "toi" if i == 0 else self.nom(nodes[i - 1]["hash"])
            vers = self.nom(n["hash"]) if n.get("hash") else "toi"
            sens = "aller " if i < len(ids) else "retour"
            self.say(f"  {sens}  {de} → {vers} : SNR {n['snr']:g} dB")
        self.say("")
        log.info("Ping %s par %s : %d ms, SNR %s", self.name, ">".join(ids), res["ms"],
                 " / ".join(f"{n['snr']:g}" for n in nodes))


class PacketWindow:
    """Détail d'un paquet radio ; `copies` : les autres réceptions du même message (autres chemins)."""

    def __init__(self, app, r, copies=()):
        self.app, self.r, self.copies = app, r, copies
        wkey = ("paquet", r["n"], r["heure"])
        self.win = reuse_window(app, wkey)
        if self.win:
            return
        d = self.win = tk.Toplevel(app.root)
        register_window(app, wkey, d)
        d.title(f"TiltoCore — paquet #{r['n']} — {r['type_nom'][1]}")
        d.geometry(taille(760, 520))
        bf = ttk.Frame(d)
        bf.pack(side="bottom", fill="x")
        ttk.Button(bf, text="Copier le paquet brut",
                   command=lambda: (d.clipboard_clear(), d.clipboard_append(r["brut"]))).pack(side="left", padx=6,
                                                                                            pady=6)
        ttk.Button(bf, text="Fermer", command=d.destroy).pack(side="right", padx=6, pady=6)
        self.btn_reg = ttk.Button(bf, text="Essayer un nom de région…", command=self.try_region)
        self.txt = tk.Text(d, wrap="word", font=(MONO_FONT, 9))
        self.txt.pack(fill="both", expand=True)
        self.fill()

    def fill(self):
        r, w = self.r, self.app.worker
        rl = w.radio
        reg = region_paquet(w, r)
        if reg == "?":
            self.btn_reg.pack(side="left", pady=6)
        else:
            self.btn_reg.pack_forget()
        mine = r.get("de") and r["de"] == w.my_name
        lines = [f"Reçu le      : {r['heure']:%d/%m/%Y %H:%M:%S}",
                 f"Type         : {r['type_nom'][0]} — {r['type_nom'][1]}",
                 f"Route        : {r['route']}",
                 "Région       : " + ("aucune (envoyé sans région)" if not reg else
                                      f"inconnue (code {r['champs']['transport_code'][:4]}, aucun nom connu ne correspond)"
                                      if reg == "?" else f"{reg}  (mise par l'émetteur)"),
                 f"Réception    : SNR {r['snr']} dB, RSSI {r['rssi']} dBm, {r['taille']} octets",
                 f"Décodage     : {'↩ TON message, relayé — ' if mine else ''}{r['decodage']}",
                 f"Sauts        : {r['sauts']} (identifiants de {r['hash_size']} octet(s))"]
        for i, h in enumerate(r["chemin"], 1):
            lines.append(f"   {i:2d}. {rl.names(h)}")
        if len(self.copies) > 1:
            lines += ["", f"Message capté {len(self.copies)} fois (copies relayées) :"]
            for c in self.copies:
                lines.append(f"   #{c['n']}  {c['heure']:%H:%M:%S}  SNR {c['snr']} dB  "
                             f"{' > '.join(c['chemin']) or 'direct'}" + ("   <- ce paquet" if c is r else ""))
        lines += ["", "Champs :"]
        for k, v in sorted(r["champs"].items()):
            if k not in ("scope", "scope_matches"):      # remplacés par la ligne « Région »
                lines.append(f"   {k:18s} {v}")
        lines += ["", "Paquet brut (hex) :", r["brut"]]
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        for t in self.txt.tag_names():
            if t.startswith("lien"):
                self.txt.tag_delete(t)
        self.txt.insert("1.0", "\n".join(lines))
        try:
            liens_fiches(self.app, self.txt)      # noms, clés → fiche ; positions → carte
        except Exception:
            log.exception("Liens du paquet")
        self.txt.configure(state="disabled")

    def try_region(self):
        """Région inconnue : essayer un nom ; s'il correspond, il est retenu pour les prochains paquets."""
        nom = simpledialog.askstring("TiltoCore — région", "Nom de région à essayer (ex. be-wal) :", parent=self.win)
        nom = (nom or "").strip().lstrip("#")
        if not nom:
            return
        ok = next((n for n in (nom, nom.lower()) if region_correspond(n, self.r)), None)
        if not ok:
            messagebox.showinfo("TiltoCore", f"Ce n'est pas « {nom} » : le code ne correspond pas.", parent=self.win)
            return
        add_region_names([ok], force=True)
        self.fill()


class RadioWindow:
    """Paquets radio reçus par le module, en direct, avec leur type et leur décodage."""

    def __init__(self, app):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — paquets radio reçus")
        w.geometry(taille(1150, 560))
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
        self.btn_clear = ttk.Button(bar, text="Effacer", command=self.clear)
        self.btn_clear.pack(side="left")
        self.count_var = tk.StringVar()
        ttk.Label(bar, textvariable=self.count_var, foreground="#777").pack(side="right")
        # filtre par chemin (ouvert depuis la fenêtre Ping) : bandeau, avec un bouton pour tout revoir
        self.chemin = None                       # (clé ou ID du répéteur, (ids de moi vers lui))
        self.bandeau = tk.Frame(w, bg="#fff3cd")
        ttk.Button(self.bandeau, text="Tout afficher", command=self.tout_afficher).pack(side="right", padx=8, pady=4)
        self.bandeau_txt = tk.Label(self.bandeau, bg="#fff3cd", fg="#7a4b00", justify="left", anchor="w",
                                    font=(UI_FONT, 9), wraplength=ech(950))
        self.bandeau_txt.pack(side="left", fill="x", expand=True, padx=8, pady=4)

        fr = self.cadre = ttk.Frame(w, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("n", "#", 50), ("h", "Heure", 100), ("t", "Type", 150), ("r", "Route", 95), ("reg", "Région", 60), ("s", "Sauts", 45),
                ("snr", "SNR", 50), ("rssi", "RSSI", 50), ("o", "Octets", 50), ("d", "Décodage", 560))
        t = self.tree = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, width in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=ech(width), anchor="w", stretch=(cid == "d"))
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sbx = ttk.Scrollbar(fr, orient="horizontal", command=t.xview)
        sbx.pack(side="bottom", fill="x")
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        t.pack(side="left", fill="both", expand=True)
        t.configure(yscrollcommand=sb.set, xscrollcommand=sbx.set)
        t.bind("<Shift-MouseWheel>", lambda e: (t.xview_scroll(-1 if e.delta > 0 else 1, "units"), "break")[1])
        self.larg = 0                            # largeur du plus long décodage affiché
        for typ, color in ((4, "#1a6e1a"), (5, "#1d4fa0"), (2, "#7a2a9a"), (0, "#8a5a00"), (1, "#8a5a00"),
                           (3, "#777777"), (8, "#777777"), (9, "#a02020"), (7, "#8a5a00")):
            t.tag_configure(f"t{typ}", foreground=color)
        t.bind("<Double-1>", self.details)
        bas = ttk.Label(w, foreground="#888", padding=(8, 0, 8, 6), justify="left", text=(
            "Tous les paquets captés par ton compagnon (y compris les copies relayées). Seuls les canaux connus "
            "sont déchiffrés ; les messages privés restent chiffrés. Double-clic : détail complet et "
            "paquet brut. Durée de conservation : Réglages > Archives."))
        bas.pack(fill="x")
        bas.bind("<Configure>", lambda e: bas.configure(wraplength=max(200, e.width - 20)))    # à la ligne, jamais coupée
        self.recs = {}
        self.reload()

    def filtrer_chemin(self, rid, ids, noms):
        """Seulement les paquets arrivés par ce chemin (de moi vers le répéteur `rid`)."""
        self.chemin = (rid.lower(), tuple(ids))
        self.ftype.set("tous")
        self.ftext.set("")
        self.pause.set(False)
        self.bandeau_txt.configure(text=f"Seulement les paquets arrivés par ce chemin (de toi vers lui) : {noms}")
        self.bandeau.pack(fill="x", padx=8, pady=(0, 6), before=self.cadre)
        self.btn_clear.configure(state="disabled")       # « Effacer » viderait TOUT le journal, pas que ceux-ci
        self.reload()

    def tout_afficher(self):
        self.chemin = None
        self.bandeau.pack_forget()
        self.btn_clear.configure(state="normal")
        self.reload()

    def match(self, r):
        if self.chemin and route_du_paquet(r, self.chemin[0]) != self.chemin[1]:
            return False
        f = self.ftype.get()
        if f != "tous" and not f.startswith(r["type_nom"][0] + " "):
            return False
        q = self.ftext.get().strip().lower()
        return not q or q in r["decodage"].lower() or q in " ".join(r["chemin"]).lower()

    def decodage(self, r):
        mine = r.get("de") and r["de"] == self.app.worker.my_name
        return ("↩ TON message, relayé — " if mine else "") + r["decodage"]

    def row(self, r):
        return (r["n"], r["heure"].strftime("%d/%m %H:%M:%S" if self.chemin else "%H:%M:%S"), r["type_nom"][1], r["route"], region_paquet(self.app.worker, r),
                r["sauts"],
                "" if r["snr"] is None else f"{r['snr']:g}", "" if r["rssi"] is None else r["rssi"],
                r["taille"], self.decodage(r))

    def elargir(self, textes):
        """Colonne « Décodage » assez large pour le plus long texte : l'ascenseur horizontal donne accès au reste."""
        from tkinter import font as tkfont
        try:
            police = tkfont.nametofont(ttk.Style().lookup("Treeview", "font") or "TkDefaultFont")
        except tk.TclError:
            police = tkfont.nametofont("TkDefaultFont")
        longs = sorted(textes, key=len, reverse=True)[:10]
        larg = min(4000, max((police.measure(x) + 20 for x in longs), default=0))
        if larg > self.larg:
            self.larg = larg
            self.tree.column("d", minwidth=larg, width=max(larg, self.tree.column("d", "width")))

    def add(self, r):
        if self.pause.get() or not self.match(r):
            self.update_count()
            return
        at_end = self.tree.yview()[1] >= 0.999
        iid = str(r["n"])
        self.recs[iid] = r
        if self.tree.exists(iid):                # déjà affiché (fenêtre ouverte pendant son arrivée)
            self.tree.item(iid, values=self.row(r))
            return
        self.tree.insert("", "end", iid=iid, values=self.row(r), tags=(f"t{r['type']}",))
        self.elargir([self.decodage(r)])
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
        self.elargir([self.decodage(r) for r in self.recs.values()])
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
        PacketWindow(self.app, r)

    def close(self):
        self.app.radio_win = None
        self.win.destroy()
