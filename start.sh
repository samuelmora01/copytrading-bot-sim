#!/bin/bash
# Arranca todos los perfiles en segundo plano (los que ya estén corriendo se dejan igual).
cd "$(dirname "$0")"
if ls "$HOME"/Library/LaunchAgents/com.copytrading.*.plist >/dev/null 2>&1; then
  echo "Los bots están instalados como servicio (arrancan solos). Usa: bash bot/servicio.sh estado"
  exit 0
fi
for f in profiles/*.json; do
  p=$(basename "$f" .json)
  mkdir -p "data/$p"
  if [ -f "data/$p/bot.pid" ] && kill -0 "$(cat "data/$p/bot.pid")" 2>/dev/null; then
    echo "$p: ya está corriendo (pid $(cat "data/$p/bot.pid"))"
  else
    [ -n "$started" ] && { echo "esperando 90 s para no saturar la API..."; sleep 90; }
    nohup python3 run.py "$p" >> "data/$p/bot.log" 2>&1 &
    echo $! > "data/$p/bot.pid"
    echo "$p: arrancado (pid $!)"
    started=1
  fi
done
