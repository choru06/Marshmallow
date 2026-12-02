"""Service stand-ins with the repository's real palette data and font paths."""
import json
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parents[1]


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
    quickshell = destination / "Quickshell/Quickshell.qml"
    old = 'return decodeURIComponent(Qt.resolvedUrl("../../../../companion-shell/" + path).toString().replace(/^file:\\/\\//, ""));'
    replacement = "return " + json.dumps(str(ROOT / "companion-shell") + "/") + " + path;"
    source = quickshell.read_text()
    if old not in source:
        raise RuntimeError("Quickshell fixture shellPath changed; update the fixture generator")
    quickshell.write_text(source.replace(old, replacement))
    return destination
