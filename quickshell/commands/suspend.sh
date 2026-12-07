#!/bin/sh
# #suspend N — Laptop in N Minuten schlafen legen (systemd-Timer, ueberlebt die Leiste).
# #suspend ohne Zahl = laufenden Timer abbrechen. Neuer Aufruf ersetzt den alten.
# Vertrag aller Befehle: siehe CommandBar.qml (stdout optional {"notify": "..."}).
unit=suspend-timer
case "$1" in  # erst pruefen: ein Tippfehler darf den laufenden Timer nicht abbrechen
  *[!0-9]*|0*) echo "Minuten als Zahl ab 1, z. B. #suspend 30" >&2; exit 1 ;;
esac
systemctl --user stop "$unit.timer" 2>/dev/null
systemctl --user reset-failed "$unit.service" 2>/dev/null
[ -n "$1" ] || { echo '{"notify": "Suspend-Timer aus"}'; exit 0; }
systemd-run --user --quiet --unit="$unit" --on-active="${1}m" systemctl suspend || exit 1
printf '{"notify": "Suspend um %s (in %s min), #suspend = abbrechen"}\n' "$(date -d "+$1 min" +%H:%M)" "$1"
