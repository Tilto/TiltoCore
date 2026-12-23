#!/bin/sh
# Installation de TiltoCore sous Linux (Debian, Ubuntu, Raspberry Pi OS, Mint, Fedora...)
# Usage : sh installer.sh   (une seule fois, puis a chaque nouvelle version si besoin)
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

# --- paquets systeme manquants (tkinter, venv, notifications, bluetooth)
need=""
[ -z "$PY" ] && need="$need python3"
if [ -n "$PY" ]; then
  "$PY" -c 'import tkinter' 2>/dev/null || need="$need python3-tk"
  "$PY" -c 'import ensurepip, venv' 2>/dev/null || need="$need python3-venv"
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
echo "Creation de l'environnement de l'application..."
if [ ! -x venv/bin/python ]; then
  "$PY" -m venv venv || { echo "[ERREUR] Impossible de creer l'environnement Python (paquet python3-venv ?)"; exit 1; }
fi
venv/bin/python -m pip install --upgrade pip
if ! venv/bin/python -m pip install -r requirements.txt; then
  echo "[ERREUR] Installation des librairies echouee."
  exit 1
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
if [ -d "$HOME/Desktop" ]; then cp "$APPS/tiltocore.desktop" "$HOME/Desktop/" 2>/dev/null; fi
if [ -d "$HOME/Bureau" ]; then cp "$APPS/tiltocore.desktop" "$HOME/Bureau/" 2>/dev/null; fi

echo
echo "============================================"
echo "  Installation terminee !"
echo "  Lance TiltoCore depuis le menu des applications"
echo "  (ou ./lancer.sh dans ce dossier)."
echo "  Si le module demande un code PIN Bluetooth :"
echo "  Reglages > MeshCore > Code PIN Bluetooth."
echo "============================================"
