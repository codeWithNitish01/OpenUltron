#!/usr/bin/env bash
# build-doctor.sh - read-only pre-flight checks for local and CI release builds.
#
# It does not build anything and does not change any files. It prints the tool
# versions, checks that the lockfiles and local build inputs are present, and
# reports a local sccache server if one is configured and has errors.
#
# Exit code 0: no failed check (warnings may be present).
# Exit code 1: at least one failed check.
#
# Usage: bash scripts/build-doctor.sh   (or: make build-doctor)
set -u

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT" || exit 1

FAILED=0
WARNED=0

ok()   { printf '  ok    %s\n' "$*"; }
warn() { printf '  warn  %s\n' "$*"; WARNED=$((WARNED + 1)); }
fail() { printf '  FAIL  %s\n' "$*"; FAILED=$((FAILED + 1)); }

echo "== tool versions =="
for tool in uv node npm cargo rustc; do
  if command -v "$tool" >/dev/null 2>&1; then
    printf '  %-6s %s\n' "$tool" "$("$tool" --version 2>&1 | head -1)"
  else
    warn "$tool is not on PATH"
  fi
done

echo "== lockfiles =="
for lock in uv.lock frontend/package-lock.json frontend/src-tauri/Cargo.lock; do
  if [ -s "$lock" ]; then
    ok "$lock"
  else
    fail "$lock is missing or empty"
  fi
done

echo "== local build inputs =="
if [ -d .venv ]; then
  if [ uv.lock -nt .venv ]; then
    warn ".venv is older than uv.lock: run 'uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser'"
  else
    ok ".venv present"
  fi
else
  warn ".venv missing: run 'uv sync --extra desktop --extra voice --extra ultron-desktop --extra browser'"
fi

if [ -d frontend/node_modules ]; then
  if [ frontend/package-lock.json -nt frontend/node_modules ]; then
    warn "frontend/node_modules is older than package-lock.json: run 'npm ci' in frontend/"
  else
    ok "frontend/node_modules present"
  fi
else
  warn "frontend/node_modules missing: run 'npm ci' in frontend/"
fi

echo "== Ollama sidecar =="
sidecars=$(ls frontend/src-tauri/binaries/ollama-* 2>/dev/null || true)
if [ -n "$sidecars" ]; then
  for f in $sidecars; do
    if [ -f "$f" ] && [ ! -x "$f" ] && [ "${f##*.}" != "exe" ]; then
      warn "$f is not executable (chmod +x)"
    else
      ok "$f"
    fi
  done
else
  warn "no Ollama sidecar in frontend/src-tauri/binaries/: run 'bash frontend/src-tauri/scripts/download-ollama.sh' for a desktop build"
fi

echo "== sccache =="
if command -v sccache >/dev/null 2>&1; then
  stats=$(sccache --show-stats 2>/dev/null || true)
  if [ -z "$stats" ]; then
    warn "sccache is installed but --show-stats returned nothing (server not started yet)"
  else
    errors=$(printf '%s\n' "$stats" | awk '/^Cache errors/ {print $NF; exit}')
    read_errors=$(printf '%s\n' "$stats" | awk '/^Cache read errors/ {print $NF; exit}')
    if [ "${errors:-0}" != "0" ] || [ "${read_errors:-0}" != "0" ]; then
      fail "sccache reports errors (Cache errors=${errors:-?}, Cache read errors=${read_errors:-?}): run 'sccache --show-stats' and clear SCCACHE_DIR if needed"
    else
      ok "sccache has no cache errors"
    fi
  fi
else
  printf '  note  sccache not on PATH (optional; CI uses mozilla-actions/sccache-action)\n'
fi
printf '  RUSTC_WRAPPER=%s\n' "${RUSTC_WRAPPER:-<unset>}"

echo "== cache key inputs =="
hash_cmd=""
if command -v sha256sum >/dev/null 2>&1; then
  hash_cmd="sha256sum"
elif command -v shasum >/dev/null 2>&1; then
  hash_cmd="shasum -a 256"
fi
if [ -z "$hash_cmd" ]; then
  printf '  note  no sha256sum or shasum on PATH; skipping hashes
'
else
  for lock in uv.lock frontend/package-lock.json frontend/src-tauri/Cargo.lock; do
    if [ -s "$lock" ]; then
      printf '  %s  %s
' "$($hash_cmd "$lock" | cut -c1-12)" "$lock"
    fi
  done
fi

echo
if [ "$FAILED" -gt 0 ]; then
  echo "build-doctor: $FAILED failed, $WARNED warning(s)"
  exit 1
fi
echo "build-doctor: no failures, $WARNED warning(s)"
exit 0
