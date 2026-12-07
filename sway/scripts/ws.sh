#!/bin/sh
# ws.sh go N | move N [CON] — Workspace N (1-12, Name "N", sway/config).
# go: hin, auch wenn er auf einem anderen Bildschirm liegt; danach focus output,
#     weil nur focus die Maus mitzieht (mouse_warping), workspace nicht.
# move: aktives Fenster dorthin (Super+Shift+N, Fokus bleibt); mit CON dieses
#     Fenster, und der Fokus geht mit (Befehlsleiste, m davor).
# Gibt es N noch nicht, legt sway ihn auf seinem Startbildschirm an.
case $1 in
    go)
        swaymsg -q "workspace --no-auto-back-and-forth number $2" || exit 1
        out=$(swaymsg -t get_workspaces | jq -r ".[] | select(.focused).output")
        swaymsg -q focus output "$out" ;;
    move)
        if [ -n "$3" ]; then
            swaymsg -q "[con_id=$3] move container to workspace number $2; [con_id=$3] focus"
        else
            swaymsg -q "move container to workspace number $2"
        fi ;;
    *) echo "ws.sh go N | move N [CON]" >&2; exit 2 ;;
esac
