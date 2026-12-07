#!/usr/bin/python3
"""Session parken (Super+Ctrl+p) / zurueckholen (Super+Ctrl+Shift+p).

park.py save [NAME]     Name (sonst per ask.sh), alle Fenster aller Monitore
                        (ohne Scratchpad und ohne Workspace 4 selbst: dort liegt
                        schon Geparktes) merken und auf Workspace 4 schieben.
park.py restore [NAME]  Session (sonst per ask.sh-Liste) waehlen, jedes noch
                        offene Fenster zurueck auf seinen alten Workspace. Aus der
                        Session fallen nur zurueckgeholte und geschlossene Fenster;
                        schlaegt ein Verschieben fehl, bleibt das Fenster drin. Leer
                        = Session weg. NAME = #park / #unpark der Befehlsleiste.
Gespeichert in $XDG_RUNTIME_DIR/parked.json ({name: {con_id: workspace}}), Zugriff
unter flock auf parked.json.lock: con_ids gelten nur bis zum Neustart von sway,
danach waere die Datei wertlos. Workspaces heissen "1".."12" (ohne Monitor-Kuerzel),
PARK = "4"; zurueck geht es per Workspace-Name.
Aufruf: park.py save|restore [NAME] | selftest
"""
import fcntl
import json
import os
import subprocess
import sys

PARK = "4"  # Workspace "frei" (Startbildschirm links)
DB = os.path.join(os.environ.get("XDG_RUNTIME_DIR", "/tmp"), "parked.json")
ASK = os.path.expanduser("~/.config/sway/scripts/ask.sh")


def windows(tree, skip=("__i3_scratch", PARK)):
    """-> {con_id: workspace} fuer jedes Fenster ausserhalb der Workspaces skip."""
    out = {}

    def walk(node, ws):
        if node.get("type") == "workspace":
            ws = node["name"]
        kids = node.get("nodes", []) + node.get("floating_nodes", [])
        if not kids and node.get("type") in ("con", "floating_con") and ws:
            if ws not in skip:
                out[str(node["id"])] = ws
        for k in kids:
            walk(k, ws)

    walk(tree, None)
    return out


def load():
    try:
        with open(DB) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def locked():
    """with locked(): load -> aendern -> store, ohne dass ein zweiter Aufruf dazwischenfunkt."""
    f = open(DB + ".lock", "w")
    fcntl.flock(f, fcntl.LOCK_EX)
    return f


def tree():
    return json.loads(subprocess.check_output(["swaymsg", "-t", "get_tree"]))


def store(db):
    tmp = DB + ".tmp"
    with open(tmp, "w") as f:
        json.dump(db, f)
    os.replace(tmp, DB)


def ask(title, options=None):
    """-> Eingabe aus ask.sh, None bei Esc/leer."""
    args = [ASK, title] + (["-"] if options is not None else [])
    r = subprocess.run(args, input="\n".join(options or []), capture_output=True, text=True)
    return r.stdout.strip() or None


def sway(cmds):
    """-> [bool] je Befehl (swaymsg -r); fehlende Antwort = fehlgeschlagen."""
    if not cmds:
        return []
    out = subprocess.run(["swaymsg", "-r", "; ".join(cmds)], capture_output=True, text=True).stdout
    try:
        res = json.loads(out)
    except ValueError:
        res = []
    return [i < len(res) and bool(res[i].get("success")) for i in range(len(cmds))]


def notify(msg):
    subprocess.run(["notify-send", "SESSION", msg])


def save(name=None):
    wins = windows(tree())
    if not wins:
        return notify("keine Fenster zum Parken")
    name = name or ask("SESSION PARKEN")
    if not name:
        return
    with locked():
        db = load()
        db.setdefault(name, {}).update(wins)  # gleicher Name = Session erweitern
        store(db)
    sway([f'[con_id={c}] move container to workspace "{PARK}"' for c in wins]
         + [f"workspace {PARK}"])
    notify(f"{name}: {len(wins)} Fenster auf 4")


def restore(name=None):
    db = load()
    if not db:
        return notify("keine geparkte Session")
    name = name or ask("SESSION ZURUECK", list(db))
    with locked():
        db = load()  # neu lesen: zwischen ask und Lock kann sich etwas geaendert haben
        if name not in db:
            return notify(f"keine Session {name}") if name else None
        # geschlossene Fenster weglassen, sonst bricht swaymsg die Kette ab
        alive = windows(tree(), ())
        wins = {c: ws for c, ws in db[name].items() if c in alive}
        ok = sway([f'[con_id={c}] move container to workspace "{ws}"' for c, ws in wins.items()])
        left = {c: ws for (c, ws), good in zip(wins.items(), ok) if not good}
        if left:
            db[name] = left
        else:
            del db[name]
        store(db)
    notify(f"{name}: {len(wins) - len(left)} Fenster zurueck"
           + (f", {len(left)} fehlgeschlagen (bleiben geparkt)" if left else ""))


def selftest():
    win = lambda i: {"id": i, "type": "con", "nodes": []}
    ws = lambda n, *k: {"type": "workspace", "name": n, "nodes": list(k)}
    tree = {"type": "root", "nodes": [{"type": "output", "nodes": [
        ws("__i3_scratch", win(1)), ws(PARK, win(2)),
        ws("1", win(3), {"id": 9, "type": "con", "nodes": [win(4)]}),
        {**ws("3"), "floating_nodes": [{"id": 5, "type": "floating_con", "nodes": []}]}]}]}
    assert windows(tree) == {"3": "1", "4": "1", "5": "3"}, windows(tree)
    assert set(windows(tree, ())) == {"1", "2", "3", "4", "5"}
    # restore: nur erfolgreich verschobene + geschlossene Fenster fallen aus der Session
    import tempfile
    g = globals()
    g["DB"] = os.path.join(tempfile.mkdtemp(), "parked.json")
    g["tree"] = lambda: {"type": "root", "nodes": [ws(PARK, win(2), win(3))]}
    g["sway"] = lambda cmds: [False, True][:len(cmds)]
    g["notify"] = lambda msg: None
    store({"s": {"2": "1", "3": "2", "7": "3"}})  # 7 ist zu
    restore("s")
    assert load() == {"s": {"2": "1"}}, load()
    g["sway"] = lambda cmds: [True] * len(cmds)
    restore("s")
    assert load() == {}
    print("ok")


if __name__ == "__main__":
    if sys.argv[1] == "selftest":
        selftest()
    else:
        {"save": save, "restore": restore}[sys.argv[1]](" ".join(sys.argv[2:]) or None)
