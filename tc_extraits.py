"""TiltoCore — modules extraits : clé, nom, firmware et réglages des répéteurs lus en USB ou par la radio, gardés dans
modules_extraits.json ; remise dans un module branché, et changement de firmware MeshCore officiel <-> ZephCore en
gardant l'identité et un maximum de réglages (les commandes de la console sont les mêmes).

Module séparé de tiltocore.pyw (le fichier à lancer). Les fonctions et classes communes de tiltocore.pyw et des autres
modules (tc_preparation, tc_firmware, tc_carte…) y sont reliées au démarrage par tiltocore.pyw.
Fait partie de TiltoCore 1.14.0 — à garder avec tiltocore.pyw de la même version.
(c) Tilto / Pascal Duc — https://tchiniss.net/ — licence CC BY-NC-SA 4.0
"""
from tc_commun import *  # noqa: F401,F403

EXTRAITS_FILE = os.path.join(APP_DIR, "modules_extraits.json")          # sur ce PC uniquement, jamais publié
_EXTRAITS_LOCK = threading.RLock()
# réglages communs aux deux firmwares, dans l'ordre où ils sont remis (adc.multiplier : propre au firmware, pas repris)
EXTRAIT_KEYS = ("name", "radio", "tx", "lat", "lon", "advert.loc", "owner.info", "guest.password", "ro.password", "repeat",
                "path.hash.mode", "loop.detect", "advert.interval", "flood.advert.interval", "flood.max",
                "flood.max.unscoped", "flood.max.advert", "txdelay", "direct.txdelay", "rxdelay", "af", "int.thresh",
                "agc.reset.interval", "multi.acks", "radio.rxgain")
EXTRAIT_SECRETS = ("guest.password", "ro.password")
EXTRAIT_ELEMENTS = ("carte",) + EXTRAIT_KEYS + ("régions", "droits d'accès")      # chacun a sa date et sa source
EXTRAIT_FRAIS = 3600                             # s : un élément lu depuis moins longtemps n'est pas relu par la radio


# ---------------------------------------------------------------- le fichier
def extraits_lire():
    """{clé publique: extraction} ; les mots de passe sont rendus en clair."""
    with _EXTRAITS_LOCK:
        try:
            with open(EXTRAITS_FILE, encoding="utf-8") as fh:
                d = json.load(fh).get("modules") or {}
        except FileNotFoundError:
            return {}
    for x in d.values():
        for k in EXTRAIT_SECRETS:
            if (x.get("reglages") or {}).get(k):
                x["reglages"][k] = debrouiller(x["reglages"][k])
        for c in x.get("canaux") or []:
            c["cle"] = debrouiller(c.get("cle") or "")
    return d


def _extraits_ecrire(d):
    d = json.loads(json.dumps(d))
    for x in d.values():
        for k in EXTRAIT_SECRETS:
            if (x.get("reglages") or {}).get(k):
                x["reglages"][k] = brouiller(x["reglages"][k])
        for c in x.get("canaux") or []:          # la clé d'un canal privé donne accès à ses messages
            c["cle"] = brouiller(c.get("cle") or "")
    ecrire_json(EXTRAITS_FILE, {
        "_info": "Modules lus par TiltoCore (USB ou radio) : clé publique, nom, firmware, réglages. Les clés "
                 "privées sont dans cles_privees.json. Fichier personnel : ne pas le publier.",
        "modules": d})


def dates_de(x):
    """{élément: [date, "radio" ou "USB"]} : quand et comment chaque élément a été lu (anciens fichiers : date de l'ensemble)."""
    if x.get("dates") is not None:
        return dict(x["dates"])
    lus = [k for k in x.get("reglages") or {}] + [n for n, k in (("carte", "carte"), ("régions", "regions"),
                                                                 ("droits d'accès", "acces")) if x.get(k)]
    if x and not x.get("manque"):                # lecture complète : le reste n'existe pas dans ce firmware
        lus = EXTRAIT_ELEMENTS
    return {k: [x.get("lu_le") or "", x.get("source") or "?"] for k in lus if k in EXTRAIT_ELEMENTS}


def bilan_extrait(x):
    """(nombre d'éléments lus, date la plus ancienne, la plus récente, sources)."""
    d = [v for k, v in dates_de(x).items() if k in EXTRAIT_ELEMENTS]
    t = sorted(v[0] for v in d if v[0]) or [""]
    return len(d), t[0], t[-1], " + ".join(sorted({v[1] for v in d}))


def ages_differents(x):
    """Texte d'avertissement si les éléments n'ont pas à peu près le même âge (plus d'un jour d'écart), sinon ""."""
    _n, a, b, _s = bilan_extrait(x)
    try:
        ecart = datetime.datetime.strptime(b, DT_FMT) - datetime.datetime.strptime(a, DT_FMT)
    except ValueError:
        return ""
    return f"éléments lus à des dates différentes, du {date_fr(a)} au {date_fr(b)}" if ecart.total_seconds() > 86400 else ""


def extrait_noter(x):
    """Ajoute ou complète une extraction, reconnue par sa clé publique : radio et USB se complètent. Une lecture partielle
    n'efface pas ce qu'une autre avait lu."""
    x = dict(x)
    pub, prive = x["cle"].lower(), x.pop("prive", None)      # la clé privée va dans cles_privees.json, brouillée
    with _EXTRAITS_LOCK:
        d = extraits_lire()                      # fichier illisible : l'erreur remonte, rien n'est écrasé
        o = d.get(pub) or {}
        n = dict(o, **{k: v for k, v in x.items() if v not in (None, "", {}, [])})
        n["reglages"] = dict(o.get("reglages") or {}, **(x.get("reglages") or {}))
        dates = dates_de(o)
        if o and x.get("version") and x["version"] != o.get("version"):       # autre firmware : il connaît peut-être plus de réglages
            dates = {k: v for k, v in dates.items() if k not in EXTRAIT_KEYS or k in n["reglages"]}
        n["dates"] = dict(dates, **(x.get("dates") or {}))
        if "régions" in (x.get("dates") or {}):  # relues en entier : une région ou un défaut enlevé l'est ici aussi
            n.update({k: x[k] for k in ("region_defaut", "region_maison") if k in x})
        n["manque"] = [k for k in EXTRAIT_ELEMENTS if k not in n["dates"]]    # jamais lu, même une autre fois
        d[pub] = n
        _extraits_ecrire(d)
    if prive:
        priv_key_garder(pub, prive, x.get("nom") or "", 3 if x.get("type") == "room server" else 2)
    return n


def noter_compagnon(x):
    """Extraction d'un compagnon : lue d'un coup. Ce qui n'a pas pu être lu cette fois garde l'ancienne valeur."""
    x = dict(x)
    prive = x.pop("prive", None)
    with _EXTRAITS_LOCK:
        d = extraits_lire()
        o = d.get(x["cle"]) or {}
        d[x["cle"]] = dict(o if o.get("type") == "compagnon" else {}, **{k: v for k, v in x.items() if v is not None})
        _extraits_ecrire(d)
    if prive:
        priv_key_garder(x["cle"], prive, x.get("nom") or "", 1)
    return d[x["cle"]]


def _simple(v):
    """Valeur enregistrable en JSON (octets en hexadécimal)."""
    if isinstance(v, (bytes, bytearray)):
        return bytes(v).hex()
    if isinstance(v, dict):
        return {str(k): _simple(y) for k, y in v.items()}
    if isinstance(v, (list, tuple)):
        return [_simple(y) for y in v]
    return v if v is None or isinstance(v, (str, int, float, bool)) else str(v)


async def extraire_compagnon(app, dire=lambda quoi, fait, total: None):
    """Lit toute la configuration du compagnon connecté, sans passer par la radio, et la garde. dire : avancement."""
    return await lire_compagnon(app.worker, dire)


class CompagnonUsb:
    """Compagnon ouvert directement par l'USB (« Installer un module »), lu comme celui de TiltoCore."""
    max_channels, fw_compagnon, default_scope = None, "", None

    def __init__(self, mc, port):
        self.mc, self.target = mc, "serial:" + port

    def is_connected(self):
        return True

    async def _q(self, coro, timeout=6):
        try:
            r = await asyncio.wait_for(coro, timeout=timeout)
        except Exception as e:
            log.info("Commande compagnon USB : %s", e)
            return None
        return None if r is None or r.type == EventType.ERROR else r.payload if r.payload is not None else {}


