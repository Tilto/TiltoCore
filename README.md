# TiltoCore

Application Windows, Linux et macOS pour **MeshCore** : elle se connecte en Bluetooth à un module compagnon
MeshCore et permet de lire et d'écrire sur les canaux, de suivre les voisins et les relais,
et d'administrer les répéteurs à distance.

Un projet [Tchiniss.net](https://tchiniss.net/) — Tilto / Pascal Duc.

## Fonctions principales

- Messages sur les canaux (# publics, canaux privés), détection des canaux inconnus,
  canaux `#nom` cliquables, notifications du système
- Messages privés avec accusé de réception et renvoi
- Voisins directs et nœuds entendus, chemins des messages avec distances,
  relais d'où un compagnon émet, émetteurs passés par un relais, notes par nœud
- Données séparées par module (plusieurs modules sur le même PC), jonction automatique
  des nœuds inconnus grâce aux autres modules et aux journaux radio
- Configuration à distance des répéteurs : connexion admin (sans mot de passe si la clé du
  compagnon est connue), terminal CLI, heure du PC, hash 2 octets, modèle de région,
  propriétaire, détection de boucle, position GPS, nom, gestion des accès (droits des clés)
- Localité des nœuds d'après leur nom (norme PAYS-CODE-…) et leur position GPS, hors ligne
- Carte publique MeshCore : publication de tes modules (signée par le module, ou par la clé
  privée d'un nœud que tu gères), clés manquantes reprises de la carte
- Liste commune des noms de canaux et des noms de régions, partagée via ce dépôt
- Région par canal (liste déroulante), régions relayées par les répéteurs proches lues
  automatiquement, arbre des régions d'un répéteur en administration
- Modèles de région nommés, partagés via ce dépôt (`modeles_region.json`)
- Ajout de contacts par lien (meshcore://contact/add?…), carte de visite ou clé publique
- Mise à jour du firmware MeshCore (dernière version officielle) : compagnon par USB (ou Bluetooth
  pour un nRF52),
  répéteurs et room servers par USB, WiFi (ESP32) ou Bluetooth (nRF52), installation du
  bootloader OTAFIX pour les nRF52
- Fenêtre Radio (paquets reçus décodés), observateur MQTT (ex. ON8AR), macros `&xxx`,
  serveur TCP local optionnel, démarrage avec Windows, icône près de l'horloge
- Mise à jour intégrée : TiltoCore vérifie les nouvelles versions publiées ici et propose de
  les installer puis de redémarrer

## Installation (Windows)

1. Télécharge le zip de la dernière version dans
   [Releases](https://github.com/Tilto/TiltoCore/releases) et décompresse-le.
2. Double-clic sur `Installer.bat` (une seule fois). Il cherche un Python déjà installé
   (3.10 à 3.13) ; s'il n'y en a pas, il installe Python 3.12 tout seul (winget). Il crée
   ensuite l'environnement de l'application, installe les librairies testées de
   `requirements.txt` et met un raccourci « TiltoCore » sur le bureau.
3. Lance **TiltoCore** (raccourci sur le bureau), clique « Rechercher… » et choisis ton module.

## Installation (Linux : Debian, Ubuntu, Raspberry Pi OS…)

1. Télécharge et décompresse le zip, puis dans un terminal, dans le dossier : `sh installer.sh`
   (il propose d'installer les paquets manquants : python3-tk, python3-venv, libnotify-bin, bluez).
2. Lance **TiltoCore** depuis le menu des applications (ou `./lancer.sh`).
3. Si le module demande un code PIN Bluetooth : Réglages > MeshCore > Code PIN Bluetooth.

## Installation (macOS 11 ou plus récent — à tester)

1. Installe Python 3.10+ depuis [python.org](https://www.python.org/downloads/macos/)
   (« macOS 64-bit universal2 installer », il contient tkinter). Avec Homebrew :
   `brew install python python-tk`.
2. Décompresse le zip, puis double-clic sur `installer_mac.command` (si macOS refuse :
   clic droit > Ouvrir). Il crée l'environnement, installe les librairies et crée
   l'application **TiltoCore** dans `~/Applications`.
3. Lance **TiltoCore** (Launchpad / Spotlight) et autorise l'accès au Bluetooth.

Le mode d'emploi complet est dans [LISEZMOI.txt](LISEZMOI.txt).

## Fichiers du programme

`tiltocore.pyw` est le fichier à lancer (fenêtre principale). Les autres parties sont dans des
fichiers séparés du même dossier : `tc_commun.py` (base commune), `tc_carte.py` (carte MeshCore,
clés privées), `tc_firmware.py` (mise à jour firmware, DFU), `tc_localites.py`, `tc_mqtt.py`
(observateur MQTT), `tc_repeteur.py` (administration d'un répéteur), `tc_reglages.py` (réglages)
`tc_fiches.py` (fiche d'un nœud, voisins, mon nœud), `tc_outils.py` (fenêtre Outils),
`tc_radio.py` (détection des canaux, noms, journal radio) et `tc_fenetres.py` (fenêtres secondaires).

## Licence

[CC BY-NC-SA 4.0](LICENCE.txt) — usage non commercial, partage dans les mêmes conditions,
avec mention de l'auteur.
