#!/usr/bin/env bash
# WinClip uninstaller. Pass --purge to also delete your saved clipboard history.
set -uo pipefail

EXT_UUID="winclip@kritilabs.com"
"$HOME/.local/bin/winclip" quit >/dev/null 2>&1 || true

if command -v gnome-extensions >/dev/null; then
  gnome-extensions disable "$EXT_UUID" 2>/dev/null
  rm -rf "$HOME/.local/share/gnome-shell/extensions/$EXT_UUID"
  gsettings reset org.gnome.shell.keybindings toggle-message-tray 2>/dev/null
fi

rm -rf "$HOME/.local/lib/winclip"
rm -f "$HOME/.local/bin/winclip" \
      "$HOME/.local/share/dbus-1/services/com.kritilabs.WinClip.service" \
      "$HOME/.local/share/dbus-1/services/com.kritilabs.WinClip.Settings.service" \
      "$HOME/.config/autostart/com.kritilabs.WinClip.desktop" \
      "$HOME/.local/share/applications/com.kritilabs.WinClip.Settings.desktop"

[[ "${1:-}" == --purge ]] && rm -rf "$HOME/.local/share/winclip" "$HOME/.config/winclip"
echo "WinClip removed."
