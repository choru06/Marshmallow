// Load the production QML JavaScript modules in Node, including local imports.
// Each module gets its own namespace, just as QML's .import directive provides.
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function load(file) {
    const filename = path.isAbsolute(file) ? file : path.join(__dirname, "../companion-shell", file);
    const context = {};
    const source = fs.readFileSync(filename, "utf8")
        .replace(/^\.pragma library\s*/m, "")
        .replace(/^\.import "([^"]+)" as (\w+)\s*$/gm, (_, relative, namespace) => {
            context[namespace] = load(path.resolve(path.dirname(filename), relative));
            return "";
        });
    vm.createContext(context);
    vm.runInContext(source, context, {filename});
    return context;
}

module.exports = load;
