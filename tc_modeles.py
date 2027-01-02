"""TiltoCore — Module branché en USB (carte, firmware, réglages lus, sauvegarde) et modèles de configuration
(modeles_config.json, modeles_config_perso.json).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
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
MODELES_CONFIG_FILE = os.path.join(APP_DIR, "modeles_config.json")             # commun : remplacé par celui de GitHub
MODELES_CONFIG_PERSO_FILE = os.path.join(APP_DIR, "modeles_config_perso.json")  # à soi : jamais remplacé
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


def _duree(v, unite):
    n = float(v)
    if unite == "min" and n >= 60 and n % 60 == 0:
        n, unite = n / 60, "h"
    return f"{n:g} {unite}".replace(".", ",")


def conf_en_clair(cmds):
    """Un modèle de configuration (répéteur ou compagnon) expliqué en une ou deux phrases, sans les commandes."""
    v = {}
    for c in cmds or []:
        a = re.sub(r"^set\s+", "", str(c).strip()).split(None, 1)
        if len(a) == 2:
            v[a[0].lower()] = a[1].strip()
    if not v:
        return "Aucun réglage envoyé : le module garde les siens."
    out, vus = [], set()

    def prend(k):
        vus.add(k)
        return v.get(k)
    rd = cmds_radio(cmds)
    prend("radio")
    tx, duty, reg = prend("tx"), prend("dutycycle"), prend("region")
    p = []
    if rd:
        b = bande_freq(rd[0])
        p.append(f"radio sur {rd[0].replace('.', ',')} MHz" + (f" (bande {b})" if b else ""))
    if tx:
        p.append(f"puissance {tx} dBm")
    if duty:
        p.append(f"émission limitée à {duty} % du temps")
    if reg:
        p.append("région par défaut : " + nom_region(reg.lstrip("#")))
    if p:
        t = ", ".join(p)
        out.append(t[0].upper() + t[1:] + ".")
    try:
        pres, loin = float(prend("advert.interval") or 0), float(prend("flood.advert.interval") or 0)
    except ValueError:
        pres = loin = 0
    ann = ([f"à ses voisins toutes les {_duree(pres, 'min')}"] if pres else []) + (
        [f"à tout le réseau toutes les {_duree(loin, 'h')}"] if loin else [])
    if ann:
        out.append("Il s'annonce " + " et ".join(ann) + ".")
    if (prend("loop.detect") or "off") != "off":
        out.append("Il arrête les messages qui tournent en boucle.")
    if prend("guest.password"):
        out.append(f"Mot de passe invité : {v['guest.password']}.")
    n = len(set(v) - vus)
    if n:
        out.append(f"Plus {n} réglage{'s' if n > 1 else ''} technique{'s' if n > 1 else ''} conseillé{'s' if n > 1 else ''}.")
    return " ".join(out)


def nom_region(code):
    """« be » → « Belgique » ; le code lui-même s'il n'a pas de description."""
    return region_texte(code).split(" — ", 1)[-1]


def regions_en_clair(cmds):
    """Un modèle de région expliqué à un débutant, sans les commandes."""
    if not cmds:
        return "Rien n'est changé aux régions du module."
    oui, defaut, sans, limite = [], "", None, ""
    for c in cmds:
        a = str(c).split()
        if a[:2] == ["region", "allowf"] and len(a) > 2:
            if a[2] == "*":
                sans = True
            elif a[2] not in oui:
                oui.append(a[2])
        elif a[:2] == ["region", "denyf"] and len(a) > 2:
            if a[2] == "*":
                sans = False
            elif a[2] in oui:
                oui.remove(a[2])
        elif a[:2] == ["region", "default"] and len(a) > 2:
            defaut = a[2]
        elif a[:2] == ["set", "flood.max.unscoped"] and len(a) > 2:
            limite = a[2]
    out = ["Une région indique jusqu'où un message doit voyager. Le répéteur ne relaie que les messages des régions qu'il "
           "accepte : ça évite d'encombrer tout le réseau."]
    if oui:
        out.append("Ici, il relaie : " + ", ".join(nom_region(x) for x in oui) + ".")
    if sans is False:
        out.append("Les messages sans région ne sont pas relayés.")
    elif limite.isdigit() and int(limite) < 64:
        out.append(f"Les messages sans région sont relayés sur {limite} saut{'s' if int(limite) > 1 else ''} au maximum.")
    if defaut:
        out.append(f"Sa propre région : {nom_region(defaut)}.")
    return " ".join(out)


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
    names = [n for n in names if not mods[n].get("copie") or n == cur]       # une copie se choisit à la main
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


def noms_config_communs():
    """Noms des modèles de configuration communs (ni les miens, ni les copies de modules)."""
    try:
        return set(_lire_config(MODELES_CONFIG_FILE)) or set(CONFIG_INTEGRE)
    except Exception:
        return set(CONFIG_INTEGRE)


def modeles_config():
    """Modèles de configuration : communs (modeles_config.json, repris de GitHub s'il manque, sinon ceux du
    programme), les miens (modeles_config_perso.json, suffixe « (perso) »), puis les copies des modules extraits."""
    if not os.path.exists(MODELES_CONFIG_FILE):
        try:
            fetch_data_file("modeles_config.json")
        except Exception:
            pass
    out = {}
    try:
        out.update(_lire_config(MODELES_CONFIG_FILE))
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_config.json")
    if not out:
        out = dict(CONFIG_INTEGRE)
    try:
        out.update({f"{n} (perso)": m for n, m in _lire_config(MODELES_CONFIG_PERSO_FILE).items()})
    except FileNotFoundError:
        pass
    except Exception:
        log.exception("Lecture de modeles_config_perso.json")
    try:
        out.update(modeles_copies())
    except Exception:
        log.exception("Copies des modules extraits")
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
        with open(MODELES_CONFIG_FILE, "rb") as fh:
            same = fh.read() == raw
    except OSError:
        same = False
    if not same:
        ecrire_octets(MODELES_CONFIG_FILE, raw)
        log.info("modeles_config.json mis à jour depuis GitHub")
    return len(data["modeles"])


def save_config_perso(mods):
    ecrire_json(MODELES_CONFIG_PERSO_FILE, {
        "_info": "Mes modèles de configuration (TiltoCore ne remplace jamais ce fichier). Même format "
                 "que modeles_config.json.", "modeles": mods})


def _perso_config_raw():
    try:
        return _lire_config(MODELES_CONFIG_PERSO_FILE)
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
    Utilisée par « Installer un module », l'administration d'un répéteur et « Mon compagnon »."""
    if reuse_window(app, wkey):
        return
    d = tk.Toplevel(parent)
    register_window(app, wkey, d)
    d.title(f"Modèle de configuration — {CONF_TYPES.get(ctype, ctype)}")
    d.transient(parent)
    f = ttk.Frame(d, padding=10)
    f.pack(fill="both", expand=True)
    ttk.Label(f, wraplength=ech(480), justify="left", text=(
        ("Type répéteur / room server : commandes de la console du répéteur (set tx 22, set radio …), une par "
         "ligne, envoyées dans l'ordre avant le modèle de région." if ctype == "repeteur" else
         "Type compagnon : commandes de la console TiltoCore (radio 869.618 62.5 8 8, tx 22, coords …), une par "
         "ligne.") + " Les modèles communs viennent de GitHub (modeles_config.json) ; tes modifications "
        "s'enregistrent comme modèle perso (du même type)."
        + " « Copie de … » : réglages d'un module extrait.")).pack(anchor="w")
    top = ttk.Frame(f)
    top.pack(fill="x", pady=(6, 0))
    ttk.Label(top, text="Modèle :").pack(side="left")
    var = tk.StringVar()
    cb = ttk.Combobox(top, textvariable=var, state="readonly", width=40)
    cb.pack(side="left", padx=4)
    kind = ttk.Label(f, foreground="#888", wraplength=ech(480), justify="left")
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
        kind.configure(text="Aucune commande de configuration envoyée." if lab == "Aucun" else m["copie"] if m.get("copie") else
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
        if changed and lab != "Aucun" and not orig.get("copie"):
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

    def choisi(_e=None):
        """Modèle choisi à la main : une copie de compagnon présélectionne ses canaux ; en la quittant, le choix d'avant revient."""
        show(var.get())
        if canaux is None:
            return
        auto, avant = st.pop("auto", (None, None))
        if auto and canvar.get() == auto:
            canvar.set(avant)
        par = {}
        canaux_copies(par)
        lab = par.get((st["mods"].get(st["cur"]) or {}).get("module"))
        if lab and lab in ccb.cget("values"):
            st["auto"] = (lab, canvar.get())
            canvar.set(lab)
    cb.bind("<<ComboboxSelected>>", choisi)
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
