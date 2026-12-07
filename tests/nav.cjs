// Test der Navigator-Decodierung (quickshell/nav.js): node tests/nav.cjs
const fs = require("fs"), vm = require("vm"), assert = require("assert")
const nav = {}
vm.runInNewContext(fs.readFileSync(__dirname + "/../quickshell/nav.js", "utf8"), nav)

// Bildschirme a/s/d; Fensterzahl je Bildschirm + Workspace (0 = sichtbarer)
const n = { a0: 3, a2: 11, s0: 2, s4: 0, d0: 12, d1: 25, d4: 3 }
const ctx = { screens: "asd", here: "d", wins: (s, w) => new Array(n[s + w] || 0).fill({}) }
const d = t => nav.decode(t, ctx)
const pick = (r, ...k) => Object.fromEntries(k.map(x => [x, r[x]]))

// Codes: 1-9, 0 = 10, dann 11, 12 …
assert.deepStrictEqual([0, 8, 9, 10, 19, 20].map(nav.code), ["1", "9", "0", "11", "20", "21"])

// von links: Bildschirm gross, Workspace klein, Fenster Ziffern
assert.deepStrictEqual(pick(d("As11"), "screen", "ws", "match", "error"), { screen: "a", ws: 2, match: 10, error: false })
assert.ok(nav.enter(d("As11")) === "win" && nav.now(d("As11")))
assert.strictEqual(nav.label(d("As11")), "Enter = A2 · Fenster 11")
assert.deepStrictEqual(pick(d("f1"), "screen", "ws", "match"), { screen: "", ws: 4, match: 0 })
assert.ok(nav.now(d("f1")) && nav.now(d("3")) && nav.now(d("0")))
assert.deepStrictEqual(pick(d("4"), "ws", "match"), { ws: 0, match: 3 })   // sichtbarer hier, 12 Fenster
// 1 bei 11+ Fenstern: wartet auf Enter (11 koennte folgen), Enter nimmt Fenster 1
assert.ok(d("1").match === 0 && d("1").longer && !nav.now(d("1")) && nav.enter(d("1")) === "win")
assert.ok(d("12").match === 11 && nav.now(d("12")))
assert.ok(nav.decode("1", { ...ctx, here: "a" }).match === 0 && nav.now(nav.decode("1", { ...ctx, here: "a" })))
// ohne Fenster: Workspace bzw. Bildschirm, immer mit Enter
assert.deepStrictEqual(pick(d("f"), "screen", "ws", "code"), { screen: "", ws: 4, code: "" })
assert.ok(nav.enter(d("f")) === "go" && !nav.now(d("f")) && nav.label(d("f")) === "Enter = Workspace 4")
assert.ok(nav.enter(d("As")) === "go" && d("As").screen === "a")
assert.ok(nav.enter(d("S")) === "output" && d("S").screen === "s" && !nav.now(d("S")))
assert.deepStrictEqual(pick(d("A2"), "screen", "ws", "match"), { screen: "a", ws: 0, match: 1 })
// Fehler: kleiner Bildschirm, unbekannter, Leerzeichen, Code ohne Fenster, falsche Reihenfolge
assert.ok(d("a s").error && d("X").error && d("f ").error && d("Sf1").error)   // S4 leer
assert.ok(d("5").error === false && d("Ag1").error && nav.enter(d("Ad")) === "go" && d("13").error && d("x").error)
assert.ok(d("1A").error && d("fA").error && d("ff").error && d("AS").error)
assert.ok(nav.decode("S", { ...ctx, screens: "d" }).error)
// m = verschieben: ohne Fenster; mit Workspace sofort, sonst Enter
assert.ok(nav.enter(d("mAf")) === "move" && d("mAf").screen === "a" && d("mAf").ws === 4 && nav.now(d("mAf")))
assert.ok(nav.enter(d("mf")) === "move" && d("mf").ws === 4 && !d("mf").screen && nav.now(d("mf")))
assert.ok(nav.enter(d("mA")) === "move" && d("mA").screen === "a" && !d("mA").ws && !nav.now(d("mA")))
assert.strictEqual(nav.label(d("mA")), "Enter = verschieben nach A")
assert.ok(d("mAf1").error && d("m1").error && d("Am").error && nav.enter(d("m")) === "close")
assert.ok(nav.enter(d("")) === "close" && !nav.now(d("")))
// Befehle: "#" schaltet die Codes ab, Ausfuehren erst mit Enter
assert.deepStrictEqual(pick(d("#all"), "cmd", "match", "error"), { cmd: "all", match: -1, error: false })
assert.ok(nav.enter(d("#clear")) === "cmd" && nav.enter(d("#")) === "close" && nav.enter(d("# ")) === "close")
assert.ok(d("f#").error && d(":all").error)  // "#" nur vorne, ":" gibt es nicht mehr
assert.strictEqual(JSON.stringify(nav.parse(" open  notiz x ")), JSON.stringify({ name: "open", args: ["notiz", "x"] }))
assert.strictEqual(JSON.stringify(nav.parse("")), JSON.stringify({ name: "", args: [] }))
// kuerzester Befehl fuer den Baum
assert.strictEqual(nav.route("a", 2, 10, "d", 2), "A11")
assert.strictEqual(nav.route("a", 2, 10, "d", 1), "As11")
assert.strictEqual(nav.route("d", 3, 0, "d", 3), "1")
assert.strictEqual(nav.route("d", 3, 2, "d", 1), "d3")
// jeder Weg aus route() fuehrt per Enter zu genau diesem Fenster
assert.strictEqual(d(nav.route("d", 1, 22, "d", 3)).match, 22)
assert.strictEqual(d(nav.route("a", 2, 10, "d", 1)).match, 10)
// Tab-Ergaenzung der Befehlsnamen
const names = ["all", "split", "park", "unpark", "close", "clear", "note"]
assert.strictEqual(nav.complete("sp", names).text, "split ")
assert.strictEqual(nav.complete("c", names).text, "cl")       // close/clear: gemeinsamer Anfang
assert.strictEqual(JSON.stringify(nav.complete("cl", names).hits), JSON.stringify(["clear", "close"]))
assert.strictEqual(nav.complete("", names).hits.length, 7)
assert.strictEqual(nav.complete("x", names), null)
console.log("ok")
