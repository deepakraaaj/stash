#!/usr/bin/env bash
# Stash installer (per-user, no sudo needed).
set -euo pipefail

SRC="$(cd "$(dirname "$(readlink -f "$0")")" && pwd)"
APP_DIR="$HOME/.local/lib/stash"
BIN="$HOME/.local/bin/stash"
EXT_UUID="stash@kritilabs.com"
EXT_DIR="$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"

# 1. Dependencies
if ! python3 -c "import gi; gi.require_version('Gtk','4.0'); gi.require_version('Adw','1')" 2>/dev/null; then
  echo "Missing GTK4/libadwaita Python bindings. Install them, e.g.:"
  echo "  Ubuntu/Debian: sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1"
  echo "  Fedora:        sudo dnf install python3-gobject gtk4 libadwaita"
  echo "  Arch:          sudo pacman -S python-gobject gtk4 libadwaita"
  exit 1
fi

# 1b. Upgrade from the old "WinClip" name: stop it, remove its files, keep your history/settings.
if [[ -e "$HOME/.local/lib/winclip" || -e "$HOME/.local/share/gnome-shell/extensions/winclip@kritilabs.com" ]]; then
  "$HOME/.local/bin/winclip" quit >/dev/null 2>&1 || true
  pkill -f '^(/usr/bin/)?python3 -m winclip( |$)' 2>/dev/null || true
  for _ in $(seq 30); do
    gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
      --method org.freedesktop.DBus.NameHasOwner com.kritilabs.WinClip 2>/dev/null | grep -q true || break
    sleep 0.1
  done
  gnome-extensions disable winclip@kritilabs.com 2>/dev/null || true
  python3 - <<'PY' 2>/dev/null || true
import ast, subprocess
key = ["org.gnome.shell", "enabled-extensions"]
cur = subprocess.run(["gsettings", "get", *key], capture_output=True, text=True).stdout
exts = ast.literal_eval(cur.replace("@as ", "").strip() or "[]")
if "winclip@kritilabs.com" in exts:
    subprocess.run(["gsettings", "set", *key, str([e for e in exts if e != "winclip@kritilabs.com"])])
PY
  rm -rf "$HOME/.local/lib/winclip" "$HOME/.local/share/gnome-shell/extensions/winclip@kritilabs.com"
  rm -f "$HOME/.local/bin/winclip" \
        "$HOME/.local/share/dbus-1/services/com.kritilabs.WinClip.service" \
        "$HOME/.local/share/dbus-1/services/com.kritilabs.WinClip.Settings.service" \
        "$HOME/.config/autostart/com.kritilabs.WinClip.desktop" \
        "$HOME/.local/share/applications/com.kritilabs.WinClip.Settings.desktop"
fi
for d in "$HOME/.local/share" "$HOME/.config"; do
  if [[ -d "$d/winclip" && ! -e "$d/stash" ]]; then mv "$d/winclip" "$d/stash"; fi
done

# 2. App files
rm -rf "$APP_DIR"
mkdir -p "$APP_DIR" "$HOME/.local/bin"
cp -r "$SRC/stash" "$SRC/bin" "$SRC/uninstall.sh" "$APP_DIR/"
find "$APP_DIR" -name __pycache__ -prune -exec rm -rf {} +
chmod +x "$APP_DIR/bin/stash"
ln -sf "$APP_DIR/bin/stash" "$BIN"

# 3. D-Bus activation (starts the daemon on first use) + autostart at login (first popup is instant)
mkdir -p "$HOME/.local/share/dbus-1/services" "$HOME/.config/autostart"
cat > "$HOME/.local/share/dbus-1/services/com.kritilabs.Stash.service" <<EOF
[D-BUS Service]
Name=com.kritilabs.Stash
Exec=$BIN daemon
EOF
cat > "$HOME/.config/autostart/com.kritilabs.Stash.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Stash
Comment=Windows-style clipboard history (Super+V)
Exec=$BIN daemon
NoDisplay=true
X-GNOME-Autostart-enabled=true
EOF

