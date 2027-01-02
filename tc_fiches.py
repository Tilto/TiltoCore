"""TiltoCore — Fiches et fenêtres de détail : fiche d'un nœud (NodeInfoWindow), voisins, mon compagnon, relais d'un émetteur.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


def node_info_by_name(app, name):
    """Fiche d'un nœud d'après son nom ; s'il n'est pas encore connu (pas d'annonce reçue),
    fiche minimale quand même, pour pouvoir y mettre une note."""
    nodes, _, _, _ = app.worker.nb.snapshot()
    cands = [k for k, n in nodes.items() if n.get("nom") == name]
    if cands:
        cands.sort(key=lambda k: nodes[k].get("derniere") or "", reverse=True)   # le plus récent
        NodeInfoWindow(app, cands[0])
    else:
        NodeInfoWindow(app, None, None, display_name=name)


HEX_KEY_RE = re.compile(r"(?<![0-9a-fA-F])[0-9a-fA-F]{64}(?![0-9a-fA-F])")
PREFIX_RE = re.compile(r"‹([0-9a-f]{2,16})›|(?:clé|cle)\s+([0-9a-f]{6,16})…|(?<![0-9a-f>])([0-9a-f]{2,8})(?= > | *$)",
                       re.M)


def ouvrir_canal(app, name):
    """Clic sur un nom de canal : sa conversation s'il est actif (sur le compagnon) ; sinon la fenêtre d'ajout,
    canal présélectionné, prêt à être installé sur le compagnon ou seulement ajouté à la liste des noms."""
    e = next((e for e in app.build_entries() if e["name"].lower() == name.lower() and not e.get("pv")), None)
    if e and not e.get("det") and not (e["orphan"] and name.startswith("#")):
        app.show_channel(e["key"])
        if app.root.state() in ("iconic", "withdrawn"):
            app.show_window()
        app.root.lift()
        app.entry_box.focus_force()       # la fenêtre du paquet avait le focus
        return
    AddChannelDialog(app, name, select=e["det"] if e and e.get("det") else name.lower())


def liens_fiches(app, txt):
    """Rend cliquable dans un tk.Text tout ce qui a une page : noms de nœuds connus et clés publiques
    (→ fiche du nœud), canaux (→ conversation, ou ajout du canal), positions GPS (→ carte). À appeler après avoir rempli le texte."""
    content = txt.get("1.0", "end-1c")
    nb = app.worker.nb
    nodes, _, _, _ = nb.snapshot()
    taken, links = [], []

    def free(a, b):
        return b > a and not any(a < y and b > x for x, y in taken)

    def add(a, b, fn):
        if free(a, b):
            taken.append((a, b))
            links.append((a, b, fn))

    def by_key(k):
        return lambda: NodeInfoWindow(app, k)

    def unique_prefix(pre):
        pre = pre.lower()
        ks = [k for k, n in nodes.items() if (n.get("cle") or "").startswith(pre)]
        return ks[0] if len(ks) == 1 else None

    for mo in HEX_KEY_RE.finditer(content):                         # clés publiques complètes
        k = mo.group(0).lower()
        if k in nodes or any((n.get("cle") or "") == k for n in nodes.values()):
            add(mo.start(), mo.end(), by_key(k))
    for mo in PREFIX_RE.finditer(content):                          # ‹ab›, « clé abcd1234… », chemins ab > cd
        g = next(i for i in (1, 2, 3) if mo.group(i))
        if g == 3:                                                 # chemins : seulement sur les lignes « #n … »
            ls = content.rfind("\n", 0, mo.start()) + 1
            if not content[ls:].lstrip().startswith("#"):
                continue
        k = unique_prefix(mo.group(g))
        if k:
            add(mo.start(g), mo.end(g), by_key(k))
    for a, b, url in find_links(content, app.cfg.get("carte", "google")):     # positions GPS, liens web
        add(a, b, lambda u=url: app.open_url(u))
    la = re.search(r"^\s*\w*lat\w*\s+(-?\d+(?:\.\d+)?)\s*$", content, re.M)   # champs adv_lat / adv_lon
    lo = re.search(r"^\s*\w*lon\w*\s+(-?\d+(?:\.\d+)?)\s*$", content, re.M)
    if la and lo:
        try:
            lat, lon = float(la.group(1)), float(lo.group(1))
            if (lat or lon) and -90 <= lat <= 90 and -180 <= lon <= 180:
                for mo in (la, lo):
                    add(mo.start(1), mo.end(1),
                        lambda: app.open_url(find_links(f"{lat:.6f},{lon:.6f}", app.cfg.get("carte", "google"))[0][2]))
        except (ValueError, IndexError):
            pass
    try:                                                           # canaux (module, détectés) -> conversation / ajout
        chans = {e["name"] for e in app.build_entries() if e.get("name") and not e.get("pv")
                 and (not e.get("det") or e.get("identified"))}
    except Exception:
        chans = set()
    # canal du paquet, même refusé, masqué ou supprimé des canaux détectés
    chans.update(re.findall(r"^Décodage\s*: (?:↩ TON message, relayé — )?(#\S+)(?: \(détecté\))? : ", content, re.M))

    def chan_fn(nm):
        return lambda: ouvrir_canal(app, nm)

    for nm in sorted(chans, key=len, reverse=True):
        i = content.find(nm)
        while i >= 0:
            j = i + len(nm)
            before = content[i - 1] if i else " "
            after = content[j] if j < len(content) else " "
            ok = not (before.isalnum() or after.isalnum() or after in "-_")
            if ok and not nm.startswith("#"):          # nom sans # (ex. Public) : seulement « Nom : » ou chan_name
                ls = content.rfind("\n", 0, i) + 1
                ok = content.startswith(" : ", j) or content[ls:i].strip() == "chan_name"
            if ok:
                add(i, j, chan_fn(nm))
            i = content.find(nm, j)
    names = {}                                                     # noms de nœuds connus, les plus longs d'abord
    for k, n in nodes.items():
        for nm in [n.get("nom")] + list(n.get("anciens_noms") or []):
            if nm and len(nm) >= 3:
                names.setdefault(nm, n.get("nom") or nm)
    low = content
    for nm in sorted(names, key=len, reverse=True):
        i = low.find(nm)
        while i >= 0:
            j = i + len(nm)
            before = low[i - 1] if i else " "
            after = low[j] if j < len(low) else " "
            if not (before.isalnum() or after.isalnum()):
                add(i, j, lambda x=names[nm]: node_info_by_name(app, x))
            i = low.find(nm, j)
    for i, (a, b, fn) in enumerate(links):
        tag = f"lien{i}"
        txt.tag_add(tag, f"1.0+{a}c", f"1.0+{b}c")
        txt.tag_configure(tag, foreground="#0645ad", underline=True)
        txt.tag_bind(tag, "<Button-1>", lambda e, f=fn: f())
        txt.tag_bind(tag, "<Enter>", lambda e: txt.configure(cursor="hand2"))
        txt.tag_bind(tag, "<Leave>", lambda e: txt.configure(cursor=""))
    txt.liens = links
    return len(links)


def open_sender_relays(app, sender):
    sender = app.worker.nb.alias_map().get(sender.lower(), sender)
    key = ("relais_de", sender)
    if not reuse_window(app, key):
        register_window(app, key, SenderRelaysWindow(app, sender))


def open_repeater_senders(app, rid, name):
    key = ("emetteurs", (rid or "").lower()[:2 * app.worker.nb.hb])
    if not reuse_window(app, key):
        register_window(app, key, RepeaterSendersWindow(app, rid, name))


class SenderRelaysWindow:
    """Relais par lesquels un émetteur passe en premier (où il émet le plus souvent)."""

    def __init__(self, app, sender):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        sender = app.worker.nb.alias_map().get(sender.lower(), sender)     # ancien nom → nom actuel
        w.title(f"TiltoCore — relais utilisés par {sender}")
        w.geometry(taille(820, 400))
        first = {}                     # (texte) -> set des 1ers relais vus pour ce message
        dates = {}
        for de, texte, hops, date, canal in channel_observations(app):
            if de != sender or not hops:
                continue
            h = hops[0].lower()
            first.setdefault(texte or "", set()).add(h)
            dates[h] = max(dates.get(h, ""), date or "")
        stats = {}
        for hs in first.values():
            for h in hs:
                stats[h] = stats.get(h, 0) + 1
        rows = sorted(stats.items(), key=lambda kv: -kv[1])
        total = len(first)
        corps = corps_defilant(w)
        ttk.Label(corps, padding=(8, 8, 8, 4), wraplength=ech(790), justify="left", text=(
            f"Premiers relais des messages de {name_with_old(app, sender)} : le répéteur qui a reçu son message en direct (saut zéro). "
            "Celui qui revient le plus est le plus proche de lui. Un message capté par plusieurs chemins compte "
            "une fois par relais.")).pack(anchor="w")
        fr = ttk.Frame(corps, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("id", "ID", 70), ("nom", "Relais", 380), ("n", "Messages", 80), ("pc", "%", 60),
                ("d", "Dernier", 130))
        t = self.tree = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, wd in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=ech(wd), anchor="w" if cid in ("nom", "d", "id") else "center", stretch=(cid == "nom"))
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        t.pack(side="left", fill="both", expand=True)
        t.configure(yscrollcommand=sb.set)
        nb = app.worker.nb
        self.names = {}
        for h, n in rows:
            names = nb.names_for(h)
            if not names and nb.link_prefix(h):     # inconnu ici, connu ailleurs : relié
                nb.save(force=True)
                names = nb.names_for(h)
            if not names:                            # plusieurs possibilités ailleurs
                fn = foreign_names(h)
                names = [x + " (autre compagnon)" for x in fn]
            nm = " / ".join(names[:3]) + (f" (+{len(names) - 3})" if len(names) > 3 else "") if names else "(inconnu)"
            self.names[h] = nm if names else f"relais {h}"
            t.insert("", "end", iid=h, values=(h, nm, n, f"{100 * n / total:.0f}" if total else "",
                                               date_fr(dates.get(h))))
        t.bind("<Double-1>", self.open_relay)
        t.bind("<Button-3>", self.popup)
        bot = ttk.Frame(corps, padding=8)
        bot.pack(fill="x")
        ttk.Label(bot, foreground="#777", text=(f"{total} message(s) de {sender} avec chemin connu" if total else
                                                f"Aucun message de {sender} avec chemin connu pour l'instant "
                                                "(messages reçus en direct, sans relais, ou pas encore reçus).")
                  ).pack(side="left")
        ttk.Label(bot, foreground="#888", text="Double-clic : émetteurs partis par ce relais").pack(side="left",
                                                                                                   padx=12)
        ttk.Button(bot, text="Fermer", command=w.destroy).pack(side="right")

    def open_relay(self, _e=None):
        sel = self.tree.selection()
        if sel:
            open_repeater_senders(self.app, sel[0], self.names.get(sel[0], sel[0]))

    def popup(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        self.tree.selection_set(iid)
        mnu = tk.Menu(self.win, tearoff=0)
        mnu.add_command(label="Infos…", command=lambda: node_info_by_id(self.app, iid))
        mnu.add_command(label="Émetteurs partis par ce relais…", command=self.open_relay)
        mnu.tk_popup(e.x_root, e.y_root)


class RepeaterSendersWindow:
    """Compagnons dont les messages sont partis par ce répéteur (1er saut) : aide à trouver son propriétaire."""

    def __init__(self, app, key, name):
        self.app = app
        w = self.win = tk.Toplevel(app.root)
        w.title(f"TiltoCore — émetteurs passés par {name}")
        w.geometry(taille(860, 440))
        key = (key or "").lower()          # clé publique complète, ou seulement l'ID vu dans les chemins
        msgs_seen = {}                         # (émetteur, texte) -> infos agrégées sur toutes les copies

        def same(h):
            return key.startswith(h) or h.startswith(key)

        def count(de, texte, chemin, date, canal):
            if not de or not chemin:
                return
            hops = [h.lower() for h in chemin if h]
            if not hops or not any(same(h) for h in hops):
                return
            m = msgs_seen.setdefault((de, texte or ""), {"premier": False, "date": "", "canal": canal})
            m["premier"] = m["premier"] or same(hops[0])
            m["date"] = max(m["date"], date or "")
        for de, texte, hops, date, canal in channel_observations(app):
            count(de, texte, hops, date, canal)
        me = app.worker.my_name or ""
        me = app.worker.nb.alias_map().get(me.lower(), me)
        stats = {}
        for (de, _), m in msgs_seen.items():
            label = f"toi ({de})" if me and de == me else name_with_old(app, de)
            st = stats.setdefault(label, {"premier": 0, "via": 0, "dernier": "", "canaux": set(), "nom": de})
            st["via"] += 1
            st["premier"] += 1 if m["premier"] else 0
            st["dernier"] = max(st["dernier"], m["date"])
            if m["canal"]:
                st["canaux"].add(m["canal"])
        rows = sorted(stats.items(), key=lambda kv: (-kv[1]["premier"], -kv[1]["via"], kv[0].lower()))

        corps = corps_defilant(w)
        ttk.Label(corps, padding=(8, 8, 8, 4), wraplength=ech(830), justify="left", text=(
            f"Émetteurs dont {name} (ID {key[:2 * app.worker.nb.hb]}) a été le 1er relais : leur message est "
            "parti d'eux et a été reçu en direct (saut zéro) par ce répéteur. Ce sont ses voisins directs ; "
            "celui qui en a le plus est le plus probablement son propriétaire. Basé sur l'historique et les "
            "canaux détectés ; les identifiants courts peuvent correspondre à plusieurs répéteurs.")).pack(anchor="w")
        fr = ttk.Frame(corps, padding=(8, 0, 8, 4))
        fr.pack(fill="both", expand=True)
        cols = (("de", "Émetteur", 220), ("p", "1er saut", 70), ("v", "Via (total)", 90),
                ("d", "Dernier message", 130), ("c", "Canaux", 300))
        t = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings")
        for cid, title, wd in cols:
            t.heading(cid, text=title, anchor="w")
            t.column(cid, width=ech(wd), anchor="w" if cid in ("de", "c", "d") else "center", stretch=(cid == "c"))
        sb = ttk.Scrollbar(fr, orient="vertical", command=t.yview)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        t.pack(side="left", fill="both", expand=True)
        t.configure(yscrollcommand=sb.set)
        self.tree, self.sender_names = t, {}

        def popup(e):
            iid = t.identify_row(e.y)
            if not iid or iid not in self.sender_names:
                return
            t.selection_set(iid)
            nm = self.sender_names[iid]
            mnu = tk.Menu(w, tearoff=0)
            mnu.add_command(label="Infos…", command=lambda: node_info_by_name(app, nm))
            mnu.add_command(label="Relais d'où il émet le plus souvent…",
                            command=lambda: open_sender_relays(app, nm))
            mnu.tk_popup(e.x_root, e.y_root)
        t.bind("<Button-3>", popup)
        t.bind("<Double-1>", lambda e: (lambda s: open_sender_relays(app, self.sender_names[s[0]])
                                        if s else None)(t.selection()))
        bot = ttk.Frame(corps, padding=8)
        bot.pack(fill="x")
        allv = tk.BooleanVar(value=False)
        info = ttk.Label(bot, foreground="#777", wraplength=ech(520), justify="left")

        def fill():
            t.delete(*t.get_children())
            shown = [(de, s) for de, s in rows if allv.get() or s["premier"]]
            for i, (de, s) in enumerate(shown):
                iid = f"s{i}"
                self.sender_names[iid] = s["nom"]
                t.insert("", "end", iid=iid, values=(de, s["premier"], s["via"], date_fr(s["dernier"]),
                                                     ", ".join(sorted(s["canaux"]))))
            if shown:
                info.configure(text=f"{len(shown)} émetteur(s)")
            elif rows:
                info.configure(text=f"Aucun émetteur ne l'a eu en 1er saut ({len(rows)} passent par lui plus loin "
                                    "dans le chemin). Normal pour un répéteur qui relaie surtout vers toi, "
                                    "comme ton propre répéteur : il est le dernier relais avant ton compagnon.")
            else:
                info.configure(text="Aucun message de canal reçu par ce répéteur pour l'instant.")
        ttk.Checkbutton(bot, text="Afficher aussi les messages où il n'est pas le 1er saut", variable=allv,
                        command=fill).pack(side="left")
        info.pack(side="left", padx=10)
        ttk.Button(bot, text="Fermer", command=w.destroy).pack(side="right")
        fill()


class NodeInfoWindow:
    """Infos sur un nœud du réseau + lien et QR code pour l'ajouter comme contact."""

    @staticmethod
    def fw_ailleurs(n):
        """Version de ce nœud lue avec un autre compagnon (autre profil) : la plus récente, ou {}."""
        best, cle = {}, (n.get("cle") or "").lower()
        for p in list_module_profiles() if cle else []:
            if p["id"] == MODULE_INFO.get("id"):
                continue
            try:
                with open(os.path.join(MODULES_DIR, p["id"], "voisins.json"), encoding="utf-8") as fh:
                    o = (json.load(fh).get("noeuds") or {}).get(cle) or {}
            except (OSError, ValueError):
                continue
            if o.get("firmware") and o.get("firmware_date", "") >= best.get("firmware_date", ""):
                best = o
        return best

    @staticmethod
    def fw_texte(n):
        if not n.get("firmware"):
            n = NodeInfoWindow.fw_ailleurs(n)
        if not n.get("firmware"):
            return "pas encore lu (Configuration (admin)… > Version)"
        return fw_label(n["firmware"]) + (
            "  (d'après son annonce radio)" if n.get("firmware_src") == "annonce" else
            f"  (lu le {date_fr(n['firmware_date'])})" if n.get("firmware_date") else "")

    def maj_firmware(self, n):
        """Fiche ouverte : change seulement la ligne « Firmware » (une note en cours de frappe n'est pas perdue)."""
        try:
            left, i, lb = self.fw_cell
            if not left.winfo_exists():
                return
            lb.destroy()
            self.fw_cell[2] = SelLabel(left, text=self.fw_texte(n), wraplength=ech(460))
            self.fw_cell[2].grid(row=i, column=1, sticky="nw", padx=6, pady=1)
        except tk.TclError:
            pass

    def lieu_row(self, left, r, app, name, n, nodes, direct):
        """Ligne « Localité » : d'après le nom (PAYS-CODE-…) et/ou la position GPS, sans service externe."""
        ref = reference_position(app, nodes, direct)[0]
        parts = []
        dn = lieu_du_nom(app, name)
        pg = lieu_proche(n.get("lat"), n.get("lon")) if n.get("lat") and n.get("lon") else None
        if dn and dn[1]:
            key, nm, la, lo, perso = dn
            cc = key[:2]
            txt = f"{nom_lieu(app, ref, cc, nm)} — d'après le nom ({key}" + (", corrigé" if perso else "") + ")"
            if pg and la is not None:
                try:
                    far = distance_km((float(n["lat"]), float(n["lon"])), (la, lo))
                except (TypeError, ValueError):
                    far = 0
                if far > 15:
                    txt += (f" ; ⚠ la position GPS est à {fmt_km(far)} de là" +
                            (" : code local ? clique sur « corriger »" if far > 30 and not perso else ""))
            parts.append(txt)
        elif dn:
            parts.append(f"code {dn[0]} inconnu dans la table des localités")
        if pg:
            cc, nm, d = pg
            same = dn and dn[1] and nm.lower() == dn[1].lower()
            if not same:
                parts.append(("près de " if d >= 1 else "") + nom_lieu(app, ref, cc, nm)
                             + (f" ({fmt_km(d)})" if d >= 1 else "") + " — d'après la position GPS")
            else:
                parts[-1] = parts[-1].replace(" — d'après le nom", " — d'après le nom et la position GPS")
        if not parts:
            return
        ttk.Label(left, text="Localité :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=1)
        lf = ttk.Frame(left)
        lf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
        ttk.Label(lf, text="\n".join(parts), justify="left").pack(side="left")
        if dn:
            fix = tk.Label(lf, text="corriger", fg="#0645ad", cursor="hand2", font=(UI_FONT, 8, "underline"))
            fix.pack(side="left", padx=(8, 0), anchor="n")
            fix.bind("<Button-1>", lambda e, k=dn[0]: self.fix_lieu(app, k, dn[1] or ""))

    def priv_ui(self, key):
        ent = priv_keys_load().get(key.lower())
        has = ent is not None
        self.btn_priv.configure(text="Modifier la clé privée…" if has else "Ajouter la clé privée…")
        self.lbl_priv.configure(text="" if not has else "clé privée gardée (nœud pas publié sur la carte)" if ent.get("auto")
                                else "clé privée enregistrée (publication sur la carte)")

    def edit_priv(self, app, key, name):
        """Clé privée de ce nœud (le mien) : vérifiée (elle doit donner cette clé publique), gardée dans
        cles_privees.json, sur ce PC uniquement."""
        key = key.lower()
        d = priv_keys_load()
        dlg = tk.Toplevel(self.win)
        dlg.title(f"Clé privée — {name}")
        dlg.transient(self.win)
        dlg.grab_set()
        fr = ttk.Frame(dlg, padding=10)
        fr.pack(fill="both", expand=True)
        ttk.Label(fr, wraplength=ech(520), justify="left", text=(
            f"Clé privée de {name} (128 caractères hexadécimaux, tels qu'exportés par MeshCore). Elle sert à publier "
            "ce nœud sur la carte publique sans être à portée. Gardée seulement sur ce PC (cles_privees.json), jamais "
            "envoyée : seules les signatures le sont.")).pack(anchor="w")
        ent = ttk.Entry(fr, width=70, show="•", font=(MONO_FONT, 9))
        ent.pack(fill="x", pady=(8, 2))
        if key in d:
            ent.insert(0, d[key].get("prive", ""))
        sv = tk.BooleanVar(value=False)
        ttk.Checkbutton(fr, text="Afficher", variable=sv,
                        command=lambda: ent.configure(show="" if sv.get() else "•")).pack(anchor="w")
        pub_v = tk.BooleanVar(value=not (d.get(key) or {}).get("auto"))
        ttk.Checkbutton(fr, text="Publier ce nœud sur la carte publique MeshCore", variable=pub_v).pack(anchor="w")
        msg = ttk.Label(fr, text="", foreground="#c00000", wraplength=ech(520))
        msg.pack(anchor="w", pady=(4, 0))
        b = ttk.Frame(fr)
        b.pack(anchor="w", pady=(8, 0))

        def ok():
            v = re.sub(r"[^0-9a-fA-F]", "", ent.get()).lower()
            try:
                pub = ed_expand(v)[2].hex()
            except ValueError as e:
                msg.configure(text=str(e), foreground="#c00000")
                return
            if pub != key:
                msg.configure(foreground="#c00000", text=f"Cette clé privée correspond à la clé publique {pub[:12]}…, pas à celle de ce "
                                   f"nœud ({key[:12]}…).")
                return
            d2 = priv_keys_load()
            d2[key] = {"prive": v, "nom": name, **({} if pub_v.get() else {"auto": True})}
            priv_keys_save(d2)
            log.info("Clé privée enregistrée pour %s", name)
            dlg.destroy()
            self.priv_ui(key)

        def delete():
            if messagebox.askyesno("TiltoCore", f"Oublier la clé privée de {name} ?", parent=dlg):
                d2 = priv_keys_load()
                d2.pop(key, None)
                priv_keys_save(d2)
                dlg.destroy()
                self.priv_ui(key)
        def lire():
            """Compagnon connecté : sa clé est lue par la liaison en cours et mise dans le champ."""
            wk = app.worker
            btn_lire.configure(state="disabled")

            async def seq():
                try:
                    r = await asyncio.wait_for(wk.mc.commands.export_private_key(), timeout=10)
                    prv = (r.payload or {}).get("private_key") if r is not None and r.type == EventType.PRIVATE_KEY else None
                    v, err = (bytes(prv).hex(), "") if prv else ("", "Ce firmware ne donne pas sa clé privée.")
                except Exception as e:
                    v, err = "", f"Lecture impossible : {e or 'pas de réponse'}"

                def fini():
                    try:
                        btn_lire.configure(state="normal")
                        if v:
                            ent.delete(0, "end")
                            ent.insert(0, v)
                        msg.configure(text=err or "Clé lue : clique « Enregistrer ».",
                                      foreground="#c00000" if err else "#2e7d32")
                    except tk.TclError:          # boîte fermée entre-temps
                        pass
                app.ui_queue.put(("call", {"fn": fini}))
            wk.submit(seq())

        ttk.Button(b, text="Enregistrer", command=ok).pack(side="left")
        mc = app.worker.mc if app.connected else None
        if mc is not None and str((mc.self_info or {}).get("public_key") or "").lower() == key:
            btn_lire = ttk.Button(b, text="Lire dans le compagnon", command=lire)
            btn_lire.pack(side="left", padx=4)
        if key in d:
            ttk.Button(b, text="Supprimer", command=delete).pack(side="left", padx=4)
        ttk.Button(b, text="Annuler", command=dlg.destroy).pack(side="left", padx=4)
        saved = (ent.get(), pub_v.get())
        dlg.esc_dirty = lambda: (ent.get(), pub_v.get()) != saved
        ent.focus_set()

    def fix_lieu(self, app, key, cur):
        v = simpledialog.askstring("TiltoCore", f"Localité pour le code {key} (vide = table officielle) :",
                                   initialvalue=cur, parent=self.win)
        if v is None:
            return
        d = app.cfg.setdefault("codes_lieux", {})
        if v.strip():
            d[key] = v.strip()
        else:
            d.pop(key, None)
        save_config(app.cfg)
        messagebox.showinfo("TiltoCore", f"{key} = {v.strip() or 'table officielle'}\n"
                            "(pris en compte à la prochaine ouverture d'une fiche)", parent=self.win)

    def __init__(self, app, node_id, direct_id=None, display_name=None, refresh=False):
        self.app = app
        nb = app.worker.nb
        nodes, direct, _, _ = nb.snapshot()
        n = nodes.get(node_id, {}) if node_id else {}
        if not n.get("cle"):                   # inconnu ici : connu par un autre module / la radio ? → relier
            nm = n.get("nom") or display_name
            pre = direct_id if direct_id and not direct_id.startswith("nom:") else None
            if not pre and node_id and not node_id.startswith("nom:"):
                pre = node_id
            try:
                k2 = (nb.link_name(nm) if nm and nm != pre else None) or (nb.link_prefix(pre) if pre else None)
            except Exception:
                log.exception("Jonction fiche")
                k2 = None
            if k2:
                nb.save(force=True)
                nodes, direct, _, _ = nb.snapshot()
                node_id, n = k2, nodes.get(k2, {})
        d = direct.get(direct_id) if direct_id else None
        if d is None and n.get("cle"):
            d = direct.get(n["cle"][:2 * nb.hb])
        key = n.get("cle", "")
        mine = ((app.worker.mc.self_info or {}).get("public_key", "") if app.worker.mc else "") or MODULE_INFO.get("cle", "")
        if not key and mine and node_id and node_id.lower() == mine.lower():
            key = mine
            display_name = display_name or MODULE_INFO.get("nom") or app.worker.my_name
        if not key and re.fullmatch(r"[0-9a-fA-F]{64}", node_id or ""):      # pas entendu, mais sa clé est donnée
            key = node_id.lower()
        name = n.get("nom") or (d or {}).get("nom") or display_name or (direct_id or "?")
        typ = n.get("type")
        is_mine = bool(key and mine and key.lower() == mine.lower())
        if is_mine and typ is None:
            typ = 1                            # le compagnon actif lui-même
        wkey = ("noeud", (key or node_id or direct_id or f"nom:{name}").lower())
        pos = None
        if refresh:                            # fiche déjà ouverte : refaite avec les infos à jour, même place
            old = (app.__dict__.get("detail_wins") or {}).get(wkey)
            old = getattr(old, "win", old)
            try:
                if old is not None and old.winfo_exists():
                    pos = f"+{old.winfo_x()}+{old.winfo_y()}"
                    old.destroy()
            except tk.TclError:
                pass
            (app.__dict__.get("detail_wins") or {}).pop(wkey, None)
        self.win = reuse_window(app, wkey)
        if self.win:                           # fiche de ce nœud déjà ouverte
            return
        w = self.win = tk.Toplevel(app.root)
        register_window(app, wkey, w)
        if pos:
            w.geometry(pos)
        w.title(f"TiltoCore — {name}")
        w.resizable(False, False)
        corps = corps_defilant(w)
        body = ttk.Frame(corps, padding=10)
        body.pack(fill="both", expand=True)
        left = ttk.Frame(body)
        left.grid(row=0, column=0, sticky="nw")
        right = ttk.Frame(body)
        right.grid(row=0, column=1, sticky="n", padx=(16, 0))

        def fmt(v, unit=""):
            return "—" if v is None or v == "" else (f"{v:g}{unit}" if isinstance(v, float) else f"{v}{unit}")
        sauts = []
        if n.get("sauts") is not None:
            sauts.append(f"dernier paquet : {n['sauts']}")
        if n.get("sauts_min") is not None:
            sauts.append(f"minimum : {n['sauts_min']}")
        if n.get("sauts_route") is not None:
            sauts.append(f"route du compagnon : {n['sauts_route']}")
        rows = [("Nom", name)]
        if n.get("anciens_noms"):
            rows.append(("Anciens noms", ", ".join(n["anciens_noms"])))
        if n.get("noms_rapproches"):
            rows.append(("Vu aussi sous", ", ".join(n["noms_rapproches"]) + "  (rapproché d'après le nom)"))
        rows += [
            ("Type", NODE_TYPES.get(typ, "inconnu")),
            ("ID", key[:2 * nb.hb] if key else (direct_id or "—")),
            ("Clé publique", key or "inconnue (nœud vu seulement par ses messages)"),
            ("Sauts", ", ".join(sauts) or "—"),
            ("SNR (dernier saut)", fmt(n.get("snr", (d or {}).get("snr")), " dB")),
            ("RSSI (dernier saut)", fmt(n.get("rssi", (d or {}).get("rssi")), " dBm")),
        ]
        if d:
            moy = d["snr_total"] / d["snr_nb"] if d.get("snr_nb") else None
            src = ", ".join(x for x in ("radio" if d.get("paquets") else "",
                                        "contact (route directe)" if d.get("route_directe") else "") if x)
            rows.append(("Voisin direct", f"oui — {d.get('paquets', 0)} paquet(s), SNR moyen "
                                          f"{fmt(round(moy, 1) if moy is not None else None, ' dB')} ({src})"))
        else:
            rows.append(("Voisin direct", "non observé"))
        if n.get("firmware") or typ in (2, 3):
            rows.append(("Firmware", self.fw_texte(n)))
        if n.get("proprio") is not None and "proprio_date" in n:
            rows.append(("Propriétaire", (" / ".join(x for x in str(n["proprio"]).splitlines() if x.strip())
                                          or "(vide)") + f"  (lu le {date_fr(n['proprio_date'])})"))
        rr = (app.cfg.get("regions_repeteurs") or {}).get(key) if key else None
        if rr and rr.get("regions") is not None:
            rows.append(("Régions relayées", (", ".join(rr.get("regions") or []) or "aucune (seulement les messages "
                                              "sans région)")
                         + (f" — défaut : {rr['defaut'] or 'aucune'}" if "defaut" in rr else "")
                         + (f" — maison : {rr['maison']}" if rr.get("maison") else "")
                         + f"  (lu le {date_fr(rr.get('date'))}"
                         + (", en administrateur" if rr.get("source") == "admin" else ", demande directe") + ")"))
        elif typ in (2, 3):
            rows.append(("Régions relayées", "pas encore lues (demandées automatiquement aux répéteurs entendus "
                                             "en direct, ou en ouvrant sa configuration)"))
        if rr and "max_sans_region" in rr:
            rows.append(("Sans région (max)", max_unscoped_text(rr["max_sans_region"]) + " — flood.max.unscoped"))
        elif typ in (2, 3) and rr:
            rows.append(("Sans région (max)", "inconnu (lisible seulement en administrateur : flood.max.unscoped)"))
        rows += [
            ("Première réception", date_fr(n.get("premiere") or (d or {}).get("premiere")) or "—"),
            ("Dernière réception", date_fr(n.get("derniere") or (d or {}).get("derniere")) or "—"),
            ("Dernière annonce", date_fr(n.get("derniere_annonce")) or "—"),
            ("Paquets reçus", fmt(n.get("paquets"))),
            ("Sources", ", ".join(source_texte(s) for s in n.get("sources", [])) or "—"),
        ]
        for i, (k, v) in enumerate(rows):
            ttk.Label(left, text=k + " :", foreground="#555").grid(row=i, column=0, sticky="nw", pady=1)
            if k == "Clé publique" and key:
                e = ttk.Entry(left, width=66)
                e.insert(0, key)
                e.configure(state="readonly")
                e.grid(row=i, column=1, sticky="w", padx=6, pady=1)
            else:
                lb = SelLabel(left, text=v, wraplength=ech(460))
                lb.grid(row=i, column=1, sticky="nw", padx=6, pady=1)
                if k == "Firmware" and key:              # mis à jour en direct (bouton « Version », annonce…)
                    self.fw_cell = [left, i, lb]
                    app.__dict__.setdefault("fiches_fw", {})[key.lower()] = self
        r = len(rows)
        # ---- note libre (commentaire, adresse, contact…)
        ident = direct_id or (node_id if node_id and not node_id.startswith("nom:") else None) or name
        self.note_key = ("cle:" + key.lower()) if key else ("id:" + ident.lower())
        self.note_name = name
        nt = load_notes().get(self.note_key) or load_notes().get("id:nom:" + name.lower()) or {}
        self.note_old_keys = []
        if key:                                # note prise avant que la clé soit connue (par ID ou par nom)
            allnotes = load_notes()
            for k2 in ["id:" + key[:2 * nb.hb], "id:" + name.lower(), "id:nom:" + name.lower()] + \
                      ["id:" + o.lower() for o in n.get("anciens_noms", [])]:
                if k2 in allnotes:
                    self.note_old_keys.append(k2)
                    if not nt:
                        nt = allnotes[k2]
                    elif allnotes[k2].get("note") and allnotes[k2]["note"] not in nt.get("note", ""):
                        nt = dict(nt, note=nt.get("note", "") + "\n" + allnotes[k2]["note"])
        self.note_saved = nt.get("note", "")
        ttk.Label(left, text="Note :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=(6, 1))
        nf = ttk.Frame(left)
        nf.grid(row=r, column=1, sticky="we", padx=6, pady=(6, 1))
        self.note = tk.Text(nf, width=66, height=4, wrap="word", font=(UI_FONT, 9), undo=True)
        self.note.pack(fill="x")
        self.note.insert("1.0", self.note_saved)
        nb_bar = ttk.Frame(nf)
        nb_bar.pack(fill="x", pady=(2, 0))
        bn = ttk.Button(nb_bar, text="Enregistrer la note", command=self.save_note)
        bn.pack(side="left")
        Tooltip(bn, "Garde ta note sur ce nœud (adresse, contact, remarque…) dans notes.json, sur ce PC.\n"
                    "Elle n'est jamais envoyée sur le réseau ; 📝 la signale dans la liste des voisins.")
        self.note_msg = ttk.Label(nb_bar, foreground="#888",
                                  text=f"modifiée le {date_fr(nt['modifiee'])}" if nt.get("modifiee") else
                                  "commentaire, adresse, contact… (gardée dans notes.json)")
        self.note_msg.pack(side="left", padx=6)
        w.protocol("WM_DELETE_WINDOW", self.close)
        r += 1
        if n.get("lat") and n.get("lon"):
            ttk.Label(left, text="Position :", foreground="#555").grid(row=r, column=0, sticky="w", pady=1)
            pos = f"{n['lat']:.5f}, {n['lon']:.5f}"
            pf = ttk.Frame(left)
            pf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
            lk = tk.Label(pf, text=pos + "  (voir la carte)", fg="#0645ad", cursor="hand2",
                          font=(UI_FONT, 9, "underline"))
            lk.pack(side="left")
            url = (f"https://www.openstreetmap.org/?mlat={n['lat']}&mlon={n['lon']}#map=14/{n['lat']}/{n['lon']}"
                   if app.cfg.get("carte") == "osm" else f"https://www.google.com/maps?q={n['lat']},{n['lon']}")
            lk.bind("<Button-1>", lambda e, u=url: app.open_url(u))
            Tooltip(lk, "Ouvre cette position dans le navigateur ("
                        + ("OpenStreetMap" if app.cfg.get("carte") == "osm" else "Google Maps")
                        + ", réglage « Carte des positions »).")
            ref, ref_lbl = reference_position(app, nodes, direct)
            if ref:
                try:
                    dist = distance_km(ref, (float(n["lat"]), float(n["lon"])))
                    ttk.Label(pf, text=f"—  {fmt_km(dist)} à vol d'oiseau de {ref_lbl}",
                              foreground="#555").pack(side="left", padx=(8, 0))
                except (TypeError, ValueError):
                    pass
            r += 1
        if key and len(key) == 64:
            if not (n.get("lat") and n.get("lon")):
                ttk.Label(left, text="Position :", foreground="#555").grid(row=r, column=0, sticky="w", pady=1)
                pf = ttk.Frame(left)
                pf.grid(row=r, column=1, sticky="w", padx=6, pady=1)
                ttk.Label(pf, text="inconnue", foreground="#555").pack(side="left")
                r += 1
            mk = tk.Label(pf, text="Carte MeshCore", fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
            mk.bind("<Button-1>", lambda e, kk=key: app.open_url(f"https://map.meshcore.io/?public_key={kk}"))
            mk.pack(side="left", padx=(10, 0))
            Tooltip(mk, "Ouvre la fiche de ce nœud sur la carte publique MeshCore (map.meshcore.io).\n"
                        "Il n'y figure que si son propriétaire l'a publié.")

        self.lieu_row(left, r, app, name, n, nodes, direct)
        r += 1

        ttk.Label(left, text="Lien contact :", foreground="#555").grid(row=r, column=0, sticky="nw", pady=(8, 1))
        lf = ttk.Frame(left)
        lf.grid(row=r, column=1, sticky="we", padx=6, pady=(8, 1))
        self.url = contact_url(name, key, typ) if key else ""
        ent = ttk.Entry(lf, width=66)
        ent.insert(0, self.url or "indisponible : clé publique inconnue")
        ent.configure(state="readonly")
        ent.pack(fill="x")
        bf = ttk.Frame(lf)
        bf.pack(anchor="w", pady=4)
        b1 = ttk.Button(bf, text="Copier le lien", command=self.copy)
        b1.pack(side="left")
        b2 = ttk.Button(bf, text="Enregistrer le QR (PNG)…", command=lambda: self.save_png(name))
        b2.pack(side="left", padx=4)
        Tooltip(b1, "Copie le lien meshcore://contact/add… : collé dans l'appli MeshCore (ou envoyé à "
                    "quelqu'un), il ajoute ce nœud comme contact.")
        Tooltip(b2, "Enregistre le QR code dans une image PNG : à scanner avec l'appli MeshCore "
                    "pour ajouter ce nœud comme contact.")
        self.copied = ttk.Label(bf, text="", foreground="#1a7f37")
        self.copied.pack(side="left", padx=4)
        rid = key or (direct_id if direct_id and not direct_id.startswith("nom:") else "")
        if rid and typ not in (1, 4):          # répéteur, room server ou type inconnu (vu seulement en relais)
            rbf = ttk.Frame(left)
            rbf.grid(row=r + 1, column=1, sticky="w", padx=6, pady=(4, 1))
            bb = ttk.Button(rbf, text="Émetteurs partis par ce répéteur (trouver le propriétaire)…",
                            command=lambda: open_repeater_senders(app, rid, name))
            bb.pack(side="left")
            Tooltip(bb, "Liste les nœuds dont les messages passent EN PREMIER par ce répéteur (il les a reçus "
                        "en direct).\nCelui qui revient le plus est souvent son propriétaire ou son voisin.")
            bp = ttk.Button(rbf, text="Ping…", command=lambda: open_ping(app, rid, name))
            bp.pack(side="left", padx=(6, 0))
            Tooltip(bp, "Envoie une trace jusqu'à ce répéteur et retour : temps de réponse et SNR à chaque saut.")
            if key and typ in (2, 3):
                for x in left.grid_slaves(row=0):        # en haut, sur la ligne du nom, à droite
                    x.grid_configure(sticky="w")
                bb = ttk.Button(left, text="Configuration (admin)…",
                                command=lambda: open_repeater_admin(app, key, name, typ))
                bb.grid(row=0, column=1, sticky="e", padx=6)
                Tooltip(bb, "Configuration à distance par la radio : heure, régions, voisins, annonces, nom, "
                            "position, propriétaire, terminal CLI.\nCertaines lectures marchent sans mot de "
                            "passe ; les réglages demandent la connexion admin.")
            if key and typ == 3:
                bb = ttk.Button(rbf, text="Message privé…", command=lambda: app.open_private(key, name))
                bb.pack(side="left", padx=(6, 0))
                Tooltip(bb, "Ouvre une conversation privée avec ce room server.")
        elif typ == 1 or (typ is None and not key and name and name != "?"):
            # compagnon (ou émetteur connu par son nom) : par quel relais il arrive
            cbf = ttk.Frame(left)
            cbf.grid(row=r + 1, column=1, sticky="w", padx=6, pady=(4, 1))
            bb = ttk.Button(cbf, text="Relais d'où il émet le plus souvent…",
                            command=lambda: open_sender_relays(app, name))
            bb.pack(side="left")
            Tooltip(bb, "Premier répéteur qui a reçu ses messages (en direct) : indique d'où il émet.\n"
                        "Seuls comptent les messages reçus pendant que TiltoCore était connecté (chemin connu).")
            if is_mine:
                bb = ttk.Button(cbf, text="Firmware…", command=lambda: open_own_firmware(app))
                bb.pack(side="left", padx=(6, 0))
                Tooltip(bb, "Version installée, dernière version disponible et mise à jour du firmware "
                            "de ton compagnon.")
                bb = ttk.Button(cbf, text="Configuration…", command=lambda: open_own_config(app))
                bb.pack(side="left", padx=(6, 0))
                Tooltip(bb, "Envoie un modèle de configuration à ton compagnon (radio, puissance, région, hash).")
            elif key:
                bb = ttk.Button(cbf, text="Message privé…", command=lambda: app.open_private(key, name))
                bb.pack(side="left", padx=(6, 0))
                Tooltip(bb, "Ouvre une conversation privée (chiffrée) avec ce nœud.")
        if key and len(key) == 64:             # clé privée de MES nœuds (publication sur la carte)
            pk = ttk.Frame(left)
            pk.grid(row=r + 3, column=1, sticky="w", padx=6, pady=(4, 1))
            self.btn_priv = ttk.Button(pk, command=lambda: self.edit_priv(app, key, name))
            self.btn_priv.pack(side="left")
            Tooltip(self.btn_priv, "Pour TES nœuds seulement : la clé privée permet à TiltoCore de publier ce "
                                   "nœud sur la carte MeshCore.\nElle est vérifiée puis gardée sur ce PC "
                                   "(cles_privees.json), jamais envoyée ni partagée.")
            self.lbl_priv = ttk.Label(pk, foreground="#777")
            self.lbl_priv.pack(side="left", padx=6)
            self.priv_ui(key)
        if not key:                            # nœud sans clé : chercher dans les autres modules / la radio
            pre = direct_id if direct_id and not direct_id.startswith("nom:") else None
            found = foreign_lookup(name if name not in ("?", direct_id) else None, pre)[:5]
            xf = ttk.LabelFrame(left, text="Trouvé ailleurs (autres compagnons, journaux radio)", padding=6)
            xf.grid(row=r + 2, column=0, columnspan=2, sticky="we", pady=(8, 0))
            if len([it for it in found if it["cle"]]) > 1:
                ttk.Label(xf, foreground="#a15c00", text="Plusieurs nœuds correspondent : choisis le bon.").pack(anchor="w")
            if not found:
                ttk.Label(xf, foreground="#777", text="Rien trouvé : aucun autre compagnon ni journal radio ne "
                                                      "connaît ce nœud.").pack(anchor="w")
            for it in found:
                line = ttk.Frame(xf)
                line.pack(fill="x", pady=1)
                pos = f", position {it['lat']:.5f},{it['lon']:.5f}" if it.get("lat") and it.get("lon") else ""
                SelLabel(line, wraplength=ech(520), text=(
                    f"{it['nom'] or '(sans nom)'} — {NODE_TYPES.get(it['type'], 'type inconnu')}{pos}\n"
                    f"clé {it['cle'][:16]}… — compagnon {it['module']} ({it['source']}), vu le {date_fr(it['derniere'])}")
                         ).pack(side="left")
                if it["cle"]:
                    bb = ttk.Button(line, text="Reprendre dans ce compagnon", command=lambda it=it: self.import_foreign(it))
                    bb.pack(side="right", padx=4)
                    Tooltip(bb, "Copie la clé, le nom, le type et la position trouvés dans la liste de ce compagnon.")
        if not self.url:
            b1.configure(state="disabled")
            b2.configure(state="disabled")

        self.qr_label = ttk.Label(right)
        self.qr_label.pack()
        if not self.url:
            self.qr_label.configure(text="(pas de QR code :\nclé publique inconnue)")
        elif qrcode is None:
            self.qr_label.configure(text=f"QR code indisponible :\nrelance {INSTALLER}\n(librairie qrcode)")
        else:
            self.qr_img = ImageTk.PhotoImage(qr_pil(self.url, box_size=4))
            self.qr_label.configure(image=self.qr_img)
            ttk.Label(right, text="à scanner avec l'appli MeshCore\npour l'ajouter comme contact",
                      foreground="#888", justify="center").pack()
        ttk.Button(body, text="Fermer", command=self.close).grid(row=1, column=1, sticky="e", pady=(8, 0))

    def import_foreign(self, it):
        """Ajoute au module actuel le nœud trouvé ailleurs (clé, nom, type, position)."""
        nb = self.app.worker.nb
        nb.import_foreign(it)
        nb.save(force=True)
        self.close()
        NodeInfoWindow(self.app, it["cle"])

    def save_note(self):
        txt = self.note.get("1.0", "end").strip()
        try:
            save_note(self.note_key, self.note_name, txt, self.note_old_keys)
            self.note_old_keys = []
        except Exception as e:
            messagebox.showerror("TiltoCore", f"Note non enregistrée : {e}", parent=self.win)
            return False
        self.note_saved = txt
        self.note_msg.configure(text="note enregistrée ✓" if txt else "note effacée", foreground="#1a7f37")
        return True

    def close(self):
        """Fermer enregistre la note si elle a été modifiée."""
        if self.note.get("1.0", "end").strip() != self.note_saved.strip() or self.note_old_keys:
            if not self.save_note():
                return
        self.win.destroy()

    def copy(self):
        self.win.clipboard_clear()
        self.win.clipboard_append(self.url)
        self.copied.configure(text="copié ✓")
        self.win.after(2000, lambda: self.copied.configure(text=""))

    def save_png(self, name):
        if qrcode is None or not self.url:
            return
        from tkinter import filedialog
        fn = filedialog.asksaveasfilename(parent=self.win, defaultextension=".png",
                                          initialfile=f"contact_{safe_filename(name)}.png",
                                          filetypes=[("Image PNG", "*.png")])
        if fn:
            qr_pil(self.url, box_size=10, border=4).save(fn)


class NeighboursWindow:
    """Fenêtre « Voisins » : voisins directs et nœuds entendus."""

    D_COLS = (("nom", "Nom", 200), ("type", "Type", 80), ("id", "ID", 60), ("snr", "SNR dB", 65),
              ("snr_moy", "SNR moy.", 65), ("rssi", "RSSI dBm", 70), ("paquets", "Paquets", 60),
              ("derniere", "Dernière réception", 135), ("age", "", 80), ("source", "Source", 170))
    N_COLS = (("nom", "Nom", 200), ("id", "ID", 55), ("type", "Type", 80), ("sauts", "Sauts", 50), ("sauts_min", "Min", 40),
              ("snr", "SNR dB", 65), ("rssi", "RSSI dBm", 70), ("derniere", "Dernière réception", 135),
              ("age", "", 90), ("position", "Position", 140), ("sources", "Source", 150))

    def __init__(self, app):
        self.app = app
        self.nb = app.worker.nb
        self.sort = {"d": ("derniere", True), "n": ("derniere", True)}
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Voisins")
        w.geometry(taille(1080, 680))
        w.protocol("WM_DELETE_WINDOW", self.close)

        top = ttk.Frame(w, padding=(6, 6, 6, 0))
        top.pack(fill="x")
        self.info = tk.StringVar()
        ttk.Button(top, text="Fermer", command=self.close).pack(side="right")
        ttk.Button(top, text="Lire les contacts du compagnon", command=self.read_contacts).pack(side="right", padx=4)
        b0 = ttk.Button(top, text="M'annoncer", command=self.advert_both)
        b0.pack(side="right", padx=(0, 12))
        Tooltip(b0, "Envoie l'annonce de ton compagnon aux voisins directs (0 saut, pas relayée), puis, quelques "
                    "secondes plus tard, à tout le réseau (flood, relayée par les répéteurs).")
        ttk.Label(top, textvariable=self.info, foreground="#555").pack(side="left", fill="x", expand=True)

        f1 = ttk.LabelFrame(w, text="Voisins directs (0 saut) — entendus sans relais — double-clic = fiche du nœud", padding=4)
        f1.pack(fill="both", expand=True, padx=6, pady=(6, 3))
        self.t1 = self._tree(f1, self.D_COLS, "d", 7)
        f2 = ttk.LabelFrame(w, text="Nœuds entendus — double-clic = fiche du nœud, clic droit = autres actions (carte…)", padding=4)
        f2.pack(fill="both", expand=True, padx=6, pady=(3, 3))
        ff = ttk.Frame(f2)
        ff.pack(fill="x", pady=(0, 4))
        ttk.Label(ff, text="Filtrer :").pack(side="left")
        self.filt = tk.StringVar()
        fe = ttk.Entry(ff, textvariable=self.filt, width=30)
        fe.pack(side="left", padx=4)
        fe.bind("<KeyRelease>", lambda e: self.refresh())
        ttk.Button(ff, text="Effacer", command=lambda: (self.filt.set(""), self.refresh())).pack(side="left")
        self.filt_info = ttk.Label(ff, foreground="#777",
                                   text="un morceau du nom, de l'ID, du type ou des sources (ex. tchs)")
        self.filt_info.pack(side="left", padx=8)
        ttk.Button(ff, text="Annonce flood (tout le réseau)",
                   command=lambda: self.advert(True)).pack(side="right")
        self.t2 = self._tree(f2, self.N_COLS, "n", 12)
        self.t1.bind("<Double-1>", lambda e: self.open_info(self.t1, "d", e))
        self.t2.bind("<Double-1>", lambda e: self.open_info(self.t2, "n", e))
        self.menu = tk.Menu(self.win, tearoff=0)
        self.t1.bind("<Button-3>", lambda e: self.popup(e, self.t1, "d"))
        self.t2.bind("<Button-3>", lambda e: self.popup(e, self.t2, "n"))
        ttk.Label(w, padding=(6, 0, 6, 6), foreground="#888", wraplength=ech(1050), text=(
            "SNR et RSSI = qualité du DERNIER saut radio (du dernier répéteur vers ton compagnon). "
            "Sauts = nombre de répéteurs traversés par le dernier paquet reçu de ce nœud. "
            f"ID = {self.nb.hb} premier(s) octet(s) de la clé publique, comme dans les chemins des paquets relayés "
            "(réglage \"hash_octets\" dans config.json). 📝 = une note est enregistrée pour ce nœud "
            "(clic droit > Infos…).")).pack(anchor="w")
        self.refresh()
        self._tick()

    def _tree(self, parent, cols, which, height):
        fr = ttk.Frame(parent)
        fr.pack(fill="both", expand=True)
        t = ttk.Treeview(fr, columns=[c[0] for c in cols], show="headings", height=height)
        for cid, title, width in cols:
            t.heading(cid, text=title, command=lambda c=cid: self.sort_by(which, c))
            t.column(cid, width=ech(width), anchor="w" if cid in ("nom", "sources", "source", "position", "derniere", "age")
                     else "center")
        sb = ttk.Scrollbar(fr, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        t.pack(side="left", fill="both", expand=True)
        return t

    def _tick(self):
        if self.win.winfo_exists():
            self.refresh()
            self.win.after(3000, self._tick)

    def close(self):
        self.app.nb_win = None
        self.win.destroy()

    def sort_by(self, which, col):
        cur, rev = self.sort[which]
        self.sort[which] = (col, not rev if cur == col else col in ("derniere", "snr", "snr_moy", "rssi",
                                                                      "paquets"))
        self.refresh()

    @staticmethod
    def _sortkey(v):
        if v is None or v == "":
            return (1, 0, "")
        if isinstance(v, (int, float)):
            return (0, v, "")
        return (0, 0, str(v).removeprefix(NOTE_MARK).lower())

    def refresh(self):
        nodes, direct, since, packets = self.nb.snapshot()
        # seulement ceux reçus un jour par la radio, pas plus vieux que le réglage ; les autres gardent leur fiche
        nodes = {k: n for k, n in nodes.items() if entendu(n)}
        try:
            jours = float(self.app.cfg.get("arch_voisins_jours") or 0)
        except (TypeError, ValueError):
            jours = 0
        lim = (datetime.datetime.now() - datetime.timedelta(days=jours)).strftime(DT_FMT) if jours > 0 else ""
        vieux = {k for k, n in nodes.items() if "" < (n.get("derniere") or n.get("derniere_annonce") or "") < lim}
        mods = len(nodes) - len(vieux)
        self.info.set(f"Depuis le {date_fr(since)} — {len(direct)} voisin(s) direct(s), {mods} nœud(s) entendu(s), "
                      f"{packets} paquet(s) radio reçu(s) depuis le lancement")
        # voisins directs
        rows = []
        for pid, d in direct.items():
            names = [d["nom"]] if d.get("nom") else self.nb.names_for(pid)
            moy = d["snr_total"] / d["snr_nb"] if d.get("snr_nb") else None
            rows.append({"_id": pid, "nom": (NOTE_MARK if not pid.startswith("nom:") and has_note(node_id=pid)
                                             else "") + (" / ".join(names) if names else "(inconnu)"),
                         "type": ", ".join(self.nb.types_for(pid)) if not pid.startswith("nom:") else "",
                         "id": "" if pid.startswith("nom:") else pid, "snr": d.get("snr"),
                         "snr_moy": round(moy, 1) if moy is not None else None, "rssi": d.get("rssi"),
                         "paquets": d.get("paquets"), "derniere": d.get("derniere", ""),
                         "age": _age(d.get("derniere")),
                         "source": ", ".join(x for x in (
                             "radio" if d.get("paquets") else "",
                             "contact (route directe)" if d.get("route_directe") else "") if x)})
        self._fill(self.t1, self.D_COLS, rows, "d")
        # nœuds entendus
        rows = []
        self.positions = {}
        for k, n in nodes.items():
            pos = ""
            if n.get("lat") and n.get("lon"):
                pos = f"{n['lat']:.5f}, {n['lon']:.5f}"
            sauts = n.get("sauts", n.get("sauts_route"))
            noted = has_note(n.get("cle"), None if n.get("cle") else k, n.get("nom")) or any(
                has_note(None, None, o) for o in n.get("anciens_noms", []))
            ex = f" (ex-{', ex-'.join(n['anciens_noms'])})" if n.get("anciens_noms") else ""
            rows.append({"_id": k, "nom": (NOTE_MARK if noted else "") + (n.get("nom") or k[:12]) + ex,
                         "id": n["cle"][:2 * self.nb.hb] if n.get("cle") else "",
                         "type": NODE_TYPES.get(n.get("type"), ""),
                         "sauts": sauts, "sauts_min": n.get("sauts_min"), "snr": n.get("snr"),
                         "rssi": n.get("rssi"),
                         "derniere": n.get("derniere") or n.get("derniere_annonce", ""),
                         "age": _age(n.get("derniere") or n.get("derniere_annonce")),
                         "position": pos, "sources": ", ".join(
                             SOURCES_WEB.get(s, s).replace("repris du module", "compagnon") for s in n.get("sources", []))})
            if pos:
                self.positions[k] = (n["lat"], n["lon"])
        q = self.filt.get().strip().lower()
        if q:
            total = len(rows)
            rows = [r for r in rows if q in " ".join(str(r.get(c) or "") for c in      # les anciens aussi
                                                    ("nom", "id", "type", "sources")).lower()]
            self.filt_info.configure(text=f"{len(rows)} / {total} nœud(s)")
        else:
            rows = [r for r in rows if r["_id"] not in vieux]
            self.filt_info.configure(text="un morceau du nom, de l'ID, du type ou des sources (ex. tchs)")
        self._fill(self.t2, self.N_COLS, rows, "n")

    def _fill(self, tree, cols, rows, which):
        col, rev = self.sort[which]
        rows.sort(key=lambda r: self._sortkey(r.get(col)), reverse=rev)
        rows.sort(key=lambda r: r.get(col) in (None, ""))        # sans valeur (jamais entendu…) : toujours à la fin
        sel = tree.selection()
        tree.delete(*tree.get_children())
        for i, r in enumerate(rows):
            vals = []
            for cid, _, _ in cols:
                v = date_fr(r.get(cid)) if cid == "derniere" else r.get(cid)     # tri déjà fait sur la date brute
                vals.append("" if v is None else (f"{v:g}" if isinstance(v, float) else v))
            tree.insert("", "end", iid=r.get("_id", str(i)), values=vals)
        try:
            tree.selection_set([x for x in sel if tree.exists(x)])
        except Exception:
            pass

    def popup(self, event, tree, which):
        iid = tree.identify_row(event.y)
        if not iid:
            return
        tree.selection_set(iid)
        self.menu.delete(0, "end")
        nodes, _, _, _ = self.nb.snapshot()
        if which == "n":
            self.menu.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, iid))
            if iid in self.positions:
                self.menu.add_command(label="Voir sur la carte", command=lambda: self.open_map(None))
            n = nodes.get(iid, {})
            rid = n.get("cle") or ("" if iid.startswith("nom:") else iid)
            if rid and n.get("type") not in (1, 4):          # pas pour un compagnon ou un capteur
                name = n.get("nom") or rid[:12]
                self.menu.add_command(label="Émetteurs partis par ce relais…",
                                      command=lambda: open_repeater_senders(self.app, rid, name))
                self.menu.add_command(label="Ping (trace)…", command=lambda: open_ping(self.app, rid, name))
            if n.get("nom") and (n.get("type") == 1 or (not n.get("cle") and n.get("type") is None)):
                # compagnon, ou émetteur connu seulement par son nom (vu dans les messages)
                self.menu.add_command(label="Relais d'où il émet le plus souvent…",
                                      command=lambda: open_sender_relays(self.app, n["nom"]))
            self.menu.add_separator()
            self.menu.add_command(label="Supprimer…", command=lambda: self.supprimer(iid))
        else:
            # un identifiant court peut correspondre à plusieurs nœuds
            cands = [(k, n.get("nom") or k[:12]) for k, n in nodes.items()
                     if (iid.startswith("nom:") and n.get("nom") == iid[4:])
                     or (not iid.startswith("nom:") and n.get("cle", "").startswith(iid))]
            if len(cands) <= 1:
                k = cands[0][0] if cands else None
                self.menu.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, k, iid))
            else:
                sub = tk.Menu(self.menu, tearoff=0)
                for k, name in sorted(cands, key=lambda c: self.nb.rang(nodes[c[0]])):
                    sub.add_command(label=name, command=lambda k=k: NodeInfoWindow(self.app, k, iid))
                self.menu.add_cascade(label=f"Infos ({len(cands)} nœuds avec cet ID)", menu=sub)
            comps = [nodes[k].get("nom") for k, _ in cands if nodes[k].get("type") == 1 and nodes[k].get("nom")]
            if iid.startswith("nom:"):
                comps = comps or [iid[4:]]
            if not iid.startswith("nom:") and len(comps) < len(cands) or not cands and not iid.startswith("nom:"):
                name = cands[0][1] if len(cands) == 1 else f"relais {iid}"
                self.menu.add_command(label="Émetteurs partis par ce relais…",
                                      command=lambda: open_repeater_senders(self.app, iid, name))
                rid = nodes[cands[0][0]].get("cle") or iid if len(cands) == 1 else iid
                self.menu.add_command(label="Ping (trace)…", command=lambda: open_ping(self.app, rid, name))
            for cn in comps[:5]:
                self.menu.add_command(label=f"Relais d'où émet {cn} le plus souvent…" if len(comps) > 1 else
                                      "Relais d'où il émet le plus souvent…",
                                      command=lambda cn=cn: open_sender_relays(self.app, cn))
        try:
            self.menu.tk_popup(event.x_root, event.y_root)
        finally:
            if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
                self.menu.grab_release()

    def supprimer(self, k):
        """Retire un nœud de la liste avec sa note, après confirmation ; aussi des contacts du compagnon si on le veut."""
        nodes = self.nb.snapshot()[0]
        n = nodes.pop(k, None)
        if n is None:
            return
        cle, nom, w = n.get("cle") or "", n.get("nom") or k[:12], self.app.worker
        suite = "\n\nS'il est encore entendu, il reviendra dans la liste."
        notes = notes_du_noeud(k, n, nodes.values())
        if notes:
            t = " / ".join(" ".join(x.split()) for x in notes.values())
            suite = f"\n\nSa note sera effacée aussi : « {t[:150]}{'…' if len(t) > 150 else ''} »" + suite

        def retirer():
            self.nb.oublier(k)
            if notes:
                oublier_notes(notes)
        aussi = False
        if w.is_connected() and w.contact_connu(cle):
            aussi = messagebox.askyesnocancel("TiltoCore", f"Supprimer {nom} des nœuds entendus ?\n\nIl est aussi dans les contacts "
                                              "de ton compagnon :\nOui = le supprimer aussi du compagnon\nNon = seulement de cette "
                                              "liste (il reviendra à la prochaine lecture des contacts)" + suite, parent=self.win)
            if aussi is None:
                return
        elif not messagebox.askyesno("TiltoCore", f"Supprimer {nom} des nœuds entendus ?" + suite, parent=self.win):
            return
        if not aussi:
            retirer()
            self.refresh()
            return

        def fini(fu):
            try:
                fu.result()
                err = None
            except Exception as e:
                err = str(e) or "pas de réponse du compagnon"

            def show():
                if err:
                    messagebox.showerror("TiltoCore", f"{nom} n'est pas supprimé : {err}")
                    return
                retirer()
                self.app.status_var.set(f"{nom} supprimé de la liste et du compagnon")
                if self.win.winfo_exists():
                    self.refresh()
            self.app.ui_queue.put(("call", {"fn": show}))
        w.submit(w.remove_contact(cle)).add_done_callback(fini)

    def open_info(self, tree, which, event):
        """Double-clic sur une ligne : fiche info du nœud (répéteur, compagnon…)."""
        iid = tree.identify_row(event.y)
        if not iid:
            return
        if which == "n":
            NodeInfoWindow(self.app, iid)
            return
        nodes, _, _, _ = self.nb.snapshot()
        cands = [k for k, n in nodes.items()
                 if (iid.startswith("nom:") and n.get("nom") == iid[4:])
                 or (not iid.startswith("nom:") and n.get("cle", "").startswith(iid))]
        if len(cands) > 1:                      # identifiant court partagé : le menu propose le choix
            self.popup(event, tree, which)
            return
        NodeInfoWindow(self.app, cands[0] if cands else None, iid)

    def open_map(self, _evt):
        sel = self.t2.selection()
        if sel and sel[0] in self.positions:
            lat, lon = self.positions[sel[0]]
            if self.app.cfg.get("carte") == "osm":
                url = f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=13/{lat}/{lon}"
            else:
                url = f"https://www.google.com/maps?q={lat},{lon}"
            self.app.open_url(url)

    def not_connected(self):
        """Module non connecté : message dans la fenêtre et en rouge en bas de la fenêtre principale."""
        self.info.set("Compagnon non connecté : « Liaison compagnon… » (fenêtre principale) pour le connecter.")
        self.app.warn("Compagnon non connecté : « Liaison compagnon… » pour le connecter.")

    def advert(self, flood):
        """Envoie l'annonce de ton compagnon : 0 saut (voisins directs) ou flood (relayée dans tout le réseau)."""
        if not self.app.connected:
            self.not_connected()
            return
        self.info.set("Envoi de l'annonce…")
        fut = self.app.worker.submit(self.app.worker.console("floodadv" if flood else "advert"))

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("status", {"text": f"{res} — {datetime.datetime.now():%H:%M:%S}"}))
        fut.add_done_callback(done)
        log.info("Annonce %s demandée depuis la fenêtre Voisins", "flood" if flood else "0 saut")

    def advert_both(self):
        """M'annoncer : annonce 0 saut (voisins directs), puis annonce flood (tout le réseau)."""
        if not self.app.connected:
            self.not_connected()
            return
        self.info.set("Annonce 0 saut, puis flood…")
        w = self.app.worker

        async def seq():
            r0 = await w.console("advert")
            await asyncio.sleep(3)                 # laisse passer la première avant d'occuper la radio
            r1 = await w.console("floodadv")
            return f"Annonce 0 saut : {r0} · flood : {r1}"
        fut = w.submit(seq())

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("status", {"text": f"{res} — {datetime.datetime.now():%H:%M:%S}"}))
        fut.add_done_callback(done)
        log.info("M'annoncer (0 saut puis flood) demandé depuis la fenêtre Voisins")

    def read_contacts(self):
        if not self.app.connected:
            self.not_connected()
            return
        self.info.set("Lecture des contacts du compagnon…")
        self.app.worker.submit(self.app.worker.read_contacts())


