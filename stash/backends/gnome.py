"""GNOME Wayland: the extension feeds AddText/AddImage and performs the paste."""
from gi.repository import Gio, GLib

from . import set_gdk_clipboard


class GnomeBackend:
    def __init__(self, app):
        self.app = app

    def start(self):
        pass  # clipboard changes arrive from the extension over D-Bus

    def paste(self, item, data, window):
        # Set our own clipboard while still focused: if the shell call fails the
        # item is at least ready for a manual Ctrl+V.
        set_gdk_clipboard(window, item, data)
        window.hide()
        if item.kind == "text":
            method, args = "PasteText", GLib.Variant("(s)", (item.text,))
        else:
            method = "PasteImage"
            args = GLib.Variant.new_tuple(
                GLib.Variant.new_from_bytes(GLib.VariantType("ay"), GLib.Bytes.new(data), True),
                GLib.Variant("s", "image/png"))
        self.app.get_dbus_connection().call(
            "org.gnome.Shell", "/io/github/deepakraaaj/Stash/Shell", "io.github.deepakraaaj.Stash.Shell",
            method, args, None, Gio.DBusCallFlags.NO_AUTO_START, 2000, None, self._done)

    def _done(self, conn, result):
        try:
            conn.call_finish(result)
        except GLib.Error as e:
            print(f"stash: shell paste failed ({e.message}); item left on clipboard")
