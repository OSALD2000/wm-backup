#!/usr/bin/python3
"""Daten fuer die Befehlsleiste (Quickshell, quickshell/CommandBar.qml) und
das Vorschau-Raster: Fenster des sichtbaren Workspaces je Monitor (Tabs der
Leiste, Baum-Reihenfolge) und alle Workspaces samt Fenstern ("grid").
Super+q / Super+Ctrl+q laufen mit next/prev genau durch die Tabs im Kreis und
verlassen den Monitor nie (sways `focus next` springt am Ende raus).

Aufruf: sidebar.py watch       eww (HUD) und Quickshell neu starten, dann bei
                               jeder Aenderung STATE schreiben, Quickshell liest
                               die Datei. Laeuft per exec_always, ein neuer
                               Start beendet den alten (PIDFILE).
        sidebar.py next|prev   naechstes/vorheriges Fenster der Tabs fokussieren
        sidebar.py nudge ID|focused up|down  Fenster in den Tabs verschieben
                               (Mausrad, Super+Shift+h/l)
        sidebar.py selftest
"""
import configparser
import glob
import json
import os
import select
import re
import subprocess
import sys
import time

APP_DIRS = [os.path.expanduser("~/.local/share/applications"),
            "/usr/share/applications",
            "/var/lib/snapd/desktop/applications",
            "/var/lib/flatpak/exports/share/applications"]
FALLBACK = "application-x-executable"  # Icon fuer Apps ohne .desktop-Eintrag
# Icons selbst als Datei suchen und in eww fest auf 16px skalieren: per
# Icon-Name nimmt GTK die Groesse, die das Theme gerade hat -> ungleich gross.
# Reihenfolge = Vorrang; die Themes nur fuer den FALLBACK.
ICON_DIRS = [os.path.expanduser("~/.local/share/icons"), "/usr/share/icons/hicolor",
             "/usr/share/pixmaps", "/var/lib/snapd/desktop/icons",
             "/var/lib/flatpak/exports/share/icons", "/usr/share/icons/Yaru",
             "/usr/share/icons/Adwaita", "/usr/share/icons/HighContrast"]
RUN = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
PIDFILE = os.path.join(RUN, "eww-sidebar.pid")
STATE = os.path.join(RUN, "sidebar.json")  # {"wins": {output: [...]}, "grid": [...], "places": {output: Name}, "focus": output} fuer Quickshell
QS = os.path.expanduser("~/.local/bin/quickshell")
# Vorschaubilder fuer das Vorschau-Raster (Super+Tab, quickshell/Overview.qml).
# Sway kann nur Monitore abfotografieren, und Fenster hinter Tabs/auf
# unsichtbaren Workspaces malt es gar nicht -> der Watcher fotografiert jedes
# Fenster, solange es sichtbar ist; das Raster zeigt den letzten Stand. In XDG_RUNTIME_DIR (tmpfs, nur fuer Osa lesbar), weg nach
# dem Abmelden. ponytail: alte Bilder geschlossener Fenster bleiben bis dahin.
SHOTS = os.path.join(RUN, "win-shots")
SHOT_EVERY = 3  # Sekunden, hoechstens so oft je Fenster
# Quickshell-Overlays legen overlay-<name>.open an, solange sie zu sehen sind:
# snap() pausiert dann (sonst faenden die Bilder das Overlay)
OVERLAYS = os.path.join(RUN, "overlay-*.open")
# Workspaces 1-12 (Namen "1" … "12"), Startbildschirm 1-4 links, 5-8 Mitte,
# 9-12 Laptop (sway/config). Codes wie quickshell/nav.js CODES.
AREAS = ["TERMINAL", "BROWSER", "TRADING", "FREI", "CODE", "CODE 2", "BROWSER 2",
         "TERMINAL 2", "CHAT", "TODOS", "TOOLS", "MEDIEN"]
CODES = ["a", "s", "d", "f", "j", "k", "l", "ö", "öa", "ös", "öd", "öf"]


def swaymsg(*args):
    return json.loads(subprocess.run(["swaymsg", "-r", *args], capture_output=True,
                                     text=True, check=True).stdout)


def desktop_apps():
    """-> {kleingeschriebener Schluessel: (Icon, Name)}. Schluessel sind Dateiname
    ohne .desktop und StartupWMClass, damit app_id und X11-class beide treffen."""
    apps = {}
    for d in reversed(APP_DIRS):  # ~/.local zuletzt -> gewinnt
        for f in glob.glob(os.path.join(d, "*.desktop")):
            p = configparser.ConfigParser(interpolation=None, strict=False)
            try:
                p.read(f, encoding="utf-8")
                e = p["Desktop Entry"]
            except (configparser.Error, KeyError, UnicodeDecodeError):
                continue
            val = (e.get("Icon") or FALLBACK, e.get("Name") or "")
            apps[os.path.basename(f)[:-8].lower()] = val
            if e.get("StartupWMClass"):
                apps[e["StartupWMClass"].lower()] = val
    return apps


