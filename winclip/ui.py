"""The popup: built once, shown/hidden on Toggle, rows updated incrementally."""
import os
import sys
import threading

from gi.repository import Gdk, Gio, GLib, GObject, Gtk, Pango

EMPTY_TEXT = "You'll see your clipboard history here once you've copied something."
PREVIEW_CHARS = 400   # never lay out megabytes of text in a 3-line label
THUMB_HEIGHT = 120
EMPTY_GROUP_TEXT = "Nothing in this group yet. Use ⋯ on an item and choose a group."


class ClipRow(Gtk.ListBoxRow):
    def __init__(self, window, item):
        super().__init__()
        self.window = window
        self.item = item
        self.add_css_class("clip")
        box = Gtk.Box(spacing=8)
        self.set_child(box)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        if item.kind == "text":
            label = Gtk.Label(label=item.text[:PREVIEW_CHARS], xalign=0, yalign=0,
                              wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=3,
                              ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                              hexpand=True)
            content.append(label)
        else:
            self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True,
                                       hexpand=True, halign=Gtk.Align.START)
            self.picture.set_size_request(-1, THUMB_HEIGHT)
            content.append(self.picture)
            window.load_texture(item.sha, self.picture)
        self.group_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.group_label.add_css_class("group-chip")
        content.append(self.group_label)
        box.append(content)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START)
        self.pin_icon = Gtk.Image(icon_name="view-pin-symbolic", visible=item.pinned)
        self.pin_icon.add_css_class("pin-indicator")

        self.pin_btn = Gtk.Button(icon_name="view-pin-symbolic")
        self.pin_btn.add_css_class("flat")
        self.pin_btn.connect("clicked", lambda *_: window.toggle_pin(self.item))
        delete_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete")
        delete_btn.add_css_class("flat")
        delete_btn.connect("clicked", lambda *_: window.delete(self.item))
        actions = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER)
        actions.append(self.pin_btn)
        actions.append(delete_btn)

        # Group menu: rebuilt each time the popover opens, so it shows current groups.
        self.group_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        self.new_group = Gtk.Button(label="New group…", halign=Gtk.Align.FILL)
        self.new_group.add_css_class("flat")
        self.new_group.get_child().set_xalign(0)
        self.new_group.connect("clicked", self._on_new_group)
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        menu.add_css_class("item-menu")
        menu.append(actions)
        menu.append(Gtk.Separator())
        heading = Gtk.Label(label="Add to group", xalign=0)
        heading.add_css_class("menu-heading")
        menu.append(heading)
        menu.append(self.group_box)
        menu.append(self.new_group)

        self.popover = Gtk.Popover(child=menu)
        self.popover.connect("notify::visible", window.on_popover_visible)
        self.popover.connect("notify::visible", self._on_popover_visible)
        more = Gtk.MenuButton(icon_name="view-more-horizontal-symbolic", popover=self.popover,
                              tooltip_text="See more", always_show_arrow=False)
        more.add_css_class("flat")
        more.add_css_class("more")
        side.append(more)
        side.append(self.pin_icon)
        box.append(side)
        self.sync()

        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda *_: Gdk.ContentProvider.new_for_value(self.item.id))
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-end", lambda *_: window.set_dragging(False))
        self.add_controller(drag)

    def _on_drag_begin(self, source, _drag):
        source.set_icon(Gtk.WidgetPaintable.new(self), 20, 20)
        self.window.set_dragging(True)

    def sync(self):
        self.pin_icon.set_visible(self.item.pinned)
        self.pin_btn.set_tooltip_text("Unpin" if self.item.pinned else "Pin")
        self.group_label.set_label(self.item.group)
        self.group_label.set_visible(bool(self.item.group))

    def _on_popover_visible(self, popover, _pspec):
        if not popover.get_visible():
            return
        while child := self.group_box.get_first_child():
            self.group_box.remove(child)
        names = list(self.window.store.groups) + ([""] if self.item.group else [])
        for name in names:
            current = bool(name) and name == self.item.group
            btn = Gtk.Button(label=("✓  " if current else "") + (name or "Remove from group"),
                             halign=Gtk.Align.FILL)
            btn.add_css_class("flat")
            btn.get_child().set_xalign(0)
            btn.connect("clicked", lambda _b, n=name: self.window.set_item_group(self.item, n))
            self.group_box.append(btn)

    def _on_new_group(self, _button):
        self.popover.popdown()
        self.window.ask_group_name(self.item.id)


class ClipboardWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Clipboard", decorated=False,
                         resizable=False, default_width=360, default_height=460,
                         hide_on_close=True)
        self.app = app
        self.store = app.store
        self.add_css_class("winclip")
        self.rows = {}        # item id -> ClipRow
        self.textures = {}    # sha -> Gdk.Texture (decoded once)
        self._open_popovers = 0
        self.current_group = None   # None = "All" tab
        self._dragging = False
        self._pending_item = None   # item dropped on "+", waiting for a group name

        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(os.path.dirname(__file__), "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.add_css_class("panel")
        self.set_child(panel)

        header = Gtk.Box()
        header.add_css_class("header")
        title = Gtk.Label(label="Clipboard", xalign=0, hexpand=True)
        title.add_css_class("title")
        self.clear_btn = Gtk.Button(label="Clear all")
        self.clear_btn.add_css_class("flat")
        self.clear_btn.connect("clicked", lambda *_: self.store.clear_unpinned())
        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic", tooltip_text="Settings")
        settings_btn.add_css_class("flat")
        settings_btn.connect("clicked", self._open_settings)
        header.append(title)
        header.append(self.clear_btn)
        header.append(settings_btn)
        panel.append(header)

        self.tabs_box = Gtk.Box(spacing=6)
        tabs_scroll = Gtk.ScrolledWindow(child=self.tabs_box, hexpand=True,
                                         vscrollbar_policy=Gtk.PolicyType.NEVER,
                                         hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        self.add_tab = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New group",
                                  can_focus=False, valign=Gtk.Align.CENTER)
        self.add_tab.add_css_class("tab")
        self.add_tab.connect("clicked", lambda *_: self.ask_group_name(None))
        self.add_tab.add_controller(self._drop_target(self.ask_group_name))
        tab_strip = Gtk.Box(spacing=6)
        tab_strip.append(tabs_scroll)
        tab_strip.append(self.add_tab)
        # Naming happens inline (not in a popover): keyboard focus stays in this window.
        self.name_entry = Gtk.Entry(placeholder_text="New group name · Enter to save, Esc to cancel",
                                    hexpand=True)
        self.name_entry.connect("activate", self._on_group_name)
        self.tabs = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                              transition_duration=120)
        self.tabs.add_css_class("tabs")
        self.tabs.add_named(tab_strip, "tabs")
        self.tabs.add_named(self.name_entry, "name")
        panel.append(self.tabs)

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE,
                                activate_on_single_click=True)
        self.list.add_css_class("clips")
        self.list.set_filter_func(
            lambda row: self.current_group is None or row.item.group == self.current_group)
        self.list.connect("row-activated", lambda _l, row: self.app.paste(row.item))
        self.scroller = Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.empty = empty = Gtk.Label(label=EMPTY_TEXT, wrap=True, justify=Gtk.Justification.CENTER,
                          valign=Gtk.Align.CENTER, max_width_chars=30)
        empty.add_css_class("empty")
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.scroller, "list")
        self.stack.add_named(empty, "empty")
        panel.append(self.stack)

        for item in self.store.items:
            self._insert_row(item, -1)
        self._rebuild_tabs()
        self._sync_empty()
        self.store.connect(self._on_store_event)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.connect("notify::is-active", self._on_active_changed)

    def _open_settings(self, *_):
        self.hide()
        Gio.Subprocess.new([sys.executable, "-m", "winclip", "settings"], Gio.SubprocessFlags.NONE)

    # -- show / hide ----------------------------------------------------------
    def toggle(self):
        if self.get_visible():
            self.hide()
            return
        if self.tabs.get_visible_child_name() == "name":
            self._end_naming()
        if self.current_group not in self.store.groups:
            self._select_tab(None)
        first = self._first_visible_row()
        if first:
            self.list.select_row(first)
            first.grab_focus()
        self.scroller.get_vadjustment().set_value(0)
        self.present()

    def on_popover_visible(self, popover, _pspec):
        self._open_popovers += 1 if popover.get_visible() else -1

    def _on_active_changed(self, *_):
        if (not self.is_active() and self._open_popovers <= 0 and not self._dragging
                and self.get_visible()):
            self.hide()

    def _on_key(self, _ctl, keyval, _code, state):
        if self._open_popovers > 0:
            return False
        if self.tabs.get_visible_child_name() == "name":
            if keyval == Gdk.KEY_Escape:
                self._end_naming()
                return True
            return False
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.store.groups:
            tabs = [None] + self.store.groups
            step = 1 if keyval == Gdk.KEY_Right else -1
            self._select_tab(tabs[(tabs.index(self.current_group) + step) % len(tabs)])
            return True
        row = self.list.get_selected_row()
        if row is None:
            return False
        if keyval == Gdk.KEY_Delete:
            self.delete(row.item)
            return True
        if keyval in (Gdk.KEY_p, Gdk.KEY_P) and not state & Gdk.ModifierType.CONTROL_MASK:
            self.toggle_pin(row.item)
            return True
        return False

    # -- row actions ----------------------------------------------------------
    def toggle_pin(self, item):
        self._close_popover(item)
        self.store.toggle_pin(item.id)

    def delete(self, item):
        self._close_popover(item)
        row = self.rows.get(item.id)
        next_row = None
        if row:
            idx = row.get_index()
            next_row = self.list.get_row_at_index(idx + 1) or self.list.get_row_at_index(idx - 1)
        self.store.delete(item.id)
        if next_row:
            self.list.select_row(next_row)
            next_row.grab_focus()

    def set_item_group(self, item, name):
        self._close_popover(item)
        self.store.set_group(item.id, name)

    def _close_popover(self, item):
        row = self.rows.get(item.id)
        if row:
            row.popover.popdown()

    # -- incremental model sync -----------------------------------------------
    def _on_store_event(self, event, item, index):
        if event == "insert":
            row = self.rows.get(item.id)
            if row:
                self.list.remove(row)   # move: keep the widget (and its texture)
                self.list.insert(row, index)
            else:
                self._insert_row(item, index)
        elif event == "remove":
            row = self.rows.pop(item.id, None)
            if row:
                self.list.remove(row)
            if item.kind == "image" and not any(i.sha == item.sha for i in self.store.items):
                self.textures.pop(item.sha, None)
        elif event == "update":
            row = self.rows.get(item.id)
            if row:
                row.sync()
                row.changed()   # group may have changed: re-run the tab filter
        elif event == "groups":
            if index and self.current_group == index[0]:   # renamed the open tab: follow it
                self.current_group = index[1]
            if self.current_group not in self.store.groups:
                self.current_group = None
                self.list.invalidate_filter()
            self._rebuild_tabs()
        self._sync_empty()

    # -- group tabs -----------------------------------------------------------
    def _rebuild_tabs(self):
        while child := self.tabs_box.get_first_child():
            self.tabs_box.remove(child)
        self.tab_buttons = {}
        first = None
        for name in [None] + self.store.groups:
            btn = Gtk.ToggleButton(label=name or "All", active=name == self.current_group,
                                   can_focus=False)
            btn.add_css_class("tab")
            if first:
                btn.set_group(first)
            first = first or btn
            btn.connect("toggled", lambda b, n=name: b.get_active() and self._select_tab(n))
            btn.add_controller(self._drop_target(
                lambda item_id, n=name: self.store.set_group(item_id, n or "") is not None))
            self.tabs_box.append(btn)
            self.tab_buttons[name] = btn
        self._sync_tabs_visible()

    def _sync_tabs_visible(self):
        naming = self.tabs.get_visible_child_name() == "name"
        self.tabs.set_visible(bool(self.store.groups) or self._dragging or naming)

    # -- drag and drop: drag a card onto a tab to group it ---------------------
    def set_dragging(self, dragging):
        self._dragging = dragging
        self._sync_tabs_visible()

    @staticmethod
    def _drop_target(on_drop):
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        target.connect("drop", lambda _t, item_id, _x, _y: bool(on_drop(item_id)))
        return target

    def ask_group_name(self, item_id):
        """Show the inline name box; the new group gets `item_id` (if any) once named."""
        self._pending_item = item_id
        self.name_entry.set_text("")
        self.tabs.set_visible_child_name("name")
        self.tabs.set_visible(True)
        self.name_entry.grab_focus()
        return True

    def _on_group_name(self, entry):
        name = self.store.add_group(entry.get_text())
        if name and self._pending_item:
            self.store.set_group(self._pending_item, name)
        self._end_naming()

    def _end_naming(self):
        self._pending_item = None
        self.tabs.set_visible_child_name("tabs")
        self._sync_tabs_visible()
        row = self.list.get_selected_row() or self._first_visible_row()
        if row:
            row.grab_focus()

    def _select_tab(self, name):
        if name != self.current_group:
            self.current_group = name
            self.list.invalidate_filter()
            self._sync_empty()
        btn = self.tab_buttons.get(name)
        if btn and not btn.get_active():
            btn.set_active(True)
        row = self._first_visible_row()
        if row and self.get_visible():
            self.list.select_row(row)
            row.grab_focus()

    def _first_visible_row(self):
        i = 0
        while row := self.list.get_row_at_index(i):
            if self.current_group is None or row.item.group == self.current_group:
                return row
            i += 1
        return None

    def _insert_row(self, item, index):
        row = ClipRow(self, item)
        self.rows[item.id] = row
        self.list.insert(row, index)

    def _sync_empty(self):
        has_items = self._first_visible_row() is not None
        self.empty.set_label(EMPTY_TEXT if self.current_group is None else EMPTY_GROUP_TEXT)
        self.stack.set_visible_child_name("list" if has_items else "empty")
        self.clear_btn.set_sensitive(any(not i.pinned for i in self.store.items))

    # -- thumbnails: decoded once, off the main thread ------------------------
    def load_texture(self, sha, picture):
        texture = self.textures.get(sha)
        if texture:
            _show_thumb(picture, texture)
            return

        def work():
            data = self.store.image_bytes(sha)
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)) if data else None
            except GLib.Error:
                tex = None
            GLib.idle_add(done, tex)

        def done(tex):
            if tex:
                self.textures[sha] = tex
                _show_thumb(picture, tex)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()


THUMB_MAX_WIDTH = 250  # card content width


def _show_thumb(picture, tex):
    # Size the picture to the scaled image so there's no empty band around it.
    w, h = tex.get_width(), tex.get_height()
    picture.set_size_request(-1, max(1, int(min(THUMB_HEIGHT, h, h * THUMB_MAX_WIDTH / w))))
    picture.set_paintable(tex)
