# SPDX-License-Identifier: MIT
"""Balanced QML block reader used by the battery chip fixture."""


def qml_block(source: str, start: int) -> tuple[str, int]:
    """Find a balanced QML object/function while ignoring strings and comments."""
    brace = source.index("{", start)
    depth = 0
    quote = ""
    comment = ""
    escaped = False
    i = brace
    while i < len(source):
        char = source[i]
        pair = source[i:i + 2]
        if comment == "//":
            if char == "\n":
                comment = ""
        elif comment == "/*":
            if pair == "*/":
                comment = ""
                i += 1
        elif quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                quote = ""
        elif pair in ("//", "/*"):
            comment = pair
            i += 1
        elif char in ("'", '"', "`"):
            quote = char
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return source[start:i + 1], i + 1
        i += 1
    raise ValueError("Unterminated dock fixture block")