async def garder_compagnon_usb(q, mc, port):
    """Garde la configuration et les clés d'un compagnon ouvert par l'USB. Un échec est seulement signalé. Vrai si tout y est."""
    try:
        q.say("Extraction de la configuration et des clés…\n")
        w = CompagnonUsb(mc, port)
        await w._q(mc.commands.send_appstart())      # nom et radio viennent peut-être de changer
        fn = getattr(mc.commands, "get_default_flood_scope", None)
        w.default_scope = ((await w._q(fn()) if fn else None) or {}).get("scope_name") or None
        x = await lire_compagnon(w, lambda *a: None)
        manque = [m for m in x.get("manque") or []]
        if manque:
            q.say(f"Configuration gardée sur ce PC, mais pas lu : {', '.join(manque)}.\n", "warn")
        else:
            q.say(f"Configuration, clé publique et clé privée de « {x['nom']} » ({x['cle'][:8]}…) gardées sur ce PC.\n", "ok")
        return not manque
    except Exception as e:
        log.warning("Configuration du compagnon pas gardée : %s", e)
        q.say(f"Configuration pas gardée : {e or 'pas de réponse'}.\n", "warn")
        return False


def sauver_compagnon_usb(q, port):
    """Bouton « Extraire maintenant » pour un compagnon USB."""
    async def seq():
        from meshcore import MeshCore
        mc = await asyncio.wait_for(MeshCore.create_serial(port, 115200, auto_reconnect=False), timeout=15)
        if mc is None:
            raise RuntimeError("le compagnon USB ne répond pas")
        try:
            return await garder_compagnon_usb(q, mc, port)
        finally:
            try:
                await mc.disconnect()
            except Exception:
                pass
    return asyncio.run(seq())


def etat_sauvegarde(pub):
    """Ce que TiltoCore garde de ce module : (texte, complet)."""
    try:
        x = extraits_lire().get((pub or "").lower())
    except Exception as e:
        log.warning("Modules extraits : %s", e)
        return "La liste des modules extraits est illisible.", False
    prive = bool(cle_privee_de((pub or "").lower()))
    if not x:
        return ("Pas encore extrait" + (" (sa clé privée est déjà gardée)." if prive else ".")), False
    return (f"Extrait le {date_fr(x.get('lu_le'))} : configuration, clé publique" + (
        " et clé privée." if prive else ". Clé privée pas gardée.")), prive


async def lire_compagnon(w, dire):
    """Lecture commune : w est le compagnon de TiltoCore (worker) ou un CompagnonUsb."""
    mc = w.mc
    if mc is None or not w.is_connected():
        raise RuntimeError("compagnon non connecté")
    c, si, manque = mc.commands, _simple(dict(mc.self_info or {})), []
    pub = str(si.get("public_key") or "").lower()
    if len(pub) != 64:
        raise RuntimeError("clé publique du compagnon inconnue")

    async def lire(quoi, nom, *a, delai=8, **k):
        fn = getattr(c, nom, None)
        r = await w._q(fn(*a, **k), timeout=delai) if fn else None
        if r is None and quoi:
            manque.append(quoi)
        return _simple(r)
    dire("réglages", 0, 0)
    dev = await lire("firmware", "send_device_query") or {}
    reg = {k: v for k, v in si.items() if k not in ("public_key", "max_tx_power")}
    if isinstance(dev.get("path_hash_mode"), int):
        reg["path_hash_mode"] = dev["path_hash_mode"]
    for nom, pre in (("get_autoadd_config", "autoadd_"), ("get_tuning", ""), ("get_custom_vars", "")):     # selon le firmware
        reg.update({pre + k: v for k, v in (await lire("", nom) or {}).items()})
    canaux, fini = [], False
    nb = int(dev.get("max_channels") or w.max_channels or 40)
    for i in range(nb):
        dire("canaux", i + 1, nb)
        try:
            r = await asyncio.wait_for(c.get_channel(i), timeout=6)
        except Exception:
            break
        if r is None or r.type == EventType.ERROR:
            fini = i > 0 and r is not None
            break
        n, k = r.payload.get("channel_name", ""), _simple(r.payload.get("channel_secret") or b"")
        if n or k.strip("0"):
            canaux.append({"place": i, "nom": n, "cle": k})
    else:
        fini = True
    if not fini:
        manque.append("canaux")
    recus = 0

    def un_contact(_ev):
        nonlocal recus
        recus += 1
        dire("contacts", recus, int(getattr(getattr(mc, "_reader", None), "contact_nb", 0) or 0))
    dire("contacts", 0, 0)
    abo = mc.subscribe(EventType.NEXT_CONTACT, un_contact) if hasattr(mc, "subscribe") else None
    try:
        cts = await lire("contacts", "get_contacts", delai=60, timeout=30)
    finally:
        if abo is not None:
            abo.unsubscribe()
    dire("clé privée", 0, 0)
    prive = None
    try:
        r = await asyncio.wait_for(c.export_private_key(), timeout=10)
        if r is not None and r.type == EventType.PRIVATE_KEY:
            prive = bytes(r.payload["private_key"]).hex()
            if ed_expand(prive)[2].hex() != pub:
                prive = None
    except Exception as e:
        log.info("Extraction du compagnon, clé privée : %s", e or "pas de réponse")
    if not prive:
        manque.append("clé privée")
    ver = str(dev.get("ver") or w.__dict__.get("fw_compagnon") or "")
    x = {"cle": pub, "nom": si.get("name") or "", "type": "compagnon", "firmware": "ZephCore" if fw_zeph(ver) else "MeshCore",
         "version": ver or None, "carte": dev.get("model") or None, "lu_le": datetime.datetime.now().strftime(DT_FMT),
         "source": "USB" if str(getattr(w, "target", "")).startswith("serial:") else "Bluetooth",
         "reglages": reg, "region_defaut": str(w.default_scope or "").lstrip("#"), "canaux": canaux if fini else None,
         "contacts": None if cts is None else list(cts.values()), "manque": manque, "prive": prive}
    return noter_compagnon(x)


def extrait_supprimer(pub):
    with _EXTRAITS_LOCK:
        d = extraits_lire()
        d.pop(pub, None)
        _extraits_ecrire(d)


def cle_privee_de(pub):
    """Clé privée connue de ce module, seulement si elle donne bien cette clé publique ; sinon ""."""
    prv = (priv_keys_load().get(pub) or {}).get("prive") or ""
    try:
        return prv if prv and ed_expand(prv)[2].hex() == pub else ""
    except Exception:
        return ""


# ---------------------------------------------------------------- lecture
def _valeur(rep):
    """Valeur d'une réponse à « get … » (« > valeur »), None si le firmware ne connaît pas ce réglage."""
    t = str(rep or "").strip()
    return t[1:].strip() if t.startswith(">") else None


def _refus(rep):
    """Vrai si la réponse à une commande est vide ou un refus. Seul le début compte : un nom peut contenir « err »."""
    return not str(rep or "").strip() or bool(re.match(r"[>\s]*(err|unknown|invalid|\?\?|erreur|not supported|can't)", str(rep), re.I))


def lire_arbre(txt):
    """Réponse de « region » -> ([{"nom", "parent", "flood"}], maison, complet). Un espace par niveau, ^ = maison, F = flood ;
    la réponse est coupée à 160 caractères par le firmware : la dernière ligne est alors laissée de côté."""
    t = str(txt or "").replace("\r", "")
    t = re.sub(r"^\s*>\s?", "", t).lstrip("\n")
    lignes = [x for x in t.split("\n") if x.strip()]
    complet = len(t.rstrip("\n").encode("utf-8")) < 155
    if not complet:
        lignes = lignes[:-1]
    out, pile, maison = [], [], ""
    for ln in lignes:
        m = re.match(r"^( *)(\S+?)(\^?)(?:\s+(F))?\s*$", ln)
        if not m:
            continue
        niv, nom = len(m.group(1)), m.group(2)
        pile = pile[:niv]
        out.append({"nom": nom, "parent": pile[-1] if pile else "", "flood": bool(m.group(4))})
        pile.append(nom)
        if m.group(3):
            maison = nom
    return out, maison, complet


