"""TiltoCore — Observateur MQTT : envoi des paquets radio reçus vers un serveur MQTT (ON8AR, etc.).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de
tiltocore.pyw (fenêtres, worker, config…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.12.8 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403


try:
    import paho.mqtt.client as paho_mqtt
except Exception:
    paho_mqtt = None

OBS_DEFAULT = {
    "actif": False,
    "serveur": "",
    "port": 443,
    "transport": "websockets",      # "websockets" ou "tcp"
    "chemin_ws": "/",
    "tls": True,
    "auth": "jeton",                # "jeton" (signé par le module), "motdepasse" ou "aucune"
    "utilisateur": "",
    "motdepasse": "",
    "audience": "",                 # vide = adresse du serveur
    "iata": "",                     # code région à 3 lettres, ex. LGG
    "statut_retenu": True,          # message de statut « retain » (demandé par la plupart des analyseurs)
    "topic_packets": "meshcore/{IATA}/{PUBLIC_KEY}/packets",
    "topic_status": "meshcore/{IATA}/{PUBLIC_KEY}/status",
}
ROUTE_LETTERS = {0: "T", 1: "F", 2: "D", 3: "T"}


def _b64url(data):
    import base64
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


class MqttObserver:
    """Publie les paquets radio reçus par le module vers un serveur MQTT d'analyse."""

    TOKEN_LIFE = 3600

    def __init__(self, worker):
        self.w = worker
        self.cfg = dict(OBS_DEFAULT)
        self.client = None
        self.state = "arrêté"
        self.sent = 0
        self.errors = 0
        self.token_exp = 0
        self.pub = ""
        self.lock = threading.Lock()
        self._status_task = None
        self._renew_task = None

    # ---------------------------------------------------------- outils
    def set_state(self, text):
        self.state = text
        log.info("Observateur MQTT : %s", text)
        self.w.post("obs_state", text=self.summary())

    def summary(self):
        if not self.cfg.get("actif"):
            return "Observateur : arrêté"
        return f"Observateur : {self.state}" + (f" · {self.sent} paquet(s)" if self.sent else "")

    def topic(self, kind):
        t = self.cfg.get("topic_" + kind) or OBS_DEFAULT["topic_" + kind]
        return t.replace("{IATA}", (self.cfg.get("iata") or "XXX").upper()).replace("{PUBLIC_KEY}", self.pub)

    async def make_token(self):
        """Jeton JWT signé par le module (Ed25519), comme meshcoretomqtt / LetsMesh."""
        now = int(time.time())
        aud = self.cfg.get("audience") or self.cfg.get("serveur")
        header = {"alg": "Ed25519", "typ": "JWT"}
        payload = {"publicKey": self.pub, "iat": now, "exp": now + self.TOKEN_LIFE}
        if aud:
            payload["aud"] = aud
        signing_input = (_b64url(json.dumps(header, separators=(",", ":")).encode()) + "." +
                         _b64url(json.dumps(payload, separators=(",", ":")).encode()))
        r = await asyncio.wait_for(self.w.mc.commands.sign(signing_input.encode("utf-8")), timeout=20)
        if r is None or r.type == EventType.ERROR:
            raise RuntimeError(f"le compagnon refuse de signer ({getattr(r, 'payload', '')})")
        sig = (r.payload or {}).get("signature", b"")
        if len(sig) != 64:
            raise RuntimeError(f"signature inattendue ({len(sig)} octets)")
        self.token_exp = payload["exp"]
        return f"{signing_input}.{sig.hex().upper()}"

    def status_message(self, status):
        si = (self.w.mc.self_info or {}) if self.w.mc else {}
        msg = {"status": status, "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
               "origin": si.get("name", self.w.my_name), "origin_id": self.pub,
               "radio": f"{si.get('radio_freq', '?')},{si.get('radio_bw', '?')},{si.get('radio_sf', '?')},"
                        f"{si.get('radio_cr', '?')}",
               "model": getattr(self, "model", "unknown"), "firmware_version": getattr(self, "fw", "unknown"),
               "client_version": f"TiltoCore/{VERSION}"}
        if getattr(self, "stats", None):
            msg["stats"] = self.stats
        return json.dumps(msg, ensure_ascii=False)

    # ---------------------------------------------------------- démarrage / arrêt
    async def apply(self, cfg):
        """(Re)démarre l'observateur selon la configuration."""
        await self.stop()
        self.cfg = dict(OBS_DEFAULT)
        self.cfg.update(cfg or {})
        if not self.cfg.get("actif"):
            self.set_state("arrêté")
            return
        if paho_mqtt is None:
            self.set_state(f"librairie paho-mqtt absente (relance {INSTALLER})")
            return
        if not self.cfg.get("serveur") or not self.cfg.get("iata"):
            self.set_state("à configurer (serveur et code région)")
            return
        if not self.w.is_connected():
            self.set_state("en attente du compagnon")
            return
        await self.start()

    async def start(self):
        mc = self.w.mc
        self.pub = (mc.self_info or {}).get("public_key", "").upper()
        if not self.pub:
            self.set_state("clé publique du compagnon inconnue")
            return
        try:
            d = await self.w._q(mc.commands.send_device_query())
            self.model = (d or {}).get("model", "unknown")
            self.fw = (d or {}).get("ver", "unknown")
        except Exception:
            pass
        c = self.cfg
        user, pwd = None, None
        if c.get("auth") == "jeton":
            try:
                pwd = await self.make_token()
                user = f"v1_{self.pub}"
            except Exception as e:
                self.set_state(f"jeton impossible : {e}")
                return
        elif c.get("auth") == "motdepasse":
            user, pwd = c.get("utilisateur") or None, c.get("motdepasse") or None
        transport = "websockets" if c.get("transport") == "websockets" else "tcp"
        cid = ("tiltocore_" + self.pub[:12]).lower()
        cl = paho_mqtt.Client(paho_mqtt.CallbackAPIVersion.VERSION2, client_id=cid, transport=transport)
        if transport == "websockets":
            cl.ws_set_options(path=c.get("chemin_ws") or "/")
        if c.get("tls"):
            import ssl
            cl.tls_set(cert_reqs=ssl.CERT_REQUIRED)
        if user is not None:
            cl.username_pw_set(user, pwd)
        cl.will_set(self.topic("status"), self.status_message("offline"), qos=0,
                    retain=bool(self.cfg.get("statut_retenu", True)))
        cl.on_connect = self._on_connect
        cl.on_disconnect = self._on_disconnect
        cl.reconnect_delay_set(5, 120)
        self.client = cl
        self.set_state(f"connexion à {c['serveur']}…")
        try:
            cl.connect_async(c["serveur"], int(c.get("port") or 443), keepalive=60)
            cl.loop_start()
        except Exception as e:
            self.set_state(f"connexion impossible : {e}")
            self.client = None
            return
        loop = asyncio.get_event_loop()
        self._status_task = loop.create_task(self._status_loop())
        if c.get("auth") == "jeton":
            self._renew_task = loop.create_task(self._renew_loop())

    async def stop(self):
        for t in (self._status_task, self._renew_task):
            if t:
                t.cancel()
        self._status_task = self._renew_task = None
        cl, self.client = self.client, None
        if cl:
            try:
                cl.publish(self.topic("status"), self.status_message("offline"), qos=0,
                           retain=bool(self.cfg.get("statut_retenu", True))).wait_for_publish(2)
            except Exception:
                pass
            try:
                cl.disconnect()
                cl.loop_stop()
            except Exception:
                pass

    # ---------------------------------------------------------- rappels paho (thread paho)
    def _on_connect(self, client, userdata, flags, reason_code, properties=None):
        if reason_code == 0 or str(reason_code) == "Success":
            self.set_state("connecté")
            client.publish(self.topic("status"), self.status_message("online"), qos=0,
                           retain=bool(self.cfg.get("statut_retenu", True)))
        else:
            self.set_state(f"refusé par le serveur ({reason_code})")

    def _on_disconnect(self, client, userdata, flags, reason_code, properties=None):
        if self.client is client:
            self.set_state(f"déconnecté ({reason_code}), nouvel essai…")

    # ---------------------------------------------------------- tâches périodiques
    async def _status_loop(self):
        while True:
            await asyncio.sleep(300)
            try:
                core = await self.w._q(self.w.mc.commands.get_stats_core()) if self.w.is_connected() else None
                rad = await self.w._q(self.w.mc.commands.get_stats_radio()) if self.w.is_connected() else None
                st = {}
                for src in (core or {}, rad or {}):
                    st.update({k: v for k, v in src.items() if isinstance(v, (int, float))})
                self.stats = st
                if self.client and self.client.is_connected():
                    self.client.publish(self.topic("status"), self.status_message("online"), qos=0,
                                        retain=bool(self.cfg.get("statut_retenu", True)))
            except Exception:
                log.exception("Statut observateur")

    async def _renew_loop(self):
        """Le jeton expire après 1 h : on en signe un nouveau et on se reconnecte."""
        while True:
            await asyncio.sleep(max(60, self.token_exp - time.time() - 300))
            if not (self.client and self.w.is_connected()):
                continue
            try:
                tok = await self.make_token()
                self.client.username_pw_set(f"v1_{self.pub}", tok)
                self.client.reconnect()
                log.info("Observateur MQTT : jeton renouvelé")
            except Exception as e:
                self.set_state(f"renouvellement du jeton impossible : {e}")

    # ---------------------------------------------------------- paquets
    def on_rx(self, p):
        cl = self.client
        if not cl or not cl.is_connected() or not p.get("payload"):
            return
        now = datetime.datetime.now(datetime.timezone.utc)
        loc = datetime.datetime.now()
        raw = p["payload"].upper()
        msg = {"origin": (self.w.mc.self_info or {}).get("name", self.w.my_name) if self.w.mc else self.w.my_name,
               "origin_id": self.pub, "timestamp": now.isoformat(),
               "type": "PACKET", "direction": "rx",
               "time": loc.strftime("%H:%M:%S"), "date": f"{loc.day}/{loc.month}/{loc.year}",
               "len": str(len(raw) // 2), "packet_type": str(p.get("payload_type", "")),
               "route": ROUTE_LETTERS.get(p.get("route_type"), "F"),
               "payload_len": str(len(p.get("pkt_payload") or b"") if isinstance(p.get("pkt_payload"), (bytes, bytearray))
                                  else max(0, len(raw) // 2 - 2 - len(p.get("path") or "") // 2)),
               "raw": raw,
               "SNR": f"{p['snr']:g}" if p.get("snr") is not None else "",
               "RSSI": str(p.get("rssi", "")),
               }
        if p.get("pkt_hash") is not None:
            msg["hash"] = f"{p['pkt_hash']:08X}"
        if msg["route"] == "D" and p.get("path"):
            msg["path"] = str(p["path"]).upper()
        try:
            r = cl.publish(self.topic("packets"), json.dumps(msg, ensure_ascii=False), qos=0)
            if r.rc == 0:
                self.sent += 1
                if self.sent % 20 == 1:
                    self.w.post("obs_state", text=self.summary())
            else:
                self.errors += 1
        except Exception:
            self.errors += 1
