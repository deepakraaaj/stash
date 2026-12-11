"""Backend selection: GNOME Wayland -> gnome, other Wayland -> wlroots, X11 -> x11."""
import os


def create(app):
    session = os.environ.get("XDG_SESSION_TYPE", "").lower()
    desktop = os.environ.get("XDG_CURRENT_DESKTOP", "").upper()
    if session == "wayland" or os.environ.get("WAYLAND_DISPLAY"):
        if "GNOME" in desktop:
            from .gnome import GnomeBackend
            return GnomeBackend(app)
        from .wlroots import WlrootsBackend
        return WlrootsBackend(app)
    from .x11 import X11Backend
    return X11Backend(app)


def set_gdk_clipboard(window, item, data):
    """Put the item on the Gdk clipboard (text or PNG bytes)."""
    from gi.repository import Gdk, GLib
    if item.kind == "text":
        provider = Gdk.ContentProvider.new_for_bytes(
            "text/plain;charset=utf-8", GLib.Bytes.new(item.text.encode("utf-8")))
        provider = Gdk.ContentProvider.new_union([
            provider, Gdk.ContentProvider.new_for_value(item.text)])
    else:
        provider = Gdk.ContentProvider.new_for_bytes("image/png", GLib.Bytes.new(data))
    window.get_clipboard().set_content(provider)