def completer_regions(regs, allowed, denied, detail):
    """Arbre coupé : ajoute les régions des listes « region list », avec leur parent (detail(nom) -> « nom (parent) F »)."""
    connus = {r["nom"] for r in regs}
    for txt, flood in ((allowed, True), (denied, False)):
        for nom in re.split(r"[,\s]+", re.sub(r"^\s*>?\s*", "", str(txt or ""))):
            nom = nom.strip()
            if nom and nom not in connus and nom != "*" and not nom.startswith("-") and detail:
                m = re.search(r"\((\S+)\)", str(detail(nom) or ""))
                regs.append({"nom": nom, "parent": m.group(1).lstrip("#") if m else "*", "flood": flood})
                connus.add(nom)
    return regs


def _ouvre(port):
    """Port de la console. DTR baissé pour un ESP32 (sinon il redémarre), levé pour ZephCore (il attend le PC)."""
    import serial
    s = serial.Serial()
    s.port, s.baudrate, s.timeout = port, 115200, 0.2
    vid = next((x["vid"] for x in usb_ports() if x["port"] == port), None)
    s.dtr = vid == 0x2FE3
    s.rts = False
    s.open()
    return s


def _apres_fleche(raw):
    """Réponse brute après « -> », sur plusieurs lignes (cli_reply ne garde que la première)."""
    t = raw.decode("utf-8", "replace")
    return t.split("->", 1)[1].rstrip() if "->" in t else ""


def extraire_usb(port, say=lambda *a: None):
    """Lit tout ce qui peut l'être par la console USB d'un répéteur. Lève une erreur si la clé n'est pas lisible."""
    with _ouvre(port) as s:
        time.sleep(0.4)
        _ser_read(s, 0.6)
        cli_send(s, "", 0.4)

        def ask(c, w=1.0):
            return cli_reply(cli_send(s, c, w))
        ver = ask("ver", 1.5)
        if not re.match(r"[>\s]*v?\d+\.\d+", ver):
            raise RuntimeError("la console du module ne répond pas (« ver »)")
        prv, pub = (_valeur(ask("get prv.key")) or "").lower(), (_valeur(ask("get public.key")) or "").lower()
        if not re.fullmatch(r"[0-9a-f]{128}", prv):
            raise RuntimeError("clé privée illisible par l'USB (firmware trop ancien ?)")
        calc = ed_expand(prv)[2].hex()
        if pub and pub != calc:
            raise RuntimeError("la clé privée lue ne correspond pas à la clé publique du module : lecture mauvaise, réessaie")
        role = (_valeur(ask("get role")) or "").lower()
        carte = ask("board").lstrip("> ").strip()
        reg = {}
        for k in EXTRAIT_KEYS:
            v = _valeur(ask(f"get {k}"))
            if v is not None:
                reg[k] = v
        say(f"  {len(reg)} réglages lus\n")
        acces = [{"cle": m.group(2).lower(), "droit": int(m.group(1), 16)} for m in re.finditer(
            r"\b([0-9A-Fa-f]{2}) ([0-9A-Fa-f]{64})\b", cli_send(s, "get acl", 2.0, stop=False).decode("utf-8", "replace"))]
        regs, maison, complet = lire_arbre(_apres_fleche(cli_send(s, "region", 1.5, stop=False)))
        if not complet:
            completer_regions(regs, ask("region list allowed"), ask("region list denied"), lambda n: ask(f"region get {n}"))
        dft = parse_scope_reply(ask("region default"), "scope is")
        home = parse_scope_reply(ask("region home"), "home is")
        say(f"  {len(acces)} droit(s) d'accès, {max(0, len(regs) - 1)} région(s) lus\n")
    v, le = ver.lstrip("> ").strip(), datetime.datetime.now().strftime(DT_FMT)
    lus = [k for k in EXTRAIT_ELEMENTS if k != "régions" or regs]
    return {"dates": {k: [le, "USB"] for k in lus}, "cle": calc, "prive": prv, "nom": reg.get("name", ""), "type": "room server" if "room" in role else "répéteur",
            "firmware": "ZephCore" if fw_zeph(v) else "MeshCore", "version": v.split()[0], "carte": carte,
            "source": "USB", "lu_le": le, "reglages": reg, "acces": acces,
            "regions": regs, "region_defaut": dft or "", "region_maison": home or maison}


EXTRAIT_ESSAIS = (12, 18, 25, 40)  # secondes d'attente : par la radio, un paquet perdu est normal


class _Muet(RuntimeError):
    """Le répéteur ne répond plus : on garde ce qui a déjà été lu."""


def garder_module_usb(q, port):
    """Après une installation ou une configuration : garde la clé privée et la configuration du module branché. Un échec est
    seulement signalé, le module est déjà prêt."""
    try:
        q.say("Extraction de la configuration et des clés…\n")
        attendre_console(q, port, delai=40)
        x = extraire_usb(port)
        extrait_noter(x)
        q.say(f"Configuration, clé publique et clé privée de « {x['nom'] or 'ce module'} » ({x['cle'][:8]}…) gardées sur ce "
              "PC.\n", "ok")
        return True
    except Exception as e:
        log.warning("Configuration du module pas gardée : %s", e)
        q.say(f"Configuration et clés pas gardées : {e or 'pas de réponse'}. « Extraire maintenant » permet de réessayer.\n", "warn")
        return False


async def extraire_radio(app, key, name, typ, dire):
    """Même lecture à distance (connexion administrateur), reprise là où une précédente s'était arrêtée. La clé privée ne se lit pas par la radio, c'est voulu.
    dire(fait, total, commande, essai) : avancement, appelé avant chaque envoi et une fois à la fin."""
    app.worker._extraction = True                # la lecture automatique des régions voisines attend
    try:
        return await _extraire_radio(app, key, name, typ, dire)
    finally:
        app.worker._extraction = False


def a_lire(o):
    """Ordre de lecture par la radio : d'abord ce qui n'a jamais été lu, puis le plus ancien. Ce qui a moins d'une heure est
    sauté (reprise d'une extraction arrêtée), sauf si tout est récent : relecture complète demandée."""
    d = dates_de(o)
    limite = (datetime.datetime.now() - datetime.timedelta(seconds=EXTRAIT_FRAIS)).strftime(DT_FMT)
    return [k for k in sorted(EXTRAIT_ELEMENTS, key=lambda k: d.get(k, [""])[0]) if k not in d or d[k][0] < limite] \
        or list(EXTRAIT_ELEMENTS)


