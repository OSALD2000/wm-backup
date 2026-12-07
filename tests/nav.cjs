// Test der Befehlsleisten-Decodierung (quickshell/nav.js): node tests/nav.cjs
const fs = require("fs"), vm = require("vm"), assert = require("assert")
const nav = {}
vm.runInNewContext(fs.readFileSync(__dirname + "/../quickshell/nav.js", "utf8"), nav)
const d = nav.decode
const pick = (r, ...k) => Object.fromEntries(k.map(x => [x, r[x]]))

// Codes: a s d f j k l ö = 1-8, öa ös öd öf = 9-12, jede Nummer genau einer
const all = Array.from({ length: 12 }, (_, i) => nav.code(i + 1))
assert.strictEqual(all.join(" "), "a s d f j k l ö öa ös öd öf")
assert.strictEqual(new Set(all).size, 12)
assert.strictEqual(nav.code(13), "")
// dieselben Codes im Watcher (sidebar.py: grid/code fuer Leiste und Vorschau)
const py = /^CODES = (\[.*\])$/m.exec(fs.readFileSync(__dirname + "/../eww/scripts/sidebar.py", "utf8"))
assert.ok(py, "CODES in sidebar.py nicht gefunden")
assert.deepStrictEqual(JSON.parse(py[1]), all)
all.forEach((c, i) => assert.strictEqual(d(c).ws, i + 1))

// eindeutig = sofort, nur ö (8) wartet auf Enter
for (const c of all) assert.strictEqual(nav.now(d(c)), c !== "ö", c)
assert.ok(d("ö").longer && nav.enter(d("ö")) === "go" && nav.label(d("ö")) === "Enter = Workspace 8")
assert.deepStrictEqual(pick(d("öd"), "ws", "move", "error"), { ws: 11, move: false, error: false })
assert.strictEqual(nav.label(d("f")), "Enter = Workspace 4")

// m = aktives Fenster verschieben
assert.ok(nav.enter(d("mj")) === "move" && d("mj").ws === 5 && nav.now(d("mj")))
assert.ok(nav.enter(d("mö")) === "move" && !nav.now(d("mö")) && nav.now(d("möf")))
assert.strictEqual(nav.label(d("möa")), "Enter = verschieben nach 9")
assert.ok(nav.enter(d("m")) === "close" && !nav.now(d("m")) && !d("m").error)
assert.ok(nav.enter(d("")) === "close" && !nav.now(d("")))

// Fehler: was kein Anfang eines Codes ist
for (const bad of ["g", "h", "1", "A", "S", "af", "fa", "ff", "öj", "öö", "öfa", "mm", "am", "a ", "x"])
    assert.ok(d(bad).error && nav.enter(d(bad)) === "" && !nav.now(d(bad)), bad)

// Befehle: "#" schaltet die Codes ab, Ausfuehren erst mit Enter
assert.deepStrictEqual(pick(d("#all"), "cmd", "ws", "error"), { cmd: "all", ws: 0, error: false })
assert.ok(nav.enter(d("#clear")) === "cmd" && nav.enter(d("#")) === "close" && nav.enter(d("# ")) === "close")
assert.ok(d("f#").error && d(":all").error)  // "#" nur vorne, ":" gibt es nicht mehr
assert.strictEqual(JSON.stringify(nav.parse(" open  notiz x ")), JSON.stringify({ name: "open", args: ["notiz", "x"] }))
assert.strictEqual(JSON.stringify(nav.parse("")), JSON.stringify({ name: "", args: [] }))

// Tab-Ergaenzung der Befehlsnamen
const names = ["all", "split", "park", "unpark", "close", "clear", "note"]
assert.strictEqual(nav.complete("sp", names).text, "split ")
assert.strictEqual(nav.complete("c", names).text, "cl")       // close/clear: gemeinsamer Anfang
assert.strictEqual(JSON.stringify(nav.complete("cl", names).hits), JSON.stringify(["clear", "close"]))
assert.strictEqual(nav.complete("", names).hits.length, 7)
assert.strictEqual(nav.complete("x", names), null)
console.log("ok")
