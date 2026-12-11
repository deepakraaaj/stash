"""wlroots/KDE Wayland: wl-clipboard for watching/copying, wtype or ydotool for pasting."""
import shutil

from gi.repository import Gio, GLib

TEXT_MIMES = ("text/plain;charset=utf-8", "UTF8_STRING", "text/plain", "TEXT", "STRING")
PASSWORD_HINT = "x-kde-passwordManagerHint"


def _run(argv, callback, stdin=None):
    flags = Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_SILENCE
    if stdin is not None:
        flags |= Gio.SubprocessFlags.STDIN_PIPE
    try:
        proc = Gio.Subprocess.new(argv, flags)
    except GLib.Error as e:
        print(f"winclip: {argv[0]}: {e.message}")
        return

    def done(p, res):
        try:
            ok, out, _ = p.communicate_finish(res)
        except GLib.Error:
            return
        if callback:
            callback(out.get_data() if out else b"")
    proc.communicate_async(GLib.Bytes.new(stdin) if stdin is not None else None, None, done)


class WlrootsBackend:
    def __init__(self, app):
        self.app = app
        self.watch = None

    def start(self):
        if not shutil.which("wl-paste"):
            print("winclip: wl-paste not found (install wl-clipboard); history disabled")
            return
        # `wl-paste --watch echo` prints a line on every clipboard change.
        self.watch = Gio.Subprocess.new(["wl-paste", "--watch", "echo"],
                                        Gio.SubprocessFlags.STDOUT_PIPE)
        self.lines = Gio.DataInputStream.new(self.watch.get_stdout_pipe())
        self._read_line()

    def _read_line(self):
        self.lines.read_line_async(GLib.PRIORITY_DEFAULT, None, self._on_line)

    def _on_line(self, stream, res):
        try:
            line, _ = stream.read_line_finish_utf8(res)
        except GLib.Error:
            return
        if line is None:
            return  # watcher exited
        _run(["wl-paste", "-l"], self._on_types)
        self._read_line()

    def _on_types(self, out):
        types = out.decode("utf-8", "replace").split()
        if PASSWORD_HINT in types:
            return
        text = next((t for t in TEXT_MIMES if t in types), None)
        if text:
            _run(["wl-paste", "-n", "-t", text],
                 lambda d: self.app.store.add_text(d.decode("utf-8", "replace")))
        elif "image/png" in types:
            _run(["wl-paste", "-t", "image/png"], self.app.store.add_image)

    def paste(self, item, data, window):
        window.hide()
        if item.kind == "text":
            argv, payload = ["wl-copy", "--type", "text/plain;charset=utf-8"], item.text.encode()
        else:
            argv, payload = ["wl-copy", "--type", "image/png"], data
        _run(argv, lambda _: GLib.timeout_add(150, self._keystroke), stdin=payload)

    def _keystroke(self):
        if shutil.which("wtype"):
            _run(["wtype", "-M", "ctrl", "v", "-m", "ctrl"], None)
        elif shutil.which("ydotool"):
            _run(["ydotool", "key", "29:1", "47:1", "47:0", "29:0"], None)
        return GLib.SOURCE_REMOVE

    def stop(self):
        if self.watch:
            self.watch.force_exit()
