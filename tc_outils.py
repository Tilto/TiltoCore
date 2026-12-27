"""TiltoCore — fenêtre « Outils » : outils ponctuels (firmware du module…).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.12.6 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


class ToolsWindow:
    """Outils : un bouton par outil, avec une ligne d'explication. D'autres outils viendront s'ajouter ici."""

    TOOLS = [
        # (section, libellé du bouton, explication, fonction(app))
        ("Module", "Firmware du compagnon…",
         "Version installée, dernière version officielle, mise à jour par USB ou Bluetooth (DFU), "
         "bootloader OTAFIX.", lambda app: open_own_firmware(app)),
        ("Module", "Préparer un module…",
         "Module neuf ou à recycler branché en USB : détection, choix du rôle, du firmware et de la "
         "configuration, installation guidée (double RESET…) : le module est prêt à l'emploi.",
         lambda app: open_prepare(app)),
        ("Module", "Modules extraits…",
         "Configurations gardées sur ce PC : répéteurs lus en USB ou par la radio (à remettre dans un module), et "
         "compagnons.", lambda app: ExtraitsWindow.open(app)),
        ("Réseau", "Générateur de nom…",
         "Nom de répéteur ou de compagnon selon la règle du réseau (pays-commune-libre, .tchs.be en option), avec la "
         "recherche de la commune et le contrôle de la longueur.", lambda app: NomWindow(app, pos=ma_pos(app))),
    ]

    def __init__(self, app):
        if reuse_window(app, ("outils",)):
            return
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        register_window(app, ("outils",), w)
        w.title("TiltoCore — Outils")
        w.transient(app.root)
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        frames = {}
        for section, label, info, fn in self.TOOLS:
            lf = frames.get(section)
            if lf is None:
                lf = frames[section] = ttk.LabelFrame(f, text=f"  {section}  ", padding=8)
                lf.pack(fill="x", pady=(0, 8))
                lf.columnconfigure(1, weight=1)
            row = len(lf.grid_slaves()) // 2
            ttk.Button(lf, text=label, width=24, command=lambda fn=fn: self.launch(fn)).grid(
                row=row, column=0, sticky="w", pady=2)
            ttk.Label(lf, text=info, foreground="#555", wraplength=ech(380), justify="left").grid(
                row=row, column=1, sticky="w", padx=(10, 0))
        ttk.Button(f, text="Fermer", command=w.destroy).pack(side="right")
        w.bind("<Escape>", lambda e: w.destroy())

    def launch(self, fn):
        """Ferme la fenêtre Outils, puis ouvre l'outil choisi (dans cet ordre : l'outil reste devant)."""
        self.win.destroy()
        self.app.root.update_idletasks()
        fn(self.app)


# ---------------------------------------------------------------- modèles « Canaux et contacts »
CANAUX_FILE = os.path.join(APP_DIR, "modeles_canaux.json")              # commun : remplacé par celui de GitHub
CANAUX_PERSO_FILE = os.path.join(APP_DIR, "modeles_canaux_perso.json")  # à soi : jamais remplacé ni publié
CANAUX_INTEGRE = {
    "Liège": ["canal #bemesh", "canal #befr", "canal #belgique", "canal #wallonie-fr", "canal #liege",
              "canal #todayinliege", "canal #test"],
    "Bruxelles": ["canal #bemesh", "canal #befr", "canal #belgique", "canal #bruxelles", "canal #test"],
    "Hainaut": ["canal #bemesh", "canal #befr", "canal #belgique", "canal #wallonie-fr", "canal #hainaut",
                "canal #test"],
    "tchiniss.net": ["canal #tchinissnet", "canal #lghs", "canal #liege", "canal #todayinliege", "canal #bemesh",
                     "canal #wallonie-fr"]}
CONTACT_TYPES = {"compagnon": 1, "repeteur": 2, "répéteur": 2, "room": 3, "capteur": 4}


