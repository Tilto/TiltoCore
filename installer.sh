#!/bin/sh
# Installation de TiltoCore sous Linux (Debian, Ubuntu, Raspberry Pi OS, Mint, Fedora...)
# Usage : sh installer.sh   (une seule fois, puis a chaque nouvelle version si besoin)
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
if [ "$(uname -s)" = "Darwin" ]; then     # macOS : c'est le script Mac qu'il faut (pas de BlueZ sur Mac)
  echo "macOS detecte : lancement de installer_mac.command"
  exec sh ./installer_mac.command "$@"
fi
DIR="$(pwd)"

echo "============================================"
echo "  Installation de TiltoCore (Linux)"
echo "============================================"
echo

if [ "$(id -u)" = "0" ]; then
  echo "[ERREUR] Ne lance pas l'installation avec sudo."
  echo "         Tape simplement :  sh installer.sh"
  echo "         (le script demande lui-meme le mot de passe quand il en a besoin)"
  exit 1
fi

# fichiers crees par root (programme lance avec sudo) : on les remet a ton nom
if [ -n "$(find . ! -user "$(id -u)" -print -quit 2>/dev/null)" ]; then
  echo "Des fichiers appartiennent a l'administrateur (programme lance avec sudo)."
  echo "Mot de passe administrateur demande pour les remettre a ton nom..."
  sudo chown -R "$(id -un)": "$DIR" || exit 1
  echo
fi

# --- Python 3.10 ou plus
find_python() {
  # le premier Python >= 3.10 qui a tkinter ; a defaut, le premier Python >= 3.10
  PY=""; PYNOTK=""
  for c in python3.13 python3.12 python3.11 python3.10 python3; do
    command -v "$c" >/dev/null 2>&1 || continue
    "$c" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)' 2>/dev/null || continue
    if "$c" -c 'import tkinter' 2>/dev/null; then PY="$(command -v "$c")"; return; fi
    [ -z "$PYNOTK" ] && PYNOTK="$(command -v "$c")"
  done
  PY="$PYNOTK"
}
find_python

# nom du paquet apt qui fournit venv + pip pour CE Python (ex. python3.12-venv sous Ubuntu 24.04) :
# python3-venv seul ne suffit pas si le Python choisi n'est pas celui par defaut du systeme
venv_pkg() {
  v="$("$PY" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null)"
  if [ -n "$v" ] && command -v apt-cache >/dev/null 2>&1 && apt-cache show "python$v-venv" >/dev/null 2>&1; then
    echo "python3-venv python$v-venv"
  else
    echo "python3-venv"
  fi
}

# icone dans la barre du bureau : pystray utilise un "indicateur" (comme Telegram, Wi-Fi, batterie)
# s'il trouve gi + AppIndicator ; sinon il se rabat sur l'ancienne methode X11 (icone mal placee,
# trop grande, sous MATE notamment)
ind_ok() {
  "$1" -c "
import gi
gi.require_version('Gtk', '3.0')
try:
    gi.require_version('AyatanaAppIndicator3', '0.1')
except ValueError:
    gi.require_version('AppIndicator3', '0.1')
" 2>/dev/null
}
ind_pkg() {
  # seulement pour le Python du systeme (python3-gi est compile pour lui)
  "$PY" -c 'import sys; sys.exit(0 if sys.prefix == "/usr" else 1)' 2>/dev/null || return
  command -v apt-cache >/dev/null 2>&1 || return
  ind_ok "$PY" && return
  p=""
  "$PY" -c 'import gi' 2>/dev/null || p="python3-gi"
  apt-cache show gir1.2-ayatanaappindicator3-0.1 >/dev/null 2>&1 && p="$p gir1.2-ayatanaappindicator3-0.1"
  echo "$p"
}

# --- paquets systeme manquants (tkinter, venv, icone, notifications, bluetooth)
need=""
[ -z "$PY" ] && need="$need python3"
if [ -n "$PY" ]; then
  "$PY" -c 'import tkinter' 2>/dev/null || need="$need python3-tk"
  "$PY" -c 'import ensurepip, venv' 2>/dev/null || need="$need $(venv_pkg)"
  ip="$(ind_pkg)"; [ -n "$ip" ] && need="$need $ip"
fi
command -v notify-send >/dev/null 2>&1 || need="$need libnotify-bin"
command -v bluetoothctl >/dev/null 2>&1 || need="$need bluez"

if [ -n "$need" ]; then
  echo "Paquets systeme manquants :$need"
  if command -v apt-get >/dev/null 2>&1; then
    printf "Les installer maintenant avec apt (mot de passe administrateur demande) ? [O/n] "
    read rep
    case "$rep" in
      n|N) echo "Installation des paquets ignoree." ;;
      *) sudo apt-get update && sudo apt-get install -y $need ;;
    esac
  else
    echo "Installe-les avec le gestionnaire de paquets de ta distribution"
    echo "(Fedora : python3-tkinter libnotify bluez), puis relance ce script."
  fi
  echo
  find_python
