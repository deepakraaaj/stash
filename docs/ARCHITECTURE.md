# Stash — Windows-style (Win+V) clipboard history for Linux

Goal: press **Super+V**, a Windows 11–style clipboard panel pops up near the mouse pointer,
pick an item (click / Enter) and it is pasted straight into the app you were in. Instant, never misses a copy.

Target first: Ubuntu 26.04, GNOME 50, Wayland, Python 3.14, GTK 4 + libadwaita 1.9 (PyGObject).
Also must work (best-effort) on X11 sessions and wlroots/KDE Wayland.

## Layout
```
stash/                      Python package (the app; runs as a resident daemon)
  __main__.py                 `python3 -m stash [daemon|toggle|quit]` (default: daemon)
  app.py                      Adw.Application id io.github.deepakraaaj.Stash, D-Bus service, backend selection
  store.py                    history model + persistence
  ui.py                       the popup window (Windows 11 look)
  style.css
  backends/__init__.py        pick backend: GNOME Wayland -> gnome, wlroots/KDE Wayland -> wlroots, X11 -> x11
  backends/gnome.py           talks to the GNOME extension over D-Bus
  backends/wlroots.py         wl-paste --watch + wtype/ydotool
  backends/x11.py             Gdk clipboard "changed" + xdotool
gnome-extension/stash@deepakraaaj.github.io/
  metadata.json  extension.js  schemas/org.gnome.shell.extensions.stash.gschema.xml
bin/stash                   launcher script
install.sh  uninstall.sh  README.md
```

## D-Bus contract (session bus)

### Daemon (Python) — owns `io.github.deepakraaaj.Stash`, object `/io/github/deepakraaaj/Stash`
Interface `io.github.deepakraaaj.Stash` (register in `do_dbus_register`, alongside Gtk's own interfaces):
| Method | Args | Meaning |
|---|---|---|
| `Toggle()` | – | show popup if hidden, hide if shown |
| `AddText(s text)` | – | new clipboard text was copied |
| `AddImage(ay data, s mime)` | – | new clipboard image (data is PNG bytes, mime `image/png`) |

The daemon is D-Bus-activatable: `~/.local/share/dbus-1/services/io.github.deepakraaaj.Stash.service`
(Exec = launcher), so calling it when not running starts it.

### GNOME extension — exports on the session bus (via `Gio.DBusExportedObject`, inside gnome-shell's
connection, i.e. reachable at bus name `org.gnome.Shell`) object `/io/github/deepakraaaj/Stash/Shell`
Interface `io.github.deepakraaaj.Stash.Shell`:
| Method | Args | Meaning |
|---|---|---|
| `PasteText(s text)` | – | put text on CLIPBOARD, wait for the Stash window to lose focus / close (max 400 ms), then synthesize paste in the now-focused window |
| `PasteImage(ay data, s mime)` | – | same with image content |

Paste keystroke: Ctrl+V, except Ctrl+Shift+V when focused window's wm_class looks like a terminal
(gnome-terminal, ptyxis, kgx/console, kitty, alacritty, foot, wezterm, konsole, terminator, tilix, xterm, ghostty).

## Behaviour (mirrors Windows 11)
- Max 25 unpinned items (oldest unpinned dropped); pinned items never dropped, stay where they are in order.
- Re-copying an existing item (same content hash) moves it to the top instead of duplicating.
- Text items > 1 MB are ignored. Empty/whitespace-only text ignored.
- Items from password managers are ignored (GNOME ext: skip when offered mimetypes contain
  `x-kde-passwordManagerHint`).
- Persisted to `~/.local/share/stash/` (`history.json` + `images/<sha256>.png`), dir mode 0700, files 0600.
- Popup: ~360×460, no titlebar, rounded 8px, follows system light/dark. Header "Clipboard" + "Clear all"
  (clears unpinned only). Cards: text preview (max 3 lines, ellipsized, monospace not needed) or image
  thumbnail (max ~120px tall). Each card has a "⋯" button revealing pin/unpin and delete. Pinned card shows a pin icon.
- Keyboard: popup opens with the newest item selected; Up/Down move, Enter pastes, Delete removes,
  P toggles pin, Esc closes. Closes on focus loss. Click on card pastes.
- Empty state: centered "You'll see your clipboard history here once you've copied something."
- Positioning: on GNOME the extension moves the window (wm_class / app id `io.github.deepakraaaj.Stash`) when it
  appears so its top-left sits at the pointer, clamped inside the monitor work area. Elsewhere: whatever the WM does.

## Keybinding
GNOME: extension binds Super+V (`Main.wm.addKeybinding`, setting `toggle-shortcut` in its schema) and calls
daemon `Toggle()`. Installer removes `<Super>v` from `org.gnome.shell.keybindings toggle-message-tray`
(keeps `<Super>m`); uninstaller restores it.
Other desktops: user binds `stash toggle` in their DE settings (README).