async def _extraire_radio(app, key, name, typ, dire):
    w, rate, pub = app.worker, 0, key.lower()
    o = extraits_lire().get(pub) or {}
    fait, total = 0, 1

    async def ask(c):
        nonlocal rate, fait
        r = ""
        for essai, delai in enumerate(EXTRAIT_ESSAIS, 1):     # lectures seules : les répéter est sans risque
            if not app.connected:
                raise _Muet("compagnon déconnecté") if fait else RuntimeError("compagnon déconnecté")
            dire(fait, total, c, essai)
            try:                                 # même étiquette à chaque essai : une réponse tardive reste bonne
                r = await w.admin_cmd(key, c, name, typ, delai=delai, etiq=f"{fait % 100:02d}")
            except Exception as e:
                r = f"Erreur : {e or 'pas de réponse'}"
            if not r.startswith("Erreur :"):
                break
        fait += 1
        rate = rate + 1 if r.startswith("Erreur :") else 0
        if rate and fait == 1:
            raise RuntimeError(f"le répéteur n'a pas répondu ({len(EXTRAIT_ESSAIS)} essais). Paquets perdus, ou session admin "
                               "expirée : reconnecte-toi au répéteur et réessaie")
        if rate >= 3:
            raise _Muet(f"le répéteur ne répond plus (arrêté à {fait}/{total})")
        return r
    ver = (await ask("ver")).lstrip("> ").strip()
    if not re.match(r"v?\d+\.\d+", ver):
        raise RuntimeError(f"réponse inattendue à « ver » : « {ver[:80]} »")
    w.note_firmware(key, ver)
    tete = {"cle": pub, "type": "room server" if typ == 3 else "répéteur", "firmware": "ZephCore" if fw_zeph(ver) else "MeshCore",
            "version": ver.split()[0], "source": "radio"}
    plan = a_lire(o) if o.get("version") in (None, "", tete["version"]) else list(EXTRAIT_ELEMENTS)
    total += len(plan) + (2 if "régions" in plan else 0)      # régions : arbre, défaut, maison
    n = None

    def noter(quoi, **champs):
        """Chaque élément est enregistré dès qu'il est lu, avec son heure."""
        nonlocal n
        le = datetime.datetime.now().strftime(DT_FMT)
        n = extrait_noter(dict(tete, nom=(champs.get("reglages") or {}).get("name") or o.get("nom") or name, lu_le=le,
                               dates={quoi: [le, "radio"]}, **champs))
        o.update(n)

    async def lire_reglage(k):
        r = await ask(f"get {k}")
        if not r.startswith("Erreur :"):         # lu, ou réglage inconnu de ce firmware
            v = _valeur(r)
            noter(k, reglages={} if v is None else {k: v})

    async def lire_carte():
        r = await ask("board")
        if not r.startswith("Erreur :"):
            r = r.lstrip("> ").strip()
            noter("carte", carte="" if _refus(r) else r)

    async def lire_regions():
        nonlocal total
        r = await ask("region")
        if r.startswith("Erreur :"):
            return
        regs, maison, complet = lire_arbre(r)
        if not complet:
            total += 2
            allowed, denied = await ask("region list allowed"), await ask("region list denied")
            det = {}
            connus = {r["nom"] for r in regs}
            noms = [n for n in dict.fromkeys(re.split(r"[,\s>]+", allowed + "," + denied))
                    if n and n != "*" and n not in connus and not n.startswith("-")]
            total += len(noms)
            for n in noms:
                det[n] = await ask(f"region get {n}")
            for n in [n for n in noms if det[n].startswith("Erreur :")]:
                total += 1
                det[n] = await ask(f"region get {n}")
            if any(t.startswith("Erreur :") for t in (allowed, denied, *det.values())):
                return                           # arbre incomplet : un parent faux serait pire que rien
            completer_regions(regs, allowed, denied, det.get)
        d, h = await ask("region default"), await ask("region home")
        if regs and not d.startswith("Erreur :") and not h.startswith("Erreur :"):
            noter("régions", regions=regs, region_defaut=parse_scope_reply(d, "scope is") or "",
                  region_maison=parse_scope_reply(h, "home is") or maison)

    async def lire_acces():
        nonlocal fait
        dire(fait, total, "droits d'accès", 1)
        fait += 1
        try:
            lus = await w.admin_acl(key, name, typ)
        except Exception as e:
            log.info("Extraction par radio, droits d'accès : %s", e)
            return
        if lus is None:
            return
        nodes, acces = w.nb.snapshot()[0], []
        for e in lus:
            k = str(e["key"]).lower()
            if len(k) < 64:                      # le répéteur ne donne que le début : complété si ce nœud est connu
                mine = ((w.mc.self_info or {}).get("public_key") or "").lower() if w.mc else ""
                hits = {x for x in [mine] + [str(n.get("cle") or "").lower() for n in nodes.values()]
                        if len(x) == 64 and x.startswith(k)}
                k = hits.pop() if len(hits) == 1 else k
            acces.append({"cle": k, "droit": int(e["perm"])})
        noter("droits d'accès", acces=acces)

    async def lire(k):
        await {"carte": lire_carte, "régions": lire_regions, "droits d'accès": lire_acces}.get(k, lambda: lire_reglage(k))()
    arret, debut = "", datetime.datetime.now().strftime(DT_FMT)
    try:
        for k in plan:
            await lire(k)
        perdus = [k for k in plan if k in EXTRAIT_KEYS and dates_de(o).get(k, [""])[0] < debut]    # une 2e chance
        total += len(perdus)
        for k in perdus:
            await lire(k)
    except _Muet as e:
        arret = str(e)
    if n is None:
        raise RuntimeError(arret or "aucun élément lu")
    dire(total, total, "", 1)
    return {"reglages": {}, "regions": [], "acces": [], **n}, n["manque"], arret


# ---------------------------------------------------------------- remise
def commandes_remise(x, prive="", pwd=""):
    """Commandes de console qui remettent une extraction dans un module (clé d'abord, régions enregistrées à la fin)."""
    reg = x.get("reglages") or {}
    c = [f"set prv.key {prive}"] if prive else []
    if pwd:                                      # avant ro.password : ils doivent être différents
        c.append(f"password {pwd}")
    c += [f"set {k} {reg[k]}" for k in EXTRAIT_KEYS if reg.get(k) not in (None, "")]
    c += [f"setperm {a['cle']} {a['droit']}" for a in x.get("acces") or [] if len(a["cle"]) == 64 and a["droit"]]
    regs = x.get("regions") or []
    for r in regs:
        if r["nom"] != "*":
            c.append(f"region put {r['nom']} {r['parent'] or '*'}")
        c.append(f"region {'allowf' if r['flood'] else 'denyf'} {r['nom']}")
    if regs:
        if x.get("region_maison"):
            c.append(f"region home {x['region_maison']}")
        c.append("region save")
        if x.get("region_defaut"):
            c.append(f"region default {x['region_defaut']}")
    return c


COPIE_SANS = ("name", "lat", "lon", "owner.info")        # propres à chaque module : jamais dans une copie


def modeles_copies():
    """Modèles de configuration tirés des modules extraits : {"Copie de <nom>": modèle}. Sans nom, clés, position, propriétaire,
    droits d'accès ni mot de passe admin ; régions comprises. Compagnon : tous ses réglages."""
    out = {}
    for pub, x in sorted(extraits_lire().items(), key=lambda kv: kv[1].get("lu_le") or "", reverse=True):
        if x.get("type") == "compagnon":
            r, c = x.get("reglages") or {}, []
            rd = [r.get(k) for k in ("radio_freq", "radio_bw", "radio_sf", "radio_cr")]
            if all(isinstance(v, (int, float)) for v in rd):
                c.append("radio " + " ".join(f"{v:.6g}" for v in rd))
            if isinstance(r.get("tx_power"), int):
                c.append(f"tx {r['tx_power']}")
            if x.get("region_defaut"):
                c.append(f"region {x['region_defaut']}")
            if isinstance(r.get("path_hash_mode"), int):
                c.append(f"hash {r['path_hash_mode'] + 1}")
            if r.get("adv_loc_policy") is not None:
                c.append("partage " + ("oui" if r["adv_loc_policy"] else "non"))
            if isinstance(r.get("multi_acks"), int):
                c.append(f"multiacks {r['multi_acks']}")
            tm = [r.get("telemetry_mode_" + k) for k in ("base", "loc", "env")]
            if all(isinstance(v, int) for v in tm):
                c.append("acces-telemetrie " + " ".join(map(str, tm)))
            if r.get("manual_add_contacts") is not None:
                c.append("ajout-manuel " + ("oui" if r["manual_add_contacts"] else "non"))
            if isinstance(r.get("autoadd_config"), int):
                c.append(f"ajout-auto {r['autoadd_config']}" + (f" {r['autoadd_max_hops']}" if isinstance(
                    r.get("autoadd_max_hops"), int) else ""))
            if isinstance(r.get("rx_delay"), int) and isinstance(r.get("airtime_factor"), int):
                c.append(f"delais {r['rx_delay']} {r['airtime_factor']}")
            if c:
                n = f"Copie de {x.get('nom') or pub[:8]}"
                out[n if n not in out else f"{n} [{pub[:4]}]"] = {
                    "type": "compagnon", "module": pub, "commandes": c, "copie": f"Copie des réglages lus le {date_fr(x.get('lu_le'))}, sans nom, "
                    "clés, position, canaux ni contacts."}
            continue
        reg = {k: v for k, v in (x.get("reglages") or {}).items() if k not in COPIE_SANS}
        if not reg:
            continue
        manque = [k for k in x.get("manque") or [] if k not in COPIE_SANS + ("carte", EXTRAIT_ELEMENTS[-1])]
        n = f"Copie de {x.get('nom') or pub[:8]}"
        out[n if n not in out else f"{n} [{pub[:4]}]"] = {
            "type": "repeteur", "copie": f"Copie de la configuration lue le {date_fr(x.get('lu_le'))}, sans nom, clés, position, "
            "propriétaire ni droits d'accès." + (f" INCOMPLÈTE, jamais lu : {', '.join(manque)}." if manque else ""),
            "commandes": commandes_remise(dict(x, reglages=reg, acces=[]))}
    return out


