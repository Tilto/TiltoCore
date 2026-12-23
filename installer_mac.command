#!/bin/sh
# Installation de TiltoCore sous macOS (11 Big Sur ou plus recent, Mac Intel ou Apple Silicon)
# Usage : double-clic sur ce fichier dans le Finder (ou : sh installer_mac.command dans le Terminal).
# Une seule fois, puis a chaque nouvelle version si besoin.
cd "$(dirname "$0")" || exit 1
DIR="$(pwd)"

echo "============================================"
echo "  Installation de TiltoCore (macOS)"
echo "============================================"
echo

# --- Python 3.10 ou plus, avec tkinter (Tk 8.6)
# Le Python d'Apple (/usr/bin/python3) est trop ancien : il faut celui de python.org (conseille)
# ou de Homebrew (brew install python python-tk).
find_python() {
  PY=""
  for c in /Library/Frameworks/Python.framework/Versions/3.1[0-9]/bin/python3 \
           /opt/homebrew/bin/python3.1[0-9] /usr/local/bin/python3.1[0-9] \
           python3.13 python3.12 python3.11 python3.10 python3; do
    if [ -x "$c" ]; then p="$c"; else p="$(command -v "$c" 2>/dev/null)"; fi
    [ -n "$p" ] && [ -x "$p" ] || continue
    "$p" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3, 10) else 1)' 2>/dev/null || continue
    "$p" -c 'import tkinter, sys; sys.exit(0 if tkinter.TkVersion >= 8.6 else 1)' 2>/dev/null || continue
    PY="$p"; return
  done
}
find_python

if [ -z "$PY" ]; then
  echo "[ERREUR] Python 3.10 ou plus (avec tkinter) est introuvable sur ce Mac."
  echo
  echo "Installe Python depuis https://www.python.org/downloads/macos/"
  echo "(paquet « macOS 64-bit universal2 installer », il contient tkinter),"
  echo "puis relance ce fichier."
  echo "Avec Homebrew : brew install python python-tk"
  echo
  open "https://www.python.org/downloads/macos/" 2>/dev/null
  printf "Appuie sur Entree pour fermer..."; read r
  exit 1
fi
echo "Python trouve : $PY ($("$PY" -V 2>&1))"
echo

# --- environnement de l'application
echo "Creation de l'environnement de l'application..."
if [ ! -x venv/bin/python ]; then
  "$PY" -m venv venv || { echo "[ERREUR] Impossible de creer l'environnement Python"; read r; exit 1; }
fi
venv/bin/python -m pip install --upgrade pip
if ! venv/bin/python -m pip install -r requirements.txt; then
  echo "[ERREUR] Installation des librairies echouee."
  printf "Appuie sur Entree pour fermer..."; read r
  exit 1
fi
chmod +x lancer_mac.command installer_mac.command 2>/dev/null

# --- application « TiltoCore » (dans ~/Applications : Launchpad, Spotlight, Dock)
# Elle lance simplement venv/bin/python tiltocore.pyw ; son Info.plist explique a macOS pourquoi
# TiltoCore utilise le Bluetooth (sans cette phrase, macOS refuse l'acces).
APP="$HOME/Applications/TiltoCore.app"
echo
echo "Creation de l'application $APP ..."
mkdir -p "$APP/Contents/MacOS" "$APP/Contents/Resources"
cat > "$APP/Contents/MacOS/TiltoCore" <<EOF
#!/bin/sh
cd "$DIR" || exit 1
exec "$DIR/venv/bin/python" "$DIR/tiltocore.pyw" "\$@"
EOF
chmod +x "$APP/Contents/MacOS/TiltoCore"
cat > "$APP/Contents/Info.plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key><string>TiltoCore</string>
  <key>CFBundleDisplayName</key><string>TiltoCore</string>
  <key>CFBundleIdentifier</key><string>net.tchiniss.tiltocore</string>
  <key>CFBundleExecutable</key><string>TiltoCore</string>
  <key>CFBundleIconFile</key><string>TiltoCore</string>
  <key>CFBundlePackageType</key><string>APPL</string>
  <key>CFBundleShortVersionString</key><string>1.0</string>
  <key>LSMinimumSystemVersion</key><string>11.0</string>
  <key>NSHighResolutionCapable</key><true/>
  <key>NSBluetoothAlwaysUsageDescription</key>
  <string>TiltoCore se connecte en Bluetooth a ton module MeshCore.</string>
  <key>NSLocationWhenInUseUsageDescription</key>
  <string>TiltoCore peut regler la position de ton module sur celle du Mac.</string>
</dict>
</plist>
EOF
# icone : tiltocore.png -> TiltoCore.icns (outils fournis avec macOS)
if [ -f tiltocore.png ] && command -v sips >/dev/null 2>&1 && command -v iconutil >/dev/null 2>&1; then
  ICS="$(mktemp -d)/TiltoCore.iconset"
  mkdir -p "$ICS"
  for s in 16 32 128 256 512; do
    sips -z $s $s tiltocore.png --out "$ICS/icon_${s}x${s}.png" >/dev/null 2>&1
    d=$((s * 2)); sips -z $d $d tiltocore.png --out "$ICS/icon_${s}x${s}@2x.png" >/dev/null 2>&1
  done
  iconutil -c icns "$ICS" -o "$APP/Contents/Resources/TiltoCore.icns" 2>/dev/null
fi
touch "$APP"

echo
echo "============================================"
echo "  Installation terminee !"
echo "  Lance TiltoCore depuis Launchpad / Spotlight (« TiltoCore »),"
echo "  ou double-clic sur lancer_mac.command dans ce dossier."
echo
echo "  Au premier lancement, macOS demande l'autorisation d'utiliser"
echo "  le Bluetooth : clique sur « Autoriser »."
echo "  Si le module demande un code PIN, macOS l'affiche dans une fenetre."
echo "============================================"
printf "Appuie sur Entree pour fermer..."; read r
