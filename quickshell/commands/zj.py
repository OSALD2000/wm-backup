#!/usr/bin/python3
"""Zellij-Sessions aus der Befehlsleiste (commands.json: #zj).

zj.py                Auswahl aus allen Sessions (ask.sh-Liste), dann wie zj.py NAME
zj.py NAME [TAB]     Fenster der Session fokussieren, sonst in neuem Alacritty
                     anhaengen bzw. anlegen (Ordner per zoxide, sonst ~);
                     TAB = Nummer (1 …) oder Name des Zellij-Tabs

Fenster = sway-Fenster mit Titel "NAME | …" (so setzt Zellij den Titel), gilt also
auch fuer von Hand gestartete Sessions. Ausgabe = Meldung fuer die Leiste.
"""
import json
import os
import re
import subprocess
import sys

ASK = os.path.expanduser("~/.config/sway/scripts/ask.sh")
ZELLIJ = os.path.expanduser("~/.local/bin/zellij")  # nicht im PATH von sway


def sessions():
    r = subprocess.run([ZELLIJ, "list-sessions", "-s", "-n"], capture_output=True, text=True)
    return [s for s in r.stdout.split() if s]


def window(name):
    tree = json.loads(subprocess.run(["swaymsg", "-t", "get_tree"], capture_output=True, text=True).stdout)
    stack = [tree]
    while stack:
        n = stack.pop()
        if n.get("pid") and (n.get("name") or "").startswith(name + " | "):
            return n["id"]
        stack += n.get("nodes", []) + n.get("floating_nodes", [])


def main(args):
    if not args:
        names = sessions()
        if not names:
            return "keine Zellij-Session, #zj name legt eine an"
        r = subprocess.run([ASK, "Zellij", "-"], input="\n".join(names), capture_output=True, text=True)
        args = r.stdout.split()[:1]
        if not args:
            return ""
    name, tab = args[0], " ".join(args[1:])
    if not re.fullmatch(r"\w[\w.-]*", name):
        sys.exit("Session-Name nur aus Buchstaben, Ziffern, . - _")
    known = name in sessions()
    act = None
    if tab:  # vor dem Starten pruefen: ein falscher Tab startet nichts
        if not known:
            sys.exit(f"{name} gibt es noch nicht, also keinen Tab {tab}: erst #zj {name}")
        r = subprocess.run([ZELLIJ, "-s", name, "action", "list-tabs", "-j"], capture_output=True, text=True)
        names = [t["name"] for t in json.loads(r.stdout or "[]")]
        if not (tab.isdigit() and 1 <= int(tab) <= len(names) or tab in names):
            sys.exit(f"kein Tab {tab} in {name} (1-{len(names)}: {', '.join(names)})")
        act = ["go-to-tab", tab] if tab.isdigit() else ["go-to-tab-name", tab]
    con = window(name)
    if con:
        subprocess.run(["swaymsg", "-q", f"[con_id={con}] focus"])
    else:
        z = subprocess.run(["zoxide", "query", name], capture_output=True, text=True).stdout.strip()
        subprocess.Popen(["alacritty", "-e", ZELLIJ, "attach", "-c", name], cwd=z or os.path.expanduser("~"),
                         stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         start_new_session=True)
    if act:
        subprocess.run([ZELLIJ, "-s", name, "action", *act], stdout=subprocess.DEVNULL)
    return f"{name}" + (f" Tab {tab}" if act else "") + ("" if known else " (neu)")


if __name__ == "__main__":
    print(main(sys.argv[1:]))