def canaux_copies(par_module=None):
    """Modèles « Canaux et contacts » tirés des compagnons extraits : {"Canaux de <nom>": lignes} et {"Canaux et contacts de
    <nom>": lignes}. par_module (dict) reçoit {clé du compagnon: "Canaux de <nom>"}. Contacts : favoris puis plus récents d'abord, au cas où la liste du compagnon d'arrivée se remplit."""
    out = {}
    for pub, x in sorted(extraits_lire().items(), key=lambda kv: kv[1].get("lu_le") or "", reverse=True):
        if x.get("type") != "compagnon":
            continue
        ch, ct = [], []
        for c in x.get("canaux") or []:
            n, k = str(c.get("nom") or "").strip(), str(c.get("cle") or "").lower()
            if n.startswith("#"):
                ch.append(f"canal {n}")
            elif n and re.fullmatch(r"[0-9a-f]{32}", k):
                ch.append(f"canal {n} {k}")
        for c in sorted(x.get("contacts") or [], key=lambda c: (-(int(c.get("flags") or 0) & 1), -int(c.get("lastmod") or 0))):
            k = str(c.get("public_key") or "").lower()
            if re.fullmatch(r"[0-9a-f]{64}", k):
                ct.append(_ligne_contact(c.get("type"), c.get("adv_name"), k, "")["ligne"])
        n = x.get("nom") or pub[:8]
        if f"Canaux de {n}" in out or f"Canaux et contacts de {n}" in out:
            n = f"{n} [{pub[:4]}]"
        if ch:
            out[f"Canaux de {n}"] = ch
            if par_module is not None:
                par_module[pub] = f"Canaux de {n}"
        if ct:
            out[f"Canaux et contacts de {n}"] = ch + ct
    return out


def _pareil(a, b):
    la, lb = ([_num(y) if _num(y) is not None else y.strip().lower() for y in str(v).split(",")] for v in (a, b))
    return len(la) == len(lb) and all(abs(p - q) < 0.002 if isinstance(p, float) and isinstance(q, float) else p == q
                                      for p, q in zip(la, lb))


def comparer_extraits(avant, apres):
    """[(quoi, avant, après)] : tout ce qui n'a pas été remis à l'identique."""
    out = []
    if avant["cle"] != apres["cle"]:
        out.append(("CLÉ", avant["cle"][:12] + "…", apres["cle"][:12] + "…"))
    for k, v in (avant.get("reglages") or {}).items():
        b = (apres.get("reglages") or {}).get(k)
        if b is None:
            if v:
                out.append((k, v, "n'existe pas dans ce firmware"))
        elif not _pareil(v, b):
            out.append((k, v, b or "(vide)"))
    ra, rb = ({r["nom"]: (r["parent"] or "*", r["flood"]) for r in x.get("regions") or []} for x in (avant, apres))
    for n, v in ra.items():
        if rb.get(n) != v:
            out.append((f"région {n}", "relayée" if v[1] else "bloquée", "absente" if n not in rb else "différente"))
    for k, t in (("region_defaut", "région par défaut"), ("region_maison", "région maison")):
        if (avant.get(k) or "") not in ("", "*") and avant.get(k) != apres.get(k):
            out.append((t, avant[k], apres.get(k) or "aucune"))
    pa, pb = ({a["cle"]: a["droit"] for a in x.get("acces") or []} for x in (avant, apres))
    out += [(f"accès {k[:12]}…", str(v), str(pb.get(k, "absent"))) for k, v in pa.items() if v and pb.get(k) != v]
    return out


def attendre_console(q, port, zeph=None, delai=60):
    """Attend que la console réponde à « ver » après un redémarrage. zeph : firmware attendu (True / False / None)."""
    t_end, v = time.time() + delai, ""
    while time.time() < t_end:
        try:
            with _ouvre(port) as s:
                time.sleep(0.3)
                _ser_read(s, 0.4)
                cli_send(s, "", 0.3)
                v = cli_reply(cli_send(s, "ver", 1.5)).lstrip("> ").strip()
            if re.match(r"v?\d+\.\d+", v):
                if zeph is not None and bool(fw_zeph(v)) != zeph:
                    raise RuntimeError(f"le module a toujours {fw_label(v)} : le nouveau firmware n'a pas pris")
                return v
        except OSError as e:
            log.info("Console %s : %s", port, e)
        time.sleep(2)
        if port not in [p["port"] for p in usb_ports()]:
            port = q.wait_port([], port, 10) or port
    raise RuntimeError("la console du module ne répond pas après l'installation")


def remettre_usb(q, port, x, prive, pwd):
    """Envoie une extraction par l'USB, redémarre le module, le relit et affiche le bilan. Renvoie les écarts."""
    cmds, n_ok = [f"time {int(time.time())}"] + commandes_remise(x, prive, pwd), 0
    with _ouvre(port) as s:
        time.sleep(0.4)
        _ser_read(s, 0.6)
        cli_send(s, "", 0.4)
        for c in cmds:
            secret = re.match(r"(password|set (?:prv\.key|guest\.password|ro\.password)) ", c)
            rep = cli_reply(cli_send(s, c, 1.5))
            bon = not _refus(rep)
            if c.startswith("set prv.key") and (not bon or x["cle"][:16] not in rep.lower()):
                raise RuntimeError(f"le module refuse la clé ({rep or 'pas de réponse'}) : rien d'autre n'a été envoyé")
            n_ok += bon
            if not bon:
                if c.startswith("password "):
                    q.say("  ATTENTION : mot de passe admin PAS changé (il doit être différent des mots de passe invité et "
                          "lecture). Un module réinstallé a « password » d'origine : change-le.\n", "err")
                q.say(f"  {secret.group(1) + ' ••••' if secret else c}  ->  {rep or '(pas de réponse)'}\n", "warn")
        q.say(f"{n_ok}/{len(cmds)} commandes acceptées. Redémarrage du module…\n", "ok" if n_ok == len(cmds) else "warn")
        time.sleep(6)                            # les droits d'accès sont écrits quelques secondes plus tard
        cli_reboot(s)
    port = q.after_reboot(port) or port
    attendre_console(q, port)
    q.say("Relecture du module pour vérifier…\n")
    y = extraire_usb(port)
    ec = comparer_extraits(dict(x, cle=x["cle"] if prive else y["cle"]), y)
    if ec:
        q.say(f"\nBilan : {len(ec)} différence(s) avec la configuration d'origine :\n", "warn")
        for quoi, a, b in ec:
            cache = quoi in EXTRAIT_SECRETS
            q.say(f"  {quoi} : {'••••' if cache else a}  →  {'différent' if cache else b}\n", "warn")
    else:
        q.say("\nBilan : tout est identique à la configuration d'origine.\n", "ok")
    return y, ec


# ---------------------------------------------------------------- changement de firmware
ZEPH_ALIAS = {                                   # nom annoncé par MeshCore officiel -> carte ZephCore (même matériel)
    "Heltec T1": "heltec_t1", "LilyGo T-Impulse-Plus": "lilygo_timpulse_plus", "Seeed SenseCAP MeshTracker X1": "meshtracker_x1",
    "Seeed SenseCap Solar": "sensecap_solar", "Seeed Tracker T1000-E": "t1000_e", "Elecrow ThinkNode-M1": "thinknode_m1",
    "Elecrow ThinkNode M3": "thinknode_m3", "Elecrow ThinkNode M6": "thinknode_m6", "Seeed Wio Tracker L1": "wio_tracker_l1",
    "Heltec V4 OLED": "heltec_wifi_lora32_v4", "Heltec V4.3 OLED": "heltec_wifi_lora32_v43",
    "Heltec V4 R8 OLED": "heltec_wifi_lora32_v4_r8", "Xiao C3": "xiao_esp32c3", "Xiao C6": "xiao_esp32c6",
    "Xiao S3 WIO": "xiao_esp32s3"}


