"""TiltoCore — Moteur : la liaison avec le compagnon (Bluetooth, USB), les messages, l'administration à distance,
la console et le serveur de commandes TCP. Tout tourne dans un fil à part (MeshWorker).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, config…) et des autres modules y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.13.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403
from bleak import BleakScanner
try:
    from bleak.exc import BleakBluetoothNotAvailableError
except Exception:
    BleakBluetoothNotAvailableError = None
from meshcore import MeshCore, EventType


NUS_UUID = "6e400001-b5a3-f393-e0a9-e50e24dcca9e"     # service série BLE des modules MeshCore
BT_MESSAGES = {
    "off": "Le Bluetooth du PC est désactivé : active-le dans Paramètres > Bluetooth et appareils." if IS_WIN
           else "Le Bluetooth du Mac est désactivé : active-le dans Réglages Système > Bluetooth." if IS_MAC
           else "Le Bluetooth du PC est désactivé : active-le (paramètres du bureau, ou « bluetoothctl power on »).",
    "absent": "Aucun adaptateur Bluetooth trouvé sur ce PC (ou il est désactivé dans le Gestionnaire "
              "de périphériques)." if IS_WIN else
              "Aucun adaptateur Bluetooth trouvé (ou service bluetooth arrêté : « sudo systemctl start bluetooth »).",
    "no_le": "L'adaptateur Bluetooth de ce PC ne gère pas le Bluetooth Low Energy (BLE) nécessaire "
             "aux compagnons MeshCore.",
    "denied": ("macOS refuse l'accès au Bluetooth : Réglages Système > Confidentialité et sécurité > Bluetooth, "
               "autorise TiltoCore (ou Terminal s'il est lancé depuis le Terminal), puis relance TiltoCore.")
              if IS_MAC else "Windows refuse l'accès au Bluetooth à TiltoCore (Paramètres > Confidentialité > Radios).",
}


async def bt_state():
    """État du Bluetooth du PC : "ok", "off", "absent", "no_le", "denied" ou "inconnu"."""
    if IS_LINUX:
        return await bt_state_linux()
    if not IS_WIN:
        return "ok"
    try:
        from winrt.windows.devices.bluetooth import BluetoothAdapter
        from winrt.windows.devices.radios import RadioState
    except Exception as e:
        log.info("État Bluetooth non vérifiable : %s", e)
        return "inconnu"
    try:
        adapter = await asyncio.wait_for(BluetoothAdapter.get_default_async(), timeout=5)
        if adapter is None:
            return "absent"
        if not adapter.is_low_energy_supported or not adapter.is_central_role_supported:
            return "no_le"
        radio = await asyncio.wait_for(adapter.get_radio_async(), timeout=5)
        if radio is None:
            return "absent"
        return "ok" if radio.state == RadioState.ON else "off"
    except Exception as e:
        log.info("État Bluetooth : %s", e)
        return "inconnu"


async def bt_state_linux():
    """Linux (BlueZ) : état de l'adaptateur par « bluetoothctl show »."""
    if not shutil.which("bluetoothctl"):
        return "inconnu"
    try:
        p = await asyncio.create_subprocess_exec("bluetoothctl", "show", stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=5)
        txt = out.decode("utf-8", "replace")
    except Exception as e:
        log.info("État Bluetooth (bluetoothctl) : %s", e)
        return "inconnu"
    if "No default controller" in txt or "Controller" not in txt:
        return "absent"
    m = re.search(r"Powered:\s*(yes|no)", txt)
    if m and m.group(1) == "no":
        return "off"
    return "ok"


async def bt_bonded_linux(address):
    """Linux : le module est-il déjà appairé (lié) dans BlueZ ? True / False / None (inconnu)."""
    if not shutil.which("bluetoothctl") or not re.fullmatch(r"([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", address or ""):
        return None
    try:
        p = await asyncio.create_subprocess_exec("bluetoothctl", "info", address, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=5)
        txt = out.decode("utf-8", "replace")
    except Exception:
        return None
    if "not available" in txt or "Device " not in txt:
        return False
    return bool(re.search(r"(Paired|Bonded):\s*yes", txt))


async def bt_oublier_linux(address):
    """Linux : oublie l'appairage de ce compagnon dans BlueZ (« bluetoothctl remove »)."""
    try:
        p = await asyncio.create_subprocess_exec("bluetoothctl", "remove", address, stdout=asyncio.subprocess.PIPE,
                                                 stderr=asyncio.subprocess.STDOUT)
        out, _ = await asyncio.wait_for(p.communicate(), timeout=10)
        log.info("Ancien appairage de %s oublié : %s", address, " ".join(out.decode("utf-8", "replace").split())[:120])
    except Exception as e:
        log.warning("Ancien appairage de %s pas oublié : %s (%s)", address, e, type(e).__name__)


REGLAGES_COMPAGNON = {
    "multiacks": "multiacks <0-255>", "acces-telemetrie": "acces-telemetrie <base> <position> <environnement>   (0, 1 ou 2)",
    "ajout-manuel": "ajout-manuel <oui|non>", "ajout-auto": "ajout-auto <0-31> [sauts 0-64]",
    "delais": "delais <rx_delay> <airtime_factor>   (en millièmes)"}


def reglage_compagnon(c, a):
    """Commande de console a (liste de mots) → appel à attendre sur c (mc.commands), ou None si elle est mal écrite.
    Sert à la console et à « Installer un module » par l'USB."""
    k, v = a[0].lower(), [x.lower() for x in a[1:]]
    if k in ("ajout-manuel", "partage"):
        if v not in (["oui"], ["non"]):
            return None
        return c.set_manual_add_contacts(v == ["oui"]) if k == "ajout-manuel" else c.set_advert_loc_policy(int(v == ["oui"]))
    if k not in REGLAGES_COMPAGNON or not v or not all(re.fullmatch(r"[0-9]{1,9}", x) for x in v):
        return None
    n = [int(x) for x in v]
    if k == "multiacks" and len(n) == 1 and n[0] <= 255:
        return c.set_multi_acks(n[0])
    if k == "ajout-auto" and len(n) <= 2 and n[0] <= 255 and (len(n) == 1 or n[1] <= 64) and hasattr(c, "set_autoadd_config"):
        return c.set_autoadd_config(*n)
    if k == "delais" and len(n) == 2:
        return c.set_tuning(*n)
    if k == "acces-telemetrie" and len(n) == 3 and max(n) <= 2:
        async def tout():
            r = None
            for f, x in zip((c.set_telemetry_mode_base, c.set_telemetry_mode_loc, c.set_telemetry_mode_env), n):
                r = await f(x)
                if r is None or r.type == EventType.ERROR:
                    break
            return r
        return tout()
    return None



# ---------------------------------------------------------------- appairage Bluetooth sous Windows
class _AuthLog(logging.Handler):
    """Repère dans le journal de la librairie meshcore un refus faute d'appairage (« Insufficient Authentication ») :
    elle ne le signale pas autrement."""
    def __init__(self):
        super().__init__(logging.WARNING)
        self.vu = False

    def emit(self, rec):
        try:
            if re.search(r"Insufficient (Authentication|Encryption|Authorization)", rec.getMessage(), re.I):
                self.vu = True
        except Exception:
            pass


AUTH_LOG = _AuthLog()
logging.getLogger("meshcore").addHandler(AUTH_LOG)


async def _win_ble_infos(address, random_addr=None):
    """(appareil, informations d'appairage) Windows de cette adresse, ou (None, None). L'appareil est à fermer."""
    from winrt.windows.devices.bluetooth import BluetoothAddressType, BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation
    n = int(address.replace(":", ""), 16)
    if random_addr is None:
        dev = await BluetoothLEDevice.from_bluetooth_address_async(n)
    else:
        typ = BluetoothAddressType.RANDOM if random_addr else BluetoothAddressType.PUBLIC
        f = getattr(BluetoothLEDevice, "from_bluetooth_address_with_bluetooth_address_type_async", None)
        dev = await (f or BluetoothLEDevice.from_bluetooth_address_async)(n, typ)
    if dev is None:
        return None, None
    # infos relues : celles de l'objet ne sont pas mises à jour après un appairage
    return dev, await DeviceInformation.create_from_id_async(dev.device_information.id)


async def win_ble_appaire_etat(address, random_addr=None):
    """Windows : ce compagnon est-il appairé ? True / False / None (inconnu)."""
    dev = None
    try:
        dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=8)
        return None if info is None else bool(info.pairing.is_paired)
    except Exception as e:
        log.info("Appairage Windows non vérifiable : %s (%s)", e, type(e).__name__)
        return None
    finally:
        if dev is not None:
            dev.close()


async def win_ble_appairer(address, pin, random_addr=None):
    """Windows : appaire le compagnon avec son code PIN, sans passer par les Paramètres. Un ancien appairage (module
    reflashé…) est d'abord oublié. Renvoie (réussi, explication)."""
    dev = None
    try:
        from winrt.windows.devices.enumeration import (DevicePairingKinds, DevicePairingProtectionLevel,
                                                       DevicePairingResultStatus)
        dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=15)
        if info is None:
            return False, "Windows ne voit plus ce compagnon (éteint, trop loin, ou déjà connecté à un téléphone)."
        if info.pairing.is_paired:
            log.info("Ancien appairage Windows de %s oublié", address)
            await asyncio.wait_for(info.pairing.unpair_async(), timeout=15)
            dev.close()
            await asyncio.sleep(1)
            dev, info = await asyncio.wait_for(_win_ble_infos(address, random_addr), timeout=15)
            if info is None:
                return False, "Windows ne voit plus ce compagnon : réessaie."
        custom = info.pairing.custom

        def handler(_sender, args):              # appelé par Windows, dans un autre fil
            try:
                if args.pairing_kind == DevicePairingKinds.PROVIDE_PIN:
                    try:
                        args.accept(pin)
                    except TypeError:            # anciennes versions de la librairie
                        args.accept_with_pin(pin)
                else:
                    args.accept()
            except Exception:
                log.exception("Réponse à la demande d'appairage")
        token = custom.add_pairing_requested(handler)
        try:
            args = (DevicePairingKinds.PROVIDE_PIN, DevicePairingProtectionLevel.ENCRYPTION_AND_AUTHENTICATION)
            r = await asyncio.wait_for(custom.pair_with_protection_level_async(*args), timeout=45)
        finally:
            custom.remove_pairing_requested(token)
        st = r.status
        log.info("Appairage Windows de %s : %s", address, getattr(st, "name", st))
        S = DevicePairingResultStatus
        if st in (S.PAIRED, S.ALREADY_PAIRED):
            return True, ""
        if st in (S.AUTHENTICATION_FAILURE, S.AUTHENTICATION_TIMEOUT, S.INVALID_CEREMONY_DATA, S.NOT_PAIRED):
            return False, "Code PIN refusé."
        return False, (f"Windows n'a pas pu faire l'appairage ({getattr(st, 'name', st)}). Si ça se répète : Paramètres "
                       "Windows > Bluetooth > Ajouter un appareil.")
    except asyncio.TimeoutError:
        return False, "Pas de réponse du compagnon pendant l'appairage."
    except Exception as e:
        log.exception("Appairage Windows")
        return False, f"L'appairage a échoué ({e or type(e).__name__})."
    finally:
        if dev is not None:
            try:
                dev.close()
            except Exception:
                pass


def bt_code_from_error(exc):
    """Traduit une erreur de bleak « Bluetooth indisponible » en code d'état."""
    if BleakBluetoothNotAvailableError is None or not isinstance(exc, BleakBluetoothNotAvailableError):
        return None
    name = getattr(getattr(exc, "reason", None), "name", "")
    return {"NO_BLUETOOTH": "absent", "NO_BLE_CENTRAL_ROLE": "no_le", "POWERED_OFF": "off",
            "DENIED_BY_USER": "denied"}.get(name, "off")


