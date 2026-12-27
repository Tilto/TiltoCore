"""TiltoCore — assistant « Préparer un module » : un module neuf ou à recycler branché en USB est détecté
(carte, firmware présent, bootloader), on choisit le rôle, le firmware MeshCore, le bootloader OTAFIX,
le modèle de configuration et le nom ; l'assistant guide les manipulations (double appui sur RESET,
BOOT + RESET), flashe, puis configure le module : il est prêt à l'emploi.

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) et des autres modules (tc_firmware, tc_repeteur…) y sont
reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.12.4 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


# ---------------------------------------------------------------- identification USB
# VID USB -> (famille de puce, description)
USB_VIDS = {
    0x239A: ("nrf52", "Adafruit / bootloader nRF52 (RAK, T-Echo, ProMicro…)"),
    0x2886: ("nrf52", "Seeed Studio (XIAO nRF52, T1000-E, Wio Tracker, SenseCAP Solar…)"),
    0x1915: ("nrf52", "Nordic nRF52"),
    0x303A: ("esp32", "Espressif ESP32-S3 / C3 (USB natif)"),
    0x10C4: ("esp32", "pont USB-série CP210x (souvent ESP32 : Heltec, LilyGO…)"),
    0x1A86: ("esp32", "pont USB-série CH340 / CH9102 (souvent ESP32)"),
    0x0403: ("esp32", "pont USB-série FTDI"),
    0x2E8A: ("rp2040", "Raspberry Pi RP2040"),
}

PREP_ROLES = [  # (clé, libellé, rôle fw_latest, motif des fichiers, configuration par l'USB)
    ("repeater", "Répéteur", "repeater", "repeater", "cli"),
    ("room_server", "Room server", "room_server", "room_server", "cli"),
    ("companion_ble", "Compagnon Bluetooth", "companion", "companion_radio_ble", "ble"),
    ("companion_usb", "Compagnon USB", "companion", "companion_radio_usb", "usb"),
]


def bl_parse(text):
    """INFO_UF2.TXT ou version de bootloader -> {"type": gdfu|otafix|origine|"", "ver", "texte", "modele"}."""
    bi = bootloader_info(text or "")
    t = text or ""
    m = re.search(r"gdfu-([0-9][\w.\-]*)", t, re.I)
    if m:
        typ, ver = "gdfu", m.group(1)
    elif bi["otafix"]:
        typ, ver = "otafix", bi["otafix"]
    elif t.strip():
        mv = re.search(r"(\d+\.\d+\.\d+)", t)
        typ, ver = "origine", mv.group(1) if mv else ""
    else:
        typ, ver = "", ""
    return {"type": typ, "ver": ver, "texte": bi["texte"], "modele": bi["modele"]}


def bl_label(typ, ver):
    return {"gdfu": f"GDFU {ver}", "otafix": f"OTAFIX {ver}",
            "origine": f"d'origine (Adafruit {ver})".replace(" )", ")")}.get(typ, "inconnu")


# noms de modèles (USB, INFO_UF2.TXT, « board ») -> morceau du nom de carte MeshCore
BOARD_ALIASES = [(r"solar", "sensecap_solar"), (r"t1000", "t1000"), (r"wio.?tracker", "wiotracker"),
                 (r"xiao.*nrf52|nrf52.*xiao", "xiao_nrf52"), (r"rak.?4631|wiscore", "rak_4631"),
                 (r"rak.?3401", "rak_3401"), (r"t.?echo", "t_echo"), (r"t114", "t114"),
                 (r"heltec.*v3|wifi.?lora.?32.?v3", "heltec_v3"), (r"heltec.*v4", "heltec_v4"),
                 (r"xiao.*s3|s3.*xiao", "xiao_s3"), (r"station.?g2", "station_g2"), (r"promicro", "promicro")]


def board_by_alias(text, boards):
    t = (text or "").lower()
    for rx, part in BOARD_ALIASES:
        if re.search(rx, t):
            hits = sorted((b for b in boards if part in fw_norm(b)), key=len)
            if hits:
                return hits[0]
    return None


def gdfu_latest():
    """Dernière version publiée du bootloader GDFU (préversions comprises), ou ""."""
    req = urllib.request.Request("https://api.github.com/repos/jbrazio/gdfu-bootloader/releases?per_page=5",
                                 headers={"User-Agent": "TiltoCore", "Accept": "application/vnd.github+json"})
    with urllib.request.urlopen(req, timeout=20) as r:
        rels = json.loads(r.read().decode("utf-8"))
    rel = next((x for x in rels if not x.get("draft")), None)
    return str(rel.get("tag_name", "")).lstrip("v") if rel else ""


GENERIC_USB = re.compile(r"^microsoft$|p[ée]riph[ée]rique s[ée]rie usb|usb serial device|"
                         r"^\(?standard|serial port|^com\d+$", re.I)


ZEPH_USB = {4: "ZephCore Repeater", 5: "ZephCore Observer", 6: "ZephCore Companion", 7: "ZephCore Sensor"}


def usb_ports():
    """Ports série USB : [{"port", "vid", "pid", "famille", "desc", "texte"}]."""
    out = []
    try:
        from serial.tools import list_ports
        for p in list_ports.comports():
            if p.vid is None:
                continue
            fam, fdesc = USB_VIDS.get(p.vid, ("?", "appareil USB-série"))
            if p.vid == 0x2FE3 and p.pid in ZEPH_USB:      # Windows ne donne pas le nom : on le déduit du numéro
                fdesc = ZEPH_USB[p.pid]
            # Windows donne souvent un nom générique (« Microsoft », « Périphérique série USB (COM8) ») : inutile
            words = " ".join(x for x in (p.manufacturer, p.product, p.description)
                             if x and x != "n/a" and not GENERIC_USB.search(x))
            out.append({"port": p.device, "vid": p.vid, "pid": p.pid, "famille": fam, "desc": fdesc,
                        "texte": words})
    except Exception as e:
        log.info("Ports USB : %s", e)
    return out


def _ser_read(s, dur, stop=False):
    """Lit pendant `dur` s ; avec stop, s'arrête dès qu'une ligne de réponse « -> … » est complète."""
    end = time.time() + dur
    buf = b""
    while time.time() < end:
        n = s.in_waiting
        if n:
            buf += s.read(n)
            end = max(end, time.time() + 0.3)
            if stop:
                i = buf.rfind(b"->")
                if i >= 0 and b"\n" in buf[i:]:
                    time.sleep(0.05)
                    if s.in_waiting:
                        buf += s.read(s.in_waiting)
                    break
        else:
            time.sleep(0.05)
    return buf


def cli_reply(raw):
    """Texte utile d'une réponse de la console MeshCore (« -> … »)."""
    t = raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw)
    out = [ln.split("->", 1)[1].strip() for ln in t.splitlines() if "->" in ln]
    return "\n".join(x for x in out if x)


def cli_send(s, cmd, wait=1.2, stop=True):
    s.reset_input_buffer()
    s.write((cmd + "\r\n").encode("utf-8"))
    s.flush()
    return _ser_read(s, wait, stop and bool(cmd))


class SerialCli:
    """Port série de la console ; la fermeture ne plante pas si le module a déjà redémarré (port disparu)."""

    def __init__(self, port):
        import serial
        self.s = serial.Serial(port, 115200, timeout=0.2)

    def __enter__(self):
        return self.s

    def __exit__(self, *exc):
        try:
            self.s.close()
        except Exception:
            pass
        return False


def cli_reboot(s):
    """« reboot » : le module redémarre aussitôt et son port USB disparaît ; il n'y a pas de réponse à lire."""
    try:
        s.reset_input_buffer()
        s.write(b"reboot\r\n")
        s.flush()
        time.sleep(0.3)
    except Exception as e:
        log.info("reboot : %s (port déjà fermé par le redémarrage)", e)


def probe_cli(port):
    """Console MeshCore (répéteur / room server) sur ce port ? {"ver", "nom", "carte", "role"} ou None.
    Renvoie {"meshtastic": True} si on y voit des trames Meshtastic."""
    import serial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    s.dtr = s.rts = False             # ESP32 (USB natif / pont série) : ouvrir le port sans le redémarrer
    if any(x["port"] == port and x["vid"] == 0x2FE3 for x in usb_ports()):
        s.dtr = True                  # ZephCore (USB de Zephyr) : il attend ce signal du PC
    s.open()
    with s:
        time.sleep(0.3)
        first = _ser_read(s, 0.6)
        log.info("Console %s : reçu à l'ouverture : %r", port, first[-200:])
        if b"\x94\xc3" in first:
            return {"meshtastic": True}
        pre = cli_send(s, "")                          # ligne vide : vide la ligne en cours du module
        raw = cli_send(s, "ver", 1.5)
        if b"\x94\xc3" in pre + raw:
            return {"meshtastic": True}
        if not cli_reply(pre + raw):
            return None                                # aucune réponse de console MeshCore
        lines = [x for x in cli_reply(raw).splitlines()
                 if x and not re.search(r"unknown|err|invalid", x, re.I)]
        info = {"ver": lines[0] if lines else ""}
        log.info("Console %s : réponse à « ver » : %r", port, raw[-200:])
        for k, cmd in (("nom", "get name"), ("carte", "board"), ("role", "get role"), ("radio", "get radio"),
                       ("tx", "get tx"), ("publique", "get public.key"), ("lat", "get lat"), ("lon", "get lon"),
                       ("bootloader", "get bootloader.ver")):
            v = cli_reply(cli_send(s, cmd))
            info[k] = "" if _refus(v) else v.lstrip("> ").strip()
        reg = {}
        for k in CONFIG_KEYS:
            v = _get_value(s, k)
            if v is not None:
                reg[k] = v
        info["reglages"] = reg
        info["region_default"] = parse_scope_reply(cli_reply(cli_send(s, "region default")), "scope is")
        info["region_home"] = parse_scope_reply(cli_reply(cli_send(s, "region home")), "home is")
        return info


_PROBE_SCRIPT = r"""
import asyncio, json, sys
from meshcore import MeshCore, EventType
async def main(port):
    mc = await asyncio.wait_for(MeshCore.create_serial(port, 115200, auto_reconnect=False), timeout=8)
    if mc is None:
        return {}
    try:
        si = dict(mc.self_info or {})
        dq = {}
        try:
            r = await asyncio.wait_for(mc.commands.send_device_query(), timeout=5)
            if r is not None and r.type != EventType.ERROR:
                dq = dict(r.payload or {})
        except Exception:
            pass
        return {"si": {k: v for k, v in si.items() if isinstance(v, (str, int, float))},
                "dq": {k: v for k, v in dq.items() if isinstance(v, (str, int, float))}}
    finally:
        try:
            await mc.disconnect()
        except Exception:
            pass
try:
    print("RESULT " + json.dumps(asyncio.run(main(sys.argv[1]))))
except Exception as e:
    print("RESULT {}")
"""


