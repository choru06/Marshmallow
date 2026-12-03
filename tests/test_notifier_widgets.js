/* Execute the production Plasma scripts; never touch a running desktop. */
"use strict";
const assert = require("node:assert/strict");
const {spawnSync} = require("node:child_process");
const path = require("node:path");
const {test} = require("node:test");
const vm = require("node:vm");

const root = path.resolve(__dirname, "..");
function script(filename, name) {
    const result = spawnSync("python3", ["-B", "-c", [
        "import ast, pathlib, sys",
        "tree = ast.parse(pathlib.Path(sys.argv[1]).read_text(encoding='utf-8'))",
        "for node in tree.body:",
        "    if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == sys.argv[2] for t in node.targets):",
        "        print(ast.literal_eval(node.value), end='')",
        "        break",
        "else:",
        "    raise SystemExit('script constant not found')",
    ].join("\n"), path.join(root, filename), name], {encoding: "utf8"});
    assert.equal(result.status, 0, result.stderr);
    return result.stdout;
}
const prepare = script("native-notifications/desktop_history.py", "PREPARE_WIDGET").replace("ALLOW_PANELS", "false");
const drop = script("companion-shell/bridge.py", "DROP_PLASMA_WIDGETS");

function widget(id, managed = false) {
    const config = managed ? {Marshmallow: {createdBy: "org.marshmallow"}} : {};
    return {
        id, type: "org.kde.plasma.notifications", removed: false, globalShortcut: "Meta+N",
        currentConfigGroup: ["General"], config,
        readConfig(key, fallback) {
            return (this.config[this.currentConfigGroup.join("/")] || {})[key] ?? fallback;
        },
        writeConfig(key, value) {
            const group = this.currentConfigGroup.join("/");
            this.config[group] ||= {};
            this.config[group][key] = value;
        },
        remove() { this.removed = true; },
    };
}

function desktop(id, widgets = []) {
    return {
        id, screen: id - 1, locked: false, entries: widgets,
        widgets(plugin) { return this.entries.filter(w => !w.removed && w.type === plugin); },
        addWidget() {
            const added = widget(100 + this.entries.length);
            added.globalShortcut = "";
            this.entries.push(added);
            return added;
        },
    };
}

function execute(source, desktops, panels = []) {
    const output = [];
    vm.runInNewContext(source, {
        desktops: () => desktops, panels: () => panels,
        desktopForScreen: () => desktops[0], desktopsForActivity: () => desktops,
        currentActivity: () => "activity", screenGeometry: () => ({width: 1200, height: 800}),
        print: value => output.push(String(value)),
    });
    assert.equal(output.length, 1, "one structured result per script");
    return output[0];
}

test("a user-created notification widget is preserved when switching modes", () => {
    const user = widget(7);
    user.config.General = {customSetting: "keep"};
    const reply = execute(drop, [desktop(1, [user])]);
    assert.equal(user.removed, false);
    assert.deepEqual(user.config, {General: {customSetting: "keep"}});
    assert.equal(JSON.parse(reply).status, "unmanaged");
});

test("refusal is atomic when an unmanaged widget appears after managed ones", () => {
    const managed = widget(1, true), user = widget(2);
    const reply = execute(drop, [desktop(1, [managed]), desktop(2, [user])]);
    assert.equal(managed.removed, false);
    assert.equal(user.removed, false);
    assert.equal(JSON.parse(reply).status, "unmanaged");
});

test("panels are reported, never a reason to keep the shell's own widget", () => {
    // bridge.py names the panel tray when nothing was removed; a managed widget
    // is still the shell's to remove, and desktop_history.py recreates it on return.
    const managed = widget(1, true), user = widget(2);
    assert.deepEqual(JSON.parse(execute(drop, [desktop(1, [managed])], [{id: 99}])),
                     {status: "ready", removed: 1, panels: 1});
    assert.equal(managed.removed, true);
    const refused = JSON.parse(execute(drop, [desktop(1, [user])], [{id: 99}]));
    assert.equal(refused.status, "unmanaged");
    assert.equal(refused.panels, 1);
    assert.equal(user.removed, false);
});

test("only explicitly managed widgets are removed on a panel-free desktop", () => {
    const first = widget(1, true), second = widget(2, true);
    const reply = JSON.parse(execute(drop, [desktop(1, [first]), desktop(2, [second])]));
    assert.equal(first.removed, true);
    assert.equal(second.removed, true);
    assert.deepEqual(reply, {status: "ready", removed: 2, panels: 0});
});

test("reusing a user widget never claims it as Marshmallow-owned", () => {
    const user = widget(7);
    user.config.General = {customSetting: "keep"};
    const reply = JSON.parse(execute(prepare, [desktop(1, [user])]));
    assert.equal(reply.id, 7);
    assert.deepEqual(user.config, {General: {customSetting: "keep"}});
    assert.equal(user.globalShortcut, "Meta+N");
});

test("a newly created widget is marked and can be removed safely later", () => {
    const screen = desktop(1);
    const reply = JSON.parse(execute(prepare, [screen]));
    const created = screen.entries[0];
    assert.equal(reply.status, "ready");
    assert.equal(created.config.Marshmallow.createdBy, "org.marshmallow");
    assert.deepEqual(Array.from(created.currentConfigGroup), ["General"]);
    assert.equal(JSON.parse(execute(drop, [screen])).status, "ready");
    assert.equal(created.removed, true);
});
