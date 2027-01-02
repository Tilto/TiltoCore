"""TiltoCore — Localités (table UN/LOCODE hors ligne) : d'après le nom PAYS-CODE-… et la position GPS ; générateur de nom.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ---------------------------------------------------------------- localités (UN/LOCODE, hors ligne)
LOCALITES = None
LIEU_CODE_RX = re.compile(r"(?<![A-Za-z0-9])([A-Za-z]{2})-([A-Za-z0-9]{3})(?=[-_.\s)\]]|$)")
PAYS = {"BE": "Belgique", "NL": "Pays-Bas", "LU": "Luxembourg", "FR": "France", "DE": "Allemagne"}


def sync_localites(cfg, timeout=20):
    """Table des localités : reprise sur GitHub seulement si elle y a changé (ou si elle manque ici). Renvoie
    "à jour", "mise à jour", ou None sans accès."""
    global LOCALITES
    import gzip
    dest = os.path.join(APP_DIR, "localites.json.gz")
    la = os.path.exists(dest)
    ent = {"User-Agent": "TiltoCore"}
    if la and cfg.get("localites_etag"):
        ent["If-None-Match"] = cfg["localites_etag"]
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{app_repo()}/main/localites.json.gz", headers=ent)
        with urllib.request.urlopen(req, timeout=timeout) as r:
            data, etag = r.read(), r.headers.get("ETag") or ""
        json.loads(gzip.decompress(data).decode("utf-8"))        # abîmée : erreur, la table actuelle est gardée
        pareil = False
        if la:
            with open(dest, "rb") as f:
                pareil = f.read() == data
        if not pareil:
            ecrire_octets(dest, data)
            LOCALITES = None
            log.info("Table des localités mise à jour depuis GitHub (%d octets)", len(data))
        cfg["localites_etag"] = etag
        return "à jour" if pareil else "mise à jour"
    except urllib.error.HTTPError as e:
        if e.code == 304:
            return "à jour"
        log.info("Table des localités (GitHub) : %s", e)
    except Exception as e:
        log.info("Table des localités (GitHub) : %s", e)
    return None


def localites():
    """Table des localités (UN/LOCODE : Belgique, Pays-Bas, Luxembourg, France, régions voisines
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

# ---------------------------------------------------------------- générateur de nom (règle de https://tchiniss.net/nommage.html)
NOM_SUFFIXE = ".tchs.be"
NOM_MAX, NOM_MAX_POS = 31, 23                    # octets d'un nom dans une annonce ; 23 si elle contient la position
NOM_INTERDITS = "[]\\:,?*"                       # refusés par MeshCore (« set name »)
NOM_BRIDGES = (("Aucun", ""), ("Bridge 433 (ajoute -B4)", "B4"), ("Bridge 868 (ajoute -B8)", "B8"))
NOM_PAYS = (
    ("", "Aucun"),
    ("BE", "Belgique"), ("FR", "France"), ("NL", "Pays-Bas"), ("DE", "Allemagne"), ("LU", "Luxembourg"), ("GB", "Royaume-Uni"),
    ("IE", "Irlande"), ("ES", "Espagne"), ("PT", "Portugal"), ("IT", "Italie"), ("CH", "Suisse"), ("AT", "Autriche"),
    ("DK", "Danemark"), ("SE", "Suède"), ("NO", "Norvège"), ("FI", "Finlande"), ("PL", "Pologne"), ("CZ", "Tchéquie"),
    ("SK", "Slovaquie"), ("HU", "Hongrie"), ("RO", "Roumanie"), ("BG", "Bulgarie"), ("GR", "Grèce"), ("HR", "Croatie"),
    ("SI", "Slovénie"), ("EE", "Estonie"), ("LV", "Lettonie"), ("LT", "Lituanie"), ("MT", "Malte"), ("CY", "Chypre"),
    ("IS", "Islande"), ("LI", "Liechtenstein"), ("MC", "Monaco"), ("AD", "Andorre"), ("SM", "Saint-Marin"), ("VA", "Vatican"),
    ("US", "États-Unis"), ("CA", "Canada"), ("AU", "Australie"), ("JP", "Japon"))


def nom_cle(s):
    """Pour chercher sans tenir compte des accents, majuscules, tirets et espaces."""
    import unicodedata
    return "".join(c for c in unicodedata.normalize("NFD", str(s or "").lower()) if c.isalnum())


def nom_octets(t):
    return len(str(t).encode("utf-8", "replace"))


def nom_drapeau(code):
    return "".join(chr(0x1F1E6 + ord(c) - 65) for c in code.upper())


def nom_propre(t):
    """Texte tapé, sans espaces autour ni caractères refusés par MeshCore ; un emoji tapé sous Windows peut arriver en deux
    moitiés, recollées ici."""
    t = str(t or "").encode("utf-16-le", "surrogatepass").decode("utf-16-le", "ignore")
    return "".join(c for c in t if c not in NOM_INTERDITS and c >= " ").strip()


def nom_coupe(t, n):
    """Début du texte tenant dans n octets, sans couper un caractère."""
    while nom_octets(t) > n:
        t = t[:-1]
    return t


NOM_LISTES_COMPLETES = ("BE", "NL", "LU", "FR")   # Allemagne : seulement les régions voisines


def nom_repeteur(code, libre, bridge="", tchs=True, pays="BE"):
    """(nom, partie libre gardée, octets disponibles pour elle) : {pays}-{commune}-{libre}[-B4|-B8][.tchs.be]"""
    fin = (f"-{bridge}" if bridge else "") + (NOM_SUFFIXE if tchs else "")
    reste = NOM_MAX - nom_octets(f"{pays}-{code}-{fin}")
    libre = nom_coupe(nom_propre(libre), reste).strip()
    return f"{pays}-{code}-{libre}{fin}", libre, reste


def nom_compagnon(pays, pseudo, tchs=True):
    """(nom, pseudo gardé, octets disponibles pour lui) : [{drapeau}]{pseudo}[.tchs.be]"""
    dr, fin = nom_drapeau(pays), NOM_SUFFIXE if tchs else ""
    reste = NOM_MAX - nom_octets(dr + fin)
    pseudo = nom_coupe(nom_propre(pseudo), reste).strip()
    return f"{dr}{pseudo}{fin}", pseudo, reste


def nom_lire(nom):
    """Décompose un nom existant, même s'il ne suit pas tout à fait la règle : {"code", "libre", "bridge", "pays", "tchs"} ;
    ce qui n'est pas reconnu reste dans "libre". {} si le nom est vide."""
    t = nom_propre(nom)
    if not t:
        return {}
    r = {"code": "", "bridge": "", "pays": ""}
    b = re.sub(r"[-_. ]?tchs\.be$", "", t, flags=re.I)
    r["tchs"] = b != t
    m = re.match("[\U0001F1E6-\U0001F1FF]{2}", b)
    if m:
        r["pays"], b = "".join(chr(ord(c) - 0x1F1E6 + 65) for c in m.group()), b[m.end():]
    m = re.match(r"([A-Z]{2})-([A-Z0-9]{3})(?:-|$)", b, re.I)
    if m and m.group(1).upper() in {c for c, _n in NOM_PAYS}:
        r["pays"], r["code"], b = m.group(1).upper(), m.group(2).upper(), b[m.end():]
    m = re.search(r"(?:^|-)(B[48])$", b, re.I)
    if m and r["code"]:
        r["bridge"], b = m.group(1).upper(), b[:m.start()]
    r["libre"] = b.strip()
    return r


def nom_communes(pays="BE"):
    """[(nom, code)] des communes d'un pays, par ordre alphabétique ; liste vide si TiltoCore n'a pas celles de ce pays."""
    return sorted(((v[0], k[3:]) for k, v in localites()[0].items() if k.startswith(pays + "-")),
                  key=lambda x: (nom_cle(x[0]), x[1]))


def nom_commune_proche(lat, lon):
    """(nom, code, km, pays) de la commune la plus proche, ou None."""
    try:
        ici = float(lat), float(lon)
    except (TypeError, ValueError):
        return None
    if not any(ici):
        return None
    pts = [(distance_km(ici, v[1:]), v[0], k[3:], k[:2]) for k, v in localites()[0].items()
           if v[1] is not None and abs(v[1] - ici[0]) < 0.4 and abs(v[2] - ici[1]) < 0.6]
    km, nm, code, cc = min(pts, default=(999, "", "", ""))
    return (nm, code, km, cc) if km < 30 else None


def nom_pays_defaut(app):
    """Pays de « Région du programme » (Réglages > MeshCore) : be-wal -> BE ; bx, eu… : Belgique."""
    r = str(app.cfg.get("region_attendue") or "").strip().lstrip("#").lower()[:2].upper()
    r = "GB" if r == "UK" else r
    return r if r and r in {c for c, _n in NOM_PAYS} else "BE"


def ma_pos(app):
    """(lat, lon) de référence (compagnon ou voisins directs), ou None."""
    try:
        nodes, direct = app.worker.nb.snapshot()[:2]
        return reference_position(app, nodes, direct)[0]
    except Exception:
        return None


class NomWindow:
    """Générateur de nom. utiliser(nom) : bouton « Utiliser ce nom » ; sans lui, seulement « Copier »."""

    def __init__(self, app, parent=None, typ="repeteur", actuel="", utiliser=None, pos=None):
        old = app.__dict__.get("nom_win")
        try:
            if old is not None and old.win.winfo_exists():
                old.win.destroy()
        except tk.TclError:
            pass
        app.nom_win = self
        self.app, self.utiliser, self.parent, self.actuel = app, utiliser, parent or app.root, actuel
        lu = nom_lire(actuel)
        # un nom déjà choisi répond à la question ; sinon la dernière réponse, sinon elle est posée (rien de coché)
        rep = ("oui" if lu["tchs"] else "non") if lu.get("tchs") or lu.get("code") or lu.get("pays") else \
            app.cfg.get("nom_tchiniss") or ""
        w = self.win = tk.Toplevel(self.parent)
        w.title("TiltoCore — générateur de nom")
        w.transient(self.parent)
        w.resizable(False, False)
        corps = corps_defilant(w)
        f = ttk.Frame(corps, padding=12)
        f.pack(fill="both", expand=True)
        self.typ = tk.StringVar(value=typ)
        tf = ttk.Frame(f)
        tf.grid(row=0, column=0, columnspan=2, sticky="w")
        for v, t in (("repeteur", "Nom de répéteur"), ("compagnon", "Nom de compagnon")):
            ttk.Radiobutton(tf, text=t, value=v, variable=self.typ, command=self.maj).pack(side="left", padx=(0, 14))
        self.fmt = ttk.Label(f, foreground="#666")
        self.fmt.grid(row=1, column=0, columnspan=2, sticky="w", pady=(4, 8))
        if lu:
            ttk.Label(tf, text=f"Nom actuel : {actuel}", foreground="#666").pack(side="left", padx=(6, 0))

        rf = self.rf = ttk.Frame(f)
        cc = lu.get("pays") if lu.get("code") else ""
        self.pays_r = ttk.Combobox(rf, values=[f"{n} ({c})" for c, n in NOM_PAYS[1:]], state="readonly", width=26)
        ttk.Label(rf, text="Pays :").grid(row=0, column=0, sticky="w", pady=(0, 6))
        self.pays_r.current(self.rang_pays(cc or nom_pays_defaut(app)) - 1)
        self.pays_r.grid(row=0, column=1, sticky="w", padx=(6, 0), pady=(0, 6))
        self.pays_r.bind("<<ComboboxSelected>>", lambda e: self.change_pays())
        ttk.Label(rf, text="Commune :").grid(row=1, column=0, sticky="w")
        self.rech = tk.StringVar()
        self.ent_rech = ttk.Entry(rf, textvariable=self.rech, width=44)
        self.ent_rech.grid(row=1, column=1, sticky="we", padx=(6, 0))
        lf = ttk.Frame(rf)
        lf.grid(row=2, column=1, sticky="we", padx=(6, 0), pady=(2, 0))
        self.lst = tk.Listbox(lf, height=7, exportselection=False)
        sb = ttk.Scrollbar(lf, command=self.lst.yview)
        self.lst.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.lst.pack(side="left", fill="both", expand=True)
        self.lbl_com = ttk.Label(rf)
        self.lbl_com.grid(row=3, column=1, sticky="w", padx=(6, 0), pady=(2, 0))
        self.pr = nom_commune_proche(*pos) if pos else None
        if self.pr:
            ttk.Button(rf, text=f"La plus proche : {self.pr[0]} ({self.pr[3]}-{self.pr[1]})",
                       command=lambda: self.choisir(self.pr[1], self.pr[3])).grid(
                row=4, column=1, sticky="w", padx=(6, 0), pady=(2, 0))
        ttk.Label(rf, text="Partie libre :").grid(row=5, column=0, sticky="w", pady=(8, 0))
        self.libre = tk.StringVar(value=lu.get("libre", ""))
        self.ent_libre = ttk.Entry(rf, textvariable=self.libre, width=44)
        self.ent_libre.grid(row=5, column=1, sticky="we", padx=(6, 0), pady=(8, 0))
        ttk.Label(rf, text="Pseudo, quartier, lieu", foreground="#666").grid(row=6, column=1, sticky="w", padx=(6, 0))
        self.lbl_libre = ttk.Label(rf, foreground="#666")
        self.lbl_libre.grid(row=7, column=1, sticky="w", padx=(6, 0))
        ttk.Label(rf, text="Bridge :").grid(row=8, column=0, sticky="w", pady=(8, 0))
        self.bridge = ttk.Combobox(rf, values=[b[0] for b in NOM_BRIDGES], state="readonly", width=26)
        self.bridge.current(next((i for i, b in enumerate(NOM_BRIDGES) if b[1] == lu.get("bridge", "")), 0))
        self.bridge.grid(row=8, column=1, sticky="w", padx=(6, 0), pady=(8, 0))
        self.bridge.bind("<<ComboboxSelected>>", lambda e: self.maj())

        cf = self.cf = ttk.Frame(f)
        ttk.Label(cf, text="Pays :").grid(row=0, column=0, sticky="w")
        self.pays = ttk.Combobox(cf, values=[f"{n} ({c})" if c else f"{n} (pas de drapeau)" for c, n in NOM_PAYS],
                                 state="readonly", width=26)
        # ancien nom de compagnon sans drapeau : « Aucun » ; nouveau nom : pays des réglages
        self.pays.current(self.rang_pays(lu["pays"] if lu else nom_pays_defaut(app)))
        self.pays.grid(row=0, column=1, sticky="w", padx=(6, 0))
        self.pays.bind("<<ComboboxSelected>>", lambda e: self.maj())
        ttk.Label(cf, text="Pseudo :").grid(row=1, column=0, sticky="w", pady=(8, 0))
        self.pseudo = tk.StringVar(value=lu.get("libre", ""))
        self.ent_pseudo = ttk.Entry(cf, textvariable=self.pseudo, width=44)
        self.ent_pseudo.grid(row=1, column=1, sticky="we", padx=(6, 0), pady=(8, 0))
        self.lbl_pseudo = ttk.Label(cf, foreground="#666")
        self.lbl_pseudo.grid(row=2, column=1, sticky="w", padx=(6, 0))

        qf = ttk.Frame(f)
        qf.grid(row=3, column=0, columnspan=2, sticky="w", pady=(12, 0))
        self.tchs = tk.StringVar(value=rep)
        ttk.Label(qf, text="Veux-tu participer au groupe").pack(side="left")
        web = tk.Label(qf, text="tchiniss.net", fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        web.pack(side="left")
        web.bind("<Button-1>", lambda e: app.open_url("https://tchiniss.net/"))
        ttk.Label(qf, text="?").pack(side="left", padx=(0, 10))
        for v, t in (("oui", "Oui (ajoute .tchs.be)"), ("non", "Non")):
            ttk.Radiobutton(qf, text=t, value=v, variable=self.tchs, command=self.maj).pack(side="left", padx=(0, 10))

        self.res = ttk.Label(f, font=(MONO_FONT, 13, "bold"))
        self.res.grid(row=4, column=0, columnspan=2, sticky="w", pady=(14, 0))
        self.info = ttk.Label(f, wraplength=ech(470), justify="left")
        self.info.grid(row=5, column=0, columnspan=2, sticky="w", pady=(2, 8))
        bf = ttk.Frame(f)
        bf.grid(row=6, column=0, columnspan=2, sticky="we")
        self.b_ok = None
        if utiliser:
            self.b_ok = ttk.Button(bf, text="Utiliser ce nom", command=self.ok, default="active")
            self.b_ok.pack(side="left", padx=(0, 6))
        self.b_cop = ttk.Button(bf, text="Copier", command=self.copier)
        self.b_cop.pack(side="left")
        ttk.Button(bf, text="Fermer", command=w.destroy).pack(side="right")

        self.communes, self.vues, self.code, self.nom = nom_communes(self.cc()), [], "", ""
        self.cles = [nom_cle(c[0]) for c in self.communes]
        self.lst.bind("<<ListboxSelect>>", lambda e: self.clic())
        self.ent_rech.bind("<Down>", lambda e: self.bouge(1))
        self.ent_rech.bind("<Up>", lambda e: self.bouge(-1))
        for v in (self.libre, self.pseudo):
            v.trace_add("write", lambda *a: self.maj())
        self.filtrer()
        self.rech.trace_add("write", lambda *a: self.filtrer())
        if lu.get("code"):
            self.choisir(lu["code"])
            if not self.code and self.cc() not in NOM_LISTES_COMPLETES:
                self.rech.set(lu["code"])        # code hors de la liste : gardé tel quel
        self.maj()
        (self.ent_rech if self.typ.get() == "repeteur" else self.ent_pseudo).focus_set()

    # -------------------------------------------------------- pays, commune
    @staticmethod
    def rang_pays(cc):
        return next((i for i, p in enumerate(NOM_PAYS) if p[0] == cc), 0)

    def cc(self):
        """Pays choisi pour un répéteur."""
        return NOM_PAYS[self.pays_r.current() + 1][0]

    def change_pays(self):
        self.communes, self.code = nom_communes(self.cc()), ""
        self.cles = [nom_cle(c[0]) for c in self.communes]
        self.rech.set("")
        self.filtrer()

    def filtrer(self):
        q = nom_cle(self.rech.get().strip())
        if q:                                    # d'abord les noms qui commencent par ce texte
            deb, reste = [], []
            for c, k in zip(self.communes, self.cles):
                if k.startswith(q) or c[1].lower() == q:
                    deb.append(c)
                elif q in k or q in c[1].lower():
                    reste.append(c)
            self.vues = deb + reste
        else:
            self.vues = self.communes
        self.lst.delete(0, "end")
        self.lst.insert("end", *[f"{n} ({c})" for n, c in self.vues])
        i = next((i for i, c in enumerate(self.vues) if c[1] == self.code), None)
        if i is None:                            # code tapé en majuscules, ou une seule commune trouvée
            t = self.rech.get().strip()
            i = next((i for i, c in enumerate(self.vues) if c[1] == t), 0 if len(self.vues) == 1 else None)
        if i is not None:
            self.lst.selection_set(i)
            self.lst.see(i)
        self.clic()

    def clic(self):
        s = self.lst.curselection()
        self.code = self.vues[s[0]][1] if s else ""
        t = self.rech.get().strip()
        if not s and self.cc() not in NOM_LISTES_COMPLETES and re.fullmatch(r"[A-Z0-9]{3}", t if self.vues else t.upper()):
            self.code = t.upper()                # pays sans liste complète : code tapé à la main (en majuscules)
        self.maj()

    def bouge(self, d):
        if self.vues:
            s = self.lst.curselection()
            i = max(0, min(len(self.vues) - 1, s[0] + d if s else 0))
            self.lst.selection_clear(0, "end")
            self.lst.selection_set(i)
            self.lst.see(i)
            self.clic()
        return "break"

    def choisir(self, code, pays=None):
        if pays and pays != self.cc():
            self.pays_r.current(self.rang_pays(pays) - 1)
            self.communes = nom_communes(pays)
            self.cles = [nom_cle(c[0]) for c in self.communes]
        self.code = code
        self.rech.set("")                        # refait la liste entière et y montre cette commune
        self.filtrer()

    # -------------------------------------------------------- résultat
    def maj(self):
        if not hasattr(self, "code"):
            return
        rep = self.typ.get() == "repeteur"
        (self.cf if rep else self.rf).grid_remove()
        (self.rf if rep else self.cf).grid(row=2, column=0, columnspan=2, sticky="we")
        oui = self.tchs.get() == "oui"
        fin = NOM_SUFFIXE if oui else ""
        self.fmt.configure(text="Format : " + (f"{self.cc()}-{{commune}}-{{libre}}" if rep else
                                              "{drapeau}{pseudo}" if self.pays.current() else "{pseudo}") + fin)
        if rep:
            br = NOM_BRIDGES[self.bridge.current()][1]
            brut = self.libre.get()
            nom, gard, reste = nom_repeteur(self.code or "???", brut, br, oui, self.cc())
            n = next((c[0] for c in self.communes if c[1] == self.code), "")
            self.lbl_com.configure(text=f"Code retenu : {self.code} ({n or 'tapé à la main'})" if self.code else
                                   "Choisis une commune dans la liste." if self.cc() in NOM_LISTES_COMPLETES else
                                   "Choisis une commune, ou tape son code UN/LOCODE (3 majuscules).",
                                   foreground="#2e7d32" if self.code else "#c05000")
            lbl, complet = self.lbl_libre, bool(self.code and gard)
        else:
            brut = self.pseudo.get()
            nom, gard, reste = nom_compagnon(NOM_PAYS[self.pays.current()][0], brut, oui)
            lbl, complet = self.lbl_pseudo, bool(gard)
        coupe = nom_propre(brut) != gard
        interdit = any(c in NOM_INTERDITS for c in brut)
        lbl.configure(text=f"{nom_octets(gard)} / {reste} octets" + (" : trop long, la fin est coupée" if coupe else "")
                      + (f" — caractères refusés par MeshCore : {' '.join(NOM_INTERDITS)}" if interdit else ""),
                      foreground="#c00000" if coupe or interdit else "#666")
        if not self.tchs.get():
            complet = False
        self.nom = nom if complet else ""
        self.res.configure(text=nom if gard else nom[:len(nom) - len(fin)] + "…" + fin,
                           foreground="#1a7f37" if complet else "#888")
        n = nom_octets(nom)
        txt, col = f"{n} / {NOM_MAX} octets", "#666"
        if not self.tchs.get():
            txt, col = "Réponds à la question ci-dessus pour terminer le nom.", "#c05000"
        if complet:
            pris = self.deja_pris(nom)
            if pris:
                txt, col = txt + f" — ATTENTION : ce nom est déjà porté par un autre nœud (clé {pris[:8]}…).", "#c00000"
            elif n > NOM_MAX_POS:
                txt, col = txt + (f" — au-delà de {NOM_MAX_POS} octets, il sera coupé (« {nom_coupe(nom, NOM_MAX_POS)} ») si "
                                  "le nœud annonce aussi sa position."), "#c05000"
        self.info.configure(text=txt, foreground=col)
        for b in (self.b_ok, self.b_cop):
            if b is not None:
                b.configure(state="normal" if complet else "disabled")

    def deja_pris(self, nom):
        """Clé d'un nœud connu qui porte déjà ce nom (pas celui qu'on est en train de renommer), ou ""."""
        try:
            nodes = self.app.worker.nb.snapshot()[0]
        except Exception:
            return ""
        return next((str(v.get("cle") or k) for k, v in nodes.items()
                     if (v.get("nom") or "").strip().lower() == nom.lower() and nom != self.actuel), "")

    def ok(self):
        nom = self.nom
        if nom:
            self.retenir()
            self.win.destroy()
            self.utiliser(nom)

    def retenir(self):
        """Garde la réponse sur tchiniss.net pour le prochain nom."""
        if self.app.cfg.get("nom_tchiniss") != self.tchs.get():
            self.app.cfg["nom_tchiniss"] = self.tchs.get()
            save_config(self.app.cfg)

    def copier(self):
        if self.nom:
            self.retenir()
            self.app.root.clipboard_clear()
            self.app.root.clipboard_append(self.nom)
            self.b_cop.configure(text="Copié !")
            self.win.after(1500, lambda: self.b_cop.winfo_exists() and self.b_cop.configure(text="Copier"))
