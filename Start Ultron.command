#!/bin/bash
# Opens Ultron in its own window on a Mac. Starts the background app first if it is not
# running (menu-bar icon + floating orb; right-click the orb for options).
cd "$(dirname "$0")" || exit 1
if [ ! -x .venv/bin/python ]; then
  echo "Ultron isn't installed here yet. See 'Run it' in README.md."
  exit 1
fi
nohup .venv/bin/python -m ultron.ultron_desktop --open >/dev/null 2>&1 &
echo "Ultron is starting. You can close this window."