def icon_index():
    """-> {Icon-Name: bester Pfad}. Je Name gewinnt das erste ICON_DIRS-Verzeichnis,
    darin SVG vor der groessten PNG (Pfade wie .../128x128/apps/x.png)."""
    best = {}
    for prio, d in enumerate(ICON_DIRS):
        for root, _, files in os.walk(d):
            m = re.search(r"/(\d+)x\d+", root)
            for f in files:
                stem, ext = os.path.splitext(f)
                if ext not in (".svg", ".png"):
                    continue
                score = (-prio, ext == ".svg", int(m.group(1)) if m else 0)
                if stem not in best or score > best[stem][0]:
                    best[stem] = (score, os.path.join(root, f))
    return {k: v[1] for k, v in best.items()}


def resolve(icon, index):
    """Icon-Name oder absoluter Pfad (Snaps) -> Pfad; unbekannt -> FALLBACK-Pfad."""
    if icon.startswith("/"):
        return icon
    return index.get(icon) or index.get(FALLBACK, "")


def win_entry(node, apps, index=None):
    """-> {id, name, title, focused, icon} fuer Tabs, Befehlsleiste und Vorschau."""
    app = node.get("app_id") or (node.get("window_properties") or {}).get("class") or "?"
    icon, name = apps.get(app.lower(), (FALLBACK, ""))
    return {"id": node["id"], "name": name or app, "title": node.get("name") or app,
            "focused": node.get("focused", False), "icon": resolve(icon, index or {})}


def visible_windows(tree, apps, index=None):
    """-> {output: [{id, name, title, focused, icon, active, group}]}: nur der
    sichtbare Workspace je Output (current_workspace), Floating-Fenster hinten
    dran. group = Kennung des obersten Containers mit Layout splith/splitv
    ueber dem Fenster (unterhalb des Workspaces), also des geteilten Tabs aus
    #split; sonst None."""
    out = {}

    def collect(node, acc, group=None):
        if node.get("pid") and node.get("type") in ("con", "floating_con"):
            acc.append(dict(win_entry(node, apps, index), group=group))
        elif group is None and node.get("layout") in ("splith", "splitv") and node.get("type") != "workspace":
            group = node.get("id")
        for child in node.get("nodes", []) + node.get("floating_nodes", []):
            collect(child, acc, group)

    for o in tree.get("nodes", []):
        if o.get("name") == "__i3":  # Scratchpad
            continue
        acc = out.setdefault(o["name"], [])
        for ws in o.get("nodes", []):
            if ws.get("name") == o.get("current_workspace"):
                collect(ws, acc)
                # zuletzt fokussiertes Fenster des Workspaces (Fokus-Stack hinab),
                # damit die Leiste auch ohne Tastaturfokus eins markiert
                node = ws
                while node.get("focus"):
                    fid = node["focus"][0]
                    node = next((c for c in node.get("nodes", []) + node.get("floating_nodes", [])
                                 if c["id"] == fid), {})
                for w in acc:
                    w["active"] = w["id"] == node.get("id")
    return out


def has_focus(n):
    return n.get("focused") or any(has_focus(c) for c in n.get("nodes", []) + n.get("floating_nodes", []))


def focused_output(tree):
    return next((o["name"] for o in tree.get("nodes", []) if has_focus(o)), None)


def focused_workspace(tree):
    return next((ws["name"] for o in tree.get("nodes", []) for ws in o.get("nodes", [])
                 if has_focus(ws)), None)



def step(wins, delta):
    """-> id des Fensters delta Schritte weiter, im Kreis; None bei leerer Liste."""
    if not wins:
        return None
    i = next((k for k, w in enumerate(wins) if w["focused"]), -1)
    return wins[(i + delta) % len(wins)]["id"]


def same_group(wins):
    """-> nur die Fenster im geteilten Tab (#split) des fokussierten Fensters;
    ohne geteilten Tab alle, Alt+Tab wirkt dann wie Super+q."""
    group = next((w["group"] for w in wins if w["focused"]), None)
    return wins if group is None else [w for w in wins if w["group"] == group]


