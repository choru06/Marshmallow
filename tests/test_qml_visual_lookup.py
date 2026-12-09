#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
import unittest
from qml_visual_lookup import visual_match, active_target


class Item:
    def __init__(self, name="", children=(), visible=True, enabled=True, width=48):
        self.name, self.children = name, children
        self.visible, self.enabled, self.size = visible, enabled, width

    def objectName(self):
        return self.name

    def childItems(self):
        return self.children

    def isVisible(self):
        return self.visible

    def isEnabled(self):
        return self.enabled

    def width(self):
        return self.size

    def height(self):
        return 48


class VisualLookupTests(unittest.TestCase):
    def test_visual_delegate_is_found_without_object_parent(self):
        button = Item("trayActivate-first")
        root = Item(children=[Item("repeater"), Item(children=[button])])
        self.assertIs(active_target(root, "trayActivate-first"), button)
        self.assertIsNone(visual_match(root, "missing"))
        with self.assertRaisesRegex(RuntimeError, "found: .*trayActivate-first"):
            active_target(root, "missing")

    def test_inactive_or_ambiguous_targets_are_never_clicked(self):
        for item in (Item("button", visible=False), Item("button", enabled=False),
                     Item("button", width=0)):
            with self.subTest(item=item), self.assertRaisesRegex(RuntimeError, "inactive"):
                active_target(Item(children=[item]), "button")
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            active_target(Item(children=[Item("button"), Item("button")]), "button")

    def test_repeated_layout_names_are_scoped_to_the_live_control_row(self):
        selected = Item("trayScrollControls", children=[Item("trayScrollLeft")])
        other = Item("trayScrollControls", children=[Item("trayScrollLeft", visible=False)])
        root = Item(children=[other, selected])
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            visual_match(root, "trayScrollControls")
        self.assertIs(visual_match(selected, "trayScrollControls"), selected)
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            active_target(root, "trayScrollLeft")
        self.assertIs(active_target(selected, "trayScrollLeft"), selected.children[0])


if __name__ == "__main__":
    unittest.main()
