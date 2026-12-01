#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""실제 GTK 3 위젯으로 만든 임시 메모장."""
import sys

try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gdk, Gtk, Pango
except (ImportError, ValueError):
    sys.exit("한글 미리보기에는 GTK 3.24와 Python용 PyGObject(Gtk 3)가 필요합니다.")


def label(text, *, heading=False):
    widget = Gtk.Label(label=text, xalign=0)
    if heading:
        attributes = Pango.AttrList()
        attributes.insert(Pango.attr_weight_new(Pango.Weight.BOLD))
        widget.set_attributes(attributes)
    return widget


class NotesWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="마시멜로 메모")
        display = Gdk.Display.get_default()
        monitor = display.get_primary_monitor() or display.get_monitor(0)
        area = monitor.get_workarea()
        height = 760 if area.width < 600 else 550
        self.set_default_size(min(760, area.width - 24), min(height, area.height - 64))
        self.notes = [
            ["토요일 산책", "오전 열한 시에 책방 앞에서 만나기.\n\n챙길 것\n물병, 얇은 겉옷, 돌려줄 책 한 권"],
            ["읽고 싶은 책", "목요일에 도서관 들르기.\n예약한 책이 도착했는지 확인하기."],
            ["장보기", "우유, 딸기, 식빵"],
        ]

        header = Gtk.HeaderBar(title="마시멜로 메모", show_close_button=True)
        self.set_titlebar(header)
        self.menu = Gtk.MenuButton()
        self.menu.set_image(Gtk.Image.new_from_icon_name("view-more-symbolic", Gtk.IconSize.BUTTON))
        self.menu.set_tooltip_text("메모 메뉴")
        self.menu.get_accessible().set_name("메모 메뉴")
        header.pack_end(self.menu)
        self.popover = Gtk.Popover.new(self.menu)
        self.new_button = Gtk.Button.new_with_label("새 메모")
        self.new_button.connect("clicked", self.new_note)
        self.popover.add(self.new_button)
        self.new_button.show()
        self.menu.set_popover(self.popover)

        viewport = Gtk.ScrolledWindow()
        viewport.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        viewport.set_shadow_type(Gtk.ShadowType.NONE)
        self.add(viewport)
        self.columns = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=20)
        self.columns.set_border_width(20)
        viewport.add(self.columns)

        sidebar = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        sidebar.pack_start(label("내 메모", heading=True), False, False, 0)
        self.listbox = Gtk.ListBox()
        self.listbox.get_style_context().add_class("marshmallow-card")
        self.listbox.get_accessible().set_name("내 메모 목록")
        for title, _ in self.notes:
            self.append_row(title)
        sidebar.pack_start(self.listbox, False, False, 0)
        self.columns.pack_start(sidebar, False, False, 0)

        editor = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.columns.pack_start(editor, True, True, 0)
        self.entry = Gtk.Entry(placeholder_text="메모 제목")
        title_label = label("제목", heading=True)
        title_label.set_mnemonic_widget(self.entry)
        self.entry.get_accessible().set_name("메모 제목")
        editor.pack_start(title_label, False, False, 0)
        editor.pack_start(self.entry, False, False, 0)

        body_label = label("내용", heading=True)
        editor.pack_start(body_label, False, False, 0)
        self.body = Gtk.TextView()
        self.body.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.body.set_left_margin(8)
        self.body.set_right_margin(8)
        self.body.set_top_margin(8)
        self.body.set_bottom_margin(8)
        self.body.get_accessible().set_name("메모 내용")
        body_label.set_mnemonic_widget(self.body)
        self.body.set_size_request(-1, 134)
        paper = Gtk.Box()
        paper.get_style_context().add_class("marshmallow-card")
        paper.get_style_context().add_class("marshmallow-note-paper")
        self.body.connect("notify::has-focus", self.body_focus, paper)
        self.body.set_margin_start(6)
        self.body.set_margin_end(6)
        self.body.set_margin_top(6)
        self.body.set_margin_bottom(6)
        paper.pack_start(self.body, True, True, 0)
        editor.pack_start(paper, True, True, 0)

        actions = Gtk.Box(spacing=8)
        self.status = label("")
        self.status.set_line_wrap(True)
        actions.pack_start(self.status, True, True, 0)
        self.save_button = Gtk.Button.new_with_label("저장")
        self.save_button.get_style_context().add_class("suggested-action")
        actions.pack_end(self.save_button, False, False, 0)
        editor.pack_start(actions, False, False, 0)
        self.save_button.connect("clicked", self.save_note)
        self.entry.connect("activate", self.save_note)
        self.listbox.connect("row-selected", self.select_note)
        self.listbox.select_row(self.listbox.get_row_at_index(0))
        viewport.connect("size-allocate", self.reflow)

    def append_row(self, title):
        name = label(title)
        name.set_ellipsize(Pango.EllipsizeMode.END)
        row = Gtk.ListBoxRow()
        row.add(name)
        self.listbox.add(row)
        row.show_all()
        return row

    def body_focus(self, body, _property, paper):
        style = paper.get_style_context()
        if body.has_focus():
            style.add_class("editing")
        else:
            style.remove_class("editing")

    def select_note(self, _list, row):
        if row is None:
            return
        title, body = self.notes[row.get_index()]
        self.entry.set_text(title)
        self.body.get_buffer().set_text(body)
        self.status.set_text("")

    def new_note(self, _button):
        self.popover.popdown()
        self.notes.append(["새 메모", ""])
        self.listbox.select_row(self.append_row("새 메모"))
        self.entry.grab_focus()
        self.entry.select_region(0, -1)

    def save_note(self, _widget):
        row = self.listbox.get_selected_row()
        title = self.entry.get_text().strip() or "제목 없는 메모"
        buffer = self.body.get_buffer()
        self.notes[row.get_index()] = [title, buffer.get_text(*buffer.get_bounds(), False)]
        self.entry.set_text(title)
        row.get_child().set_text(title)
        self.status.set_text("이 창에 저장했어요.")

    def reflow(self, _window, allocation):
        wide = allocation.width >= 600
        orientation = Gtk.Orientation.HORIZONTAL if wide else Gtk.Orientation.VERTICAL
        if self.columns.get_orientation() != orientation:
            self.columns.set_orientation(orientation)
            self.listbox.set_size_request(164 if wide else -1, -1)


def main():
    if not Gtk.init_check(None)[0]:
        sys.exit("GTK 화면을 열 수 없습니다. 그래픽 세션에서 실행하세요.")
    window = NotesWindow()
    window.connect("destroy", Gtk.main_quit)
    window.show_all()
    Gtk.main()


if __name__ == "__main__":
    main()
