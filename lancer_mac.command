#!/bin/sh
# Lance TiltoCore (macOS) : double-clic dans le Finder. Options : --reduit (demarre reduit dans le Dock)
cd "$(dirname "$0")" || exit 1
if [ ! -x venv/bin/python ]; then
  echo "TiltoCore n'est pas encore installe : double-clic d'abord sur installer_mac.command"
  printf "Appuie sur Entree pour fermer..."; read r
  exit 1
fi
exec venv/bin/python tiltocore.pyw "$@"
