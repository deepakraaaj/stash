"""The popup: built once, shown/hidden on Toggle, rows updated incrementally."""
import os
import sys
import threading

from gi.repository import Gdk, Gio, GLib, Gtk, Pango

EMPTY_TEXT = "You'll see your clipboard history here once you've copied something."
PREVIEW_CHARS = 400   # never lay out megabytes of text in a 3-line label
THUMB_HEIGHT = 120


class ClipRow(Gtk.ListBoxRow):
    def __init__(self, window, item):
        super().__init__()
        self.item = item
        self.add_css_class("clip")
        box = Gtk.Box(spacing=8)
        self.set_child(box)

        if item.kind == "text":
            label = Gtk.Label(label=item.text[:PREVIEW_CHARS], xalign=0, yalign=0,
                              wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR, lines=3,
                              ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                              hexpand=True)
            box.append(label)
        else:
            self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True,
                                       hexpand=True, halign=Gtk.Align.START)
            self.picture.set_size_request(-1, THUMB_HEIGHT)
            box.append(self.picture)
            window.load_texture(item.sha, self.picture)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START)
        self.pin_icon = Gtk.Image(icon_name="view-pin-symbolic", visible=item.pinned)
        self.pin_icon.add_css_class("pin-indicator")

        self.pin_btn = Gtk.Button(icon_name="view-pin-symbolic")
        self.pin_btn.add_css_class("flat")
        self.pin_btn.connect("clicked", lambda *_: window.toggle_pin(self.item))
        delete_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete")
        delete_btn.add_css_class("flat")
        delete_btn.connect("clicked", lambda *_: window.delete(self.item))
        actions = Gtk.Box(spacing=2)
        actions.append(self.pin_btn)
        actions.append(delete_btn)

        self.popover = Gtk.Popover(child=actions)
        self.popover.connect("notify::visible", window.on_popover_visible)
        more = Gtk.MenuButton(icon_name="view-more-horizontal-symbolic", popover=self.popover,
                              tooltip_text="See more", always_show_arrow=False)
        more.add_css_class("flat")
        more.add_css_class("more")
        side.append(more)
        side.append(self.pin_icon)
        box.append(side)
        self.sync()

    def sync(self):
        self.pin_icon.set_visible(self.item.pinned)
        self.pin_btn.set_tooltip_text("Unpin" if self.item.pinned else "Pin")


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

        self.list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.SINGLE,
                                activate_on_single_click=True)
        self.list.add_css_class("clips")
        self.list.connect("row-activated", lambda _l, row: self.app.paste(row.item))
        self.scroller = Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        empty = Gtk.Label(label=EMPTY_TEXT, wrap=True, justify=Gtk.Justification.CENTER,
                          valign=Gtk.Align.CENTER, max_width_chars=30)
        empty.add_css_class("empty")
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.scroller, "list")
        self.stack.add_named(empty, "empty")
        panel.append(self.stack)

        for item in self.store.items:
            self._insert_row(item, -1)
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
        first = self.list.get_row_at_index(0)
        if first:
            self.list.select_row(first)
            first.grab_focus()
        self.scroller.get_vadjustment().set_value(0)
        self.present()

    def on_popover_visible(self, popover, _pspec):
        self._open_popovers += 1 if popover.get_visible() else -1

    def _on_active_changed(self, *_):
        if not self.is_active() and self._open_popovers <= 0 and self.get_visible():
            self.hide()

    def _on_key(self, _ctl, keyval, _code, state):
        if self._open_popovers > 0:
            return False
        if keyval == Gdk.KEY_Escape:
            self.hide()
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
        self._sync_empty()

    def _insert_row(self, item, index):
        row = ClipRow(self, item)
        self.rows[item.id] = row
        self.list.insert(row, index)

    def _sync_empty(self):
        has_items = bool(self.store.items)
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
