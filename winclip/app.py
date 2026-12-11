"""Resident Adw.Application: D-Bus service, store, backend and the (reused) popup window."""
import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gio, GLib  # noqa: E402

from . import backends  # noqa: E402
from .store import Store  # noqa: E402

APP_ID = "com.kritilabs.WinClip"
OBJECT_PATH = "/com/kritilabs/WinClip"
SAVE_DELAY_MS = 400

INTROSPECTION = """
<node>
  <interface name="com.kritilabs.WinClip">
    <method name="Toggle"/>
    <method name="AddText"><arg type="s" name="text" direction="in"/></method>
    <method name="AddImage">
      <arg type="ay" name="data" direction="in"/>
      <arg type="s" name="mime" direction="in"/>
    </method>
  </interface>
</node>
"""


class WinClipApp(Adw.Application):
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
        elif method == "AddImage":
            data = params.get_child_value(0).get_data_as_bytes().get_data()
            self.store.add_image(data)
        invocation.return_value(None)

    # -- lifecycle ------------------------------------------------------------
    def do_startup(self):
        Adw.Application.do_startup(self)
        self.hold()
        from .ui import ClipboardWindow  # GTK must be initialised first

        quit_action = Gio.SimpleAction.new("quit", None)
        quit_action.connect("activate", lambda *a: self.quit())
        self.add_action(quit_action)

        self.store = Store()
        self.store.load()
        self.store.connect(self._on_store_changed)
        self.window = ClipboardWindow(self)
        # Realize (surface, CSS, fonts) while idle so the first Toggle is as fast as later ones.
        GLib.idle_add(lambda: self.window.realize() or GLib.SOURCE_REMOVE)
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

    # -- persistence (debounced) ----------------------------------------------
    def _on_store_changed(self, *_):
        if not self._save_source:
            self._save_source = GLib.timeout_add(SAVE_DELAY_MS, self._save)

    def _save(self):
        self._save_source = 0
        try:
            self.store.save()
        except OSError as e:
            print(f"winclip: could not save history: {e}")
        return GLib.SOURCE_REMOVE

    # -- actions from the UI --------------------------------------------------
    def paste(self, item):
        data = self.store.image_bytes(item.sha) if item.kind == "image" else None
        if item.kind == "image" and data is None:
            return
        self.backend.paste(item, data, self.window)
