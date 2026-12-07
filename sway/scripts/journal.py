#!/usr/bin/python3
"""Trading-Journal (#journal in der Befehlsleiste): Screenshot vom fokussierten Monitor, dann
das eww-Panel "journal" auf diesem Monitor (ein Formular statt Abfragen).

Panel: "+ <letztes Setup>" (nur Timeframe, solange offen auch Entry-Zeit/Ergebnis/R) oder "Neu" mit
live/backtest, Datum TT.MM.JJJJ, Entry-Zeit NY HH:MM (optional, Session wird berechnet),
Symbol, Long/Short/No Trade und D-Bias Bullish/Bearish/Neutral (beide Pflicht, nicht vorbelegt), Model (Ordner in
Trading/TradingModels/), Timeframe, Ergebnis, R (optional). Vorbelegt: live, heute, jetzt, zuletzt benutztes Symbol/Model/TF.
Speichern -> Notiz per ask.sh (rofi, Esc = ohne Notiz) -> Datei. Freitext geht
nie durch eww (ungeschuetzte Shell-Zeile), das Panel schickt nur Indizes und
per Regex gepruefte Felder.

Eine Datei je Setup:
  Trading/journaling/{live-trades,backtesting}/JJJJ/MM/TT/<datum> <HHMM> <Symbol> <Long|Short|No Trade> <Model>.md
Bilder daneben (<erfasst>_HHMMSS.png), je Screenshot ein Abschnitt
"## <TF> · erfasst TT.MM.JJJJ HH:MM". Frontmatter mit Properties und Tags
(journal/<typ>, session/…, direction/…, bias/…, model/…, instrument/…, result/…).
Letztes Setup + letzte Wahl in ~/.local/state/journal-last.json, offener
Screenshot in $XDG_RUNTIME_DIR/journal-pending.json.
Aufruf: journal.py            Screenshot + Panel (nochmal = abbrechen)
        journal.py save MODUS TYP DATUM ZEIT SYM RICHTUNG BIAS MODEL TF ERGEBNIS [R]
        journal.py cancel | selftest
"""
import fcntl
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime

from market import NY, SESSIONS

VAULT = os.path.expanduser("~/Private/obsidian-vault")
ROOT = os.path.join(VAULT, "Trading", "journaling")
MODELS = os.path.join(VAULT, "Trading", "TradingModels")
FOLDER = {"live": "live-trades", "backtest": "backtesting"}
SYMBOLS = ["NQ1!", "ES1!"]
TFS = ["1m", "3m", "5m", "15m", "1h", "4h", "D"]
RESULTS = {"win": "Win", "loss": "Loss", "be": "BE", "offen": "offen", "notrade": "No Trade"}  # Wert -> Anzeige
NO_MODEL = "kein Model"
DIRS = {"long": "Long", "short": "Short", "notrade": "No Trade"}  # Wert -> Anzeige/Dateiname
BIASES = {"bullish": "Bullish", "bearish": "Bearish", "neutral": "Neutral"}  # Daily Bias
STATE = os.path.expanduser("~/.local/state/journal-last.json")
ASK = os.path.expanduser("~/.config/sway/scripts/ask.sh")
ORDER = ["date", "time_ny", "session", "type", "instrument", "direction", "d_bias", "model", "timeframes",
         "result", "r", "captured", "cssclasses", "tags"]


class Abort(Exception):
    pass


def ask(title):
    """Eingabezeile (rofi); Esc -> Abort."""
    p = subprocess.run([ASK, title], capture_output=True, text=True)
    if p.returncode != 0:
        raise Abort
    return p.stdout.strip()


def parse_date(s):
    try:
        return datetime.strptime(s.strip(), "%d.%m.%Y").date()
    except ValueError:
        return None


def parse_time(s):
    m = re.fullmatch(r"(\d{1,2}):?(\d{2})", s.strip())
    if m and int(m[1]) < 24 and int(m[2]) < 60:
        return f"{int(m[1]):02d}:{m[2]}"
    return None


