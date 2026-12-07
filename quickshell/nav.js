// Kommandozeile der Befehlsleiste (Super+f): Eingabe decodieren. Reine Funktionen
// ohne Quickshell, geteilt von CommandBar.qml und tests/nav.cjs (deshalb ohne
// .pragma und ohne export: laeuft in QML und node).
//
// Grammatik: [m] [Workspace-Code], ohne Leerzeichen. 12 Workspaces, Codes
//   a s d f j k l ö = 1-8, öa ös öd öf = 9-12 (CODES). Jede Nummer hat genau
//   einen Code. m vorne = das aktive Fenster dorthin verschieben (Fokus geht mit).
//   Eindeutiges fuehrt sofort aus (now()); nur "ö" (8) wartet auf Enter, weil
//   9-12 folgen koennen.
// "#wort arg …" = Befehl aus commands/commands.json, erst mit Enter (cmd/parse).

var CODES = ["a", "s", "d", "f", "j", "k", "l", "ö", "öa", "ös", "öd", "öf"]

// Code fuer Workspace n (1-12)
function code(n) {
    return CODES[n - 1] || ""
}

// -> { cmd (Text nach "#", sonst null), move, ws (1-12, 0 = keiner),
//      longer (es gibt laengere Codes), error (Eingabe passt nicht) }
function decode(typed) {
    var r = { cmd: null, move: false, ws: 0, longer: false, error: false }
    if (typed[0] === "#") { r.cmd = typed.slice(1); return r }
    var m = /^(m?)(.*)$/.exec(typed)
    r.move = !!m[1]
    var t = m[2]
    if (!t) return r
    var ok = false
    for (var i = 0; i < CODES.length; i++) {
        if (CODES[i] === t) { r.ws = i + 1; ok = true }
        else if (CODES[i].indexOf(t) === 0) { r.longer = true; ok = true }
    }
    if (!ok) r.error = true
    return r
}

// Enter: "go" = Workspace, "move" = aktives Fenster dorthin, "cmd" = Befehl
// ausfuehren (#wort), "" = passt (noch) nicht, "close" = zu
function enter(r) {
    if (r.cmd !== null) return r.cmd.trim() ? "cmd" : "close"
    if (r.error) return ""
    if (r.ws) return r.move ? "move" : "go"
    return r.longer ? "" : "close"
}

// Sofort ausfuehren, ohne auf Enter zu warten: es kann nichts mehr folgen
function now(r) {
    return !r.error && r.cmd === null && r.ws > 0 && !r.longer
}

// Was Enter gerade taete, fuer den Hinweis rechts im Eingabefeld
function label(r) {
    var e = enter(r)
    if (e === "go") return "Enter = Workspace " + r.ws
    if (e === "move") return "Enter = verschieben nach " + r.ws
    return ""
}

// "#wort a b" (ohne "#") -> { name, args }; nur am Leerzeichen getrennt
function parse(cmd) {
    var w = cmd.trim().split(/\s+/)
    return { name: w[0] || "", args: w.slice(1) }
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
