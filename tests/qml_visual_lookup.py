"""Locate real visual QQuickItem delegates, not only QObject-owned children."""

def visual_items(root):
    pending = [root]
    while pending:
        item = pending.pop()
        yield item
        pending.extend(reversed(item.childItems()))


def visual_match(root, name):
    matches = [item for item in visual_items(root) if item.objectName() == name]
    if len(matches) > 1:
        raise RuntimeError("ambiguous visual target: " + name)
    return matches[0] if matches else None


def active_target(root, name):
    item = visual_match(root, name)
    if item is None:
        names = [item.objectName() for item in visual_items(root) if item.objectName()]
        raise RuntimeError("missing visual control: " + name + "; found: " + ", ".join(names))
    if not item.isVisible() or not item.isEnabled() or item.width() <= 0 or item.height() <= 0:
        raise RuntimeError("inactive visual control: " + name)
    return item
