"""TiltoCore — Fenêtre des réglages (onglets Affichage, MeshCore, TCP, MQTT, Archives, Mises à jour, Sources d'info, Partage, À propos).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


PAGE_URL = "https://wiki.liegehacker.space/books/developpements/page/client-meshcore-tiltocore"
LOCODE_URL = "https://github.com/datasets/un-locode"      # source de localites.json.gz


class SettingsWindow:
    """Réglages de TiltoCore (config.json) + à propos."""

    def __init__(self, app):
        self.app = app
        cfg = app.cfg
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — réglages")
        w.transient(app.root)
        b = ttk.Frame(w, padding=(8, 0, 8, 8))     # placés d'abord : les boutons du bas restent toujours visibles
        b.pack(side="bottom", fill="x")
        self.msg = ttk.Label(b, foreground="#1a7f37")
        self.msg.pack(side="left")
        ba = ttk.Button(b, text="Annuler", command=w.destroy)
        ba.pack(side="right")
        Tooltip(ba, "Ferme sans enregistrer. La croix et la touche Échap enregistrent.")
        ttk.Button(b, text="Enregistrer et fermer", command=self.save_close).pack(side="right", padx=6)
        nbk = self.nb = ttk.Notebook(w)
        nbk.pack(fill="both", expand=True, padx=8, pady=8)
        self.v = {}
        pages = self.pages = []                    # (zone défilante, contenu) de chaque onglet

        def page(title):
            """Onglet dont le contenu défile (ascenseur affiché seulement s'il ne tient pas en hauteur)."""
            outer = ttk.Frame(nbk)
            nbk.add(outer, text=title)
            cv = tk.Canvas(outer, highlightthickness=0, bd=0)
            sb = ttk.Scrollbar(outer, orient="vertical", command=cv.yview)
            cv.configure(yscrollcommand=sb.set)
            outer.rowconfigure(0, weight=1)
            outer.columnconfigure(0, weight=1)
            cv.grid(row=0, column=0, sticky="nsew")
            f = ttk.Frame(cv, padding=12)
            item = cv.create_window((0, 0), window=f, anchor="nw")

            def fit(_e=None):
                need, have = f.winfo_reqheight(), cv.winfo_height()
                cv.itemconfigure(item, width=cv.winfo_width(), height=max(need, have))
                cv.configure(scrollregion=(0, 0, 1, max(need, have)))
                if need > have > 1:
                    sb.grid(row=0, column=1, sticky="ns")
                else:
                    sb.grid_remove()
                    cv.yview_moveto(0)
            cv.bind("<Configure>", fit)
            f.bind("<Configure>", fit)
            pages.append((cv, f))
            f.columnconfigure(1, weight=1)
            return f

        def row(f, r, label, widget, hint=""):
            ttk.Label(f, text=label).grid(row=r, column=0, sticky="w", pady=4, padx=(0, 10))
            widget.grid(row=r, column=1, sticky="w", pady=4)
            if hint:
                ttk.Label(f, text=hint, foreground="#888").grid(row=r, column=2, sticky="w", padx=8)

        def combo(f, key, values, width=12):
            var = tk.StringVar(value=str(cfg.get(key, values[0])))
            self.v[key] = var
            return ttk.Combobox(f, textvariable=var, values=values, state="readonly", width=width)

        def check(f, key, text):
            var = tk.BooleanVar(value=bool(cfg.get(key, True)))
            self.v[key] = var
            return ttk.Checkbutton(f, text=text, variable=var)

        def entry(f, key, width=14, show=None):
            var = tk.StringVar(value=str(cfg.get(key, "")))
            self.v[key] = var
            return ttk.Entry(f, textvariable=var, width=width, show=show)

        def spin(f, key, lo, hi, width=6):
            var = tk.StringVar(value=str(cfg.get(key, lo)))
            self.v[key] = var
            return ttk.Spinbox(f, textvariable=var, from_=lo, to=hi, width=width)

        # ---- Affichage
        f = page("Affichage")
        row(f, 0, "Notifications", combo(f, "notifications", ["tous", "mentions", "non"]),
            "tous les messages, seulement quand on te cite, ou aucune")
        self.quand_labels = {"reduite": "fenêtre réduite", "sans_focus": "réduite ou pas active"}
        qv = tk.StringVar(value=self.quand_labels.get(cfg.get("notif_quand", "sans_focus"), "réduite ou pas active"))
        self.v["notif_quand"] = qv
        row(f, 1, "Notifier quand", ttk.Combobox(f, textvariable=qv, values=list(self.quand_labels.values()),
                                                 state="readonly", width=22),
            "« pas active » = une autre fenêtre a le focus")
        if IS_MAC:                                  # macOS : pas d'icône dans la barre des menus, réduit = Dock
            row(f, 2, "Réduire", ttk.Label(f, text="dans le Dock (clic sur l'icône TiltoCore pour la rouvrir)"))
        else:
            row(f, 2, "Réduire", check(f, "reduire_dans_zone_notif", "ranger près de l'horloge quand on réduit"))
        row(f, 3, "Tri des messages", check(f, "tri_envoi", "par heure d'envoi (sinon de réception)"))
        row(f, 4, "Carte des positions", combo(f, "carte", ["google", "osm"]), "osm = OpenStreetMap")
        # démarrage avec Windows : l'état réel est celui du registre (HKCU\...\Run)
        cur_cmd = autostart_get()
        cfg["demarrage_windows"] = bool(cur_cmd)
        if cur_cmd:
            cfg["demarrage_reduit"] = "--reduit" in cur_cmd
        sf = ttk.Frame(f)
        check(sf, "demarrage_windows", f"démarrer TiltoCore avec {OS_NAME if IS_WIN else 'la session'}").pack(
            side="left")
        check(sf, "demarrage_reduit", "réduit près de l'horloge" if IS_WIN else "réduit dans le Dock" if IS_MAC
              else "réduit").pack(side="left", padx=12)
        row(f, 5, "Démarrage", sf, "à l'ouverture de ta session")
        try:                                        # l'état réel est celui du système
            self.liens = liens_get()
        except Exception:
            self.liens = None
        if self.liens is not None:
            cfg["liens_meshcore"] = liens_a_nous(self.liens)
            row(f, 6, "Liens meshcore://", check(f, "liens_meshcore", "ouvrir avec TiltoCore les liens cliqués dans le "
                                                                      "navigateur"),
                "" if not self.liens or cfg["liens_meshcore"] else "ouverts maintenant par une autre application")

        # ---- Réseau
        f = page("MeshCore")
        rv = tk.StringVar(value=str(cfg.get("region_attendue", "be") or "be").lstrip("#"))
        self.v["region_attendue"] = rv
        rshow = tk.StringVar(value=app.region_label(rv.get()))       # affiché avec la description ; rv = le nom seul
        rv.trace_add("write", lambda *a: rshow.set(app.region_label(rv.get())))
        reg_cb = ttk.Combobox(f, textvariable=rshow, values=app.region_values_prog(), state="readonly", width=32)
        self.reg_prev = rv.get()

        def reg_pick(_e=None):
            v = app.region_from_label(rshow.get(), parent=w)
            if v in (None, "", "*"):                 # séparateur, « Autre… » annulé
                rv.set(self.reg_prev)
                return
            rv.set(v)
            self.reg_prev = v
            reg_cb.configure(values=app.region_values_prog())
        reg_cb.bind("<<ComboboxSelected>>", reg_pick)
        row(f, 0, "Région du programme", reg_cb,
            "be à l'installation ; ne change pas le compagnon : pour ça, « Mon compagnon » > « Mettre … »")
        row(f, 1, "Identifiants des chemins", combo(f, "hash_octets", ["1", "2", "3"], 4), "octets (redémarrage)")
        row(f, 2, "Vérifier la file du compagnon", spin(f, "verif_messages_minutes", 0, 1440), "minutes (0 = jamais)")
        row(f, 3, "Canaux détectés", check(f, "afficher_detectes_nom", "afficher ceux dont le nom est connu (mauves)"),
            "liste principale seulement")
        row(f, 4, "", check(f, "afficher_detectes_inconnus", "afficher ceux sans nom (orange)"),
            "toujours proposés dans « + Canal # »")
        row(f, 6, "Mise à l'heure", check(f, "heure_auto", "automatique, sur l'heure du PC"),
            "compagnon et répéteurs, quand on s'y connecte et que leur horloge retarde")
        if IS_LINUX:
            row(f, 5, "Code PIN Bluetooth", entry(f, "pin_ble", 10),
                "appairage avec le compagnon (souvent 123456) ; vide = pas d'appairage")

        # ---- Serveur TCP
        f = page("Serveur TCP")
        tcp_cb = check(f, "tcp_actif", "Activer le serveur de commandes TCP")
        tcp_cb.grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        tcp_w = [spin(f, "tcp_port", 1, 65535, 7), combo(f, "tcp_ecoute", ["127.0.0.1", "0.0.0.0"], 12),
                 entry(f, "tcp_motdepasse", 18)]
        row(f, 1, "Port", tcp_w[0], f"{DEFAULT_CONFIG['tcp_port']} par défaut")
        row(f, 2, "Écoute", tcp_w[1], "0.0.0.0 = aussi les autres PC du réseau")
        row(f, 3, "Mot de passe", tcp_w[2], "vide = pas d'AUTH ; brouillé dans config.json")

        def tcp_state(*_):
            st = "normal" if self.v["tcp_actif"].get() else "disabled"
            for wdg in tcp_w:
                try:
                    wdg.configure(state=("readonly" if isinstance(wdg, ttk.Combobox) and st == "normal" else st))
                except tk.TclError:
                    pass
        self.v["tcp_actif"].trace_add("write", tcp_state)
        tcp_state()
        ttk.Label(f, text="Appliqué dès l'enregistrement (le serveur est arrêté ou relancé).",
                  foreground="#555").grid(row=4, column=0, columnspan=3, sticky="w", pady=(10, 0))

        # ---- Observateur MQTT
        f = page("Observateur MQTT")
        oc = dict(OBS_DEFAULT)
        oc.update(cfg.get("observateur") or {})
        self.ov = {}

        def ovar(key, kind=str):
            var = tk.BooleanVar(value=bool(oc.get(key))) if kind is bool else tk.StringVar(value=str(oc.get(key, "")))
            self.ov[key] = var
            return var
        ttk.Checkbutton(f, text="Envoyer les paquets reçus par le compagnon à un serveur MQTT d'analyse",
                        variable=ovar("actif", bool)).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 6))
        sf = ttk.Frame(f)
        ttk.Entry(sf, textvariable=ovar("serveur"), width=30).pack(side="left")

        def preset_on8ar():
            for k, v in {"serveur": "emqx.on8ar.eu", "port": "1883", "transport": "tcp", "tls": False,
                         "statut_retenu": True}.items():
                self.ov[k].set(v)
            self.ov["auth"].set(self.auth_labels["motdepasse"])
            if not self.ov["iata"].get().strip():
                self.ov["iata"].set("LGG")
        ttk.Button(sf, text="Préréglage ON8AR", command=preset_on8ar).pack(side="left", padx=6)
        row(f, 1, "Serveur", sf, "")
        login_lk = tk.Label(f, text="obtenir un login ON8AR", fg="#0645ad", cursor="hand2",
                            font=(UI_FONT, 9, "underline"))
        login_lk.bind("<Button-1>", lambda e: webbrowser.open("https://analyzer.on8ar.eu/#/account?tab=nodes"))
        login_lk.grid(row=1, column=2, sticky="w", padx=8)
        pf = ttk.Frame(f)
        ttk.Spinbox(pf, textvariable=ovar("port"), from_=1, to=65535, width=7).pack(side="left")
        ttk.Combobox(pf, textvariable=ovar("transport"), values=["websockets", "tcp"], state="readonly",
                     width=11).pack(side="left", padx=6)
        ttk.Checkbutton(pf, text="TLS", variable=ovar("tls", bool)).pack(side="left")
        ttk.Checkbutton(pf, text="statut retenu", variable=ovar("statut_retenu", bool)).pack(side="left", padx=6)
        row(f, 2, "Port / transport", pf, "souvent 443 + websockets + TLS")
        self.auth_labels = {"jeton": "jeton signé par le compagnon", "motdepasse": "utilisateur + mot de passe",
                            "aucune": "aucune"}
        av = tk.StringVar(value=self.auth_labels.get(oc.get("auth"), self.auth_labels["jeton"]))
        self.ov["auth"] = av
        row(f, 3, "Authentification", ttk.Combobox(f, textvariable=av, values=list(self.auth_labels.values()),
                                                   state="readonly", width=26), "")
        uf = ttk.Frame(f)
        ttk.Entry(uf, textvariable=ovar("utilisateur"), width=16).pack(side="left")
        ttk.Entry(uf, textvariable=ovar("motdepasse"), width=16, show="•").pack(side="left", padx=6)
        row(f, 4, "Utilisateur / mot de passe", uf, "seulement pour « utilisateur + mot de passe »")
        row(f, 5, "Audience du jeton", ttk.Entry(f, textvariable=ovar("audience"), width=30),
            "vide = nom du serveur")
        row(f, 6, "Code région (IATA)", ttk.Entry(f, textvariable=ovar("iata"), width=6),
            "3 lettres, demandé par l'analyseur")
        stf = ttk.Frame(f)
        stf.grid(row=7, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.obs_state = ttk.Label(stf, foreground="#555", text=app.worker.obs.summary())
        self.obs_state.pack(side="left")
        on8ar_url = "https://analyzer.on8ar.eu/#/observers"
        on8ar_lk = tk.Label(stf, text="voir les observateurs sur analyzer.on8ar.eu", fg="#0645ad",
                            cursor="hand2", font=(UI_FONT, 9, "underline"))
        on8ar_lk.bind("<Button-1>", lambda e: webbrowser.open(on8ar_url))

        def show_on8ar(*_):
            if "on8ar" in self.ov["serveur"].get().lower():
                on8ar_lk.pack(side="left", padx=(16, 0))
            else:
                on8ar_lk.pack_forget()
        self.ov["serveur"].trace_add("write", show_on8ar)
        show_on8ar()
        ttk.Label(f, foreground="#888", wraplength=ech(560), justify="left", text=(
            "Seuls les paquets radio bruts sont envoyés (ce que n'importe quel récepteur capte) : les messages "
            "privés restent chiffrés. Format compatible meshcoretomqtt / CoreScope / LetsMesh : topics "
            "meshcore/{IATA}/{clé publique}/packets et …/status. Le jeton est signé par ton compagnon : sa clé "
            "privée ne le quitte jamais. Fonctionne tant que TiltoCore est connecté au compagnon.")).grid(
            row=8, column=0, columnspan=3, sticky="w", pady=(6, 0))

        # ---- Archives
        f = page("Archives")
        ttk.Label(f, foreground="#555", wraplength=ech(600), justify="left", text=(
            "Durée de conservation des données (0 = garder tout). Le nettoyage se fait automatiquement "
            "à la fréquence choisie, ou tout de suite avec le bouton.")).grid(row=0, column=0, columnspan=3,
                                                                           sticky="w", pady=(0, 6))
        rf = ttk.Frame(f)
        spin(rf, "arch_radio_max", 0, 100000, 7).pack(side="left")
        ttk.Label(rf, text="derniers, et pas plus vieux que").pack(side="left", padx=4)
        spin(rf, "arch_radio_jours", 0, 3650).pack(side="left")
        ttk.Label(rf, text="jours").pack(side="left", padx=4)
        row(f, 1, "Paquets radio", rf, "radio.json")
        row(f, 2, "Historique des messages", spin(f, "arch_historique_jours", 0, 3650),
            "jours — messages plus anciens effacés (dossier historique)")
        row(f, 3, "Voisins directs", spin(f, "arch_directs_jours", 0, 3650),
            "jours — non entendus depuis : retirés des directs, gardés dans les nœuds entendus")
        row(f, 4, "Nœuds entendus", spin(f, "arch_voisins_jours", 0, 3650),
            "jours — non entendus depuis : plus affichés dans « Voisins », mais leur fiche est gardée")
        row(f, 5, "Canaux détectés", spin(f, "arch_detectes_jours", 0, 3650),
            "jours — canaux non revus depuis oubliés")
        row(f, 6, "Journal tiltocore.log", spin(f, "arch_journal_mo", 0, 1000),
            "Mo — au-delà, renommé en tiltocore-old.log (au démarrage et à chaque nettoyage)")
        row(f, 7, "Nettoyer tous les", spin(f, "arch_nettoyage_jours", 0, 365), "jours (0 = jamais automatiquement)")
        af = ttk.Frame(f)
        af.grid(row=8, column=0, columnspan=3, sticky="w", pady=(10, 0))
        self.arch_state = ttk.Label(af, foreground="#555", text=self.arch_text())
        self.arch_state.pack(side="left")

        def clean_now():
            if any(float(self.v[k].get() or 0) > 0 for k in ("arch_historique_jours",)):
                if not messagebox.askyesno("TiltoCore", "Les messages de l'historique plus anciens que la durée "
                                           "choisie seront effacés définitivement. Continuer ?", parent=self.win):
                    return
            if self.save(close=False):
                app.run_cleanup()
                self.arch_state.configure(text="Nettoyage en cours…")
        ttk.Button(af, text="Enregistrer et nettoyer maintenant", command=clean_now).pack(side="left", padx=12)

        # ---- Mises à jour
        f = page("Mises à jour")
        f.columnconfigure(0, weight=1)
        # 1. le programme lui-même
        fa = ttk.LabelFrame(f, text="  TiltoCore (le programme)  ", padding=10)
        fa.grid(row=0, column=0, sticky="we")
        fa.columnconfigure(1, weight=1)
        ttk.Label(fa, text="Version installée :").grid(row=0, column=0, sticky="w", pady=3)
        dep = app.cfg.get("maj_depot") or {}
        ttk.Label(fa, text=VERSION + (f"   (fichiers de GitHub du {date_fr(dep.get('date'))}, {str(dep.get('commit'))[:7]})"
                                      if dep.get("version") == VERSION else ""),
                  font=(UI_FONT, 10, "bold")).grid(row=0, column=1, sticky="w", padx=6)
        up = app.app_upd
        ttk.Label(fa, text="Dernière version :").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Label(fa, foreground="#1a7f37" if up else "#555",
                  text=(f"{up['version']} disponible — clique « ⬆ TiltoCore {up['version']} disponible » en bas "
                        f"de la fenêtre principale" if up else "pas de version plus récente connue")).grid(
            row=1, column=1, sticky="w", padx=6)
        check(fa, "maj_app_auto", "Chercher automatiquement les nouvelles versions (au démarrage puis 1 fois par "
                                  "jour)").grid(row=2, column=0, columnspan=2, sticky="w", pady=(8, 2))
        ttk.Label(fa, text="Dépôt GitHub :").grid(row=3, column=0, sticky="w", pady=3)
        entry(fa, "depot_github", width=24).grid(row=3, column=1, sticky="w", padx=6)
        fr = ttk.Frame(fa)
        fr.grid(row=4, column=0, columnspan=2, sticky="w", pady=(8, 4))
        ttk.Button(fr, text="Rechercher une nouvelle version maintenant",
                   command=lambda: app.app_update_tick(force=True)).pack(side="left")
        nv = tk.Label(fr, text="Voir les nouveautés", fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        nv.pack(side="left", padx=12)
        nv.bind("<Button-1>", lambda e: webbrowser.open(f"https://github.com/{app_repo()}/blob/main/LISEZMOI.txt"))
        Tooltip(nv, "Ouvre LISEZMOI.txt sur GitHub : les nouveautés de chaque version sont au début.")
        ttk.Label(fa, foreground="#777", wraplength=ech(600), justify="left", text=(
            "Une nouvelle version est proposée, jamais installée sans ton accord : « Mettre à jour et "
            "redémarrer » télécharge le zip publié sur GitHub, garde une copie de la version actuelle "
            "(dossier « sauvegardes ») et ne touche pas à tes données.")).grid(row=5, column=0, columnspan=2,
                                                                           sticky="w")
        b_re = ttk.Button(fa, text="Retélécharger la dernière version", command=lambda: app.app_redownload(b_re))
        b_re.grid(row=6, column=0, columnspan=2, sticky="w", pady=(10, 2))
        Tooltip(b_re, "Reprend les fichiers du programme sur GitHub, même si le numéro de version est le même : pour tester "
                      "une correction pas encore publiée, ou réparer une installation abîmée. Une confirmation est demandée.")
        fmaj = f

        def lien(parent, text, url):
            lk = tk.Label(parent, text=text, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
            lk.bind("<Button-1>", lambda e: webbrowser.open(url))
            return lk

        def map_link(parent, text="map.meshcore.io"):
            return lien(parent, text, "https://map.meshcore.io/")
        # 2. ce qui rentre : où trouver les noms et les clés, listes communes
        f = page("Sources d'info")
        f.columnconfigure(0, weight=1)
        ttk.Label(f, wraplength=ech(620), justify="left", text=(
            "Ce qui rentre : les sources que TiltoCore utilise pour trouver le nom et la clé publique des nœuds qu'il ne "
            "connaît pas (relais inconnu dans un chemin, expéditeur sans clé…). Décoche celles que tu ne veux pas. La fiche "
            "d'un nœud dit d'où vient l'information : écoute radio ou recherche web.")).grid(row=0, column=0, sticky="w")
        fs = ttk.LabelFrame(f, text="  Noms et clés publiques des nœuds  ", padding=10)
        fs.grid(row=1, column=0, sticky="we", pady=(8, 0))
        fs.columnconfigure(0, weight=1)

        def source(r, case, texte, url=None):
            """Une source : case à cocher (et lien), puis son explication."""
            lg = ttk.Frame(fs)
            lg.grid(row=r, column=0, sticky="w", pady=(10 if r else 0, 0))
            case(lg).pack(side="left")
            if url:
                lien(lg, url.split("/")[2], url).pack(side="left", padx=(4, 0))
            ttk.Label(fs, foreground="#777", wraplength=ech(580), justify="left", text=texte).grid(
                row=r + 1, column=0, sticky="w", padx=(ech(20), 0))

        def relance(r, texte, dernier, cmd):
            lg = ttk.Frame(fs)
            lg.grid(row=r, column=0, sticky="w", padx=(ech(20), 0), pady=(3, 0))
            lb = ttk.Label(lg, foreground="#555", text="Dernière recherche : " + (app.cfg.get(dernier) or "jamais"),
                           wraplength=ech(430), justify="left")
            ttk.Button(lg, text=texte, command=lambda: cmd(lb)).pack(side="left")
            lb.pack(side="left", padx=8)
        toujours = self.toujours = tk.BooleanVar(value=True)
        source(0, lambda p: ttk.Checkbutton(p, text="Écoute radio (toujours utilisée)", variable=toujours, state="disabled"),
               "Annonces et messages reçus par ton compagnon, et ses contacts : la source la plus sûre.")
        source(3, lambda p: check(p, "source_compagnons", "Tes autres compagnons et les journaux radio de ce PC"),
               "Rien ne passe par Internet. Un nœud n'est repris que si une seule clé correspond.")
        source(6, lambda p: check(p, "cles_carte", "Recherche web : carte officielle MeshCore"),
               "Nœuds sans clé et relais inconnus. Une copie des relais est gardée sur ce PC et refaite tous les 3 jours "
               "(lecture seule, environ 60 Mo téléchargés) : chaque chemin ouvert y est cherché. Seuls les nœuds "
               "ajoutés à la carte par leur propriétaire y figurent ; un nœud n'est retenu que s'il n'y a pas de doute.",
               "https://map.meshcore.io/")
        relance(8, "Chercher maintenant", "cles_carte_dernier", lambda lb: app.map_keys_now(lb))
        source(9, lambda p: check(p, "relais_on8ar", "Recherche web : analyseur d'ON8AR"),
               "Relais inconnus des chemins : à l'ouverture d'un chemin, et une fois par jour pour les messages récents. Seuls "
               "leurs identifiants sont envoyés. Un relais n'est enregistré que s'il n'y en a qu'un possible, à portée de ses "
               "voisins dans le chemin.", "https://analyzer.on8ar.eu/#/map")
        relance(11, "Chercher maintenant", "relais_on8ar_dernier", lambda lb: app.relais_tick(lb))
        fd = ttk.LabelFrame(f, text="  Données du projet TiltoCore (GitHub)  ", padding=10)
        fd.grid(row=2, column=0, sticky="we", pady=(12, 0))
        fd.columnconfigure(1, weight=1)
        ttk.Label(fd, wraplength=ech(600), justify="left", text=(
            "Les listes fournies par le projet TiltoCore à tous ses utilisateurs : noms de canaux et de régions, modèles de "
            "région, de configuration et de canaux, table des localités.")).grid(row=0, column=0, columnspan=2, sticky="w")
        check(fd, "canaux_communs", "Les tenir à jour (au démarrage puis 1 fois par jour)").grid(
            row=1, column=0, columnspan=2, sticky="w", pady=(6, 0))
        sy = ttk.Frame(fd)
        sy.grid(row=2, column=0, columnspan=2, sticky="w", padx=(ech(20), 0), pady=(3, 0))
        b_sy = ttk.Button(sy, text="Synchroniser maintenant", command=lambda: app.names_sync_now(sync_lbl))
        b_sy.pack(side="left", anchor="n")
        Tooltip(b_sy, "noms_canaux.json et noms_regions.json : les noms qui manquent sont ajoutés, et les canaux inconnus\n"
                      "réessayés. modeles_region.json, modeles_config.json, modeles_canaux.json et localites.json.gz :\n"
                      "remplacés s'ils ont changé. Les fichiers « _perso » ne sont jamais touchés.")
        sync_lbl = ttk.Label(sy, foreground="#555", wraplength=ech(430), justify="left",
                             text="Dernière synchro : " + (app.cfg.get("canaux_communs_dernier") or "jamais"))
        sync_lbl.pack(side="left", padx=8)
        ttk.Label(fd, foreground="#777", text="Tes propres noms et modèles ne sont jamais effacés.").grid(
            row=3, column=0, columnspan=2, sticky="w", padx=(ech(20), 0), pady=(3, 0))
        # ce qui sort
        f = page("Partage")
        f.columnconfigure(0, weight=1)
        ttk.Label(f, wraplength=ech(620), justify="left", text=(
            "Ce qui sort : ce que TiltoCore publie vers l'extérieur. L'envoi des paquets entendus vers un analyseur se règle "
            "dans l'onglet « Observateur MQTT ».")).grid(row=0, column=0, sticky="w")
        # 3. publication sur la carte publique MeshCore
        fmt = ttk.Frame(f)
        ttk.Label(fmt, text=" Publier mes modules sur la carte MeshCore (").pack(side="left")
        map_link(fmt).pack(side="left")
        ttk.Label(fmt, text=") ").pack(side="left")
        fm = ttk.LabelFrame(f, labelwidget=fmt, padding=10)
        fm.grid(row=1, column=0, sticky="we", pady=(12, 0))
        fm.columnconfigure(1, weight=1)
        check(fm, "carte_publier", "Publier ce compagnon et mes répéteurs sur la carte publique (1 fois par jour)").grid(
            row=0, column=0, columnspan=2, sticky="w")
        ttk.Label(fm, text="Mes répéteurs :").grid(row=1, column=0, sticky="nw", pady=3)
        reps = app.cfg.setdefault("mes_repeteurs", {})
        rl = tk.Listbox(fm, height=4, width=48, exportselection=False)
        rl.grid(row=1, column=1, sticky="w", padx=6, pady=3)
        rkeys = list(reps)
        for k in rkeys:
            rl.insert("end", f"{reps[k]}  ({k[:8]})")

        def rm_rep():
            sel = rl.curselection()
            if sel:
                k = rkeys.pop(sel[0])
                reps.pop(k, None)
                rl.delete(sel[0])
                save_config(app.cfg)
        ttk.Button(fm, text="Retirer de la liste", command=rm_rep).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(fm, text="Dernière publication :").grid(row=3, column=0, sticky="nw", pady=3)
        pub_lbl = ttk.Frame(fm)
        pub_lbl.grid(row=3, column=1, sticky="w", padx=6)
        app.render_publish(pub_lbl, app.cfg)

        def publier():
            """Publie tout de suite, et active la publication quotidienne."""
            self.v["carte_publier"].set(True)
            app.cfg["carte_publier"] = True
            save_config(app.cfg)
            self.saved[("v", "carte_publier")] = "True"        # déjà enregistré : rien à confirmer en fermant
            app.map_publish_now(pub_lbl)
        ttk.Button(fm, text="Publier maintenant", command=publier).grid(
            row=4, column=0, sticky="w", pady=(6, 2))
        ttk.Label(fm, foreground="#777", wraplength=ech(600), justify="left", text=(
            "Comme « Add me to the Map » de l'appli mobile : l'annonce signée de chaque module (nom, type, "
            "position, clé publique) est envoyée avec les réglages radio, la demande étant signée par ce compagnon. "
            "« Mes répéteurs » = ceux où tu t'es connecté en administrateur. La position de tes modules devient "
            "publique : vérifie-la avant. « Publier maintenant » coche aussi la case ; décoche-la pour arrêter.")).grid(row=5, column=0, columnspan=2, sticky="w")
        # 4. composants techniques (information seulement) — onglet Mises à jour
        f = fmaj
        fl = ttk.LabelFrame(f, text="  Composants techniques : Python et librairies (avancé)  ", padding=10)
        fl.grid(row=1, column=0, sticky="we", pady=(12, 0))
        ttk.Label(fl, foreground="#555", wraplength=ech(600), justify="left", text=(
            "TiltoCore utilise des librairies Python (meshcore, bleak, pystray, pillow, qrcode, paho-mqtt) dans "
            "des versions testées. Leurs nouvelles versions sont seulement signalées, pour information : rien "
            "n'est installé, et tant que tout fonctionne il n'y a rien à faire. Les versions testées "
            "arrivent avec les mises à jour de TiltoCore.")).grid(row=0, column=0, columnspan=3, sticky="w")
        vf = ttk.Frame(fl)
        vf.grid(row=1, column=0, columnspan=3, sticky="w", pady=(8, 2))
        ttk.Label(vf, text="Vérifier tous les").pack(side="left")
        spin(vf, "verif_maj_jours", 0, 365).pack(side="left", padx=6)
        ttk.Label(vf, text="jours (0 = jamais)", foreground="#888").pack(side="left")
        libs = [x for x in (app.cfg.get("maj_disponibles") or [])]
        ttk.Label(fl, foreground="#777", text=(
            "Dernier résultat : " + (", ".join(f"{x['nom']} {x['installe']} → {x['dispo']}" for x in libs)
                                     if libs else "rien de nouveau") +
            (f"  ({date_fr(app.cfg.get('derniere_verif_maj'))})" if app.cfg.get("derniere_verif_maj")
             else ""))).grid(row=2, column=0, columnspan=3, sticky="w", pady=2)
        ttk.Button(fl, text="Vérifier les librairies maintenant",
                   command=lambda: app.maybe_check_updates(force=True)).grid(row=3, column=0, columnspan=3,
                                                                            sticky="w", pady=(6, 0))

        # ---- À propos
        f = page("À propos")
        ttk.Label(f, text=f"TiltoCore {VERSION}", font=(UI_FONT, 16, "bold")).grid(row=0, column=0, sticky="w")
        ttk.Label(f, text="Messagerie MeshCore pour Windows et Linux : canaux, macros, observateur MQTT,\n"
                          "voisins, console du nœud et serveur de commandes TCP.",
                  justify="left").grid(row=1, column=0, sticky="w", pady=(4, 10))
        info = ttk.Frame(f)
        info.grid(row=2, column=0, sticky="w")
        ttk.Label(info, text="Auteur :", foreground="#555").grid(row=0, column=0, sticky="w")
        ttk.Label(info, text=AUTEUR).grid(row=0, column=1, sticky="w", padx=6)
        ttk.Label(info, text="Un projet :", foreground="#555").grid(row=1, column=0, sticky="w")
        pj = tk.Label(info, text=PROJET_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        pj.grid(row=1, column=1, sticky="w", padx=6)
        pj.bind("<Button-1>", lambda e: app.open_url(PROJET_URL))
        ttk.Label(info, text="Page du logiciel :", foreground="#555").grid(row=2, column=0, sticky="w")
        pl = tk.Label(info, text=PAGE_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        pl.grid(row=2, column=1, sticky="w", padx=6)
        pl.bind("<Button-1>", lambda e: app.open_url(PAGE_URL))
        ttk.Label(info, text="Licence :", foreground="#555").grid(row=3, column=0, sticky="w")
        ttk.Label(info, text=f"{LICENCE} — © 2026").grid(row=3, column=1, sticky="w", padx=6)
        lk = tk.Label(info, text=LICENCE_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        lk.grid(row=4, column=1, sticky="w", padx=6)
        lk.bind("<Button-1>", lambda e: app.open_url(LICENCE_URL))
        ttk.Label(info, text="Documentation :", foreground="#555").grid(row=5, column=0, sticky="w", pady=(4, 0))
        doc = tk.Label(info, text="LISEZMOI.txt (ouvrir)", fg="#0645ad", cursor="hand2",
                       font=(UI_FONT, 9, "underline"))
        doc.grid(row=5, column=1, sticky="w", padx=6, pady=(4, 0))
        doc.bind("<Button-1>", lambda e: self.open_doc())
        ttk.Label(info, text="Localités :", foreground="#555").grid(row=6, column=0, sticky="w")
        lc = ttk.Frame(info)
        lc.grid(row=6, column=1, sticky="w", padx=6)
        ttk.Label(lc, text="UN/LOCODE, © UNECE (ONU), d'après").pack(side="left")
        ll = tk.Label(lc, text=LOCODE_URL, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
        ll.pack(side="left", padx=(4, 0))
        ll.bind("<Button-1>", lambda e: app.open_url(LOCODE_URL))
        ttk.Label(f, foreground="#666", justify="left", text=(
            "Tu peux partager et adapter ce programme, en citant l'auteur, sans usage\n"
            "commercial, et en diffusant tes modifications sous la même licence.")).grid(
            row=4, column=0, sticky="w", pady=(8, 8))
        try:
            import importlib.metadata as md
            libs = ", ".join(f"{p} {md.version(p)}" for p in ("meshcore", "bleak"))
        except Exception:
            libs = ""
        ttk.Label(f, foreground="#888", text=f"Python {sys.version.split()[0]}" + (f" — {libs}" if libs else "")).grid(
            row=5, column=0, sticky="w")
        ttk.Label(f, foreground="#888", text=f"Dossier : {APP_DIR}").grid(row=6, column=0, sticky="w")
        ttk.Label(f, foreground="#888", text=f"Données du compagnon : {DATA_DIR}"
                  + (f"  ({MODULE_INFO.get('nom', '')})" if MODULE_INFO else "")).grid(row=7, column=0, sticky="w")

        self.saved = self.values()
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.esc_attend = lambda: self.values() != self.saved
        self.fit_window()

    def regler_liens(self):
        """Case « Liens meshcore:// » : demande avant de prendre la place d'une autre application."""
        if self.liens is None:
            return
        cfg, var = self.app.cfg, self.v["liens_meshcore"]
        want = bool(cfg.get("liens_meshcore"))
        try:
            cur = liens_get()
            if want == liens_a_nous(cur):
                return
            if want and cur and not messagebox.askyesno(
                    "TiltoCore", "Les liens meshcore:// sont ouverts par une autre application :\n\n" + cur
                    + "\n\nLes ouvrir avec TiltoCore à la place ? (décocher la case remet comme avant)", parent=self.win):
                var.set(False)
                cfg["liens_meshcore"] = False
                save_config(cfg)
                return
            liens_set(want)
        except Exception as e:
            log.exception("Liens meshcore://")
            messagebox.showerror("TiltoCore", f"Liens meshcore:// impossibles à régler : {e}", parent=self.win)

    def values(self):
        """Valeurs affichées dans la fenêtre (pour savoir si quelque chose a changé depuis l'enregistrement)."""
        return {(n, k): str(var.get()).strip() for n, d in (("v", self.v), ("ov", self.ov)) for k, var in d.items()}

    def save_close(self):
        """Enregistre et ferme ; valeur refusée : la fenêtre reste ouverte. S'il faut relancer TiltoCore, le dire
        dans la fenêtre principale."""
        if not self.save():
            return
        msg = self.msg.cget("text")
        self.win.destroy()
        if "relancer" in msg:
            self.app.warn("Réglages enregistrés. Certains changements demandent de relancer TiltoCore.")
        else:
            self.app.status_var.set("Réglages enregistrés")

    def close(self):
        """Croix ou Échap : enregistre ce qui a changé, puis ferme (« Annuler » ferme sans enregistrer). Valeur refusée : la
        fenêtre reste ouverte."""
        if self.values() != self.saved:
            self.save_close()
            return
        self.win.destroy()

    def fit_window(self):
        """Taille de départ : la largeur du plus grand onglet, une hauteur raisonnable (jamais plus que l'écran),
        placée entièrement à l'écran ; molette = défilement de l'onglet affiché."""
        w = self.win
        w.update_idletasks()
        wide = max(f.winfo_reqwidth() for _, f in self.pages) + 20         # + ascenseur
        high = max(f.winfo_reqheight() for _, f in self.pages)
        sw, sh = w.winfo_screenwidth(), w.winfo_screenheight()
        for cv, _ in self.pages:
            cv.configure(width=min(wide, sw - 80), height=max(200, min(high, ech(460), sh - 260)))
        w.update_idletasks()
        ww, wh = w.winfo_reqwidth(), w.winfo_reqheight()
        w.minsize(ww, min(300, wh))                 # plus étroite, la fenêtre couperait les textes
        root = self.app.root
        if sw >= root.winfo_rootx() >= 0:           # écran principal : pas de débordement (barre des tâches)
            x = min(max(0, root.winfo_rootx() + 40), max(0, sw - ww - 20))
            y = min(max(0, root.winfo_rooty() + 20), max(0, sh - wh - 100))
            w.geometry(f"+{x}+{y}")

        def wheel(ev):
            if not getattr(ev.widget, "winfo_toplevel", None) or ev.widget.winfo_toplevel() is not w \
                    or isinstance(ev.widget, tk.Listbox):
                return None
            cv = self.pages[self.nb.index("current")][0]
            if cv.yview() != (0.0, 1.0):
                step = -1 if (ev.num == 4 or ev.delta > 0) else 1
                cv.yview_scroll(step * (1 if IS_MAC else 3), "units")
            return "break"

        def protect(x):
            """Molette sur une liste déroulante ou un compteur : fait défiler, sans changer le réglage."""
            for c in x.winfo_children():
                if isinstance(c, (ttk.Combobox, ttk.Spinbox)):
                    for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
                        c.bind(seq, wheel)
                protect(c)
        protect(w)
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            w.bind(seq, wheel)
        for cv, _ in self.pages:
            cv.configure(yscrollincrement=20)

    def open_doc(self):
        path = os.path.join(APP_DIR, "LISEZMOI.txt")
        if not os.path.exists(path):
            messagebox.showinfo("TiltoCore", f"Fichier introuvable :\n{path}", parent=self.win)
            return
        try:
            if IS_WIN:
                os.startfile(path)              # Windows : éditeur associé (Bloc-notes…)
            else:
                import subprocess
                subprocess.Popen(["xdg-open" if IS_LINUX else "open", path])
        except (AttributeError, FileNotFoundError):
            webbrowser.open(path)
        except OSError:
            try:
                import subprocess
                subprocess.Popen(["notepad.exe", path])
            except Exception as e:
                messagebox.showerror("TiltoCore", f"Impossible d'ouvrir {path} : {e}", parent=self.win)

    def arch_text(self):
        last = self.app.cfg.get("arch_dernier_nettoyage") or ""
        return f"Dernier nettoyage : {date_fr(last)}" if last else "Aucun nettoyage effectué pour l'instant."

    def save(self, close=False):
        cfg, app = self.app.cfg, self.app
        ints = {"hash_octets", "verif_messages_minutes", "tcp_port", "verif_maj_jours", "arch_radio_max",
                "arch_radio_jours", "arch_historique_jours", "arch_voisins_jours", "arch_directs_jours", "arch_detectes_jours",
                "arch_journal_mo", "arch_nettoyage_jours"}
        before = {k: cfg.get(k) for k in ("hash_octets",)}
        tcp_before = {k: cfg.get(k) for k in ("tcp_actif", "tcp_port", "tcp_ecoute", "tcp_motdepasse")}
        for k, var in self.v.items():
            val = var.get()
            if k in ints:
                try:
                    val = int(str(val).strip())
                except ValueError:
                    messagebox.showerror("TiltoCore", f"Valeur invalide pour « {k} ».", parent=self.win)
                    return
            elif isinstance(val, str):
                val = val.strip()
            if k == "notif_quand":
                val = next((code for code, lbl in self.quand_labels.items() if lbl == val), "sans_focus")
            cfg[k] = val
        regler_sources(cfg)
        save_config(cfg)
        # application immédiate de ce qui peut l'être
        app.worker.poll_minutes = float(cfg.get("verif_messages_minutes") or 0)
        Neighbours.JOURS_DIRECTS = int(cfg.get("arch_directs_jours") or 0)
        app.worker.radio.set_max(cfg.get("arch_radio_max", RadioLog.MAX))
        app.redraw_list()
        nw = getattr(app, "node_win", None)                # « Mon compagnon » ouvert : bouton région, couleur
        if nw:
            try:
                nw.update_presets()
                nw.refresh()
            except Exception:
                log.exception("Mise à jour de « Mon compagnon »")
        if app.cur and app.cur.startswith("det:") and not app.entry(app.cur):
            k = app.pick_default()
            if k:
                app.show_channel(k)
        if bool(cfg.get("tri_envoi")) != bool(app.tri_var.get()):
            app.tri_var.set(bool(cfg.get("tri_envoi")))
            app.render()
        # observateur MQTT
        oc = {}
        for k, var in self.ov.items():
            val = var.get()
            if k == "auth":
                val = next((code for code, lbl in self.auth_labels.items() if lbl == val), "jeton")
            elif k == "port":
                try:
                    val = int(str(val).strip())
                except ValueError:
                    messagebox.showerror("TiltoCore", "Port de l'observateur invalide.", parent=self.win)
                    return
            elif isinstance(val, str):
                val = val.strip()
            oc[k] = val
        oc["iata"] = oc.get("iata", "").upper()
        old_obs = dict(OBS_DEFAULT)
        old_obs.update(cfg.get("observateur") or {})
        merged = dict(old_obs)
        merged.update(oc)
        if merged != old_obs or not cfg.get("observateur"):
            cfg["observateur"] = merged
            save_config(cfg)
            app.worker.submit(app.worker.obs.apply(merged))
        if any(cfg.get(k) != v for k, v in tcp_before.items()):
            app.start_tcp()
        if True:                                            # Windows, Linux et macOS
            want = bool(cfg.get("demarrage_windows"))
            cmd = autostart_command(bool(cfg.get("demarrage_reduit", True)))
            if (autostart_get() or "") != (cmd if want else ""):
                try:
                    autostart_set(want, bool(cfg.get("demarrage_reduit", True)))
                except OSError as e:
                    messagebox.showerror("TiltoCore", f"Démarrage automatique impossible à régler : {e}",
                                         parent=self.win)
        self.regler_liens()
        self.saved = self.values()
        restart = any(cfg.get(k) != v for k, v in before.items())
        self.msg.configure(text="Enregistré." + (" Certains changements demandent de relancer TiltoCore."
                                                 if restart else ""),
                           foreground="#a15c00" if restart else "#1a7f37")
        return True
