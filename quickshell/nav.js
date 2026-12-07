// Kommandozeile der Befehlsleiste (Super+f): Eingabe decodieren. Reine Funktionen
// ohne Quickshell, geteilt von CommandBar.qml, tests/nav.cjs und tools/nav-trainer.html
// (deshalb ohne .pragma und ohne export: laeuft in QML, node und Browser).
//
// Grammatik: [m] [Bildschirm] [Workspace] [Fenster] ohne Leerzeichen, von links
//   gelesen, jede Ebene hat eigene Tasten: Bildschirm = Grossbuchstabe A S D
//   (links, Mitte, Laptop), Workspace = a s d f g h j k l ö (1-10), Fenster =
//   Ziffern 1-9, 0 = 10, ab 11 zweistellig (11, 12 …, Codes bleiben gleich,
//   wenn Fenster dazukommen). Fehlt Bildschirm/Workspace, gilt der aktuelle
//   Bildschirm / sichtbare Workspace. m vorne = das aktive Fenster verschieben
//   (ohne Fenster): "mAf" = nach A4, "mA" = auf den sichtbaren von A, "mf" = 4 hier.
//   Eindeutiges fuehrt sofort aus (now()): ein Fenstercode ohne laengeren
//   ("3", "f3", "Sf3") und m mit Workspace ("mf", "mAf"); sonst Enter ("f", "S", "mA").
// "#wort arg …" = Befehl aus commands/commands.json, erst mit Enter (cmd/parse).

var KEYS = "asdfghjklö"

// Code fuer Fenster i (ab 0): 1-9, 0, 11, 12 …
function code(i) {
    return i === 9 ? "0" : String(i + 1)
}

// ctx = { screens: vorhandene Kuerzel, z. B. "asd", here: Kuerzel des
// fokussierten Bildschirms, wins(screen, ws): Fensterliste, ws 0 = sichtbarer }
// -> { cmd (Text nach "#", sonst null), move, screen ("" = here), ws (1-10, 0 = sichtbarer),
//      code (getippter Fenstercode), match (Index des Fensters mit genau diesem
//      Code, sonst -1), longer (es gibt laengere Codes), error (Eingabe passt nicht) }
function decode(typed, ctx) {
    var r = { cmd: null, move: false, screen: "", ws: 0, code: "", match: -1, longer: false, error: false }
    if (typed[0] === "#") { r.cmd = typed.slice(1); return r }
    var m = /^(m?)([A-Z]?)([a-zö]?)([0-9]*)$/.exec(typed)
    if (!m) return fail(r)
    var s = m[2].toLowerCase()
    if (s && ctx.screens.indexOf(s) < 0) return fail(r)
    if (m[3] && KEYS.indexOf(m[3]) < 0) return fail(r)
    r.move = !!m[1]; r.screen = s; r.ws = m[3] ? KEYS.indexOf(m[3]) + 1 : 0; r.code = m[4]
    if (!r.code) return r
    if (r.move) return fail(r)
    var n = ctx.wins(s || ctx.here, r.ws).length
    for (var k = 0; k < n; k++) {
        if (code(k) === r.code) r.match = k
        else if (code(k).indexOf(r.code) === 0) r.longer = true
    }
    if (r.match < 0 && !r.longer) return fail(r)
    return r
}

function fail(r) {
    r.error = true
    return r
}

// Enter: "win" = Fenster mit genau dem getippten Code, "go" = Workspace,
// "output" = Fokus auf den Bildschirm, "move" = aktives Fenster dorthin
// (ohne Workspace: auf den sichtbaren), "cmd" = Befehl ausfuehren (#wort),
// "" = passt nicht, "close" = zu
function enter(r) {
    if (r.cmd !== null) return r.cmd.trim() ? "cmd" : "close"
    if (r.error) return ""
    if (r.code) return r.match >= 0 ? "win" : ""
    if (r.move) return r.screen || r.ws ? "move" : "close"
    if (r.ws) return "go"
    if (r.screen) return "output"
    return "close"
}

// Sofort ausfuehren, ohne auf Enter zu warten: es kann nichts mehr folgen
function now(r) {
    return !r.error && r.cmd === null && (r.match >= 0 && !r.longer || r.move && r.ws > 0)
}

// Was Enter gerade taete, fuer den Hinweis rechts im Eingabefeld
function label(r) {
    var e = enter(r), at = (r.screen ? r.screen.toUpperCase() : "") + (r.ws ? r.ws % 10 : "")
    if (e === "win") return "Enter = " + (at ? at + " · " : "") + "Fenster " + (r.match + 1)
    if (e === "go") return "Enter = Workspace " + at
    if (e === "output") return "Enter = Bildschirm " + at
    if (e === "move") return "Enter = verschieben nach " + at
    return ""
}

// "#wort a b" (ohne "#") -> { name, args }; nur am Leerzeichen getrennt
function parse(cmd) {
    var w = cmd.trim().split(/\s+/)
    return { name: w[0] || "", args: w.slice(1) }
}

// Kuerzester Befehl zu Fenster i auf Bildschirm s, Workspace w, von here aus;
// visible = sichtbarer Workspace von s
function route(s, w, i, here, visible) {
    return (s !== here ? s.toUpperCase() : "") + (w !== visible ? KEYS[w - 1] : "") + code(i)
}

// Tab-Ergaenzung fuer Befehlsnamen: prefix (ohne "#") -> { text, hits } oder null
// (kein Treffer). Ein Treffer = ganzer Name + " ", mehrere = gemeinsamer Anfang;
// ergaenzt der nichts mehr, blaettert die Leiste per Tab durch hits.
function complete(prefix, names) {
    var hits = names.filter(function (n) { return n.indexOf(prefix) === 0 }).sort()
    if (!hits.length) return null
    if (hits.length === 1) return { text: hits[0] + " ", hits: hits }
    var p = hits[0]
    hits.forEach(function (h) { while (h.indexOf(p) !== 0) p = p.slice(0, -1) })
    return { text: p, hits: hits }
}
