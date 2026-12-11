# Stash

**Windows-style clipboard history for Linux.** Press <kbd>Super</kbd>+<kbd>V</kbd>, pick something you copied earlier, and it's pasted straight into the app you're using, just like <kbd>Win</kbd>+<kbd>V</kbd> on Windows 11.

<p align="center">
  <img src="docs/screenshot.png" alt="Stash popup showing recent text and image clipboard items" width="360">
</p>

## Features

- **Instant popup**: on screen about 25 ms after you press the shortcut, right at your mouse pointer, even with thousands of items in the history
- **Instant paste**: the item lands in your app about 7 ms after you pick it
- **Pastes for you**: choose an item and it's typed into the window you were in. No extra <kbd>Ctrl</kbd>+<kbd>V</kbd>
- **Text and images**: screenshots and copied images get thumbnails
- **Pin favourites**: pinned items survive *Clear all*, restarts and auto-delete
- **Groups**: sort pinned items into groups like *Work* or *Code*, shown as tabs. Just drag a card onto a tab
- **Drag to reorder**: drag cards up and down to arrange them your way
- **Like Windows, history resets on restart**: only pinned items are kept (you can turn this off)
- **Settings**: choose auto-delete time, how many items to keep (or unlimited), and whether to save images
- **Keyboard friendly**: works without ever touching the mouse
- **Terminal-aware**: pastes with <kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>V</kbd> in terminals
- **Private**: skips items password managers mark as secret, and stores history only on your machine, readable only by you
- **Follows your theme**: light and dark mode, using your system accent colour

## Requirements