def carte_autre_marque(carte, vers_z, boards, tx_max=None):
    """Carte à utiliser dans l'autre firmware, ou None si elle n'est pas sûre (à choisir à la main)."""
    carte = str(carte or "").strip()
    if vers_z:
        g = zeph_carte(carte) or ZEPH_ALIAS.get(carte)
        return g if g in boards else None
    ident = zeph_carte(carte)
    noms = [n for n, z in ZEPH_ALIAS.items() if z == ident] or [carte]
    return fw_guess_board(noms[0], boards, tx_max)


class ChangerFirmware:
    """Boîte « Changer de firmware » de Installer un module (q) : répéteur branché en USB, déjà détecté."""

    def __init__(self, q):
        self.q, d = q, q.det
        self.vers_z = not q.zeph()
        self.cible = "ZephCore (non officiel)" if self.vers_z else "MeshCore officiel"
        self.rel = self.boards = None
        w = self.win = tk.Toplevel(q.win)
        w.title("TiltoCore — changer de firmware")
        w.transient(q.win)
        f = ttk.Frame(w, padding=12)
        f.pack(fill="both", expand=True)
        ttk.Label(f, font=(UI_FONT, 10, "bold"), text=f"{d.get('nom') or 'Répéteur'} : "
                  f"{fw_label((d.get('ver') or '').split(' ')[0])}  →  {self.cible}").pack(anchor="w")
        ttk.Label(f, wraplength=ech(600), justify="left", text=(
            "\nGardés : la clé (même identité sur le réseau), le nom, la radio, la position, le propriétaire, les annonces, les "
            "délais, les régions et les droits d'accès.\nPerdus : le mot de passe admin (illisible : à retaper ici) et les "
            "réglages qui n'existent que dans le firmware actuel.\n\nTout est d'abord lu et enregistré sur ce PC "
            "(modules_extraits.json). Si la clé n'est pas lisible, rien n'est installé.\n")).pack(anchor="w")
        g = ttk.Frame(f)
        g.pack(fill="x")
        ttk.Label(g, text="Carte :").grid(row=0, column=0, sticky="w")
        self.board = tk.StringVar()
        self.cb = ttk.Combobox(g, textvariable=self.board, width=36, state="readonly")
        self.cb.grid(row=0, column=1, sticky="w", padx=6, pady=2)
        self.cb.bind("<<ComboboxSelected>>", lambda e: self.etat())
        self.lbl = ttk.Label(g, text="recherche sur GitHub…", foreground="#a15c00", wraplength=ech(300), justify="left")
        self.lbl.grid(row=0, column=2, sticky="w")
        ttk.Label(g, text="Mot de passe admin :").grid(row=1, column=0, sticky="w")
        self.pwd = tk.StringVar(value=q.pwd.get().strip())
        ttk.Entry(g, textvariable=self.pwd, width=20).grid(row=1, column=1, sticky="w", padx=6, pady=2)
        ttk.Label(g, text="(obligatoire, 15 caractères max)", foreground="#888").grid(row=1, column=2, sticky="w")
        self.pwd.trace_add("write", lambda *a: self.etat())
        b = ttk.Frame(f)
        b.pack(anchor="e", pady=(12, 0))
        self.btn = ttk.Button(b, text="Changer de firmware", command=self.go, state="disabled")
        self.btn.pack(side="left")
        ttk.Button(b, text="Annuler", command=w.destroy).pack(side="left", padx=(6, 0))
        threading.Thread(target=self.charger, daemon=True).start()

    def charger(self):
        try:
            rel, err = (zeph_latest() if self.vers_z else fw_latest("repeater")), None
        except Exception as e:
            rel, err = None, str(e)
        self.q.ui(lambda: self.charge(rel, err))

    def charge(self, rel, err):
        try:
            if not rel:
                self.lbl.configure(text=f"GitHub injoignable : {err}", foreground="#c00000")
                return
            self.rel = rel
            self.boards = zeph_boards(rel["assets"], "repeater") if self.vers_z else fw_boards(rel["assets"], "repeater")
            d = self.q.det
            nrf = {"nrf52": True, "esp32": False}.get(d.get("famille"))
            if nrf is not None:                  # seulement les cartes de la même famille de puce
                self.boards = {b: v for b, v in self.boards.items() if ("uf2" in v) == nrf}
            self.boards = {b: v for b, v in self.boards.items() if "uf2" in v or "merged" in v}
            self.cb.configure(values=sorted(self.boards, key=str.lower))
            c = carte_autre_marque(d.get("carte"), self.vers_z, self.boards, d.get("tx_max"))
            self.board.set(c or "")
            self.lbl.configure(text=f"(d'après « {d.get('carte')} »)" if c else
                               f"« {d.get('carte') or 'carte inconnue'} » : choisis la carte exacte, une autre ne marcherait pas",
                               foreground="#888" if c else "#c00000")
            self.etat()
        except tk.TclError:
            pass

    def etat(self):
        n = len(self.pwd.get().strip().encode("utf-8"))
        self.btn.configure(state="normal" if self.boards and self.board.get() in self.boards and 1 <= n <= 15 else "disabled")

    def go(self):
        q, d = self.q, self.q.det
        port, carte, pwd = d["port"], self.board.get(), self.pwd.get().strip()
        if q.busy:
            return
        if not messagebox.askyesno("TiltoCore — changer de firmware", (
                f"Remplacer {fw_label((d.get('ver') or '').split(' ')[0])} par {self.cible} {self.rel['version'].split('-')[0]} sur "
                f"« {d.get('nom') or port} » ?\n\nCarte : {carte}\n\nVérifie que c'est la carte exacte. Ne débranche pas le module "
                "pendant l'opération (quelques minutes)."), parent=self.win, icon="warning"):
            return
        b = self.boards[carte]
        p = {"kind": "nrf52" if "uf2" in b else "esp32", "port": port, "board": carte, "otafix": False, "erase": "uf2" not in b}
        a = b.get("uf2") or b["merged"]
        self.win.destroy()
        lancer(q, lambda: changer_firmware(q, p, a, self.vers_z, pwd))


def changer_firmware(q, p, a, vers_z, pwd):
    """Lire → installer l'autre firmware → remettre → relire et comparer."""
    q.say(f"\n1. Lecture complète du module ({p['port']})…\n")
    x = extraire_usb(p["port"], q.say)
    if x["type"] != "répéteur":
        raise RuntimeError("seuls les répéteurs peuvent changer de firmware pour l'instant")
    extrait_noter(x)
    relu = extraits_lire().get(x["cle"]) or {}   # vérifié sur le disque avant de toucher au module
    if cle_privee_de(x["cle"]) != x["prive"] or relu.get("reglages") != dict(relu.get("reglages") or {}, **x["reglages"]):
        raise RuntimeError("la sauvegarde relue sur le disque n'est pas correcte : rien n'a été installé")
    q.say(f"Enregistré : {x['nom']}, clé {x['cle'][:8]}…, {len(x['reglages'])} réglages (modules_extraits.json).\n", "ok")
    q.say("\n2. Installation du nouveau firmware…\n")
    data = fw_fetch(a, q.say)
    before = [y["port"] for y in usb_ports()]
    try:
        (q.flash_uf2 if p["kind"] == "nrf52" else q.flash_esp32)(p, data, a)
        q.say("Attente du module redémarré…\n")
        port = q.wait_port([y for y in before if y != p["port"]], p["port"])
        if not port:
            raise RuntimeError("le module n'est pas réapparu en USB (débranche-le, rebranche-le)")
        v = attendre_console(q, port, zeph=vers_z)
        q.say(f"{fw_label(v.split()[0])} démarré sur {port}.\n", "ok")
        q.say("\n3. Remise de la clé et des réglages…\n")
        y, _ec = remettre_usb(q, port, x, x["prive"], pwd)
        # réglages voulus gardés tels quels, même ceux que ce firmware ne connaît pas (retour possible à l'autre)
        extrait_noter({k: y[k] for k in ("cle", "firmware", "version", "carte", "lu_le", "source")})
    except Exception:
        q.say(f"\nLa configuration de « {x['nom']} » est à l'abri sur ce PC. Rebranche le module, « Détecter », puis « Modules "
              "extraits… » > « Remettre dans le module branché ».\n", "warn")
        raise