class MeshWorker:
    """Fait tourner la boucle asyncio + meshcore dans un thread séparé."""

    def __init__(self, ui_queue, store):
        self.ui = ui_queue
        self.store = store
        self.loop = asyncio.new_event_loop()
        self.mc = None
        self.max_channels = 8
        self.want = False
        self.target = None
        self.wake = None
        self.supervisor_task = None
        self.cfg = None                 # configuration de l'application (régions par canal…)
        self.ecart_heure = {}           # clé d'un répéteur -> écart de son horloge avec le PC à la connexion (s)
        self.poll_task = None
        self.poll_minutes = 10
        self.refus_lien = {}         # Linux : adresse -> connexions de suite coupées aussitôt (appairage périmé ?)
        self.a_desappairer = None    # Linux : adresse dont l'ancien appairage est à oublier avant la connexion
        self.retry_soon = False
        self.fetch_lock = asyncio.Lock()
        self.macros = Macros(self)
        self.nb = Neighbours()
        self.scan = ChannelScanner()
        self.obs = MqttObserver(self)
        self.radio = RadioLog(self)
        self.channels = []
        self.default_scope = None
        self.fw_compagnon = ""                 # version du firmware annoncée à la connexion
        self.essai = None                      # essai de connexion en cours (tâche)
        self.essais_rapides = 0                # essais rapprochés restants après une coupure
        self.coupure = None                    # moment de la dernière coupure non demandée
        self.pins = {}                         # Windows : code PIN tapé, pour un seul essai (jamais enregistré)
        self.adresses_random = {}              # adresse Bluetooth -> adresse « random » (nRF52) ou publique (ESP32)
        self.my_name = "?"
        self.tcp_password = ""
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def _run(self):
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    def submit(self, coro):
        return asyncio.run_coroutine_threadsafe(coro, self.loop)

    def post(self, kind, **data):
        self.ui.put((kind, data))

    # ------------------------------------------------------------------ BLE
    async def ble_scan(self):
        usb = self.__dict__.pop("_usb_found", [])         # ports USB trouvés par scan_all
        st = await bt_state()
        if st in BT_MESSAGES:
            log.info("Recherche impossible : Bluetooth %s", st)
            self.post("status", text="Bluetooth indisponible — " + BT_MESSAGES[st].split(" :")[0].split(" (")[0])
            self.post("error", text=BT_MESSAGES[st])
            self.post("scan", found=usb or None)
            return
        self.post("status", text="Recherche des compagnons Bluetooth (8 s)…")
        found = []
        try:
            for essai in range(6):
                try:
                    res = await BleakScanner.discover(timeout=8.0, return_adv=True)
                    break
                except Exception as e:
                    # BlueZ (Linux) : une connexion ou une recherche se termine encore
                    if "InProgress" not in str(e) or essai == 5:
                        raise
                    log.info("Recherche : Bluetooth encore occupé, nouvel essai dans 2 s")
                    self.post("status", text="Bluetooth encore occupé — la recherche démarre dans un instant…")
                    await asyncio.sleep(2)
            for addr, (dev, adv) in res.items():
                name = adv.local_name or dev.name or ""
                uuids = [u.lower() for u in (adv.service_uuids or [])]
                log.info("Scan: %s %r rssi=%s uuids=%s", addr, name, adv.rssi, uuids)
                if IS_WIN:                 # type d'adresse, utile pour l'appairage
                    brut = getattr(dev.details, "adv", None) or getattr(dev.details, "scan", None)
                    typ = getattr(brut, "bluetooth_address_type", None)
                    if typ is not None and int(typ) in (0, 1):
                        self.adresses_random[addr] = int(typ) == 1
                if "meshcore" in name.lower():
                    kind = "meshcore"
                elif NUS_UUID in uuids:
                    kind = "uart"          # service série Bluetooth utilisé par MeshCore (nom non standard)
                elif name.upper().startswith("ESP32") or name.upper().startswith("NRF"):
                    kind = "puce"          # nom par défaut de la puce : module au nom Bluetooth non réglé ?
                else:
                    kind = "autre"
                found.append({"adresse": addr, "nom": name, "rssi": adv.rssi, "type": kind})
        except Exception as e:
            code = bt_code_from_error(e)
            if code:
                log.info("Scan : Bluetooth %s (%s)", code, e)
                self.post("error", text=BT_MESSAGES[code])
            else:
                log.exception("Scan")
                self.post("error", text=f"Erreur pendant la recherche Bluetooth : {e}")
            self.post("scan", found=usb or None)
            return
        self.post("scan", found=found + usb)
        n = sum(1 for f in found if f["type"] != "autre")
        self.post("status", text=f"{n} compagnon(s) MeshCore possible(s) trouvé(s)")

    async def usb_scan(self):
        """Ports série USB (modules MeshCore branchés au PC, firmware compagnon USB)."""
        found = []
        try:
            from serial.tools import list_ports
            for pinfo in list_ports.comports():
                if pinfo.vid is None and not IS_MAC:          # ports non USB (série intégrée, Bluetooth…)
                    continue
                if IS_MAC and not pinfo.device.startswith("/dev/cu."):
                    continue
                desc = pinfo.description if pinfo.description and pinfo.description != "n/a" else pinfo.device
                found.append({"adresse": "serial:" + pinfo.device, "nom": f"USB {pinfo.device} — {desc}",
                              "rssi": None, "type": "usb"})
        except Exception as e:
            log.info("Liste des ports USB : %s", e)
        return found

    async def scan_all(self):
        """« Ajouter un module » : modules Bluetooth à portée + ports USB. La liaison en cours est arrêtée d'abord :
        sinon la reconnexion automatique occupe le Bluetooth et la recherche ne trouve rien."""
        if self.want or self.is_connected():
            await self.stop_auto()
            await asyncio.sleep(1)
        usb = await self.usb_scan()
        self._usb_found = usb
        await self.ble_scan()

    # ------------------------------------------------ reconnexion automatique
    RETRY_SECONDS = 60
    RETRY_FAST = 5              # après une coupure : essais rapprochés, toutes les 5 s...
    RETRY_FAST_N = 6            # ... 6 fois, puis toutes les minutes

    def is_connected(self):
        if self.mc is None:
            return False
        try:
            ic = self.mc.is_connected
            return bool(ic() if callable(ic) else ic)
        except Exception:
            return False

    async def start_auto(self, target):
        """Active la connexion automatique vers `target` (adresse BLE)."""
        log.info("Connexion demandée (reconnexion automatique activée)")
        self.target = target
        self.want = True
        self.coupure = None
        self.essais_rapides = self.RETRY_FAST_N
        if self.wake is None:
            self.wake = asyncio.Event()
        if self.supervisor_task is None or self.supervisor_task.done():
            self.supervisor_task = asyncio.ensure_future(self._supervisor())
        if self.poll_task is None or self.poll_task.done():
            self.poll_task = asyncio.ensure_future(self._poll_loop())
        self.wake.set()
        self.post("auto", on=True)

    async def stop_auto(self):
        log.info("Déconnexion demandée (reconnexion automatique arrêtée)")
        self.want = False
        self.nb.save(force=True)
        self.radio.save(force=True)
        if self.essai is not None and not self.essai.done():
            # un essai en cours garderait le Bluetooth occupé (jusqu'à 90 s) : on l'interrompt
            self.essai.cancel()
            await asyncio.wait({self.essai}, timeout=12)
        await self.obs.stop()
        if self.wake:
            self.wake.set()
        await self._close_mc()
        if self.want:          # « Connecter » recliqué pendant la déconnexion : ne pas écraser l'état
            return
        self.post("auto", on=False)
        self.post("link", up=False)
        self.post("status", text="Déconnecté (reconnexion automatique arrêtée)")

    async def _supervisor(self):
        last_bt = "ok"
        while True:
            delay = self.RETRY_SECONDS
            if self.want and self.target and not self.is_connected():
                st = "ok" if str(self.target).startswith("serial:") else await bt_state()
                if st in BT_MESSAGES:
                    # Bluetooth coupé : on surveille toutes les 5 s pour reconnecter dès son retour
                    if st != last_bt:
                        log.info("Bluetooth du PC : %s", st)
                        if st == "off":
                            self.post("notify", title="TiltoCore", text="Bluetooth du PC désactivé : "
                                      "reconnexion automatique dès qu'il sera réactivé.")
                    self.post("status", text="Bluetooth du PC indisponible — "
                                             "reconnexion automatique dès qu'il sera réactivé")
                    delay = 5
                else:
                    if last_bt in BT_MESSAGES:
                        log.info("Bluetooth du PC de nouveau disponible")
                    self.retry_soon = False
                    self.essais_rapides = max(0, self.essais_rapides - 1)
                    self.essai = asyncio.ensure_future(self._try_connect(self.target))
                    await asyncio.wait({self.essai})       # stop_auto peut l'interrompre
                    ok = False
                    if self.essai.cancelled():
                        log.info("Essai de connexion interrompu")
                    elif self.essai.exception() is not None:
                        log.error("Essai de connexion", exc_info=self.essai.exception())
                    else:
                        ok = self.essai.result()
                    if self.retry_soon and self.want:
                        delay = 5
                    elif not ok and self.want and self.coupure is not None and self.essais_rapides:
                        delay = self.RETRY_FAST
                        self.post("status", text=f"Connexion perdue — nouvel essai dans {delay} s")
                    elif not ok and self.want:
                        nxt = datetime.datetime.now() + datetime.timedelta(seconds=self.RETRY_SECONDS)
                        self.post("status", text=f"Compagnon occupé (téléphone connecté ?) ou hors de portée — "
                                                 f"nouvel essai à {nxt:%H:%M:%S}")
                last_bt = st
            self.wake.clear()
            try:
                await asyncio.wait_for(self.wake.wait(), timeout=delay)
            except asyncio.TimeoutError:
                pass

    async def drain(self, why):
        """Récupère tous les messages en attente dans la file du module."""
        if not self.is_connected():
            return 0
        async with self.fetch_lock:
            mc = self.mc
            task = getattr(mc, "_auto_fetch_task", None)
            if task is not None and not task.done():
                return 0          # la récupération sur notification est déjà en cours
            n = 0
            for _ in range(500):
                try:
                    r = await asyncio.wait_for(mc.commands.get_msg(timeout=5), timeout=8)
                except Exception as e:
                    log.warning("Lecture de la file (%s) : %s", why, e)
                    break
                if r is None or r.type in (EventType.NO_MORE_MSGS, EventType.ERROR):
                    break
                n += 1
                await asyncio.sleep(0.1)
        if n:
            log.info("%s : %d message(s) récupéré(s) dans la file du module", why, n)
        else:
            log.info("%s : file du module vide", why)
        return n

    async def _poll_loop(self):
        """Filet de sécurité si une notification du module a été manquée."""
        while True:
            minutes = self.poll_minutes or 0
            await asyncio.sleep(max(minutes * 60, 5) if minutes > 0 else 60)
            if minutes > 0 and self.want and self.is_connected():
                try:
                    await self.drain("Vérification périodique")
                except Exception:
                    log.exception("Vérification périodique")

    async def cleanup(self, cfg):
        """Nettoyage des archives selon les réglages. Renvoie un résumé."""
        now = datetime.datetime.now()

        def cut(key):
            try:
                j = float(cfg.get(key) or 0)
            except (TypeError, ValueError):
                j = 0
            return now - datetime.timedelta(days=j) if j > 0 else None

        def run():
            res = []
            self.radio.set_max(cfg.get("arch_radio_max", RadioLog.MAX))
            c = cut("arch_radio_jours")
            if c:
                n = self.radio.purge(c)
                if n:
                    res.append(f"{n} paquet(s) radio")
            self.radio.save(force=True)
            c = cut("arch_historique_jours")
            if c:
                n = self.store.purge(c)
                if n:
                    res.append(f"{n} message(s) de l'historique")
            n = self.nb.purge_directs()
            if n:
                res.append(f"{n} voisin(s) direct(s)")
            c = cut("arch_voisins_jours")
            if c:
                try:
                    n = self.nb.purge(c)
                except Exception:
                    log.exception("Nettoyage des nœuds entendus : rien effacé")
                    n = 0
                if n:
                    res.append(f"{n} nœud(s)")
            c = cut("arch_detectes_jours")
            if c:
                n = self.scan.purge(c)
                if n:
                    res.append(f"{n} canal(aux) détecté(s)")
            return res
        res = await asyncio.to_thread(run)
        txt = ("effacé : " + ", ".join(res)) if res else "rien à effacer"
        log.info("Nettoyage des archives : %s", txt)
        self.post("archives_done", text=txt, changed=bool(res))
        return txt

    def _on_rx_log(self, event):
        try:
            rec = self.radio.add(event.payload or {})
            if rec:
                self.post("radio", rec=rec)
        except Exception:
            log.exception("Journal radio")
        try:
            self.nb.on_rx(event.payload or {})
        except Exception:
            log.exception("Paquet radio")
        try:
            self.obs.on_rx(event.payload or {})
        except Exception:
            log.exception("Observateur MQTT")
        try:
            if self.scan.on_rx(event.payload or {}):
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")

    def _on_new_contact(self, event):
        try:
            self.nb.on_contact(event.payload or {})
        except Exception:
            log.exception("Nouveau contact")

    async def read_contacts(self):
        """Lit la liste des contacts du module (nœuds connus)."""
        if not self.is_connected():
            return 0
        try:
            r = await asyncio.wait_for(self.mc.commands.get_contacts(), timeout=30)
        except Exception as e:
            log.warning("Lecture des contacts : %s", e)
            return 0
        if r is None or r.type == EventType.ERROR:
            return 0
        contacts = r.payload or {}
        for c in contacts.values():
            self.nb.on_contact(c)
        self.nb.save(force=True)
        log.info("%d contact(s) lus dans le module", len(contacts))
        self.post("nb_update")
        return len(contacts)

    async def _close_mc(self):
        mc, self.mc = self.mc, None
        if mc:
            try:
                await mc.stop_auto_message_fetching()
            except Exception:
                pass
            try:
                await asyncio.wait_for(mc.disconnect(), timeout=10)
            except Exception:
                pass

    def _on_disconnected(self, event):
        if self.obs.client:
            asyncio.ensure_future(self.obs.stop())
            self.obs.set_state("en attente du compagnon")
        log.info("Déconnexion : %s", getattr(event, "payload", None))
        self.post("link", up=False)
        if self.want:
            self.post("status", text=f"Connexion perdue — nouvel essai dans {self.RETRY_FAST} s")
            if (getattr(event, "payload", None) or {}).get("reason") != "manual_disconnect":
                self.coupure = time.monotonic()
                self.essais_rapides = self.RETRY_FAST_N
                asyncio.get_running_loop().call_later(self.RETRY_FAST, self._essai_rapide)

    def _essai_rapide(self):
        """Quelques secondes après une coupure : réveille la reconnexion sans attendre la minute."""
        if self.want and self.wake and not self.is_connected():
            self.wake.set()

    async def bilan_coupure(self):
        """Après une coupure non demandée : note dans le journal si le compagnon a redémarré entre-temps (batterie,
        plantage) ou si seul le lien Bluetooth était tombé."""
        t0, self.coupure = self.coupure, None
        if t0 is None:
            return
        absent = time.monotonic() - t0
        await asyncio.sleep(4)                    # laisse finir les lectures de la connexion
        try:
            core = await self._q(self.mc.commands.get_stats_core()) or {}
        except Exception:
            core = {}
        if "uptime_secs" not in core:
            log.info("Reconnecté après une coupure de %d s", absent)
            return
        up, mv = int(core["uptime_secs"]), core.get("battery_mv")
        # allumé depuis moins longtemps que le début de la coupure : il a redémarré
        redem = up < time.monotonic() - t0 + 5
        log.info("Reconnecté après une coupure de %d s : %s (allumé depuis %d s, batterie %s mV)", absent,
                 "LE COMPAGNON A REDÉMARRÉ" if redem else "lien perdu, le compagnon n'a pas redémarré", up, mv)
        if redem:
            self.post("status", text="Reconnecté — le compagnon avait redémarré (batterie, câble ?)")

    async def switch_module(self, info, address):
        """Données par module : charge le dossier modules/<id> du module qui vient de se connecter
        (le crée si besoin ; y déplace les anciennes données la première fois)."""
        pub = (info.get("public_key") or "").lower()
        if not pub:
            return
        name = info.get("name", "")
        mid, path = module_dir_for(pub)
        liaison = {"adresse": address, "appareil": (self.cfg or {}).get("appareil", "") or address}
        expect, self.expect_mid = getattr(self, "expect_mid", None), None
        if expect and expect != mid:
            # la liaison mémorisée pour le profil « expect » mène à un autre module : on l'oublie
            forget_liaison(expect, address)
            if (self.cfg or {}).get("adresse") == address:
                self.cfg["adresse"] = ""
                save_config(self.cfg)
            other = read_module_json(path).get("nom") or name or mid
            log.warning("Liaison %s du profil %s : c'est le module %s (%s) qui répond — liaison oubliée",
                        address, expect, name, mid)
            raise WrongModule(f"La liaison mémorisée pour ce profil ({address}) mène au compagnon {other} "
                              f"[{mid}], pas à celui-ci : elle est oubliée. Utilise « Ajouter un compagnon… » "
                              f"pour retrouver le bon.")
        forget_liaison_ailleurs(mid, address)      # une même liaison ne peut appartenir qu'à un profil
        if os.path.normcase(path) == os.path.normcase(DATA_DIR):
            if MODULE_INFO.get("connexion") != liaison:
                MODULE_INFO["connexion"] = liaison
                save_config(self.cfg)
            nu = self.cfg.setdefault("noms_utilises", [])
            if MODULE_INFO.get("nom") != name or (name and name not in nu):   # le module a changé de nom
                MODULE_INFO["nom"] = name
                if name and name not in nu:
                    nu.append(name)
                save_config(self.cfg)
            return
        cfg = self.cfg
        # 1. enregistrer les données du module précédent
        self.nb.save(force=True)
        self.scan.save(force=True)
        self.radio.save(force=True)
        save_config(cfg)
        # 2. anciennes données (à la racine) : elles vont au module qui était utilisé avant la mise à jour
        migrate = (legacy_data_present() and not os.path.isdir(path)
                   and address == cfg.get("donnees_anciennes_adresse", cfg.get("adresse")))
        os.makedirs(path, exist_ok=True)
        if migrate:
            moved = []
            for f in ("historique",) + LEGACY_FILES:
                src = os.path.join(APP_DIR, f)
                if os.path.exists(src):
                    shutil.move(src, os.path.join(path, f))
                    moved.append(f)
            log.info("Données existantes déplacées dans modules\\%s : %s", mid, ", ".join(moved))
        # 3. réglages du module : ceux de son module.json, sinon (migration) les réglages actuels
        mj = read_module_json(path)
        if migrate:
            reglages = cfg.get("donnees_anciennes_reglages") or {k: cfg.get(k) for k in MODULE_KEYS if k in cfg}
        else:
            reglages = secrets_fichier(mj.get("reglages", {}), tc_commun.debrouiller)
        for k in MODULE_KEYS:
            v = reglages.get(k, DEFAULT_CONFIG.get(k))
            cfg[k] = json.loads(json.dumps(v)) if v is not None else None
            if v is None:
                cfg.pop(k, None)
        set_data_dir(path)
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": name, "cle": pub, "connexion": liaison})
        cfg["module_courant"] = mid
        if migrate:
            cfg.pop("donnees_anciennes_adresse", None)
            cfg.pop("donnees_anciennes_reglages", None)
        if not isinstance(cfg.get("lus"), dict):
            cfg["lus"] = {}
        if name and name not in cfg.setdefault("noms_utilises", []):
            cfg["noms_utilises"].append(name)
        save_config(cfg)
        self._reload_module_data(mid, name, pub, " (anciennes données reprises)" if migrate else "")

    def _reload_module_data(self, mid, name, pub, note="", view=False):
        """4. recharger les données du module dont le dossier vient d'être choisi."""
        store = Store(LOG_DIR)
        store.load(name)
        self.store = store
        self.nb = Neighbours(self.cfg.get("hash_octets", 2))
        self.scan = ChannelScanner()
        self.scan.refused = set(self.cfg.get("canaux_refuses", []))
        self.radio = RadioLog(self)
        log.info("Module %s (%s) : données de modules\\%s%s%s", name, (pub or "")[:8], mid, note,
                 " — consultation (non connecté)" if view else "")
        self.post("module_switched", store=store, mid=mid, name=name, view=view)

    async def view_module(self, mid):
        """Consultation sans connexion : charge les données d'un autre profil (modules/<mid>) pour relire
        ses messages. Refusé si un module est connecté (ses données doivent rester les siennes)."""
        if self.is_connected():                   # pendant une recherche (module introuvable) : permis
            self.post("status", text="Déconnecte d'abord le compagnon pour consulter un autre profil.")
            return
        path = os.path.join(MODULES_DIR, mid)
        if not os.path.isdir(path):
            return
        if os.path.normcase(path) == os.path.normcase(DATA_DIR):
            self.post("module_switched", store=self.store, mid=mid, name=MODULE_INFO.get("nom", ""), view=True)
            return
        cfg = self.cfg
        self.nb.save(force=True)                  # données du profil affiché jusqu'ici
        self.scan.save(force=True)
        self.radio.save(force=True)
        save_config(cfg)
        mj = read_module_json(path)
        reglages = secrets_fichier(mj.get("reglages", {}), tc_commun.debrouiller)
        for k in MODULE_KEYS:
            v = reglages.get(k, DEFAULT_CONFIG.get(k))
            cfg[k] = json.loads(json.dumps(v)) if v is not None else None
            if v is None:
                cfg.pop(k, None)
        if not isinstance(cfg.get("lus"), dict):
            cfg["lus"] = {}
        set_data_dir(path)
        name, pub = mj.get("nom", "") or mid, mj.get("cle", "")
        MODULE_INFO.clear()
        MODULE_INFO.update({"id": mid, "nom": name, "cle": pub})
        if mj.get("connexion"):
            MODULE_INFO["connexion"] = mj["connexion"]
        cfg["module_courant"] = mid
        save_config(cfg)
        self._reload_module_data(mid, name, pub, view=True)

    async def _try_connect(self, target):
        await self._close_mc()
        if str(target).startswith("serial:"):
            return await self._try_connect_serial(target)
        pin = (str((self.cfg or {}).get("pin_ble") or "").strip() or None) if IS_LINUX else None
        if IS_LINUX and not pin:
            # Linux : un module MeshCore demande un code PIN au premier appairage. Sans PIN, BlueZ ouvre
            # la fenêtre du bureau pendant la connexion et le lien tombe : on demande le PIN ici d'abord.
            bonded = await bt_bonded_linux(target)
            log.info("Module %s déjà appairé dans BlueZ : %s", target, bonded)
            if bonded is False:
                self.want = False
                self.post("auto", on=False)
                self.post("need_pin", target=target)
                return False
        if IS_WIN and not await self._appairage_windows(target):
            return False
        if IS_LINUX and self.a_desappairer == target:
            self.a_desappairer = None
            await bt_oublier_linux(target)
        self.post("status", text=f"Connexion à {target}…")
        AUTH_LOG.vu = False
        log.info("Connexion à %r%s", target, " (appairage avec code PIN)" if pin else "")
        try:
            mc = await asyncio.wait_for(
                MeshCore.create_ble(target, auto_reconnect=False, pin=pin),
                timeout=90 if pin else 40)
        except asyncio.TimeoutError:
            log.warning("Délai de connexion dépassé")
            if IS_LINUX and self.essais_rapides:  # quelques essais rapprochés, puis toutes les minutes
                self.retry_soon = True
            return False
        except Exception as e:
            log.warning("Connexion impossible : %s (%s)", e, type(e).__name__)
            if IS_MAC and any(x in str(e).lower() for x in ("removed pairing", "encryption is insufficient",
                                                            "authentication is insufficient")):
                # macOS ne laisse pas un programme oublier un appairage : c'est à faire dans ses réglages
                self.want = False
                self.post("auto", on=False)
                self.post("error", text="L'ancien appairage de ce compagnon n'est plus valable (firmware réinstallé ou PIN changé). "
                                        "Réglages du Mac > Bluetooth : « Oublier cet appareil », puis reconnecte-le ici.")
                return False
            coupe = "failed to discover services" in str(e) and "disconnected" in str(e)
            self.refus_lien[target] = self.refus_lien.get(target, 0) + 1 if coupe else 0
            if IS_LINUX and self.refus_lien[target] >= 4 and self.want and await bt_bonded_linux(target):
                # il est à portée, accepte le lien puis coupe à chaque fois : l'appairage gardé par ce PC n'est plus valable
                self.refus_lien[target] = 0
                self._demander_pin(target, "Le compagnon coupe la connexion à chaque essai : son ancien appairage avec ce PC n'est "
                                           "sans doute plus valable (firmware réinstallé, compagnon effacé ou PIN changé).\n\n"
                                           "Avec le code PIN, TiltoCore oublie cet ancien appairage et en refait un.", perime=True)
                return False
            if IS_LINUX and ("pair" in str(e).lower() or "auth" in str(e).lower()
                             or type(e).__name__ == "BlePairingError"):
                if await bt_bonded_linux(target) is False:     # autre compagnon, autre PIN : on le redemande ici
                    self._demander_pin(target, "Appairage refusé : code PIN incorrect, ou demande annulée.")
                else:
                    self.post("error", text="Appairage Bluetooth refusé : vérifie le code PIN du compagnon "
                                            "(Réglages > MeshCore > Code PIN Bluetooth).")
            elif IS_LINUX and self.essais_rapides:
                self.retry_soon = True             # souvent : appairage du bureau qui vient de finir
            return False
        self.refus_lien.pop(target, None)
        if mc is None:
            log.warning("Module introuvable ou pas de réponse")
            if IS_WIN and AUTH_LOG.vu:           # le compagnon répond, mais refuse : appairage absent ou périmé
                self._demander_pin(target, "Le compagnon refuse la connexion : il n'est pas (ou plus) appairé avec ce PC.")
            return False
        if not self.want:            # arrêt demandé pendant la connexion
            try:
                await mc.disconnect()
            except Exception:
                pass
            return False
        return await self._after_connect(mc, target)

    def _demander_pin(self, target, motif="", perime=False):
        """Arrête les essais et demande le code PIN dans TiltoCore."""
        self.want = False
        self.post("auto", on=False)
        self.post("need_pin", target=target, motif=motif, perime=perime)

    async def _appairage_windows(self, target):
        """Avant une connexion Bluetooth sous Windows : appaire avec le code PIN qu'on vient de taper, ou le demande pour
        un compagnon jamais utilisé et pas encore appairé. False : ne pas se connecter maintenant."""
        rnd = self.adresses_random.get(target)
        pin = self.pins.pop(target, None)
        if pin:
            self.post("status", text=f"Appairage Bluetooth de {target}…")
            ok, txt = await win_ble_appairer(target, pin, rnd)
            if not ok:
                self._demander_pin(target, txt)
            return ok and self.want
        if await win_ble_appaire_etat(target, rnd) is False:
            connu = any(((read_module_json(os.path.join(MODULES_DIR, p["id"])).get("connexion") or {}).get("adresse")
                         == target) for p in list_module_profiles())
            log.info("Compagnon %s pas appairé dans Windows (%s)", target, "déjà utilisé" if connu else "nouveau")
            if not connu:
                self._demander_pin(target)
                return False
        return True

    async def _after_connect(self, mc, target):
        """Suite commune après ouverture du lien (Bluetooth ou USB)."""
        self.mc = mc
        try:
            await self.switch_module(mc.self_info or {}, target)
        except WrongModule as e:
            # liaison choisie pour un profil, mais c'est un AUTRE module qui a répondu : on n'y bascule pas
            self.mc = None
            try:
                await mc.disconnect()
            except Exception:
                pass
            self.want = False
            self.post("auto", on=False)
            self.post("link", up=False)
            self.post("liaison_wrong", text=str(e))
            return False
        except Exception:
            log.exception("Changement du dossier de données du module")

        mc.subscribe(EventType.CHANNEL_MSG_RECV, self._on_chan_msg)
        mc.subscribe(EventType.CONTACT_MSG_RECV, self._on_priv_msg)
        mc.subscribe(EventType.DISCONNECTED, self._on_disconnected)
        mc.subscribe(EventType.RX_LOG_DATA, self._on_rx_log)
        try:
            mc.set_decrypt_channel_logs(True)      # permet de retrouver le chemin des messages
        except Exception as e:
            log.info("Chemin des messages non disponible : %s", e)
        mc.subscribe(EventType.NEW_CONTACT, self._on_new_contact)

        name = (mc.self_info or {}).get("name", "?")
        self.my_name = name
        self.fw_compagnon = ""
        try:
            r = await mc.commands.send_device_query()
            if r.type != EventType.ERROR:
                self.max_channels = int(r.payload.get("max_channels", 8) or 8)
                self.fw_compagnon = str(r.payload.get("ver") or "")
                log.info("Firmware du compagnon : %s, modèle %s", fw_label(self.fw_compagnon), r.payload.get("model"))
        except Exception:
            pass

        try:
            fn = getattr(mc.commands, "get_default_flood_scope", None)
            if fn:
                r = await asyncio.wait_for(fn(), timeout=5)
                if r.type != EventType.ERROR:
                    self.default_scope = (r.payload or {}).get("scope_name") or None
                    log.info("Région par défaut du module : %s", self.default_scope)
        except Exception as e:
            log.info("Région par défaut non disponible : %s", e)

        try:
            await self.refresh_channels()
            await mc.start_auto_message_fetching()
            await self.drain("Connexion")
            if (self.cfg or {}).get("observateur", {}).get("actif"):
                asyncio.ensure_future(self.obs.apply(self.cfg.get("observateur")))
            asyncio.ensure_future(self.read_contacts())
        except Exception as e:
            log.exception("Initialisation après connexion")
            await self._close_mc()
            return False
        if not self.is_connected() or not self.want:
            # le lien Bluetooth est tombé pendant l'initialisation (ou arrêt demandé entre-temps)
            log.warning("Lien perdu pendant l'initialisation de la connexion")
            await self._close_mc()
            if self.want:
                self.retry_soon = True
                self.post("status", text="Connexion interrompue pendant l'initialisation — nouvel essai dans 5 s")
            return False
        log.info("Connecté à %s", name)
        self.post("link", up=True, name=name)
        asyncio.ensure_future(self.heure_compagnon())
        asyncio.ensure_future(self.bilan_coupure())
        asyncio.ensure_future(self.resend_interrupted())
        asyncio.ensure_future(self.regions_voisins_loop())
        self.post("status", text=f"Connecté à {name} — {datetime.datetime.now():%H:%M:%S}")
        return True

    async def _try_connect_serial(self, target):
        """Module branché en USB (port série) : même suite que pour le Bluetooth une fois ouvert."""
        port = target[len("serial:"):]
        self.post("status", text=f"Connexion USB à {port}…")
        log.info("Connexion USB à %s", port)
        try:
            mc = await asyncio.wait_for(MeshCore.create_serial(port, 115200, auto_reconnect=False), timeout=25)
        except asyncio.TimeoutError:
            log.warning("Délai de connexion USB dépassé (%s)", port)
            return False
        except Exception as e:
            log.warning("Connexion USB impossible : %s (%s)", e, type(e).__name__)
            self.post("status", text=f"Connexion USB impossible ({port}) : {e}")
            return False
        if mc is None or not (getattr(mc, "self_info", None) or {}).get("public_key"):
            log.warning("Port %s : pas de réponse d'un module MeshCore compagnon", port)
            self.post("status", text=f"{port} : pas de réponse d'un compagnon MeshCore (firmware compagnon USB ?)")
            try:
                if mc is not None:
                    await mc.disconnect()
            except Exception:
                pass
            return False
        return await self._after_connect(mc, target)

    def find_path(self, p, raw_text):
        """Retrouve dans le journal radio le chemin (liste des répéteurs) d'un message de canal."""
        try:
            parser = self.mc._reader.packet_parser
            ts = int(p.get("sender_timestamp") or 0)
            h = int.from_bytes(hashlib.sha256(ts.to_bytes(4, "little") + raw_text.encode("utf-8")).digest()[0:4],
                               "little")
            copies = [x for x in parser.channels_log if x.get("msg_hash") == h]
            if not copies:
                return None, None
            # même message relayé par plusieurs chemins : on garde celui du nombre de sauts reçu
            want = p.get("path_len")
            best = next((x for x in copies if x.get("path_len") == want), copies[0])
            hs = int(best.get("path_hash_size") or 1)
            path = best.get("path") or ""
            hops = [path[i:i + 2 * hs] for i in range(0, len(path), 2 * hs)]
            return hops, best.get("rssi")
        except Exception as e:
            log.debug("Chemin du message : %s", e)
            return None, None

    async def _on_chan_msg(self, event):
        p = event.payload or {}
        idx = p.get("channel_idx", 0)
        raw = p.get("text", "")
        ts = p.get("sender_timestamp")
        sender, text = (raw.split(": ", 1) if ": " in raw else ("?", raw))
        c = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        now = datetime.datetime.now().replace(microsecond=0)
        try:
            envoi = datetime.datetime.fromtimestamp(ts) if ts else now
        except Exception:
            envoi = now
        plen = p.get("path_len")
        sauts = plen if isinstance(plen, int) and plen != 255 and p.get("path_hash_mode", 0) != -1 else None
        chemin, rssi = self.find_path(p, raw) if sauts else (None, None)
        if chemin is not None and len(chemin) != sauts:
            log.info("Chemin incomplet pour un message (%d/%s sauts)", len(chemin), sauts)
        m = self.store.add(chan_key(c), c["name"] or f"canal{idx}", envoi, now, False,
                           sender, text, p.get("SNR"), sauts, chemin, rssi if rssi is not None else p.get("RSSI"))
        self.post("message", key=m["key"], n=m["n"])
        try:
            if self.scan.add_candidates_from_text(text):
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")
        try:
            self.nb.on_message(sender, sauts, p.get("SNR"))
        except Exception:
            log.exception("Voisins")

    # ------------------------------------------------------------- messages privés
    def contact_name(self, prefix):
        """Nom d'un contact / nœud à partir du début de sa clé."""
        prefix = (prefix or "").lower()
        ct = self.mc.get_contact_by_key_prefix(prefix) if self.mc else None
        if ct and ct.get("adv_name"):
            return ct["adv_name"], ct.get("public_key", prefix)
        with self.nb.lock:
            for k, n in self.nb.nodes.items():
                if n.get("cle", "").startswith(prefix) and n.get("nom"):
                    return n["nom"], n["cle"]
        return prefix[:8], prefix

    def remember_private(self, cle, name):
        """Mémorise la conversation (réglage « privees » du module) ; renvoie sa clé de liste."""
        key = pv_key(cle)
        pv = self.cfg.setdefault("privees", {})
        cur = pv.get(key) or {}
        if cur.get("cle", "") != cle and len(cle) >= len(cur.get("cle", "")) or cur.get("nom") != name:
            pv[key] = {"cle": cle if len(cle) >= len(cur.get("cle", "")) else cur["cle"], "nom": name}
            save_config(self.cfg)
        return key

    async def _on_priv_msg(self, event):
        p = event.payload or {}
        tt = p.get("txt_type", 0)
        if tt == 1:                               # réponse CLI d'un répéteur (fenêtre d'administration)
            return
        prefix = (p.get("pubkey_prefix") or "").lower()
        name, cle = self.contact_name(prefix)
        sender = name
        if tt == 2 and p.get("signature"):        # room server : l'auteur est dans la signature
            sender = self.contact_name(p["signature"])[0]
        now = datetime.datetime.now().replace(microsecond=0)
        ts = p.get("sender_timestamp")
        try:
            envoi = datetime.datetime.fromtimestamp(ts) if ts else now
        except Exception:
            envoi = now
        plen = p.get("path_len")
        sauts = plen if isinstance(plen, int) and plen != 255 and p.get("path_hash_mode", 0) != -1 else None
        key = self.remember_private(cle, name)
        m = self.store.add(key, "✉ " + name, envoi, now, False, sender, p.get("text", ""), p.get("SNR"), sauts)
        log.info("Message privé reçu de %s", name)
        self.post("message", key=m["key"], n=m["n"], prive=True)

    async def send_private(self, cle, name, text):
        """Message privé (avec accusé de réception et nouveaux essais). Le contact est ajouté au module
        s'il n'y est pas (clé complète nécessaire)."""
        if not self.is_connected():
            self.post("error", text="Message non envoyé : pas connecté au compagnon")
            return
        key = self.remember_private(cle, name)
        try:
            text = await self.macros.expand(text, key, name)
        except Exception:
            log.exception("Macros")
        mc = self.mc
        ct = mc.get_contact_by_key_prefix(cle[:12])
        if not ct:
            if len(cle) < 64:
                self.post("error", text=f"Message non envoyé : clé complète de {name} inconnue "
                                        "(attends une de ses annonces).")
                return
            n = self.nb.nodes.get(cle, {})
            try:
                ct = await self.admin_contact(cle, name, n.get("type") or 1, n.get("lat"), n.get("lon"))
            except Exception as e:
                self.post("error", text=f"Message non envoyé : {e}")
                return
        now = datetime.datetime.now().replace(microsecond=0)
        m = self.store.add(key, "✉ " + name, now, now, True, self.my_name, text)
        m["ts"] = int(time.time())
        await self._deliver_private(m, ct, name)

    async def _deliver_private(self, m, ct, name):
        """Envoie (ou renvoie) un message privé avec son horodatage d'origine : si le premier envoi
        était quand même arrivé, le destinataire reconnaît le doublon."""
        self.store.set_status(m, "envoi")
        self.post("message", key=m["key"], n=None)
        try:
            r = await asyncio.wait_for(self.mc.commands.send_msg_with_retry(
                ct, m["texte"], timestamp=m.get("ts") or int(time.time())), timeout=120)
        except Exception as e:
            log.info("Message privé à %s : %s", name, e)
            r = None
        self.store.set_status(m, "recu" if r is not None else "sans_accuse")
        log.info("Message privé à %s : %s", name, "accusé reçu" if r is not None else "pas d'accusé")
        self.post("message", key=m["key"], n=None)

    async def resend_private(self, m):
        """Renvoie un message privé émis resté sans accusé (ou interrompu)."""
        if not self.is_connected():
            self.post("error", text="Pas connecté au compagnon : renvoi impossible pour l'instant.")
            return
        pv = (self.cfg.get("privees") or {}).get(m["key"]) or {}
        cle, name = pv.get("cle") or m["key"][3:], pv.get("nom") or m["canal"].lstrip("✉ ")
        ct = self.mc.get_contact_by_key_prefix(cle[:12])
        if not ct and len(cle) >= 64:
            try:
                ct = await self.admin_contact(cle, name, 1)
            except Exception as e:
                self.post("error", text=f"Renvoi impossible : {e}")
                return
        if not ct:
            self.post("error", text=f"Renvoi impossible : {name} n'est pas dans les contacts du compagnon.")
            return
        log.info("Renvoi d'un message privé à %s", name)
        await self._deliver_private(m, ct, name)

    async def resend_interrupted(self):
        """À la connexion : renvoie les messages privés interrompus par une fermeture récente (< 15 min)."""
        await asyncio.sleep(8)                    # laisse finir la lecture des contacts
        lim = datetime.datetime.now() - datetime.timedelta(minutes=15)
        with self.store.lock:
            todo = [m for m in self.store.msgs if m["sortant"] and m["key"].startswith("pv_")
                    and m.get("statut") == "interrompu" and m["envoi"] >= lim]
        for m in todo:
            if not self.is_connected():
                return
            try:
                await self.resend_private(m)
            except Exception:
                log.exception("Renvoi automatique")

    def find_chan(self, arg):
        arg = (arg or "").strip()
        for c in self.channels:
            if c["empty"]:
                continue
            if arg.isdigit():
                if c["idx"] == int(arg):
                    return c
            else:
                n = c["name"].lower()
                a = arg.lower()
                if n == a or n == "#" + a.lstrip("#"):
                    return c
        return None

    # ------------------------------------------------------------- canaux
    async def refresh_channels(self):
        chans = []
        for i in range(self.max_channels):
            try:
                r = await self.mc.commands.get_channel(i)
            except Exception:
                break
            if r.type == EventType.ERROR:
                break
            n = r.payload.get("channel_name", "")
            secret = r.payload.get("channel_secret", b"")
            empty = (not n) and (not secret or secret == bytes(16))
            chans.append({"idx": i, "name": n, "empty": empty,
                          "secret": secret.hex() if isinstance(secret, (bytes, bytearray)) else ""})
        self.channels = chans
        self.scan.set_module_channels(chans)
        self.post("channels", channels=chans)

    async def add_channel_secret(self, name, idx, secret_hex):
        """Installe un canal avec sa clé exacte (lien de partage, canal privé)."""
        name_b = name.encode("utf-8")[:32].ljust(32, b"\x00")
        data = b"\x20" + idx.to_bytes(1, "little") + name_b + bytes.fromhex(secret_hex)
        r = await self.mc.commands.send(data, [EventType.OK, EventType.ERROR])
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible d'ajouter {name} : {r.payload}")
        await self.refresh_channels()

    async def add_channel(self, name, idx):
        r = await self.mc.commands.set_channel(idx, name)
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible d'ajouter {name} : {r.payload}")
        await self.refresh_channels()

    async def remove_channel(self, idx):
        name_bytes = ""
        r = await self.mc.commands.set_channel(idx, name_bytes, bytes(16))
        if r.type == EventType.ERROR:
            self.post("error", text=f"Impossible de supprimer le canal : {r.payload}")
        await self.refresh_channels()

    def channel_region(self, idx):
        """Région à utiliser pour un canal : "" = celle du module, "*" = aucune, sinon son nom."""
        c = self.find_chan(str(idx))
        if not c:
            return ""
        reg = str((self.cfg or {}).get("regions", {}).get(chan_key(c), "") or "").strip()
        return "*" if reg == "*" else reg.lstrip("#")

    async def send_raw(self, idx, text):
        """Envoie sur le canal idx (macros &xxx remplacées). Retourne (ok, message_erreur)."""
        if not self.is_connected():
            return False, "pas connecté au compagnon"
        c0 = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        try:
            text = await self.macros.expand(text, chan_key(c0), c0["name"])
        except Exception:
            log.exception("Macros")
        # région de ce message : celle du canal, sinon celle du module ("0" = revenir au défaut)
        reg = self.channel_region(idx)
        scope = reg if reg else "0"
        try:
            r = await asyncio.wait_for(self.mc.commands.set_flood_scope(scope), timeout=5)
            if r is not None and r.type == EventType.ERROR:
                log.warning("Région %r refusée par le module (firmware trop ancien ?)", scope)
            elif reg:
                log.info("Message sur le canal %s avec la région %s", idx, "aucune" if reg == "*" else reg)
        except Exception as e:
            log.warning("Réglage de la région impossible : %s", e)
        try:
            r = await asyncio.wait_for(self.mc.commands.send_chan_msg(idx, text), timeout=15)
        except Exception as e:
            return False, f"envoi échoué ({e})"
        if r.type == EventType.ERROR:
            return False, f"envoi échoué ({r.payload})"
        c = self.find_chan(str(idx)) or {"idx": idx, "name": ""}
        now = datetime.datetime.now().replace(microsecond=0)
        m = self.store.add(chan_key(c), c["name"] or f"canal{idx}", now, now, True,
                           self.my_name, text)
        self.post("message", key=m["key"], n=None)
        try:
            if self.scan.add_candidates_from_text(text):     # canaux # cités dans mes propres messages
                self.post("scan_update")
        except Exception:
            log.exception("Détection de canaux")
        return True, ""

    async def send(self, idx, text):
        ok, err = await self.send_raw(idx, text)
        if not ok:
            self.post("error", text=f"Message non envoyé : {err}")

    # ------------------------------------------------------ mon compagnon
    @staticmethod
    def battery_pct(mv):
        """Estimation pour un accu LiPo (3,3 V = vide, 4,2 V = plein)."""
        pts = [(3300, 0), (3500, 10), (3600, 20), (3700, 35), (3800, 50), (3900, 65),
               (4000, 80), (4100, 90), (4200, 100)]
        if mv <= pts[0][0]:
            return 0
        for (v1, p1), (v2, p2) in zip(pts, pts[1:]):
            if mv <= v2:
                return round(p1 + (p2 - p1) * (mv - v1) / (v2 - v1))
        return 100

    # ---------------------------------------------------------- administration à distance d'un répéteur
    def contact_connu(self, key):
        """Vrai si cette clé est dans les contacts du compagnon connecté."""
        mc = self.mc
        return bool(key and mc is not None and key in (getattr(mc, "contacts", None) or {}))

    async def remove_contact(self, key):
        """Supprime un contact du compagnon (sa fiche TiltoCore reste s'il a été entendu autrement)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        mc = self.mc
        r = await asyncio.wait_for(mc.commands.remove_contact(key), timeout=10)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError("le compagnon a refusé (contact déjà supprimé ?)")
        (getattr(mc, "contacts", None) or {}).pop(key, None)
        with self.nb.lock:
            n = self.nb.nodes.get(key)
            if n is not None:
                n["sources"] = [s for s in n.get("sources", []) if s != "contact"]
                try:
                    garder = self.nb.a_garder(key, n, extraits_lire())
                except Exception:
                    log.exception("Modules extraits illisibles : fiche gardée")
                    garder = True
                if not n["sources"] and not n.get("paquets") and not garder:
                    self.nb.nodes.pop(key, None)            # connu seulement par ce contact
        self.nb.save(force=True)
        log.info("Contact supprimé du compagnon : %s", key[:8])

    async def add_contact_link(self, info):
        """Ajoute un contact au module depuis un lien (meshcore://contact/add… ou carte de visite)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        mc = self.mc
        key = info["key"]

        def a_la_main(nom):
            if info.get("manuel"):
                with self.nb.lock:
                    s = self.nb._node(key, nom)["sources"]
                    if self.nb.A_LA_MAIN not in s:
                        s.append(self.nb.A_LA_MAIN)
                self.nb.save(force=True)
        if mc.get_contact_by_key_prefix(key[:12]):
            a_la_main(None)                      # déjà connu : garder son nom
            return "déjà dans les contacts du compagnon"
        if info.get("advert"):
            r = await asyncio.wait_for(mc.commands.import_contact(info["advert"][2:]
                                                                  if info["advert"][:1] == b"\x11" else info["advert"]),
                                       timeout=10)
            if r is None or r.type == EventType.ERROR:
                r = await asyncio.wait_for(mc.commands.import_contact(info["advert"]), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le compagnon refuse cette carte de visite")
        else:
            ct = {"public_key": key, "type": int(info.get("type") or 1), "flags": 0, "out_path_len": -1,
                  "out_path": "", "out_path_hash_mode": 0, "adv_name": (info.get("name") or key[:8])[:31],
                  "last_advert": int(time.time()), "adv_lat": 0.0, "adv_lon": 0.0}
            r = await asyncio.wait_for(mc.commands.add_contact(ct), timeout=10)
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError("le compagnon refuse d'ajouter ce contact (liste pleine ?)")
        try:
            await asyncio.wait_for(mc.ensure_contacts(follow=True), timeout=20)
        except Exception:
            pass
        with self.nb.lock:                       # fiche : clé + nom (fusionne une fiche « sans clé »)
            n = self.nb._node(key, info.get("name") or None)
            if n.get("type") is None:
                n["type"] = int(info.get("type") or 1)
            if "contact" not in n.setdefault("sources", []):
                n["sources"].append("contact")
        a_la_main(info.get("name") or None)
        self.nb.save(force=True)
        log.info("Contact ajouté par lien : %s (%s)", info.get("name"), key[:8])
        return "ajouté aux contacts du compagnon"

    async def read_owner(self, key, name="", typ=2, logged=False):
        """Infos propriétaire d'un répéteur (owner.info). Connecté (invité ou admin) : demande binaire, passe par
        les relais ; sinon demande anonyme (voisin direct seulement). Renvoie le texte ("" si vide) ou None."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        cmds = self.mc.commands
        res = None
        if logged and getattr(cmds, "req_owner_info_sync", None):
            ct = await self.admin_contact(key, name, typ)
            try:
                res = await asyncio.wait_for(cmds.req_owner_info_sync(ct, min_timeout=10), timeout=60)
            except Exception as e:
                log.info("Propriétaire de %s (demande connectée) : %s", name, e)
        if res is None and getattr(cmds, "req_owner_sync", None):
            res = await asyncio.wait_for(cmds.req_owner_sync(key, min_timeout=8), timeout=45)
        if res is None:
            return None
        self.note_firmware(key, res.get("firmware_version"))
        owner = str(res.get("owner") or "").strip("\x00").strip()
        if name and owner.split("\n", 1)[0].endswith(name):     # octets d'horloge contenant un \n : on recoupe
            owner = owner.split("\n", 1)[1] if "\n" in owner else ""
        self.store_owner(key, owner)
        return owner

    def store_owner(self, key, owner):
        """Mémorise l'info propriétaire dans la fiche du nœud (voisins.json)."""
        with self.nb.lock:
            n = self.nb.nodes.get(key) or self.nb._node(key)
            n["proprio"] = owner
            n["proprio_date"] = datetime.datetime.now().strftime(DT_FMT)
        self.nb.save(force=True)

    async def trace(self, aller):
        """Ping : trace par les répéteurs `aller` (identifiants hex, de moi vers la cible) et retour par le même
        chemin. Renvoie {"ms", "path": [{"hash", "snr"}…, {"snr"}]} ou None si pas de réponse."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        chemin = list(aller) + list(aller[-2::-1] if len(aller) > 1 else [])
        tag = int.from_bytes(os.urandom(4), "little") or 1
        attente = asyncio.ensure_future(self.mc.wait_for_event(
            EventType.TRACE_DATA, attribute_filters={"tag": tag}, timeout=90))
        try:
            await asyncio.sleep(0)                     # à l'écoute avant l'envoi
            t0 = time.monotonic()
            try:
                r = await asyncio.wait_for(self.mc.commands.send_trace(auth_code=0, tag=tag, path=",".join(chemin)),
                                           timeout=15)
            except asyncio.TimeoutError:
                raise RuntimeError("le compagnon ne répond pas") from None
            if r is None or r.type == EventType.ERROR:
                raise RuntimeError(f"le compagnon refuse la trace ({getattr(r, 'payload', None)})")
            est = float((r.payload or {}).get("suggested_timeout") or 0) / 1000
            ev = await asyncio.wait_for(attente, timeout=min(60, max(est * 1.5, 4 + 2 * len(chemin))))
        except asyncio.TimeoutError:
            return None
        finally:
            attente.cancel()
        if ev is None:
            return None
        if not ev.payload.get("path"):
            raise RuntimeError("réponse reçue, mais illisible")
        return {"ms": int((time.monotonic() - t0) * 1000), "path": ev.payload["path"]}

    async def rep_neighbours(self, key, name="", typ=2):
        """Voisins directs d'un répéteur : [{pubkey (préfixe hex), secs_ago, snr}]. Demande binaire
        « neighbours » (liste complète) ; sinon commande texte « neighbors » (limitée à ~7 voisins)."""
        if not self.is_connected():
            raise RuntimeError("compagnon non connecté")
        ct = await self.admin_contact(key, name, typ)
        fn = getattr(self.mc.commands, "fetch_all_neighbours", None)
        if fn:
            try:
                res = await asyncio.wait_for(fn(ct, pubkey_prefix_length=6, min_timeout=12), timeout=120)
                if res is not None:
                    return list(res.get("neighbours") or [])
            except Exception as e:
                log.info("Voisins de %s (demande binaire) : %s", name, e)
        txt = await self.admin_cmd(key, "neighbors", name, typ)
        if txt.startswith("Erreur"):
            raise RuntimeError(txt[len("Erreur : "):] if txt.startswith("Erreur : ") else txt)
        out = []
        for line in txt.replace(">", " ").split():
            p = line.split(":")
            if len(p) == 3 and all(p):
                try:
                    out.append({"pubkey": p[0].lower(), "secs_ago": int(p[1]), "snr": int(p[2]) / 4})
                except ValueError:
                    pass
        if not out and "-none-" not in txt:
            raise RuntimeError(f"réponse non comprise : {txt[:80]}")
        return out

    async def admin_contact(self, key, name, typ=2, lat=None, lon=None):
        """Contact du module pour ce répéteur ; l'ajoute (route flood) s'il n'y est pas."""
        mc = self.mc
        ct = mc.get_contact_by_key_prefix(key[:12]) if mc else None
        if ct:
            return ct
        ct = {"public_key": key, "type": int(typ or 2), "flags": 0, "out_path_len": -1, "out_path": "",
              "out_path_hash_mode": 0, "adv_name": (name or key[:8])[:31], "last_advert": int(time.time()),
              "adv_lat": float(lat or 0), "adv_lon": float(lon or 0)}
        r = await asyncio.wait_for(mc.commands.add_contact(ct), timeout=10)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError("le compagnon refuse d'ajouter ce répéteur à ses contacts (liste pleine ?)")
        log.info("Répéteur %s ajouté aux contacts du module pour l'administration", name)
        try:
            await asyncio.wait_for(mc.ensure_contacts(follow=True), timeout=20)
        except Exception:
            pass
        return mc.get_contact_by_key_prefix(key[:12]) or ct

    async def publish_to_map(self, rep_keys):
        """Publie sur la carte publique MeshCore (map.meshcore.io) l'annonce signée de ce compagnon et celles des
        répéteurs donnés (gardées par le module), comme le fait l'appli mobile : requête signée par le module.
        Renvoie [(nom, clé, résultat)]."""
        import hashlib
        out = []
        privs = priv_keys_carte()
        si = (self.mc.self_info or {}) if self.is_connected() else {}
        params = {"freq": si.get("radio_freq", 0), "cr": si.get("radio_cr", 0),
                  "sf": si.get("radio_sf", 0), "bw": si.get("radio_bw", 0)}
        cfg = self.cfg if isinstance(self.cfg, dict) else {}
        if not si.get("radio_freq"):
            params = cfg.get("carte_params") or params
        else:
            cfg["carte_params"] = params
        # 1) nœuds dont j'ai la clé privée : annonce fabriquée et signée ici (pas besoin d'être à portée)
        with self.nb.lock:
            nodes = {k: dict(v) for k, v in self.nb.nodes.items() if k in privs}
        for key, ent in privs.items():
            n = nodes.get(key, {})
            name = n.get("nom") or ent.get("nom") or key[:8]
            try:
                res = None
                # a) la vraie annonce du nœud, si le module l'a : toujours la plus juste (position, GPS…)
                if self.is_connected():
                    try:
                        ev = await self.mc.commands.export_contact(key)
                        if ev.type == EventType.CONTACT_URI:
                            pkt = bytes.fromhex(ev.payload["uri"].split("://", 1)[1])
                            res = await asyncio.to_thread(map_upload, pkt, ent["prive"], params)
                            res += " (annonce du nœud)"
                    except Exception as e:
                        log.info("Carte : annonce de %s pas disponible dans le module (%s)", name, e)
                if res is None:
                    # b) sinon : la carte a-t-elle plus récent que la fiche ?
                    mine_ts = n.get("advert_ts") or 0
                    if not mine_ts and n.get("derniere_annonce"):
                        try:
                            mine_ts = datetime.datetime.strptime(n["derniere_annonce"], DT_FMT).timestamp()
                        except ValueError:
                            mine_ts = 0
                    on_map = await asyncio.to_thread(map_node, key)
                    map_ts = iso_epoch((on_map or {}).get("last_advert"))
                    if on_map and map_ts >= mine_ts:
                        res = ("déjà à jour sur la carte (annonce plus récente que la fiche, du "
                               f"{datetime.datetime.fromtimestamp(map_ts):%d/%m %H:%M})")
                        with self.nb.lock:                  # la fiche reprend la position de la carte
                            fn = self.nb.nodes.get(key)
                            if fn is not None and on_map.get("adv_lat") and on_map.get("adv_lon"):
                                fn["lat"], fn["lon"] = on_map["adv_lat"], on_map["adv_lon"]
                    elif mine_ts or not on_map:
                        # c) la fiche est la donnée la plus récente (ou le nœud n'est pas sur la carte)
                        pkt = make_advert(ent["prive"], name, n.get("type") or ent.get("type") or 2,
                                          n.get("lat", ent.get("lat")), n.get("lon", ent.get("lon")),
                                          ts=int(mine_ts) or None)
                        res = await asyncio.to_thread(map_upload, pkt, ent["prive"], params)
                        res += " (fabriquée d'après la fiche)"
                    else:
                        res = "rien à publier (fiche sans date d'annonce)"
            except Exception as e:
                res = f"erreur : {e}"
            out.append((name + " (clé privée)", key, res))
            log.info("Carte MeshCore, publication de %s (clé privée) : %s", name, res)
        rep_keys = {k: v for k, v in rep_keys.items() if k not in privs}
        if not self.is_connected():
            if not out:
                raise RuntimeError("compagnon non connecté")
            return out
        pub = (si.get("public_key") or "").lower()
        own = [] if pub in privs else [(None, si.get("name") or self.my_name or "ce compagnon")]
        for key, name in own + list(rep_keys.items()):
            try:
                ev = await self.mc.commands.export_contact(key) if key else await self.mc.commands.export_contact()
                if ev.type != EventType.CONTACT_URI:
                    out.append((name, key or pub, "annonce indisponible (pas dans les contacts du compagnon ?)"))
                    continue
                data = json.dumps({"params": params, "links": [ev.payload["uri"]]}, separators=(",", ":"))
                sig = await self.mc.commands.sign(hashlib.sha256(data.encode("utf-8")).digest(), timeout=15)
                if sig.type != EventType.SIGNATURE:
                    out.append((name, key or pub, f"signature refusée par le compagnon ({sig.payload})"))
                    continue
                body = json.dumps({"data": data, "signature": sig.payload["signature"].hex(),
                                   "publicKey": pub}).encode("utf-8")

                def post():
                    req = urllib.request.Request(MAP_UPLOAD_API, data=body, method="POST", headers={
                        "User-Agent": "TiltoCore", "Content-Type": "application/json"})
                    try:
                        with urllib.request.urlopen(req, timeout=20) as r:
                            return r.status, r.read().decode("utf-8", "replace")
                    except urllib.error.HTTPError as he:
                        return he.code, he.read().decode("utf-8", "replace")
                code, txt = await asyncio.to_thread(post)
                try:
                    res = json.loads(txt)
                except ValueError:
                    res = {"error": txt[:120]}
                if code == 200 and "error" not in res:
                    out.append((name, key or pub, "publié"))
                elif res.get("code") == "ERR_ADVERT_DUPLICATE":
                    out.append((name, key or pub, "déjà à jour sur la carte"))
                else:
                    if res.get("code") == "ERR_COORDS_MISSING":
                        why = ("pas de position dans son annonce" + (
                            " : règle sa position (set lat, set lon), vérifie « get advert.loc » (pas none), puis "
                            "attends sa prochaine annonce" if key else
                            " : bouton « partager position » dans Mon compagnon"
                            if si.get("adv_loc_policy") == 0 else " : règle-la avec « position du PC »"))
                    else:
                        why = f"refusé : {res.get('error', '?')} ({res.get('code', code)})"
                    out.append((name, key or pub, why))
            except Exception as e:
                out.append((name, key or pub, f"erreur : {e}"))
            log.info("Carte MeshCore, publication de %s : %s", name, out[-1][2])
        return out

    async def admin_acl(self, key, name, typ=2):
        """Liste des accès du répéteur (requête binaire ACL, admin) : [{"key": 12 hex, "perm": n}] ou None."""
        if not self.is_connected():
            return None
        ct = await self.admin_contact(key, name, typ)
        return await self.mc.commands.req_acl_sync(ct, min_timeout=20)

    async def admin_logout(self, key, name, typ=2):
        """Fin de la session avec un répéteur (le module arrête de la maintenir)."""
        if not self.is_connected():
            return
        try:
            ct = await self.admin_contact(key, name, typ)
            await asyncio.wait_for(self.mc.commands.send_logout(ct), timeout=10)
        except Exception as e:
            log.info("Déconnexion de %s : %s", name, e)

    async def admin_login(self, key, name, pwd, typ=2, lat=None, lon=None):
        """Connexion admin (ou invité si mot de passe vide). Renvoie (ok, texte)."""
        self._admin_t = time.monotonic()
        if not self.is_connected():
            return False, "Compagnon non connecté."
        mc = self.mc
        ct = await self.admin_contact(key, name, typ, lat, lon)
        flt = {"pubkey_prefix": key[:12]}
        ok_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_SUCCESS, flt, timeout=40))
        ko_t = asyncio.ensure_future(mc.dispatcher.wait_for_event(EventType.LOGIN_FAILED, flt, timeout=40))
        try:
            r = await asyncio.wait_for(mc.commands.send_login(ct, pwd or ""), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return False, "Le compagnon n'a pas pu envoyer la demande de connexion."
            done, _ = await asyncio.wait({ok_t, ko_t}, return_when=asyncio.FIRST_COMPLETED, timeout=42)
            ev = None
            for t in done:
                if t.result() is not None:
                    ev = t.result()
            if ev is None:
                return False, "Pas de réponse du répéteur (hors de portée ? essaie à nouveau)."
            if ev.type == EventType.LOGIN_FAILED:
                return False, "Connexion refusée : mot de passe incorrect."
            adm = (ev.payload or {}).get("is_admin")
            ts = (ev.payload or {}).get("server_timestamp")      # horloge du répéteur, donnée avec la connexion
            self.ecart_heure[key] = int(ts - time.time()) if ts else None
            return True, "Connecté " + ("en administrateur." if adm else "en invité (lecture seule).")
        finally:
            ok_t.cancel()
            ko_t.cancel()

    async def read_regions(self, key, timeout=12):
        """Demande anonyme (sans connexion admin) des régions relayées par un répéteur voisin direct.
        Renvoie la liste des régions (sans « * »), [] s'il ne relaie que les messages sans région, None sans réponse."""
        fn = getattr(self.mc.commands, "req_regions_sync", None) if self.mc else None
        if not fn:
            return None
        res = await asyncio.wait_for(fn(key, timeout=timeout, min_timeout=5), timeout=timeout + 15)
        if res is None:
            return None
        return [x for x in dict.fromkeys(t.strip().lstrip("#") for t in str(res).replace("\n", ",").split(","))
                if x and x != "*" and " " not in x]

    def store_regions(self, key, name, regs, source):
        """Mémorise (dans le fil de l'interface) les régions relayées par un répéteur."""
        def apply():
            allr = self.cfg.setdefault("regions_repeteurs", {})
            old = (allr.get(key) or {}).get("regions")
            ent = allr.setdefault(key, {})          # garde ce qui a été lu en admin (limite sans région…)
            ent.update({"nom": name, "regions": regs, "date": datetime.datetime.now().strftime(DT_FMT),
                        "source": source})
            save_config(self.cfg)
            if regs:
                add_region_names(regs)
            if old != regs:
                log.info("Répéteur %s : régions relayées %s (%s)", name, ", ".join(regs) or "aucune", source)
            app = getattr(self, "app", None)
            if app is not None:
                app.region_refresh()
        self.post("call", fn=apply)

    async def radio_libre(self):
        """Lectures automatiques : attend qu'aucune administration de répéteur ne soit en cours (et une minute de calme)."""
        while getattr(self, "_extraction", False) or time.monotonic() - self.__dict__.get("_admin_t", -1e9) < 60 \
                or any(x.locked() for x in self.__dict__.get("_admin_locks", {}).values()):
            await asyncio.sleep(5)

    async def regions_voisins_loop(self):
        """Tant que le module est connecté : demande leurs régions aux répéteurs entendus en direct (et aux miens),
        au plus une fois par jour chacun, une demande à la fois (peu de temps radio)."""
        gen = self._reg_gen = getattr(self, "_reg_gen", 0) + 1
        fails = getattr(self, "_reg_fail", {})
        self._reg_fail = fails
        await asyncio.sleep(90)                  # laisse finir la lecture des contacts
        while self.is_connected() and self._reg_gen == gen:
            try:
                nodes, direct, _, _ = self.nb.snapshot()
                cutoff = (datetime.datetime.now() - datetime.timedelta(hours=48)).strftime(DT_FMT)
                cands = {}
                for pre, d in direct.items():
                    if (d.get("derniere") or "") < cutoff:
                        continue
                    for k, n in nodes.items():
                        if n.get("type") in (2, 3) and (n.get("cle") or "").startswith(pre.lower()):
                            cands[n["cle"]] = n.get("nom") or n["cle"][:8]
                for k, nm in (self.cfg.get("mes_repeteurs") or {}).items():
                    cands.setdefault(k, nm)
                known = self.cfg.get("regions_repeteurs") or {}
                day = (datetime.datetime.now() - datetime.timedelta(hours=24)).strftime(DT_FMT)
                for k, nm in cands.items():
                    if not self.is_connected() or self._reg_gen != gen:
                        return
                    if (known.get(k) or {}).get("date", "") > day or time.time() - fails.get(k, 0) < 6 * 3600:
                        continue
                    await self.radio_libre()
                    try:
                        regs = await self.read_regions(k)
                    except Exception as e:
                        log.info("Régions de %s : %s", nm, e)
                        regs = None
                    if regs is None:
                        fails[k] = time.time()
                        log.info("Régions de %s : pas de réponse (pas à portée directe ?)", nm)
                    else:
                        self.store_regions(k, nm, regs, "voisin")
                    await asyncio.sleep(20)
                    week = (datetime.datetime.now() - datetime.timedelta(days=7)).strftime(DT_FMT)
                    if regs is not None and (nodes.get(k) or {}).get("proprio_date", "") < week:
                        await self.radio_libre()
                        try:                       # infos propriétaire (demande anonyme), une fois par semaine
                            ow = await self.read_owner(k, nm)
                            if ow is not None:
                                log.info("Propriétaire de %s : %s", nm, ow.replace("\n", " | ") or "(vide)")
                        except Exception as e:
                            log.info("Propriétaire de %s : %s", nm, e)
                        await asyncio.sleep(20)
            except Exception:
                log.exception("Lecture des régions des répéteurs voisins")
            await asyncio.sleep(3600)

    async def admin_cmd(self, key, cmd, name="", typ=2, delai=45, etiq=""):
        """Commande CLI envoyée au répéteur ; renvoie sa réponse (texte). delai : attente de la réponse ; etiq : voir
        _admin_cmd1."""
        if not self.is_connected():
            return "Erreur : compagnon non connecté."
        locks = self.__dict__.setdefault("_admin_locks", {})
        lock = locks.setdefault(key, asyncio.Lock())
        async with lock:                       # une commande à la fois par répéteur (sinon réponses mélangées)
            try:
                rep = await (self._admin_cmd1(key, cmd, name, typ, delai, etiq) if etiq
                             else self._admin_cmd1(key, cmd, name, typ))
            finally:
                self._admin_t = time.monotonic()   # les lectures automatiques attendent (radio_libre)
        if cmd.strip() == "ver":
            self.note_firmware(key, rep)
        return rep

    def note_firmware(self, key, v):
        """Version de firmware donnée par un nœud : retenue pour sa fiche."""
        v = str(v or "").lstrip("> ").strip()
        if not re.match(r"v?\d+\.\d+", v):
            return
        with self.nb.lock:
            n = self.nb.nodes.get(key)
            if n is not None:
                n["firmware"], n["firmware_src"] = v[:60], "ver"
                n["firmware_date"] = datetime.datetime.now().strftime(DT_FMT)
        self.nb.save(force=True)
        self.post("fiche_fw", cle=key)

    async def _admin_cmd1(self, key, cmd, name="", typ=2, delai=45, etiq=""):
        """etiq (2 caractères) : MeshCore et ZephCore la renvoient devant la réponse (« 07|… ») ; une réponse en retard à une
        autre commande est alors reconnue et ignorée."""
        mc = self.mc
        ct = await self.admin_contact(key, name, typ)
        envois = self.__dict__.setdefault("_admin_envois", {})
        while int(time.time()) == envois.get(key):   # deux commandes dans la même seconde : le répéteur ignore la 2e
            await asyncio.sleep(0.05)
        fin = time.time() + delai

        def attente():
            return asyncio.ensure_future(mc.dispatcher.wait_for_event(
                EventType.CONTACT_MSG_RECV, {"pubkey_prefix": key[:12]}, timeout=max(0.1, fin - time.time())))
        waiter = attente()
        try:
            envois[key] = int(time.time())
            if etiq:
                cmd = f"{etiq}|{cmd}"
            r = await asyncio.wait_for(mc.commands.send_cmd(ct, cmd), timeout=10)
            if r is None or r.type == EventType.ERROR:
                return "Erreur : le compagnon n'a pas pu envoyer la commande."
            while True:
                ev = await waiter
                if ev is None:
                    return "Erreur : pas de réponse du répéteur (hors de portée, ou pas connecté en admin)."
                txt = (ev.payload or {}).get("text", "")
                if etiq and re.match(r"\d\d\|", txt):
                    if txt[:2] != etiq:              # réponse tardive à une commande d'avant
                        waiter = attente()
                        continue
                    txt = txt[3:]
                return txt.strip() or "(réponse vide)"
        finally:
            waiter.cancel()

    async def admin_envoi(self, key, cmd, name="", typ=2):
        """Commande CLI sans réponse attendue (« clkreboot » : le répéteur redémarre aussitôt). Vrai si envoyée."""
        if not self.is_connected():
            return False
        lock = self.__dict__.setdefault("_admin_locks", {}).setdefault(key, asyncio.Lock())
        async with lock:
            ct = await self.admin_contact(key, name, typ)
            r = await asyncio.wait_for(self.mc.commands.send_cmd(ct, cmd), timeout=10)
            return r is not None and r.type != EventType.ERROR

    async def _q(self, coro, timeout=6):
        """Exécute une commande du module ; renvoie le payload ou None."""
        try:
            r = await asyncio.wait_for(coro, timeout=timeout)
        except Exception as e:
            log.info("Commande module : %s", e)
            return None
        if r is None or r.type == EventType.ERROR:
            return None
        return r.payload if r.payload is not None else {}

    async def heure_compagnon(self):
        """À chaque connexion et lecture de « Mon compagnon » : horloge du compagnon réglée sur celle du PC si elle
        retarde (jamais reculée : MeshCore le refuse). Ne passe pas par la radio. Renvoie le texte du résultat, ou ""."""
        mc = self.mc
        if mc is None or not (self.cfg or {}).get("heure_auto", True):
            return ""
        t = (await self._q(mc.commands.get_time()) or {}).get("time")
        if not t:
            return ""
        ecart = int(t - time.time())
        txt = ""
        if ecart > 5:
            txt = f"Horloge du compagnon en avance de {tc_commun.duree_texte(ecart)} : MeshCore refuse de la reculer"
        elif ecart < -1:
            ok = await self._q(mc.commands.set_time(int(time.time()))) is not None
            txt = (f"Horloge du compagnon mise à l'heure du PC (elle retardait de {tc_commun.duree_texte(ecart)})" if ok
                   else "Horloge du compagnon : mise à l'heure refusée")
        log.info("%s", txt or f"Horloge du compagnon à l'heure (écart {ecart:+d} s)")
        if txt and abs(ecart) > 60:
            self.post("status", text=txt)
        return txt

    async def node_info(self):
        """Rassemble toutes les informations disponibles sur le module connecté."""
        if not self.is_connected():
            return None
        mc = self.mc
        info = {"self": dict(mc.self_info or {})}
        info["device"] = await self._q(mc.commands.send_device_query())
        info["bat"] = await self._q(mc.commands.get_bat())
        info["time"] = await self._q(mc.commands.get_time())
        t = (info["time"] or {}).get("time")
        if t and t - time.time() < -5 and (self.cfg or {}).get("heure_auto", True):     # elle retarde : corrigée
            info["heure_msg"] = await self.heure_compagnon()
            info["time"] = await self._q(mc.commands.get_time())
        for k, fn in (("core", "get_stats_core"), ("radio", "get_stats_radio"),
                      ("packets", "get_stats_packets")):
            f = getattr(mc.commands, fn, None)
            info[k] = await self._q(f()) if f else None
        tel = await self._q(mc.commands.get_self_telemetry())
        info["telemetry"] = (tel or {}).get("lpp") if tel else None
        info["scope"] = self.default_scope
        info["gps"] = await self.gps_etat(info["telemetry"])
        if (info["gps"] or {}).get("fix"):       # position tenue à jour par le GPS : plus récente que self_info
            info["self"].update(adv_lat=info["gps"]["lat"], adv_lon=info["gps"]["lon"])
        return info

    async def gps_etat(self, tel=None):
        """Puce GPS du compagnon : {"on", "fix", "lat", "lon", "alt"}, ou None si le firmware n'en a pas détecté
        (il ne propose le réglage « gps » que s'il a trouvé la puce au démarrage)."""
        v = await self._q(self.mc.commands.get_custom_vars())
        if not v or "gps" not in v:
            return None
        g = {"on": v["gps"] == "1", "fix": False, "lat": None, "lon": None, "alt": None}
        pos = next((x.get("value") for x in tel or [] if isinstance(x, dict) and x.get("type") == "gps"), None)
        if g["on"] and isinstance(pos, dict):
            g.update(lat=pos.get("latitude"), lon=pos.get("longitude"), alt=pos.get("altitude"))
            g["fix"] = bool(g["alt"] and (g["lat"] or g["lon"]))   # altitude à 0 : ancienne position, pas encore de calcul
        return g

    CONSOLE_HELP = [
        "Commandes TiltoCore :",
        "  info                     résumé du nœud",
        "  ver                      version du firmware et modèle",
        "  bat                      batterie et stockage",
        "  stats                    statistiques radio et paquets",
        "  telemetry                capteurs du nœud",
        "  name <nom>               changer le nom du nœud",
        "  advert                   envoyer une annonce (0 saut)",
        "  floodadv                 envoyer une annonce relayée (flood)",
        "  time                     heure du nœud",
        "  clock sync               régler l'heure du nœud sur celle du PC",
        "  tx <dBm>                 puissance d'émission",
        "  radio <MHz> <kHz> <SF> <CR>   paramètres radio (attention !)",
        "  coords <lat> <lon>       position annoncée",
        "  partage <oui|non>        mettre la position dans les annonces (nécessaire pour la carte MeshCore)",
        "  gps <oui|non>            allumer ou éteindre la puce GPS (si le compagnon en a une)",
        "  region <nom>             région par défaut (ex. region be ; region aucune)",
        "  hash <1|2|3>             taille des identifiants de nœud dans les chemins (octets)",
        "  multiacks <n>            accusés de réception en plus (0 = aucun)",
        "  acces-telemetrie <base> <position> <environnement>   qui peut la lire : 0 = personne, 1 = contacts choisis, 2 = tous",
        "  ajout-manuel <oui|non>   oui = seuls les types choisis par ajout-auto deviennent contacts ; non = tous",
        "  ajout-auto <n> [sauts]   types ajoutés d'office : 2 compagnons + 4 répéteurs + 8 rooms + 16 capteurs, + 1 = remplacer",
        "                           les plus anciens quand c'est plein (31 = tout) ; sauts maximum (0 = pas de limite)",
        "  delais <rx> <airtime>    rx_delay et airtime_factor, en millièmes (0 1000 = valeurs de MeshCore)",
        "  contacts [n]             derniers contacts (n = nombre, 20 par défaut)",
        "  channels                 canaux du compagnon",
        "  reboot                   redémarrer le compagnon",
        "  cli <commande>           envoyer une commande brute au firmware",
        "Toute autre commande est transmise telle quelle au firmware (si celui-ci a une console).",
    ]

    async def console(self, line):
        """Interprète une commande de la console ; renvoie le texte de la réponse."""
        line = line.strip()
        if not line:
            return ""
        parts = line.split()
        cmd, args = parts[0].lower(), parts[1:]
        rest = line[len(parts[0]):].strip()
        if cmd in ("help", "aide", "?"):
            return "\n".join(self.CONSOLE_HELP)
        if not self.is_connected():
            return "Erreur : compagnon non connecté."
        mc = self.mc
        c = mc.commands

        def ok(r, msg):
            return msg if r is not None else "Erreur : commande refusée par le compagnon."

        if cmd == "info":
            si = mc.self_info or {}
            return "\n".join([
                f"Nom : {si.get('name', '?')}",
                f"Clé publique : {si.get('public_key', '?')}",
                f"Radio : {si.get('radio_freq', '?')} MHz, BW {si.get('radio_bw', '?')} kHz, "
                f"SF{si.get('radio_sf', '?')}, CR{si.get('radio_cr', '?')}",
                f"Puissance : {si.get('tx_power', '?')} dBm (max {si.get('max_tx_power', '?')})",
                f"Position : {si.get('adv_lat', 0)}, {si.get('adv_lon', 0)}",
                f"Région par défaut : {self.default_scope or 'aucune'}"])
        if cmd == "ver":
            d = await self._q(c.send_device_query())
            if d is None:
                return "Erreur : pas de réponse."
            return (f"Firmware {d.get('ver', '?')} (compilé le {d.get('fw_build', '?')}), "
                    f"protocole {d.get('fw ver', '?')}\nModèle : {d.get('model', '?')}")
        if cmd in ("bat", "batterie"):
            b = await self._q(c.get_bat())
            if b is None:
                return "Erreur : pas de réponse."
            mv = b.get("level", 0)
            txt = f"Batterie : {mv} mV (~{self.battery_pct(mv)} %)"
            if b.get("total_kb"):
                txt += f"\nStockage : {b.get('used_kb', 0)} / {b['total_kb']} Ko utilisés"
            return txt
        if cmd == "stats":
            out = []
            core = await self._q(c.get_stats_core()) if hasattr(c, "get_stats_core") else None
            rad = await self._q(c.get_stats_radio()) if hasattr(c, "get_stats_radio") else None
            pk = await self._q(c.get_stats_packets()) if hasattr(c, "get_stats_packets") else None
            if core:
                up = int(core.get("uptime_secs", 0))
                out.append(f"En marche depuis {up // 86400} j {up % 86400 // 3600} h {up % 3600 // 60} min, "
                           f"batterie {core.get('battery_mv', '?')} mV, file {core.get('queue_len', '?')}, "
                           f"erreurs {core.get('errors', '?')}")
            if rad:
                out.append(f"Bruit de fond {rad.get('noise_floor', '?')} dBm, dernier RSSI "
                           f"{rad.get('last_rssi', '?')} dBm, dernier SNR {rad.get('last_snr', '?')} dB, "
                           f"temps d'émission {rad.get('tx_air_secs', '?')} s, réception {rad.get('rx_air_secs', '?')} s")
            if pk:
                out.append(f"Paquets reçus {pk.get('recv', '?')} (flood {pk.get('flood_rx', '?')}, direct "
                           f"{pk.get('direct_rx', '?')}), envoyés {pk.get('sent', '?')} (flood "
                           f"{pk.get('flood_tx', '?')}, direct {pk.get('direct_tx', '?')})")
            return "\n".join(out) or "Statistiques non disponibles avec ce firmware."
        if cmd in ("telemetry", "capteurs"):
            t = await self._q(c.get_self_telemetry())
            lpp = (t or {}).get("lpp") if t is not None else None
            if not lpp:
                return "Aucune donnée de capteur."
            return "\n".join(lpp_text(x, with_channel=True) for x in lpp)
        if cmd == "name":
            if not rest:
                return f"Nom actuel : {(mc.self_info or {}).get('name', '?')}   (usage : name <nouveau nom>)"
            r = await self._q(c.set_name(rest))
            if r is None:
                return "Erreur : nom refusé."
            await self._q(c.send_appstart())
            if isinstance(mc.self_info, dict) and mc.self_info.get("name") != rest:
                mc.self_info["name"] = rest            # réponse pas encore relue : on prend le nom demandé
            self.my_name = rest
            MODULE_INFO["nom"] = rest
            self.post("link", up=True, name=self.my_name, renamed=True)
            return f"Nom changé en « {self.my_name} ». (Le nom Bluetooth change au prochain redémarrage.)"
        if cmd == "advert":
            return ok(await self._q(c.send_advert(flood=False)), "Annonce envoyée (voisins directs).")
        if cmd in ("floodadv", "advert-flood"):
            return ok(await self._q(c.send_advert(flood=True)), "Annonce relayée envoyée (flood).")
        if cmd == "time":
            t = await self._q(c.get_time())
            if t is None:
                return "Erreur : pas de réponse."
            ts = t.get("time", 0)
            dt = datetime.datetime.fromtimestamp(ts)
            ecart = int(ts - time.time())
            return f"Heure du nœud : {dt:%d/%m/%Y %H:%M:%S} (écart avec le PC : {ecart:+d} s)"
        if cmd == "clock" and args[:1] == ["sync"]:
            return ok(await self._q(c.set_time(int(time.time()))), "Heure du nœud réglée sur celle du PC.")
        if cmd == "tx":
            if len(args) != 1:
                return "Usage : tx <dBm>"
            return ok(await self._q(c.set_tx_power(int(args[0]))), f"Puissance réglée à {args[0]} dBm.")
        if cmd == "radio":
            if len(args) != 4:
                si = mc.self_info or {}
                return (f"Actuel : {si.get('radio_freq')} {si.get('radio_bw')} {si.get('radio_sf')} "
                        f"{si.get('radio_cr')}\nUsage : radio <MHz> <kHz> <SF> <CR>")
            r = await self._q(c.set_radio(float(args[0]), float(args[1]), int(args[2]), int(args[3])))
            if r is None:
                return "Erreur : paramètres refusés."
            await self._q(c.send_appstart())
            return "Paramètres radio modifiés (un redémarrage du compagnon peut être nécessaire)."
        if cmd == "coords":
            if len(args) != 2:
                return "Usage : coords <latitude> <longitude>   (ex. coords 50.61 5.49)"
            r = await self._q(c.set_coords(float(args[0].rstrip(",")), float(args[1])))
            if r is None:
                return "Erreur : position refusée."
            await self._q(c.send_appstart())
            return f"Position réglée sur {args[0].rstrip(',')}, {args[1]}." + (
                "\nAttention : elle n'est pas dans tes annonces (donc pas sur les cartes). Pour l'y mettre : partage oui"
                if (mc.self_info or {}).get("adv_loc_policy") == 0 else "")
        if cmd == "gps":
            g = await self.gps_etat()
            if g is None:
                return "Pas de puce GPS détectée sur ce compagnon."
            if len(args) != 1 or args[0].lower() not in ("oui", "non"):
                return f"Puce GPS : {'allumée' if g['on'] else 'éteinte'}\nUsage : gps <oui|non>"
            oui = args[0].lower() == "oui"
            if await self._q(c.set_custom_var("gps", "1" if oui else "0")) is None:
                return "Erreur : réglage refusé par le compagnon."
            return "Puce GPS allumée : elle cherche les satellites (plusieurs minutes parfois)." if oui else \
                "Puce GPS éteinte."
        if cmd == "partage":
            cur = (mc.self_info or {}).get("adv_loc_policy")
            if len(args) != 1 or args[0].lower() not in ("oui", "non"):
                return ("Position dans les annonces : " + ("?" if cur is None else "oui" if cur else "non")
                        + "\nUsage : partage <oui|non>")
            oui = args[0].lower() == "oui"
            if cur is None or bool(cur) != oui:
                r = await self._q(c.set_advert_loc_policy(1 if oui else 0))
                if r is None:
                    return "Erreur : réglage refusé par le compagnon."
                await self._q(c.send_appstart())
            return "La position est maintenant dans tes annonces." if oui else \
                "La position n'est plus dans tes annonces."
        if cmd == "contacts":
            n = int(args[0]) if args and args[0].isdigit() else 20
            r = await self._q(c.get_contacts(), timeout=30)
            if r is None:
                return "Erreur : pas de réponse."
            lst = sorted(r.values(), key=lambda x: x.get("lastmod", 0), reverse=True)
            lines = [f"{len(lst)} contact(s), les {min(n, len(lst))} plus récents :"]
            for x in lst[:n]:
                when = datetime.datetime.fromtimestamp(x.get("lastmod", 0)).strftime("%d/%m %H:%M")
                hops = x.get("out_path_len", -1)
                lines.append(f"  {x.get('public_key', '')[:2 * self.nb.hb]}  {when}  "
                             f"{NODE_TYPES.get(x.get('type'), '?'):9}  "
                             f"{'flood' if hops < 0 else str(hops) + ' saut(s)':10}  {x.get('adv_name', '')}")
            return "\n".join(lines)
        if cmd in ("channels", "canaux"):
            await self.refresh_channels()
            return "\n".join(f"  {ch['idx']:2d}  {ch['name'] or '(vide)'}" for ch in self.channels) or "Aucun canal."
        if cmd in ("region", "région"):
            if not args:
                return (f"Région par défaut du compagnon : {self.default_scope or 'aucune'}\n"
                        "Usage : region <nom>  (ex. region be)   |   region aucune")
            name = args[0].lstrip("#")
            if name.lower() in ("aucune", "none", "0", "*"):
                r = await self._q(c.set_default_flood_scope(None))
            else:
                r = await self._q(c.set_default_flood_scope(name))
            if r is None:
                return "Erreur : région refusée (firmware trop ancien ?)."
            g = await self._q(c.get_default_flood_scope())
            self.default_scope = (g or {}).get("scope_name") or None
            log.info("Région du compagnon : demandé %s, relu %s", name, self.default_scope)
            if name.lower() not in ("aucune", "none", "0", "*") and (self.default_scope or "").lstrip("#").lower() != name.lower():
                return (f"Erreur : le compagnon a répondu oui, mais sa région est toujours « {self.default_scope or 'aucune'} » : son "
                        "firmware ne l'a pas gardée.")
            return f"Région par défaut : {self.default_scope or 'aucune'}"
        if cmd == "hash":
            d = await self._q(c.send_device_query())
            cur = (d or {}).get("path_hash_mode")
            if not args:
                return (f"Taille des identifiants dans les chemins : "
                        f"{cur + 1 if cur is not None else '?'} octet(s)\nUsage : hash <1|2|3>")
            if args[0] not in ("1", "2", "3"):
                return "Usage : hash <1|2|3>   (nombre d'octets par saut dans les chemins)"
            r = await self._q(c.set_path_hash_mode(int(args[0]) - 1))
            if r is None:
                return "Erreur : réglage refusé (firmware trop ancien ?)."
            return f"Identifiants des chemins réglés sur {args[0]} octet(s)."
        if cmd in REGLAGES_COMPAGNON:
            f = reglage_compagnon(c, [cmd] + args)
            if f is None:
                return "Usage : " + REGLAGES_COMPAGNON[cmd]
            if await self._q(f) is None:
                return "Erreur : réglage refusé (firmware trop ancien ?)."
            if cmd in ("multiacks", "acces-telemetrie", "ajout-manuel"):
                await self._q(c.send_appstart())
            return "Réglé : " + " ".join([cmd] + args)
        if cmd == "reboot":
            r = await self._q(c.reboot(), timeout=4)
            return "Redémarrage demandé : TiltoCore se reconnectera automatiquement (≈ 1 min)."
        # commande brute vers la console du firmware
        raw = rest if cmd == "cli" else line
        if not raw:
            return "Usage : cli <commande>"
        r = await self._q(c.run_cli_command(raw), timeout=8) if hasattr(c, "run_cli_command") else None
        if r is None:
            return (f"« {raw} » : commande inconnue de TiltoCore et refusée par le firmware "
                    "(console non disponible ?). Tape help pour la liste.")
        return r.get("text", "").rstrip() or "(réponse vide)"

    # ------------------------------------------------------ serveur TCP
    async def start_tcp(self, host, port, password):
        self.tcp_password = password or ""
        old = getattr(self, "tcp_server", None)
        if old is not None:                      # réglages changés : on arrête l'ancien serveur
            old.close()
            try:
                await asyncio.wait_for(old.wait_closed(), timeout=2)
            except Exception:
                pass
            self.tcp_server = None
            log.info("Serveur TCP arrêté")
        if not port:
            self.post("tcp", text="TCP : désactivé")
            return
        try:
            self.tcp_server = await asyncio.start_server(self._tcp_client, host, int(port))
            log.info("Serveur TCP sur %s:%s", host, port)
            self.post("tcp", text=f"TCP : {host}:{port}")
        except OSError as e:
            log.error("Serveur TCP %s:%s impossible : %s", host, port, e)
            self.post("tcp", text=f"TCP : port {port} indisponible")

    async def _tcp_client(self, reader, writer):
        peer = writer.get_extra_info("peername")
        log.info("TCP : connexion de %s", peer)
        sess = {"chan": None, "key": None, "auth": not self.tcp_password}

        def out(line=""):
            writer.write((line + "\r\n").encode("utf-8"))

        out("+OK TiltoCore pret (HELP pour l'aide)")
        try:
            await writer.drain()
            while True:
                raw = await reader.readline()
                if not raw:
                    break
                line = raw.decode("utf-8", "replace").strip().lstrip("\ufffd")
                if not line:
                    continue
                cmd, _, arg = line.partition(" ")
                try:
                    stop = await self._tcp_cmd(cmd.upper(), arg.strip(), sess, out)
                except Exception as e:
                    log.exception("TCP commande %r", line)
                    out(f"-ERR erreur interne : {e}")
                    stop = False
                await writer.drain()
                if stop:
                    break
        except (ConnectionError, OSError):
            pass
        finally:
            try:
                writer.close()
            except Exception:
                pass
            log.info("TCP : fin de connexion %s", peer)

    def _msg_line(self, m):
        return (f"{m['n']}\t{m['envoi']:{DT_FMT}}\t{m['canal']}\t"
                f"{m['de']}\t{m['texte']}")

    @staticmethod
    def _dot(line):
        return "." + line if line.startswith(".") else line

    def _retr(self, m, out):
        out(f"+OK message {m['n']}")
        out(f"Numero: {m['n']}")
        out(f"Date: {m['envoi']:{DT_FMT}}")
        out(f"Recu: {m['recu']:{DT_FMT}}")
        out(f"Canal: {m['canal']}")
        out(f"De: {m['de']}")
        if m.get("snr") is not None:
            out(f"SNR: {m['snr']}")
        if m.get("sauts") is not None:
            out(f"Sauts: {m['sauts']}")
        out("")
        out(self._dot(m["texte"]))
        out(".")

    def _selection(self, sess):
        return self.store.received(sess["key"])

    async def _tcp_cmd(self, cmd, arg, sess, out):
        if cmd == "QUIT":
            out("+OK au revoir")
            return True
        if cmd == "HELP":
            for l in HELP_TEXT:
                out(self._dot(l))
            out(".")
            return False
        if cmd == "AUTH":
            if not self.tcp_password or arg == self.tcp_password:
                sess["auth"] = True
                out("+OK authentifie")
            else:
                out("-ERR mot de passe incorrect")
            return False
        if not sess["auth"]:
            out("-ERR authentification requise (AUTH motdepasse)")
            return False

        if cmd == "STATUS":
            cur = self.find_chan(str(sess["chan"])) if sess["chan"] is not None else None
            etat = f"CONNECTE {self.my_name}" if self.is_connected() else "DECONNECTE"
            out(f"+OK {etat} canal={cur['idx'] if cur else '*'} "
                f"{cur['name'] if cur else 'tous'} messages={len(self.store.received())} "
                f"dernier={self.store.max_n()}")
        elif cmd == "CHANNELS":
            vis = [c for c in self.channels if not c["empty"]]
            out(f"+OK {len(vis)} canaux")
            for c in vis:
                out(self._dot(f"{c['idx']}\t{c['name'] or 'canal' + str(c['idx'])}"))
            out(".")
        elif cmd == "CHAN":
            if not arg:
                cur = self.find_chan(str(sess["chan"])) if sess["chan"] is not None else None
                out(f"+OK {cur['idx']} {cur['name']}" if cur else "+OK * tous")
            elif arg in ("*", "ALL", "all", "TOUS", "tous"):
                sess["chan"] = None
                sess["key"] = None
                out("+OK * tous les canaux")
            else:
                c = self.find_chan(arg)
                if c:
                    sess["chan"] = c["idx"]
                    sess["key"] = chan_key(c)
                    out(f"+OK {c['idx']} {c['name']}")
                else:
                    out(f"-ERR canal inconnu : {arg}")
        elif cmd == "SEND":
            if sess["chan"] is None:
                out("-ERR choisis d'abord un canal (CHAN numero|#nom)")
            elif not arg:
                out("-ERR message vide")
            else:
                ok, err = await self.send_raw(sess["chan"], arg)
                out("+OK envoye" if ok else f"-ERR {err}")
        elif cmd == "STAT":
            sel = self._selection(sess)
            out(f"+OK {len(sel)} {sel[-1]['n'] if sel else 0}")
        elif cmd in ("LIST", "SINCE"):
            sel = self._selection(sess)
            if cmd == "SINCE":
                if not arg.isdigit():
                    out("-ERR usage : SINCE numero")
                    return False
                sel = [m for m in sel if m["n"] > int(arg)]
            elif arg:
                if not arg.isdigit():
                    out("-ERR usage : LIST [numero]")
                    return False
                m = next((m for m in sel if m["n"] == int(arg)), None)
                out(f"+OK {self._msg_line(m)}" if m else f"-ERR pas de message {arg}")
                return False
            out(f"+OK {len(sel)} messages")
            for m in sel:
                out(self._dot(self._msg_line(m)))
            out(".")
        elif cmd == "RETR":
            if not arg.isdigit():
                out("-ERR usage : RETR numero")
                return False
            m = self.store.get(int(arg))
            if m:
                self._retr(m, out)
            else:
                out(f"-ERR pas de message {arg}")
        elif cmd == "LAST":
            sel = self._selection(sess)
            if sel:
                self._retr(sel[-1], out)
            else:
                out("-ERR aucun message")
        elif cmd == "NOOP":
            out("+OK")
        else:
            out(f"-ERR commande inconnue : {cmd} (HELP)")
        return False


HELP_TEXT = [
    "+OK commandes disponibles :",
    "AUTH motdepasse        s'authentifier (si un mot de passe est configure)",
    "STATUS                 etat de la liaison avec le compagnon",
    "CHANNELS               liste des canaux du compagnon (index<TAB>nom)",
    "CHAN numero|#nom       choisir le canal de travail (CHAN * = tous)",
    "CHAN                   afficher le canal choisi",
    "SEND texte             envoyer un message sur le canal choisi",
    "STAT                   nombre de messages et numero du dernier",
    "LIST                   liste des messages recus",
    "LIST n                 une ligne de liste pour le message n",
    "SINCE n                messages recus dont le numero est > n",
    "RETR n                 lire le message n",
    "LAST                   lire le dernier message recu",
    "NOOP                   ne fait rien (garde la connexion)",
    "QUIT                   fermer la connexion",
    "Format de liste : numero<TAB>date<TAB>canal<TAB>expediteur<TAB>texte",
    "Les numeros sont uniques et croissants (tous canaux confondus).",
    "Les listes multi-lignes se terminent par une ligne contenant un seul point.",
]
