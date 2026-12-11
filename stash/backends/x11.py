"""X11: Gdk clipboard "changed" for watching, xdotool for pasting."""
import shutil

from gi.repository import Gdk, GLib, GObject

from . import set_gdk_clipboard

PASSWORD_HINT = "x-kde-passwordManagerHint"


class X11Backend:
    def __init__(self, app):
        self.app = app

    def start(self):
        self.clipboard = Gdk.Display.get_default().get_clipboard()
        self.clipboard.connect("changed", self._on_changed)
        self._on_changed(self.clipboard)

    def _on_changed(self, cb):
        formats = cb.get_formats()
        if formats.contain_mime_type(PASSWORD_HINT):
            return
        if formats.contain_gtype(GObject.TYPE_STRING):
            cb.read_text_async(None, self._on_text)
        elif formats.contain_gtype(Gdk.Texture):
            cb.read_texture_async(None, self._on_texture)

    def _on_text(self, cb, res):
        try:
            text = cb.read_text_finish(res)
        except GLib.Error:
            return
        if text:
            self.app.store.add_text(text)

    def _on_texture(self, cb, res):
        try:
            texture = cb.read_texture_finish(res)
        except GLib.Error:
            return
        if texture:
            self.app.store.add_image(texture.save_to_png_bytes().get_data())

    def paste(self, item, data, window):
        set_gdk_clipboard(window, item, data)
        window.hide()
        if shutil.which("xdotool"):
            GLib.timeout_add(150, self._keystroke)

    def _keystroke(self):
        GLib.spawn_async(["xdotool", "key", "--clearmodifiers", "ctrl+v"],
                         flags=GLib.SpawnFlags.SEARCH_PATH)
        return GLib.SOURCE_REMOVE