def lancer(q, fn):
    """Exécute fn dans un fil, avec l'affichage et les boutons de Installer un module ; nouvelle détection à la fin."""
    q.busy = True
    q.update_ui()
    q.btn_det.configure(state="disabled")
    q.scroll_to(None, bottom=True)

    def run():
        ok = False
        try:
            if q.app.connected and str(getattr(q.app.worker, "target", "")) == "serial:" + str(q.det.get("port")):
                raise RuntimeError("ce port est celui du compagnon connecté à TiltoCore : déconnecte-le d'abord")
            fn()
            ok = True
        except Exception as e:
            log.exception("Modules extraits")
            q.say(f"\nÉchec : {e}\n", "err")
        finally:
            q.show_banner("")

            def done():
                q.busy = False
                q.update_ui()
                q.btn_det.configure(state="normal")
                if ok:
                    q.btn_marque.configure(state="disabled")     # sens périmé jusqu'à la fin de la détection qui suit
                    q.write("\n✔ Terminé.\n", "ok")
                    threading.Thread(target=q.run_detect, daemon=True).start()
            q.ui(done)
    threading.Thread(target=run, daemon=True).start()


# ---------------------------------------------------------------- fenêtre
def detail_compagnon(pub, x):
    """Texte de « Détail… » pour un compagnon (les clés des canaux privés ne sont pas affichées)."""
    li = [f"{x.get('nom')}  (compagnon)", f"clé publique : {pub}", f"firmware : {fw_label(x.get('version'))}   carte : "
          f"{x.get('carte') or '?'}", f"lu le {date_fr(x.get('lu_le'))} par {x.get('source')}", ""]
    if x.get("manque"):
        li += [f"PAS LU : {', '.join(x['manque'])}", ""]
    li += [f"région par défaut = {x.get('region_defaut') or 'aucune'}"]
    li += [f"{k} = {v}" for k, v in (x.get("reglages") or {}).items()]
    li += ["", f"Canaux ({len(x.get('canaux') or [])}) :"] + [f"  {c['place']:>2}  {c['nom'] or '(sans nom)'}" for c in x.get("canaux") or []]
    cts = sorted(x.get("contacts") or [], key=lambda c: str(c.get("adv_name") or "").lower())
    typ = {1: "compagnon", 2: "répéteur", 3: "room server", 4: "capteur"}
    return li + ["", f"Contacts ({len(cts)}) :"] + [
        f"  {c.get('adv_name') or '?'}  ({typ.get(c.get('type'), '?')}, {str(c.get('public_key') or '')[:12]}…)" for c in cts]


def noms_des_cles(app, debuts):
    """{clé (ou son début): nom} de ceux que TiltoCore connaît : mes compagnons, les nœuds du compagnon affiché, les
    modules extraits, puis les contacts de mes autres compagnons."""
    nb = app.worker.nb
    sources = [[(p["cle"], p["nom"]) for p in list_module_profiles()],
               [(n.get("cle") or k, n.get("nom")) for k, n in sorted(list(nb.nodes.items()), key=lambda kn: nb.rang(kn[1]))],
               [(k, x.get("nom")) for k, x in extraits_lire().items()]]
    out = {}

    def cherche(src):
        for d in debuts:
            if d not in out:
                noms = list(dict.fromkeys(n for c, n in src if n and c and c.lower().startswith(d.lower())))
                if noms:
                    out[d] = " / ".join(noms[:3])          # clé incomplète : plusieurs possibles
    for s in sources:
        cherche(s)
    if len(out) < len(set(debuts)):
        cherche([(c["cle"], c["nom"]) for c in lignes_des_autres(app) if c["type"] != "canal"])
    return out


def texte_extrait(parent, x, li, liens=()):
    """liens : [(début de la ligne, texte à souligner, fonction du clic)]."""
    d = tk.Toplevel(parent)
    d.title(f"Module extrait — {x.get('nom')}")
    d.transient(parent)
    f = ttk.Frame(d, padding=8)
    f.pack(fill="both", expand=True)
    t = tk.Text(f, width=112, height=30, font=(MONO_FONT, 9), wrap="word")
    sb = ttk.Scrollbar(f, command=t.yview)
    t.configure(yscrollcommand=sb.set)
    sb.pack(side="right", fill="y")
    t.pack(side="left", fill="both", expand=True)
    t.insert("1.0", "\n".join(li))
    for i, (debut, mot, fn) in enumerate(liens):
        n = next((n for n, s in enumerate(li, 1) if s.startswith(debut)), None)
        if n is None:
            continue
        a, tag = t.search(mot, f"{n}.{len(debut)}", f"{n}.end"), f"lien{i}"
        if not a:
            continue
        b = t.search("  (clé incomplète", a, f"{n}.end") or f"{n}.end"
        t.tag_add(tag, a, b)
        t.tag_configure(tag, foreground="#0645ad", underline=True)
        t.tag_bind(tag, "<Button-1>", lambda e, f=fn: f())
        t.tag_bind(tag, "<Enter>", lambda e: t.configure(cursor="hand2"))
        t.tag_bind(tag, "<Leave>", lambda e: t.configure(cursor=""))
    t.configure(state="disabled")