def probe_companion(port):
    """Compagnon MeshCore USB sur ce port ? Sondé dans un processus à part : le port est toujours libéré,
    même si la connexion échoue."""
    import subprocess
    try:
        r = subprocess.run([venv_python(), "-c", _PROBE_SCRIPT, port], capture_output=True, text=True, timeout=25,
                           cwd=APP_DIR, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        line = next((ln for ln in (r.stdout or "").splitlines() if ln.startswith("RESULT ")), "RESULT {}")
        res = json.loads(line[7:])
        if not res:
            log.info("Sonde compagnon USB %s : pas de réponse (%s)", port, ((r.stderr or "") + (r.stdout or ""))[-300:])
    except Exception as e:
        log.info("Sonde compagnon USB %s : %s", port, e)
        return None
    si, dq = res.get("si") or {}, res.get("dq") or {}
    if not si and not dq:
        return None
    radio = ""
    if si.get("radio_freq"):
        radio = f"{float(si['radio_freq']):g},{float(si.get('radio_bw', 0)):g},{si.get('radio_sf', '')},{si.get('radio_cr', '')}"
    return {"nom": si.get("name", ""), "ver": dq.get("ver", ""), "carte": dq.get("model", ""),
            "publique": si.get("public_key", ""), "radio": radio, "tx": si.get("tx_power", ""),
            "tx_max": si.get("max_tx_power")}


# réglages relus avant un effacement puis remis (la clé privée va à part, dans cles_privees.json)
BACKUP_KEYS = ("name", "radio", "tx", "lat", "lon", "guest.password", "owner.info", "advert.interval",
               "flood.advert.interval", "flood.max", "flood.max.unscoped", "path.hash.mode", "repeat",
               "txdelay", "direct.txdelay", "rxdelay", "af", "loop.detect")
BACKUP_DIR = os.path.join(APP_DIR, "modules_sauvegardes")
# réglages lus à l'analyse (comparés au modèle de configuration)
CONFIG_KEYS = tuple(dict.fromkeys(BACKUP_KEYS + ("dutycycle", "flood.max.advert")))

# ---------------------------------------------------------------- modèles de configuration (répéteurs)
CONFIG_FILE = os.path.join(APP_DIR, "modeles_config.json")             # commun : remplacé par celui de GitHub
CONFIG_PERSO_FILE = os.path.join(APP_DIR, "modeles_config_perso.json")  # à soi : jamais remplacé
_CONF_REP = ["set advert.interval 240", "set flood.advert.interval 10", "set flood.max 64", "set flood.max.advert 8",
             "set guest.password hello", "set loop.detect moderate", "set path.hash.mode 1"]
CONFIG_INTEGRE = {          # par type, le premier est celui proposé si la bande du module n'est pas connue
    "Wallonie 868 répéteur": {
        "type": "repeteur",
        "region": "Belgique Tchiniss.net",
        "commandes": ["set radio 869.618,62.5,8,8", "set tx 22", "set dutycycle 10"] + _CONF_REP},
    "Wallonie 868 compagnon": {
        "type": "compagnon",
        "commandes": ["radio 869.618 62.5 8 8", "tx 22", "region be", "hash 2"]},
    "Wallonie 433 répéteur": {
        "type": "repeteur",
        "region": "Belgique Tchiniss.net",
        "commandes": ["set radio 433.65,62.5,8,8", "set tx 10", "set dutycycle 10"] + _CONF_REP},
    "Wallonie 433 compagnon": {
        "type": "compagnon",
        "commandes": ["radio 433.65 62.5 8 8", "tx 10", "region be", "hash 2"]}}
CONF_TYPES = {"repeteur": "répéteur / room server", "compagnon": "compagnon"}


def conf_type(m):
    """Type d'un modèle de configuration : « repeteur » (console du répéteur / room server) ou « compagnon »
    (commandes de la console TiltoCore : radio, tx, coords…). Anciens fichiers : d'après « roles »."""
    t = str((m or {}).get("type") or "").lower()
    if t in CONF_TYPES:
        return t
    roles = (m or {}).get("roles") or []
    return "compagnon" if any(str(r).startswith("companion") for r in roles) else "repeteur"


def bande_freq(mhz):
    """Bande d'une fréquence en MHz : 433, 868 ou None (inconnue, ou autre bande)."""
    try:
        f = float(str(mhz).replace(",", "."))
    except (TypeError, ValueError):
        return None
    return 433 if 430 <= f <= 440 else 868 if 862 <= f <= 870 else None


def cmds_radio(cmds):
    """[MHz, kHz, SF, CR] (textes) de la commande « set radio … » ou « radio … » d'une liste, sinon None."""
    for c in cmds or []:
        m = re.match(r"(?:set\s+)?radio\s+([\d.]+)\s*[,\s]\s*([\d.]+)\s*[,\s]\s*(\d+)\s*[,\s]\s*(\d+)\s*$", str(c))
        if m:
            return list(m.groups())
    return None


def conf_bande(m):
    """Bande (433 / 868 / None) d'un modèle de configuration."""
    rd = cmds_radio((m or {}).get("commandes"))
    return bande_freq(rd[0]) if rd else None


def conf_pour_bande(mods, ctype, bande, cur=None):
    """Nom du modèle de configuration à proposer : `cur` s'il convient (bon type, bonne bande), sinon le premier
    modèle de cette bande ; bande inconnue : `cur`, sinon le premier du type. None s'il n'y en a aucun."""
    names = [n for n, m in mods.items() if conf_type(m) == ctype]
    if cur in names and (bande is None or conf_bande(mods[cur]) in (bande, None)):
        return cur
    if bande is not None:
        hit = next((n for n in names if conf_bande(mods[n]) == bande), None)
        if hit:
            return hit
    return cur if cur in names else (names[0] if names else None)


def role_conf_type(role_def):
    return "repeteur" if role_def[4] == "cli" else "compagnon"
OWNER_DEFAULT = "tchiniss.net"


def _lire_config(path):
    with open(path, encoding="utf-8") as fh:
        data = json.load(fh)
    mods = data.get("modeles") if isinstance(data, dict) else None
    return {n: m for n, m in (mods or {}).items() if isinstance(m, dict) and isinstance(m.get("commandes"), list)}


def modeles_config():
    """Modèles de configuration : communs (modeles_config.json, repris de GitHub s'il manque, sinon ceux du
    programme) puis les miens (modeles_config_perso.json, suffixe « (perso) »)."""
    if not os.path.exists(CONFIG_FILE):
        try:
            fetch_data_file("modeles_config.json")
        except Exception:
            pass
    out = {}
    try:
        out.update(_lire_config(CONFIG_FILE))
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_config.json")
    if not out:
        out = dict(CONFIG_INTEGRE)
    try:
        out.update({f"{n} (perso)": m for n, m in _lire_config(CONFIG_PERSO_FILE).items()})
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_config_perso.json")
    return out


def sync_config_communs(timeout=15):
    """Remplace modeles_config.json par la version du dépôt GitHub (les modèles perso ne sont pas touchés)."""
    try:
        req = urllib.request.Request(f"https://raw.githubusercontent.com/{app_repo()}/main/modeles_config.json",
                                     headers={"User-Agent": "TiltoCore"})
        with urllib.request.urlopen(req, timeout=timeout) as r:
            raw = r.read()
        data = json.loads(raw.decode("utf-8"))
        if not isinstance(data, dict) or not isinstance(data.get("modeles"), dict) or not data["modeles"]:
            raise ValueError("pas de modèles dans le fichier")
    except Exception as e:
        log.info("Modèles de configuration communs (GitHub) : %s", e)
        return None
    try:
        with open(CONFIG_FILE, "rb") as fh:
            same = fh.read() == raw
    except OSError:
        same = False
    if not same:
        tmp = CONFIG_FILE + ".tmp"
        with open(tmp, "wb") as fh:
            fh.write(raw)
        os.replace(tmp, CONFIG_FILE)
        log.info("modeles_config.json mis à jour depuis GitHub")
    return len(data["modeles"])


def save_config_perso(mods):
    tmp = CONFIG_PERSO_FILE + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump({"_info": "Mes modèles de configuration (TiltoCore ne remplace jamais ce fichier). Même format "
                            "que modeles_config.json.", "modeles": mods}, fh, ensure_ascii=False, indent=1)
    os.replace(tmp, CONFIG_PERSO_FILE)


def _perso_config_raw():
    try:
        return _lire_config(CONFIG_PERSO_FILE)
    except FileNotFoundError:
        return {}
    except Exception:
        log.exception("Lecture de modeles_config_perso.json")
        return {}


def config_model_dialog(app, parent, select, ctype, region_labels, on_use, wkey=("modele_config", "preparation"),
                        apply_label="Utiliser cette configuration", canaux=None):
    """Boîte « Modèle de configuration » (même principe que « Modèle de région ») : choisir, modifier les
    commandes et le modèle de région associé, enregistrer comme modèle perso, supprimer ;
    le bouton `apply_label` appelle on_use(libellé, commandes, libellé du modèle de région ou « Aucun »).
    canaux : modèle « Canaux et contacts » proposé (None = pas de choix) ; le choisi est alors le 4e argument.
    Utilisée par « Préparer un module », l'administration d'un répéteur et « Mon compagnon »."""
    if reuse_window(app, wkey):
        return
    d = tk.Toplevel(parent)
    register_window(app, wkey, d)
    d.title(f"Modèle de configuration — {CONF_TYPES.get(ctype, ctype)}")
    d.transient(parent)
    f = ttk.Frame(d, padding=10)
    f.pack(fill="both", expand=True)
    ttk.Label(f, wraplength=480, justify="left", text=(
        ("Type répéteur / room server : commandes de la console du répéteur (set tx 22, set radio …), une par "
         "ligne, envoyées dans l'ordre avant le modèle de région." if ctype == "repeteur" else
         "Type compagnon : commandes de la console TiltoCore (radio 869.618 62.5 8 8, tx 22, coords …), une par "
         "ligne.") + " Les modèles communs viennent de GitHub (modeles_config.json) ; tes modifications "
        "s'enregistrent comme modèle perso (du même type).")).pack(anchor="w")
    top = ttk.Frame(f)
    top.pack(fill="x", pady=(6, 0))
    ttk.Label(top, text="Modèle :").pack(side="left")
    var = tk.StringVar()
    cb = ttk.Combobox(top, textvariable=var, state="readonly", width=40)
    cb.pack(side="left", padx=4)
    kind = ttk.Label(f, foreground="#888")
    kind.pack(anchor="w")
    t = tk.Text(f, width=56, height=14, font=(MONO_FONT, 10))
    t.pack(fill="both", expand=True, pady=6)
    rf = ttk.Frame(f)
    if ctype == "repeteur":
        rf.pack(fill="x")
    ttk.Label(rf, text="Modèle de région associé :").pack(side="left")
    regvar = tk.StringVar()
    ttk.Combobox(rf, textvariable=regvar, state="readonly", width=34,
                 values=["Aucun"] + list(region_labels)).pack(side="left", padx=4)
    canvar = tk.StringVar(value="Aucun")
    if canaux is not None:
        kf = ttk.Frame(f)
        kf.pack(fill="x")
        ttk.Label(kf, text="Canaux et contacts :").pack(side="left")
        ccb = ttk.Combobox(kf, textvariable=canvar, state="readonly", width=30)
        ccb.pack(side="left", padx=4)

        def canaux_liste(sel):
            names = ["Aucun"] + list(modeles_canaux())
            ccb.configure(values=names)
            canvar.set(sel if sel in names else "Aucun")
        ttk.Button(kf, text="Voir / modifier…", command=lambda: canaux_model_dialog(
            app, d, canvar.get(), canaux_liste)).pack(side="left", padx=4)
        canaux_liste(canaux)
    st = {"mods": {}, "cur": None}

    def load_list(sel=None):
        mods = modeles_config()
        st["mods"] = mods
        names = [n for n, m in mods.items() if conf_type(m) == ctype]
        first = names[0] if names else "Aucun"
        names = ["Aucun"] + names
        cb.configure(values=names)
        lab = sel if sel in names else (select if select in names else first)
        if lab:
            var.set(lab)
            show(lab)

    def show(lab):
        m = st["mods"].get(lab) or {}
        st["cur"] = lab
        t.delete("1.0", "end")
        t.insert("1.0", "\n".join(str(c) for c in m.get("commandes") or []))
        reg = m.get("region") or ""
        regvar.set(next((x for x in region_labels if x in (reg, reg + " (perso)")), "Aucun"))
        st["shown"] = (text_cmds(), regvar.get())
        perso = lab.endswith(" (perso)")
        kind.configure(text="Aucune commande de configuration envoyée." if lab == "Aucun" else
                       "Modèle perso (modeles_config_perso.json) : jamais remplacé." if perso else
                       "Modèle commun (GitHub) : une nouvelle version publiée le remplace.")
        btn_del.configure(state="normal" if perso else "disabled")

    def text_cmds():
        return [x.strip() for x in t.get("1.0", "end").splitlines() if x.strip()]

    def region_name():
        r = regvar.get()
        return "" if r == "Aucun" else (r[:-8] if r.endswith(" (perso)") else r)

    def save_perso(name=None):
        lab = st["cur"]
        base = lab[:-8] if lab and lab.endswith(" (perso)") else (lab or "Ma configuration")
        if name is None:
            name = simpledialog.askstring("TiltoCore — modèle perso", "Nom du modèle perso :",
                                          initialvalue=base if lab and lab.endswith(" (perso)") else f"{base} — moi",
                                          parent=d)
            name = (name or "").strip()
            if not name:
                return None
        per = _perso_config_raw()
        src = st["mods"].get(lab) or {}
        per[name] = {"type": ctype, "commandes": text_cmds()}
        if ctype == "repeteur" and region_name():
            per[name]["region"] = region_name()
        save_config_perso(per)
        load_list(sel=f"{name} (perso)")
        return f"{name} (perso)"

    def delete():
        lab = st["cur"]
        if not lab or not lab.endswith(" (perso)") or \
                not messagebox.askyesno("TiltoCore", f"Supprimer le modèle perso « {lab[:-8]} » ?", parent=d):
            return
        per = _perso_config_raw()
        per.pop(lab[:-8], None)
        save_config_perso(per)
        load_list()

    def use():
        cmds = text_cmds()
        lab = st["cur"]
        if not lab:
            return
        orig = st["mods"].get(lab) or {}
        changed = cmds != [str(c) for c in orig.get("commandes") or []] or region_name() != (orig.get("region") or "")
        if changed and lab != "Aucun":
            if lab.endswith(" (perso)"):
                lab = save_perso(name=lab[:-8]) or lab
            elif messagebox.askyesno("TiltoCore", f"Tu as modifié le modèle commun « {lab} ».\n\n"
                                     "L'enregistrer comme modèle perso (pour le retrouver tel quel) ?", parent=d):
                lab = save_perso()
                if lab is None:
                    return
        reg, can = regvar.get(), canvar.get()
        d.destroy()
        if canaux is None:
            on_use(lab, cmds, reg)
        else:
            on_use(lab, cmds, reg, can)

    bf = ttk.Frame(f)
    bf.pack(fill="x", pady=(8, 0))
    ttk.Button(bf, text="Enregistrer comme modèle perso…", command=save_perso).pack(side="left")
    btn_del = ttk.Button(bf, text="Supprimer", command=delete)
    btn_del.pack(side="left", padx=4)
    ttk.Button(bf, text="Annuler", command=d.destroy).pack(side="right")
    ttk.Button(bf, text=apply_label, command=use).pack(side="right", padx=6)
    cb.bind("<<ComboboxSelected>>", lambda e: show(var.get()))
    load_list()
    d.esc_dirty = lambda: (text_cmds(), regvar.get()) != st.get("shown")
    d.grab_set()
    d.focus_force()                            # sinon le clavier (Échap…) reste dans la fenêtre d'avant


def _num(v):
    """Nombre d'une valeur lue ou voulue ; une unité collée est ignorée (« 50.0% », « 22 dBm », « 240 min »)."""
    m = re.fullmatch(r"\s*(-?\d+(?:[.,]\d+)?)\s*(%|[a-zA-Z]{1,4})?\s*", str(v))
    return float(m.group(1).replace(",", ".")) if m else None


def config_ecarts(cmds, det):
    """[(réglage, valeur lue, valeur du modèle)] pour les « set … » et « region default/home » du modèle
    qui ne correspondent pas à ce qui a été lu sur le module (réglage non lu : ignoré)."""
    reg = dict(det.get("reglages") or {})
    if det.get("radio"):
        reg.setdefault("radio", det["radio"])
    if det.get("tx"):
        reg.setdefault("tx", det["tx"])
    out = []
    for c in cmds:
        cc = c.strip()
        mc_ = re.match(r"(radio|tx)\s+(.+)$", cc)           # modèle compagnon (console TiltoCore)
        if mc_:
            cc = f"set {mc_.group(1)} " + (",".join(mc_.group(2).split()) if mc_.group(1) == "radio" else mc_.group(2))
        m = re.match(r"set\s+(\S+)\s+(.+)$", cc)
        if m:
            k, want = m.group(1), m.group(2).strip()
            if k == "owner.info":                  # propre à chaque module : champ « Propriétaire »
                continue
            have = reg.get(k)
            if have is None:
                continue
            if k == "radio":
                a = [_num(x) for x in re.split(r"[,\s]+", have)][:4]
                b = [_num(x) for x in re.split(r"[,\s]+", want)][:4]
                same = len(a) == len(b) == 4 and all(x is not None and y is not None and abs(x - y) < 0.001
                                                    for x, y in zip(a, b))
            elif _num(have) is not None and _num(want) is not None:
                same = abs(_num(have) - _num(want)) < 0.001
            else:
                same = str(have).strip().lower() == want.lower()
            if not same:
                out.append((k, have, want))
            continue
        m = re.match(r"region\s+(default|home)\s+(\S+)$", c.strip())
        if m:
            have = det.get("region_" + m.group(1))
            if have is not None and have.lower() != m.group(2).lower():
                out.append((f"region {m.group(1)}", have or "aucune", m.group(2)))
    return out


def _get_value(s, key):
    v = cli_reply(cli_send(s, f"get {key}", 1.0))
    if not v or _refus(v):                       # seul le début compte : un nom peut contenir « err » (Ferrières)
        return None
    return v.lstrip(">").strip()


def backup_cli(port):
    """Relit par l'USB la clé privée, la clé publique et les réglages d'un répéteur / room server :
    {"prive", "publique", "reglages": {clé: valeur}, "region_default", "region_home", "regions"}."""
    import serial
    with serial.Serial(port, 115200, timeout=0.2) as s:
        time.sleep(0.4)
        _ser_read(s, 0.6)
        cli_send(s, "", 0.4)
        prv = _get_value(s, "prv.key") or ""
        if not re.fullmatch(r"[0-9a-fA-F]{64,128}", prv):
            raise RuntimeError("clé privée illisible par l'USB (firmware trop ancien ?) : sauvegarde impossible")
        pub = (_get_value(s, "public.key") or "").lower()
        reg = {}
        for k in BACKUP_KEYS:
            v = _get_value(s, k)
            if v is not None:
                reg[k] = v
        out = {"prive": prv.lower(), "publique": pub if re.fullmatch(r"[0-9a-f]{64}", pub) else "",
               "reglages": reg}
        d = cli_reply(cli_send(s, "region default", 1.0))
        h = cli_reply(cli_send(s, "region home", 1.0))
        out["region_default"] = parse_scope_reply(d, "scope is")
        out["region_home"] = parse_scope_reply(h, "home is")
        out["regions"] = cli_reply(cli_send(s, "region", 2.0, stop=False))
    return out


def store_backup(bk):
    """Clé privée -> cles_privees.json (brouillée) ; le reste -> modules_sauvegardes/<nom>_<date>.json."""
    nom = bk["reglages"].get("name", "") or "module"
    if bk.get("publique"):
        try:
            priv_key_garder(bk["publique"], bk["prive"], nom)
        except ValueError as e:                  # la clé est aussi dans la sauvegarde ci-dessous
            log.warning("Sauvegarde du module : %s", e)
    os.makedirs(BACKUP_DIR, exist_ok=True)
    safe = re.sub(r"[^A-Za-z0-9._-]+", "_", nom)
    path = os.path.join(BACKUP_DIR, f"{safe}_{datetime.datetime.now():%Y%m%d-%H%M%S}.json")
    with open(path, "w", encoding="utf-8") as fh:
        data = {k: v for k, v in bk.items() if k != "prive"}
        data["prive_brouille"] = brouiller(bk["prive"])     # secours si la clé publique n'a pas pu être lue
        json.dump(data, fh, ensure_ascii=False, indent=1)
    return path


def esptool_cmd(*args):
    import subprocess
    py = venv_python()
    return subprocess.run([py, "-m", "esptool", *args], capture_output=True, text=True, timeout=90,
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))