fi

if [ -z "$PY" ]; then
  echo "[ERREUR] Python 3.10 ou plus est introuvable. Installe-le puis relance ce script."
  exit 1
fi
if ! "$PY" -c 'import tkinter' 2>/dev/null; then
  echo "[ERREUR] tkinter manque (paquet python3-tk). Installe-le puis relance ce script."
  exit 1
fi
echo "Python trouve : $PY ($("$PY" -V 2>&1))"
echo

# --- environnement de l'application
if ! "$PY" -c 'import ensurepip, venv' 2>/dev/null; then
  echo "[ERREUR] Le module venv/pip manque pour $PY."
  echo "         Installe-le puis relance ce script :"
  echo "         sudo apt install $(venv_pkg)"
  exit 1
fi

# un environnement est utilisable si son Python demarre et qu'il contient pip
venv_ok() {
  [ -x venv/bin/python ] && venv/bin/python -m pip --version >/dev/null 2>&1
}

echo "Creation de l'environnement de l'application..."
if [ -e venv ] && ! venv_ok; then
  # environnement abime : cree sans pip (python3-venv manquait lors d'un essai precedent)
  # ou Python du systeme mis a jour depuis. On essaie de le reparer, sinon on le refait.
  echo "Environnement existant incomplet : reparation..."
  venv/bin/python -m ensurepip --upgrade >/dev/null 2>&1
  if ! venv_ok; then
    echo "Reparation impossible : l'environnement est recree."
    rm -rf venv
  fi
fi
if [ ! -e venv ]; then
  if ! "$PY" -m venv venv || ! venv_ok; then
    rm -rf venv
    echo "[ERREUR] Impossible de creer l'environnement Python avec pip."
    echo "         Installe ce paquet puis relance ce script :"
    echo "         sudo apt install $(venv_pkg)"
    exit 1
  fi
fi
venv/bin/python -m pip install --upgrade pip
if ! venv/bin/python -m pip install -r requirements.txt; then
  echo
  echo "[ERREUR] Installation des librairies echouee."
  echo "         Verifie la connexion Internet, puis relance ce script."
  echo "         Si l'erreur continue, supprime le dossier venv (rm -rf venv) et relance."
  exit 1
fi
# gi (paquet python3-gi du systeme) rendu visible dans l'environnement, pour l'icone "indicateur"
if ind_ok "$PY" && ! ind_ok venv/bin/python; then
  SP="$(venv/bin/python -c 'import sysconfig; print(sysconfig.get_paths()["purelib"])' 2>/dev/null)"
  GI="$("$PY" -c 'import gi, os; print(os.path.dirname(gi.__file__))' 2>/dev/null)"
  if [ -n "$SP" ] && [ -n "$GI" ] && [ ! -e "$SP/gi" ]; then
    ln -s "$GI" "$SP/gi"
    ind_ok venv/bin/python || rm -f "$SP/gi"     # versions de Python differentes : on laisse tomber
  fi
fi
if ind_ok venv/bin/python; then
  echo "Icone TiltoCore : dans la zone des indicateurs du bureau."
else
  echo "Icone TiltoCore : methode X11 (paquets python3-gi et gir1.2-ayatanaappindicator3-0.1 absents)."
fi

chmod +x lancer.sh 2>/dev/null

# --- raccourci dans le menu des applications
APPS="$HOME/.local/share/applications"
mkdir -p "$APPS"
cat > "$APPS/tiltocore.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=TiltoCore
Comment=Client MeshCore (Bluetooth)
Exec="$DIR/venv/bin/python" "$DIR/tiltocore.pyw"
Path=$DIR
Icon=$DIR/tiltocore.png
Terminal=false
Categories=Network;HamRadio;
StartupWMClass=Tk
EOF
chmod +x "$APPS/tiltocore.desktop"
BUREAU="$(xdg-user-dir DESKTOP 2>/dev/null)"      # nom du bureau selon la langue (Bureau, Escritorio...)
for b in "$BUREAU" "$HOME/Desktop" "$HOME/Bureau"; do
  if [ -n "$b" ] && [ "$b" != "$HOME" ] && [ -d "$b" ]; then
    cp "$APPS/tiltocore.desktop" "$b/" 2>/dev/null
    chmod +x "$b/tiltocore.desktop" 2>/dev/null
    command -v gio >/dev/null 2>&1 && gio set "$b/tiltocore.desktop" metadata::trusted true 2>/dev/null
    break
  fi
done

echo
echo "============================================"
echo "  Installation terminee !"
echo "  Lance TiltoCore depuis le menu des applications"
echo "  (ou sh lancer.sh dans ce dossier), sans sudo."
echo "  Pour desinstaller : sh desinstaller.sh"
echo "  Si le module demande un code PIN Bluetooth :"
echo "  Reglages > MeshCore > Code PIN Bluetooth."
echo "============================================"
