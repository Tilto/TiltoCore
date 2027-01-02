# TiltoCore

**Client MeshCore de bureau** pour Windows, Linux et macOS, pour ceux qui veulent voir ce qui se passe
derrière les messages : par où ils passent, quels relais les portent, ce que la radio capte. TiltoCore
permet aussi d'administrer les répéteurs à distance et de mettre à jour le firmware des modules.

Il se connecte en **Bluetooth** (ou par USB) à un module MeshCore *Companion* ; l'USB sert aussi à
préparer et flasher les modules.

**[⬇ Télécharger la dernière version](https://github.com/Tilto/TiltoCore/releases/latest)** ·
licence CC BY-NC-SA 4.0 · un projet [Tchiniss.net](https://tchiniss.net/) /
[Liège Hackerspace](https://wiki.liegehacker.space/books/developpements/page/client-meshcore-tiltocore) —
Tilto / Pascal Duc

![Fenêtre principale : canaux à gauche, messages avec sauts, SNR et RSSI](captures/tiltocore-fenetre-principale.png)

## D'où ça vient

Au départ, une petite application pour le hackerspace : rester connecté au réseau MeshCore depuis le PC,
avec une icône près de l'horloge et des notifications. Elle s'est ensuite enrichie d'outils d'analyse du
réseau, d'administration des répéteurs et de mise à jour des firmwares.

## Les questions auxquelles TiltoCore répond

- **Par où est passé ce message ?** La liste des relais traversés, avec la distance entre chacun.
  Un relais inconnu est cherché dans tes autres compagnons, sur la carte officielle MeshCore, puis sur ON8AR.
- **D'où émet ce contact ?** Les répéteurs qui reçoivent ses messages en premier.
- **À qui appartient ce répéteur ?** Les nœuds qui l'utilisent comme premier relais, et son
  « propriétaire » s'il l'a renseigné.
- **Quel est ce canal inconnu ?** TiltoCore essaie les noms connus et partagés pour le décoder.
- **Mon message a-t-il été relayé ?** Chaque répétition captée est comptée.
- **Dans quelle région circule ce paquet ?** Région par canal, régions relayées par les répéteurs proches.

![Chemin d'un message à travers 5 répéteurs](captures/tiltocore-chemin-message.png)

![Relais utilisés par les messages d'un compagnon](captures/tiltocore-relais-utilises.png)

## Observer le réseau

- **Voisins** : voisins directs (0 saut) et tous les nœuds entendus, avec filtre.
- **Radio** : les paquets captés, décodés en direct (annonces, messages, chemins, régions…).
- **Observateur MQTT** (optionnel) : envoie les paquets entendus à un analyseur extérieur
  (format meshcoretomqtt / CoreScope / LetsMesh). Le nom et la position de ton nœud y deviennent visibles.

![Fenêtre Radio : paquets décodés en direct](captures/tiltocore-paquets-radio.png)

## Une fiche complète pour chaque nœud

Localité (d'après le nom PAYS-CODE-… ou la position GPS, hors ligne), signal, sauts, lien vers la
carte MeshCore, clé publique et QR code de contact, notes personnelles. Pour un répéteur : propriétaire,
régions relayées, limite des messages sans région, émetteurs qui passent par lui.

![Fiche d'un répéteur](captures/tiltocore-fiche-repeteur.png)

## Mon compagnon

État du module, réglages radio, vérification de la configuration (région, hash, heure, position,
batterie…) expliquée dans la console, console de commandes avec boutons, QR code de contact.
Les changements sensibles demandent une confirmation.

![Mon compagnon : état du module, QR code de contact et console](captures/tiltocore-mon-noeud-qr.png)

## Administrer un répéteur à distance

Par la radio : terminal CLI complet, heure, nom, position, modèles de région (communs ou perso),
voisins du répéteur, annonces, propriétaire, détection de boucle, gestion des accès (droits des clés),
pause du relais, redémarrage ou arrêt total.
Le mot de passe admin n'est tapé qu'une fois par compagnon ; il n'est jamais enregistré.

![Configuration d'un répéteur par la radio](captures/tiltocore-configuration-repeteur.png)

## Mettre à jour les firmwares

TiltoCore récupère le dernier firmware officiel MeshCore, vérifie son empreinte et l'installe :
compagnon par USB (ou Bluetooth pour un nRF52), répéteurs et room servers par USB, WiFi (ESP32) ou
Bluetooth (nRF52). Pour les nRF52, installer d'abord le bootloader **OTAFIX** rend la mise à jour
Bluetooth fiable.

![Firmware d'un répéteur : version installée, dernière version et bootloader OTAFIX](captures/tiltocore-firmware-repeteur.png)

## Installer un module neuf ou à recycler

**Outils > Installer un module…** : tu branches le module en USB, et un assistant fait tout, étape par
étape :

1. **Détection** : port, puce, firmware présent, bootloader (OTAFIX, GDFU ou d'origine, lu dans
   `INFO_UF2.TXT` en mode DFU).
2. **Analyse** : version, rôle, nom, clé, radio, position, propriétaire, et écarts avec la
   configuration du réseau.
3. **Installation** : firmware MeshCore et bootloader OTAFIX, seulement s'il y a une mise à jour ;
   avancement en %, consignes au bon moment (double appui sur RESET, BOOT + RESET). La clé du
   module peut être sauvegardée puis remise.
4. **Configuration** : nom, mot de passe admin, **modèle de configuration** (`modeles_config.json`,
   type répéteur ou compagnon), modèle de région, radio, position GPS (lue sur le module ou celle du
   PC, avec liens vers la carte), propriétaire.
5. **Extraire la configuration** : copie gardée sur ton PC, clés comprises, pour refaire le module un jour.
6. **Désactiver pour le stockage** (facultatif) : éteint un répéteur en gardant sa configuration.
7. **Suivi** : journal, puis « Module prêt : il peut être mis en place ».

Un répéteur peut aussi **changer de firmware** (MeshCore officiel ↔ [ZephCore](https://github.com/liquidraver/ZephCore),
non officiel) en gardant sa clé et sa configuration : TiltoCore les lit en USB, installe l'autre firmware, puis
les remet. C'est nouveau : à essayer d'abord sur un répéteur facile à récupérer.

## Le piloter depuis tes propres programmes

Un serveur TCP local (désactivé par défaut, 127.0.0.1) avec un protocole texte ligne par ligne :
lire les messages reçus, en envoyer sur un canal. Un exemple PHP est fourni (`exemple.php`).

## Et au quotidien

Notifications, reconnexion automatique, messages privés avec accusé de réception et renvoi, partage
de canaux (lien et QR code), macros `&xxx` (météo, heure…), plusieurs modules sur le même PC,
publication de tes modules sur la carte publique MeshCore, listes communes de canaux, de régions, de
modèles de région et de modèles de configuration partagées via ce dépôt, mise à jour de TiltoCore
intégrée.

## Installation

### Windows

1. Télécharge le zip de la [dernière version](https://github.com/Tilto/TiltoCore/releases/latest)
   et décompresse-le.
2. Double-clic sur `Installer.bat` (une seule fois). Il cherche un Python 3.10 à 3.13 ; s'il n'y en a
   pas, il installe Python 3.12 tout seul (winget). Il crée l'environnement, installe les librairies
   testées et met un raccourci « TiltoCore » sur le bureau.
3. Lance **TiltoCore** : la fenêtre « Bienvenue » demande ton pays, puis propose de connecter ton compagnon
   ou d'en installer un.

### Linux (Debian, Ubuntu, Raspberry Pi OS…)

1. Décompresse le zip, puis dans un terminal, dans le dossier : `sh installer.sh`
   (il propose d'installer les paquets manquants : python3-tk, python3-venv, libnotify-bin, bluez).
2. Lance **TiltoCore** depuis le menu des applications (ou `./lancer.sh`).
3. Si le module demande un code PIN Bluetooth : Réglages > MeshCore > Code PIN Bluetooth.

### macOS 11 ou plus récent (à tester)

1. Installe Python 3.10+ depuis [python.org](https://www.python.org/downloads/macos/)
   (« macOS 64-bit universal2 installer », il contient tkinter). Avec Homebrew :
   `brew install python python-tk`.
2. Décompresse le zip, puis double-clic sur `installer_mac.command` (si macOS refuse :
   clic droit > Ouvrir). Il crée l'environnement, installe les librairies et crée
   l'application **TiltoCore** dans `~/Applications`.
3. Lance **TiltoCore** (Launchpad / Spotlight) et autorise l'accès au Bluetooth.

Le mode d'emploi complet est dans [LISEZMOI.txt](LISEZMOI.txt).

## Participer

Remarques, bugs et idées : ouvre une *issue* ici, ou passe au
[Liège Hackerspace](https://wiki.liegehacker.space/books/developpements/page/client-meshcore-tiltocore).

### Fichiers du programme

`tiltocore.pyw` est le fichier à lancer (réglages, macros, fenêtre principale). Chaque autre sujet a son fichier,
dans le même dossier :

| Fichier | Contenu |
|---|---|
| `tc_commun.py` | base commune : dates, mots de passe brouillés, enregistrement des fichiers |
| `tc_moteur.py` | liaison avec le compagnon (Bluetooth, USB), envoi et réception, serveur TCP |
| `tc_liaison.py` | fenêtre « Liaison compagnon » |
| `tc_voisins.py` | nœuds entendus |
| `tc_radio.py` | canaux détectés, noms de canaux et de régions, journal radio, règles radio |
| `tc_mqtt.py` | observateur MQTT |
| `tc_carte.py` | carte MeshCore, clés privées |
| `tc_localites.py` | localités, générateur de nom |
| `tc_fiches.py` | fiche d'un nœud, voisins, « Mon compagnon » |
| `tc_repeteur.py` | administration d'un répéteur, modèles de région |
| `tc_fenetres.py` | macros, canaux, chemins, paquets radio, notes |
| `tc_outils.py` | fenêtre « Outils », modèles de canaux |
| `tc_reglages.py` | fenêtre « Réglages » |
| `tc_maj.py` | mises à jour de TiltoCore et des librairies |
| `tc_flash.py` | recherche des firmwares, stock hors ligne, flash USB et Bluetooth |
| `tc_firmware.py` | fenêtre « Firmware » |
| `tc_modeles.py` | module lu en USB, modèles de configuration |
| `tc_preparation.py` | assistant « Installer un module » |
| `tc_liens.py` | liens meshcore:// du navigateur |
| `tc_extraits.py` | modules extraits, changement MeshCore / ZephCore |

Chaque fichier indique dans son en-tête la version de TiltoCore dont il fait partie.

## Données utilisées

Localités (`localites.json.gz`) : UN/LOCODE, © UNECE (Nations unies), d'après
[datasets/un-locode](https://github.com/datasets/un-locode). Belgique, Pays-Bas, Luxembourg, France et régions
voisines d'Allemagne, avec deux corrections (BE-SER = Seraing, BE-JEM = Jemeppe-sur-Meuse). Ni TiltoCore ni ce
projet ne sont affiliés à l'UNECE.

## Licence

[CC BY-NC-SA 4.0](LICENCE.txt) — usage non commercial, partage dans les mêmes conditions,
avec mention de l'auteur.
