#!/bin/sh
# Lance TiltoCore (Linux). Options : --reduit (demarre reduit)
cd "$(dirname "$0")" || exit 1
if [ ! -x venv/bin/python ]; then
  echo "TiltoCore n'est pas encore installe : lance d'abord  sh installer.sh"
  exit 1
fi
exec venv/bin/python tiltocore.pyw "$@"
