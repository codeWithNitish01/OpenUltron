#!/bin/bash
# Starts Ultron on a Mac: the menu bar icon, the floating orb and the Ultron window.
#   Double-click it in the Finder, or in Terminal:
#   "./Start Ultron.command"              start (the first time, it asks for your AI key)
#   "./Start Ultron.command" --setup      change your AI, keys and extras
#   "./Start Ultron.command" --no-start   setup and checks only
# This window says what is wrong if Ultron can't start, and stays open so you can read it.
cd "$(dirname "$0")" || exit 1

# The Finder doesn't pass on your shell's PATH: look where these are usually installed.
export PATH="$PATH:/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$HOME/.npm-global/bin"

if [ ! -x .venv/bin/python ]; then
  echo "[X] Ultron isn't installed in this folder yet: the .venv folder is missing."
  echo
  echo "    Install it with uv (https://docs.astral.sh/uv/), in this folder:"
  echo "      uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser"
  echo "      cd frontend && npx -y npm@11.19.0 install"
  exit 1
fi

exec .venv/bin/python -m ultron.launcher "$@"
