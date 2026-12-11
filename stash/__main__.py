"""python3 -m stash [daemon|toggle|settings|quit]"""
import sys

APP_ID = "io.github.deepakraaaj.Stash"
OBJECT_PATH = "/io/github/deepakraaaj/Stash"


def _call(iface, method, args, autostart):
    # Gio only: no GTK import, so `stash toggle` returns fast.
    from gi.repository import Gio, GLib
    flags = Gio.DBusCallFlags.NONE if autostart else Gio.DBusCallFlags.NO_AUTO_START
    try:
        Gio.bus_get_sync(Gio.BusType.SESSION).call_sync(
            APP_ID, OBJECT_PATH, iface, method, args, None, flags, 5000, None)
    except GLib.Error as e:
        print(f"stash: {method} failed: {e.message}", file=sys.stderr)
        return 1
    return 0


def main(argv):
    cmd = argv[1] if len(argv) > 1 else "daemon"
    if cmd == "toggle":
        return _call(APP_ID, "Toggle", None, autostart=True)
    if cmd == "quit":
        from gi.repository import GLib
        return _call("org.gtk.Actions", "Activate",
                     GLib.Variant("(sava{sv})", ("quit", [], {})), autostart=False)
    if cmd == "settings":
        from .settings_ui import SettingsApp
        return SettingsApp().run(argv[:1])
    if cmd == "daemon":
        from .app import StashApp
        return StashApp().run(argv[:1])
    print("usage: stash [daemon|toggle|settings|quit]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
