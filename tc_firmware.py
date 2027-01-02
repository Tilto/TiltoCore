"""TiltoCore — Firmware MeshCore : recherche sur GitHub, flash USB (esptool, UF2), OTA WiFi (ESP32), DFU Bluetooth (nRF52), bootloader OTAFIX, fenêtre Firmware.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


class FirmwareWindow:
    """Mise à jour du firmware du module compagnon : dernière version officielle MeshCore (GitHub),
    choix de la carte, flash ESP32 par USB (esptool) ou copie UF2 (nRF52)."""
    inst = None

    wins = {}

    @classmethod
    def open(cls, app, dev, role="companion", repeater=None, usb=False):
        """usb : module branché en USB, déjà lu par « Installer un module » (rien à demander par la radio)."""
        k = (role, (repeater or {}).get("key"), usb)
        w = cls.wins.get(k)
        try:
            if w and w.win.winfo_exists():
                w.win.deiconify()
                w.win.lift()
                return
        except Exception:
            pass
        cls.wins[k] = FirmwareWindow(app, dev or {}, role, repeater, usb)

    def __init__(self, app, dev, role="companion", repeater=None, usb=False):
        self.app, self.dev, self.role, self.rep, self.usb = app, dev, role, repeater, usb
        self.rel_off = self.rel_z = None       # versions officielle et ZephCore (la 2e seulement si le module en a un)
        self._z_cherche = False
        self.mot = FW_ROLES[role][2] if repeater else "compagnon"     # nom de l'appareil dans les textes
        self.rel, self.boards, self.busy = None, {}, False
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — firmware " + (f"de {repeater['name']} ({FW_ROLES[role][2]})" if repeater else "du compagnon"))
        w.geometry(taille(860, 640))
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.esc_busy = lambda: self.busy
        corps = corps_defilant(w)
        f = ttk.Frame(corps, padding=10)
        f.pack(fill="both", expand=True)
        inf = ttk.LabelFrame(f, text=FW_ROLES[role][2].capitalize() if repeater else "Compagnon", padding=8)
        inf.pack(fill="x")
        if repeater:
            self.v_inst = "?"
            row = ttk.Frame(inf)
            row.pack(fill="x")
            nm = ttk.Label(row, text=repeater["name"], foreground="#0b57d0", cursor="hand2",
                           font=(UI_FONT, 9, "underline"))
            nm.pack(side="left")
            nm.bind("<Button-1>", lambda e: NodeInfoWindow(app, repeater["key"]))
            ttk.Button(row, text="Configuration…", command=lambda: open_repeater_admin(
                app, repeater["key"], repeater["name"], repeater.get("typ", 2))).pack(side="right")
            self.lbl_inst = ttk.Label(row, text="      Firmware installé : lecture par la radio (commande ver)…")
            self.lbl_inst.pack(side="left")
        else:
            self.v_inst = dev.get("ver", "?") if dev else "…"
            self.lbl_inst = ttk.Label(inf, text=f"Modèle : {dev.get('model', '?')}      Firmware installé : "
                                                f"{fw_label(self.v_inst)}")
        if not repeater:
            self.lbl_inst.pack(anchor="w")
        self.lbl_latest = ttk.Label(inf, text="Dernière version officielle : recherche sur GitHub…", foreground="#555")
        self.lbl_latest.pack(anchor="w", pady=(4, 0))
        if True:                             # état de l'interrogation du module (radio ou Bluetooth)
            self.rdf = ttk.Frame(inf)
            self.rdf.pack(anchor="w", fill="x", pady=(4, 0))
            self.rd_lbl = ttk.Label(self.rdf, foreground="#555", wraplength=ech(640), justify="left")
            self.rd_lbl.pack(side="left")
            self.rd_btn = ttk.Button(self.rdf, text="Réessayer", command=self.start_read)

        cf = ttk.LabelFrame(f, text=f"Firmware à installer ({FW_ROLES[role][2]})", padding=8)
        cf.pack(fill="x", pady=(8, 0))
        self.src = tk.StringVar(value="zeph")    # module ZephCore : le mettre à jour, ou revenir au firmware officiel
        self.srcf = ttk.Frame(cf)
        ttk.Label(self.srcf, text="Firmware :").pack(side="left")
        ttk.Radiobutton(self.srcf, text="ZephCore (mise à jour, réglages gardés)", variable=self.src, value="zeph",
                        command=self.src_change).pack(side="left", padx=6)
        ttk.Radiobutton(self.srcf, text="MeshCore officiel (réglages perdus)", variable=self.src, value="off",
                        command=self.src_change).pack(side="left", padx=6)
        self.mode = tk.StringVar(value="usb")
        mf = self.modef = ttk.Frame(cf)
        mf.pack(fill="x", pady=(0, 6))
        ttk.Label(mf, text="Méthode :").pack(side="left")
        ttk.Radiobutton(mf, text="USB (répéteur branché au PC)" if repeater else
                        f"USB ({self.mot} branché au PC — le plus rapide)", variable=self.mode, value="usb",
                        command=self.update_choice).pack(side="left", padx=6)
        self.rb_ota = ttk.Radiobutton(mf, text="À distance (WiFi pour ESP32, Bluetooth pour nRF52 ; PC à proximité)"
                                      if repeater else "Bluetooth (nRF52 seulement, plus lent)",
                                      variable=self.mode, value="ota", command=self.update_choice)
        self.rb_ota.pack(side="left", padx=6)
        self.lbl_usb = ttk.Label(cf, text="", wraplength=ech(780), justify="left", font=(UI_FONT, 9, "bold"))
        r1 = self.r1 = ttk.Frame(cf)
        r1.pack(fill="x")
        ttk.Label(r1, text="Carte :").pack(side="left")
        self.board = tk.StringVar()
        self.local, self.local_err = None, ""
        self.cb_board = ttk.Combobox(r1, textvariable=self.board, width=40, state="readonly", values=[FW_LOCAL])
        self.cb_board.pack(side="left", padx=6)
        self.cb_board.bind("<<ComboboxSelected>>", lambda e: self.update_choice())
        self.lbl_guess = ttk.Label(r1, foreground="#888", text="")
        self.lbl_guess.pack(side="left")
        self.locf = ttk.Frame(cf)                # visible seulement pour « -- Fichier local -- »
        ttk.Button(self.locf, text="Sélectionner le fichier…", command=self.choisir_local).pack(side="left")
        self.lbl_local = ttk.Label(self.locf, text="", wraplength=ech(600), justify="left")
        self.lbl_local.pack(side="left", padx=8)
        r2 = self.r2 = ttk.Frame(cf)
        r2.pack(fill="x", pady=(6, 0))
        self.full = tk.BooleanVar(value=False)
        self.chk_full = ttk.Checkbutton(r2, variable=self.full, command=self.update_choice, text=(
            f"Installation complète (fichier « merged » depuis 0x0 : efface les réglages et les contacts du {self.mot})"))
        self.chk_full.pack(side="left")
        r3 = ttk.Frame(cf)
        r3.pack(fill="x", pady=(6, 0))
        ttk.Label(r3, text="Port USB :").pack(side="left")
        self.port = tk.StringVar()
        self.cb_port = ttk.Combobox(r3, textvariable=self.port, width=40)
        self.cb_port.pack(side="left", padx=6)
        ttk.Button(r3, text="Actualiser les ports", command=self.refresh_ports).pack(side="left")
        lff = ttk.Frame(cf)
        lff.pack(anchor="w", fill="x", pady=(6, 0))
        self.lbl_file = ttk.Label(lff, text="", foreground="#1a5fb4")
        self.lbl_file.pack(side="left")
        self.btn_fw_retry = ttk.Button(lff, text="Réessayer", command=self.reload_fw)
        bf = ttk.Frame(cf)
        bf.pack(fill="x", pady=(8, 0))
        self.btn_flash = ttk.Button(bf, text="Installer ce firmware", command=self.flash, state="disabled")
        self.btn_flash.pack(side="left")
        self.cancel = False
        self.btn_cancel = ttk.Button(bf, text="Annuler", state="disabled", command=self.ask_cancel)
        self.btn_cancel.pack(side="left", padx=(6, 0))
        self.btn_dfu_out = ttk.Button(bf, text="Sortir du mode DFU", command=self.leave_dfu)
        self.btn_dfu_out.pack(side="left", padx=(6, 0))
        ttk.Button(bf, text="Flasheur web officiel",
                   command=lambda: webbrowser.open("https://flasher.meshcore.io")).pack(side="left", padx=6)
        self.btn_page = ttk.Button(bf, text="Voir la version sur GitHub", state="disabled",
                                   command=lambda: webbrowser.open(self.rel["page"]) if self.rel else None)
        self.btn_page.pack(side="left")
        bs = ttk.Button(bf, text="Dossier firmware", command=ouvrir_stock)
        bs.pack(side="left", padx=6)
        Tooltip(bs, "Firmwares et bootloaders déjà téléchargés : ils permettent de reflasher ces cartes sans Internet.")

        self.otafix, self.bl_found, self.force_bl = None, None, False
        self.blf = ttk.LabelFrame(f, text="Bootloader OTAFIX (nRF52 : mises à jour Bluetooth plus sûres)", padding=8)
        self.blf.pack(fill="x", pady=(8, 0))
        self.lbl_bl = ttk.Label(self.blf, text="Recherche de la dernière version sur GitHub…", foreground="#555",
                                wraplength=ech(760), justify="left")
        self.lbl_bl.pack(anchor="w")
        bb = ttk.Frame(self.blf)
        bb.pack(fill="x", pady=(6, 0))
        self.btn_bl_read = ttk.Button(bb, text="Lire le bootloader (USB)", command=self.bl_read)
        self.btn_bl_read.pack(side="left")
        self.btn_bl = ttk.Button(bb, text="Installer le bootloader OTAFIX + le firmware", command=self.bl_flash,
                                 state="disabled")
        self.btn_bl.pack(side="left", padx=6)
        ttk.Button(bb, text="Page OTAFIX", command=lambda: webbrowser.open(
            (self.otafix or {}).get("page") or f"https://github.com/{OTAFIX_REPO}/releases")).pack(side="left")

        lf = self.lf_out = ttk.LabelFrame(f, text="Déroulement", padding=6)
        lf.pack(fill="both", expand=True, pady=(8, 0))
        self.out = tk.Text(lf, height=12, bg="#0d1117", fg="#d0d7de", font=(MONO_FONT, 9), wrap="word",
                           state="disabled")
        sb = ttk.Scrollbar(lf, command=self.out.yview)
        self.out.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")          # d'abord : jamais poussé hors de la fenêtre
        self.out.pack(side="left", fill="both", expand=True)
        self.out.tag_configure("err", foreground="#ff7b72")
        self.out.tag_configure("ok", foreground="#7ee787")
        self.out.tag_configure("warn", foreground="#f0a040")
        if usb:                              # déjà lu par l'USB
            self.v_inst = dev.get("ver") or "?"
            self.lbl_inst.configure(text=("      " if repeater else "") + f"Modèle : {dev.get('model') or '?'}      "
                                    f"Firmware installé : {fw_label(self.v_inst)}  (lu en USB)")
        elif repeater:
            self.write("USB : répéteur branché au PC. À distance : après « start ota », un ESP32 ouvre un point "
                       "d'accès WiFi « MeshCore-OTA » et un nRF52 (RAK, T1000-E…) passe en mode DFU Bluetooth ; "
                       "le PC doit être à portée (WiFi : quelques dizaines de mètres, Bluetooth : souvent moins). "
                       "Une mise à jour normale garde les réglages du répéteur.\n")
            self.start_read()
        else:
            self.write("Une mise à jour normale garde les réglages, les contacts et les canaux du "
                       f"{self.mot}.\n")
            if dev.get("ver") and dev.get("model"):
                self.rd_lbl.configure(text=f"✔ Infos du {self.mot} déjà lues (fenêtre « Mon compagnon »).", foreground="#1a7f37")
                self.rd_btn.configure(text="Relire")
                self.rd_btn.pack(side="left", padx=(8, 0))
            else:
                self.start_read()
        w.update_idletasks()
        corps.ajuste()
        w.update_idletasks()                 # polices plus larges (Linux) : tous les boutons doivent rester visibles
        w.geometry(f"{min(max(ech(860), w.winfo_reqwidth()), w.winfo_screenwidth() - 20)}x{taille(860, 640).split('x')[1]}")
        self.refresh_ports()
        self.win.after(2000, self._port_tick)
        threading.Thread(target=self.load, daemon=True).start()

    def start_read(self):
        """Lance (ou relance) l'interrogation du répéteur, avec une ligne d'état qui compte les secondes."""
        if getattr(self, "_reading", False):
            return
        self._reading, self._read_t0 = True, time.time()
        self.rd_btn.pack_forget()
        self.rd_btn.configure(text="Réessayer")
        self.rd_lbl.configure(foreground="#a15c00")
        if self.rep:
            self.lbl_inst.configure(text="      Firmware installé : interrogation en cours…")
        self._read_tick()
        threading.Thread(target=self.read_repeater if self.rep else self.read_companion, daemon=True).start()

    def read_companion(self):
        """Modèle et version du compagnon connecté (par Bluetooth)."""
        w = self.app.worker
        if not self.app.connected:
            self.ui(lambda: self.read_done(False, f"{self.mot.capitalize()} non connecté : impossible de lire son modèle et sa "
                                                  "version (le flash USB reste possible en choisissant la carte)."))
            return
        try:
            info = w.submit(w.node_info()).result(60)
            d = (info or {}).get("device") or {}
            err = None if d.get("ver") or d.get("model") else f"le {self.mot} n'a pas donné son modèle ni sa version"
        except Exception as e:
            d, err = {}, str(e) or "pas de réponse"

        def done():
            if err:
                self.read_done(False, f"Lecture impossible ({err}). Vérifie la connexion du {self.mot}, puis réessaie.")
                return
            self.dev.update(d)
            self.v_inst = d.get("ver", "?")
            self.lbl_inst.configure(text=f"Modèle : {d.get('model', '?')}      Firmware installé : "
                                         f"{fw_label(self.v_inst)}")
            self.read_done(True, "")
            if self.rel or self.rel_off or fw_zeph(self.v_inst):
                self.loaded(self.rel_off or self.rel, None)
        self.ui(done)

    def _read_tick(self):
        if not getattr(self, "_reading", False):
            return
        try:
            self.rd_lbl.configure(text=("⏳ Interrogation du répéteur par la radio (connexion, ver, board)… "
                                        if self.rep else f"⏳ Lecture du modèle et de la version du {self.mot}… ")
                                  + f"{int(time.time() - self._read_t0)} s")
            self.win.after(1000, self._read_tick)
        except tk.TclError:
            pass

    def read_done(self, ok, msg):
        self._reading = False
        try:
            if ok:
                self.rd_lbl.configure(text=f"✔ {'Répéteur interrogé' if self.rep else 'Compagnon lu'} "
                                           f"({int(time.time() - self._read_t0)} s).", foreground="#1a7f37")
                self.rd_btn.pack_forget()
            else:
                self.rd_lbl.configure(text=f"✖ {msg}", foreground="#c00000")
                self.rd_btn.pack(side="left", padx=(8, 0))
        except tk.TclError:
            pass

    def read_repeater(self):
        """Version (ver) et carte (board) du répéteur, par la radio (connexion admin conseillée)."""
        w, r = self.app.worker, self.rep
        if not self.app.connected:
            self.ui(lambda: (self.lbl_inst.configure(text="      Firmware installé : inconnu"),
                             self.read_done(False, "Compagnon non connecté : impossible d'interroger le répéteur.")))
            return
        try:                                   # connexion (sans mot de passe si la clé du compagnon est connue)
            w.submit(w.admin_login(r["key"], r["name"], RepeaterAdminWindow.PASSWORDS.get(r["key"], ""),
                                   r["typ"])).result(60)
        except Exception:
            pass
        try:
            ver = w.submit(w.admin_cmd(r["key"], "ver", r["name"], r["typ"])).result(60)
        except Exception as e:
            ver = f"Erreur : {e}"
        try:
            board = w.submit(w.admin_cmd(r["key"], "board", r["name"], r["typ"])).result(60)
        except Exception:
            board = ""

        def done():
            v = (ver or "").lstrip("> ").strip()
            b = (board or "").lstrip("> ").strip()
            if v.startswith("Erreur") or not fw_version(v):
                self.lbl_inst.configure(text="      Firmware installé : inconnu")
                self.read_done(False, f"Pas de réponse utilisable du répéteur ({v[:90] or 'rien reçu'}). "
                                      "Il est peut-être hors de portée, ou il faut se connecter en admin "
                                      "(bouton « Configuration… »), puis réessayer.")
            else:
                self.read_done(True, "")
                self.v_inst = v.split()[0]
                bt = "" if (not b or b.startswith("Erreur") or "unknown" in b.lower() or "error" in b.lower()) else b
                if bt:
                    self.dev["model"] = bt
                self.lbl_inst.configure(text=(f"   — carte : {bt}" if bt else "")
                                             + f"      Firmware installé : {fw_label(v[:60])}")
                if self.rel or self.rel_off or fw_zeph(self.v_inst):
                    self.loaded(self.rel_off or self.rel, None)
            self.write(f"ver → {v[:120]}\n" + (f"board → {b[:80]}\n" if b else ""))
        self.ui(done)

    # ---------------------------------------------------------------- outils
    def ui(self, fn):
        self.app.ui_queue.put(("call", {"fn": fn}))

    def write(self, text, tag=None):
        try:
            self.out.configure(state="normal")
            prog = text.startswith("\r")
            if prog:                                    # progression d'esptool : remplace la ligne précédente
                if getattr(self, "_prog", False):
                    self.out.delete("end-2l linestart", "end-1c")
                text = text[1:]
            self._prog = prog
            self.out.insert("end", text, tag)
            self.out.configure(state="disabled")
            self.out.see("end")
        except tk.TclError:
            pass

    def refresh_ports(self):
        try:
            from serial.tools import list_ports
            found = list(list_ports.comports())
            ports = [(p.device, p.description or "") for p in found]
            self.ports_usb = [p.device for p in found if p.vid is not None]   # vrais ports USB (pas ceux du Bluetooth)
        except Exception as e:
            ports, self.ports_usb = [], []
            log.info("Ports série : %s", e)
        self.ports = ports
        vals = [f"{d} — {desc}" for d, desc in ports]
        self.cb_port.configure(values=vals)
        if self.port.get() and self.port.get() not in vals:
            self.port.set("")                    # module débranché
        if vals and not self.port.get():
            usb = [v for v in vals if v.split(" — ")[0] in self.ports_usb]
            pref = next((v for v in usb if re.search(r"usb|serial|cp210|ch34|ch91|esp|jtag|uart", v, re.I)),
                        usb[0] if usb else "")
            self.port.set(pref)
        self.usb_hint()

    def usb_hint(self):
        """Ligne visible « branche-le en USB » pour un ESP32 mis à jour par câble, avec l'état du port."""
        b = self.boards_get()
        esp = ("bin" in b or "merged" in b) and "uf2" not in b
        if not esp or self.mode.get() != "usb":
            self.lbl_usb.pack_forget()
            return
        port = self.port.get().split(" — ")[0]
        why = "" if self.rep else " : pas de mise à jour par Bluetooth"
        if port:
            txt, col = f"✔ ESP32{why}. Port USB trouvé : {port} (vérifie que c'est bien ce module).", "#1a7f37"
        else:
            txt, col = (f"⚠ ESP32{why}. Branche ce module au PC avec un câble USB (de données, pas seulement de "
                        "charge) : le port sera détecté tout seul.", "#c05000")
        self.lbl_usb.configure(text=txt, foreground=col)
        self.lbl_usb.pack(anchor="w", fill="x", pady=(0, 6), before=self.r1)

    def _port_tick(self):
        """Tant que la fenêtre est ouverte : suit le branchement USB d'un ESP32 (toutes les 2 s)."""
        try:
            if not self.win.winfo_exists():
                return
            if not self.busy and self.lbl_usb.winfo_manager():
                self.refresh_ports()
            self.win.after(2000, self._port_tick)
        except tk.TclError:
            pass

    def reload_fw(self):
        self.btn_fw_retry.pack_forget()
        self.lbl_latest.configure(text="Dernière version officielle : recherche sur GitHub…", foreground="#555")
        threading.Thread(target=self.load, args=(False,), daemon=True).start()

    def _fw_tick(self):
        if getattr(self, "rel", None) or not getattr(self, "_fw_wait", False):
            return
        try:
            self.lbl_file.configure(text=f"⏳ Recherche du dernier firmware officiel sur GitHub… "
                                         f"{int(time.time() - self._fw_t0)} s", foreground="#a15c00")
            self.win.after(1000, self._fw_tick)
        except tk.TclError:
            pass

    def load(self, with_otafix=True):
        self._fw_wait, self._fw_t0 = True, time.time()
        self.ui(self._fw_tick)
        try:
            rel = fw_latest(self.role) if self.role != "companion" else fw_latest_companion()
            err = None
        except Exception as e:
            rel, err = None, str(e)
        self.ui(lambda: self.loaded(rel, err))
        if not with_otafix:
            return
        try:
            ota = otafix_latest()
        except Exception as e:
            ota = {"erreur": str(e)}
        self.ui(lambda: self.bl_loaded(ota))

    def est_zeph(self):
        """Vrai si le module a ZephCore et qu'on reste dessus (mise à jour ZephCore)."""
        return bool(fw_zeph(self.v_inst)) and self.src.get() == "zeph"

    def src_change(self):
        self.board.set("")
        self.full.set(False)
        self.loaded(self.rel_off, None if self.rel_off else "liste pas encore lue")

    def load_zeph(self):
        try:
            rel, err = zeph_latest(), None
        except Exception as e:
            rel, err = None, str(e)

        def done():
            self._z_cherche, self.rel_z = False, rel
            if self.est_zeph():
                self.loaded(rel, err, zeph=True)
        self.ui(done)

    def loaded(self, rel, err, zeph=False):
        if rel and not rel.get("zeph"):
            self.rel_off = rel
        if fw_zeph(self.v_inst) and not self.srcf.winfo_manager():
            self.srcf.pack(fill="x", pady=(0, 6), before=self.modef)
        if self.est_zeph() and not zeph:
            if self.rel_z:
                rel, err = self.rel_z, None
            else:
                self.lbl_latest.configure(text="Dernière version ZephCore : recherche sur GitHub…", foreground="#555")
                if not self._z_cherche:
                    self._z_cherche = True
                    threading.Thread(target=self.load_zeph, daemon=True).start()
                return
        self._fw_wait = False
        if not rel:
            self.lbl_latest.configure(text=f"Dernière version : vérification impossible ({err})", foreground="#c00000")
            self.lbl_file.configure(text="✖ Liste des firmwares non disponible (GitHub injoignable ?).",
                                    foreground="#c00000")
            self.btn_fw_retry.pack(side="left", padx=(8, 0))
            if self.board.get() == FW_LOCAL:     # un fichier du PC n'a pas besoin de GitHub
                self.update_choice()
            return
        self.lbl_file.configure(foreground="#1a5fb4")
        self.rel = rel
        ez = bool(rel.get("zeph"))
        self.boards = zeph_boards(rel["assets"], self.role) if ez else fw_boards(rel["assets"], FW_ROLES[self.role][1])
        latest, inst = fw_version(rel["version"]), fw_version(self.v_inst)
        zeph = fw_zeph(self.v_inst)
        if ez:
            txt = f"Dernière version ZephCore (non officiel) : {fw_zeph(rel['version'])} — "
            txt, col = (txt + f"ton {self.mot} est à jour", "#1a7f37") if inst and latest and inst >= latest else (
                txt + "mise à jour disponible", "#a15c00")
        elif zeph:
            txt, col = (f"Ton {self.mot} a ZephCore {zeph}. Firmware officiel : v{rel['version']} (l'installer efface tous "
                        "ses réglages)",
                        "#a15c00")
        elif inst and latest and inst >= latest:
            txt, col = f"Dernière version officielle : v{rel['version']} — ton {self.mot} est à jour", "#1a7f37"
        elif inst and latest:
            txt, col = f"Dernière version officielle : v{rel['version']} — mise à jour disponible", "#a15c00"
        else:
            txt, col = f"Dernière version officielle : v{rel['version']}", "#555"
        self.btn_fw_retry.pack_forget()
        if rel.get("hors_ligne"):
            txt = (f"GitHub injoignable : dernier firmware en stock (dossier firmware) : v{fw_label(rel['version'])}".replace(
                   "vZeph", "Zeph")
                   + (" — plus récent que celui installé" if inst and latest and inst < latest else ""))
            col = "#a15c00"
            self.btn_fw_retry.pack(side="left", padx=(8, 0))
        self.lbl_latest.configure(text=txt, foreground=col)
        self.btn_page.configure(state="normal")
        names = [FW_LOCAL] + sorted(self.boards, key=str.lower)
        self.cb_board.configure(values=names)
        if self.board.get() == FW_LOCAL:         # déjà choisi : la lecture du modèle ne le remplace pas
            self.update_choice()
            return
        if ez:
            g = zeph_carte(self.dev.get("model"))
            g = g if g in self.boards else None
            if self.board.get() and self.board.get() not in self.boards:
                self.board.set("")
            if g and not self.board.get():
                self.board.set(g)
            self.lbl_guess.configure(text=f"(carte annoncée par le {self.mot})" if g else
                                     "(carte pas trouvée : choisis-la, en étant sûr du modèle)",
                                     foreground="#888" if g else "#c00000")
            self.update_choice()
            return
        pat = FW_ROLES[self.role][1]
        g, absente = fw_guess_rel(self.dev.get("model"), self.boards, rel, pat, self.tx_max())
        if not g and not absente and self.rep and not self.board.get():
            g, absente = fw_guess_rel(self.rep["name"], self.boards, rel, pat)
        if absente:                              # hors ligne : ne surtout pas proposer une carte voisine
            self.board.set("")
        if self.board.get() and not g:
            g = self.board.get()
        if g:
            self.board.set(g)
            self.lbl_guess.configure(text=f"(choisie d'après le modèle du {self.mot} — vérifie)", foreground="#888")
        elif absente:
            self.lbl_guess.configure(text=f"({absente} : pas en stock, il faut Internet)", foreground="#c00000")
        elif fw_tbeam(self.dev.get("model")):
            self.lbl_guess.configure(text="(T-Beam : choisis selon sa puce radio, SX1262 ou SX1276)",
                                     foreground="#c00000")
        else:
            self.lbl_guess.configure(text="(modèle non reconnu : choisis ta carte)", foreground="#c00000")
        self.update_choice()

    def tx_max(self):
        """Puissance maximale annoncée par le compagnon connecté (dBm), None pour un répéteur."""
        mc = self.app.worker.mc
        return ((mc.self_info or {}) if mc and not self.rep else {}).get("max_tx_power")

    def choisir_local(self):
        """Boîte de sélection de fichier du système ; le fichier est analysé tout de suite."""
        path = fw_choisir_fichier(self.app, self.win)
        if not path:
            return
        self.lire_local(path)

    def lire_local(self, path):
        """Analyse (ou relit, s'il vient d'être recompilé) le fichier local. Renvoie True s'il est installable."""
        try:
            self.local, self.local_err = fw_local(path), ""
        except Exception as e:
            self.local, self.local_err = None, f"{os.path.basename(path)} : {e}"
        self.update_choice()
        return self.local is not None

    def boards_get(self):
        """Fichiers de la carte choisie ; pour un fichier local, la même forme avec ce seul fichier."""
        if self.board.get() == FW_LOCAL:
            return {self.local["forme"]: self.local} if self.local else {}
        return self.boards.get(self.board.get()) or {}

    def choice(self):
        """(type, fichier) à installer : ("esp32", asset) ou ("uf2", asset) ou (None, None)."""
        if self.board.get() == FW_LOCAL:
            a, ota = self.local, self.mode.get() == "ota"
            if not a:
                return None, None
            if a["forme"] == "zip":
                return ("dfu", a) if ota else (None, None)
            if a["forme"] == "uf2":
                return (None, None) if ota else ("uf2", a)
            if ota:
                return ("ota", a) if self.rep and a["forme"] == "bin" else (None, None)
            return "esp32", a
        b = self.boards.get(self.board.get()) or {}
        if self.mode.get() == "ota" and "zip" in b and "uf2" in b:   # nRF52 : DFU Bluetooth avec le .zip
            return "dfu", b["zip"]
        if "uf2" in b:                               # nRF52 / RP2040 (un .bin RP2040 n'est pas pour esptool)
            return "uf2", b["uf2"]
        if "bin" in b or "merged" in b:
            if self.mode.get() == "ota":
                return ("ota", b["bin"]) if b.get("bin") and self.rep else (None, None)
            a = b.get("merged") if self.full.get() or a_zeph(b) else b.get("bin")
            return ("esp32", a) if a else (None, None)
        return None, None

    def bl_loaded(self, ota):
        self.otafix = ota if not ota.get("erreur") else None
        if not self.otafix:
            self.lbl_bl.configure(text=f"Dernier bootloader OTAFIX : vérification impossible ({ota.get('erreur')})",
                                  foreground="#c00000")
        self.update_choice()

    def bl_assets(self):
        """(carte OTAFIX, {"uf2", "zip"}) pour la carte choisie, ou (None, {})."""
        ob = otafix_board(self.board.get())
        return ob, ((self.otafix or {}).get("boards", {}).get(ob) or {}) if ob else {}

    def bl_update(self):
        b = self.boards.get(self.board.get()) or {}
        if not b:
            if self.otafix:
                self.lbl_bl.configure(text=f"Dernière version : OTAFIX {self.otafix['version']}. Choisis d'abord la "
                                           f"carte du {self.mot}.", foreground="#555")
            return
        ob, ba = self.bl_assets()
        nrf = "uf2" in b and "zip" in b
        found = ""
        if self.bl_found:
            bi = self.bl_found
            found = (f"Bootloader du {self.mot} : " + (f"OTAFIX {bi['otafix']}" if bi["otafix"] else
                                                  "OTAFIX (version lisible en USB)" if bi.get("probable") else
                                                  "pas OTAFIX")
                     + (f" ({bi['texte']})" if bi["texte"] else "") + ".  ")
        if not nrf:
            txt, col = "Pas de bootloader à installer pour cette carte (pas un nRF52).", "#888"
        elif not self.otafix:
            txt, col = found + "Dernière version OTAFIX inconnue.", "#555"
        elif not ba:
            txt, col = found + f"Pas de bootloader OTAFIX connu pour la carte {self.board.get()}.", "#a15c00"
        else:
            last = self.otafix["version"]
            if self.bl_found and self.bl_found["otafix"] and fw_version(self.bl_found["otafix"]) >= fw_version(last):
                col = "#1a7f37"
                found += "À jour. "
            else:
                col = "#a15c00" if self.bl_found else "#555"
            txt = (found + f"Dernière version : OTAFIX {last} ({ob}). "
                   + (f"Méthode USB : mise à jour par copie sur le lecteur du {self.mot}, puis firmware. "
                      if self.mode.get() != "ota" else
                      "Méthode à distance : SoftDevice + bootloader par Bluetooth, puis firmware. ")
                   + "Le bootloader efface le programme : le firmware est réinstallé juste après (réglages gardés).")
        self.lbl_bl.configure(text=txt, foreground=col)
        ok = nrf and bool(ba) and not self.busy and (ba.get("zip") if self.mode.get() == "ota" else ba.get("uf2"))
        self.btn_bl.configure(state="normal" if ok else "disabled")
        self.btn_bl_read.configure(state="normal" if nrf and not self.busy else "disabled")

    def update_choice(self):
        self.bl_update()
        local = self.board.get() == FW_LOCAL
        if local:
            self.locf.pack(fill="x", pady=(6, 0), before=self.r2)
            if self.local:
                forme = FW_FORMES[self.local["forme"]]
                txt = f"{self.local['nom']}   ({self.local['marque'] or 'marque inconnue'}, {self.local['puce']}, {forme})"
                col = "#c05000" if fw_local_marque(self.local, fw_zeph(self.v_inst)) else "#1a5fb4"
            else:
                txt, col = (f"✖ {self.local_err}", "#c00000") if self.local_err else ("sélectionner le fichier", "#888")
            self.lbl_local.configure(text=txt, foreground=col)
            self.lbl_guess.configure(text="(firmware non officiel : vérifie qu'il est fait pour ta carte)",
                                     foreground="#c05000")
            if self.local:                     # le type de fichier impose la méthode
                if self.local["forme"] == "zip":
                    self.mode.set("ota")
                elif self.local["forme"] in ("uf2", "merged"):
                    self.mode.set("usb")
        else:
            self.locf.pack_forget()
            if self.board.get() and "non officiel" in str(self.lbl_guess.cget("text")):
                self.lbl_guess.configure(text="")
        if not getattr(self, "rel", None) and not local:     # liste pas encore lue (attente ou erreur affichée)
            return
        b = self.boards_get()
        esp = ("bin" in b or "merged" in b) and "uf2" not in b
        nrf = ("zip" in b or self.local["puce"] == "nRF52") if local and b else "zip" in b and "uf2" in b
        zeph = a_zeph(b) or (not local and self.est_zeph())
        ota_ok = (esp or nrf) if self.rep else nrf
        if fw_zeph(self.v_inst) and not self.rep:  # le compagnon ZephCore n'a pas de mise à jour Bluetooth de ce type
            ota_ok = False
        if zeph:                                 # à distance : seulement un répéteur nRF52 (« start ota » puis Bluetooth)
            ota_ok = nrf and bool(self.rep)
        if self.usb:
            ota_ok = False
        if local and b:
            ota_ok = "zip" in b or ("bin" in b and bool(self.rep))
            self.full.set("merged" in b)
        self.rb_ota.configure(state="normal" if ota_ok or (not b and not zeph) else "disabled")
        if not ota_ok and b and self.mode.get() == "ota":
            self.mode.set("usb")
        self.usb_hint()
        if esp or local or zeph:                 # OTAFIX : nRF52 officiels seulement (il réinstalle leur firmware)
            self.blf.pack_forget()
        elif not self.blf.winfo_manager():
            self.blf.pack(fill="x", pady=(8, 0), before=self.lf_out)
        if esp:                                  # le mode DFU n'existe que sur les nRF52
            self.btn_dfu_out.pack_forget()
        else:
            if not self.btn_dfu_out.winfo_manager():
                self.btn_dfu_out.pack(side="left", padx=(6, 0), after=self.btn_cancel)
        chip = "nrf" if nrf else "esp" if esp else None
        if not self.rep and b and not local and not fw_zeph(self.v_inst) and chip != getattr(self, "_chip_said", None):
            self._chip_said = chip
            if chip == "nrf":
                self.write(f"\n{self.board.get()} est un nRF52 : la mise à jour est possible par Bluetooth "
                           "(méthode « Bluetooth »), mais elle est plus rapide et plus sûre par USB (copie sur le "
                           f"lecteur du {self.mot}, quelques secondes).\n")
            elif chip == "esp":
                self.write(f"\n{self.board.get()} est un ESP32 : pas de mise à jour par Bluetooth pour ce "
                           f"{self.mot}, il faut le brancher en USB et choisir son port.\n", "warn")
        kind, a = self.choice()
        if kind in ("ota", "dfu"):
            self.full.set(False)
        self.chk_full.configure(state="normal" if "merged" in b and kind == "esp32" and not local and not zeph else "disabled")
        if zeph:
            self.full.set(False)
        if not a and local:
            self.lbl_file.configure(text="Ce fichier ne convient pas à la méthode choisie." if b else "")
            self.btn_flash.configure(state="disabled")
            return
        if not a:
            self.lbl_file.configure(text="" if not self.board.get() else
                                    "Ce type de fichier n'est pas en stock pour cette carte : il faut Internet."
                                    if self.rel.get("hors_ligne") else
                                    "Pas de fichier installable ici pour cette carte : utilise le flasheur web officiel.")
            self.btn_flash.configure(state="disabled")
            return
        where = ("à l'adresse 0x0 (réglages gardés)" if zeph else "à l'adresse 0x0 (complète)" if self.full.get() else "à l'adresse 0x10000 (programme seul)") \
            if kind == "esp32" else "par WiFi (point d'accès MeshCore-OTA du répéteur)" if kind == "ota" \
            else ("par Bluetooth (mode DFU du répéteur, PC à portée Bluetooth)" if self.rep else
                  f"par Bluetooth (le {self.mot} passe en mode DFU ; plus lent que l'USB)") if kind == "dfu" \
            else f"par copie sur le lecteur USB du {self.mot} (mode bootloader)"
        self.lbl_file.configure(text=f"{a['nom']}  ({a['taille'] // 1024} Ko) — {where}")
        self.cb_port.configure(state="normal" if kind == "esp32" else "disabled")
        self.btn_flash.configure(state="disabled" if self.busy else "normal")

    # ---------------------------------------------------------------- installation
    def flash(self):
        kind, a = self.choice()
        if not a or self.busy:
            return
        board = self.board.get()
        model = self.dev.get("model", "?")
        if a.get("local"):
            if not self.lire_local(a["local"]):  # relu : il a pu être recompilé ou déplacé depuis
                return
            kind, a = self.choice()
            if not a:
                return
            if kind == "esp32" and not self.port.get().strip():
                messagebox.showwarning("TiltoCore", "Branche le module en USB : son port n'est pas encore trouvé.",
                                       parent=self.win)
                return
            g = fw_guess_board(model, self.boards, self.tx_max()) if self.boards else None
            bg = self.boards.get(g) or {}
            fam = ("nrf52" if "zip" in bg else "rp2040") if "uf2" in bg else "esp32" if bg else next(
                (p["famille"] for p in usb_ports() if p["port"] == self.port.get().split(" — ")[0]), None)
            if fw_zeph(self.v_inst) and a.get("marque") != "ZephCore" and a["forme"] == "bin":
                messagebox.showwarning("TiltoCore", ZEPH_ESP32, parent=self.win)
                return
            warn = fw_local_alertes(a, model, fam) + fw_local_marque(a, fw_zeph(self.v_inst))
        else:
            warn = "" if (zeph_carte(model) == board.split("-")[0] if a_zeph(self.boards_get()) else
                          fw_guess_board(model, {board: 1}, self.tx_max())) else \
                f"\n\nATTENTION : la carte choisie ({board}) ne correspond pas au modèle annoncé ({model})."
        if self.rep and model == "?" and not a.get("local"):
            warn = f"\n\nVérifie bien que le répéteur est une carte « {board} » : il n'a pas donné son modèle."
        if a.get("genre") == "zephcore":
            warn += ("\n\nZephCore est un firmware NON OFFICIEL. D'après son auteur, une mise à jour garde le nom, la clé, les "
                     "réglages et les contacts.")
            if (fw_version(self.v_inst) or (0,)) > (fw_version(self.rel["version"]) or (0,)):
                warn += "\n\nATTENTION : la version installée est plus récente que celle-ci."
        elif fw_zeph(self.v_inst) and not a.get("local"):
            if kind == "ota" or (kind == "esp32" and not self.full.get()):
                messagebox.showwarning("TiltoCore", ZEPH_ESP32, parent=self.win)
                return
            warn += ZEPH_FLASH.format(v=fw_zeph(self.v_inst))
        port = None
        if kind == "ota":
            msg = (f"Mettre à jour le répéteur {self.rep['name']} par WiFi avec {a['nom']} ?\n\n"
                   "1. TiltoCore télécharge le firmware (tant que le PC a Internet).\n"
                   "2. Il envoie « start ota » au répéteur (connexion admin nécessaire).\n"
                   "3. Tu connectes le WiFi du PC au réseau « MeshCore-OTA ».\n"
                   "4. TiltoCore envoie le firmware ; le répéteur redémarre ensuite.\n\n"
                   "Le PC doit être à portée WiFi du répéteur." + warn)
        elif kind == "dfu" and not self.rep:
            msg = (f"Mettre à jour le {self.mot} par Bluetooth avec {a['nom']} ?\n\n"
                   "1. TiltoCore télécharge le firmware.\n"
                   f"2. Il coupe la liaison MeshCore et fait passer le {self.mot} en mode DFU Bluetooth.\n"
                   f"3. Il envoie le firmware (quelques minutes, plus lent que l'USB), puis le {self.mot} redémarre "
                   "et TiltoCore se reconnecte.\n\n"
                   f"Garde le {self.mot} près du PC. Si l'envoi échoue, le {self.mot} reste en mode DFU : relance "
                   "l'installation (ou « Sortir du mode DFU »), ou passe par l'USB." + warn)
        elif kind == "dfu":
            msg = (f"Mettre à jour le répéteur {self.rep['name']} par Bluetooth avec {a['nom']} ?\n\n"
                   "1. TiltoCore télécharge le firmware.\n"
                   "2. Il envoie « start ota » au répéteur (connexion admin nécessaire) : le répéteur passe en "
                   "mode DFU Bluetooth.\n"
                   "3. TiltoCore le trouve en Bluetooth, envoie le firmware (quelques minutes), puis le "
                   "répéteur redémarre.\n\n"
                   "Le PC doit être à portée Bluetooth du répéteur. Le bootloader « OTAFIX » est conseillé : "
                   "en cas d'échec, le répéteur reste alors en mode DFU et on peut recommencer." + warn)
        elif kind == "esp32":
            port = (self.port.get().split(" — ")[0]).strip()
            if not port:
                self.precharger(board)
                return
            msg = (f"Installer {a['nom']} sur le {'répéteur' if self.rep else 'compagnon'} branché en USB ({port}) ?\n\n"
                   + ("Installation COMPLÈTE : les réglages, contacts et canaux seront effacés."
                      if self.full.get() else "Mise à jour : réglages, contacts et canaux sont gardés.")
                   + "\n\nAucun bouton à presser : le PC met lui-même l'ESP32 en mode installation par l'USB."
                   + ("" if self.rep else "\n\nLa connexion Bluetooth de TiltoCore sera coupée pendant le flash.")
                   + warn)
        elif kind == "uf2":
            msg = (f"Installer {a['nom']} par USB ?\n\n1. Branche le {self.mot} au PC avec un câble USB (de données, "
                   "pas seulement de charge).\n2. Après le téléchargement, appuie DEUX FOIS rapidement sur le "
                   f"bouton RESET du {self.mot} : il apparaît comme une clé USB.\n3. TiltoCore y copie le firmware, "
                   f"puis le {self.mot} redémarre." + warn)
        if not messagebox.askyesno("TiltoCore — firmware", msg, parent=self.win, icon="warning" if warn else "question"):
            return
        self.board_flash = board
        self.busy = True
        self.cancel = False
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        self.btn_bl_read.configure(state="disabled")
        self.btn_dfu_out.configure(state="disabled")
        self.btn_cancel.configure(state="normal" if kind == "dfu" else "disabled")
        threading.Thread(target=self.run_flash, args=(kind, a, port), daemon=True).start()

    def say(self, text, tag=None):
        self.ui(lambda: self.write(text, tag))

    def run_flash(self, kind, a, port):
        import hashlib
        import subprocess
        target = None if self.rep or self.usb else self.app.worker.target
        ok = False
        path = None
        try:
            self.say("\n")
            data = fw_fetch(a, self.say)
            self.garder_carte()
            if kind not in ("ota", "dfu"):               # envoi par radio : directement depuis la mémoire
                path = temp_ecrit(a["nom"], data)
            if kind == "ota":
                ok = self.run_ota(data, a)
            elif kind == "dfu":
                ok = self.run_dfu(data, a)
            elif kind == "uf2":
                self.say(f"➜ Branche le {self.mot} en USB, puis appuie DEUX FOIS rapidement sur son bouton RESET "
                         "(environ une demi-seconde entre les deux appuis).\n"
                         "   Le voyant change (clignote ou pulse lentement) et un lecteur USB apparaît "
                         f"(RAK4631, XIAO-SENSE, T1000-E…).\nAttente du lecteur du {self.mot} (2 minutes max)…\n",
                         "warn")
                t0 = time.time()
                t_end = t0 + 120
                drive, nxt = None, t0 + 30
                while time.time() < t_end and not drive:
                    drive = find_uf2_drive()
                    if not drive and time.time() > nxt:
                        nxt += 30
                        self.say("Pas encore de lecteur : refais le double appui sur RESET, un peu plus vite. "
                                 "Vérifie aussi que le câble USB transporte les données (certains câbles ne font "
                                 "que charger).\n", "warn")
                    time.sleep(1)
                if not drive:
                    raise RuntimeError(f"lecteur du {self.mot} introuvable (mode bootloader non détecté)")
                self.say(f"Lecteur trouvé : {drive} — copie du firmware…\n")
                try:
                    shutil.copyfile(path, os.path.join(drive, a["nom"]))
                except OSError as e:
                    if not os.path.exists(drive):       # le module a redémarré avant la fin de la copie : normal
                        log.info("Copie UF2 : %s (le module a redémarré)", e)
                    else:
                        raise
                ok = True
            else:
                ensure_esptool(self.say)         # avant de couper la liaison avec le compagnon
                if not self.rep and not self.usb:
                    self.say(f"Déconnexion Bluetooth du {self.mot}…\n")
                    try:
                        self.app.worker.submit(self.app.worker.stop_auto()).result(20)
                    except Exception:
                        pass
                self.say(f"{self.mot.capitalize()} ESP32 branché en USB sur " + port + " : aucun bouton à presser, sauf si on te "
                         "le demande ci-dessous.\n")
                esptool_flash(port, path, self.full.get() or a.get("genre") == "zephcore", self.say,
                              guide=lambda t: t and self.say("\n" + t + "\n", "warn"),
                              progres=lambda pct, titre: self.say(f"\r  {titre} : {pct} %\n"))
                ok = True
        except Exception as e:
            log.exception("Flash du firmware")
            self.say(f"\nÉchec : {e}\n", "err")
        finally:
            temp_efface(path)
            def done():
                self.busy = False
                self.update_choice()
                self.btn_cancel.configure(state="disabled")
                self.btn_dfu_out.configure(state="normal")
                if not ok and not self.rep and kind in ("dfu", "esp32") and target:
                    self.write(f"Reconnexion Bluetooth au {self.mot} dans 20 s…\n")
                    self.app.root.after(20000, lambda: self.app.worker.submit(self.app.worker.start_auto(target)))
                if ok and self.rep:
                    self.write("\nFirmware installé. Le répéteur redémarre." + (
                        " Reconnecte le WiFi du PC à ton réseau habituel." if kind == "ota" else "") + "\n", "ok")
                    if kind in ("ota", "dfu"):
                        self.verify_later(a)
                elif ok:
                    self.write(f"\nFirmware installé. Le {self.mot} redémarre" + (
                        "." if self.usb else " ; reconnexion Bluetooth dans 15 s.") + "\n", "ok")
                    if target:
                        self.app.root.after(15000, lambda: self.app.worker.submit(self.app.worker.start_auto(target)))
            self.ui(done)

    OTA_HOST = "192.168.4.1"

    def enter_dfu(self):
        """Fait passer le module en mode DFU Bluetooth : « start ota » pour un répéteur, service DFU du firmware
        pour le compagnon (liaison MeshCore coupée d'abord). Renvoie la réponse ("Erreur : …" si échec)."""
        w, r = self.app.worker, self.rep
        if r:
            self.say("Envoi de « start ota » au répéteur…\n")
            try:
                res = w.submit(w.admin_cmd(r["key"], "start ota", r["name"], r["typ"])).result(90)
            except Exception as e:
                res = f"Erreur : {e}"
        else:
            target = w.target
            if not target:
                return f"Erreur : adresse Bluetooth du {self.mot} inconnue (connecte-le une fois)"
            addr = target.get("address") if isinstance(target, dict) else target
            self.say("Déconnexion de la liaison MeshCore…\n")
            try:
                w.submit(w.stop_auto()).result(20)
            except Exception:
                pass
            time.sleep(3)
            self.say(f"Passage du {self.mot} en mode DFU Bluetooth ({addr})…\n")
            try:
                w.submit(dfu_buttonless(addr, self.say)).result(90)
                res = f"OK, le {self.mot} redémarre en mode DFU"
            except Exception as e:
                res = f"Erreur : {e}"
        self.say(f"Réponse : {res}\n", "err" if res.startswith("Erreur") else None)
        if res.startswith("Erreur"):
            self.say("Pas de réponse : s'il est déjà en mode DFU (essai précédent raté), on le cherche quand même.\n")
        return res

    def run_dfu(self, zdata, a):
        """nRF52 à distance : passage en mode DFU Bluetooth (start ota / service DFU du compagnon), puis DFU legacy."""
        w = self.app.worker
        dat, img = dfu_package(zdata)
        self.say(f"Paquet DFU : application {len(img) // 1024} Ko.\n")
        res = self.enter_dfu()
        stop = lambda: self.cancel
        try:
            found = w.submit(dfu_find(120 if not res.startswith("Erreur") else 30, self.say, stop)).result(200)
        except DfuCancelled:
            self.say("Annulé. Recherche du répéteur pour le faire sortir du mode DFU…\n")
            self.dfu_out(w)
            return False
        if not found:
            raise RuntimeError(f"aucun {self.mot} en mode DFU Bluetooth trouvé : PC hors de portée Bluetooth du "
                               + ("répéteur, ou « start ota » refusé (connexion admin ?)" if self.rep else
                                  f"{self.mot}, ou passage en mode DFU refusé : utilise l'USB"))
        dev, name, rssi, n = found
        self.say(f"Trouvé : {name or '?'} ({dev.address}, {rssi} dBm)"
                 + (f" — {n} {self.mot}s en mode DFU, je prends le plus proche" if n > 1 else "") + "\n", "ok")
        log.info("DFU %s via %s %s", (self.rep or {}).get("name", "compagnon"), name, dev.address)
        last = None
        for essai in (1, 2):
            try:
                return w.submit(dfu_legacy(dev, dat, img, self.say, cancel=stop)).result(1800)
            except DfuCancelled:
                self.say("Annulé. Sortie du mode DFU…\n")
                time.sleep(2)
                self.dfu_out(w, dev)
                return False
            except Exception as e:
                last = e
                log.warning("DFU essai %d : %s", essai, e)
                if essai == 1:
                    self.say(f"Problème : {e} — nouvel essai…\n", "warn")
                    time.sleep(3)
                    again = w.submit(dfu_find(45, self.say, stop)).result(90)
                    if again:
                        dev = again[0]
        self.say(f"Échec : {last}\nSortie du mode DFU (le {self.mot} relance son programme actuel s'il est "
                 "intact ; sinon il reste en mode DFU et il faut relancer l'installation)…\n", "err")
        time.sleep(2)
        self.dfu_out(w, dev)
        raise RuntimeError(f"{last}. Relance l'installation, ou utilise l'appli DFU du téléphone avec "
                           f"{temp_ecrit(a['nom'], zdata)} (fichier effacé à la fermeture de TiltoCore)")

    def dfu_out(self, w, dev=None):
        """Cherche le répéteur en mode DFU (si besoin) et le fait redémarrer sur son programme actuel."""
        try:
            if dev is None:
                found = w.submit(dfu_find(30, self.say)).result(60)
                if not found:
                    self.say(f"Aucun {self.mot} en mode DFU à portée Bluetooth : rien à faire (ou PC trop loin).\n")
                    return False
                dev = found[0]
                self.say(f"Trouvé : {found[1] or '?'} ({dev.address}). Envoi de la commande « reset »…\n")
            w.submit(dfu_reset(dev)).result(60)
            self.say(f"Commande « reset » envoyée : le {self.mot} quitte le mode DFU et relance son programme "
                     "actuel. Vérifie sa version dans une minute ; s'il ne répond pas, c'est que son programme "
                     "a été effacé par un envoi interrompu : il est resté en mode DFU, relance l'installation.\n", "ok")
            log.info("Sortie du mode DFU : %s", dev.address)
            return True
        except Exception as e:
            log.warning("Sortie du mode DFU : %s", e)
            self.say(f"Impossible de le faire sortir du mode DFU ({e}). Dernier recours : couper son "
                     "alimentation (batterie et panneau) puis la remettre.\n", "err")
            return False

    def verify_later(self, a, delay=45):
        """Après une installation à distance : attendre le redémarrage, puis lire « ver » par la radio."""
        want = None if a.get("local") else fw_version(self.rel["version"]) if self.rel else fw_version(a["nom"])
        self.write(f"Vérification automatique de la version (commande ver) dans {delay} s…\n")

        def run():
            w, r = self.app.worker, self.rep
            time.sleep(delay)
            v = ""
            for essai in range(1, 5):
                pwd = RepeaterAdminWindow.PASSWORDS.get(r["key"], "")
                # sans mot de passe si le répéteur connaît déjà la clé du compagnon
                try:
                    w.submit(w.admin_login(r["key"], r["name"], pwd, r["typ"])).result(60)
                except Exception:
                    pass
                try:
                    v = (w.submit(w.admin_cmd(r["key"], "ver", r["name"], r["typ"])).result(60) or "")
                except Exception as e:
                    v = f"Erreur : {e}"
                v = v.lstrip("> ").strip()
                if fw_version(v) and not v.startswith("Erreur"):
                    break
                self.say(f"ver (essai {essai}) : {v[:100]}" + (" — nouvel essai dans 20 s…" if essai < 4 else "")
                         + "\n", "warn")
                if essai < 4:
                    time.sleep(20)

            def done():
                if fw_version(v) and not v.startswith("Erreur"):
                    self.v_inst = v.split()[0]
                    self.lbl_inst.configure(text=(f"   — carte : {self.dev['model']}" if self.dev.get("model") else "")
                                            + f"      Firmware installé : {v[:60]}")
                    if self.rel:
                        self.loaded(self.rel, None)
                    good = want and fw_version(v)[:3] == want[:3]
                    self.write(f"ver → {v}\n" + ("Le répéteur répond, avec ton firmware local.\n" if a.get("local") else "Le répéteur fonctionne avec la nouvelle version. ✔\n" if good
                                                 else "Attention : ce n'est pas la version installée.\n"),
                               "ok" if good or a.get("local") else "warn")
                else:
                    self.write("Le répéteur ne répond pas encore à « ver » : réessaie dans quelques minutes depuis "
                               "« Configuration… » (reconnexion admin si besoin).\n", "warn")
            self.ui(done)
        threading.Thread(target=run, daemon=True).start()

    # ---------------------------------------------------------------- bootloader OTAFIX
    def bl_read(self):
        """Lit INFO_UF2.TXT sur le lecteur du module en mode bootloader USB."""
        drive = find_uf2_drive()
        if not drive:
            self.write(f"\nBranche le {self.mot} en USB et mets-le en mode bootloader (double appui rapide sur reset) : "
                       "un lecteur apparaît, puis clique à nouveau sur « Lire le bootloader (USB) ».\n")
            return
        try:
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                txt = fh.read()
        except OSError as e:
            self.write(f"\nLecture de INFO_UF2.TXT impossible : {e}\n", "err")
            return
        self.bl_found = bootloader_info(txt)
        self.write(f"\nINFO_UF2.TXT ({drive}) :\n{txt.strip()}\n")
        if self.bl_found["otafix"]:
            self.write(f"Bootloader OTAFIX {self.bl_found['otafix']} déjà installé.\n", "ok")
        else:
            self.write("Ce n'est pas le bootloader OTAFIX.\n", "err")
        self.write(f"Le {self.mot} est en mode bootloader : remets-le en marche (débranche-le, ou installe le "
                   "firmware).\n")
        self.update_choice()

    def bl_flash(self):
        if self.busy:
            return
        ob, ba = self.bl_assets()
        remote = self.mode.get() == "ota"
        b = self.boards.get(self.board.get()) or {}
        fwa = b.get("zip") if remote else b.get("uf2")
        bla = ba.get("zip") if remote else ba.get("uf2")
        if not (ob and bla and fwa):
            return
        self.force_bl = False
        if self.bl_found and self.bl_found["otafix"] and self.otafix and \
                fw_version(self.bl_found["otafix"]) >= fw_version(self.otafix["version"]):
            self.force_bl = True
            if not messagebox.askyesno("TiltoCore", f"Le bootloader OTAFIX {self.bl_found['otafix']} est déjà "
                                       "installé et à jour. Le réinstaller quand même ?", parent=self.win):
                return
        who = f"le répéteur {self.rep['name']}" if self.rep else f"le {self.mot}"
        if remote:
            msg = (f"Installer le bootloader OTAFIX {self.otafix['version']} ({ob}) sur {who} PAR BLUETOOTH, "
                   f"puis le firmware {fwa['nom']} ?\n\n"
                   + ("1. « start ota » : le répéteur passe en mode DFU Bluetooth.\n" if self.rep else
                      f"1. TiltoCore coupe la liaison MeshCore et fait passer le {self.mot} en mode DFU Bluetooth.\n") +
                   "2. TiltoCore lit son bootloader ; s'il est déjà OTAFIX à jour, il passe directement au firmware.\n"
                   "3. Sinon il envoie SoftDevice + bootloader (environ 190 Ko). Le répéteur les installe puis "
                   "redémarre en mode DFU, sans programme.\n"
                   "4. TiltoCore envoie ensuite le firmware.\n\n"
                   "RISQUE : une coupure de courant pendant que le répéteur recopie son bootloader (quelques "
                   "secondes après l'envoi) peut le bloquer, et il faudra alors le reprendre en USB. "
                   "Le faire de préférence quand le répéteur est accessible, batterie chargée.")
        else:
            msg = (f"Installer le bootloader OTAFIX {self.otafix['version']} ({ob}) sur {who} branché en USB, "
                   f"puis le firmware {fwa['nom']} ?\n\n"
                   f"1. Mets le {self.mot} en mode bootloader (double appui rapide sur reset) : un lecteur apparaît.\n"
                   "2. TiltoCore lit INFO_UF2.TXT ; si OTAFIX est déjà à jour, il installe seulement le firmware.\n"
                   f"3. Sinon il copie le fichier de mise à jour du bootloader ; le {self.mot} le recopie puis revient "
                   "en mode bootloader (lecteur).\n"
                   "4. TiltoCore copie ensuite le firmware.\n\n"
                   f"Ne débranche pas le {self.mot} pendant l'opération. Les réglages du {self.mot} sont gardés.")
        if not messagebox.askyesno("TiltoCore — bootloader", msg, parent=self.win, icon="warning"):
            return
        self.board_flash = self.board.get()
        self.busy, self.cancel = True, False
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        self.btn_dfu_out.configure(state="disabled")
        self.btn_cancel.configure(state="normal" if remote else "disabled")
        threading.Thread(target=self.run_bl, args=(remote, bla, fwa), daemon=True).start()

    def fetch(self, a):
        return fw_fetch(a, self.say)

    def precharger(self, board):
        """« Installer » sans module branché : les fichiers sont téléchargés d'avance, rien n'est flashé."""
        self.busy = True
        self.btn_flash.configure(state="disabled")
        self.write("\nPas de module trouvé en USB : rien n'est installé, mais je prépare les fichiers pour plus tard.\n",
                   "warn")
        files = fichiers_de_carte(self.boards, board, self.otafix)

        def work():
            try:
                fw_precharger(files, True, self.say)
            finally:
                def done():
                    self.busy = False
                    self.update_choice()
                self.ui(done)
        threading.Thread(target=work, daemon=True).start()

    def garder_carte(self):
        """Garde en stock tous les fichiers de la carte choisie, pour la reflasher sans Internet."""
        stock_completer(fichiers_de_carte(self.boards, self.board_flash, None if a_zeph(self.boards.get(self.board_flash))
                                          else self.otafix), self.say)

    def run_bl(self, remote, bla, fwa):
        ok = False
        self.bl_done = False
        try:
            bl, fw = self.fetch(bla), self.fetch(fwa)
            self.garder_carte()
            ok = self.run_bl_dfu(bl, fw, fwa) if remote else self.run_bl_usb(bl, fw, bla, fwa)
        except DfuCancelled:
            self.say("Annulé.\n", "err")
        except Exception as e:
            log.exception("Bootloader OTAFIX")
            self.say(f"\nÉchec : {e}\n", "err")
        finally:
            def done():
                self.busy = False
                self.btn_cancel.configure(state="disabled")
                self.btn_dfu_out.configure(state="normal")
                self.update_choice()
                if remote and not self.rep and getattr(self.app.worker, "target", None):
                    self.write(f"Reconnexion Bluetooth au {self.mot} dans 20 s…\n")
                    tg = self.app.worker.target
                    self.app.root.after(20000, lambda: self.app.worker.submit(self.app.worker.start_auto(tg)))
                if ok:
                    self.write(("\nBootloader OTAFIX et firmware installés" if self.bl_done else
                                "\nFirmware installé (bootloader OTAFIX déjà présent)") + f". Le {self.mot} redémarre.\n",
                               "ok")
                    if self.rep and remote:
                        self.verify_later(fwa)
            self.ui(done)

    def wait_drive(self, present, timeout):
        t_end = time.time() + timeout
        while time.time() < t_end:
            if self.cancel:
                raise DfuCancelled()
            d = find_uf2_drive()
            if bool(d) == present:
                return d or True
            time.sleep(1)
        return None

    def read_info(self, drive):
        try:
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                return bootloader_info(fh.read())
        except OSError:
            return bootloader_info("")

    def copy_uf2(self, drive, name, data):
        try:
            with open(os.path.join(drive, name), "wb") as fh:
                fh.write(data)
        except OSError as e:
            if os.path.exists(drive):
                raise
            log.info("Copie UF2 %s : %s (le module a redémarré)", name, e)

    def run_bl_usb(self, bl, fw, bla, fwa):
        self.say(f"Mets le {self.mot} en mode bootloader (double appui rapide sur reset).\n"
                 f"Attente du lecteur USB du {self.mot} (2 minutes max)…\n")
        drive = self.wait_drive(True, 120)
        if not drive:
            raise RuntimeError(f"lecteur du {self.mot} introuvable (mode bootloader non détecté)")
        info = self.read_info(drive)
        self.bl_found = info
        self.say(f"Lecteur {drive} — bootloader actuel : {info['texte'] or '?'}\n")
        last = self.otafix["version"]
        if info["otafix"] and fw_version(info["otafix"]) >= fw_version(last):
            self.say(f"OTAFIX {info['otafix']} déjà installé : seulement le firmware.\n", "ok")
        else:
            self.say(f"Copie de la mise à jour du bootloader ({bla['nom']})…\n")
            self.copy_uf2(drive, bla["nom"], bl)
            self.say(f"Le {self.mot} installe son nouveau bootloader (ne pas débrancher)…\n")
            self.wait_drive(False, 30)
            drive = self.wait_drive(True, 90)
            if not drive:
                raise RuntimeError(f"le {self.mot} n'est pas revenu en mode bootloader : refais un double appui sur "
                                   "reset, puis installe le firmware avec « Installer ce firmware »")
            info = self.read_info(drive)
            self.bl_found = info
            self.say(f"Bootloader maintenant : {info['texte'] or '?'}\n",
                     "ok" if info["otafix"] else "err")
            self.bl_done = bool(info["otafix"])
            if not info["otafix"]:
                raise RuntimeError("le bootloader n'a pas été mis à jour (INFO_UF2.TXT ne mentionne pas OTAFIX)")
        self.say(f"Copie du firmware ({fwa['nom']})…\n")
        self.copy_uf2(drive, fwa["nom"], fw)
        return True

    def run_bl_dfu(self, bl, fw, fwa):
        w = self.app.worker
        dat, img, sd, bls = dfu_package_sdbl(bl)
        fdat, fimg = dfu_package(fw)
        stop = lambda: self.cancel
        res = self.enter_dfu()
        try:
            found = w.submit(dfu_find(120 if not res.startswith("Erreur") else 30, self.say, stop)).result(200)
        except DfuCancelled:
            self.dfu_out(w)
            raise
        if not found:
            raise RuntimeError(f"aucun {self.mot} en mode DFU Bluetooth trouvé (PC hors de portée, ou « start ota » "
                               "refusé)")
        dev, name = found[0], found[1]
        self.say(f"Trouvé : {name or '?'} ({dev.address}).\n", "ok")
        if OTAFIX_NAME_RX.search(name or "") and not self.force_bl:
            self.bl_found = {"texte": f"nom DFU « {name} »", "otafix": "", "probable": True}
            self.say(f"Le nom « {name} » est celui du bootloader OTAFIX : il est déjà installé (sa version exacte "
                     "ne se lit qu'en USB, avec « Lire le bootloader »). Installation du firmware seulement.\n", "ok")
        else:
            self.say(f"Nom « {name} » : bootloader d'origine. Envoi SoftDevice + bootloader OTAFIX "
                     f"({len(img) // 1024} Ko)…\n")
            try:
                w.submit(dfu_legacy(dev, dat, img, self.say, cancel=stop, kind=0x03,
                                    sizes=(sd, bls, 0))).result(1800)
            except DfuCancelled:
                time.sleep(2)
                self.dfu_out(w, dev)
                raise
            self.bl_done = True
            self.say("Bootloader envoyé : le répéteur l'installe et redémarre en mode DFU (ne pas couper le "
                     "courant)…\n", "ok")
            time.sleep(15)
            found = w.submit(dfu_find(120, self.say, stop)).result(200)
            if not found:
                raise RuntimeError("le répéteur n'est pas revenu en mode DFU après le bootloader : relance "
                                   "« Installer ce firmware » (méthode à distance), ou reprends-le en USB")
            dev = found[0]
            self.bl_found = {"texte": f"nom DFU « {found[1]} »", "otafix": "", "probable": True}
            self.say(f"Revenu en mode DFU : {found[1] or '?'}\n", "ok")
        self.say(f"Envoi du firmware ({len(fimg) // 1024} Ko)…\n")
        last = None
        for essai in (1, 2):
            try:
                return w.submit(dfu_legacy(dev, fdat, fimg, self.say, cancel=stop)).result(1800)
            except DfuCancelled:
                raise
            except Exception as e:
                last = e
                if essai == 1:
                    self.say(f"Problème : {e} — nouvel essai…\n", "warn")
                    time.sleep(3)
                    again = w.submit(dfu_find(45, self.say, stop)).result(90)
                    if again:
                        dev = again[0]
        raise RuntimeError(f"firmware : {last}. Le répéteur est en mode DFU sans programme : relance "
                           "« Installer ce firmware » (méthode à distance)")

    def ask_cancel(self):
        if self.busy and messagebox.askyesno("TiltoCore", "Annuler la mise à jour ? TiltoCore fera sortir le "
                                             "répéteur du mode DFU.\n\nSi l'envoi du firmware a déjà commencé, "
                                             "l'ancien programme peut être en partie effacé : le répéteur restera "
                                             "alors en mode DFU jusqu'à une nouvelle installation.", parent=self.win):
            self.cancel = True
            self.btn_cancel.configure(state="disabled")

    def leave_dfu(self):
        if self.busy:
            return
        self.busy = True
        self.btn_flash.configure(state="disabled")
        self.btn_bl.configure(state="disabled")
        self.btn_dfu_out.configure(state="disabled")
        self.write(f"\nRecherche d'un {self.mot} en mode DFU Bluetooth (30 s)…\n")

        def run():
            try:
                self.dfu_out(self.app.worker)
            finally:
                def done():
                    self.busy = False
                    self.btn_dfu_out.configure(state="normal")
                    self.update_choice()
                self.ui(done)
        threading.Thread(target=run, daemon=True).start()

    def run_ota(self, data, a):
        """ESP32 à distance : start ota, attente du WiFi MeshCore-OTA, envoi à /update (AsyncElegantOTA)."""
        import hashlib
        import http.client
        w, r = self.app.worker, self.rep
        self.say("Envoi de « start ota » au répéteur…\n")
        res = w.submit(w.admin_cmd(r["key"], "start ota", r["name"], r["typ"])).result(90)
        self.say(f"Réponse : {res}\n")
        if res.startswith("Erreur") or not re.search(r"started|ok|192\.168", res, re.I):
            raise RuntimeError("le répéteur n'a pas démarré l'OTA (connecte-toi en admin, et vérifie que c'est "
                               "bien un ESP32)")
        m = re.search(r"https?://([\d.]+)", res)
        host = m.group(1) if m else self.OTA_HOST
        self.say("\n>>> Connecte maintenant le WiFi du PC au réseau « MeshCore-OTA » (sans mot de passe).\n"
                 f"Attente de http://{host}/update (5 minutes max)…\n")
        t_end = time.time() + 300
        while True:
            try:
                c = http.client.HTTPConnection(host, 80, timeout=3)
                c.request("GET", "/update")
                rr = c.getresponse()
                rr.read()
                c.close()
                if rr.status < 500:
                    break
            except Exception:
                pass
            if time.time() > t_end:
                raise RuntimeError(f"le répéteur n'est pas joignable ({host}) : PC pas connecté à MeshCore-OTA ? "
                                   f"Le fichier est dans {temp_ecrit(a['nom'], data)} jusqu'à la fermeture de TiltoCore "
                                   f"(envoi possible à la main sur http://{host}/update)")
            time.sleep(2)
        self.say("Répéteur joignable. Envoi du firmware…\n", "ok")
        md5 = hashlib.md5(data).hexdigest()
        bnd = "----TiltoCore" + md5[:16]
        head = (f"--{bnd}\r\nContent-Disposition: form-data; name=\"MD5\"\r\n\r\n{md5}\r\n"
                f"--{bnd}\r\nContent-Disposition: form-data; name=\"firmware\"; filename=\"firmware\"\r\n"
                "Content-Type: application/octet-stream\r\n\r\n").encode()
        tail = f"\r\n--{bnd}--\r\n".encode()
        c = http.client.HTTPConnection(host, 80, timeout=120)
        c.putrequest("POST", "/update")
        c.putheader("Content-Type", f"multipart/form-data; boundary={bnd}")
        c.putheader("Content-Length", str(len(head) + len(data) + len(tail)))
        c.endheaders()
        c.send(head)
        step, last = 8192, -1
        for i in range(0, len(data), step):
            c.send(data[i:i + step])
            pct = int((i + step) * 100 / len(data))
            if pct // 5 != last:
                last = pct // 5
                self.say(f"\rEnvoi : {min(pct, 100)} %\n")
        c.send(tail)
        rr = c.getresponse()
        body = rr.read().decode("utf-8", "replace")[:200]
        c.close()
        log.info("OTA %s : HTTP %s %s", r["name"], rr.status, body)
        if rr.status != 200:
            raise RuntimeError(f"le répéteur a refusé le firmware (HTTP {rr.status} : {body}). "
                               f"Envoi possible à la main sur http://{host}/update avec "
                               f"{temp_ecrit(a['nom'], data)} (effacé à la fermeture de TiltoCore)")
        self.say(f"Réponse du répéteur : {body or 'OK'}\n", "ok")
        return True

    def close(self):
        if self.busy and not messagebox.askyesno("TiltoCore", "Un flash est en cours. Fermer quand même la "
                                                              "fenêtre ? (le flash continue)", parent=self.win):
            return
        for k, v in list(FirmwareWindow.wins.items()):
            if v is self:
                FirmwareWindow.wins.pop(k, None)
        self.win.destroy()