def lire_lignes_canaux(lignes):
    """Lignes d'un modèle → (canaux, contacts, erreurs). canaux : [{"name", "secret"}] ; contacts : [{"key", "name",
    "type"}] ou carte de visite. Formats : « canal #nom », « canal Nom <clé 32 hex> », « compagnon|répéteur|room|capteur
    Nom <clé 64 hex> » (ancienne forme acceptée : « contact Nom <clé> [type] »), ou un lien de partage meshcore://. Une ligne « ; … » est une remarque."""
    canaux, contacts, err = [], [], []
    for brut in lignes:
        s = str(brut).strip()
        if not s or s.startswith(";"):
            continue
        m = re.match(r"(canal|contact|compagnon|r[ée]p[ée]teur|room|capteur)\s+(.+)$", s, re.I)
        genre, reste = (m.group(1).lower(), m.group(2).strip()) if m else ("", s)
        try:
            if reste.lower().startswith("meshcore://"):
                ch = parse_channel_url(reste)
                if ch:
                    canaux.append({"name": ch[0], "secret": ch[1]})
                    continue
                ct = parse_contact_link(reste)
                if not ct:
                    raise ValueError("lien non reconnu")
                contacts.append(ct)
                continue
            if genre and genre != "canal":
                m = re.match(r"(.+?)\s+([0-9a-f]{64})(?:\s+(\S+))?$", reste, re.I)
                if not m:
                    raise ValueError("il faut un nom puis la clé publique complète (64 caractères 0-9 a-f)")
                typ = CONTACT_TYPES.get((m.group(3) or "compagnon").lower() if genre == "contact" else
                                        genre.replace("é", "e"))
                if not typ:
                    raise ValueError(f"type « {m.group(3)} » inconnu (compagnon, repeteur, room, capteur)")
                contacts.append({"name": m.group(1).strip(), "key": m.group(2).lower(), "type": typ})
                continue
            if genre != "canal" and not reste.startswith("#"):
                raise ValueError("la ligne doit commencer par canal, compagnon, répéteur, room ou capteur")
            m = re.match(r"(.+?)\s+([0-9a-f]{32})$", reste, re.I)
            name, secret = (m.group(1).strip(), m.group(2).lower()) if m else (reste, "")
            if name.startswith("#"):
                if re.search(r"\s", name):
                    raise ValueError("pas d'espace dans un nom de canal #")
                secret = hashlib.sha256(name.encode("utf-8")).digest()[:16].hex()   # clé toujours calculée du nom
            else:
                secret = secret or channel_secret_hex(name, "")
            if not secret:
                raise ValueError("canal privé : ajoute sa clé (32 caractères 0-9 a-f) après le nom")
            if len(name.encode("utf-8")) > 31:
                raise ValueError("nom trop long (31 octets maximum)")
            canaux.append({"name": name, "secret": secret})
        except ValueError as e:
            err.append(f"{s[:60]} : {e}")
    return canaux, contacts, err


