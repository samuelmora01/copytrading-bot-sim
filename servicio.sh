#!/bin/bash
# Deja los bots corriendo como servicio de macOS (LaunchAgent):
#   - arrancan solos al iniciar sesión y se reinician si se caen
#   - mientras corren, el Mac NO entra en reposo (caffeinate -i); la pantalla sí puede apagarse
#
#   bash bot/servicio.sh instalar     # activar (detiene los bots lanzados a mano con start.sh)
#   bash bot/servicio.sh estado       # ¿están corriendo?
#   bash bot/servicio.sh desinstalar  # detener y quitar el arranque automático
#   sudo bash bot/servicio.sh sistema # arrancar al prender el Mac, SIN iniciar sesión (pide contraseña)
#   sudo bash bot/servicio.sh quitar-sistema
set -e
cd "$(dirname "$0")"
BOT_DIR="$(pwd -P)"
AGENTS="$HOME/Library/LaunchAgents"
PY="$(command -v python3)"
UID_N="$(id -u)"
label() { echo "com.copytrading.$1"; }

instalar() {
  bash stop.sh >/dev/null 2>&1 || true   # evitar bots duplicados
  mkdir -p "$AGENTS"
  for f in profiles/*.json; do
    p=$(basename "$f" .json); l=$(label "$p"); plist="$AGENTS/$l.plist"
    mkdir -p "data/$p"
    cat > "$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$l</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-i</string>
    <string>$PY</string><string>-u</string><string>$BOT_DIR/run.py</string><string>$p</string>
  </array>
  <key>WorkingDirectory</key><string>$BOT_DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$BOT_DIR/data/$p/bot.log</string>
  <key>StandardErrorPath</key><string>$BOT_DIR/data/$p/bot.log</string>
</dict>
</plist>
EOF
    launchctl bootout "gui/$UID_N/$l" 2>/dev/null || true
    launchctl bootstrap "gui/$UID_N" "$plist"
    echo "$p: servicio instalado"
  done
}

desinstalar() {
  for plist in "$AGENTS"/com.copytrading.*.plist; do
    [ -f "$plist" ] || continue
    l=$(basename "$plist" .plist)
    launchctl bootout "gui/$UID_N/$l" 2>/dev/null || true
    rm -f "$plist"
    echo "${l#com.copytrading.}: servicio quitado"
  done
}

# Modo sistema: LaunchDaemon que corre con tu usuario desde el arranque, antes de iniciar sesión.
# Además activa que el Mac se encienda solo cuando vuelve la luz.
sistema() {
  [ "$(id -u)" = "0" ] || { echo "Este modo necesita permisos: corre  sudo bash bot/servicio.sh sistema"; exit 1; }
  local usuario="${SUDO_USER:?Ejecútalo con sudo desde tu usuario}"
  local uid_u; uid_u=$(id -u "$usuario")
  # quitar los LaunchAgents de sesión para no duplicar bots
  for plist in /Users/"$usuario"/Library/LaunchAgents/com.copytrading.*.plist; do
    [ -f "$plist" ] || continue
    launchctl bootout "gui/$uid_u/$(basename "$plist" .plist)" 2>/dev/null || true
    rm -f "$plist"
  done
  local py; py=$(sudo -u "$usuario" bash -lc 'command -v python3')
  for f in profiles/*.json; do
    p=$(basename "$f" .json); l=$(label "$p"); plist="/Library/LaunchDaemons/$l.plist"
    cat > "$plist" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$l</string>
  <key>UserName</key><string>$usuario</string>
  <key>ProgramArguments</key>
  <array>
    <string>/usr/bin/caffeinate</string><string>-i</string>
    <string>$py</string><string>-u</string><string>$BOT_DIR/run.py</string><string>$p</string>
  </array>
  <key>WorkingDirectory</key><string>$BOT_DIR</string>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$BOT_DIR/data/$p/bot.log</string>
  <key>StandardErrorPath</key><string>$BOT_DIR/data/$p/bot.log</string>
</dict>
</plist>
EOF
    chown root:wheel "$plist"; chmod 644 "$plist"
    launchctl bootout "system/$l" 2>/dev/null || true
    launchctl bootstrap system "$plist"
    echo "$p: arranca con el Mac (sin iniciar sesión)"
  done
  pmset autorestart 1 && echo "El Mac se encenderá solo cuando vuelva la luz ✓"
}

quitar_sistema() {
  [ "$(id -u)" = "0" ] || { echo "Corre: sudo bash bot/servicio.sh quitar-sistema"; exit 1; }
  for plist in /Library/LaunchDaemons/com.copytrading.*.plist; do
    [ -f "$plist" ] || continue
    launchctl bootout "system/$(basename "$plist" .plist)" 2>/dev/null || true
    rm -f "$plist"; echo "$(basename "$plist" .plist): quitado"
  done
  echo "Si quieres el modo normal otra vez: bash bot/servicio.sh instalar"
}

estado() {
  for f in profiles/*.json; do
    p=$(basename "$f" .json); l=$(label "$p")
    pid=$(launchctl print "gui/$UID_N/$l" 2>/dev/null | awk '/^\tpid = /{print $3}')
    modo="sesión"
    if [ -z "$pid" ]; then pid=$(launchctl print "system/$l" 2>/dev/null | awk '/^\tpid = /{print $3}'); modo="arranque del Mac"; fi
    if [ -n "$pid" ]; then echo "$p: corriendo (pid $pid, modo $modo)"; else echo "$p: NO está corriendo como servicio"; fi
  done
  pmset -g assertions | grep -q "caffeinate" && echo "Reposo del Mac: bloqueado mientras corren los bots ✓"
  [ "$(pmset -g | awk '/autorestart/{print $2}')" = "1" ] && echo "Encendido automático al volver la luz: activado ✓" || echo "Encendido automático al volver la luz: desactivado (sudo bash bot/servicio.sh sistema)"
}

case "$1" in
  instalar) instalar; sleep 3; estado ;;
  desinstalar) desinstalar ;;
  sistema) sistema; sleep 3; estado ;;
  quitar-sistema) quitar_sistema ;;
  estado) estado ;;
  *) echo "Uso: bash bot/servicio.sh instalar | estado | desinstalar   ·   sudo bash bot/servicio.sh sistema | quitar-sistema"; exit 1 ;;
esac