# Settings entry in the app grid / launcher
mkdir -p "$HOME/.local/share/applications"
cat > "$HOME/.local/share/dbus-1/services/com.kritilabs.Stash.Settings.service" <<EOF
[D-BUS Service]
Name=com.kritilabs.Stash.Settings
Exec=$BIN daemon
EOF
cat > "$HOME/.local/share/applications/com.kritilabs.Stash.Settings.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=Stash Settings
Comment=Clipboard history settings
Exec=$BIN settings
Icon=edit-paste
Categories=Utility;Settings;
Keywords=clipboard;history;paste;
StartupNotify=true
DBusActivatable=true
EOF

# 4. Desktop integration
SESSION="${XDG_SESSION_TYPE:-}"
DESKTOP="${XDG_CURRENT_DESKTOP:-}"
NEED_RELOGIN=0
if [[ "$DESKTOP" == *GNOME* ]] && command -v gnome-extensions >/dev/null; then
  rm -rf "$EXT_DIR"
  mkdir -p "$EXT_DIR"
  cp -r "$SRC/gnome-extension/$EXT_UUID/." "$EXT_DIR/"
  glib-compile-schemas "$EXT_DIR/schemas"
  # On Wayland the shell only discovers new extensions at login, so `gnome-extensions enable`
  # fails now; add it to the enabled list directly so it comes up on next login.
  gnome-extensions enable "$EXT_UUID" 2>/dev/null || NEED_RELOGIN=1
  python3 - <<'PY'
import ast, subprocess
key = ["org.gnome.shell", "enabled-extensions"]
cur = subprocess.run(["gsettings", "get", *key], capture_output=True, text=True).stdout
exts = ast.literal_eval(cur.replace("@as ", "").strip() or "[]")
if "stash@kritilabs.com" not in exts:
    subprocess.run(["gsettings", "set", *key, str(exts + ["stash@kritilabs.com"])], check=True)
PY
  gsettings set org.gnome.shell disable-user-extensions false
  # Free Super+V from GNOME's notification tray (Super+M still opens it).
  gsettings set org.gnome.shell.keybindings toggle-message-tray "['<Super>m']"
  [[ "$SESSION" == wayland ]] && NEED_RELOGIN=1
fi

# 5. (Re)start the daemon. Start it through D-Bus so it runs as a clean session service, not
#    inside whatever launched this script (e.g. an editor's sandbox, which GNOME would then
#    treat as the owner of Stash's windows).
"$BIN" quit >/dev/null 2>&1 || true
# Old standalone Settings windows would keep the Settings name and receive every "open
# Settings" request; close them so the new daemon hosts Settings. (Settings save instantly.)
pkill -f '^(/usr/bin/)?python3 -m stash settings$' 2>/dev/null || true
dbus_call() { gdbus call --session --dest org.freedesktop.DBus --object-path /org/freedesktop/DBus \
                --method "org.freedesktop.DBus.$1" "${@:2}"; }
for _ in $(seq 30); do
  dbus_call NameHasOwner com.kritilabs.Stash 2>/dev/null | grep -q true || break
  sleep 0.1
done
dbus_call ReloadConfig >/dev/null 2>&1 || true
dbus_call StartServiceByName com.kritilabs.Stash 0 >/dev/null

echo "Stash installed."
if [[ "$DESKTOP" == *GNOME* ]]; then
  if [[ "$NEED_RELOGIN" == 1 ]]; then
    echo "Log out and back in once so GNOME loads the extension, then press Super+V."
    echo "(After logging in, if it isn't active: gnome-extensions enable $EXT_UUID)"
  else
    echo "Press Super+V."
  fi
else
  echo "Bind a keyboard shortcut (e.g. Super+V) to the command:  $BIN toggle"
  [[ "$SESSION" == wayland ]] && ! command -v wl-paste >/dev/null && echo "Install wl-clipboard for clipboard watching."
  [[ "$SESSION" == wayland ]] && ! command -v wtype >/dev/null && ! command -v ydotool >/dev/null && echo "Optional: install wtype for auto-paste."
  [[ "$SESSION" == x11 ]] && ! command -v xdotool >/dev/null && echo "Optional: install xdotool for auto-paste."
fi
