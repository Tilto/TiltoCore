#!/bin/sh
# Desinstallation de TiltoCore sous Linux
# Usage : sh desinstaller.sh   (sans sudo ; le mot de passe est demande seulement si necessaire)
# Enleve l'environnement Python (venv) et les raccourcis. Tes reglages et ton historique sont
# gardes, sauf si tu demandes de les supprimer. Le dossier lui-meme reste (pour pouvoir reinstaller).
# double-clic dans le gestionnaire de fichiers : pas de terminal, donc ni messages ni questions.
# Le script se relance alors dans une fenetre de terminal, qui reste ouverte a la fin.
TILTO_TERM=""
if [ "$1" = "--terminal" ]; then TILTO_TERM=1; shift; fi
if [ ! -t 0 ] && [ -z "$TILTO_TERM" ] && [ -n "$DISPLAY$WAYLAND_DISPLAY" ]; then
  SELF="$(cd "$(dirname "$0")" && pwd)/$(basename "$0")"
  for t in mate-terminal xfce4-terminal lxterminal gnome-terminal konsole x-terminal-emulator xterm; do
    command -v "$t" >/dev/null 2>&1 || continue
    case "$t" in
      mate-terminal|xfce4-terminal|lxterminal) exec "$t" -e "sh '$SELF' --terminal" ;;
      gnome-terminal) exec "$t" -- sh "$SELF" --terminal ;;
      *) exec "$t" -e sh "$SELF" --terminal ;;
    esac
  done
  command -v notify-send >/dev/null 2>&1 && \
    notify-send "TiltoCore" "Ouvre un terminal dans ce dossier et tape : sh $(basename "$0")"
  exit 1
fi
if [ -n "$TILTO_TERM" ]; then
  trap 'printf "\nAppuie sur Entree pour fermer cette fenetre... "; read x' EXIT
fi
cd "$(dirname "$0")" || exit 1
DIR="$(pwd)"
MOI="$(id -un)"

echo "============================================"
echo "  Desinstallation de TiltoCore (Linux)"
echo "============================================"
echo

if [ "$(id -u)" = "0" ]; then
  echo "[ERREUR] Ne lance pas la desinstallation avec sudo."
  echo "         Tape simplement :  sh desinstaller.sh"
  exit 1
fi

if [ ! -f tiltocore.pyw ]; then
  echo "[ERREUR] Ce script doit etre dans le dossier de TiltoCore."
  exit 1
fi

root_utilise=""

# --- 1. arreter TiltoCore s'il tourne (le Python de son venv qui execute tiltocore.pyw)
MOTIF='bin/python[0-9.]* ([^ ]*/)?tiltocore[.]pyw'
if pgrep -f "$MOTIF" >/dev/null 2>&1; then
  echo "Arret de TiltoCore..."
  pkill -f "$MOTIF" 2>/dev/null
  sleep 2
  if pgrep -f "$MOTIF" >/dev/null 2>&1; then
    echo "TiltoCore a ete lance avec sudo : mot de passe administrateur demande pour l'arreter."
    sudo pkill -f "$MOTIF"
    sleep 2
    root_utilise=1
  fi
fi

# --- 2. fichiers crees par root (programme lance avec sudo) : on les remet a ton nom
if [ -n "$(find . ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
  echo "Des fichiers appartiennent a l'administrateur (programme lance avec sudo)."
  echo "Mot de passe administrateur demande pour les remettre a ton nom..."
  sudo chown -R "$MOI": "$DIR"
  root_utilise=1
fi

# --- 3. environnement Python
if [ -e venv ]; then
  echo "Suppression de l'environnement Python (venv)..."
  rm -rf venv
fi
rm -rf __pycache__

# --- 4. raccourcis (menu des applications et bureau)
BUREAU="$(xdg-user-dir DESKTOP 2>/dev/null)"
for f in "$HOME/.local/share/applications/tiltocore.desktop" \
         "$HOME/.local/share/applications/tiltocore-liens.desktop" \
         "$BUREAU/tiltocore.desktop" "$HOME/Desktop/tiltocore.desktop" "$HOME/Bureau/tiltocore.desktop" \
         "$HOME/Escritorio/tiltocore.desktop" "$HOME/Schreibtisch/tiltocore.desktop" \
         "$HOME/Bureaublad/tiltocore.desktop"; do
  [ -e "$f" ] && rm -f "$f" && echo "Raccourci supprime : $f"
done
if [ -n "$root_utilise" ]; then
  # au cas ou l'installation aurait aussi ete lancee avec sudo
  sudo rm -f /root/.local/share/applications/tiltocore.desktop /root/Desktop/tiltocore.desktop \
             /root/Bureau/tiltocore.desktop /root/Escritorio/tiltocore.desktop 2>/dev/null
fi

# --- 5. donnees personnelles (gardees par defaut)
echo
printf "Supprimer aussi tes reglages, ton historique et tes modules enregistres ? [o/N] "
read rep
case "$rep" in
  o|O|oui|OUI)
    rm -rf config.json notes.json modules historique ./*.log voisins.json radio.json \
           canaux_detectes.json automatisations.json cles_privees.json cles_privees.json.tmp \
           modules_sauvegardes modules_supprimes modeles_config_perso.json modeles_region_perso.json
    echo "Reglages et historique supprimes."
    ;;
  *) echo "Reglages et historique gardes (ils serviront si tu reinstalles)." ;;
esac

echo
echo "============================================"
echo "  TiltoCore est desinstalle."
echo "  Pour le reinstaller :  sh installer.sh"
echo "  (toujours sans sudo devant)"
echo "  Les paquets systeme (python3-tk, bluez...) sont"
echo "  laisses en place : d'autres programmes s'en servent."
echo "============================================"
