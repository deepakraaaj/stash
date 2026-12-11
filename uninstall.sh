#!/usr/bin/env bash
# Stash uninstaller. Pass --purge to also delete your saved clipboard history.
set -uo pipefail

EXT_UUID="stash@kritilabs.com"
"$HOME/.local/bin/stash" quit >/dev/null 2>&1 || true

if command -v gnome-extensions >/dev/null; then
  gnome-extensions disable "$EXT_UUID" 2>/dev/null
  rm -rf "$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
  gsettings reset org.gnome.shell.keybindings toggle-message-tray 2>/dev/null
fi

rm -rf "$HOME/.local/lib/stash"
rm -f "$HOME/.local/bin/stash" \
      "$HOME/.local/share/dbus-1/services/com.kritilabs.Stash.service" \
      "$HOME/.local/share/dbus-1/services/com.kritilabs.Stash.Settings.service" \
      "$HOME/.config/autostart/com.kritilabs.Stash.desktop" \
      "$HOME/.local/share/applications/com.kritilabs.Stash.Settings.desktop"

[[ "${1:-}" == --purge ]] && rm -rf "$HOME/.local/share/stash" "$HOME/.config/stash"
echo "Stash removed."
