#!/bin/bash
# Para todos los perfiles. Su estado se conserva: start.sh los retoma donde lo dejaron.
cd "$(dirname "$0")"
for pidf in data/*/bot.pid; do
  [ -f "$pidf" ] || continue
  p=$(basename "$(dirname "$pidf")")
  if kill "$(cat "$pidf")" 2>/dev/null; then echo "$p: parado"; else echo "$p: no estaba corriendo"; fi
  rm -f "$pidf"
done