class ExtraitsWindow:
    """Liste des modules extraits (modules_extraits.json). q : fenêtre Installer un module, pour lire ou remettre en USB."""

    @staticmethod
    def open(app, q=None):
        w = app.__dict__.get("extraits_win")
        try:
            if w is not None and w.win.winfo_exists():
                w.q = q or w.q
                w.win.deiconify()
                w.win.lift()
                w.refresh()
                return w
        except tk.TclError:
            pass
        app.extraits_win = ExtraitsWindow(app, q)
        return app.extraits_win

    def __init__(self, app, q):
        self.app, self.q = app, q
        w = self.win = tk.Toplevel(app.root)
        w.title("TiltoCore — modules extraits")
        w.geometry(taille(960, 420))
        f = ttk.Frame(w, padding=10)
        f.pack(fill="both", expand=True)
        ttk.Label(f, wraplength=ech(860), justify="left", text=(
            "Modules dont TiltoCore a gardé la configuration. Compagnon : « Mon compagnon » > « Extraire la config ». Répéteurs : lus en USB (« Extraire le module branché »), ou par la radio "
            "(Configuration (admin)… > « Extraire la config »). Les deux se complètent. La clé privée ne se lit qu'en USB.")).pack(anchor="w", pady=(0, 6))
        tf = ttk.Frame(f)
        tf.pack(fill="both", expand=True)
        cols = (("nom", "Nom", 190), ("type", "Type", 70), ("fw", "Firmware", 150), ("carte", "Carte", 120), ("lu", "Lu le", 115),
                ("src", "Par", 80), ("etat", "Lecture", 110), ("cle", "Clé privée", 70))
        self.t = ttk.Treeview(tf, columns=[c[0] for c in cols], show="headings", selectmode="browse")
        for c, t, wd in cols:
            self.t.heading(c, text=t)
            self.t.column(c, width=ech(wd), anchor="w")
        sb = ttk.Scrollbar(tf, command=self.t.yview)
        self.t.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.t.pack(side="left", fill="both", expand=True)
        self.t.bind("<<TreeviewSelect>>", lambda e: self.boutons())
        self.t.bind("<Double-1>", lambda e: self.detail())
        self.t.bind("<Button-3>", self.popup)
        self.menu = tk.Menu(w, tearoff=0)
        b = ttk.Frame(f)
        b.pack(fill="x", pady=(8, 0))
        self.b_lire = ttk.Button(b, text="Extraire le module branché", command=self.extraire)
        self.b_rem = ttk.Button(b, text="Remettre dans le module branché…", command=self.remettre)
        self.b_det = ttk.Button(b, text="Détail…", command=self.detail)
        self.b_sup = ttk.Button(b, text="Supprimer…", command=self.supprimer)
        for x in (self.b_lire, self.b_rem, self.b_det, self.b_sup):
            x.pack(side="left", padx=(0, 6))
        ttk.Button(b, text="Fermer", command=w.destroy).pack(side="right")
        self.info = ttk.Label(f, foreground="#555", wraplength=ech(860), justify="left")
        self.info.pack(anchor="w", pady=(6, 0))
        self.refresh()

    def refresh(self):
        try:
            sel = self.t.selection()
            self.t.delete(*self.t.get_children())
        except tk.TclError:
            return
        try:
            self.d = extraits_lire()
        except Exception as e:
            self.d = {}
            self.info.configure(text=f"modules_extraits.json est illisible : {e}", foreground="#c00000")
        for k, x in sorted(self.d.items(), key=lambda kv: kv[1].get("lu_le") or "", reverse=True):
            self.t.insert("", "end", iid=k, values=(
                x.get("nom"), x.get("type"), fw_label(x.get("version")) if x.get("firmware") == "ZephCore" else
                f"MeshCore {x.get('version')}", x.get("carte") or "—", date_fr(x.get("lu_le")),
                x.get("source") if x.get("type") == "compagnon" else bilan_extrait(x)[3],
                ("incomplète" if x.get("manque") else "complète") if x.get("type") == "compagnon" else
                f"incomplète {bilan_extrait(x)[0]}/{len(EXTRAIT_ELEMENTS)}" if x.get("manque") else "dates diff."
                if ages_differents(x) else "complète",
                "oui" if cle_privee_de(k) else "non"))
        if sel and self.t.exists(sel[0]):
            self.t.selection_set(sel[0])
        self.boutons()

    def popup(self, event):
        """Clic droit : détail, fiche du nœud (si TiltoCore le connaît), suppression."""
        k = self.t.identify_row(event.y)
        if not k:
            return
        self.t.selection_set(k)
        m, mc = self.menu, self.app.worker.mc
        moi = str(((mc.self_info or {}) if mc else {}).get("public_key") or "").lower()
        m.delete(0, "end")
        m.add_command(label="Détail…", command=self.detail)
        m.add_command(label="Infos…", command=lambda: NodeInfoWindow(self.app, k),
                      state="normal" if k == moi or k in self.app.worker.nb.snapshot()[0] else "disabled")
        m.add_separator()
        m.add_command(label="Supprimer…", command=self.supprimer)
        try:
            m.tk_popup(event.x_root, event.y_root)
        finally:
            if not IS_LINUX:           # sous Linux, le menu a besoin du « grab » pour se fermer au clic à côté
                m.grab_release()

    def port_usb(self):
        """Port d'un répéteur branché et reconnu par Installer un module, sinon ""."""
        q = self.q
        try:
            if q is None or not q.win.winfo_exists() or q.busy or not q.det_is_cli():
                return ""
        except tk.TclError:
            return ""
        return q.det.get("port") or ""

    def boutons(self):
        s, p = bool(self.t.selection()), bool(self.port_usb())
        rep = s and self.d.get(self.t.selection()[0], {}).get("type") != "compagnon"      # la remise ne concerne que les répéteurs
        self.b_lire.configure(state="normal" if p else "disabled")
        self.b_rem.configure(state="normal" if p and rep else "disabled")
        self.b_det.configure(state="normal" if s else "disabled")
        self.b_sup.configure(state="normal" if s else "disabled")
        if self.d or p:
            self.info.configure(foreground="#555", text="" if p else "Pour lire ou remettre en USB : Outils > « Installer un module… », "
                                "branche le répéteur, « Détecter », puis « Modules extraits… ».")

    def extraire(self):
        q, port = self.q, self.port_usb()
        if not port:
            return

        def fn():
            q.say(f"\nLecture complète du module ({port})…\n")
            x = extraire_usb(port, q.say)
            extrait_noter(x)
            q.say(f"« {x['nom']} » enregistré dans modules_extraits.json (rien n'a changé dans le module).\n", "ok")
            q.ui(self.refresh)
        self.info.configure(text="Lecture en cours (détail dans la fenêtre « Installer un module »)…")
        lancer(q, fn)

    def remettre(self):
        q, port, sel = self.q, self.port_usb(), self.t.selection()
        if not port or not sel:
            return
        x = self.d[sel[0]]
        x["cle"] = sel[0]
        prive = cle_privee_de(sel[0])
        ici = q.det.get("publique", "").lower() == sel[0]
        pwd = simpledialog.askstring("TiltoCore", "Mot de passe admin à mettre dans le module (15 caractères max ; vide : inchangé) :",
                                     parent=self.win)
        if pwd is None:
            return
        pwd = pwd.strip()
        if len(pwd.encode("utf-8")) > 15:
            messagebox.showwarning("TiltoCore", "15 caractères maximum.", parent=self.win)
            return
        if not messagebox.askyesno("TiltoCore — remettre une configuration", (
                f"Envoyer la configuration de « {x.get('nom')} » (lue le {date_fr(x.get('lu_le'))}) au module branché "
                f"« {q.det.get('nom') or port} » ?\n\n" + (
                    "" if ici else "ATTENTION : le module branché a une autre clé en ce moment. C'est normal s'il vient d'être réinstallé. "
                    "Si c'est un AUTRE appareil, il prendra l'identité de celui-ci : ne laisse jamais les deux allumés en même "
                    "temps.\n\n" if prive else "Sa clé privée n'est pas connue : le module gardera sa propre "
                    "identité et recevra seulement les réglages.\n\n")
                + (f"INCOMPLÈTE, jamais lu : {', '.join(x['manque'])}.\n\n" if x.get("manque") else "")
                + (f"Attention, {ages_differents(x)}.\n\n" if ages_differents(x) else "")
                + "La configuration actuelle du module branché est d'abord enregistrée ici."), parent=self.win, icon="warning"):
            return

        def fn():
            q.say(f"\nLecture du module branché ({port})…\n")
            extrait_noter(extraire_usb(port, q.say))
            q.say(f"\nRemise de la configuration de « {x.get('nom')} »…\n")
            remettre_usb(q, port, x, prive, pwd)
            q.ui(self.refresh)
        lancer(q, fn)

    def detail(self):
        sel = self.t.selection()
        if not sel:
            return
        x = self.d[sel[0]]
        if x.get("type") == "compagnon":
            texte_extrait(self.win, x, detail_compagnon(sel[0], x))
            return
        li = [f"{x.get('nom')}  ({x.get('type')})", f"clé publique : {sel[0]}", f"firmware : {fw_label(x.get('version'))}   carte : "
              f"{x.get('carte') or '?'}", f"lu le {date_fr(x.get('lu_le'))} par {bilan_extrait(x)[3]}", ""]
        if ages_differents(x):
            li += [f"ATTENTION : {ages_differents(x)}", ""]
        dt = dates_de(x)

        def quand(k):
            return f"{date_fr(dt[k][0])}  {dt[k][1]:<6}" if k in dt else ""
        if x.get("manque"):
            li += [f"PAS LU (« Extraire la config » le lira en premier) : {', '.join(x['manque'])}", ""]
        li += [f"{quand(k)} {k} = {'••••' if k in EXTRAIT_SECRETS and v else v}" for k, v in (x.get("reglages") or {}).items()]
        li += ["", f"Régions :  {quand('régions')}"] + [f"  {r['nom']} (parent {r['parent'] or '-'}) : {'relayée' if r['flood'] else 'bloquée'}"
                                   for r in x.get("regions") or []]
        li += [f"  par défaut : {x.get('region_defaut') or 'aucune'}, maison : {x.get('region_maison') or '?'}", "", f"Droits d'accès :  {quand(EXTRAIT_ELEMENTS[-1])}"]
        noms = noms_des_cles(self.app, [a["cle"] for a in x.get("acces") or []])
        li += [f"  {a['cle']} : {ACL_ROLES[a['droit'] & 3]}" + (f" — {noms[a['cle']]}" if a["cle"] in noms else "") + ("" if len(a["cle"]) == 64 else "  (clé incomplète : ne pourra pas être remise)")
               for a in x.get("acces") or []] or ["  (aucun)"]
        texte_extrait(self.win, x, li, [
            (f"  {c} : ", nom, lambda c=c, nom=nom: NodeInfoWindow(self.app, c, display_name=nom)) for c, nom in noms.items()])

    def supprimer(self):
        sel = self.t.selection()
        if sel and messagebox.askyesno("TiltoCore", f"Supprimer l'extraction de « {self.d[sel[0]].get('nom')} » ?\n\nLa clé privée "
                                       "éventuelle reste dans cles_privees.json.", parent=self.win):
            extrait_supprimer(sel[0])
            self.refresh()
