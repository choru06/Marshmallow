"""Service stand-ins with the repository's real palette data and font paths."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


def rebase_shell_path(imports, shell):
    """Keep the chosen stub's API while relocating its asset lookup root."""
    quickshell = Path(imports) / "Quickshell/Quickshell.qml"
    relative = 'Qt.resolvedUrl("../../../../companion-shell/" + path)'
    old = tuple('return decodeURIComponent(' + url + '.replace(/^file:\\/\\//, ""));'
                for url in (relative + ".toString()", "String(" + relative + ")"))
    source = quickshell.read_text()
    if sum(source.count(body) for body in old) != 1:
        raise RuntimeError("Quickshell fixture shellPath changed; update the fixture generator")
    replacement = "return " + json.dumps(str(Path(shell)) + "/") + " + path;"
    for body in old:
        source = source.replace(body, replacement)
    quickshell.write_text(source)


def prepare_imports(destination):
    destination = Path(destination)
    shutil.copytree(ROOT / "tests/qml/stubs", destination, dirs_exist_ok=True)
    shutil.copytree(ROOT / "tests/qml/settings-stubs", destination, dirs_exist_ok=True)
    file_view = destination / "Quickshell/Io/FileView.qml"
    palette_json = (ROOT / "source/dark-palettes.json").read_text()
    file_view.write_text(file_view.read_text().replace(
        "function text() { return persistedText; }",
        'function text() { return path.endsWith("/source/dark-palettes.json") ? '
        + json.dumps(palette_json) + " : persistedText; }"))
    rebase_shell_path(destination, ROOT / "companion-shell")
    return destination