def parse_r(s):
    """Optionales R: '' -> '', '2' / '-1' / '0,5' -> Zahl als Text, sonst None."""
    s = s.strip().replace(",", ".")
    if not s:
        return ""
    try:
        return f"{float(s):g}"
    except ValueError:
        return None


def session(hhmm):
    h, m = map(int, hhmm.split(":"))
    t = h * 60 + m
    return next((n for n, a, b in SESSIONS if a <= t < b), "ausserhalb")


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


def first(last, items):
    """Zuletzt benutzten Eintrag nach oben."""
    return [last] + [i for i in items if i != last] if last else items


def models():
    try:
        return sorted(d for d in os.listdir(MODELS) if os.path.isdir(os.path.join(MODELS, d)))
    except OSError:
        return []


# --- Frontmatter: einfache key: value-Zeilen, Listen inline [a, b] oder als "  - x"
#     (so schreibt Obsidian sie nach einer Aenderung in den Properties)

def split(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if not m:
        return {}, text
    fm, key = {}, None
    for line in m[1].splitlines():
        if line.startswith("  - ") and key:
            fm[key].append(line[4:].strip().strip('"'))
        elif ":" in line:
            key, v = line.split(":", 1)
            v = v.strip()
            if v.startswith("[") and v.endswith("]"):
                fm[key] = [x.strip().strip('"') for x in v[1:-1].split(",") if x.strip()]
            elif v == "":
                fm[key] = []
            else:
                fm[key] = v.strip('"')
    return fm, text[m.end():]


def join(fm, body):
    out = ["---"]
    for k in ORDER + [k for k in fm if k not in ORDER]:
        if k not in fm or fm[k] == "":
            continue
        v = fm[k]
        if isinstance(v, list):
            out.append(f"{k}:")
            out += [f"  - {x}" for x in v]
        else:
            out.append(f'{k}: "{v}"' if re.search(r"[:#!\[\]]", v) else f"{k}: {v}")
    return "\n".join(out) + "\n---\n" + body


def set_result(fm, result, r):
    fm["result"] = result.lower()
    fm["r"] = r
    fm["tags"] = [t for t in fm.get("tags", []) if not t.startswith("result/")] + [f"result/{slug(result)}"]
    # Klassen fuer das Obsidian-Snippet lesbar.css (farbige Kante + WIN/LOSS am Titel)
    cls = fm.get("cssclasses") or []
    cls = cls if isinstance(cls, list) else [cls]
    fm["cssclasses"] = ([c for c in cls if c != "journal" and not c.startswith("result-")]
                        + ["journal", f"result-{slug(result)}"])


def set_time(path, fm, hhmm):
    """Entry-Zeit nachtragen/aendern: time_ny, Session + Tag, HHMM im Dateinamen.
    Gibt den (evtl. neuen) Pfad zurueck; umbenannt wird erst beim Speichern."""
    old = fm.get("time_ny", "")
    if not hhmm or hhmm == old:
        return path
    ses = session(hhmm)
    fm.update(time_ny=hhmm, session=ses)
    fm["tags"] = [t for t in fm.get("tags", []) if not t.startswith("session/")] + [f"session/{slug(ses)}"]
    base, date = os.path.basename(path)[:-3], fm.get("date", "")
    if not date or not base.startswith(date + " "):
        return path
    rest = base[len(date) + 1:]
    rest = rest[5:] if old and rest.startswith(old.replace(":", "") + " ") else rest
    new = os.path.join(os.path.dirname(path), f"{date} {hhmm.replace(':', '')} {rest}.md")
    return path if os.path.exists(new) else new


def section(tf, now, note, img):
    return f"\n## {tf} · erfasst {now:%d.%m.%Y %H:%M}\n\n" + (f"{note}\n\n" if note else "") + f"![[{img}]]\n"


RUN = os.environ.get("XDG_RUNTIME_DIR", "/tmp")
PENDING = os.path.join(RUN, "journal-pending.json")
LOCK = os.path.join(RUN, "journal-save.lock")


def eww(*args):
    # stdout=DEVNULL: sonst erbt ein frisch gestarteter Daemon die Pipe und es haengt
    subprocess.run(["eww", *args], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def load(path):
    try:
        with open(path) as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


WHITE = 200        # Grauwert ab dem ein Pixel als heller Chart-Hintergrund zaehlt (auch Zonen)
WHITE_SHARE = 0.5  # Anteil weisser Pixel, ab dem eine Zeile/Spalte zum Chart gehoert
GAP = 12           # so viele Zeilen/Spalten darf eine Linie quer durch den Chart unterbrechen


def white_share(path, rotate):
    """Anteil weisser Pixel je Zeile (rotate=True: je Spalte), per ImageMagick als PGM."""
    out = subprocess.run(["magick", path] + (["-rotate", "90"] if rotate else [])
                         + ["-colorspace", "Gray", "-depth", "8", "pgm:-"],
                         capture_output=True, check=True).stdout
    m = re.match(rb"P5\s+(\d+)\s+(\d+)\s+\d+\s", out)
    w, h, data = int(m[1]), int(m[2]), out[m.end():]
    table = bytes(1 if i > WHITE else 0 for i in range(256))
    return [data[y * w:(y + 1) * w].translate(table).count(1) / w for y in range(h)]


def longest_run(shares):
    """Laengster Bereich mit Anteil >= WHITE_SHARE, Luecken bis GAP ueberbrueckt -> (von, bis) oder None."""
    best, start, last = None, None, None
    for i, v in enumerate(shares + [0] * (GAP + 1)):
        if v >= WHITE_SHARE:
            start = i if start is None or i - last > GAP else start
            last = i
            if best is None or last - start > best[1] - best[0]:
                best = (start, last)
    return best


def crop_chart(path):
    """Schneidet den Screenshot auf die weisse Chart-Flaeche (TradingView / FX Replay,
    helles Theme) samt Achsen zu. Ohne klare Flaeche (< 25 % des Bildes) bleibt er ganz."""
    try:
        rows, cols = longest_run(white_share(path, False)), longest_run(white_share(path, True))
    except (OSError, subprocess.CalledProcessError, TypeError):
        return False
    if not rows or not cols:
        return False
    h, w = rows[1] - rows[0] + 1, cols[1] - cols[0] + 1
    size = subprocess.run(["magick", "identify", "-format", "%w %h", path],
                          capture_output=True, text=True).stdout.split()
    if h * w < 0.25 * int(size[0]) * int(size[1]):
        return False
    subprocess.run(["magick", path, "-crop", f"{w}x{h}+{cols[0]}+{rows[0]}", "+repage", path], check=True)
    return True


def prefill(t):
    """Vorbelegung Datum + Entry-Zeit aus EINEM NY-Zeitpunkt (sonst um 00:30 Berlin
    Datum von morgen mit NY-Zeit von gestern)."""
    t = t.astimezone(NY)
    return f"{t:%d.%m.%Y}", f"{t:%H:%M}"


def cancel():
    eww("close", "journal")
    p = load(PENDING)
    for f in (p.get("tmp"), PENDING):
        if f and os.path.exists(f):
            os.remove(f)


def start():
    if os.path.exists(PENDING):  # Panel offen -> zweiter Druck bricht ab
        return cancel()
    now = datetime.now()
    out = subprocess.run(["swaymsg", "-t", "get_outputs"], capture_output=True, text=True).stdout
    mon = next(o["name"] for o in json.loads(out) if o.get("focused"))
    img = f"{now:%Y-%m-%d_%H%M%S}.png"
    tmp = os.path.join(RUN, "journal-" + img)
    subprocess.run(["grim", "-o", mon, tmp], check=True)  # vor dem Panel, sonst ist es mit drauf
    crop_chart(tmp)
    st = load(STATE)
    last = st.get("path") if st.get("path") and os.path.exists(st["path"]) else ""
    last_open, last_time = False, ""
    if last:
        with open(last) as f:
            lfm = split(f.read())[0]
        last_open, last_time = lfm.get("result", "offen") == "offen", lfm.get("time_ny", "")
    date_ny, now_ny = prefill(now.astimezone())
    syms = first(st.get("symbol"), SYMBOLS)
    mods = first(st.get("model"), models() + [NO_MODEL])
    with open(PENDING, "w") as f:
        json.dump({"tmp": tmp, "img": img, "now": now.isoformat(), "symbols": syms, "models": mods}, f)
    opts = {"last": os.path.basename(last)[:-3] if last else "", "last_open": last_open,
            "last_time": last_time, "now_ny": now_ny,
            "symbols": [{"v": i, "l": x} for i, x in enumerate(syms)],
            "models": [{"v": i, "l": x} for i, x in enumerate(mods)],
            "tfs": [{"v": x, "l": x} for x in TFS],
            "results": [{"v": k, "l": x} for k, x in RESULTS.items()],
            "types": [{"v": "live", "l": "Live"}, {"v": "backtest", "l": "Backtest"}],
            "dirs": [{"v": k, "l": x} for k, x in DIRS.items()],
            "biases": [{"v": k, "l": x} for k, x in BIASES.items()]}
    eww("update", "jr_opts=" + json.dumps(opts), "jr_mode=" + ("add" if last else "new"),
        "jr_type=live", f"jr_date={date_ny}", "jr_time=" + (last_time if last else now_ny),
        "jr_sym=0", "jr_dir=", "jr_bias=", "jr_model=0", "jr_tf=" + st.get("tf", "5m"), "jr_res=offen", "jr_r=", "jr_err=")
    eww("open", "journal", "--screen", mon)


def build(mode, typ, date, hhmm, sym, direction, bias, model, tf, res, r, p, st):
    """Werte aus dem Panel -> (Pfad, Frontmatter, Body) oder Fehlertext."""
    if tf not in TFS:
        return "Timeframe waehlen"
    r = parse_r(r)
    if r is None:
        return "R ist keine Zahl"
    res = res.lower() if res.lower() in RESULTS else "offen"
    t = parse_time(hhmm) if hhmm.strip() else ""
    if t is None:
        return "Zeit HH:MM pruefen"
    if mode == "add":
        path = st.get("path")
        if not path or not os.path.exists(path):
            return "Letztes Setup nicht gefunden"
        with open(path) as f:
            fm, body = split(f.read())
        if fm.get("result", "offen") == "offen":
            path = set_time(path, fm, t)
            if res != "offen":
                set_result(fm, res, r)
        tfs = fm.get("timeframes") or []
        tfs = tfs if isinstance(tfs, list) else [tfs]
        fm["timeframes"] = tfs + ([] if tf in tfs else [tf])
        return path, fm, body
    d, hhmm = parse_date(date), t  # Zeit optional
    if not d:
        return "Datum TT.MM.JJJJ pruefen"
    typ = typ if typ in FOLDER else "live"
    if direction not in DIRS:
        return "Long, Short oder No Trade waehlen"
    dkey, direction = direction, DIRS[direction]
    if bias not in BIASES:
        return "D-Bias waehlen"
    try:
        sym, model = p["symbols"][int(sym)], p["models"][int(model)]
    except (ValueError, IndexError, KeyError):
        return "Symbol/Model waehlen"
    name = re.sub(r'[*"\\/<>:|?^\[\]#]', "", " ".join(x for x in (f"{d:%Y-%m-%d}", hhmm.replace(":", ""), sym, direction, model) if x))
    folder = os.path.join(ROOT, FOLDER[typ], f"{d:%Y}", f"{d:%m}", f"{d:%d}")
    path, n = os.path.join(folder, name + ".md"), 2
    while os.path.exists(path):
        path, n = os.path.join(folder, f"{name} {n}.md"), n + 1
    ses = session(hhmm) if hhmm else ""
    fm = {"date": f"{d:%Y-%m-%d}", "time_ny": hhmm, "session": ses, "type": typ,
          "instrument": sym, "direction": dkey, "d_bias": bias, "model": model, "timeframes": [tf],
          "captured": p["now"][:10], "cssclasses": [f"dir-{dkey}"],
          "tags": ["trading", "journal", f"journal/{typ}", f"direction/{dkey}", f"bias/{bias}",
                   f"model/{slug(model)}", f"instrument/{slug(sym)}"] + ([f"session/{slug(ses)}"] if ses else [])}
    set_result(fm, res, r)
    st.update(symbol=sym, model=model)
    return path, fm, f"\n# {d:%d.%m.%Y}{f' {hhmm} NY' if hhmm else ''} – {sym} {direction} {model}\n"


def mkdirs_slow(d):
    """Ordner Ebene fuer Ebene anlegen, mit Pause nach jeder neuen Ebene.
    Obsidians Datei-Ueberwachung (fs.watch, Linux) haengt sich sonst bei
    JJJJ/MM/TT + Dateien im selben Moment nicht an die tiefen Ordner: spaetere
    Bilder dort sieht Obsidian nie ("could not be found") bis zum Neuladen."""
    # ponytail: Pause statt Pruefen, ob Obsidian schon beobachtet; kostet <=1 s am ersten Eintrag eines Tages
    if os.path.isdir(d):
        return
    mkdirs_slow(os.path.dirname(d))
    os.mkdir(d)
    time.sleep(0.3)


def save(args):
    lock = open(LOCK, "w")  # bleibt bis zum Prozessende gehalten
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return  # Doppelklick: der erste Aufruf speichert schon
    p, st = load(PENDING), load(STATE)
    if not p or not os.path.exists(p["tmp"]):
        return cancel()
    args = (args + [""] * 11)[:11]
    tf = args[8]
    out = build(*args, p, st)
    if isinstance(out, str):
        return eww("update", "jr_err=" + out)
    path, fm, body = out
    eww("close", "journal")
    try:
        note = ask("NOTIZ (optional)")
    except Abort:
        note = ""
    now = datetime.fromisoformat(p["now"])
    mkdirs_slow(os.path.dirname(path))
    img, n = p["img"], 2
    while os.path.exists(os.path.join(os.path.dirname(path), img)):  # zwei Bilder in einer Sekunde
        img, n = p["img"][:-4] + f"_{n}.png", n + 1
    # $XDG_RUNTIME_DIR ist tmpfs, os.replace geht nicht direkt (EXDEV). Erst unter
    # verstecktem Namen kopieren, dann umbenennen: sonst sieht eine offene Notiz in
    # Obsidian die halb geschriebene PNG und zeigt das Bild als "nicht gefunden".
    hidden = os.path.join(os.path.dirname(path), f".{img}.tmp")
    shutil.copyfile(p["tmp"], hidden)
    os.replace(hidden, os.path.join(os.path.dirname(path), img))
    with open(path + ".tmp", "w") as f:
        f.write(join(fm, body.rstrip("\n") + "\n" + section(tf, now, note, img)))
    os.replace(path + ".tmp", path)
    os.remove(p["tmp"])  # erst jetzt: Notiz steht, Screenshot ist im Vault
    os.remove(PENDING)
    if st.get("path") and st["path"] != path and args[0] == "add":  # Entry-Zeit hat den Namen geaendert
        os.remove(st["path"])
    st.update(path=path, tf=tf)
    os.makedirs(os.path.dirname(STATE), exist_ok=True)
    with open(STATE + ".tmp", "w") as f:
        json.dump(st, f)
    os.replace(STATE + ".tmp", STATE)
    subprocess.run(["notify-send", "JOURNAL", f"{os.path.basename(path)[:-3]} · {fm['session']} · {tf} gespeichert"])


def selftest():
    assert parse_date("07.01.2025").isoformat() == "2025-01-07"
    assert parse_date("31.02.2025") is None and parse_date("7.1.25") is None
    assert parse_time("9:56") == "09:56" and parse_time("0956") == "09:56"
    assert parse_time("24:00") is None and parse_time("x") is None
    assert parse_r("") == "" and parse_r("0,5") == "0.5" and parse_r("-1") == "-1"
    assert parse_r("abc") is None
    assert session("09:56") == "NY AM" and session("21:00") == "ASIA"
    assert session("12:00") == "ausserhalb" and session("13:30") == "NY PM"
    assert slug("NQ1!") == "nq1" and slug("NY AM") == "ny-am" and slug(NO_MODEL) == "kein-model"
    assert first("ES1!", SYMBOLS) == ["ES1!", "NQ1!"] and first(None, SYMBOLS) == SYMBOLS
    fm = {"date": "2025-01-07", "time_ny": "09:56", "instrument": "NQ1!", "timeframes": ["5m"],
          "tags": ["trading", "result/offen"]}
    set_result(fm, "Win", "2")
    text = join(fm, "\n# T\n")
    assert 'time_ny: "09:56"' in text and 'instrument: "NQ1!"' in text and "  - result/win" in text
    assert "result/offen" not in text and "r: 2" in text
    assert split(text) == (fm, "\n# T\n")
    # Obsidian-Schreibweise und Inline-Listen werden gelesen
    assert split("---\ntags: [a, b]\nx:\n  - 1\n---\nB")[0] == {"tags": ["a", "b"], "x": ["1"]}
    assert "## 1m · erfasst 18.10.2026 16:34\n\n![[a.png]]" in section("1m", datetime(2026, 10, 18, 16, 34), "", "a.png")
    # Zuschnitt: dunkler Rahmen, weisser Chart 300x220 bei (50,40), Linie + Zone quer durch
    import tempfile as tf
    img = os.path.join(tf.mkdtemp(), "c.png")
    subprocess.run(["magick", "-size", "400x300", "xc:#141310", "-fill", "white", "-draw", "rectangle 50,40 349,259",
                    "-fill", "#f0e0f0", "-draw", "rectangle 50,80 349,120", "-fill", "black",
                    "-draw", "rectangle 0,150 399,155", img], check=True)
    assert crop_chart(img)
    assert subprocess.run(["magick", "identify", "-format", "%w %h", img],
                          capture_output=True, text=True).stdout == "300 220"
    subprocess.run(["magick", "-size", "400x300", "xc:#141310", img], check=True)
    assert not crop_chart(img)  # nichts Helles -> Bild bleibt
    # Panel-Werte -> Datei
    global ROOT
    import tempfile
    ROOT = tempfile.mkdtemp()
    p, st = {"symbols": ["ES1!", "NQ1!"], "models": ["Sakura", NO_MODEL], "now": "2026-10-18T16:34:11"}, {}
    path, fm, body = build("new", "backtest", "07.01.2025", "9:56", "1", "short", "bullish", "0", "5m", "offen", "", p, st)
    assert path == f"{ROOT}/backtesting/2025/01/07/2025-01-07 0956 NQ1! Short Sakura.md", path
    assert fm["session"] == "NY AM" and fm["result"] == "offen" and "result/offen" in fm["tags"]
    assert st == {"symbol": "NQ1!", "model": "Sakura"} and "# 07.01.2025 09:56 NY – NQ1! Short Sakura" in body
    assert fm["direction"] == "short" and "direction/short" in fm["tags"]
    assert fm["d_bias"] == "bullish" and "bias/bullish" in fm["tags"]
    assert build("new", "live", "07.01.2025", "09:56", "0", "long", "", "0", "5m", "win", "", p, {}) == "D-Bias waehlen"
    assert fm["cssclasses"] == ["dir-short", "journal", "result-offen"], fm["cssclasses"]
    assert build("new", "live", "31.02.2025", "09:56", "0", "long", "bullish", "0", "5m", "win", "", p, {}).startswith("Datum")
    assert build("new", "live", "07.01.2025", "09:56", "0", "long", "bullish", "0", "5m", "win", "x", p, {}) == "R ist keine Zahl"
    assert build("new", "live", "07.01.2025", "09:56", "0", "", "bullish", "0", "5m", "win", "", p, {}) == "Long, Short oder No Trade waehlen"
    _, fm3, _ = build("new", "live", "07.01.2025", "09:56", "0", "notrade", "bullish", "1", "5m", "offen", "", p, {})
    path4, fm4, body4 = build("new", "live", "07.01.2025", "", "0", "long", "bullish", "1", "5m", "offen", "", p, {})
    assert path4.endswith("/2025-01-07 ES1! Long kein Model.md") and not fm4["session"], path4
    assert not any(t.startswith("session/") for t in fm4["tags"]) and "# 07.01.2025 – ES1!" in body4
    assert join(fm4, "").count("time_ny") == 0
    assert build("new", "live", "07.01.2025", "9:7", "0", "long", "bullish", "0", "5m", "win", "", p, {}) == "Zeit HH:MM pruefen"
    assert fm3["direction"] == "notrade" and "direction/notrade" in fm3["tags"] and fm3["cssclasses"][0] == "dir-notrade"
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as f:
        f.write(join(fm, body))
    _, fm2, _ = build("add", "", "", "", "", "", "", "", "1m", "loss", "-1", p, {"path": path})
    assert fm2["cssclasses"] == ["dir-short", "journal", "result-loss"]
    _, fm5, _ = build("add", "", "", "09:45", "", "", "", "", "1m", "offen", "", p, {"path": path})
    assert fm5["time_ny"] == "09:45" and "session/ny-am" in fm5["tags"] and fm5["session"] == "NY AM"
    assert set_time(path, dict(fm), "09:45").endswith("/2025-01-07 0945 NQ1! Short Sakura.md")
    assert set_time(path, dict(fm), "09:56") == path
    assert build("add", "", "", "9:7", "", "", "", "", "1m", "offen", "", p, {"path": path}) == "Zeit HH:MM pruefen"
    assert fm2["timeframes"] == ["5m", "1m"] and fm2["result"] == "loss" and fm2["r"] == "-1"
    set_result(fm2, "notrade", "")
    assert fm2["result"] == "notrade" and "result/notrade" in fm2["tags"] and fm2["cssclasses"][-1] == "result-notrade"
    assert build("new", "live", "07.01.2025", "", "0", "long", "bullish", "0", "5m", "notrade", "", p, {})[1]["result"] == "notrade"
    from zoneinfo import ZoneInfo
    assert prefill(datetime(2026, 12, 8, 0, 30, tzinfo=ZoneInfo("Europe/Berlin"))) == ("07.12.2026", "18:30")
    # save ohne echte Seiteneffekte: alles nach tmp, eww/ask/cancel ersetzt (ROOT ist schon tmp)
    g, run, called = globals(), tempfile.mkdtemp(), []
    g.update(PENDING=os.path.join(run, "p.json"), STATE=os.path.join(run, "s.json"), LOCK=os.path.join(run, "l"),
             eww=lambda *a: None, ask=lambda t: "", cancel=lambda: called.append(1))
    with open(LOCK, "w") as held:  # Doppelklick: zweiter Aufruf gibt still auf
        fcntl.flock(held, fcntl.LOCK_EX)
        assert save([]) is None and not called
    shot = os.path.join(run, "x.png")
    open(shot, "w").close()
    with open(PENDING, "w") as f:
        json.dump({**p, "tmp": shot, "img": "x.png"}, f)
    real_join, g["join"] = join, lambda *a: 1 / 0
    try:  # Notiz scheitert -> Screenshot + pending bleiben
        save(["new", "live", "07.01.2025", "10:00", "0", "long", "bullish", "0", "5m", "offen"])
        raise AssertionError("join nicht erreicht")
    except ZeroDivisionError:
        pass
    g["join"] = real_join
    assert os.path.exists(shot) and os.path.exists(PENDING) and not called
    print("ok")


if __name__ == "__main__":
    cmd = sys.argv[1:2]
    if cmd == ["selftest"]:
        selftest()
    elif cmd == ["save"]:
        save(sys.argv[2:])
    elif cmd == ["cancel"]:
        cancel()
    else:
        start()
