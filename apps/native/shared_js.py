"""Adapt only shipped, explicitly exported QML JS libraries to QJSEngine."""
import re
from pathlib import Path


EXPORTS = {
    "motion.js": ("resolve",),
    "ThemeCatalog.js": ("resolvePalette", "effectiveMaterial", "surfaceTone", "paletteMode"),
    "JsonValueEqual.js": ("equal",),
    "design.js": ("radius", "spacing"),
}
IMPORT = re.compile(r'\.import\s+"([A-Za-z0-9_.-]+\.js)"\s+as\s+([A-Za-z_$][A-Za-z0-9_$]*)')


def module_source(root, name):
    """Return a namespaced expression, with QML directives resolved locally.

    No settings or dynamically selected paths are accepted. Unknown directives,
    dependency cycles and duplicate namespaces fail closed before evaluation.
    """
    root = Path(root)

    def build(module, stack):
        if module not in EXPORTS:
            raise ValueError(f"unlisted shared module: {module}")
        if module in stack:
            raise ValueError(f"shared module import cycle: {module}")
        body, imports, names = [], [], set()
        for line in (root / module).read_text(encoding="utf-8").splitlines():
            directive = line.strip()
            if directive == ".pragma library":
                continue
            if directive.startswith((".pragma", ".import")):
                match = IMPORT.fullmatch(directive)
                if not match:
                    raise ValueError(f"unsupported shared module directive in {module}")
                dependency, namespace = match.groups()
                if namespace in names:
                    raise ValueError(f"duplicate shared module namespace in {module}: {namespace}")
                names.add(namespace)
                imports.append(f"const {namespace} = {build(dependency, (*stack, module))};")
            else:
                body.append(line)
        exports = ", ".join(f"{key}: {key}" for key in EXPORTS[module])
        return "(function() {\n" + "\n".join(imports + body) + "\nreturn {" + exports + "};\n})()"

    return build(name, ())
