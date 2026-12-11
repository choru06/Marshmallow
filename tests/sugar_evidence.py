"""Shared, Qt-free helpers for honest paired QML evidence."""
import json
import re
from pathlib import Path

SHELL_MARKER = "__SHELL_URI__"
BINDING_ERROR = re.compile(
    r"TypeError:|ReferenceError:|Unable to assign|Cannot assign|Binding loop|"
    r"is not a function|is not defined|Required property .* was not initialized",
    re.IGNORECASE,
)
SELF_BINDING = re.compile(r"\b([A-Za-z_]\w*)\s*:\s*\1(?=\s*(?:;|\n|$))")


def render_scene(template, shell_dir):
    """Substitute only the shell URI; percent signs and QML expressions are data."""
    if SHELL_MARKER not in template:
        raise ValueError("QML fixture must have an explicit shell URI marker")
    if re.search(r'^\s*import\s+"%s(?:/[^"]*)?"', template, re.MULTILINE):
        raise ValueError("legacy percent-format QML import")
    match = SELF_BINDING.search(template)
    if match:
        raise ValueError("ambiguous self binding: " + match.group(0).strip())
    return template.replace(SHELL_MARKER, Path(shell_dir).resolve().as_uri())


def find_visual_item(root, name):
    """Search the painted QQuickItem tree, including Repeater delegates.

    QObject ownership and QQuickItem visual parenting are independent.
    A fixture must not silently select a similarly named nonvisual object
    or accept an ambiguous delegate identity.
    """
    pending = [root] if root is not None else []
    matches = []
    while pending:
        item = pending.pop()
        if item.objectName() == name:
            matches.append(item)
        pending.extend(item.childItems())
    if len(matches) != 1:
        raise RuntimeError(f"expected one production visual item {name!r}, found {len(matches)}")
    return matches[0]


class EvidenceWarnings:
    """Keep raw QML diagnostics; reject evidence with a broken live binding."""
    def __init__(self):
        self.messages = []

    def collect(self, errors):
        self.messages.extend(error.toString() for error in errors)

    def verify(self, directory, stage):
        failures = [message for message in self.messages if BINDING_ERROR.search(message)]
        report = {"stage": stage, "warnings": self.messages, "binding_errors": failures}
        (Path(directory) / "qml-warnings.json").write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        if failures:
            raise RuntimeError("QML evidence has invalid bindings:\n" + "\n".join(failures))