def ensure_esptool(say):
    import subprocess
    if esptool_cmd("version").returncode == 0:
        return
    say("Installation de l'outil esptool (une seule fois)…\n")
    r = subprocess.run([venv_python(), "-m", "pip", "install", "esptool"], capture_output=True, text=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0:
        raise RuntimeError("installation d'esptool impossible : " + (r.stderr or r.stdout)[-300:])


def touch_1200(port):
    """« 1200 bauds » : un firmware nRF52 (cœur Adafruit) redémarre alors en mode bootloader (lecteur USB)."""
    try:
        import serial
        s = serial.Serial(port, 1200)
        time.sleep(0.2)
        s.close()
        return True
    except Exception as e:
        log.info("Passage 1200 bauds %s : %s", port, e)
        return False


# ---------------------------------------------------------------- fenêtre
class PrepareWindow:
    """Assistant : détecter -> choisir -> installer et configurer."""

    @classmethod
    def open(cls, app):
        w = reuse_window(app, ("preparation",))
        if w:
            return
        register_window(app, ("preparation",), cls(app))

    def __init__(self, app):
        self.app = app
        self.busy = False
        self.det = {}                 # résultat de la détection
        self.rel = {}                 # rôle fw -> release
        self.otafix = None
        self.boards = {}
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — préparer un module")
        h = min(820, max(500, app.root.winfo_screenheight() - 120))
        w.geometry(f"900x{h}")          # pas de transient : la fenêtre principale peut passer devant
        # bas de fenêtre fixe, le reste défile (ascenseur, et défilement automatique à chaque étape)
        bot = ttk.Frame(w)
        bot.pack(side="bottom", fill="x")
        ttk.Button(bot, text="Fermer", command=self.close).pack(side="right", padx=10, pady=6)
        self.btn_fiche = ttk.Button(bot, text="Fiche du module…", command=self.open_fiche, state="disabled")
        self.btn_fiche.pack(side="left", padx=10, pady=6)
        self.canvas = tk.Canvas(w, highlightthickness=0)
        vs = ttk.Scrollbar(w, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(yscrollcommand=vs.set)
        vs.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        body = self.body = ttk.Frame(self.canvas)
        self._body_id = self.canvas.create_window((0, 0), window=body, anchor="nw")
        body.bind("<Configure>", lambda e: self.canvas.configure(scrollregion=self.canvas.bbox("all")))
        self.canvas.bind("<Configure>", lambda e: self.canvas.itemconfigure(self._body_id, width=e.width))

        def wheel(ev):
            if getattr(ev.widget, "winfo_toplevel", None) and ev.widget.winfo_toplevel() is w \
                    and not isinstance(ev.widget, (tk.Text, ttk.Combobox)):
                step = -1 if (ev.num == 4 or ev.delta > 0) else 1
                self.canvas.yview_scroll(step * (1 if IS_MAC else 3), "units")
        for seq in ("<MouseWheel>", "<Button-4>", "<Button-5>"):
            w.bind(seq, wheel, add="+")          # la fenêtre est dans les bindtags de tous ses widgets
        ttk.Label(body, padding=(10, 10, 10, 4), wraplength=830, justify="left", text=(
            "Branche le module (neuf ou à recycler) au PC avec un câble USB de données, puis « Détecter ». "
            "Choisis ensuite le rôle, le firmware et la configuration : TiltoCore te guide pour les "
            "manipulations (double appui sur RESET…), installe le tout et règle le module.")).pack(anchor="w")

        # 1. détection
        f1 = self.sec_f1 = ttk.LabelFrame(body, text="  1. Module branché  ", padding=8)
        f1.pack(fill="x", padx=10, pady=(4, 4))
        self.btn_det = ttk.Button(f1, text="Détecter", command=self.detect)
        self.btn_det.grid(row=0, column=0, sticky="nw")
        self.lbl_det = ttk.Label(f1, text="Pas encore détecté.", wraplength=700, justify="left")
        self.lbl_det.grid(row=0, column=1, sticky="w", padx=10)
        ttk.Label(f1, text="Port USB :").grid(row=1, column=0, sticky="w", pady=(6, 0))
        self.port = tk.StringVar()
        self.cb_port = ttk.Combobox(f1, textvariable=self.port, width=70, state="readonly")
        self.cb_port.grid(row=1, column=1, sticky="w", padx=10, pady=(6, 0))
        self.cb_port.bind("<<ComboboxSelected>>", lambda e: self.update_ui())
        f1.columnconfigure(1, weight=1)

        # 2. analyse
        fa = self.sec_fa = ttk.LabelFrame(body, text="  2. Analyse du module  ", padding=8)
        fa.pack(fill="x", padx=10, pady=4)
        self.an = {}
        AN_ROWS = (("firmware", "Firmware"), ("role", "Rôle"), ("version", "Version"), ("nom", "Nom"),
                   ("cle", "Clé publique"), ("radio", "Radio"), ("carte", "Modèle"), ("bootloader", "Bootloader"),
                   ("position", "Position"), ("proprio", "Propriétaire"))
        for i, (k, lab) in enumerate(AN_ROWS):
            ttk.Label(fa, text=lab, foreground="#555").grid(row=i // 2, column=(i % 2) * 2, sticky="nw", padx=(0, 6))
            lb = ttk.Label(fa, text="—", wraplength=300, justify="left")
            lb.grid(row=i // 2, column=(i % 2) * 2 + 1, sticky="nw", padx=(0, 18))
            self.an[k] = lb
        self.lbl_bilan = ttk.Label(fa, text="", wraplength=640, justify="left", font=(UI_FONT, 9, "bold"))
        self.lbl_bilan.grid(row=5, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.btn_bl = ttk.Button(fa, text="Lire le bootloader", command=self.read_bootloader, state="disabled")
        self.btn_bl.grid(row=6, column=0, columnspan=2, sticky="w", pady=(6, 0))
        Tooltip(self.btn_fiche, "Ouvre la fiche du module dans TiltoCore (voisins, position, régions, lien contact, "
                                "configuration admin, firmware…).")
        bx = ttk.Frame(fa)
        bx.grid(row=7, column=0, columnspan=4, sticky="w", pady=(6, 0))
        self.btn_marque = ttk.Button(bx, text="Changer de firmware…", command=lambda: ChangerFirmware(self), state="disabled")
        self.btn_marque.pack(side="left")
        Tooltip(self.btn_marque, "Répéteur branché en USB : passe de MeshCore officiel à ZephCore, ou l'inverse, en gardant sa "
                                 "clé et un maximum de réglages.")
        self.btn_extr = ttk.Button(bx, text="Modules extraits…", command=lambda: ExtraitsWindow.open(self.app, self))
        self.btn_extr.pack(side="left", padx=(6, 0))
        Tooltip(self.btn_extr, "Configurations de répéteurs gardées sur ce PC : en lire une, ou la remettre dans un module.")
        self.btn_zeph = ttk.Button(fa, text="Mettre à jour ZephCore…", command=self.maj_zeph)
        Tooltip(self.btn_zeph, "Installe la dernière version de ZephCore (firmware non officiel déjà présent sur ce module) "
                               "en gardant ses réglages.")
        self.ready = False
        Tooltip(self.btn_bl, "nRF52 : passe un instant en mode bootloader pour lire sa version, puis le module "
                             "redémarre (un appui sur RESET) et l'analyse est refaite.\nRien n'est modifié.")
        fa.columnconfigure(1, weight=1)
        fa.columnconfigure(3, weight=1)

        # 3. choix
        f2 = self.sec_f2 = ttk.LabelFrame(body, text="  3. Ce qu'on installe  ", padding=8)
        f2.pack(fill="x", padx=10, pady=4)
        self.role = tk.StringVar(value=PREP_ROLES[0][1])
        self.board = tk.StringVar()
        self.use_otafix = tk.BooleanVar(value=True)
        self.erase = tk.BooleanVar(value=True)
        self.name = tk.StringVar()
        self.pwd = tk.StringVar()
        self.model = tk.StringVar()
        self.radio = {k: tk.StringVar() for k in ("freq", "bw", "sf", "cr")}
        self.mode = tk.StringVar(value="neuf")
        self.keep = tk.BooleanVar(value=False)
        r = 0
        mf = ttk.Frame(f2)
        mf.grid(row=r, column=0, columnspan=4, sticky="w", pady=(0, 4))
        ttk.Radiobutton(mf, text="Mise à jour seulement (garde nom, clé, réglages)", value="maj",
                        variable=self.mode, command=self.update_ui).pack(side="left")
        ttk.Radiobutton(mf, text="Installation neuve / recyclage", value="neuf", variable=self.mode,
                        command=self.update_ui).pack(side="left", padx=12)
        r += 1
        ttk.Label(f2, text="Rôle").grid(row=r, column=0, sticky="w")
        cb = ttk.Combobox(f2, textvariable=self.role, values=[x[1] for x in PREP_ROLES], state="readonly", width=24)
        cb.grid(row=r, column=1, sticky="w", padx=8)
        cb.bind("<<ComboboxSelected>>", lambda e: self.role_changed())
        self.lbl_ver = ttk.Label(f2, text="", foreground="#555")
        self.lbl_ver.grid(row=r, column=2, columnspan=2, sticky="w")
        r += 1
        ttk.Label(f2, text="Modèle").grid(row=r, column=0, sticky="w", pady=3)
        self.cb_board = ttk.Combobox(f2, textvariable=self.board, width=40)
        Tooltip(self.cb_board, "Tape une partie du nom (ex. « solar », « heltec v3 », « t1000 ») : la liste "
                               "(flèche ▼ ou touche Bas) ne garde que les modèles qui correspondent ; Entrée prend "
                               "le premier.")
        self.cb_board.bind("<KeyRelease>", self.board_filter)
        self.cb_board.bind("<Return>", self.board_return)
        self.cb_board.bind("<Down>", self.board_down)
        self.cb_board.bind("<Escape>", lambda e: (self.ac_hide(), "break")[1] if self.ac_visible() else None)
        self.cb_board.bind("<FocusOut>", lambda e: self.win.after(200, self.board_focus_out))
        self._ac = None
        self.cb_board.grid(row=r, column=1, columnspan=2, sticky="w", padx=8)
        self.cb_board.bind("<<ComboboxSelected>>", lambda e: self.board_validate())
        r += 1
        self.local, self.local_err = None, ""    # firmware du PC (compilé maison), pour « -- Fichier local -- »
        self.locf = ttk.Frame(f2)
        self.locf.grid(row=r, column=1, columnspan=3, sticky="w", padx=8, pady=(0, 3))
        ttk.Button(self.locf, text="Sélectionner le fichier…", command=self.choisir_local).pack(side="left")
        self.lbl_local = ttk.Label(self.locf, text="", wraplength=520, justify="left")
        self.lbl_local.pack(side="left", padx=8)
        self.locf.grid_remove()
        r += 1
        self.inst_fw = tk.BooleanVar(value=True)
        self.chk_fw = ttk.Checkbutton(f2, text="Installer le firmware MeshCore", variable=self.inst_fw,
                                      command=self.update_ui)
        self.chk_fw.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.chk_ota = ttk.Checkbutton(f2, text="Installer d'abord le bootloader OTAFIX (nRF52, conseillé)",
                                       variable=self.use_otafix)
        self.chk_ota.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.repl_gdfu = tk.BooleanVar(value=False)
        self.chk_gdfu = ttk.Checkbutton(f2, text="Remplacer le bootloader GDFU par OTAFIX", variable=self.repl_gdfu,
                                        command=self.update_ui)
        self.lbl_gdfu = ttk.Label(f2, foreground="#555", wraplength=640, justify="left", text=(
            "GDFU et OTAFIX viennent du même bootloader Adafruit et s'installent tous deux par USB (lecteur UF2). "
            "Ils diffèrent par la mise à jour SANS FIL : OTAFIX = par Bluetooth (TiltoCore ou l'appli, à "
            "quelques mètres) ; GDFU = par une radio séparée GFSK (868 MHz ici), avec un relais ESP32 « GDFU proxy » "
            "et l'appli GDFU, pour un répéteur hors de portée Bluetooth — mais alors plus de Bluetooth, et ton "
            "firmware MeshCore 1.19.0 ne sait pas encore lancer GDFU (prévu dans une version suivante). "
            "Le firmware est réinstallé après le changement de bootloader."))
        self.gdfu_row = r
        r += 2
        r += 1
        self.chk_erase = ttk.Checkbutton(f2, text="Tout effacer (module recyclé) : réglages ET clé du module",
                                         variable=self.erase, command=self.update_ui)
        self.chk_erase.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.chk_keep = ttk.Checkbutton(f2, text="Garder la clé et les réglages actuels (sauvegardés avant, "
                                                 "remis après)", variable=self.keep, command=self.update_ui)
        self.chk_keep.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.lbl_warn = ttk.Label(f2, text="", foreground="#c62828", wraplength=640, justify="left")
        self.lbl_warn.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.btn_go = ttk.Button(f2, text="Installer le firmware", command=self.go, state="disabled")
        self.btn_go.grid(row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))

        # 4. configuration
        f4 = self.sec_f4 = ttk.LabelFrame(body, text="  4. Configuration  ", padding=8)
        f4.pack(fill="x", padx=10, pady=4)
        r = 0
        ttk.Label(f4, text="Nom du module").grid(row=r, column=0, sticky="w", pady=3)
        self.ent_name = ttk.Entry(f4, textvariable=self.name, width=34)
        self.ent_name.grid(row=r, column=1, sticky="w", padx=8)
        nf = ttk.Frame(f4)
        nf.grid(row=r, column=2, columnspan=2, sticky="w")
        self.btn_nom = ttk.Button(nf, text="Générer…", command=self.generer_nom)
        self.btn_nom.pack(side="left", padx=(0, 8))
        ttk.Label(nf, text="ex. BE-JEM-TILTO.tchs.be", foreground="#555").pack(side="left")
        r += 1
        self.lbl_pwd = ttk.Label(f4, text="Mot de passe admin")
        self.lbl_pwd.grid(row=r, column=0, sticky="w", pady=3)
        self.ent_pwd = ttk.Entry(f4, textvariable=self.pwd, width=34, show="•")
        self.ent_pwd.grid(row=r, column=1, sticky="w", padx=8)
        r += 1
        self.conf = tk.StringVar()
        self.conf_manuel = False
        self.apply_conf = tk.BooleanVar(value=True)
        self.lbl_conf = ttk.Label(f4, text="Configuration")
        self.lbl_conf.grid(row=r, column=0, sticky="w", pady=3)
        ttk.Label(f4, textvariable=self.conf, font=(UI_FONT, 9, "bold")).grid(row=r, column=1, sticky="w", padx=8)
        self.btn_sel_conf = ttk.Button(f4, text="Sélectionner configuration…", command=self.choose_conf)
        self.btn_sel_conf.grid(row=r, column=2, sticky="w")
        r += 1
        self.lbl_conf_cmds = ttk.Label(f4, text="", foreground="#555", wraplength=640, justify="left",
                                       font=(MONO_FONT, 8))
        self.lbl_conf_cmds.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        r += 1
        self.canaux = tk.StringVar(value=self.app.cfg.get("modele_canaux") or "Aucun")
        ttk.Label(f4, text="Canaux et contacts").grid(row=r, column=0, sticky="w", pady=3)
        ttk.Label(f4, textvariable=self.canaux, font=(UI_FONT, 9, "bold")).grid(row=r, column=1, sticky="w", padx=8)
        ttk.Button(f4, text="Sélectionner canaux et contacts…", command=self.choose_canaux).grid(
            row=r, column=2, sticky="w")
        r += 1
        self.lbl_canaux = ttk.Label(f4, text="", foreground="#555", wraplength=640, justify="left",
                                    font=(MONO_FONT, 8))
        self.lbl_canaux.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        self.w_compagnon = f4.grid_slaves(row=r - 1) + f4.grid_slaves(row=r)      # visibles pour un compagnon
        r += 1
        self.w_repeteur = f4.grid_slaves(row=self.ent_pwd.grid_info()["row"])     # visibles pour un répéteur / room
        self.lbl_model = ttk.Label(f4, text="Modèle de région")
        self.lbl_model.grid(row=r, column=0, sticky="w", pady=3)
        ttk.Label(f4, textvariable=self.model, font=(UI_FONT, 9, "bold")).grid(row=r, column=1, sticky="w", padx=8)
        self.btn_sel_reg = ttk.Button(f4, text="Sélectionner modèle de région…", command=self.choose_region)
        self.btn_sel_reg.grid(row=r, column=2, sticky="w")
        r += 1
        self.lbl_reg_cmds = ttk.Label(f4, text="", foreground="#555", wraplength=640, justify="left",
                                      font=(MONO_FONT, 8))
        self.lbl_reg_cmds.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        self.w_repeteur += f4.grid_slaves(row=r - 1) + f4.grid_slaves(row=r)
        r += 1
        ttk.Label(f4, text="Radio").grid(row=r, column=0, sticky="w", pady=3)
        rf = ttk.Frame(f4)
        rf.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        self.ent_radio = []
        for k, lab, wd in (("freq", "MHz", 9), ("bw", "kHz", 6), ("sf", "SF", 4), ("cr", "CR", 4)):
            e = ttk.Entry(rf, textvariable=self.radio[k], width=wd)
            e.pack(side="left")
            self.ent_radio.append(e)
            ttk.Label(rf, text=lab).pack(side="left", padx=(2, 10))
        self.lbl_radio_src = ttk.Label(rf, text="(repris de ton module actuel)", foreground="#555")
        self.lbl_radio_src.pack(side="left")
        r += 1
        ttk.Label(f4, text="Position GPS").grid(row=r, column=0, sticky="w", pady=3)
        pf = ttk.Frame(f4)
        pf.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        self.pos = tk.StringVar()
        self.ent_pos = ttk.Entry(pf, textvariable=self.pos, width=26)
        self.ent_pos.pack(side="left")
        Tooltip(self.ent_pos, "Latitude, longitude (ex. 50.647040, 5.578620). Lue sur le module ; tu peux coller "
                              "une position copiée sur la carte (Google Maps : clic droit sur le lieu → coordonnées).")
        self.btn_pcpos = ttk.Button(pf, text="Forcer la position du PC", command=self.pc_pos)
        self.btn_pcpos.pack(side="left", padx=6)
        for lab, kind in (("Google Maps", "google"), ("OpenStreetMap", "osm")):
            lk = tk.Label(pf, text=lab, fg="#0645ad", cursor="hand2", font=(UI_FONT, 9, "underline"))
            lk.pack(side="left", padx=(6, 0))
            lk.bind("<Button-1>", lambda e, k=kind: self.open_map(k))
        self.lbl_pos_src = ttk.Label(pf, text="", foreground="#555")
        self.lbl_pos_src.pack(side="left", padx=(10, 0))
        r += 1
        self.lbl_owner = ttk.Label(f4, text="Propriétaire")
        self.lbl_owner.grid(row=r, column=0, sticky="w", pady=3)
        of = ttk.Frame(f4)
        of.grid(row=r, column=1, columnspan=3, sticky="w", padx=8)
        self.owner = tk.StringVar(value=OWNER_DEFAULT)
        self.ent_owner = ttk.Entry(of, textvariable=self.owner, width=40)
        self.ent_owner.pack(side="left")
        Tooltip(self.ent_owner, "Info propriétaire du répéteur (owner.info, firmware 1.12+) : contact, site… "
                                "Le caractère | fait un retour à la ligne.")
        self.lbl_owner_src = ttk.Label(of, text="", foreground="#555")
        self.lbl_owner_src.pack(side="left", padx=(10, 0))
        self.w_repeteur += f4.grid_slaves(row=r) + [self.chk_keep]

        r += 1
        self.btn_conf = ttk.Button(f4, text="Envoyer la configuration", command=self.send_config, state="disabled")
        self.btn_conf.grid(row=r, column=0, columnspan=2, sticky="w", pady=(8, 0))
        self.lbl_conf_hint = ttk.Label(f4, text="", foreground="#555", wraplength=520, justify="left")
        self.lbl_conf_hint.grid(row=r, column=2, columnspan=2, sticky="w", pady=(8, 0))

        # 5. suivi
        f3 = self.sec_f3 = ttk.LabelFrame(body, text="  5. Suivi  ", padding=8)
        f3.pack(fill="both", expand=True, padx=10, pady=4)
        self.banner = tk.Label(f3, text="", bg="#fff3cd", fg="#7a4b00", font=(UI_FONT, 12, "bold"),
                               wraplength=800, justify="left", padx=8, pady=6)
        self.ready_banner = tk.Label(f3, text="", bg="#e6f4ea", fg="#1a7f37", font=(UI_FONT, 12, "bold"),
                                     padx=8, pady=6, anchor="w", justify="left")
        self.progf = ttk.Frame(f3)
        self.prog = ttk.Progressbar(self.progf, mode="determinate", maximum=100)
        self.prog.pack(side="left", fill="x", expand=True)
        self.prog_lbl = ttk.Label(self.progf, text="", width=34)
        self.prog_lbl.pack(side="left", padx=(8, 0))
        self.out = tk.Text(f3, height=14, wrap="word", font=(MONO_FONT, 9), state="disabled")
        self.out.pack(fill="both", expand=True, pady=(6, 0))
        for tag, col in (("ok", "#1a7f37"), ("err", "#c62828"), ("warn", "#b26b00")):
            self.out.tag_configure(tag, foreground=col)
        w.protocol("WM_DELETE_WINDOW", self.close)
        w.esc_busy = lambda: self.busy

        self.confs = {}
        self.fill_defaults()
        self.load_configs()
        self.role_changed()

        def sync():
            if sync_config_communs():
                self.ui(self.load_configs)
        if app.cfg.get("canaux_communs", True):      # réglage « mettre à jour depuis GitHub » décoché : on ne touche à rien
            threading.Thread(target=sync, daemon=True).start()
        self.gdfu_last = None
        threading.Thread(target=self.load_otafix, daemon=True).start()

    # ------------------------------------------------------------ outils d'affichage
    def scroll_to(self, sec, bottom=False):
        """Fait défiler jusqu'à la partie `sec` (en haut de la vue), ou tout en bas."""
        def f():
            try:
                self.body.update_idletasks()
                total = max(self.body.winfo_height(), 1)
                if bottom:
                    self.canvas.yview_moveto(1.0)
                else:
                    self.canvas.yview_moveto(max(0.0, (sec.winfo_y() - 4) / total))
            except tk.TclError:
                pass
        self.ui(f)

    # ------------------------------------------------------------
    def ui(self, fn):
        try:
            self.app.root.after(0, fn)
        except Exception:
            pass

    def write(self, text, tag=None):
        try:
            self.out.configure(state="normal")
            self.out.insert("end", text, tag)
            self.out.see("end")
            self.out.configure(state="disabled")
        except tk.TclError:
            pass

    def say(self, text, tag=None):
        self.ui(lambda: self.write(text, tag))

    def show_banner(self, text):
        def f():
            try:
                if text:
                    self.banner.configure(text=text)
                    self.banner.pack(fill="x", pady=(6, 0), before=self.out)
                    self.body.update_idletasks()
                    self.canvas.yview_moveto(1.0)
                else:
                    self.banner.pack_forget()
            except tk.TclError:
                pass
        self.ui(f)

    def close(self):
        if self.busy and not messagebox.askyesno(
                "TiltoCore", "Une installation est en cours : fermer quand même la fenêtre ?\n"
                "(ne débranche pas le module pendant qu'il s'installe)", parent=self.win):
            return
        self.win.destroy()

    def role_def(self):
        return next(x for x in PREP_ROLES if x[1] == self.role.get())

    # ------------------------------------------------------------ valeurs par défaut
    def fill_defaults(self):
        si = {}
        try:
            if self.app.worker.mc and self.app.connected:
                si = self.app.worker.mc.self_info or {}
        except Exception:
            pass
        cp = (self.app.cfg.get("carte_params") or {}) if isinstance(self.app.cfg, dict) else {}
        for k, sk in (("freq", "radio_freq"), ("bw", "radio_bw"), ("sf", "radio_sf"), ("cr", "radio_cr")):
            v = si.get(sk) or cp.get(k)
            if v:
                self.radio[k].set(f"{float(v):g}" if k in ("freq", "bw") else str(int(v)))
        reg = str(self.app.cfg.get("region_attendue", "be") or "be").lstrip("#").lower()
        self.region = reg
        self.load_region_models()
        mods = self.models
        best = next((n for n in mods if f"region default {reg}" in mods[n]), None)
        self.set_region(best or next(iter(mods), "Aucun"))

    def load_region_models(self):
        """Modèles de région, avec les mêmes libellés que la boîte « Modèle de région » (région remplacée)."""
        mods = {}
        try:
            for n, c in modeles_communs().items():
                mods[n.replace("{region}", self.region)] = modele_cmds(c, self.region)
            for n, c in modeles_perso(self.app).items():
                mods[f"{n} (perso)"] = modele_cmds(c, self.region)
        except Exception:
            log.exception("Modèles de région")
        self.models = mods

    def set_region(self, label, cmds=None):
        self.model.set(label)
        self.reg_cmds = list(cmds) if cmds is not None else list(self.models.get(label) or [])
        try:
            self.lbl_reg_cmds.configure(text=f"{len(self.reg_cmds)} commandes : " + "   ".join(self.reg_cmds)
                                        if self.reg_cmds else "aucune commande de région")
        except tk.TclError:
            pass

    def region_cmds(self):
        if self.role_def()[4] != "cli":        # l'arbre des régions n'existe que sur un répéteur / room server
            return []
        return list(getattr(self, "reg_cmds", None) or [])

    def choose_region(self):
        """Boîte « Modèle de région » (la même que dans l'administration d'un répéteur)."""
        def use(label, key, cmds):
            self.load_region_models()
            self.set_region(label, cmds)
            self.update_ui()
        sel = None
        cur = self.model.get()
        if cur.endswith(" (perso)"):
            sel = "p:" + cur[:-8]
        else:
            sel = next((f"c:{n}" for n in modeles_communs() if n.replace("{region}", self.region) == cur), None)
        region_model_dialog(self.app, self.win, ("modele_region", "preparation"), self.region, sel,
                            self.region_cmds(), use, "Utiliser ce modèle")

    def montrer_role(self):
        """N'affiche que ce qui concerne le rôle choisi (grid_remove garde la place de chaque ligne)."""
        cli = self.role_def()[4] == "cli"
        for wdg in self.w_repeteur:
            wdg.grid() if cli else wdg.grid_remove()
        for wdg in self.w_compagnon:
            wdg.grid_remove() if cli else wdg.grid()
        self.show_canaux()

    def canaux_lignes(self):
        """Lignes du modèle « Canaux et contacts » choisi ([] pour un répéteur ou « Aucun »)."""
        return [] if self.role_def()[4] == "cli" else list(modeles_canaux().get(self.canaux.get()) or [])

    def show_canaux(self):
        ch, ct, err = lire_lignes_canaux(self.canaux_lignes())
        txt = [("canaux : " + "   ".join(c["name"] for c in ch)) if ch else "",
               ("contacts : " + "   ".join(c.get("name") or c["key"][:8] for c in ct)) if ct else "",
               f"{len(err)} ligne(s) non comprise(s)" if err else ""]
        self.lbl_canaux.configure(text="\n".join(x for x in txt if x) or "aucun canal ni contact ajouté")

    def choose_canaux(self):
        def use(label):
            self.canaux.set(label)
            self.show_canaux()
        canaux_model_dialog(self.app, self.win, self.canaux.get(), use)

    def choose_conf(self):
        cli = self.role_def()[4] == "cli"

        def use(label, cmds, reg, can=None):
            self.confs = modeles_config()
            self.conf_manuel = True             # choix à la main : plus de choix automatique pour ce module
            self.conf.set(label)
            self.conf_override = cmds if cmds != [str(c) for c in (self.confs.get(label) or {}).get("commandes") or []] \
                else None
            self.conf_changed(quiet=True)
            if can is not None:
                self.canaux.set(can)
            if not cli:                        # pas de modèle de région pour un compagnon
                self.update_ui()
                return
            self.load_region_models()
            if reg and reg != "Aucun" and reg in self.models:
                self.set_region(reg)
            elif reg == "Aucun":
                self.set_region("Aucun", [])
            self.update_ui()
        config_model_dialog(self.app, self.win, self.conf.get(), role_conf_type(self.role_def()),
                            sorted(self.models) if cli else [], use, canaux=None if cli else self.canaux.get())

    def load_configs(self):
        self.confs = modeles_config()
        self.fill_confs()

    def fill_confs(self):
        self.auto_conf()
        self.conf_changed(quiet=True)

    def bande_module(self):
        """(bande, d'où vient l'information) du module branché. Le firmware ne dit pas pour quelle bande la carte
        est faite : on se fie au nom de la carte s'il est parlant, sinon à la fréquence réglée sur le module."""
        d = self.det or {}
        for t in (self.board.get(), d.get("carte"), d.get("uf2_modele")):
            if t and re.search(r"(?<!\d)433(?!\d)|sx1268|sx1278|e22[-_ ]?400", t, re.I):
                return 433, f"carte « {t} »"
        f = re.split(r"[,\s]+", (d.get("radio") or "").strip())[0]
        b = bande_freq(f)
        return (b, f"module réglé sur {float(f.replace(',', '.')):g} MHz") if b else (None, "")

    def auto_conf(self):
        """Choisit le modèle de configuration de la bande du module, sauf si on en a choisi un à la main.
        Renvoie True si le modèle a changé."""
        ct = role_conf_type(self.role_def())
        cur = self.conf.get()
        if self.conf_manuel and cur == "Aucun":
            return False
        bande = self.bande_module()[0]
        if bande is None and self.role_def()[4] == "ble" and self.app.connected and self.app.worker.mc:
            # Bluetooth : le module à régler est le compagnon connecté, sa fréquence est connue
            bande = bande_freq((self.app.worker.mc.self_info or {}).get("radio_freq"))
        if self.conf_manuel:                    # changement de rôle : on reste dans la bande choisie
            bande = conf_bande(self.confs.get(cur)) or bande
        new = conf_pour_bande(self.confs, ct, bande, cur) or "(aucune)"
        if new == cur:
            return False
        self.conf.set(new)
        self.conf_override = None
        return True

    def bande_alerte(self, mhz=None):
        """Avertissement si le modèle n'est pas dans la bande du module ("" sinon) ; `mhz` : fréquence du
        compagnon connecté (réglage en Bluetooth), sinon ce qu'on sait du module branché."""
        b, src = (bande_freq(mhz), f"module réglé sur {float(mhz):g} MHz") if mhz else self.bande_module()
        c = bande_freq(self.radio["freq"].get())
        if not b or not c or b == c:
            return ""
        return (f"\n\nATTENTION : {src}, mais la configuration est en {c} MHz. Vérifie que la carte ET l'antenne "
                f"sont faites pour le {c} MHz (c'est écrit sur la carte ou sur sa boîte).")

    def radio_legale(self, cmds):
        """Avertissement si le module se retrouve hors des règles radio du pays avec les champs du formulaire et ces
        commandes ; "" sinon."""
        champs = [self.radio[k].get().strip() for k in ("freq", "bw", "sf", "cr")]
        try:
            actuel = {"tx": float(self.det.get("tx"))}
        except (TypeError, ValueError):
            actuel = {}
        return alerte_radio(self.app, (["radio " + " ".join(champs)] if all(champs) else []) + list(cmds), actuel)

    def conf_cmds(self):
        if getattr(self, "conf_override", None) is not None:
            return list(self.conf_override)
        m = self.confs.get(self.conf.get()) or {}
        return [str(c) for c in m.get("commandes") or []]

    def conf_radio(self):
        return cmds_radio(self.conf_cmds())

    def conf_changed(self, quiet=False):
        m = self.confs.get(self.conf.get()) or {}
        cmds = self.conf_cmds()
        self.lbl_conf_cmds.configure(text="   ".join(cmds) if cmds else "")
        if m.get("region"):
            names = list(self.models)
            hit = next((n for n in names if n == m["region"] or n == m["region"] + " (perso)"), None)
            if hit:
                self.set_region(hit)
        rd = self.conf_radio()
        if rd:
            for k, v in zip(("freq", "bw", "sf", "cr"), rd):
                self.radio[k].set(v)
            b, src = self.bande_module()
            self.lbl_radio_src.configure(text=(
                f"(modèle {b} : {src})" if b and b == bande_freq(rd[0]) and not self.conf_manuel
                else "(du modèle de configuration)"))
        if not quiet:
            self.update_ui()

    def role_changed(self):
        key, _lab, fwrole, _pat, conf = self.role_def()
        self.montrer_role()                    # tout de suite, sans attendre la liste des firmwares (GitHub)
        if getattr(self, "confs", None) is not None:
            self.fill_confs()
        rel = self.rel.get(fwrole)
        if rel is None:
            self.lbl_ver.configure(text="Recherche de la dernière version sur GitHub…")
            threading.Thread(target=self.load_rel, args=(fwrole,), daemon=True).start()
        else:
            self.fill_boards()

    def load_rel(self, fwrole):
        try:
            rel = fw_latest(fwrole)
        except Exception as e:
            log.info("Firmware %s : %s", fwrole, e)
            rel = {"erreur": str(e)}
        def done():
            self.rel[fwrole] = rel
            if self.role_def()[2] == fwrole:
                self.fill_boards()
        self.ui(done)

    def load_otafix(self):
        try:
            self.otafix = otafix_latest()
        except Exception as e:
            log.info("OTAFIX : %s", e)
            self.otafix = None
        try:
            self.gdfu_last = gdfu_latest()
        except Exception as e:
            log.info("GDFU : %s", e)
            self.gdfu_last = ""
        self.ui(self.update_ui)

    def fill_boards(self):
        key, _lab, fwrole, pat, _conf = self.role_def()
        rel = self.rel.get(fwrole) or {}
        if rel.get("erreur"):
            self.lbl_ver.configure(text=f"GitHub injoignable : {rel['erreur']}", foreground="#c62828")
            self.boards = {}
        else:
            self.boards = fw_boards(rel.get("assets", []), pat)
            off = rel.get("hors_ligne")
            self.lbl_ver.configure(text=f"Firmware MeshCore {rel.get('version', '?')}"
                                   + (" (en stock : GitHub injoignable)" if off else ""),
                                   foreground="#a15c00" if off else "#555")
        cur = self.board.get()
        self.cb_board.configure(values=self.board_names())
        self._board_ok = cur if cur in self.boards or cur == FW_LOCAL else ""
        if cur not in self.boards and cur != FW_LOCAL:
            self.board.set(self.guess_board() or "")
            self._board_ok = self.board.get()
            if self.auto_conf():
                self.conf_changed(quiet=True)
        self.update_ui()

    @staticmethod
    def _squash(t):
        return re.sub(r"[^a-z0-9]+", "", (t or "").lower())

    def board_filter(self, ev=None):
        """Recherche en tapant : une liste s'ouvre sous le champ avec seulement les modèles qui contiennent le
        texte tapé (sans tenir compte des majuscules, espaces, _ et -) ; le clavier reste dans le champ."""
        if ev is not None and ev.keysym in ("Return", "Escape", "Tab", "Up", "Down", "Left", "Right",
                                            "Shift_L", "Shift_R", "Control_L", "Control_R"):
            return
        q = self._squash(self.board.get())
        allb = self.board_names()
        hits = self.board_hits(q) if q else allb
        self.cb_board.configure(values=hits or allb)
        if q and hits and self.board.get() not in allb:
            self.ac_show(hits)
        else:
            self.ac_hide()

    def ac_show(self, items):
        """Liste de suggestions sous le champ Modèle (fenêtre sans bord, ne prend pas le clavier)."""
        cb = self.cb_board
        if self._ac is None:
            t = tk.Toplevel(self.win)
            t.overrideredirect(True)
            try:
                t.attributes("-topmost", True)
            except tk.TclError:
                pass
            lb = tk.Listbox(t, font=(UI_FONT, 9), activestyle="dotbox", exportselection=False)
            lb.pack(fill="both", expand=True)
            lb.bind("<ButtonRelease-1>", lambda e: self.ac_pick())
            lb.bind("<Return>", lambda e: self.ac_pick())
            lb.bind("<Escape>", lambda e: (self.ac_hide(), cb.focus_set(), "break")[2])
            lb.bind("<FocusOut>", lambda e: self.win.after(200, self.board_focus_out))
            self._ac = (t, lb)
        t, lb = self._ac
        lb.delete(0, "end")
        for it in items:
            lb.insert("end", it)
        lb.configure(height=min(10, len(items)))
        lb.selection_clear(0, "end")
        lb.selection_set(0)
        lb.activate(0)
        cb.update_idletasks()
        t.geometry(f"{max(cb.winfo_width(), 260)}x{min(10, len(items)) * 18 + 6}+{cb.winfo_rootx()}+"
                   f"{cb.winfo_rooty() + cb.winfo_height()}")
        t.deiconify()
        t.lift()

    def ac_hide(self):
        if self._ac is not None:
            try:
                self._ac[0].withdraw()
            except tk.TclError:
                self._ac = None

    def ac_visible(self):
        try:
            return self._ac is not None and self._ac[0].winfo_viewable()
        except tk.TclError:
            return False

    def ac_pick(self):
        if not self.ac_visible():
            return
        lb = self._ac[1]
        sel = lb.curselection()
        if sel:
            self.board.set(lb.get(sel[0]))
        self.ac_hide()
        self.cb_board.focus_set()
        self.cb_board.icursor("end")
        self.board_validate()

    def board_down(self, ev=None):
        if self.ac_visible():
            lb = self._ac[1]
            lb.focus_set()
            lb.selection_clear(0, "end")
            lb.selection_set(0)
            lb.activate(0)
            return "break"
        return None

    def board_return(self, ev=None):
        if self.ac_visible():
            self.ac_pick()
        else:
            self.board_validate(pick=True)
        return "break"

    def board_focus_out(self):
        try:
            f = self.win.focus_get()
        except (tk.TclError, KeyError):
            f = None
        if self._ac is not None and f is self._ac[1]:
            return                                  # on est passé dans la liste de suggestions
        if f is self.cb_board:
            return
        self.ac_hide()
        self.board_validate()

    def board_validate(self, pick=False):
        """Texte tapé -> un vrai modèle : nom exact, sinon le seul (ou le premier, avec Entrée) qui correspond ;
        sinon on revient au modèle précédent."""
        txt = self.board.get()
        if txt in self.boards or txt == FW_LOCAL:
            choice = txt
        else:
            hits = self.board_hits(self._squash(txt))
            choice = hits[0] if hits and (pick or len(hits) == 1) else getattr(self, "_board_ok", "")
        self.board.set(choice)
        self._board_ok = choice
        self.cb_board.configure(values=self.board_names())
        if self.auto_conf():
            self.conf_changed(quiet=True)
        self.update_ui()

    def board_names(self):
        return [FW_LOCAL] + sorted(self.boards, key=str.lower)

    def board_hits(self, q):
        """Modèles qui contiennent le texte cherché ; le fichier local seulement si on tape son nom, et en dernier."""
        hits = [b for b in sorted(self.boards, key=str.lower) if q and q in self._squash(b)]
        return hits + ([FW_LOCAL] if len(q) >= 3 and q in self._squash(FW_LOCAL) else [])

    def is_local(self):
        return self.board.get() == FW_LOCAL

    def choisir_local(self):
        path = fw_choisir_fichier(self.app, self.win)
        if path:
            self.lire_local(path)

    def lire_local(self, path):
        """Analyse (ou relit, s'il vient d'être recompilé) le fichier local. Renvoie True s'il est installable ici."""
        try:
            a = fw_local(path)
            if a["forme"] == "zip":
                raise RuntimeError("un .zip s'installe par Bluetooth (fenêtre Firmware) ; ici, prends le .uf2")
            self.local, self.local_err = a, ""
        except Exception as e:
            self.local, self.local_err = None, f"{os.path.basename(path)} : {e}"
        self.update_ui()
        return self.local is not None

    def autre_marque(self):
        """Avertissement si le fichier local et le module détecté sont l'un MeshCore, l'autre ZephCore ; sinon ""."""
        return fw_local_marque(self.local, self.zeph(), (self.det.get("firmware") or "").startswith("MeshCore"))

    def show_local(self):
        """Ligne « Sélectionner le fichier… », visible seulement pour « -- Fichier local -- »."""
        if not self.is_local():
            self.locf.grid_remove()
            return
        self.locf.grid()
        if self.local:
            txt = (f"{self.local['nom']}   ({self.local['marque'] or 'marque inconnue'}, {self.local['puce']}, "
                   f"{FW_FORMES[self.local['forme']]})")
            col = "#c05000" if self.autre_marque() else "#1a5fb4"
        elif self.local_err:
            txt, col = f"✖ {self.local_err}", "#c00000"
        else:
            txt, col = "sélectionner le fichier", "#888"
        self.lbl_local.configure(text=txt, foreground=col)

    def guess_board(self):
        d = self.det
        for txt in (d.get("carte"), d.get("uf2_modele"), d.get("usb_texte")):
            if not txt:
                continue
            _k, _lab, fwrole, pat, _conf = self.role_def()
            rel = self.rel.get(fwrole) or {}
            b, absente = fw_guess_rel(txt, self.boards, rel, pat, d.get("tx_max"))
            if absente:                        # hors ligne et pas en stock : ne pas proposer une carte voisine
                self.lbl_ver.configure(text=f"{absente} : pas en stock, il faut Internet pour son firmware",
                                       foreground="#c62828")
                return None
            b = b or (None if rel.get("hors_ligne") else board_by_alias(txt, self.boards))
            if b:
                return b
        return None

    def board_kind(self):
        if self.is_local():
            if not self.local:
                return None
            if self.local["forme"] == "uf2":
                return "nrf52" if self.local["puce"] == "nRF52" else "uf2"
            return "esp32"
        b = self.boards.get(self.board.get()) or {}
        if "uf2" in b:
            return "nrf52" if "zip" in b else "uf2"
        if "merged" in b or "bin" in b:
            return "esp32"
        return None

    def update_ui(self):
        kind = self.board_kind()
        self.show_local()
        forme = (self.local or {}).get("forme") if self.is_local() else None
        avant = getattr(self, "_avant_complet", None)
        if forme == "merged":                    # fichier complet : écrit depuis 0x0, les réglages ne survivent pas
            if avant is None:
                self._avant_complet = (self.mode.get(), self.erase.get())
            self.mode.set("neuf")
            self.erase.set(True)
        elif avant is not None:                  # autre fichier ou firmware officiel : choix d'avant remis
            self._avant_complet = None
            self.mode.set(avant[0])
            self.erase.set(avant[1])
        ob = otafix_board(self.board.get())
        has_ota = bool(ob and self.otafix and (self.otafix.get("boards", {}).get(ob) or {}).get("uf2"))
        gdfu = self.det.get("bl_type") == "gdfu"
        try:
            if gdfu:
                self.chk_gdfu.grid(row=self.gdfu_row, column=1, columnspan=3, sticky="w", padx=8)
                self.lbl_gdfu.grid(row=self.gdfu_row + 1, column=1, columnspan=3, sticky="w", padx=8,
                                   pady=(0, 4))
            else:
                self.repl_gdfu.set(False)
                self.chk_gdfu.grid_remove()
                self.lbl_gdfu.grid_remove()
            self.chk_gdfu.configure(state="normal" if kind == "nrf52" and has_ota else "disabled")
        except tk.TclError:
            pass
        # les cases gardent le choix de l'utilisateur ; elles sont seulement grisées quand c'est impossible
        typ, bv = self.det.get("bl_type"), self.det.get("bl_ver", "")
        last = (self.otafix or {}).get("version", "")
        if gdfu:
            txt = "Bootloader GDFU installé : gardé, sauf si tu coches le remplacement ci-dessous"
        elif typ == "otafix" and last and fw_version(bv) and fw_version(bv) >= fw_version(last):
            txt = f"Réinstaller le bootloader OTAFIX {bv} (déjà à jour : coche seulement pour le réinstaller)"
        elif typ == "otafix":
            txt = f"Mettre à jour le bootloader OTAFIX {bv} → {last or 'dernière version'} (conseillé)"
        elif typ == "origine":
            txt = f"Remplacer le bootloader d'origine par OTAFIX {last} (conseillé)"
        else:
            txt = f"Installer le bootloader OTAFIX {last} (bootloader pas encore lu ; conseillé)"
        self.chk_ota.configure(state="normal" if kind == "nrf52" and has_ota and not gdfu else "disabled",
                               text=txt)
        if self.is_local():                      # OTAFIX se choisit d'après la carte, inconnue ici
            self.chk_ota.grid_remove()
        else:
            self.chk_ota.grid()
        conf = self.role_def()[4]
        maj = self.mode.get() == "maj"
        cli_found = self.det_is_cli()
        # ESP32, programme seul : effacer enlèverait aussi le démarrage du module, que ce fichier ne contient pas
        can_erase = forme != "bin" and not maj and (kind == "esp32" or (kind in ("nrf52", "uf2") and conf == "cli"))
        if not can_erase:
            self.erase.set(False)
        self.chk_erase.configure(state="normal" if can_erase and forme != "merged" else "disabled")
        can_keep = not maj and cli_found and conf == "cli"
        if not can_keep:
            self.keep.set(False)
        self.chk_keep.configure(state="normal" if can_keep else "disabled")
        # partie 4 : configuration (indépendante de l'installation)
        self.ent_name.configure(state="normal")
        for e in self.ent_radio:
            e.configure(state="disabled" if self.conf_radio() else "normal")
        cli = "normal" if conf == "cli" else "disabled"
        for wdg in (self.ent_pwd, self.lbl_pwd, self.lbl_model, self.btn_sel_reg, self.lbl_owner, self.ent_owner):
            wdg.configure(state=cli)
        self.montrer_role()
        for wdg in (self.lbl_conf, self.btn_sel_conf):          # un modèle par type : répéteur ou compagnon
            wdg.configure(state="normal")
        port_ok = bool(self.port.get().split(" — ")[0].strip()) and not self.det.get("lecteur")
        can_conf = not self.busy and (conf == "ble" or port_ok) and not (self.zeph() and conf != "ble")
        hint = {"cli": "Nom, mot de passe (laissé vide : inchangé), configuration et modèle de région, puis "
                       "redémarrage du module.",
                "usb": "Nom, heure, configuration, puis canaux et contacts qui manquent (rien n'est effacé).",
                "ble": "Compagnon Bluetooth : ajoute-le d'abord (Liaison compagnon… > Ajouter un compagnon, code 123456) "
                       "et connecte-le ; nom, configuration, canaux et contacts lui sont alors envoyés par Bluetooth."}[conf]
        try:
            self.btn_conf.configure(state="normal" if can_conf else "disabled")
            self.lbl_conf_hint.configure(text=ZEPH_CONF if self.zeph() and conf != "ble" else hint)
        except tk.TclError:
            pass
        warn = ""
        if self.erase.get() and cli_found and not self.keep.get():
            warn = ("Le module détecté est déjà configuré : tout effacer lui donne une NOUVELLE clé (nouveau nœud "
                    "pour le réseau : contacts, droits d'accès et cartes à refaire). Coche « Garder la clé » "
                    "pour l'éviter.")
        elif self.keep.get():
            warn = ("Les droits d'accès (ACL) et la carte des régions ne se relisent pas : ils sont à refaire "
                    "(le modèle de région choisi est appliqué). Le mot de passe admin est celui indiqué ici.")
        try:
            self.lbl_warn.configure(text=warn, foreground="#c62828" if "NOUVELLE" in warn else "#b26b00")
            self.btn_bl.configure(state="normal" if self.det.get("famille") == "nrf52" and not self.busy
                                  and self.det.get("port") and not self.det.get("lecteur") else "disabled")
        except tk.TclError:
            pass
        self.update_bilan()
        # case firmware : « déjà à jour » ou forcée par le bootloader / l'effacement
        self.preset_firmware()
        rel = self.rel.get(self.role_def()[2]) or {}
        last_v = rel.get("version", "")
        up = self.fw_up_to_date()
        have = (self.det.get("ver") or "").split(" ")[0]
        forced = self.ota_effective() or (kind == "esp32" and self.erase.get() and not maj)
        if self.is_local():
            forced = True
            self.inst_fw.set(True)
            ftxt = "Installer le firmware du fichier local (non officiel)"
        elif forced:
            self.inst_fw.set(True)
            ftxt = (f"Installer le firmware MeshCore {last_v} (obligatoire "
                    + ("après le bootloader)" if self.ota_effective() else "après l'effacement)"))
        elif up:
            ftxt = f"Réinstaller le firmware {have} (déjà à jour : coche seulement pour le réinstaller)"
        elif up is False:
            ftxt = f"Mettre à jour le firmware {have} → {last_v}"
        elif self.zeph():
            ftxt = f"Remplacer ZephCore par le firmware officiel MeshCore {last_v} (réglages perdus)"
        else:
            ftxt = f"Installer le firmware MeshCore {last_v}"
        try:
            self.chk_fw.configure(text=ftxt, state="disabled" if forced or not kind else "normal")
        except tk.TclError:
            pass
        todo = self.fw_effective() or self.ota_effective() or (self.erase.get() and not maj)
        ok = bool(kind) and not self.busy and todo
        self.btn_go.configure(state="normal" if ok else "disabled",
                              text="Installer le firmware" if todo or not kind else
                              "Rien à installer : le module est à jour")

    def fw_effective(self):
        """Le firmware sera-t-il installé ? (obligatoire après un changement de bootloader ou un effacement ESP32)"""
        if self.is_local():
            return bool(self.local)
        return bool(self.inst_fw.get()) or self.ota_effective() or \
            (self.board_kind() == "esp32" and self.erase.get() and self.mode.get() != "maj")

    def ota_effective(self):
        """Faut-il passer par l'étape bootloader OTAFIX (cases cochées et possible pour cette carte) ?"""
        if self.board_kind() != "nrf52":
            return False
        ob = otafix_board(self.board.get())
        if not (ob and self.otafix and (self.otafix.get("boards", {}).get(ob) or {}).get("uf2")):
            return False
        if self.det.get("bl_type") == "gdfu":
            return bool(self.repl_gdfu.get())
        return bool(self.use_otafix.get())

    def preset_bootloader(self):
        """Après l'analyse : coche d'office la mise à jour du bootloader s'il n'est pas un OTAFIX récent
        (l'utilisateur peut décocher)."""
        typ, bv = self.det.get("bl_type"), self.det.get("bl_ver", "")
        last = (self.otafix or {}).get("version", "")
        recent = typ == "otafix" and (not last or (fw_version(bv) and fw_version(bv) >= fw_version(last)))
        self.use_otafix.set(not recent and not self.zeph())
        self.repl_gdfu.set(typ == "gdfu" and not self.zeph())
        self._fw_preset = False
        self.preset_firmware()

    def maj_zeph(self):
        """Ouvre la fenêtre Firmware pour ce module branché, avec les infos déjà lues en USB."""
        d = self.det
        rep = "compagnon" not in (d.get("firmware") or "compagnon") and "ompanion" not in (d.get("usb_texte") or "")
        r = {"key": (d.get("publique") or d.get("port") or "usb").lower(), "name": d.get("nom") or "module branché", "typ": 2}
        FirmwareWindow.open(self.app, {"model": d.get("carte") or "", "ver": d.get("ver") or "zephcore"},
                            "repeater" if rep else "companion", r if rep else None, usb=True)

    def zeph(self):
        """Version ZephCore du module détecté (« ? » si seul l'USB l'indique), None sinon."""
        return fw_zeph(self.det.get("ver")) or ("?" if self.det.get("usb_zeph") else None)

    def fw_up_to_date(self):
        """True si le firmware détecté est au moins la dernière version publiée pour le rôle choisi ;
        None si on ne sait pas (pas de MeshCore détecté, version illisible, GitHub injoignable)."""
        rel = self.rel.get(self.role_def()[2]) or {}
        have, last = fw_version(self.det.get("ver")), fw_version(rel.get("version"))
        if self.zeph():                             # autre firmware : ses versions ne se comparent pas
            return None
        if not (have and last) or not (self.det.get("firmware") or "").startswith("MeshCore"):
            return None
        return have >= last

    def preset_firmware(self):
        """Une fois par analyse (dès que la dernière version est connue) : décoche le firmware s'il est à jour."""
        if getattr(self, "_fw_preset", True):
            return
        up = self.fw_up_to_date()
        if up is None and not (self.rel.get(self.role_def()[2]) or {}).get("version"):
            return                                  # dernière version pas encore connue : on réessaiera
        self.inst_fw.set(not up and not self.zeph())  # ZephCore : le remplacer se décide, rien n'est coché d'office
        self._fw_preset = True

    def det_is_cli(self):
        fw = (self.det.get("firmware") or "")
        return fw.startswith("MeshCore (")

    def update_bilan(self):
        """Partie 2 : état actuel du module et ce qu'il faudrait mettre à jour."""
        d = self.det
        rel = self.rel.get(self.role_def()[2]) or {}
        an = {}
        an["firmware"] = d.get("firmware") or ("module en mode bootloader" if d.get("lecteur") else
                                               "aucun reconnu" if d.get("ports") else "—")
        an["role"] = d.get("role") or ("compagnon USB" if "compagnon" in (d.get("firmware") or "") else "—")
        ver = (d.get("ver") or "").split(" ")[0]
        zeph = self.zeph()
        an["version"] = fw_label(ver) if ver else "ZephCore (non officiel)" if zeph else "—"
        an["nom"] = d.get("nom") or "—"
        an["cle"] = (d.get("publique") or "")[:16] + ("…" if d.get("publique") else "—")
        rd = d.get("radio") or ""
        an["radio"] = (rd.replace(",", " · ") + (f" · {d['tx']} dBm" if d.get("tx") else "")) if rd else "—"
        an["carte"] = " / ".join(x for x in (d.get("carte"), d.get("uf2_modele")) if x) or d.get("usb_texte") or "—"
        ll = parse_latlon(f"{d.get('lat', '')}, {d.get('lon', '')}") if d.get("lat") and d.get("lon") else None
        ow = (d.get("reglages") or {}).get("owner.info")
        an["proprio"] = (ow.replace("|", " / ") if ow else "aucun") if d.get("reglages") else "—"
        an["position"] = (f"{ll[0]:.6f}, {ll[1]:.6f}" if ll and (abs(ll[0]) > 1e-6 or abs(ll[1]) > 1e-6) else
                          "aucune" if d.get("firmware") else "—")
        an["bootloader"] = (bl_label(d["bl_type"], d.get("bl_ver", "")) if d.get("bl_type") else
                            "à lire (bouton ci-dessous)" if d.get("famille") == "nrf52" else "—")
        msgs, col = [], "#1a7f37"
        ready = {"fw": False, "bl": d.get("famille") != "nrf52", "conf": not self.conf_cmds()}
        have, last = fw_version(ver), fw_version(rel.get("version"))
        if zeph:
            msgs.append(f"ZephCore{'' if zeph == '?' else ' ' + zeph}, firmware non officiel. TiltoCore peut le mettre à jour "
                        "(réglages gardés), mais ne le configure pas encore. Le remplacer par le firmware officiel efface tous ses réglages.")
            col = "#b26b00"
        elif have and last:
            ready["fw"] = have >= last
            if have >= last:
                msgs.append(f"Firmware à jour (dernière publiée : {rel['version']}).")
            else:
                msgs.append(f"Firmware {ver} → mise à jour conseillée vers {rel['version']} "
                            "(« Mise à jour seulement » garde nom, clé et réglages).")
                col = "#b26b00"
        typ, bv = d.get("bl_type"), d.get("bl_ver", "")
        if zeph:
            pass                             # ni conseil de bootloader, ni comparaison avec nos modèles
        elif typ == "gdfu":
            msgs.append(f"Bootloader GDFU {bv} → passer à OTAFIX conseillé (mise à jour par Bluetooth ; MeshCore "
                        "1.19 ne sait pas encore utiliser GDFU) : case « Remplacer GDFU par OTAFIX ».")
            col = "#b26b00"
        elif typ == "otafix":
            lo = (self.otafix or {}).get("version")
            if lo and fw_version(bv) and fw_version(bv) < fw_version(lo):
                msgs.append(f"Bootloader OTAFIX {bv} → mise à jour vers {lo} conseillée.")
                col = "#b26b00"
            else:
                msgs.append(f"Bootloader OTAFIX {bv} : à jour.")
                ready["bl"] = True
        elif typ == "origine":
            msgs.append("Bootloader d'origine → OTAFIX conseillé (mises à jour sans fil plus sûres).")
            col = "#b26b00"
        elif d.get("famille") == "nrf52" and d.get("port"):
            msgs.append("Bootloader pas encore lu : « Lire le bootloader ».")
        if d.get("reglages") and self.conf_cmds() and not zeph:
            model_cmds = self.conf_cmds() + self.region_cmds()
            ec = config_ecarts(model_cmds, d)
            if ec:
                shown = ", ".join(f"{k} {h} → {w}" for k, h, w in ec[:6]) + (" …" if len(ec) > 6 else "")
                msgs.append(f"Configuration : {len(ec)} écart(s) avec « {self.conf.get()} » : {shown}.")
                col = "#b26b00" if col != "#c62828" else col
            else:
                msgs.append(f"Configuration conforme à « {self.conf.get()} ».")
                ready["conf"] = True
        if not d.get("firmware") and d.get("ports") and not d.get("lecteur") and not zeph:
            if d.get("famille") == "esp32":
                msgs.append("Le module ne répond pas sur l'USB. Si c'est un compagnon Bluetooth, c'est normal : il ne "
                            "se pilote qu'en Bluetooth (rôle « Compagnon Bluetooth » ; nom et radio s'envoient une "
                            "fois connecté par « Liaison compagnon… »). Sinon : vierge, autre firmware, ou port occupé.")
                col = "#b26b00"
            else:
                msgs.append("Le module ne répond pas sur l'USB : vierge, autre firmware, ou port occupé par un autre "
                            "programme (ferme les autres consoles série).")
                col = "#c62828"
        self.ready = all(ready.values()) and self.det_is_cli() and col == "#1a7f37"
        labels = {"fw": "firmware à mettre à jour",
                  "conf": "configuration pas conforme au modèle" if d.get("reglages") else
                  "configuration du module pas lue",
                  "bl": "bootloader à mettre à jour" if d.get("bl_type") else "bootloader pas lu (« Lire le bootloader »)"}
        self.ready_missing = [labels[k] for k, v in ready.items() if not v]
        try:
            for k, lb in self.an.items():
                lb.configure(text=an.get(k, "—"))
            self.lbl_bilan.configure(text=" ".join(msgs), foreground=col)
            self.btn_fiche.configure(state="normal" if d.get("publique") or d.get("nom") else "disabled")
            rep = self.det_is_cli() and "repeat" in (d.get("role") or "").lower() and d.get("famille") in ("nrf52", "esp32", "?")
            self.btn_marque.configure(state="normal" if rep and d.get("port") and not self.busy else "disabled",
                                      text="Passer à MeshCore officiel…" if zeph else "Passer à ZephCore…" if rep else
                                      "Changer de firmware…")
            if (self.app.__dict__.get("extraits_win") or None) is not None:
                self.app.extraits_win.refresh()
            if zeph:
                self.btn_zeph.grid(row=6, column=2, columnspan=2, sticky="w", pady=(6, 0))
            else:
                self.btn_zeph.grid_remove()
        except tk.TclError:
            pass

    # ------------------------------------------------------------ 1. détection
    def detect(self):
        if self.busy:
            return
        self.btn_det.configure(state="disabled")
        self.lbl_det.configure(text="Détection en cours (quelques secondes)…")
        try:
            self.ready_banner.pack_forget()
        except tk.TclError:
            pass
        self.scroll_to(self.sec_f1)
        threading.Thread(target=self.run_detect, daemon=True).start()

    def run_detect(self, keep_bl=None):
        d = dict(keep_bl or {})
        lines = []
        try:
            drive = find_uf2_drive()
            if drive:
                try:
                    with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                        bi = bl_parse(fh.read())
                except OSError:
                    bi = bl_parse("")
                d.update(famille="nrf52", lecteur=drive, uf2_modele=bi["modele"], bl_type=bi["type"],
                         bl_ver=bi["ver"])
                lines.append(f"Module en mode bootloader (DFU) : lecteur {drive} — bootloader "
                             f"{bl_label(bi['type'], bi['ver'])}" + (f" (modèle {bi['modele']})" if bi["modele"] else ""))
                # pour lire sa configuration, le firmware doit tourner : un appui sur RESET l'y ramène
                self.say(f"Bootloader lu : {bl_label(bi['type'], bi['ver'])}.\n", "ok")
                self.ui(lambda: self.lbl_det.configure(text="Module en mode DFU : en attente d'un appui sur RESET…"))
                before = [x["port"] for x in usb_ports()]
                self.show_banner(f"➜ Le module est en mode DFU (lecteur {drive}). Appuie UNE fois sur RESET : il "
                                 "démarre normalement et TiltoCore lit sa configuration (2 minutes max).")
                gone = self.wait_drive(False, 120)
                self.show_banner("")
                if gone:
                    d.pop("lecteur", None)
                    drive = None
                    lines.append("RESET appuyé : le module a démarré normalement.")
                    self.say("Module redémarré : lecture de sa configuration…\n")
                    self.wait_port(before, None, 8)
                    time.sleep(3)
                else:
                    lines.append("Pas d'appui sur RESET : le module est resté en mode DFU, sa configuration n'a "
                                 "pas été lue (« Détecter » pour recommencer).")
            ports = usb_ports()
            busy_port = ""
            tgt = str(getattr(self.app.worker, "target", "") or "")
            if tgt.startswith("serial:") and self.app.connected:
                busy_port = tgt[7:]
            d["ports"] = ports
            if not ports and not drive:
                lines.append("Aucun module trouvé en USB. Vérifie le câble (de données, pas seulement de charge) "
                             "et que le module est allumé. Un module tout neuf peut aussi devoir être mis en mode "
                             "programmation : double appui rapide sur RESET (nRF52) ou BOOT maintenu + RESET (ESP32).")
            for p in ports:
                if drive:                       # toujours en DFU : le port est celui du bootloader, rien à lire
                    d.setdefault("port", p["port"])
                    d.setdefault("usb_texte", p["texte"])
                    continue
                if p["port"] == busy_port:
                    lines.append(f"{p['port']} : c'est le module connecté à TiltoCore — ignoré.")
                    continue
                d.setdefault("port", p["port"])
                d.setdefault("famille", p["famille"])
                d.setdefault("usb_texte", p["texte"])
                if "zephcore" in (p["desc"] + p["texte"]).lower():
                    d["usb_zeph"] = True
                lines.append(f"{p['port']} : {p['desc']}" + (f" — {p['texte']}" if p["texte"] else ""))
                if d.get("firmware"):
                    continue
                cli = None
                try:
                    cli = probe_cli(p["port"])
                except Exception as e:
                    log.info("Sonde console %s : %s", p["port"], e)
                    if "PermissionError" in str(e) or "Accès refusé" in str(e) or "Access is denied" in str(e):
                        lines.append(f"{p['port']} : port occupé par un autre programme (console série, autre "
                                     "logiciel MeshCore…) — ferme-le puis « Détecter ».")
                        continue
                cp = None if cli else probe_companion(p["port"])
                if cp:
                    d.update(port=p["port"], firmware="MeshCore compagnon USB", role="compagnon USB", ver=cp["ver"],
                             carte=cp["carte"], nom=cp["nom"], publique=cp["publique"], radio=cp["radio"],
                             tx=cp["tx"], tx_max=cp["tx_max"])
                elif cli and cli.get("meshtastic"):
                    d.update(port=p["port"], firmware="Meshtastic")
                elif cli:
                    role = cli.get("role") or "répéteur ou room server"
                    d.update(port=p["port"], firmware=f"MeshCore ({role})", role=role,
                             **{k: cli.get(k, "") for k in ("ver", "carte", "nom", "radio", "tx", "publique", "lat",
                                                            "lon")})
                    d.update(reglages=cli.get("reglages") or {}, region_default=cli.get("region_default"),
                             region_home=cli.get("region_home"))
                    if cli.get("bootloader"):
                        bi = bl_parse(cli["bootloader"])
                        if bi["type"]:
                            d.update(bl_type=bi["type"], bl_ver=bi["ver"])
                elif p["famille"] == "esp32":
                    try:
                        ensure_esptool(lambda t: None)
                        r = esptool_cmd("--port", p["port"], "chip_id")
                        m = re.search(r"Chip is ([^\r\n]+)", r.stdout or "") or \
                            re.search(r"Detecting chip type\.*\s*([^\r\n]+)", r.stdout or "")
                        if m:
                            d["puce"] = m.group(1).strip()
                    except Exception as e:
                        log.info("esptool chip_id : %s", e)
            if d.get("firmware"):
                lines.append(f"Firmware trouvé : {d['firmware']}" + (f" {fw_label(d['ver'])}" if d.get("ver") else "")
                             + (f", nom « {d['nom']} »" if d.get("nom") else "")
                             + (f", carte {d['carte']}" if d.get("carte") else ""))
            elif d.get("usb_zeph"):
                lines.append("Firmware : ZephCore (non officiel), reconnu à son nom USB ; il ne répond pas sur ce port.")
            elif ports and not drive:
                lines.append("Firmware : aucun firmware MeshCore reconnu (module vierge, autre firmware, ou "
                             "module qui ne répond pas sur l'USB).")
            if d.get("puce"):
                lines.append(f"Puce : {d['puce']}")
        except Exception as e:
            log.exception("Détection du module")
            lines.append(f"Erreur pendant la détection : {e}")

        def done():
            old = self.det or {}
            same = (d.get("publique") and d.get("publique") == old.get("publique")) or \
                (not d.get("publique") and d.get("port") and d.get("port") == old.get("port"))
            if same and not d.get("bl_type") and old.get("bl_type"):
                # même module qu'avant (réanalyse après installation / configuration) : le bootloader lu reste valable
                for k in ("bl_type", "bl_ver", "uf2_modele"):
                    if old.get(k):
                        d[k] = old[k]
            if not same:
                self.conf_manuel = False        # autre module : on rechoisit selon sa bande
            self.det = d
            self.lbl_det.configure(text="\n".join(lines))
            self.btn_det.configure(state="normal")
            vals = [f"{p['port']} — {p['texte'] or p['desc']}" for p in d.get("ports", [])]
            self.cb_port.configure(values=vals)
            sel = next((v for v in vals if v.split(" — ")[0] == d.get("port")), vals[0] if vals else "")
            self.port.set(sel)
            if d.get("nom"):
                self.name.set(d["nom"])
            ll = parse_latlon(f"{d.get('lat', '')}, {d.get('lon', '')}") if d.get("lat") and d.get("lon") else None
            if ll and (abs(ll[0]) > 1e-6 or abs(ll[1]) > 1e-6):
                self.pos.set(f"{ll[0]:.6f}, {ll[1]:.6f}")
                self.lbl_pos_src.configure(text="(lue sur le module)")
            elif d.get("lat") is not None and d.get("firmware"):
                self.pos.set("")
                self.lbl_pos_src.configure(text="(pas de position sur le module)")
            if d.get("reglages"):
                ow = (d["reglages"].get("owner.info") or "").strip()
                self.owner.set(ow or OWNER_DEFAULT)
                self.lbl_owner_src.configure(text="(lu sur le module)" if ow else "(vide sur le module : valeur proposée)")
            else:
                self.owner.set(OWNER_DEFAULT)
                self.lbl_owner_src.configure(text="")
            rd = re.split(r"[,\s]+", d.get("radio") or "")
            if len(rd) >= 4 and all(rd[:4]):
                for k, v in zip(("freq", "bw", "sf", "cr"), rd[:4]):
                    self.radio[k].set(v)
                self.lbl_radio_src.configure(text="(lue sur le module branché)")
            configured = (d.get("firmware") or "").startswith("MeshCore")
            self._avant_complet = None
            self.mode.set("maj" if configured and not self.zeph() else "neuf")
            self.erase.set(not configured)
            self.keep.set(False)
            fw = (d.get("firmware") or "").lower()
            if "compagnon usb" in fw:
                self.role.set("Compagnon USB")
            elif "room" in fw:
                self.role.set("Room server")
            elif "meshcore" in fw:
                self.role.set("Répéteur")
            if "room" not in fw and "répéteur" not in fw and "repeater" in (d.get("role") or "").lower():
                self.role.set("Répéteur")
            if not self.is_local():              # un fichier choisi exprès reste choisi
                self.board.set("")
            self.preset_bootloader()
            try:
                self.fill_confs()
                mc_ = self.conf_cmds() + self.region_cmds()
                self.apply_conf.set(bool(d.get("reglages")) and bool(config_ecarts(mc_, d)))
            except Exception:
                pass
            self.role_changed()
            self.write("Détection : " + " | ".join(lines) + "\n")
            self.update_bilan()
            if getattr(self, "_after_conf", False):          # analyse refaite après « Envoyer la configuration »
                self._after_conf = False
                if self.ready:
                    msg = f"✔ Module prêt : « {d.get('nom') or '?'} » peut être mis en place."
                    self.write("\n" + msg + "\n", "ok")
                    self.ready_banner.configure(text=msg)
                    self.ready_banner.pack(fill="x", pady=(6, 0), before=self.out)
                elif self.det_is_cli():
                    self.write("Pas encore prêt : " + ", ".join(getattr(self, "ready_missing", []) or
                                                                 ["voir l'analyse"])
                               + " (détails dans « 2. Analyse du module »).\n", "warn")
                self.scroll_to(None, bottom=True)
            else:
                self.scroll_to(self.sec_fa)
        self.ui(done)

    # ------------------------------------------------------------ 3. installation
    def check_form(self):
        key, _lab, fwrole, pat, conf = self.role_def()
        if self.mode.get() == "maj":
            return None
        name = self.name.get().strip()
        if not name:
            return "Donne un nom au module."
        if len(name.encode("utf-8")) > 31:
            return "Le nom est trop long (31 octets maximum)."
        if conf == "cli" and not self.pwd.get().strip():
            return "Choisis le mot de passe admin du répéteur / room server."
        vals = [self.radio[k].get().strip() for k in ("freq", "bw", "sf", "cr")]
        if any(vals) and not all(vals):
            return "Radio : remplis les 4 valeurs (MHz, kHz, SF, CR) ou laisse-les toutes vides."
        try:
            if all(vals):
                float(vals[0]), float(vals[1]), int(vals[2]), int(vals[3])
        except ValueError:
            return "Radio : valeurs illisibles."
        return None

    def precharger(self, board):
        """« Installer » sans module branché : les fichiers sont téléchargés d'avance, rien n'est flashé."""
        if self.is_local():                    # déjà sur le PC : rien à préparer
            messagebox.showwarning("TiltoCore", "Branche le module en USB, puis « Détecter » : son port n'est pas encore "
                                   "trouvé.", parent=self.win)
            return
        self.busy = True
        self.update_ui()
        self.scroll_to(None, bottom=True)
        self.write("\nPas de module trouvé en USB (bouton « Détecter ») : rien n'est installé, mais je prépare les "
                   "fichiers pour plus tard.\n", "warn")
        files = fichiers_de_carte(self.boards, board, self.otafix)

        def work():
            try:
                fw_precharger(files, True, self.say)
            finally:
                def done():
                    self.busy = False
                    self.update_ui()
                self.ui(done)
        threading.Thread(target=work, daemon=True).start()

    def go(self):
        if self.is_local() and not (self.local and self.lire_local(self.local["local"])):   # relu : recompilé ?
            return
        kind = self.board_kind()
        board = self.board.get()
        port = self.port.get().split(" — ")[0].strip()
        if kind == "esp32" and not port:
            self.precharger(board)
            return
        warn = ""
        if self.is_local():
            warn = fw_local_alertes(self.local, self.det.get("carte") or "modèle inconnu", self.det.get("famille"),
                                    (self.det.get("firmware") or "").startswith("MeshCore"), self.role.get())
            warn += self.autre_marque()
        elif self.det.get("carte") and not fw_guess_board(self.det["carte"], {board: 1},
                                                                self.det.get("tx_max")):
            warn = f"\n\nATTENTION : le module annonce « {self.det['carte']} », pas « {board} »."
        if self.zeph() and self.fw_effective() and kind == "esp32" \
                and not (self.is_local() and self.local["marque"] == "ZephCore") \
                and (self.mode.get() == "maj" or not self.erase.get()):
            messagebox.showwarning("TiltoCore", ZEPH_ESP32, parent=self.win)
            return
        if self.zeph() and self.fw_effective() and not self.is_local():
            warn += ZEPH_FLASH.format(v="" if self.zeph() == "?" else self.zeph())
        if self.mode.get() != "maj":
            warn += self.bande_alerte()
        lab = self.role_def()[1]
        steps = [f"Rôle : {lab}, fichier local {self.local['nom']}"] if self.is_local() else [
            f"Rôle : {lab}, carte {board}, " + (
            f"firmware MeshCore {self.rel[self.role_def()[2]].get('version')}" if self.fw_effective()
            else "firmware gardé tel quel" + ("" if self.zeph() else " (déjà à jour)"))]
        if kind == "nrf52" and self.repl_gdfu.get() and self.det.get("bl_type") == "gdfu":
            steps.append("bootloader GDFU remplacé par OTAFIX (plus de mise à jour par radio GDFU)")
        elif self.ota_effective():
            steps.append("bootloader OTAFIX d'abord")
        maj = self.mode.get() == "maj"
        if maj:
            steps.append("mise à jour seulement : nom, clé et réglages du module sont gardés")
        else:
            if self.keep.get():
                steps.append("clé et réglages actuels sauvegardés avant, puis remis")
            if self.erase.get():
                steps.append("TOUT le contenu du module sera effacé"
                             + ("" if self.keep.get() else " (y compris sa clé : nouveau nœud)"))
        if not messagebox.askyesno("TiltoCore — installer", "Installer sur le module ?\n\n- "
                                   + "\n- ".join(steps) + warn, parent=self.win,
                                   icon="warning" if warn else "question"):
            return
        self.busy = True
        self.update_ui()
        self.btn_det.configure(state="disabled")
        self.scroll_to(None, bottom=True)
        params = {"local": self.local if self.is_local() else None, "kind": kind, "board": board, "port": port, "role": self.role_def(),
                  "repl_gdfu": self.repl_gdfu.get() and self.det.get("bl_type") == "gdfu",
                  "fw": self.fw_effective(),
                  "otafix": self.ota_effective(), "force_bl": self.ota_effective(), "erase": self.erase.get() and not maj,
                  "maj": maj, "keep": self.keep.get() and not maj,
                  "name": self.name.get().strip(), "pwd": self.pwd.get().strip(),
                  "radio": [self.radio[k].get().strip() for k in ("freq", "bw", "sf", "cr")],
                  "model": self.region_cmds(),
                  "conf_cmds": self.conf_cmds() if self.role_def()[4] == "cli" else [],
                  "apply_conf": self.apply_conf.get() and self.role_def()[4] == "cli"}
        threading.Thread(target=self.run, args=(params,), daemon=True).start()

    def download(self, a):
        return fw_fetch(a, self.say)

    def wait_drive(self, present, timeout):
        t_end = time.time() + timeout
        while time.time() < t_end:
            d = find_uf2_drive()
            if bool(d) == present:
                return d or True
            time.sleep(1)
        return None

    def progress(self, pct, text=""):
        """Barre d'avancement de la partie 4 ; pct=None la cache."""
        def f():
            try:
                if pct is None:
                    self.progf.pack_forget()
                    return
                if not self.progf.winfo_ismapped():
                    self.progf.pack(fill="x", pady=(6, 0), before=self.out)
                self.prog.configure(value=pct)
                self.prog_lbl.configure(text=f"{text}  {pct:.0f} %")
            except tk.TclError:
                pass
        self.ui(f)

    def root_after_hide(self):
        try:
            self.app.root.after(4000, lambda: self.progress(None))
        except Exception:
            pass

    def copy_uf2(self, drive, name, data, what="Copie"):
        """Copie par morceaux sur le lecteur du module, avec l'avancement en %."""
        total = max(len(data), 1)
        step = 16384
        done, last = 0, -25
        self.progress(0, what)
        try:
            with open(os.path.join(drive, name), "wb") as fh:
                while done < len(data):
                    fh.write(data[done:done + step])
                    fh.flush()
                    try:
                        os.fsync(fh.fileno())         # écrit vraiment sur le module : l'avancement est réel
                    except OSError:
                        pass
                    done = min(done + step, len(data))
                    pct = done * 100 / total
                    self.progress(pct, what)
                    if pct >= last + 25 or done == len(data):
                        last = pct
                        self.say(f"  {pct:.0f} %\n")
        except OSError as e:
            if os.path.exists(drive):
                raise
            log.info("Copie UF2 %s : %s (le module a redémarré)", name, e)
        self.progress(100, what)

    def get_bootloader(self, port, why):
        """Lecteur UF2 du module : essaie le passage automatique (1200 bauds), sinon guide le double RESET."""
        drive = find_uf2_drive()
        if drive:
            return drive
        if port and touch_1200(port):
            self.say("Passage automatique en mode bootloader demandé au module…\n")
            drive = self.wait_drive(True, 8)
            if drive:
                return drive
        self.show_banner(f"➜ {why} : appuie DEUX FOIS rapidement sur le bouton RESET du module "
                         "(environ une demi-seconde entre les deux appuis).\n"
                         "Le voyant change (pulse lentement) et un lecteur USB apparaît.")
        self.say("En attente du lecteur USB du module (2 minutes max)…\n", "warn")
        t_end = time.time() + 120
        nxt = time.time() + 30
        drive = None
        while time.time() < t_end and not drive:
            drive = find_uf2_drive()
            if not drive and time.time() > nxt:
                nxt += 30
                self.say("Toujours rien : refais le double appui un peu plus vite. Vérifie que le câble USB "
                         "transporte les données.\n", "warn")
            time.sleep(1)
        self.show_banner("")
        if not drive:
            raise RuntimeError("lecteur du module introuvable (mode bootloader non détecté)")
        self.say(f"Lecteur trouvé : {drive}\n", "ok")
        return drive

    def flash_uf2(self, p, fw, fwa):
        port = p["port"]
        if p["otafix"]:
            ob = otafix_board(p["board"])
            bla = self.otafix["boards"][ob]["uf2"]
            bl = self.download(bla)
            drive = self.get_bootloader(port, "Bootloader")
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                raw_info = fh.read()
            info = bootloader_info(raw_info)
            bp = bl_parse(raw_info)
            self.say(f"Bootloader actuel : {bl_label(bp['type'], bp['ver'])}\n")
            if bp["type"] == "gdfu" and not p.get("repl_gdfu"):
                self.say("GDFU installé : on ne le remplace pas par OTAFIX.\n", "ok")
            elif bp["type"] != "gdfu" and info["otafix"] and fw_version(info["otafix"]) >= \
                    fw_version(self.otafix["version"]) and not p.get("force_bl"):
                self.say(f"OTAFIX {info['otafix']} déjà installé.\n", "ok")
            else:
                self.say(f"Installation du bootloader OTAFIX {self.otafix['version']}… (ne débranche pas)\n")
                self.copy_uf2(drive, bla["nom"], bl, "Bootloader")
                drive = self.wait_after_bootloader(port)
                if not drive:
                    drive = self.get_bootloader(None, "Vérification du bootloader")
                with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                    nb = bl_parse(fh.read())
                self.say(f"INFO_UF2.TXT : bootloader {bl_label(nb['type'], nb['ver'])}\n",
                         "ok" if nb["type"] == "otafix" else "err")
                if nb["type"] != "otafix":
                    raise RuntimeError("le bootloader n'a pas été remplacé (INFO_UF2.TXT ne mentionne pas OTAFIX) : "
                                       "le firmware n'a pas été réinstallé, le module garde l'ancien")
            drive = self.get_bootloader(None, "Firmware")
        else:
            drive = self.get_bootloader(port, "Mode programmation")
        self.say(f"Copie du firmware {fwa['nom']}…\n")
        self.copy_uf2(drive, fwa["nom"], fw, "Firmware")
        self.say("Le module installe le firmware et redémarre…\n")
        self.wait_drive(False, 40)

    def wait_after_bootloader(self, port):
        """Après la copie du nouveau bootloader : le module l'installe (lecteur qui disparaît), puis revient soit
        en mode bootloader (lecteur), soit sur son firmware (port série) : dans ce cas on le renvoie tout de
        suite en mode bootloader. Renvoie le lecteur, ou None (l'appelant guide le double RESET)."""
        self.say("Le module installe son nouveau bootloader, puis redémarre (ne débranche pas)…\n")
        t0 = time.time()
        self.wait_drive(False, 20)
        before = [x["port"] for x in usb_ports()]
        t_end = time.time() + 40
        touched = False
        while time.time() < t_end:
            self.progress(100, f"Redémarrage du module… {int(time.time() - t0)} s")
            drive = find_uf2_drive()
            if drive:
                self.say(f"Module revenu en mode bootloader ({drive}) après {int(time.time() - t0)} s.\n", "ok")
                return drive
            ports = [x["port"] for x in usb_ports()]
            back = port if port in ports else next((x for x in ports if x not in before), None)
            if back and not touched and time.time() - t0 > 3:
                self.say(f"Le module a redémarré sur son firmware ({back}) : retour en mode bootloader…\n")
                time.sleep(1.5)
                touched = touch_1200(back)
            time.sleep(1)
        self.say("Le module n'est pas revenu seul en mode bootloader.\n", "warn")
        return None

    def flash_esp32(self, p, fw, fwa):
        path = temp_ecrit(fwa["nom"], fw)
        # fichier local : complet ou non d'après son contenu, pas son nom
        complet = fwa["forme"] == "merged" if fwa.get("local") else fwa["nom"].endswith("-merged.bin")
        try:
            esptool_flash(p["port"], path, complet, self.say, effacer=p["erase"], guide=self.show_banner,
                          progres=self.progress)
        finally:
            temp_efface(path)
        self.say("Firmware écrit ; le module redémarre.\n", "ok")

    def wait_port(self, before, prefer, timeout=60):
        """Port série du module après redémarrage : celui d'avant s'il revient, sinon un nouveau."""
        t_end = time.time() + timeout
        while time.time() < t_end:
            ports = [x["port"] for x in usb_ports()]
            if prefer and prefer in ports:
                return prefer
            new = [x for x in ports if x not in before]
            if new:
                return new[0]
            time.sleep(1)
        return None

    def clock_cli(self, port):
        import serial
        time.sleep(3)
        try:
            with serial.Serial(port, 115200, timeout=0.2) as s:
                time.sleep(0.5)
                _ser_read(s, 0.8)
                self.say("  heure : " + (cli_reply(cli_send(s, f"time {int(time.time())}")) or "?") + "\n")
        except Exception as e:
            log.info("Heure du module : %s", e)

    def erase_cli(self, port):
        """nRF52 recyclé : efface la zone de fichiers (réglages et clé) puis redémarre."""
        import serial
        time.sleep(3)
        with SerialCli(port) as s:
            time.sleep(0.5)
            _ser_read(s, 0.8)
            cli_send(s, "", 0.4)
            rep = cli_reply(cli_send(s, "erase", 3.0))
            self.say(f"  erase  ->  {rep or '(pas de réponse)'}\n", "ok" if "OK" in rep else "warn")
            self.say("  reboot  ->  le module redémarre après l'effacement…\n")
            cli_reboot(s)
        new = self.after_reboot(port)
        if not new:
            raise RuntimeError("le module n'est pas revenu en USB après l'effacement")
        return new

    def send_cli(self, port, cmds, backup):
        import serial
        time.sleep(3)
        with SerialCli(port) as s:
            time.sleep(0.5)
            _ser_read(s, 1.0)
            cli_send(s, "", 0.5)
            ok = 0
            for c in cmds:
                shown = "password ••••" if c.startswith("password ") else \
                    "set prv.key ••••" if c.startswith("set prv.key") else c
                rep = cli_reply(cli_send(s, c, 1.5))
                good = not _refus(rep)
                if c.startswith("set prv.key"):
                    want = (backup or {}).get("publique", "")
                    good = good and (not want or want[:16] in rep.lower())
                    rep = ("clé remise" + (f" ({want[:8]}…)" if want else "")) if good else rep
                ok += good
                self.say(f"  {shown}  ->  {rep or '(pas de réponse)'}\n", None if good else "warn")
            self.say("  reboot  ->  le module redémarre pour appliquer la configuration…\n")
            cli_reboot(s)
        self.after_reboot(port)
        return ok, len(cmds)

    def after_reboot(self, port):
        """Après « reboot » : attend le retour du module. S'il reste en mode DFU (lecteur USB), demande un appui
        sur RESET. Renvoie le port du module redémarré, ou None."""
        time.sleep(2)
        t_end = time.time() + 15
        drive = None
        while time.time() < t_end:
            drive = find_uf2_drive()
            if drive:
                break
            if port in [x["port"] for x in usb_ports()] and time.time() > t_end - 10:
                break
            time.sleep(1)
        if drive:
            self.say(f"Le module est resté en mode DFU (lecteur {drive}) au redémarrage.\n", "warn")
            self.show_banner(f"➜ Le module est resté en mode DFU (lecteur {drive}). Appuie UNE fois sur RESET pour "
                             "qu'il démarre normalement (2 minutes max).")
            gone = self.wait_drive(False, 120)
            self.show_banner("")
            if not gone:
                self.say("Toujours en mode DFU : appuie sur RESET, puis « Détecter ».\n", "err")
                return None
        new = self.wait_port([], port, 30)
        if new:
            self.say(f"Module redémarré ({new}).\n", "ok")
        else:
            self.say("Le module n'est pas encore revenu en USB : vérifie-le, puis « Détecter ».\n", "warn")
        return new

    def config_usb_companion(self, port, p):
        async def seq():
            from meshcore import MeshCore
            mc = await asyncio.wait_for(MeshCore.create_serial(port, 115200, auto_reconnect=False), timeout=15)
            if mc is None:
                raise RuntimeError("le compagnon USB ne répond pas")
            try:
                c = mc.commands
                res = [("nom", await c.set_name(p["name"])), ("heure", await c.set_time(int(time.time())))]
                if p.get("pos") and hasattr(c, "set_coords"):
                    res.append(("position", await c.set_coords(p["pos"][0], p["pos"][1])))
                conf_radio = None
                for cmd in p.get("conf_cmds") or []:
                    a = cmd.split()
                    if a and a[0] == "radio" and len(a) == 5:
                        conf_radio = a[1:]
                    elif a and a[0] == "tx" and len(a) == 2:
                        res.append((cmd, await c.set_tx_power(int(a[1]))))
                    elif a and a[0] in ("region", "région") and len(a) == 2 and hasattr(c, "set_default_flood_scope"):
                        nm = a[1].lstrip("#")
                        res.append((cmd, await c.set_default_flood_scope(
                            None if nm.lower() in ("aucune", "none", "0", "*") else nm)))
                    elif a and a[0] == "hash" and len(a) == 2 and a[1] in ("1", "2", "3") and \
                            hasattr(c, "set_path_hash_mode"):
                        res.append((cmd, await c.set_path_hash_mode(int(a[1]) - 1)))
                    elif a:
                        self.say(f"  {cmd} : pas envoyable par l'USB (seulement en Bluetooth)\n", "warn")
                rd = conf_radio or (p["radio"] if all(p["radio"]) else None)
                if rd:
                    f, bw, sf, cr = rd
                    res.append(("radio " + " ".join(rd), await c.set_radio(float(f), float(bw), int(sf), int(cr))))
                for what, r in res:
                    good = r is not None and r.type != EventType.ERROR
                    self.say(f"  {what} : {'ok' if good else 'refusé'}\n", None if good else "warn")
                if p.get("canaux"):
                    self.say("Canaux et contacts…\n")
                    try:
                        for what, r in await installer_canaux_usb(mc, p["canaux"]):
                            self.say(f"  {what} : {r}\n", "warn" if r.startswith("Erreur") else None)
                    except Exception as e:
                        log.exception("Canaux et contacts par l'USB")
                        self.say(f"  canaux et contacts : échec ({e or 'pas de réponse'})\n", "err")
                try:
                    r = await c.export_private_key()
                    prv = (r.payload or {}).get("private_key") if r is not None and r.type == EventType.PRIVATE_KEY else None
                    if not prv:
                        raise RuntimeError("ce firmware ne la donne pas")
                    priv_key_garder((mc.self_info or {}).get("public_key") or "", bytes(prv).hex(), p["name"], 1)
                    self.say("Clé privée du compagnon gardée sur ce PC.\n", "ok")
                except Exception as e:
                    log.warning("Clé privée du compagnon pas gardée : %s", e)
                    self.say(f"Clé privée du compagnon pas gardée : {e or 'pas de réponse'}\n", "warn")
                try:
                    await c.reboot()
                except Exception:
                    pass
            finally:
                try:
                    await mc.disconnect()
                except Exception:
                    pass
        time.sleep(3)
        asyncio.run(seq())

    def run(self, p):
        ok = False
        key, lab, fwrole, pat, conf = p["role"]
        try:
            if self.app.connected and str(getattr(self.app.worker, "target", "")) == "serial:" + p["port"]:
                raise RuntimeError("ce port est celui du module connecté à TiltoCore : déconnecte-le d'abord")
            b = {p["local"]["forme"]: p["local"]} if p.get("local") else self.boards[p["board"]]
            fwa = b.get("uf2") if p["kind"] in ("nrf52", "uf2") else \
                (b.get("merged") if p["erase"] and b.get("merged") else b.get("bin") or b.get("merged"))
            if p["kind"] == "esp32" and not p["erase"] and not b.get("bin"):
                raise RuntimeError("pas de firmware « application seule » pour cette carte : une mise à jour sans "
                                   "effacement est impossible ici")
            backup = None
            if p["keep"]:
                self.say("Sauvegarde de la clé et des réglages du module…\n")
                backup = backup_cli(p["port"])
                path = store_backup(backup)
                self.say(f"Sauvegardés : clé {backup.get('publique', '')[:8] or '?'}…, {len(backup['reglages'])} "
                         f"réglages ({os.path.basename(path)}).\n", "ok")
            before = [x["port"] for x in usb_ports()]
            if p["fw"]:
                fw = self.download(fwa)
                stock_completer(fichiers_de_carte(self.boards, p["board"], self.otafix), self.say)
                if p["kind"] in ("nrf52", "uf2"):
                    self.flash_uf2(p, fw, fwa)
                else:
                    self.flash_esp32(p, fw, fwa)
            else:
                self.say("Firmware déjà à jour : rien n'est installé.\n", "ok")
            if conf == "cli":
                self.say("Attente du port USB du module redémarré…\n")
                port = self.wait_port([x for x in before if x != p["port"]], p["port"])
                if not port:
                    raise RuntimeError("le module n'est pas réapparu en USB après l'installation (débranche-le et "
                                       "rebranche-le, puis « Détecter »)")
                self.say(f"Module sur {port}.\n")
                if p["erase"] and p["kind"] in ("nrf52", "uf2"):
                    port = self.erase_cli(port)
                if backup:
                    self.say("Remise de la clé et des réglages sauvegardés…\n")
                    cmds = [f"set prv.key {backup['prive']}"] + [
                        f"set {k} {v}" for k, v in backup["reglages"].items()]
                    n_ok, n = self.send_cli(port, cmds, backup)
                    self.say(f"{n_ok}/{n} réglages remis.\n", "ok" if n_ok == n else "warn")
                else:
                    self.clock_cli(port)
                garder_module_usb(self, port)
            ok = True
        except Exception as e:
            log.exception("Préparation du module")
            self.say(f"\nÉchec : {e}\n", "err")
        finally:
            self.show_banner("")
            self.ui(lambda: self.root_after_hide())

            def done():
                self.busy = False
                self.update_ui()
                self.btn_det.configure(state="normal")
                if ok:
                    self.write("\n✔ Installation terminée. Étape suivante : 4. Configuration → « Envoyer la "
                               "configuration ».\n", "ok")
                    self.lbl_det.configure(text="Nouvelle analyse après l'installation…")
                    threading.Thread(target=self.run_detect, daemon=True).start()
                    self.scroll_to(self.sec_f4)
            self.ui(done)

    def open_fiche(self):
        """Fiche du module (la même que depuis la liste des voisins), d'après sa clé publique ou son nom."""
        pub = (self.det.get("publique") or "").lower()
        try:
            nodes = self.app.worker.nb.snapshot()[0]
        except Exception:
            nodes = {}
        key = next((k for k in nodes if pub and (k.lower() == pub or pub.startswith(k.lower())
                                                  or k.lower().startswith(pub))), None)
        if key:
            NodeInfoWindow(self.app, key)
        elif self.det.get("nom"):
            node_info_by_name(self.app, self.det["nom"])
        else:
            messagebox.showinfo("TiltoCore", "Module pas encore connu de TiltoCore (aucune annonce reçue).",
                                parent=self.win)

    def pos_value(self):
        """(lat, lon) du champ, None s'il est vide ; False s'il est illisible."""
        t = self.pos.get().strip()
        if not t:
            return None
        return parse_latlon(t) or False

    def generer_nom(self):
        """Générateur de nom selon le rôle choisi ; la commune proposée suit la position du champ, sinon celle du PC."""
        NomWindow(self.app, self.win, "compagnon" if self.role_def()[2] == "companion" else "repeteur", self.name.get().strip()
                  or self.det.get("nom") or "", self.name.set, self.pos_value() or ma_pos(self.app))

    def pc_pos(self):
        self.lbl_pos_src.configure(text="localisation du PC…")
        self.btn_pcpos.configure(state="disabled")

        def work():
            try:
                ll, err = pc_position(), None
            except Exception as e:
                ll, err = None, str(e)

            def done():
                self.btn_pcpos.configure(state="normal")
                if ll:
                    self.pos.set(f"{ll[0]:.6f}, {ll[1]:.6f}")
                    self.lbl_pos_src.configure(text="(position du PC : envoyée avec la configuration)")
                else:
                    self.lbl_pos_src.configure(text=f"position du PC indisponible : {err}")
            self.ui(done)
        threading.Thread(target=work, daemon=True).start()

    def open_map(self, kind):
        """Carte à la position du champ, sinon à celle du PC (pour choisir un lieu et copier ses coordonnées)."""
        def go(ll):
            lat, lon = f"{ll[0]:.6f}", f"{ll[1]:.6f}"
            webbrowser.open(f"https://www.openstreetmap.org/?mlat={lat}&mlon={lon}#map=16/{lat}/{lon}"
                            if kind == "osm" else f"https://www.google.com/maps?q={lat},{lon}")
        ll = self.pos_value()
        if ll:
            go(ll)
            return
        self.lbl_pos_src.configure(text="localisation du PC pour la carte…")

        def work():
            try:
                pll = pc_position()
            except Exception:
                pll = None

            def done():
                self.lbl_pos_src.configure(text="" if pll else "position du PC indisponible : carte générale")
                if pll:
                    go(pll)
                else:
                    webbrowser.open("https://www.openstreetmap.org/#map=8/50.5/4.7" if kind == "osm" else
                                    "https://www.google.com/maps/@50.5,4.7,8z")
            self.ui(done)
        threading.Thread(target=work, daemon=True).start()

    def pos_cmds_needed(self):
        """Position à envoyer : (lat, lon) si le champ diffère de ce qui a été lu sur le module, sinon None.
        Champ vide : la position du PC lue juste avant l'envoi, s'il y en a une."""
        ll = self.pos_value()
        if ll is None:
            return getattr(self, "_pc_ll", None)
        if not ll:
            return None
        old = parse_latlon(f"{self.det.get('lat', '')}, {self.det.get('lon', '')}") if self.det.get("lat") else None
        if old and abs(old[0] - ll[0]) < 1e-6 and abs(old[1] - ll[1]) < 1e-6:
            return None
        return ll

    # ------------------------------------------------------------ 4. configuration
    def send_config(self, pc_ll=None, asked=False):
        conf = self.role_def()[4]
        # champ position vide : on ajoute d'office la position du PC (lue d'abord, sans bloquer la fenêtre)
        if self.pos_value() is None and not asked:
            self.lbl_pos_src.configure(text="champ vide : localisation du PC pour la configuration…")
            self.btn_conf.configure(state="disabled")

            def work():
                try:
                    ll = pc_position()
                except Exception as e:
                    log.info("Position du PC : %s", e)
                    ll = None

                def done():
                    self.update_ui()
                    self.lbl_pos_src.configure(text="(position du PC ajoutée à la configuration)" if ll else
                                               "position du PC indisponible : pas de position envoyée")
                    self.send_config(pc_ll=ll, asked=True)
                self.ui(done)
            threading.Thread(target=work, daemon=True).start()
            return
        self._pc_ll = pc_ll
        if conf == "ble":
            return self.apply_ble()
        name = self.name.get().strip()
        if not name:
            messagebox.showwarning("TiltoCore", "Donne un nom au module.", parent=self.win)
            return
        if len(name.encode("utf-8")) > 31:
            messagebox.showwarning("TiltoCore", "Le nom est trop long (31 octets maximum).", parent=self.win)
            return
        if self.pos_value() is False:
            messagebox.showwarning("TiltoCore", "Position non comprise.\nFormat : 50.647040, 5.578620", parent=self.win)
            return
        port = self.port.get().split(" — ")[0].strip()
        p = {"name": name, "pwd": self.pwd.get().strip(), "pos": self.pos_cmds_needed(),
             "radio": [self.radio[k].get().strip() for k in ("freq", "bw", "sf", "cr")],
             "model": self.region_cmds() if conf == "cli" else [], "conf_cmds": self.conf_cmds(),
             "canaux": self.canaux_lignes()}
        if conf == "cli":
            cmds = []
            if name != (self.det.get("nom") or ""):
                cmds.append(f"set name {name}")
            if p["pwd"]:
                cmds.append(f"password {p['pwd']}")
            cmds.append(f"time {int(time.time())}")
            if p["pos"]:
                cmds += [f"set lat {p['pos'][0]:.6f}", f"set lon {p['pos'][1]:.6f}"]
            owner = self.owner.get().strip()
            if owner and owner != ((self.det.get("reglages") or {}).get("owner.info") or "").strip():
                cmds.append(f"set owner.info {owner}")
            p["conf_cmds"] = [c for c in p["conf_cmds"] if not re.match(r"set\s+owner\.info\s", c)] if owner \
                else p["conf_cmds"]
            if all(p["radio"]) and not any(re.match(r"set\s+radio\s", c) for c in p["conf_cmds"]):
                cmds.append("set radio {},{},{},{}".format(*p["radio"]))
            cmds += p["conf_cmds"] + modele_cmds(p["model"], self.region)
            warn = ""
            if not p["pwd"] and not self.det_is_cli():
                warn = ("\n\nATTENTION : aucun mot de passe admin indiqué ; un module neuf garde alors son mot de "
                        "passe par défaut.")
            warn += self.bande_alerte() + self.radio_legale(cmds)
            shown = [("password ••••" if c.startswith("password ") else c) for c in cmds]
            if not messagebox.askyesno("TiltoCore — configuration", f"Envoyer au module ({port}) ?\n\n"
                                       + "\n".join(shown) + "\n\nPuis redémarrage du module." + warn,
                                       parent=self.win, icon="warning" if warn else "question"):
                return
        elif not messagebox.askyesno("TiltoCore — configuration", f"Régler le compagnon USB ({port}) : nom "
                                     f"« {name} », heure" + "".join(f"\n{c}" for c in p["conf_cmds"])
                                     + (f"\n\nCanaux et contacts « {self.canaux.get()} » (rien n'est effacé) :\n"
                                        + self.lbl_canaux.cget("text") if p["canaux"] else "")
                                     + "\n\nContinuer ?" + self.bande_alerte() + self.radio_legale(p["conf_cmds"]),
                                     parent=self.win, icon="warning" if self.bande_alerte()
                                     or self.radio_legale(p["conf_cmds"]) else "question"):
            return
        self.busy = True
        self.update_ui()
        self.btn_det.configure(state="disabled")
        self.scroll_to(None, bottom=True)

        def work():
            ok = False
            try:
                self.say("\nEnvoi de la configuration…\n")
                if conf == "cli":
                    n_ok, n = self.send_cli(port, cmds, None)
                    self.say(f"{n_ok}/{n} réglages acceptés.\n", "ok" if n_ok == n else "warn")
                    garder_module_usb(self, port)
                else:
                    self.config_usb_companion(port, p)
                ok = True
            except Exception as e:
                log.exception("Configuration du module")
                self.say(f"\nÉchec de la configuration : {e}\n", "err")
            finally:
                def done():
                    self.busy = False
                    self.update_ui()
                    self.btn_det.configure(state="normal")
                    if ok:
                        self.write("\n✔ Configuration envoyée. Vérification du module dans quelques secondes…\n", "ok")
                        self._after_conf = True

                        def again():
                            time.sleep(8)
                            self.run_detect()
                        threading.Thread(target=again, daemon=True).start()
                self.ui(done)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------ lecture du bootloader (nRF52)
    def read_bootloader(self):
        if self.busy:
            return
        self.scroll_to(None, bottom=True)
        self.busy = True
        self.update_ui()
        threading.Thread(target=self.run_read_bl, daemon=True).start()

    def run_read_bl(self):
        try:
            drive = self.get_bootloader(self.det.get("port"), "Lecture du bootloader")
            with open(os.path.join(drive, "INFO_UF2.TXT"), encoding="utf-8", errors="replace") as fh:
                bi = bl_parse(fh.read())
            self.say(f"Bootloader : {bl_label(bi['type'], bi['ver'])}" +
                     (f" (modèle {bi['modele']})" if bi["modele"] else "") + "\n", "ok")
            keep = {"bl_type": bi["type"], "bl_ver": bi["ver"], "uf2_modele": bi["modele"]}
            self.show_banner("➜ Rien n'a été modifié. Appuie UNE fois sur RESET pour que le module redémarre "
                             "normalement : l'analyse sera refaite ensuite.")
            gone = self.wait_drive(False, 120)
            self.show_banner("")
            if gone:
                self.say("Module redémarré : nouvelle analyse dans quelques secondes…\n")
                time.sleep(6)
                self.ui(lambda: self.lbl_det.configure(text="Nouvelle analyse…"))
                self.run_detect(keep)
            else:
                self.ui(lambda: (self.det.update(keep), self.update_bilan()))
        except Exception as e:
            log.exception("Lecture du bootloader")
            self.say(f"Lecture du bootloader impossible : {e}\n", "err")
            self.show_banner("")
        finally:
            def fin():
                self.busy = False
                self.update_ui()
            self.ui(fin)

    # ------------------------------------------------------------ compagnon Bluetooth
    def apply_ble(self):
        if not self.app.connected:
            messagebox.showinfo("TiltoCore", "Connecte d'abord le nouveau module (Liaison compagnon… > Ajouter un "
                                "compagnon).", parent=self.win)
            return
        cur = (self.app.worker.mc.self_info or {}).get("name", "?") if self.app.worker.mc else "?"
        if fw_zeph(self.app.worker.fw_compagnon):
            messagebox.showinfo("TiltoCore", ZEPH_CONF, parent=self.win)
            return
        err = self.check_form()
        if err:
            messagebox.showwarning("TiltoCore", err, parent=self.win)
            return
        bil = bilan_canaux(self.app, self.canaux_lignes()) if self.canaux_lignes() else None
        if not messagebox.askyesno("TiltoCore", f"Régler le module connecté (« {cur} ») :\nnom « "
                                   f"{self.name.get().strip()} »" + (", radio " + " ".join(
                                       self.radio[k].get() for k in ("freq", "bw", "sf", "cr"))
                                       if self.radio["freq"].get() else "")
                                   + (f"\n\nCanaux et contacts « {self.canaux.get()} » (rien n'est effacé) :\n"
                                      + bilan_texte(bil) if bil else "") + "\n\nContinuer ?" + self.bande_alerte(
                                           (self.app.worker.mc.self_info or {}).get("radio_freq")
                                           if self.app.worker.mc else None) + self.radio_legale(self.conf_cmds()),
                                   parent=self.win):
            return
        wk = self.app.worker
        lines = [f"name {self.name.get().strip()}", "clock sync"]
        ll = self.pos_cmds_needed()
        if ll:
            lines.append(f"coords {ll[0]:.6f} {ll[1]:.6f}")
        conf_cmds = self.conf_cmds()
        if self.radio["freq"].get() and not self.conf_radio():
            lines.append("radio " + " ".join(self.radio[k].get().strip() for k in ("freq", "bw", "sf", "cr")))
        lines += conf_cmds

        async def seq():
            for ln in lines:
                r = await wk.console(ln)
                self.say(f"  {ln}  ->  {r}\n")
            if bil:
                for what, r in await installer_canaux(self.app, bil):
                    self.say(f"  {what}  ->  {r}\n", "warn" if r.startswith("Erreur") else None)
            self.say("Terminé.\n", "ok")
        wk.submit(seq())


def open_prepare(app):
    PrepareWindow.open(app)
