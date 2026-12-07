#!/bin/sh
# Sperre im HL2-Look: hyprlock (~/.config/hypr/hyprlock.conf).
# Startet hyprlock nicht oder stuerzt es ab, uebernimmt swaylock — Sway laesst
# nach einem abgestuerzten Lock-Client einen neuen die Sperre uebernehmen.
#
# Im Hintergrund, weil swayidle -w auf den Befehl wartet und hyprlock (anders
# als swaylock -f) erst beim Entsperren zurueckkehrt. Gewartet wird, bis ein
# Lock-Client laeuft (hoechstens 3 s), plus 1 s zum Zeichnen: before-sleep legt
# den Rechner danach schlafen, und die Sperre muss vorher stehen.
# ponytail: Prozess statt echter Sperr-Bestaetigung; hyprlock meldet keine Bereitschaft
pgrep -x hyprlock >/dev/null && exit 0
date +%s%N > "${XDG_RUNTIME_DIR:-/tmp}/hl2-lock-start"  # Startpunkt fuer den Ladebalken
( hyprlock || swaylock -f ) &
for _ in 1 2 3 4 5 6; do
    pgrep -x 'hyprlock|swaylock' >/dev/null && break
    sleep 0.5
done
sleep 1