def _lire_canaux(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    mods = data.get("modeles") if isinstance(data, dict) else None
    return {n: [str(x) for x in m] for n, m in (mods or {}).items() if isinstance(m, list)}


def _canaux_perso():
    try:
        return _lire_canaux(CANAUX_PERSO_FILE)
    except FileNotFoundError:
        return {}


def modeles_canaux():
    """{libellé: lignes} : modèles communs (modeles_canaux.json, sinon ceux du programme) puis perso (« (perso) »)."""
    out = {}
    try:
        out.update(_lire_canaux(CANAUX_FILE))
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_canaux.json")
    if not out:
        out = dict(CANAUX_INTEGRE)
    try:
        out.update({f"{n} (perso)": m for n, m in _canaux_perso().items()})
    except Exception:
        log.exception("Lecture de modeles_canaux_perso.json")
    try:
        out.update({n: m for n, m in canaux_copies().items() if n not in out})
    except Exception:
        log.exception("Canaux et contacts des compagnons extraits")
    return out


def noms_courts(noms, maxi=15):
    """Noms séparés par des virgules ; au-delà de maxi, « … et n autres »."""
    noms = list(noms)
    return ", ".join(noms[:maxi]) + (f"… et {len(noms) - maxi} autres" if len(noms) > maxi else "")


def _ecrire_canaux_perso(mods):
    ecrire_json(CANAUX_PERSO_FILE, {
        "_info": "Mes modèles de canaux et contacts. TiltoCore ne remplace jamais ce fichier. Il peut "
                 "contenir des clés de canaux privés : ne le publie pas.", "modeles": mods})


def sync_canaux_communs(timeout=15):
    """Remplace modeles_canaux.json par la version de GitHub (modèles perso pas touchés). Nombre de modèles ou None."""
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{app_repo()}/main/modeles_canaux.json",
                                     headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        mods = json.loads(raw.decode("utf-8")).get("modeles")
        if not isinstance(mods, dict) or not mods:
            raise ValueError("pas de modèles dans le fichier")
    except Exception as e:
        log.info("Modèles de canaux communs (GitHub) : %s", e)
        return None
    try:
        with open(CANAUX_FILE, "rb") as fh:
            same = fh.read() == raw
    except OSError:
        same = False
    if not same:
        ecrire_octets(CANAUX_FILE, raw)
        log.info("modeles_canaux.json mis à jour depuis GitHub")
    return len(mods)


def bilan_canaux(app, lignes):
    """Compare un modèle au compagnon connecté (voir comparer_canaux)."""
    w = app.worker
    return comparer_canaux(lignes, w.channels, lambda k: w.mc.get_contact_by_key_prefix(k[:12]),
                           (w.mc.self_info or {}).get("public_key"))


def comparer_canaux(lignes, channels, a_contact, moi=""):
    """Compare un modèle aux canaux et contacts d'un compagnon : {"canaux", "contacts" (à ajouter), "deja", "autre" (même nom, autre
    clé), "erreurs", "manque" (nombre de canaux sans place)}."""
    canaux, contacts, err = lire_lignes_canaux(lignes)
    par_cle = {(c.get("secret") or "").lower() for c in channels if not c["empty"]}
    noms = {c["name"].lower() for c in channels if not c["empty"]}
    b = {"canaux": [], "contacts": [], "deja": [], "autre": [], "erreurs": err}
    for c in canaux:
        if c["secret"] in par_cle:
            b["deja"].append(c["name"])
        elif c["name"].lower() in noms:
            b["autre"].append(c["name"])
        else:
            b["canaux"].append(c)
            par_cle.add(c["secret"])
            noms.add(c["name"].lower())
    vus, moi = set(), (moi or "").lower()
    for c in contacts:
        nom = c.get("name") or c["key"][:8]
        if c["key"] == moi or c["key"] in vus or a_contact(c["key"]):
            b["deja"].append(nom)
        else:
            vus.add(c["key"])
            b["contacts"].append(c)
    libres = sum(1 for c in channels if c["empty"] and c["idx"] != 0)
    b["manque"] = max(0, len(b["canaux"]) - libres)
    return b


def bilan_texte(b):
    out = []
    if b["canaux"]:
        out.append("canaux à ajouter : " + noms_courts((c["name"] for c in b["canaux"]), 40))
    if b["contacts"]:
        out.append(f"contacts à ajouter ({len(b['contacts'])}) : " + noms_courts(c.get("name") or c["key"][:8] for c in b["contacts"]))
    if b["deja"]:
        out.append("déjà dans le compagnon : " + noms_courts(b["deja"]))
    if b["autre"]:
        out.append("pas touché (un canal du même nom a une autre clé) : " + ", ".join(b["autre"]))
    if b["manque"]:
        out.append(f"ATTENTION : {b['manque']} canal(aux) de trop, plus assez de places libres")
    if b["erreurs"]:
        out.append("lignes ignorées : " + " ; ".join(b["erreurs"]))
    return "\n".join(out)


async def installer_canaux_usb(mc, lignes, max_canaux=40):
    """Comme installer_canaux, sur un compagnon ouvert directement (USB, « Préparer un module »)."""
    c, channels, res = mc.commands, [], []
    for i in range(max_canaux):
        r = await c.get_channel(i)
        if r is None or r.type == EventType.ERROR:
            break
        n, k = r.payload.get("channel_name", ""), r.payload.get("channel_secret", b"") or b""
        channels.append({"idx": i, "name": n, "empty": not n and not any(k), "secret": bytes(k).hex()})
    r = await c.get_contacts(timeout=15)
    cts = r.payload if r is not None and r.type != EventType.ERROR and isinstance(r.payload, dict) else {}
    cles = {str(k).lower() for k in cts}
    b = comparer_canaux(lignes, channels, lambda k: k in cles, (mc.self_info or {}).get("public_key"))
    libres = [x["idx"] for x in channels if x["empty"] and x["idx"] != 0]
    for x in b["canaux"]:
        if not libres:
            res.append((f"canal {x['name']}", "Erreur : plus d'emplacement de canal libre."))
            continue
        r = await c.set_channel(libres[0], x["name"], bytes.fromhex(x["secret"]))
        ok = r is not None and r.type != EventType.ERROR
        if ok:
            libres.pop(0)
        res.append((f"canal {x['name']}", "ajouté" if ok else "Erreur : refusé par le compagnon."))
    refus = 0
    for i, x in enumerate(b["contacts"]):
        if refus >= 3:
            res.append(("contacts", f"Erreur : arrêté, la liste du compagnon est sans doute pleine ({len(b['contacts']) - i} pas envoyés)."))
            break
        nom = (x.get("name") or x["key"][:8])[:31]
        if x.get("advert"):
            r = await c.import_contact(x["advert"])
        else:
            r = await c.add_contact({
                "public_key": x["key"], "type": int(x.get("type") or 1), "flags": 0, "out_path_len": -1, "out_path": "",
                "out_path_hash_mode": 0, "adv_name": nom, "last_advert": int(time.time()), "adv_lat": 0.0,
                "adv_lon": 0.0})
        ok = r is not None and r.type != EventType.ERROR
        refus = 0 if ok else refus + 1
        res.append((f"contact {nom}", "ajouté" if ok else "Erreur : refusé par le compagnon."))
    if b["deja"]:
        res.append(("déjà dans le compagnon", noms_courts(b["deja"])))
    if b["autre"]:
        res.append(("pas touché (même nom, autre clé)", ", ".join(b["autre"])))
    return res


async def installer_canaux(app, b, dire=None):
    """Ajoute au compagnon les canaux et contacts d'un bilan. Rien n'est jamais effacé. Renvoie [(texte, réponse)].
    dire(fait, total) : appelé tous les 25 contacts."""
    w, res = app.worker, []
    for c in b["canaux"]:
        slot = next((x["idx"] for x in w.channels if x["empty"] and x["idx"] != 0), None)
        if slot is None:
            res.append((f"canal {c['name']}", "Erreur : plus d'emplacement de canal libre."))
            continue
        try:
            await asyncio.wait_for(w.add_channel_secret(c["name"], slot, c["secret"]), timeout=60)   # relit les canaux
            ok = any(x["idx"] == slot and (x.get("secret") or "").lower() == c["secret"] for x in w.channels)
            res.append((f"canal {c['name']}", "ajouté" if ok else "Erreur : refusé par le compagnon."))
        except Exception as e:
            res.append((f"canal {c['name']}", f"Erreur : {e or 'pas de réponse'}"))
    refus = 0
    for i, c in enumerate(b["contacts"]):
        if dire and i and i % 25 == 0:
            dire(i, len(b["contacts"]))
        if refus >= 3:
            res.append(("contacts", f"Erreur : arrêté, la liste du compagnon est sans doute pleine ({len(b['contacts']) - i} pas envoyés)."))
            break
        nom = c.get("name") or c["key"][:8]
        try:
            res.append((f"contact {nom}", await w.add_contact_link(c)))
            refus = 0
        except Exception as e:
            refus += 1
            res.append((f"contact {nom}", f"Erreur : {e or 'pas de réponse'}"))
    return res


def lignes_du_compagnon(app):
    """Canaux et contacts du compagnon connecté : [{"type", "nom", "ligne", "cle", "de"}] (de = "" : ce compagnon)."""
    w, out = app.worker, []
    for c in w.channels:
        if not c["empty"]:
            prive = not c["name"].startswith("#") and c.get("secret") != PUBLIC_KEY
            out.append({"type": "canal", "nom": c["name"] + ("  (privé : clé secrète)" if prive else ""), "de": "",
                        "ligne": f"canal {c['name']}" + (f" {c.get('secret')}" if prive else ""), "cle": c["name"]})
    for c in (w.mc.contacts or {}).values():
        k = str(c.get("public_key") or "").lower()
        if len(k) == 64:
            out.append(_ligne_contact(c.get("type"), c.get("adv_name"), k, ""))
    return out


CONTACT_NOMS = {1: "compagnon", 2: "répéteur", 3: "room", 4: "capteur"}


def _ligne_contact(typ, nom, cle, de):
    t = CONTACT_NOMS.get(typ, "compagnon")
    nom = re.sub(r"\s+", " ", str(nom or cle[:8])).strip()
    return {"type": t, "nom": nom, "ligne": f"{t} {nom} {cle}", "cle": cle, "de": de}


def lignes_des_autres(app):
    """Canaux # et contacts enregistrés dans les autres profils (dossier modules/), sans doublon. Leurs canaux privés
    n'y sont pas : TiltoCore n'en garde pas la clé."""
    ici = MODULE_INFO.get("id")
    out, vus = [], {}

    def ajoute(x):
        old = vus.get((x["type"] == "canal", x["cle"]))
        if old:
            if x["de"] not in old["de"].split(", "):
                old["de"] += ", " + x["de"]
        else:
            vus[(x["type"] == "canal", x["cle"])] = x
            out.append(x)
    try:
        ids = sorted(os.listdir(MODULES_DIR))
    except OSError:
        ids = []
    for mid in ids:
        path = os.path.join(MODULES_DIR, mid)
        if mid == ici or not os.path.isfile(os.path.join(path, "module.json")):
            continue
        try:
            mj = read_module_json(path) or {}
            de = str(mj.get("nom") or mid)
            for n in (mj.get("reglages") or {}).get("canaux_connus") or []:
                if str(n).startswith("#") or str(n).lower() == "public":
                    ajoute({"type": "canal", "nom": n, "ligne": f"canal {n}", "cle": n, "de": de})
            cle = str(mj.get("cle") or "").lower()
            if re.fullmatch(r"[0-9a-f]{64}", cle):        # le compagnon lui-même
                ajoute(_ligne_contact(1, de, cle, de))
            with open(os.path.join(path, "voisins.json"), encoding="utf-8") as fh:
                nodes = json.load(fh).get("noeuds") or {}
            for k, n in nodes.items():
                if re.fullmatch(r"[0-9a-f]{64}", k) and "contact" in (n.get("sources") or []):
                    ajoute(_ligne_contact(n.get("type"), n.get("nom"), k, de))
        except FileNotFoundError:
            continue
        except Exception:
            log.exception("Profil %s : canaux et contacts", mid)
    return out


def choisir_du_compagnon(app, parent, ajouter):
    """Canaux et contacts du compagnon connecté (et, sur demande, des autres profils), à cocher ; les lignes cochées
    vont à ajouter([...])."""
    w = app.worker
    ici = lignes_du_compagnon(app) if app.connected and w.mc else []
    moi = ((w.mc.self_info or {}) if w.mc else {}).get("name") or "ce compagnon"
    st = {"autres": None, "coche": {}, "vue": {}}
    d = tk.Toplevel(parent)
    d.title("Ajouter depuis mon compagnon")
    d.transient(parent)
    d.geometry(taille(720, 560))
    f = ttk.Frame(d, padding=10)
    f.pack(fill="both", expand=True)
    top = ttk.Frame(f)
    top.pack(fill="x")
    ttk.Label(top, text="Rechercher :").pack(side="left")
    q = tk.StringVar()
    ent = ttk.Entry(top, textvariable=q, width=26)
    ent.pack(side="left", padx=(4, 14))
    tous = tk.BooleanVar(value=False)
    if any(p["id"] != MODULE_INFO.get("id") for p in list_module_profiles()):     # inutile avec un seul profil
        ttk.Checkbutton(top, text="Rechercher sur les autres compagnons", variable=tous,
                        command=lambda: remplir()).pack(side="left")
    leg = ttk.Frame(f)
    leg.pack(fill="x", pady=(6, 0))
    tk.Label(leg, text="●", fg="#1a7f37").pack(side="left")
    ttk.Label(leg, text=f"{moi} (connecté)" if ici else "aucun compagnon connecté").pack(side="left", padx=(2, 14))
    leg2 = ttk.Frame(leg)
    tk.Label(leg2, text="○", fg="#1a5fb4").pack(side="left")
    ttk.Label(leg2, text="autre compagnon (canaux privés absents : leur clé n'est pas gardée)").pack(side="left", padx=2)
    lf = ttk.Frame(f)
    lf.pack(fill="both", expand=True, pady=6)
    tv = ttk.Treeview(lf, columns=("x", "type", "nom", "de"), show="headings", selectmode="browse")
    for c, t, wd, ext in (("x", "", 34, False), ("type", "Type", 90, False), ("nom", "Nom", 280, True),
                          ("de", "Compagnon", 240, True)):
        tv.heading(c, text=t)
        tv.column(c, width=ech(wd), stretch=ext, anchor="center" if c == "x" else "w")
    tv.tag_configure("autre", foreground="#1a5fb4", background="#eef4fc")
    tv.tag_configure("ici", foreground="#000000")
    sb = ttk.Scrollbar(lf, command=tv.yview)
    tv.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    tv.pack(side="left", fill="both", expand=True)
    ordre = {"canal": 0, "compagnon": 1, "répéteur": 2, "room": 3, "capteur": 4}

    def compte():
        n = len(st["coche"])
        btn.configure(text=f"Ajouter au modèle ({n})" if n else "Ajouter au modèle", state="normal" if n else "disabled")

    def remplir(*_):
        items = list(ici)
        if tous.get():
            if st["autres"] is None:
                st["autres"] = lignes_des_autres(app)
            deja = {(x["type"] == "canal", x["cle"]) for x in ici}
            items += [x for x in st["autres"] if (x["type"] == "canal", x["cle"]) not in deja]
            leg2.pack(side="left")
        else:
            leg2.pack_forget()
            for k in [k for k, x in st["coche"].items() if x["de"]]:   # plus affichées : décochées
                del st["coche"][k]
        mot = q.get().strip().lower()
        tv.delete(*tv.get_children())
        st["vue"] = {}
        for x in sorted(items, key=lambda x: (ordre.get(x["type"], 9), bool(x["de"]), x["nom"].lower())):
            if mot and mot not in f"{x['type']} {x['nom']} {x['de']}".lower():
                continue
            i = tv.insert("", "end", tags=("autre" if x["de"] else "ici",), values=(
                "☑" if x["ligne"] in st["coche"] else "☐", x["type"], x["nom"],
                "○ " + x["de"] if x["de"] else "● " + moi))
            st["vue"][i] = x
        compte()

    def bascule(i):
        x = st["vue"].get(i)
        if not x:
            return
        if x["ligne"] in st["coche"]:
            del st["coche"][x["ligne"]]
        else:
            st["coche"][x["ligne"]] = x
        tv.set(i, "x", "☑" if x["ligne"] in st["coche"] else "☐")
        compte()
    tv.bind("<Button-1>", lambda e: bascule(tv.identify_row(e.y)) if tv.identify_region(e.x, e.y) == "cell" else None)
    tv.bind("<space>", lambda e: (bascule(tv.focus()), "break")[1])
    q.trace_add("write", remplir)

    def fermer():
        d.destroy()
        try:
            if modal:                          # la fenêtre d'avant était modale : elle le redevient
                parent.grab_set()
            parent.focus_force()
        except tk.TclError:
            pass

    def ok():
        lignes = list(st["coche"])
        fermer()
        ajouter(lignes)
    bf = ttk.Frame(f)
    bf.pack(fill="x")
    ttk.Button(bf, text="Annuler", command=fermer).pack(side="right")
    btn = ttk.Button(bf, text="Ajouter au modèle", command=ok)
    btn.pack(side="right", padx=6)
    d.protocol("WM_DELETE_WINDOW", fermer)
    remplir()
    modal = parent.grab_status() is not None
    d.grab_set()
    d.focus_force()
    ent.focus_set()


def canaux_model_dialog(app, parent, select, on_use):
    """Boîte « Canaux et contacts » : choisir un modèle, le modifier, l'enregistrer comme modèle perso.
    on_use(libellé) à la validation (les modifications sont alors enregistrées)."""
    if reuse_window(app, ("modele_canaux",)):
        return
    d = tk.Toplevel(parent)
    register_window(app, ("modele_canaux",), d)
    d.title("Modèle de canaux et contacts")
    d.transient(parent)
    f = ttk.Frame(d, padding=10)
    f.pack(fill="both", expand=True)
    ttk.Label(f, wraplength=ech(620), justify="left", text=(
        "Une ligne par canal ou contact. Rien n'est jamais effacé du compagnon : seul ce qui manque est ajouté.\n"
        "    canal #liege\n"
        "    canal NomDuCanalPrivé <clé de 32 caractères>\n"
        "    compagnon Nom <clé publique de 64 caractères>\n"
        "    répéteur Nom <clé publique de 64 caractères>          (room et capteur : pareil)\n"
        "Un lien de partage meshcore://… est accepté aussi. Les modèles communs viennent de GitHub, donc publics : "
        "la clé d'un canal privé va dans un modèle perso, qui reste sur ce PC.")).pack(anchor="w")
    top = ttk.Frame(f)
    top.pack(fill="x", pady=(8, 0))
    ttk.Label(top, text="Modèle :").pack(side="left")
    var = tk.StringVar()
    cb = ttk.Combobox(top, textvariable=var, state="readonly", width=40)
    cb.pack(side="left", padx=4)
    kind = ttk.Label(f, foreground="#888")
    kind.pack(anchor="w")
    t = tk.Text(f, width=90, height=14, font=(MONO_FONT, 9), wrap="none", undo=True)
    t.pack(fill="both", expand=True, pady=6)
    st = {"mods": {}, "cur": "Aucun", "shown": []}

    def lignes():
        return [x.strip() for x in t.get("1.0", "end").splitlines() if x.strip()]

    def show(lab):
        st["cur"] = lab
        var.set(lab)
        t.delete("1.0", "end")
        t.insert("1.0", "\n".join(st["mods"].get(lab) or []))
        st["shown"] = lignes()
        perso = lab.endswith(" (perso)")
        copie = lab in canaux_copies()
        kind.configure(text="Aucun canal ni contact ajouté. Tape des lignes pour créer ton modèle." if lab == "Aucun"
                       else "Modèle perso (modeles_canaux_perso.json) : jamais remplacé, jamais publié." if perso else
                       "Tiré d'un compagnon extrait (Outils, « Modules extraits… »). Clés des canaux privés comprises." if copie else
                       "Modèle commun (GitHub) : une nouvelle version publiée le remplace.")
        btn_del.configure(state="normal" if perso else "disabled")

    def load_list(sel):
        st["mods"] = modeles_canaux()
        names = ["Aucun"] + list(st["mods"])
        cb.configure(values=names)
        show(sel if sel in names else "Aucun")

    def save_perso(name=None):
        err = lire_lignes_canaux(lignes())[2]
        if err and not messagebox.askyesno("TiltoCore", "Lignes non comprises (elles seront ignorées) :\n\n"
                                           + "\n".join(err) + "\n\nEnregistrer quand même ?", parent=d,
                                           icon="warning", default="no"):
            return None
        lab = st["cur"]
        if name is None:
            base = lab[:-8] if lab.endswith(" (perso)") else "Mes canaux" if lab == "Aucun" else f"{lab} — moi"
            name = (simpledialog.askstring("TiltoCore — modèle perso", "Nom du modèle perso :", initialvalue=base,
                                           parent=d) or "").strip()
            if not name:
                return None
        try:
            per = _canaux_perso()
        except Exception as e:                 # fichier abîmé : ne pas l'écraser
            messagebox.showerror("TiltoCore", f"modeles_canaux_perso.json est illisible : {e}", parent=d)
            return None
        per[name] = lignes()
        _ecrire_canaux_perso(per)
        load_list(f"{name} (perso)")
        return f"{name} (perso)"

    def delete():
        lab = st["cur"]
        if not messagebox.askyesno("TiltoCore", f"Supprimer le modèle perso « {lab[:-8]} » ?", parent=d):
            return
        per = _canaux_perso()
        per.pop(lab[:-8], None)
        _ecrire_canaux_perso(per)
        load_list("Aucun")

    def fermer():
        d.destroy()
        try:
            if modal:                          # la fenêtre d'avant était modale : elle le redevient
                parent.grab_set()
            parent.focus_force()
        except tk.TclError:
            pass

    def use():
        lab = st["cur"]
        if lignes() != st["shown"]:            # modifié : enregistré d'abord (un modèle commun devient perso)
            lab = save_perso(lab[:-8] if lab.endswith(" (perso)") else None)
            if lab is None:
                return
        fermer()
        on_use(lab)

    def ajouter(nouv):
        have = set(lignes())
        nouv = [x for x in nouv if x not in have]
        if nouv:
            t.insert("end", ("\n" if lignes() else "") + "\n".join(nouv))
            t.see("end")

    def changer(_e=None):
        new = var.get()
        if lignes() != st["shown"] and not messagebox.askyesno(
                "TiltoCore", "Changer de modèle sans garder ce que tu as modifié ?", parent=d, icon="warning",
                default="no"):
            var.set(st["cur"])
            return
        show(new)
    bf = ttk.Frame(f)
    bf.pack(fill="x", pady=(8, 0))
    ttk.Button(bf, text="Ajouter depuis mon compagnon…",
               command=lambda: choisir_du_compagnon(app, d, ajouter)).pack(side="left")
    ttk.Button(bf, text="Enregistrer comme modèle perso…", command=save_perso).pack(side="left", padx=4)
    btn_del = ttk.Button(bf, text="Supprimer", command=delete)
    btn_del.pack(side="left")
    ttk.Button(bf, text="Annuler", command=fermer).pack(side="right")
    ttk.Button(bf, text="Utiliser ce modèle", command=use).pack(side="right", padx=6)
    cb.bind("<<ComboboxSelected>>", changer)
    d.protocol("WM_DELETE_WINDOW", fermer)
    load_list(select)
    d.esc_dirty = lambda: lignes() != st["shown"]
    modal = parent.grab_status() is not None
    d.grab_set()
    d.focus_force()