def cycle(delta, split=False):
    tree = swaymsg("-t", "get_tree")
    wins = visible_windows(tree, {}).get(focused_output(tree), [])
    wid = step(same_group(wins) if split else wins, delta)
    if wid is not None:
        subprocess.run(["swaymsg", f"[con_id={wid}] focus"], capture_output=True)


def nudge(wid, way):
    """Fenster wid ("focused" = aktives) in der Liste eine Stelle hoch (up) /
    runter (down); am Ende bleibt es stehen, nie auf einen anderen Monitor."""
    tree = swaymsg("-t", "get_tree")
    if wid == "focused":
        wid = next((w["id"] for ws in visible_windows(tree, {}).values() for w in ws if w["focused"]), 0)
    wid = int(wid)
    ids = next((ids for ws in visible_windows(tree, {}).values()
                if wid in (ids := [w["id"] for w in ws])), [])
    i = ids.index(wid) if ids else 0
    j = i + (-1 if way == "up" else 1)
    if 0 <= j < len(ids):
        subprocess.run(["swaymsg", f"[con_id={wid}] swap container with con_id {ids[j]}"], capture_output=True)


def eww(*args):
    # DEVNULL statt capture_output: startet eww dabei den Daemon, erbt der die
    # Pipe, und capture wartet ewig
    subprocess.run(["eww", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def windows(node):
    """-> alle Fenster unter node (mit Floating), in Baum-Reihenfolge."""
    if node.get("pid") and node.get("type") in ("con", "floating_con"):
        yield node
    for child in node.get("nodes", []) + node.get("floating_nodes", []):
        yield from windows(child)


def snap(tree, taken):
    """Sichtbare Fenster fotografieren, je Fenster hoechstens alle SHOT_EVERY s.
    Im Hintergrund (&), damit der Watcher nicht wartet; sleep, damit das Fenster
    nach dem Wechsel fertig gemalt ist. Nach dem sleep nur Fenster, die immer noch
    sichtbar sind (sonst landet bei schnellem Tabwechsel das neue unter der alten
    Kennung). Gesperrt oder bei offenem Overlay nie: grim saehe Lockscreen bzw. Overlay."""
    now, cmds = time.time(), []
    for w in windows(tree):
        if w.get("visible") and now - taken.get(w["id"], 0) > SHOT_EVERY:
            taken[w["id"]] = now
            r, f = w["rect"], os.path.join(SHOTS, f'{w["id"]}.png')
            cmds.append(f'echo "$vis" | grep -qx {w["id"]} && grim -s 0.3 -l 1 '
                        f'-g "{r["x"]},{r["y"]} {r["width"]}x{r["height"]}" {f}.tmp && mv {f}.tmp {f}')
    if cmds:
        os.makedirs(SHOTS, mode=0o700, exist_ok=True)
        subprocess.run(["sh", "-c", f"(sleep 0.3; pgrep -x 'hyprlock|swaylock' >/dev/null && exit; "
                        f"ls {OVERLAYS} >/dev/null 2>&1 && exit; "
                        "vis=$(swaymsg -t get_tree | jq '..|objects|select(.visible? == true and .pid?).id'); "
                        + "; ".join(cmds) + ") >/dev/null 2>&1 &"])


def places(tree):
    """-> {output: "links"|"Mitte"|"Laptop"} der aktiven Bildschirme: eDP = Laptop,
    externe nach x, der erste links, der letzte Mitte (einer allein = links)."""
    outs = sorted((o for o in tree.get("nodes", []) if o.get("active")), key=lambda o: o["rect"]["x"])
    ext = [o["name"] for o in outs if not o["name"].startswith("eDP")]
    out = {o["name"]: "Laptop" for o in outs if o["name"].startswith("eDP")}
    for i, name in enumerate(ext):
        out[name] = "links" if i == 0 else "Mitte"
    return out


def workspace_entries(tree, apps={}, index=None):
    """Workspaces 1-12 mit Fenstern, auch die, die es gerade nicht gibt (output
    ""). Der Watcher schreibt das als "grid" nach STATE, Befehlsleiste und
    Vorschau-Raster in Quickshell lesen es live. Andere Namen (99:umbau) fehlen."""
    where = places(tree)
    found = {ws.get("name"): (o, ws) for o in tree.get("nodes", []) if o.get("active")
             for ws in o.get("nodes", [])}
    entries = []
    for number, (code, area) in enumerate(zip(CODES, AREAS), 1):
        o, ws = found.get(str(number), ({}, {}))
        entries.append({"number": number, "code": code, "name": str(number), "area": area,
                        "output": o.get("name", ""), "place": where.get(o.get("name"), ""),
                        "visible": bool(ws) and ws.get("name") == o.get("current_workspace"),
                        "focused": bool(has_focus(ws)),
                        "wins": [win_entry(w, apps, index) for w in windows(ws)]})
    return entries


def kill_previous():
    """exec_always startet bei jedem Reload einen neuen Watcher -> alten beenden.
    Per PID-Datei statt pkill -f: das traefe auch die sh -c-Zeile von sway."""
    try:
        with open(PIDFILE) as f:
            os.kill(int(f.read()), 15)
    except (OSError, ValueError):
        pass
    with open(PIDFILE, "w") as f:
        f.write(str(os.getpid()))


def watch():
    kill_previous()
    # Alle eww-Prozesse weg, nicht nur `eww kill`: ein Daemon, der seinen Socket
    # verloren hat (zwei gleichzeitige Starts), zeigt seine Fenster weiter an
    # und ist per eww nicht mehr erreichbar -> doppelte HUD-Fenster.
    subprocess.run(["pkill", "-x", "eww"])
    subprocess.run(["pkill", "-x", "quickshell"])
    for flag in glob.glob(OVERLAYS):  # sonst pausiert snap() fuer immer
        os.remove(flag)
    time.sleep(0.3)
    eww("open-many", "hud-left", "hud-right")
    subprocess.Popen([QS], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    apps, index = desktop_apps(), icon_index()  # ponytail: nur beim Start; neue Apps nach Super+Shift+C
    events = subprocess.Popen(["swaymsg", "-m", "-t", "subscribe", '["window","workspace","output","tick"]'],
                              stdout=subprocess.PIPE)
    fd = events.stdout.fileno()
    last, taken, focus, ws = None, {}, None, None
    while True:
        tree = swaymsg("-t", "get_tree")
        snap(tree, taken)
        # haelt ein Overlay die Tastatur, hat der Baum keinen Fokus mehr, get_workspaces
        # aber schon (focused = Workspace des Sitzes) -> daher Bildschirm + Workspace
        top = next((w for w in swaymsg("-t", "get_workspaces") if w["focused"]), {})
        cur = json.dumps({"wins": visible_windows(tree, apps, index),
                          "grid": workspace_entries(tree, apps, index), "places": places(tree),
                          # Quickshells I3.focusedMonitor bleibt nach "move workspace to output" stehen
                          "focus": (focus := top.get("output") or focused_output(tree) or focus),
                          # fokussierter Workspace: Overlays schliessen, wenn er wechselt (Super+N)
                          "ws": (ws := top.get("name") or focused_workspace(tree) or ws)})
        if cur != last:
            with open(STATE + ".tmp", "w") as f:
                f.write(cur)
            os.replace(STATE + ".tmp", STATE)  # atomar: Quickshell liest nie halbe Dateien
            last = cur
        # Warten auf ein Ereignis, hoechstens SHOT_EVERY s (dann neue Bilder auch
        # ohne Ereignis, z. B. ein laufender Chart). Ereignisse kommen in Schueben
        # (ein Wechsel = mehrere Meldungen): alles abholen, was binnen 50 ms folgt,
        # und nur einmal get_tree.
        if select.select([fd], [], [], SHOT_EVERY)[0]:
            if not os.read(fd, 65536):
                return
            while select.select([fd], [], [], 0.05)[0]:
                if not os.read(fd, 65536):
                    return


def selftest():
    def con(i, app, focused=False, typ="con", **kw):
        return {"type": typ, "pid": i, "id": i, "app_id": app, "name": f"t{i}", "focused": focused, **kw}
    tree = {"type": "root", "nodes": [
        {"type": "output", "name": "__i3", "nodes": [{"type": "workspace", "nodes": [con(9, "x")]}]},
        {"type": "output", "name": "DP-7", "current_workspace": "23:i3", "nodes": [
            {"type": "workspace", "name": "21:i1", "num": 21, "nodes": [con(5, "hidden")]},
            {"type": "workspace", "name": "23:i3", "num": 23, "nodes": [
                {"type": "con", "nodes": [con(1, "code"), con(2, None, True,
                                           window_properties={"class": "jetbrains-idea"})]}],
             "floating_nodes": [con(3, "snap", typ="floating_con")]}]},
        {"type": "output", "name": "eDP-1", "current_workspace": "31:o1", "nodes": [
            {"type": "workspace", "name": "31:o1", "nodes": []}]}]}
    apps = {"code": ("vscode", "Visual Studio Code"), "jetbrains-idea": ("idea", "IntelliJ"),
            "snap": ("/snap/x.png", "")}
    index = {"vscode": "/i/vscode.svg", "idea": "/i/idea.png", FALLBACK: "/i/fb.svg"}
    w = visible_windows(tree, apps, index)
    assert list(w) == ["DP-7", "eDP-1"] and w["eDP-1"] == [], w
    a, b, c = w["DP-7"]
    assert [x["id"] for x in w["DP-7"]] == [1, 2, 3]  # 5 liegt auf unsichtbarem WS
    assert (a["icon"], a["name"]) == ("/i/vscode.svg", "Visual Studio Code")
    assert (b["name"], b["focused"]) == ("IntelliJ", True)
    assert (c["icon"], c["name"]) == ("/snap/x.png", "snap")
    assert visible_windows(tree, {}, index)["DP-7"][0]["icon"] == "/i/fb.svg"
    assert [x["group"] for x in w["DP-7"]] == [None, None, None]  # Container ohne split-Layout
    tree["nodes"][1]["nodes"][1]["nodes"][0].update(id=40, layout="splith")  # nach #split
    assert [x["group"] for x in visible_windows(tree, {})["DP-7"]] == [40, 40, None]
    g = visible_windows(tree, {})["DP-7"]
    assert step(same_group(g), 1) == 1  # 2 fokussiert, im Split nur 1 und 2
    assert same_group(w["DP-7"]) == w["DP-7"]  # ohne Split alle
    assert resolve("gibtsnicht", {}) == ""
    assert focused_output(tree) == "DP-7"
    assert step(w["DP-7"], 1) == 3 and step(w["DP-7"], -1) == 1
    assert step(w["DP-7"][:2], 1) == 1  # im Kreis
    assert step([], 1) is None
    out = lambda name, x, cur, *ws: {"type": "output", "name": name, "active": True,
                                     "rect": {"x": x}, "current_workspace": cur, "nodes": list(ws)}
    three = {"nodes": [{"type": "output", "name": "__i3", "nodes": []},
                       out("HDMI-A-1", 0, "1", {"name": "1", "nodes": [con(1, "a")]}),
                       out("DP-7", 1920, "9", {"name": "5", "nodes": []},
                           {"name": "9", "nodes": [con(2, "code", True)]}),
                       out("eDP-1", 3840, "99:umbau", {"name": "99:umbau", "nodes": []})]}
    assert places(three) == {"HDMI-A-1": "links", "DP-7": "Mitte", "eDP-1": "Laptop"}
    assert (focused_output(three), focused_workspace(three)) == ("DP-7", "9")
    assert focused_workspace({"nodes": []}) is None  # Overlay haelt die Tastatur: nichts fokussiert
    assert places({"nodes": [out("DP-7", 0, ""), out("eDP-1", 1920, "")]}) == {"DP-7": "links", "eDP-1": "Laptop"}
    grid = workspace_entries(three, apps, index)
    assert [e["number"] for e in grid] == list(range(1, 13))
    assert [e["code"] for e in grid] == "a s d f j k l ö öa ös öd öf".split()
    g1, g5, g9, g12 = grid[0], grid[4], grid[8], grid[11]
    assert (g1["output"], g1["place"], g1["visible"], g1["area"]) == ("HDMI-A-1", "links", True, "TERMINAL")
    assert (g5["output"], g5["visible"], g5["wins"]) == ("DP-7", False, [])
    # 9 liegt verschoben in der Mitte (nicht auf dem Startbildschirm), fokussiert
    assert (g9["place"], g9["visible"], g9["focused"], g9["wins"][0]["name"]) == \
        ("Mitte", True, True, "Visual Studio Code")
    assert (g12["output"], g12["place"], g12["visible"], g12["wins"]) == ("", "", False, [])
    assert len(workspace_entries({"nodes": []})) == 12
    # nudge "focused": aktives Fenster tauschen, am Rand stehen bleiben
    from unittest.mock import patch
    tabs = {"nodes": [out("eDP-1", 0, "1", {"name": "1", "nodes": [con(1, "a"), con(2, "b", True)]})]}
    with patch(__name__ + ".swaymsg", return_value=tabs), patch("subprocess.run") as run:
        nudge("focused", "up")
        nudge("focused", "down")
        assert [c.args[0][1] for c in run.call_args_list] == ["[con_id=2] swap container with con_id 1"]
    print("ok")


if __name__ == "__main__":
    {"watch": watch, "next": lambda: cycle(1), "prev": lambda: cycle(-1),
     "split-next": lambda: cycle(1, True), "split-prev": lambda: cycle(-1, True),
     "nudge": lambda: nudge(sys.argv[2], sys.argv[3]),
     "selftest": selftest}[sys.argv[1]]()
