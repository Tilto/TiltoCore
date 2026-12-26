#!/bin/sh
# Lance TiltoCore (Linux). Options : --reduit (demarre reduit)
cd "$(dirname "$0")" || exit 1
if [ "$(uname -s)" = "Darwin" ]; then     # macOS : c'est le script Mac qu'il faut (pas de BlueZ sur Mac)
  echo "macOS detecte : lancement de lancer_mac.command"
  exec sh ./lancer_mac.command "$@"
fi
if [ "$(id -u)" = "0" ]; then
  echo "Ne lance pas TiltoCore avec sudo : son icone ne pourrait pas se placer dans la barre"
  echo "du bureau et ses fichiers deviendraient inaccessibles. Tape simplement :  sh lancer.sh"
  exit 1
fi
if [ ! -x venv/bin/python ]; then
  echo "TiltoCore n'est pas encore installe : lance d'abord  sh installer.sh"
  exit 1
fi
exec venv/bin/python tiltocore.pyw "$@"