NOMMAGE_URL = "https://tchiniss.net/nommage.html"     # règle de nommage (générateur local : NomWindow)


def open_own_config(app):
    """Ouvre « Mon compagnon » (le résultat s'affiche dans sa console) et son choix de configuration."""
    app.open_node()
    if getattr(app, "node_win", None):
        app.node_win.config_model()


class MyNodeWindow:
    """Fenêtre « Mon compagnon » : infos du module connecté et console de commandes."""

    PRESETS = [   # (libellé, commande, explication)
        ("ver", "ver", "Version du firmware, date de compilation et modèle du compagnon."),
        ("info", "info", "Résumé : nom, clé publique, réglages radio, position, région."),
        ("bat", "bat", "Tension de la batterie, pourcentage estimé et stockage utilisé."),
        ("stats", "stats", "Durée de fonctionnement, bruit de fond, dernier RSSI/SNR, "
                           "temps d'émission et nombre de paquets reçus/envoyés."),
        ("capteurs", "telemetry", "Valeurs des capteurs du compagnon (tension, température…)."),
        ("heure", "time", "Heure du compagnon et écart avec l'horloge du PC."),
        ("régler l'heure", "clock sync", "Règle l'horloge du compagnon sur celle du PC. "
                                         "Utile si l'écart dépasse une minute."),
        ("annonce 0 saut", "advert", "Annonce locale : envoie une annonce de ton compagnon aux voisins directs seulement (0 saut)."),
        ("annonce flood", "floodadv", "Envoie une annonce relayée par les répéteurs dans tout le réseau. "
                                      "À utiliser avec modération."),
        ("contacts", "contacts 20", "Liste les 20 contacts mis à jour le plus récemment "
                                    "(pour un autre nombre : tape contacts <nombre>)."),
        ("canaux", "channels", "Liste les canaux enregistrés dans le compagnon."),
        ("nom…", "name ", "Change le nom de ton compagnon : complète avec le nouveau nom puis Entrée."),
        ("puissance…", "tx ", "Puissance d'émission en dBm : complète avec la valeur "
                              "(ex. tx 22). Demande une confirmation."),
        ("radio…", "radio ", "Paramètres radio : fréquence MHz, BW kHz, SF, CR. Sans valeur, affiche "
                             "les réglages actuels. Attention : de mauvais réglages coupent le nœud du réseau."),
        ("région {region}", "region {region}", "Règle la région par défaut du compagnon sur « {region} » "
                                               "(portée des messages relayés). Demande une confirmation."),
        ("hash {hash} octets", "hash {hash}", "Identifiants de nœud sur {hash} octets dans les chemins "
                                              "(valeur utilisée par le réseau). Demande une confirmation."),
        ("position du PC", "@pcpos", "Règle la position du compagnon sur celle du PC (service de localisation), "
                                     "l'enregistre dans le compagnon, envoie une annonce flood et met la carte "
                                     "MeshCore à jour. Pour une autre position : tape coords <lat> <lon>."),
        ("partager position", "partage oui", "Met la position du compagnon dans ses annonces : elle devient visible "
                                             "par tout le réseau et sur la carte MeshCore. Demande une confirmation.\n"
                                             "Pour arrêter : partage non"),
        ("redémarrer", "reboot", "Redémarre le compagnon ; TiltoCore se reconnecte tout seul (≈ 1 min)."),
        ("cli…", "cli ", "Envoie une commande brute à la console du firmware (si elle existe)."),
        ("aide", "help", "Affiche toutes les commandes disponibles."),
    ]
    CONFIRM = {"reboot": "Redémarrer le compagnon ?",
               "region": "Modifier la région par défaut du compagnon ?",
               "région": "Modifier la région par défaut du compagnon ?",
               "hash": "Modifier la taille des identifiants dans les chemins ?\n\n"
                       "Elle doit être la même que celle utilisée par le réseau.",
               "radio": "Modifier les paramètres radio ?\n\nDe mauvais réglages coupent ton compagnon du réseau.",
               "partage": "Modifier le partage de la position dans les annonces ?\n\nAvec « oui », la position du "
                          "compagnon est visible par tout le réseau et sur la carte MeshCore.",
               "tx": "Modifier la puissance d'émission ?"}

    def __init__(self, app):
        self.app = app
        self.history, self.hpos = [], 0
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — Mon compagnon")
        w.geometry(taille(1000, 720))
        w.protocol("WM_DELETE_WINDOW", self.close)

        corps = corps_defilant(w)
        top = ttk.Frame(corps, padding=(8, 8, 8, 0))
        top.pack(fill="x")
        info_f = ttk.LabelFrame(top, text="Informations", padding=6)
        info_f.pack(side="left", fill="both", expand=True)
        self.info_box = ttk.Frame(info_f)
        self.info_box.pack(fill="both", expand=True, anchor="nw")
        bar = ttk.Frame(info_f)
        bar.pack(fill="x", pady=(4, 0))
        ttk.Button(bar, text="Actualiser", command=self.refresh).pack(side="left")
        ttk.Button(bar, text="Firmware…", command=lambda: FirmwareWindow.open(self.app, getattr(self, "dev", {}))
                   ).pack(side="left", padx=(6, 0))
        bc = ttk.Button(bar, text="Configuration…", command=self.config_model)
        bc.pack(side="left", padx=(6, 0))
        Tooltip(bc, "Envoie un modèle de configuration à ce compagnon (radio, puissance, région, hash) :\n"
                    "« Wallonie 868 », « Wallonie 433 » ou un modèle à toi. Le nom, la clé, les contacts et les\n"
                    "canaux ne changent pas.")
        self.btn_extr = ttk.Button(bar, text="Extraire la config", command=self.extraire)
        self.btn_extr.pack(side="right")
        Tooltip(self.btn_extr, "Lit et garde sur ce PC : réglages, région, canaux, contacts et clé privée.\n"
                               "Rien ne change dans le compagnon et rien ne passe par la radio.\n"
                               "À retrouver dans Outils > « Modules extraits… ».")
        self.btn_adv = ttk.Button(bar, text="M'annoncer", command=self.annoncer)
        self.btn_adv.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_adv, "Envoie l'annonce de ton compagnon aux voisins directs (0 saut, pas relayée), puis, 3 secondes\n"
                              "plus tard, à tout le réseau (flood, relayée par les répéteurs).")
        self.when = ttk.Label(bar, foreground="#888")
        self.when.pack(side="left", padx=8)
        qr_f = ttk.LabelFrame(top, text="Mon contact", padding=6)
        qr_f.pack(side="right", fill="y", padx=(8, 0))   # placé avant les infos : jamais rogné
        info_f.pack_forget()
        info_f.pack(side="left", fill="both", expand=True)
        self.qr = ttk.Label(qr_f, text="")
        self.qr.pack()
        self.qr_txt = ttk.Label(qr_f, foreground="#888", justify="center",
                                text="à scanner avec\nl'appli MeshCore\npour m'ajouter\ncomme contact")
        self.qr_txt.pack()
        ttk.Button(qr_f, text="Copier le lien", command=self.copy_link).pack(pady=(4, 0))
        self.link = ""

        cf = ttk.LabelFrame(corps, text="Console", padding=6)
        cf.pack(fill="both", expand=True, padx=8, pady=8)
        self.avf = ttk.Frame(cf)                 # avancement de « Extraire la config », caché sinon
        self.avb = ttk.Progressbar(self.avf, mode="determinate", length=260)
        self.avb.pack(side="left", fill="x", expand=True)
        self.avl = ttk.Label(self.avf, width=24, anchor="w")
        self.avl.pack(side="left", padx=(8, 0))
        # le bas d'abord : sur un petit écran, c'est la console qui rétrécit, jamais la ligne de commande ni les boutons
        ttk.Label(cf, foreground="#888", text="Les boutons sans « … » envoient la commande tout de suite ; ceux avec « … » "
                  "remplissent la ligne : complète puis Entrée. Flèches haut/bas : historique.").pack(
            side="bottom", anchor="w", pady=(4, 0))
        pf = ttk.Frame(cf)
        pf.pack(side="bottom", fill="x")
        ef = ttk.Frame(cf)
        ef.pack(side="bottom", fill="x", pady=(6, 4))
        tf = ttk.Frame(cf)
        tf.pack(fill="both", expand=True)
        self.out = tk.Text(tf, height=4, wrap="word", font=(MONO_FONT, 10), bg="#101418", fg="#d7e0e8",
                           insertbackground="#d7e0e8", state="disabled")
        sb = ttk.Scrollbar(tf, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.out.pack(side="left", fill="both", expand=True)
        self.out.tag_configure("cmd", foreground="#7fd1ff")
        self.out.tag_configure("err", foreground="#ff8a80")
        self.out.tag_configure("warn", foreground="#ffd54f")
        self.out.tag_configure("ok", foreground="#a5d6a7")
        self.out.tag_configure("lien", foreground="#79c0ff", underline=True)
        self.out.tag_bind("lien", "<ButtonRelease-1>", lambda e: self.voir_extraits())
        self.out.tag_bind("lien", "<Enter>", lambda e: self.out.configure(cursor="hand2"))
        self.out.tag_bind("lien", "<Leave>", lambda e: self.out.configure(cursor=""))
        ttk.Label(ef, text=">", font=(MONO_FONT, 11, "bold")).pack(side="left")
        self.cmd = ttk.Entry(ef, font=(MONO_FONT, 11))
        self.cmd.pack(side="left", fill="x", expand=True, padx=4)
        self.cmd.bind("<Return>", lambda e: self.send())
        self.cmd.bind("<Up>", lambda e: self.hist(-1))
        self.cmd.bind("<Down>", lambda e: self.hist(1))
        ttk.Button(ef, text="Envoyer", command=self.send).pack(side="left")
        self.preset_btns = []
        for i, (label, text, tip) in enumerate(self.PRESETS):
            b = ttk.Button(pf, width=14)
            b.grid(row=i // 7, column=i % 7, padx=1, pady=1, sticky="we")
            self.preset_btns.append((b, Tooltip(b, ""), label, text, tip))
        self.update_presets()
        for col in range(7):
            pf.columnconfigure(col, weight=1)
        self.write("TiltoCore — console du nœud. Tape help pour la liste des commandes.\n")
        self.refresh()
        self.cmd.focus_set()

    def close(self):
        self.app.node_win = None
        self.win.destroy()

    def avance(self, quoi, fait=0, total=0):
        """Barre et compteur au-dessus de la console pendant « Extraire la config » ; quoi = None : les enlève."""
        try:
            if quoi is None:
                self.avf.pack_forget()
                return
            if not self.avf.winfo_manager():
                self.avf.pack(fill="x", pady=(0, 4), before=self.out.master)
            self.avb.configure(maximum=max(1, total), value=min(fait, max(1, total)) if total else 0)
            self.avl.configure(text=f"{quoi} : {fait}/{total}" if total else f"{quoi} : {fait}" if fait else f"{quoi}…")
        except (tk.TclError, AttributeError):    # fenêtre fermée entre-temps
            pass

    def annoncer(self):
        """M'annoncer : annonce 0 saut (voisins directs), puis 3 s après, annonce flood (tout le réseau)."""
        if not self.app.connected:
            self.write("\nCompagnon non connecté.\n", "err")
            return
        self.btn_adv.configure(state="disabled")
        self.write("> m'annoncer (0 saut, puis flood)\n", "cmd")
        w = self.app.worker

        def ui(fn):
            def sur():
                try:
                    fn()
                except tk.TclError:              # fenêtre fermée entre-temps
                    pass
            self.app.ui_queue.put(("call", {"fn": sur}))

        async def seq():
            try:
                for quoi, c in (("0 saut", "advert"), ("flood", "floodadv")):
                    if c == "floodadv":
                        await asyncio.sleep(3)   # laisse passer la première avant d'occuper la radio
                    try:
                        res = str(await w.console(c))
                    except Exception as e:
                        res = f"Erreur : {e}"
                    ui(lambda q=quoi, r=res: self.write(f"  {q}  →  {r}\n", "err" if r.startswith("Erreur") else None))
            finally:
                ui(lambda: (self.write("\n"), self.btn_adv.configure(state="normal")))
        w.submit(seq())
        log.info("M'annoncer (0 saut puis flood) demandé depuis « Mon compagnon »")

    def extraire(self):
        """Configuration complète du compagnon gardée dans modules_extraits.json."""
        if not self.app.connected:
            self.write("\nCompagnon non connecté.\n", "err")
            return
        self.btn_extr.configure(state="disabled")
        self.avance("réglages", 0, 0)
        vu = [0.0]

        def dire(quoi, fait, total):
            if fait in (0, 1, total) or time.time() - vu[0] > 0.1:          # au plus 10 fois par seconde
                vu[0] = time.time()
                self.app.ui_queue.put(("call", {"fn": lambda: self.avance(quoi, fait, total)}))
        self.write("\nLecture de la configuration du compagnon (les contacts peuvent prendre quelques secondes)…\n", "info")

        async def seq():
            try:
                x, err = await extraire_compagnon(self.app, dire), ""
            except Exception as e:
                log.exception("Extraction du compagnon")
                x, err = {}, str(e) or "pas de réponse"

            def fini():
                try:
                    self.btn_extr.configure(state="normal")
                    self.avance(None)
                    if err:
                        self.write(f"Extraction impossible : {err}. Rien n'a été enregistré.\n", "err")
                        return
                    log.info("Extraction du compagnon %s : %d canaux, %d contacts, pas lu : %s", x["nom"], len(x.get("canaux") or []),
                             len(x.get("contacts") or []), ", ".join(x["manque"]) or "rien")
                    self.write("✔ Enregistré dans « ", "ok")
                    self.write("Modules extraits…", "lien")
                    self.write(f" » : {len(x['reglages'])} réglages, {len(x.get('canaux') or [])} canaux, "
                               f"{len(x.get('contacts') or [])} contacts"
                               + (".\n" if "clé privée" in x["manque"] else ", clé privée.\n"), "ok")
                    if x["manque"]:
                        self.write(f"Pas lu cette fois : {', '.join(x['manque'])}. Une lecture précédente est gardée, sinon réessaie.\n", "warn")
                except tk.TclError:              # fenêtre fermée entre-temps
                    pass
                if self.app.__dict__.get("extraits_win") is not None:
                    self.app.extraits_win.refresh()
            self.app.ui_queue.put(("call", {"fn": fini}))
        self.app.worker.submit(seq())

    def voir_extraits(self):
        e = ExtraitsWindow.open(self.app)
        mc = self.app.worker.mc
        k = str(((mc.self_info or {}) if mc else {}).get("public_key") or "").lower()
        if k and e.t.exists(k):
            e.t.selection_set(k)
            e.t.see(k)

    # ---------------------------------------------------------- configuration
    def config_model(self):
        """Modèle de configuration (type compagnon) proposé selon la bande du compagnon, puis envoyé par la console."""
        if not self.app.connected or not self.app.worker.mc:
            messagebox.showinfo("TiltoCore", "Le compagnon n'est pas connecté.", parent=self.win)
            return
        if fw_zeph((getattr(self, "dev", None) or {}).get("ver")):
            messagebox.showinfo("TiltoCore", ZEPH_CONF, parent=self.win)
            return
        si = self.app.worker.mc.self_info or {}
        sel = conf_pour_bande(modeles_config(), "compagnon", bande_freq(si.get("radio_freq")),
                              self.app.cfg.get("modele_config_compagnon"))
        config_model_dialog(self.app, self.win, sel, "compagnon", [], self.config_apply,
                            wkey=("modele_config", "compagnon"), apply_label="Appliquer au compagnon",
                            canaux=self.app.cfg.get("modele_canaux") or "Aucun")

    def config_apply(self, label, cmds, _region=None, canaux="Aucun"):
        """Confirmation (valeur actuelle → nouvelle), puis envoi des commandes une par une."""
        w = self.app.worker
        lignes = modeles_canaux().get(canaux) or []
        if not cmds and not lignes:
            return
        if not self.app.connected or not w.mc:
            messagebox.showinfo("TiltoCore", "Le compagnon n'est plus connecté.", parent=self.win)
            return
        bil = bilan_canaux(self.app, lignes) if lignes else None
        si = w.mc.self_info or {}
        txmax = si.get("max_tx_power")
        out, lines = [], []
        tm = ("telemetry_mode_base", "telemetry_mode_loc", "telemetry_mode_env")

        def oui_non(v):
            return None if v is None else "oui" if v else "non"
        for c in cmds:
            m = re.match(r"tx\s+(-?\d+)\s*$", c)
            note = ""
            if m and isinstance(txmax, (int, float)) and int(m.group(1)) > txmax:
                c = f"tx {int(txmax)}"             # au-delà du maximum, le compagnon refuserait la commande
                note = f"   (maximum de ce compagnon, au lieu de {m.group(1)})"
            k = c.split()[0].lower()
            cur = {"radio": " ".join(f"{si[x]:g}" for x in ("radio_freq", "radio_bw", "radio_sf", "radio_cr"))
                   if all(isinstance(si.get(x), (int, float)) for x in ("radio_freq", "radio_bw", "radio_sf",
                                                                      "radio_cr")) else None,
                   "tx": str(si["tx_power"]) if si.get("tx_power") is not None else None,
                   "region": w.default_scope or "aucune",
                   "partage": oui_non(si.get("adv_loc_policy")), "ajout-manuel": oui_non(si.get("manual_add_contacts")),
                   "multiacks": str(si["multi_acks"]) if si.get("multi_acks") is not None else None,
                   "acces-telemetrie": " ".join(str(si[x]) for x in tm) if all(si.get(x) is not None for x in tm) else None,
                   }.get(k)
            if cur is not None:
                new = c.split(None, 1)[1].strip() if len(c.split()) > 1 else ""
                note += "   (déjà réglé)" if new == cur.lstrip("#") else f"   (actuel : {cur})"
                if k == "partage" and new == "oui" and cur == "non":
                    note += "   ATTENTION : sa position sera visible sur le réseau"
            out.append(c)
            lines.append(c + note)
        rd, mhz = cmds_radio(out), si.get("radio_freq")
        warn = ""
        if rd and bande_freq(mhz) and bande_freq(rd[0]) and bande_freq(rd[0]) != bande_freq(mhz):
            warn = (f"\n\nATTENTION : ce compagnon est réglé sur {mhz:g} MHz, mais le modèle est en "
                    f"{bande_freq(rd[0])} MHz. Vérifie que la carte ET l'antenne sont faites pour le "
                    f"{bande_freq(rd[0])} MHz (c'est écrit sur la carte ou sur sa boîte).")
        warn += alerte_radio(self.app, out, radio_compagnon(self.app))
        parts = [f"Configuration « {label} » :\n" + "\n".join(lines)] if out else []
        if bil:
            parts.append(f"Canaux et contacts « {canaux} » (rien n'est effacé) :\n" + bilan_texte(bil))
        if not messagebox.askyesno("TiltoCore — configuration", f"Appliquer à « {si.get('name', '?')} » ?\n\n"
                                   + "\n\n".join(parts) + warn, parent=self.win,
                                   icon="warning" if warn else "question", default="no" if warn else "yes"):
            return
        if out and not label.startswith("Copie de "):     # une copie se choisit à chaque fois
            self.app.cfg["modele_config_compagnon"] = label
        if canaux not in canaux_copies():
            self.app.cfg["modele_canaux"] = canaux
        if bil:                                    # choisis exprès : plus dans la liste des canaux refusés
            ajoutes = {c["name"] for c in bil["canaux"]}
            self.app.cfg["canaux_refuses"] = [n for n in self.app.cfg.get("canaux_refuses", []) if n not in ajoutes]
        save_config(self.app.cfg)
        self.write("\n" + (f"Configuration « {label} »" if out else "")
                   + (" + " if out and bil else "") + (f"canaux et contacts « {canaux} »" if bil else "")
                   + " : envoi en cours…\n")

        async def seq():
            res = []
            for c in out:
                try:
                    r = await w.console(c)
                except Exception as e:
                    r = f"Erreur : {e}"
                res.append((c, r))
            if bil:
                res += await installer_canaux(self.app, bil, lambda i, n: self.app.ui_queue.put(("call", {
                    "fn": lambda: self.win.winfo_exists() and self.write(f"contacts : {i} / {n}\n")})))
            return res

        def end(f):
            try:
                res = f.result()
            except Exception as e:
                res = [("envoi", f"Erreur : {e}")]
            self.app.ui_queue.put(("call", {"fn": lambda: self.config_done(res)}))
        w.submit(seq()).add_done_callback(end)

    def config_done(self, res):
        try:
            if not self.win.winfo_exists():
                return
        except tk.TclError:
            return
        def bad(r):
            return r.startswith(("Erreur", "Usage")) or "refusée" in r
        for c, r in res:
            self.write(f"> {c}\n", "cmd")
            self.write(r.strip() + "\n", "err" if bad(r) else None)
        n = sum(1 for _c, r in res if bad(r))
        self.write("Rien à ajouter : tout est déjà dans le compagnon.\n\n" if not res else
                   f"{n} réglage(s) sur {len(res)} refusé(s).\n\n" if n else
                   f"Les {len(res)} réglages sont acceptés.\n\n", "err" if n else "ok")
        self.refresh()

    # ---------------------------------------------------------- puce GPS
    def gps_choix(self, on):
        """Allumer (avec confirmation) ou éteindre la puce GPS du compagnon."""
        if on:
            si = (self.app.worker.mc.self_info or {}) if self.app.worker.mc else {}
            if not messagebox.askyesno("TiltoCore — GPS", "Allumer la puce GPS du compagnon ?\n\n"
                                       "Il réglera lui-même sa position, qui remplacera celle enregistrée. Le premier "
                                       "calcul peut prendre plusieurs minutes, à l'extérieur ou près d'une fenêtre. "
                                       "Le GPS consomme de la batterie.\n\n"
                                       + ("La position n'est pas dans tes annonces : elle reste privée tant que tu ne "
                                          "cliques pas sur « partager position »." if si.get("adv_loc_policy") == 0 else
                                          "ATTENTION : ta position est dans tes annonces. Le réseau et la carte "
                                          "MeshCore verront où se trouve le compagnon, aussi quand tu te déplaces."),
                                       parent=self.win):
                return
        self.gps_essais = 0
        self.send("gps " + ("oui" if on else "non"))

    def gps_suivi(self, si):
        """GPS allumé sans position : relit toutes les 30 s (10 minutes au plus), puis annonce la position trouvée."""
        g = self.gps
        if getattr(self, "_gps_after", None):
            try:
                self.win.after_cancel(self._gps_after)
            except tk.TclError:
                pass
            self._gps_after = None
        if not g or not g["on"]:
            self._gps_cherche = False
            return
        if g["fix"]:
            if getattr(self, "_gps_cherche", False):
                self._gps_cherche = False
                self.write(f"✓ GPS : position trouvée, {g['lat']}, {g['lon']}"
                           + (f" (altitude {g['alt']:.0f} m)" if g.get("alt") else "") + ".\n"
                           + ("Elle n'est pas dans tes annonces : bouton « partager position » si tu veux.\n"
                              if si.get("adv_loc_policy") == 0 else "") + "\n", "ok")
            return
        self._gps_cherche = True
        n = self.gps_essais = getattr(self, "gps_essais", 0) + 1
        if n <= 20:
            self._gps_after = self.win.after(30000, self.refresh)
        elif n == 21:
            self.write("GPS : toujours pas de position après 10 minutes. Mets le module à l'extérieur ou près d'une "
                       "fenêtre, puis « Actualiser ».\n\n", "warn")

    # ---------------------------------------------------------- infos
    def refresh(self):
        self.when.configure(text="lecture en cours…")
        fut = self.app.worker.submit(self.app.worker.node_info())
        fut.add_done_callback(lambda f: self.app.ui_queue.put(
            ("node_info", {"info": f.result() if not f.exception() else None})))

    def show_info(self, info):
        for wdg in self.info_box.winfo_children():
            wdg.destroy()
        if not info:
            ttk.Label(self.info_box, text="Compagnon non connecté.").grid(row=0, column=0, sticky="w")
            self.when.configure(text="")
            return
        si, dev = info.get("self") or {}, info.get("device") or {}
        self.dev = dict(dev)
        bat, core = info.get("bat") or {}, info.get("core") or {}
        rad, pk = info.get("radio") or {}, info.get("packets") or {}
        key = si.get("public_key", "")
        rows = [("Nom", si.get("name", "?")),
                ("Type", NODE_TYPES.get(si.get("adv_type"), "?")),
                ("ID / clé", f"{key[:2 * self.app.worker.nb.hb]}   {key[:16]}…" if key else "?"),
                ("Firmware", f"{fw_label(dev.get('ver', '?'))} (compilé le {dev.get('fw_build', '?')}), protocole "
                             f"{dev.get('fw ver', '?')}" if dev else "?"),
                ("Modèle", dev.get("model", "?") if dev else "?")]
        if bat:
            mv = bat.get("level", 0) or 0
            b = (f"{mv / 1000:.2f} V  (~{MeshWorker.battery_pct(mv)} %)" if mv >= 1000
                 else "pas d'accu mesuré (alimenté par l'USB ?)")
            if bat.get("total_kb"):
                b += f"   —   stockage {bat.get('used_kb', 0)} / {bat['total_kb']} Ko"
            rows.append(("Batterie", b))
        rows.append(("Radio", f"{si.get('radio_freq', '?')} MHz, BW {si.get('radio_bw', '?')} kHz, "
                              f"SF{si.get('radio_sf', '?')}, CR{si.get('radio_cr', '?')}, "
                              f"{si.get('tx_power', '?')} dBm (max {si.get('max_tx_power', '?')})"))
        rows.append(("Position", f"{si.get('adv_lat')}, {si.get('adv_lon')}" if si.get("adv_lat") or si.get("adv_lon")
                     else "non réglée"))
        gps = self.gps = info.get("gps")
        if gps:
            rows.append(("Puce GPS", "détectée, éteinte" if not gps["on"] else
                         "allumée, position trouvée" if gps["fix"] else "allumée, cherche les satellites…"))
        self.gps_suivi(si)
        rows.append(("Région", info.get("scope") or "aucune"))
        if dev and dev.get("max_contacts"):
            rows.append(("Capacité", f"{dev.get('max_contacts')} contacts, {dev.get('max_channels')} canaux"))
        if core:
            up = int(core.get("uptime_secs", 0))
            rows.append(("En marche depuis", f"{up // 86400} j {up % 86400 // 3600} h {up % 3600 // 60} min"))
        if rad:
            rows.append(("Radio (mesures)", f"bruit {rad.get('noise_floor', '?')} dBm, dernier RSSI "
                                            f"{rad.get('last_rssi', '?')} dBm / SNR {rad.get('last_snr', '?')} dB, "
                                            f"émission {rad.get('tx_air_secs', '?')} s"))
        if pk:
            rows.append(("Paquets", f"reçus {pk.get('recv', '?')}, envoyés {pk.get('sent', '?')}"))
        t = info.get("time")
        if t and t.get("time"):
            ecart = int(t["time"] - time.time())
            rows.append(("Heure du nœud", f"{datetime.datetime.fromtimestamp(t['time']):%d/%m/%Y %H:%M:%S}"
                                          f"  (écart {ecart:+d} s{' — clock sync conseillé' if ecart < -60 else ' — en avance' if ecart > 60 else ''})"))
        tel = info.get("telemetry")
        rows.append(("Capteurs", ", ".join(lpp_text(x) for x in tel) if tel
                     else "aucun"))
        # région et hash : en rouge s'ils ne correspondent pas à la configuration
        want_reg = str(self.app.cfg.get("region_attendue", "be")).lstrip("#").lower()
        reg = (info.get("scope") or "").lstrip("#")
        rows = [r for r in rows if r[0] != "Région"]
        rows.insert(8, ("Région", (reg or "aucune") + ("" if reg.lower() == want_reg else f"   (attendu : {want_reg})"),
                        reg.lower() != want_reg))
        want_hash = int(self.app.cfg.get("hash_octets", 2) or 2)
        mode = dev.get("path_hash_mode") if dev else None
        hb = mode + 1 if isinstance(mode, int) else None
        rows.insert(9, ("Hash des chemins", (f"{hb} octet(s)" if hb else "inconnu")
                        + ("" if hb == want_hash else f"   (attendu : {want_hash})"), hb != want_hash))
        try:
            self.check_config(si, info, reg, want_reg, hb, want_hash, bat)
        except Exception:
            log.exception("Vérification de la configuration")
        half = (len(rows) + 1) // 2
        for i, row in enumerate(rows):
            k, v = row[0], row[1]
            bad = len(row) > 2 and row[2]
            r, col = (i, 0) if i < half else (i - half, 2)
            ttk.Label(self.info_box, text=k + " :", foreground="#555").grid(
                row=r, column=col, sticky="nw", pady=1, padx=(0 if col == 0 else 14, 0))
            if k == "Position":
                pf = ttk.Frame(self.info_box)
                pf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                la, lo = si.get("adv_lat"), si.get("adv_lon")
                if la or lo:
                    lk = tk.Label(pf, text=v, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
                    lk.bind("<Button-1>", lambda e, a=la, b=lo: webbrowser.open(
                        f"https://www.openstreetmap.org/?mlat={a}&mlon={b}#map=15/{a}/{b}"))
                else:
                    lk = ttk.Label(pf, text=v)
                lk.pack(side="left")
                if key:
                    ck = tk.Label(pf, text="Carte MeshCore", fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
                    ck.bind("<Button-1>", lambda e, kk=key: webbrowser.open(
                        f"https://map.meshcore.io/?public_key={kk}"))
                    ck.pack(side="left", padx=(10, 0))
                if (la or lo) and si.get("adv_loc_policy") == 0:
                    pv = ttk.Label(pf, text="privée", foreground="#c00000")
                    pv.pack(side="left", padx=(10, 0))
                    Tooltip(pv, "Cette position n'est pas dans tes annonces : le réseau et les cartes ne la voient pas.\n"
                                "Pour la rendre publique : bouton « partager position ».")
                continue
            if k == "Puce GPS":
                gf = ttk.Frame(self.info_box)
                gf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                ttk.Label(gf, text=v).pack(side="left")
                on = gps["on"]
                gb = ttk.Button(gf, text="Éteindre" if on else "Utiliser…", command=lambda o=on: self.gps_choix(not o))
                gb.pack(side="left", padx=(10, 0))
                Tooltip(gb, "Éteint la puce GPS (économise la batterie). La dernière position reste." if on else
                        "Allume la puce GPS : le compagnon règle lui-même sa position.")
                continue
            if k == "Nom":
                nf = ttk.Frame(self.info_box)
                nf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                SelLabel(nf, text=v, wraplength=ech(220)).pack(side="left")
                ttk.Button(nf, text="Renommer…", command=self.rename_dialog).pack(side="left", padx=(10, 0))
                continue
            if bad and k in ("Région", "Hash des chemins"):   # en rouge : bouton -> Réglages > MeshCore
                bf = ttk.Frame(self.info_box)
                bf.grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
                SelLabel(bf, text=v, wraplength=ech(220), foreground="#c00000", font=(UI_FONT, 9, "bold")).pack(side="left")
                cmd = f"region {want_reg}" if k == "Région" else f"hash {want_hash}"
                mb = ttk.Button(bf, text="Mettre " + cmd.split()[1], command=lambda c=cmd: self.send(c))
                mb.pack(side="left", padx=(8, 0))
                Tooltip(mb, f"Règle le compagnon (commande « {cmd} »).")
                cb = ttk.Button(bf, text="Configurer…", command=self.open_meshcore_settings)
                cb.pack(side="left", padx=(6, 0))
                Tooltip(cb, "Change la valeur attendue par le programme (Réglages > MeshCore), pas le compagnon.")
                continue
            SelLabel(self.info_box, text=v, wraplength=ech(300), foreground="#c00000" if bad else "black",
                     font=(UI_FONT, 9, "bold" if bad else "normal")
                     ).grid(row=r, column=col + 1, sticky="nw", padx=6, pady=1)
        self.when.configure(text=f"lu à {datetime.datetime.now():%H:%M:%S}")
        self.cur_name = si.get("name", "")
        self.remember_name(self.cur_name)
        if key:
            self.link = contact_url(si.get("name", ""), key, si.get("adv_type") or 1)
            if qrcode is not None:
                self.qr_img = ImageTk.PhotoImage(qr_pil(self.link, box_size=3))
                self.qr.configure(image=self.qr_img)

    def open_meshcore_settings(self):
        """Ouvre les réglages sur l'onglet MeshCore (région du programme, hash)."""
        self.app.open_settings()
        sw = getattr(self.app, "settings_win", None)
        try:
            for tab in sw.nb.tabs():
                if sw.nb.tab(tab, "text") == "MeshCore":
                    sw.nb.select(tab)
        except Exception:
            log.exception("Onglet MeshCore")

    def check_config(self, si, info, reg, want_reg, hb, want_hash, bat):
        """Points de configuration à vérifier, expliqués dans la console (seulement quand la liste change)."""
        cfg = self.app.cfg
        warn = []
        if info.get("heure_msg"):                    # horloge corrigée pendant cette lecture
            self.write(f"\n{info['heure_msg']}\n", "ok" if "mise à l'heure du PC" in info["heure_msg"] else "warn")
        if reg.lower() != want_reg:
            warn.append(("region", f"Région : le programme est réglé sur « {want_reg} », mais le compagnon est en "
                                   f"« {reg or 'aucune'} ». Il faut changer l'un des deux :\n"
                                   f"    – régler le compagnon : bouton « Mettre {want_reg} » à côté de la région ;\n"
                                   f"    – ou changer la région du programme : bouton « Configurer… » "
                                   f"(Réglages > MeshCore)."))
        if hb is not None and hb != want_hash:
            warn.append(("hash", f"Hash des chemins : le compagnon utilise {hb} octet(s), le programme en attend "
                                 f"{want_hash}. Il doit être le même que celui du réseau :\n"
                                 f"    – régler le compagnon : bouton « hash {want_hash} octets » ;\n"
                                 f"    – ou changer la valeur du programme : « Configurer… » (Réglages > MeshCore)."))
        t = info.get("time") or {}
        if t.get("time"):
            ecart = int(t["time"] - time.time())
            if abs(ecart) > 60:
                sens = "d'avance" if ecart > 0 else "de retard"     # (f-string simple : Python 3.8+)
                warn.append(("heure", f"Heure : l'horloge du compagnon a {abs(ecart)} s "
                                      f"{sens} sur le PC. "
                                      + ("MeshCore refuse de la reculer : redémarrer le compagnon peut suffire "
                                         "(bouton « redémarrer »). " if ecart > 0 else
                                         "Bouton « régler l'heure » (clock sync). ")
                                      + f"Une heure fausse "
                                      f"perturbe l'ordre des messages et les annonces."))
        if not (si.get("adv_lat") or si.get("adv_lon")):
            warn.append(("position", "Position : non réglée. Ton compagnon n'apparaît pas sur les cartes"
                                     + (" (ni sur la carte MeshCore publiée par TiltoCore)"
                                        if cfg.get("carte_publier") else "")
                                     + ". Bouton « position du PC », ou tape coords <lat> <lon>."))
        elif si.get("adv_loc_policy") == 0:
            warn.append(("partage", "Position : réglée, mais pas dans tes annonces (réglage d'origine de MeshCore). Ton "
                                    "compagnon n'apparaît pas sur les cartes. Bouton « partager position » si tu veux "
                                    "la rendre publique, puis « annonce flood »."))
        mv = (bat or {}).get("level")
        if mv and mv >= 3000:                       # en dessous : pas d'accu (alimenté par l'USB)
            pc = MeshWorker.battery_pct(mv)
            if pc is not None and pc < 20:
                warn.append(("batterie", f"Batterie : {mv / 1000:.2f} V (~{pc} %). Pense à recharger le compagnon."))
        tx, txmax = si.get("tx_power"), si.get("max_tx_power")
        if isinstance(tx, (int, float)) and isinstance(txmax, (int, float)) and tx > txmax:
            warn.append(("tx", f"Puissance : {tx} dBm réglés pour {txmax} dBm maximum sur ce compagnon. "
                               f"Bouton « puissance… » (ex. tx {txmax})."))
        warn += [("legal", f"Radio, non autorisé {REGLES_RADIO[nom_pays_defaut(self.app)][0]} : {t}")
                 for t in defauts_radio(self.app, radio_compagnon(self.app))]
        keys = tuple(sorted(k for k, _ in warn))
        prev = getattr(self, "warned", None)
        if keys == prev:
            return
        self.warned = keys
        if warn:
            self.write("\nÀ vérifier dans la configuration :\n", "warn")
            for _, txt in warn:
                self.write("  ⚠ " + txt + "\n", "warn")
        elif prev:
            self.write("\n✓ Configuration conforme (région, hash, heure, position).\n", "ok")

    def remember_name(self, name):
        """Mémorise les noms utilisés par ce module (module.json, réglage noms_utilises)."""
        if not name:
            return
        lst = self.app.cfg.setdefault("noms_utilises", [])
        if name not in lst:
            lst.append(name)
            save_config(self.app.cfg)

    def rename_dialog(self):
        """Renommer le compagnon connecté (vrai nom du module, diffusé dans ses annonces)."""
        cur = getattr(self, "cur_name", "") or ""
        known = [x for x in reversed(self.app.cfg.get("noms_utilises", [])) if x]
        if reuse_window(self.app, ("renommer",)):
            return
        d = tk.Toplevel(self.win)
        register_window(self.app, ("renommer",), d)
        d.title("Renommer mon compagnon")
        d.transient(self.win)
        d.resizable(False, False)
        f = ttk.Frame(d, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, text=f"Nom actuel : {cur}", foreground="#555").grid(row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(f, text="Nouveau nom :").grid(row=1, column=0, sticky="w", pady=(8, 2))
        var = tk.StringVar(value=cur)
        cb = ttk.Combobox(f, textvariable=var, values=known, width=40)
        cb.grid(row=1, column=1, sticky="w", padx=6, pady=(8, 2))
        ttk.Label(f, foreground="#777", wraplength=ech(400), justify="left", text=(
            "La liste contient les noms déjà utilisés par ce compagnon. Le nouveau nom est enregistré dans le "
            "compagnon et diffusé dans ses prochaines annonces ; le nom Bluetooth change au prochain "
            "redémarrage du compagnon.")).grid(row=2, column=0, columnspan=2, sticky="w", pady=(4, 4))
        gf = ttk.Frame(f)
        gf.grid(row=3, column=0, columnspan=2, sticky="w", pady=(0, 8))
        ttk.Label(gf, text="Besoin d'idée ou de la règle de nommage :").pack(side="left")
        gl = ttk.Button(gf, text="Générer un nom…", command=lambda: NomWindow(
            self.app, d, "compagnon", var.get(), lambda n: (var.set(n), cb.focus_set()) if d.winfo_exists() else None))
        gl.pack(side="left", padx=(6, 0))
        Tooltip(gl, "Propose un nom selon la règle du réseau (tchiniss.net) et le met dans le champ.")
        bf = ttk.Frame(f)
        bf.grid(row=4, column=0, columnspan=2, sticky="e")

        def ok(_e=None):
            new = nom_propre(var.get())
            d.destroy()
            if not new or new == cur:
                return
            self.remember_name(cur)
            self.remember_name(new)
            self.send("name " + new)
        ttk.Button(bf, text="Renommer", command=ok, default="active").pack(side="left", padx=4)
        ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="left")
        d.bind("<Return>", ok)
        d.bind("<Escape>", lambda e: d.destroy())
        cb.focus_set()
        cb.select_range(0, "end")
        d.grab_set()

    def copy_link(self):
        if self.link:
            self.win.clipboard_clear()
            self.win.clipboard_append(self.link)

    # ---------------------------------------------------------- console
    def write(self, text, tag=None):
        self.out.configure(state="normal")
        self.out.insert("end", text, tag)
        self.out.configure(state="disabled")
        self.out.see("end")

    def update_presets(self):
        """Libellés et commandes des boutons selon les réglages (région du programme, hash)."""
        subst = {"region": str(self.app.cfg.get("region_attendue", "be") or "be").lstrip("#"),
                 "hash": self.app.cfg.get("hash_octets", 2)}
        for b, tt, label, text, tip in self.preset_btns:
            b.configure(text=label.format(**subst), command=lambda t=text.format(**subst): self.preset(t))
            tt.text = ((label.format(**subst) if text.startswith("@") else text.format(**subst).strip())
                       + f"\n{tip.format(**subst)}")

    def preset(self, text):
        if text == "@pcpos":
            self.pc_position_apply()
            return
        if not text.endswith(" "):          # commande complète : envoyée tout de suite
            self.send(text)
            return
        self.cmd.delete(0, "end")              # commande à compléter : mise dans la ligne
        self.cmd.insert(0, text)
        self.cmd.icursor("end")
        self.cmd.focus_set()

    def hist(self, step):
        if not self.history:
            return "break"
        self.hpos = max(0, min(len(self.history), self.hpos + step))
        self.cmd.delete(0, "end")
        if self.hpos < len(self.history):
            self.cmd.insert(0, self.history[self.hpos])
        return "break"

    def send(self, line=None):
        direct = line is not None
        line = (line if direct else self.cmd.get()).strip()
        if not line:
            return
        word = line.split()[0].lower()
        if word in self.CONFIRM and len(line.split()) > (0 if word == "reboot" else 1):
            al = alerte_radio(self.app, [line], radio_compagnon(self.app))
            if not messagebox.askyesno("TiltoCore", self.CONFIRM[word] + f"\n\n> {line}" + al, parent=self.win,
                                       icon="warning" if al else "question", default="no" if al else "yes"):
                return
        if not self.history or self.history[-1] != line:
            self.history.append(line)
        self.hpos = len(self.history)
        if not direct:
            self.cmd.delete(0, "end")
        self.write(f"> {line}\n", "cmd")
        fut = self.app.worker.submit(self.app.worker.console(line))

        def done(f):
            try:
                res = f.result()
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("node_console", {"text": res, "cmd": word}))
        fut.add_done_callback(done)

    def pc_position_apply(self):
        """Position du PC → module (coords), annonce flood, puis publication sur la carte MeshCore."""
        self.write("> position du PC : localisation…\n", "cmd")

        def run():
            try:
                lat, lon = pc_position()
                err = None
            except Exception as e:
                lat = lon = None
                err = str(e)
            self.app.ui_queue.put(("call", {"fn": lambda: self._pc_pos_got(lat, lon, err)}))
        threading.Thread(target=run, daemon=True).start()

    def _pc_pos_got(self, lat, lon, err):
        if err:
            self.write(f"Erreur : {err}\n\n", "err")
            return
        lat, lon = round(lat, 5), round(lon, 5)
        if not messagebox.askyesno("TiltoCore", f"Position du PC : {lat}, {lon}\n\nL'enregistrer dans le compagnon, "
                                   "l'annoncer à tout le réseau (annonce flood)" +
                                   (" et mettre à jour la carte MeshCore" if self.app.cfg.get("carte_publier") else "")
                                   + " ?" + ("\n\nLa puce GPS est allumée : elle remplacera cette position dès qu'elle "
                                             "aura trouvé la sienne." if (getattr(self, "gps", None) or {}).get("on")
                                             else ""), parent=self.win):
            self.write("Annulé.\n\n")
            return
        w = self.app.worker

        async def seq():
            out = [await w.console(f"coords {lat} {lon}")]
            if not out[0].startswith("Erreur"):
                out = [out[0].split("\n")[0], await w.console("partage oui")]     # sinon l'annonce part sans elle
                out.append(await w.console("floodadv"))
            return out
        fut = w.submit(seq())

        def done(f):
            try:
                res = "\n".join(f.result())
            except Exception as e:
                res = f"Erreur : {e}"
            self.app.ui_queue.put(("node_console", {"text": res, "cmd": "coords"}))
            if not res.startswith("Erreur") and self.app.cfg.get("carte_publier"):
                def pub():
                    self.write("Mise à jour de la carte MeshCore…\n", "cmd")
                    self.app.map_publish_now()
                    self.win.after(8000, lambda: self.write(
                        "Carte : " + (self.app.cfg.get("carte_publier_dernier") or "?") + "\n\n"))
                self.app.ui_queue.put(("call", {"fn": lambda: self.win.after(3000, pub)}))
        fut.add_done_callback(done)

    def show_result(self, text, cmd):
        tag = "err" if text.startswith("Erreur") or "refusée" in text[:80] else None
        self.write((text or "") + "\n\n", tag)
        if cmd in ("name", "coords", "partage", "gps", "radio", "tx", "clock", "region", "hash"):
            self.refresh()
