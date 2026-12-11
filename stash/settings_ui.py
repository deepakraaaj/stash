"""Stash Settings window. Its own application id (so GNOME shows it as "Stash Settings" and
the extension doesn't treat it as the popup), but normally hosted inside the running Stash
daemon: GTK is already warm there, so it opens instantly. `stash settings` and the app-grid
launcher just activate that instance over D-Bus. Every change is saved immediately; the daemon
watches the settings file."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib, Gtk  # noqa: E402

from . import settings  # noqa: E402

APP_ID = "io.github.deepakraaaj.Stash.Settings"
DAEMON_ID = "io.github.deepakraaaj.Stash"

MAX_ITEMS_LABELS = ["10", "25", "50", "100", "500", "Unlimited"]
AUTO_DELETE_LABELS = ["Never", "After 1 hour", "After 1 day", "After 7 days", "After 30 days"]


class SettingsApp(Adw.Application):
    def __init__(self, hosted=False):
        super().__init__(application_id=APP_ID)
        self.hosted = hosted   # inside the daemon: keep the window around for instant reopen
        self.window = None

    def prepare(self):
        """Build the window ahead of time (hidden) so the first open is instant."""
        if self.window is None:
            self.window = SettingsWindow(self)

    def do_activate(self):
        self.show_window(None)

    def show_window(self, activation_token):
        if self.window is None:
            self.prepare()
        else:
            self.window.refresh()
        if activation_token:
            self.window.set_startup_id(activation_token)  # Wayland: lets GNOME raise it
        self.window.present()


class SettingsWindow(Adw.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Stash Settings",
                         default_width=480, default_height=620, hide_on_close=app.hosted)
        self.values = settings.load()

        page = Adw.PreferencesPage()

        history = Adw.PreferencesGroup(
            title="History", description="Pinned items are never deleted automatically.")
        history.add(self._switch(
            "clear_on_restart", "Clear history on restart",
            "When the computer restarts, keep only pinned items"))
        history.add(self._combo(
            "auto_delete_after", "Auto-delete items", "Remove unpinned items after a while",
            AUTO_DELETE_LABELS, settings.AUTO_DELETE_CHOICES))
        history.add(self._combo(
            "max_items", "Items to keep", "Oldest unpinned items are removed beyond this",
            MAX_ITEMS_LABELS, settings.MAX_ITEMS_CHOICES))
        page.add(history)

        self.groups = Adw.PreferencesGroup(
            title="Groups",
            description="Sort pinned items into groups. They show as tabs in the clipboard "
                        "popup: drag an item onto a tab, or use ⋯ › Add to group.")
        self.group_rows = []
        self.new_group = Adw.EntryRow(title="New group", show_apply_button=True)
        self.new_group.connect("apply", self._on_add_group)
        self.groups.add(self.new_group)
        page.add(self.groups)
        self._refresh_groups()

        content = Adw.PreferencesGroup(title="What to save")
        content.add(self._switch(
            "store_images", "Save images", "Keep copied images and screenshots in the history"))
        page.add(content)

        data = Adw.PreferencesGroup(title="Data")
        if hasattr(Adw, "ButtonRow"):  # libadwaita 1.6+
            clear = Adw.ButtonRow(title="Clear history now")
            clear.add_css_class("destructive-action")
        else:  # libadwaita 1.5 (Ubuntu 24.04)
            clear = Adw.ActionRow(title="Clear history now", activatable=True)
            clear.add_css_class("error")
        clear.connect("activated", self._on_clear)
        data.add(clear)
        page.add(data)

        about = Adw.PreferencesGroup()
        about.add(Adw.ActionRow(title="Open clipboard history", subtitle="Super + V"))
        page.add(about)

        self.toasts = Adw.ToastOverlay(child=page)
        view = Adw.ToolbarView(content=self.toasts)
        view.add_top_bar(Adw.HeaderBar())
        self.set_content(view)

    def _switch(self, key, title, subtitle):
        row = Adw.SwitchRow(title=title, subtitle=subtitle, active=self.values[key])
        row.connect("notify::active", lambda r, _p: self._set(key, r.get_active()))
        return row

    def _combo(self, key, title, subtitle, labels, choices):
        row = Adw.ComboRow(title=title, subtitle=subtitle, model=Gtk.StringList.new(labels))
        value = self.values[key]
        row.set_selected(choices.index(value) if value in choices else 0)
        row.connect("notify::selected", lambda r, _p: self._set(key, choices[r.get_selected()]))
        return row

    def _set(self, key, value):
        self.values[key] = value
        try:
            settings.save(self.values)
        except OSError as e:
            self.toasts.add_toast(Adw.Toast(title=f"Could not save settings: {e.strerror}"))

    # -- groups (owned by the running Stash service) -------------------------
    def _daemon(self, method, args, callback=None):
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)

        def done(conn, result):
            try:
                reply = conn.call_finish(result)
            except GLib.Error:
                self.toasts.add_toast(Adw.Toast(title="Stash isn't running"))
                return
            if callback:
                callback(reply)

        bus.call(DAEMON_ID, "/io/github/deepakraaaj/Stash", DAEMON_ID, method, args, None,
                 Gio.DBusCallFlags.NONE, 2000, None, done)

    def refresh(self):
        self._refresh_groups()

    def _refresh_groups(self, *_):
        self._daemon("GetGroups", None, lambda reply: self._show_groups(reply.unpack()[0]))

    def _show_groups(self, names):
        for row in self.group_rows:
            self.groups.remove(row)
        self.group_rows = []
        for name in names:
            row = Adw.EntryRow(title="Group name", text=name, show_apply_button=True)
            row.connect("apply", lambda r, old=name: self._daemon(
                "RenameGroup", GLib.Variant("(ss)", (old, r.get_text())), self._refresh_groups))
            delete = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete group",
                                valign=Gtk.Align.CENTER)
            delete.add_css_class("flat")
            delete.connect("clicked", lambda _b, n=name: self._daemon(
                "DeleteGroup", GLib.Variant("(s)", (n,)), self._refresh_groups))
            row.add_suffix(delete)
            self.groups.remove(self.new_group)
            self.groups.add(row)
            self.groups.add(self.new_group)
            self.group_rows.append(row)

    def _on_add_group(self, row):
        name = row.get_text().strip()
        if name:
            row.set_text("")
            self._daemon("AddGroup", GLib.Variant("(s)", (name,)), self._refresh_groups)

    def _on_clear(self, _row):
        dialog = Adw.AlertDialog(heading="Clear clipboard history?",
                                 body="All unpinned items will be deleted. Pinned items are kept.")
        dialog.add_response("cancel", "Cancel")
        dialog.add_response("clear", "Clear")
        dialog.set_response_appearance("clear", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.connect("response", self._on_clear_response)
        dialog.present(self)

    def _on_clear_response(self, _dialog, response):
        if response != "clear":
            return
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
        bus.call(DAEMON_ID, "/io/github/deepakraaaj/Stash", "org.gtk.Actions", "Activate",
                 GLib.Variant("(sava{sv})", ("clear", [], {})), None,
                 Gio.DBusCallFlags.NONE, 2000, None, self._on_cleared)

    def _on_cleared(self, bus, result):
        try:
            bus.call_finish(result)
            self.toasts.add_toast(Adw.Toast(title="History cleared"))
        except GLib.Error:
            self.toasts.add_toast(Adw.Toast(title="Stash isn't running"))
