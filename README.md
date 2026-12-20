# TiltoCore

Application Windows pour **MeshCore** : elle se connecte en Bluetooth à un module compagnon
MeshCore et permet de lire et d'écrire sur les canaux, de suivre les voisins et les relais,
et d'administrer les répéteurs à distance.

Un projet [Tchiniss.net](https://tchiniss.net/) — Tilto / Pascal Duc.

## Fonctions principales

- Messages sur les canaux (# publics, canaux privés), détection des canaux inconnus,
  canaux `#nom` cliquables, notifications Windows
- Messages privés avec accusé de réception et renvoi
- Voisins directs et nœuds entendus, chemins des messages avec distances,
  relais d'où un compagnon émet, émetteurs passés par un relais, notes par nœud
- Données séparées par module (plusieurs modules sur le même PC), jonction automatique
  des nœuds inconnus grâce aux autres modules et aux journaux radio
- Configuration à distance des répéteurs : connexion admin, terminal CLI, heure du PC,
  hash 2 octets, modèle de région, propriétaire, détection de boucle, position GPS
- Fenêtre Radio (paquets reçus décodés), observateur MQTT (ex. ON8AR), macros `&xxx`,
  serveur TCP local optionnel, démarrage avec Windows, icône près de l'horloge
- Mise à jour intégrée : TiltoCore vérifie les nouvelles versions publiées ici et propose de
  les installer puis de redémarrer

## Installation (Windows)

1. Télécharge le zip de la dernière version dans
   [Releases](https://github.com/Tilto/TiltoCore/releases) et décompresse-le.
2. Installe [Python 3.12](https://www.python.org/downloads/) si ce n'est pas déjà fait,
   puis double-clic sur `Installer.bat` (une seule fois : crée l'environnement et installe
   les librairies testées de `requirements.txt`).
3. Lance **TiltoCore** (raccourci sur le bureau), clique « Rechercher… » et choisis ton module.

Le mode d'emploi complet est dans [LISEZMOI.txt](LISEZMOI.txt).

## Licence

[CC BY-NC-SA 4.0](LICENCE.txt) — usage non commercial, partage dans les mêmes conditions,
avec mention de l'auteur.
