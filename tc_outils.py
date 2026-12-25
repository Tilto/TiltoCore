"""TiltoCore — fenêtre « Outils » : outils ponctuels (firmware du module…).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.11.3 — à garder avec tiltocore.pyw de la même version.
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
            ttk.Label(lf, text=info, foreground="#555", wraplength=380, justify="left").grid(
                row=row, column=1, sticky="w", padx=(10, 0))
        ttk.Button(f, text="Fermer", command=w.destroy).pack(side="right")
        w.bind("<Escape>", lambda e: w.destroy())

    def launch(self, fn):
        """Ferme la fenêtre Outils, puis ouvre l'outil choisi (dans cet ordre : l'outil reste devant)."""
        self.win.destroy()
        self.app.root.update_idletasks()
        fn(self.app)