- Linux with **GNOME 46 to 50 on Wayland**, e.g. Ubuntu 24.04 or newer (tested on Ubuntu 26.04 with GNOME 50). See [other desktops](#other-desktops) for KDE, Sway, Hyprland and X11.
- Python 3 with GTK 4 and libadwaita bindings:

| Distro | Command |
|---|---|
| Ubuntu / Debian | `sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1` |
| Fedora | `sudo dnf install python3-gobject gtk4 libadwaita` |
| Arch | `sudo pacman -S python-gobject gtk4 libadwaita` |

## Install

Paste this into a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/deepakraaaj/stash/main/get.sh | bash
```

Run the same command again later to update. (Prefer git? `git clone https://github.com/deepakraaaj/stash.git && cd stash && ./install.sh` does the same.)

Then **log out and log back in once.** GNOME on Wayland only loads new extensions at login. Locking the screen or waking from sleep is not enough.

Copy a few things and press <kbd>Super</kbd>+<kbd>V</kbd>.

The installer works per user and needs no `sudo`. It:
- installs the app to `~/.local/lib/stash` and the `stash` command to `~/.local/bin`
- installs and enables a small GNOME Shell extension
- starts Stash at login
- moves GNOME's notification tray shortcut off <kbd>Super</kbd>+<kbd>V</kbd>. It still opens with <kbd>Super</kbd>+<kbd>M</kbd>.

## Usage

| Key | Action |
|---|---|
| <kbd>Super</kbd>+<kbd>V</kbd> | Open / close clipboard history |
| <kbd>↑</kbd> <kbd>↓</kbd> | Move between items |
| <kbd>←</kbd> <kbd>→</kbd> | Switch group tab |
| <kbd>Enter</kbd> or click | Paste the selected item |
| <kbd>P</kbd> | Pin / unpin |
| <kbd>Delete</kbd> | Remove the item |
| <kbd>Esc</kbd> or click outside | Close |

Use the **⋯** button on an item to pin, delete, or add it to a group. **Clear all** removes everything except pinned items.

**Drag a card up or down** to reorder it. A line shows where it will land, and the list scrolls when you drag near its top or bottom edge. Reordering works inside group tabs too. New copies still appear at the top.

## Groups

Keep the things you paste often organised: addresses, replies, commands, links.

- **Drag a card onto a group tab** to put it in that group. Grouped items are pinned automatically.
- **Drag a card onto ＋**, type a name and press <kbd>Enter</kbd> to create a new group with that item in it. You can also click ＋ to make an empty group.
- Drop a card on **All** to take it out of its group (it stays pinned).
- Or use **⋯ › Add to group**.
- Switch tabs with <kbd>←</kbd> <kbd>→</kbd>.
- Rename or delete groups in Settings. Deleting a group keeps its items pinned.

The tab row only appears once you have a group, or while you're dragging a card.

By default Stash keeps the 25 most recent items, plus any number of pinned ones. Copying something that's already in the list moves it to the top instead of adding a duplicate.

## Settings

Open **Stash Settings** from your app list, click ⚙ in the popup, or run `stash settings`. Changes apply immediately.

<p align="center">
  <img src="docs/settings.png" alt="Stash Settings window" width="400">
</p>

| Setting | Options | Default |
|---|---|---|
| Clear history on restart | on / off. When on, only pinned items survive a reboot | on |
| Auto-delete items | never, 1 hour, 1 day, 7 days, 30 days | never |
| Items to keep | 10, 25, 50, 100, 500, unlimited | 25 |
| Save images | on / off | on |
| Groups | add, rename, delete | — |
| Clear history now | deletes all unpinned items | — |

Pinned items are never deleted automatically. Settings are stored in `~/.config/stash/settings.json`.

## Other desktops

| Desktop | Status | Extra packages | Shortcut |
|---|---|---|---|
| GNOME 50 (Wayland) | ✅ Tested | none | set up automatically |
| GNOME 48–49 (Wayland) | 🧪 Should work, untested | none | set up automatically |
| KDE Plasma, Sway, Hyprland (Wayland) | 🧪 Experimental | `wl-clipboard`; `wtype` or `ydotool` for auto-paste | bind `stash toggle` yourself |
| Other X11 desktops | 🧪 Experimental | `xdotool` for auto-paste | bind `stash toggle` yourself |

Without the auto-paste tool, Stash still puts the item on your clipboard; just press <kbd>Ctrl</kbd>+<kbd>V</kbd>.

## Troubleshooting

**<kbd>Super</kbd>+<kbd>V</kbd> does nothing.** First check that you've logged out and back in since installing; `uptime -s` shows when the system last booted. Then check the extension:

```bash
gnome-extensions info stash@deepakraaaj.github.io   # should show "State: ACTIVE"
gnome-extensions enable stash@deepakraaaj.github.io
```

**Nothing shows up in the history.** Check the background service is running:

```bash
pgrep -af "stash daemon" || stash &
```

**Logs:**

```bash
journalctl --user -b | grep -i stash
```

## Uninstall

```bash
~/.local/lib/stash/uninstall.sh            # removes Stash, keeps your history
~/.local/lib/stash/uninstall.sh --purge    # also deletes your saved history and settings
```

This restores the original <kbd>Super</kbd>+<kbd>V</kbd> notification tray shortcut.

## How it works

On GNOME with Wayland, ordinary apps can't watch the clipboard in the background or type into other windows. Stash is therefore split into two parts that talk over D-Bus:

```
 GNOME Shell extension                       Stash app (Python, GTK 4)
 ─────────────────────                       ───────────────────────────
 clipboard changed ──── AddText / AddImage ──▶ history store (~/.local/share/stash)
 Super+V pressed ─────────── Toggle ─────────▶ show / hide popup
 place popup at pointer ◀── window appears
 set clipboard + Ctrl+V ◀── PasteText / PasteImage ── you pick an item
```

- The **app** runs in the background, so the popup is already built and opens instantly.
- The **extension** only accepts paste requests from the running Stash app.

On other desktops the app watches the clipboard itself, through `wl-paste` or X11 events. See [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) for the full design.

```
stash/              the app: D-Bus service, history store, popup UI, desktop backends
gnome-extension/      GNOME Shell extension
tests/                unit tests:  python3 -m unittest discover -s tests
                      Ubuntu 24.04 check (Docker):  tests/check-ubuntu-24.04.sh
get.sh                one-line installer (downloads, then runs install.sh)
install.sh            per-user installer
uninstall.sh
```

## Commands

```bash
stash           # run the background service (started automatically at login)
stash toggle    # show / hide the popup
stash settings  # open the settings window
stash quit      # stop the service
```

## License

[MIT](LICENSE)
