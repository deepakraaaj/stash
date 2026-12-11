"""Resident Adw.Application: D-Bus service, store, backend and the (reused) popup window."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib  # noqa: E402

import time  # noqa: E402

from . import backends, settings  # noqa: E402
from .store import Store  # noqa: E402

APP_ID = "io.github.deepakraaaj.Stash"
OBJECT_PATH = "/io/github/deepakraaaj/Stash"
SAVE_DELAY_MS = 400
PRUNE_INTERVAL_S = 60

INTROSPECTION = """
<node>
  <interface name="io.github.deepakraaaj.Stash">
    <method name="Toggle"/>
    <method name="AddText"><arg type="s" name="text" direction="in"/></method>
    <method name="AddImage">
      <arg type="ay" name="data" direction="in"/>
      <arg type="s" name="mime" direction="in"/>
    </method>
    <method name="GetGroups"><arg type="as" name="groups" direction="out"/></method>
    <method name="AddGroup"><arg type="s" name="name" direction="in"/></method>
    <method name="RenameGroup">
      <arg type="s" name="old" direction="in"/>
      <arg type="s" name="new" direction="in"/>
    </method>
    <method name="DeleteGroup"><arg type="s" name="name" direction="in"/></method>
  </interface>
</node>
"""


class StashApp(Adw.Application):
    def __init__(self):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self.store = None
        self.window = None
        self._reg_id = 0
        self._save_source = 0

    # -- D-Bus ----------------------------------------------------------------
    def do_dbus_register(self, connection, object_path):
        if not Adw.Application.do_dbus_register(self, connection, object_path):
            return False
        iface = Gio.DBusNodeInfo.new_for_xml(INTROSPECTION).interfaces[0]
        self._reg_id = connection.register_object(OBJECT_PATH, iface, self._on_method, None, None)
        return True

    def do_dbus_unregister(self, connection, object_path):
        if self._reg_id:
            connection.unregister_object(self._reg_id)
            self._reg_id = 0
        Adw.Application.do_dbus_unregister(self, connection, object_path)

    def _on_method(self, conn, sender, path, iface, method, params, invocation):
        if method == "Toggle":
            self.window.toggle()
        elif method == "AddText":
            self.store.add_text(params.get_child_value(0).get_string())
        elif method == "AddImage" and self.settings["store_images"]:
            data = params.get_child_value(0).get_data_as_bytes().get_data()
            self.store.add_image(data)
        elif method == "GetGroups":
            invocation.return_value(GLib.Variant("(as)", (self.store.groups,)))
            return
        elif method == "AddGroup":
            self.store.add_group(params[0])
        elif method == "RenameGroup":
            self.store.rename_group(params[0], params[1])
        elif method == "DeleteGroup":
            self.store.delete_group(params[0])
        invocation.return_value(None)

    # -- lifecycle ------------------------------------------------------------
    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()
        from .ui import ClipboardWindow  # GTK must be initialised first

        for name, callback in (("quit", lambda *a: self.quit()),
                               ("clear", lambda *a: self.store.clear_unpinned())):
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

        self.settings = settings.load()
        self.store = Store()
        self.store.load()
        self.store.boot_id = settings.current_boot_id()
        new_boot = self.store.saved_boot_id not in (None, self.store.boot_id)
        if new_boot and self.settings["clear_on_restart"]:
            self.store.clear_unpinned()  # like Windows: only pinned items survive a reboot
        self._apply_settings()
        if self.store.saved_boot_id != self.store.boot_id:
            self._save()  # record this boot now, so a later daemon restart doesn't clear again
        self.store.connect(self._on_store_changed)

        # Settings window (separate process) writes the file; pick changes up live.
        settings_file = Gio.File.new_for_path(settings.settings_path())
        self._settings_monitor = settings_file.monitor_file(Gio.FileMonitorFlags.WATCH_MOVES, None)
        self._settings_monitor.connect("changed", self._on_settings_file_changed)
        GLib.timeout_add_seconds(PRUNE_INTERVAL_S, self._prune)
        self.window = ClipboardWindow(self)
        # Realize (surface, CSS) and warm GPU/font/icon caches while idle, so the first
        # Toggle is closer to later ones.
        GLib.idle_add(lambda: self.window.realize() or self.window.warm_up() or GLib.SOURCE_REMOVE)

        # Host the Settings window here: no new process, GTK already warm -> opens instantly.
        self._host_settings()
        # If an older standalone Settings window held the name, take over once it closes.
        Gio.bus_watch_name(Gio.BusType.SESSION, "io.github.deepakraaaj.Stash.Settings",
                           Gio.BusNameWatcherFlags.NONE, None,
                           lambda *_: self.settings_app.get_is_remote() and self._host_settings())
        self.backend = backends.create(self)
        self.backend.start()

    def do_activate(self):
        pass  # resident daemon: the window only appears on Toggle()

    def do_shutdown(self):
        if self._save_source:
            GLib.source_remove(self._save_source)
            self._save()
        if hasattr(self.backend, "stop"):
            self.backend.stop()
        Adw.Application.do_shutdown(self)

    def _host_settings(self):
        from .settings_ui import SettingsApp
        if getattr(self, "settings_app", None):
            self._retired_settings_app = self.settings_app  # keep alive: avoids a GIO warning
        self.settings_app = SettingsApp(hosted=True)
        try:
            self.settings_app.register(None)
        except GLib.Error as e:
            print(f"stash: settings unavailable in-process: {e.message}")
            return
        if not self.settings_app.get_is_remote():
            GLib.idle_add(lambda: self.settings_app.prepare() or GLib.SOURCE_REMOVE)

    # -- settings -------------------------------------------------------------
    def _on_settings_file_changed(self, _monitor, _file, _other, event):
        if event in (Gio.FileMonitorEvent.CHANGES_DONE_HINT, Gio.FileMonitorEvent.CREATED,
                     Gio.FileMonitorEvent.RENAMED, Gio.FileMonitorEvent.MOVED_IN):
            self.settings = settings.load()
            self._apply_settings()

    def _apply_settings(self):
        self.store.set_max_unpinned(self.settings["max_items"])
        self._prune()

    def _prune(self):
        age = self.settings["auto_delete_after"]
        if age:
            self.store.prune_older_than(time.time() - age)
        return GLib.SOURCE_CONTINUE

    # -- persistence (debounced) ----------------------------------------------
    def _on_store_changed(self, *_):
        if not self._save_source:
            self._save_source = GLib.timeout_add(SAVE_DELAY_MS, self._save)

    def _save(self):
        self._save_source = 0
        try:
            self.store.save()
        except OSError as e:
            print(f"stash: could not save history: {e}")
        return GLib.SOURCE_REMOVE

    # -- actions from the UI --------------------------------------------------
    def paste(self, item):
        data = self.store.image_bytes(item.sha) if item.kind == "image" else None
        if item.kind == "image" and data is None:
            return
        self.backend.paste(item, data, self.window)
