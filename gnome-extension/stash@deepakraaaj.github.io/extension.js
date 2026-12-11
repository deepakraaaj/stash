// Stash GNOME Shell extension.
// See CONTRACT.md: watches the clipboard and feeds the Stash daemon, binds
// the toggle shortcut, places the popup at the pointer and synthesizes paste.

import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import St from 'gi://St';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';

const APP_ID = 'io.github.deepakraaaj.Stash';
const DAEMON_NAME = 'io.github.deepakraaaj.Stash';
const DAEMON_PATH = '/io/github/deepakraaaj/Stash';
const DAEMON_IFACE = 'io.github.deepakraaaj.Stash';
const SHELL_PATH = '/io/github/deepakraaaj/Stash/Shell';

const PASSWORD_HINT_MIME = 'x-kde-passwordManagerHint';
const IMAGE_MIME = 'image/png';

const DEBOUNCE_MS = 50;
const FOCUS_WAIT_MS = 400;
// Keys go out on the next main-loop turn after focus returns: measured 60/60 correct pastes
// with no extra delay (Wayland delivers the new selection before the key events).
const SETTLE_MS = 0;
const FALLBACK_WIDTH = 360;
const FALLBACK_HEIGHT = 460;

const TERMINAL_CLASSES = [
    'gnome-terminal', 'ptyxis', 'kgx', 'console', 'kitty', 'alacritty', 'foot',
    'wezterm', 'konsole', 'terminator', 'tilix', 'xterm', 'ghostty',
];

const ShellIface = `
<node>
  <interface name="io.github.deepakraaaj.Stash.Shell">
    <method name="PasteText">
      <arg type="s" direction="in" name="text"/>
    </method>
    <method name="PasteImage">
      <arg type="ay" direction="in" name="data"/>
      <arg type="s" direction="in" name="mime"/>
    </method>
  </interface>
</node>`;

function isStashWindow(win) {
    if (!win)
        return false;
    const id = APP_ID.toLowerCase();
    return (win.get_wm_class() ?? '').toLowerCase() === id ||
        (win.get_gtk_application_id() ?? '').toLowerCase() === id;
}

// Stash's own Settings window: raise it when it appears, so GNOME doesn't show a
// "Stash Settings is ready" notification instead (focus-stealing prevention).
function isStashSettingsWindow(win) {
    const id = `${APP_ID}.Settings`.toLowerCase();
    return (win?.get_gtk_application_id() ?? '').toLowerCase() === id ||
        (win?.get_wm_class() ?? '').toLowerCase() === id;
}

function isTerminalWindow(win) {
    const wmClass = (win?.get_wm_class() ?? '').toLowerCase();
    return TERMINAL_CLASSES.some(t => wmClass.includes(t));
}

export default class StashExtension extends Extension {
    enable() {
        this._settings = this.getSettings();
        this._cancellable = new Gio.Cancellable();
        this._debounceId = 0;
        this._focusId = 0;
        this._focusTimeoutId = 0;
        this._settleId = 0;
        this._windowSignals = new Map();

        // 1. Clipboard watching
        this._selection = global.display.get_selection();
        this._ownerChangedId = this._selection.connect('owner-changed',
            (_sel, type) => this._onOwnerChanged(type));

        // 2. Keybinding
        Main.wm.addKeybinding('toggle-shortcut', this._settings,
            Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
            Shell.ActionMode.NORMAL | Shell.ActionMode.OVERVIEW,
            () => this._callDaemon('Toggle', null));

        // 3. Paste service + virtual keyboard
        // GNOME 46 has no stage.context; it uses Clutter.get_default_backend() instead.
        const backend = global.stage.context?.get_backend() ?? Clutter.get_default_backend();
        const seat = backend.get_default_seat();
        this._virtualDevice = seat.create_virtual_device(
            Clutter.InputDeviceType.KEYBOARD_DEVICE);
        this._dbusImpl = Gio.DBusExportedObject.wrapJSObject(ShellIface, this);
        this._dbusImpl.export(Gio.DBus.session, SHELL_PATH);
        // Only the running Stash daemon may ask us to paste (keystroke injection guard).
        this._daemonOwner = null;
        this._watchId = Gio.bus_watch_name(Gio.BusType.SESSION, DAEMON_NAME,
            Gio.BusNameWatcherFlags.NONE,
            (_c, _name, owner) => { this._daemonOwner = owner; },
            () => { this._daemonOwner = null; });

        // 4. Positioning
        this._windowCreatedId = global.display.connect('window-created',
            (_display, win) => this._onWindowCreated(win));
    }

    disable() {
        global.display.disconnect(this._windowCreatedId);
        for (const [win, ids] of this._windowSignals)
            ids.forEach(id => win.disconnect(id));
        this._windowSignals.clear();
        this._windowSignals = null;

        this._cancelPendingPaste();
        Gio.bus_unwatch_name(this._watchId);
        this._daemonOwner = null;
        this._dbusImpl.unexport();
        this._dbusImpl = null;
        this._virtualDevice = null;

        Main.wm.removeKeybinding('toggle-shortcut');

        this._selection.disconnect(this._ownerChangedId);
        this._selection = null;
        if (this._debounceId) {
            GLib.source_remove(this._debounceId);
            this._debounceId = 0;
        }

        this._cancellable.cancel();
        this._cancellable = null;
        this._settings = null;
    }

    // ---- Daemon calls -------------------------------------------------

    _callDaemon(method, params) {
        const cancellable = this._cancellable;
        try {
            // No NO_AUTO_START flag: the daemon is D-Bus activatable.
            Gio.DBus.session.call(DAEMON_NAME, DAEMON_PATH, DAEMON_IFACE,
                method, params, null, Gio.DBusCallFlags.NONE, -1, cancellable,
                (conn, res) => {
                    try {
                        conn.call_finish(res);
                    } catch (e) {
                        if (!e.matches(Gio.IOErrorEnum, Gio.IOErrorEnum.CANCELLED))
                            console.warn(`Stash: ${method} failed: ${e.message}`);
                    }
                });
        } catch (e) {
            console.warn(`Stash: ${method} failed: ${e.message}`);
        }
    }

    // ---- 1. Clipboard watching ----------------------------------------

    _onOwnerChanged(type) {
        if (type !== Meta.SelectionType.SELECTION_CLIPBOARD)
            return;
        if (this._debounceId)
            GLib.source_remove(this._debounceId);
        this._debounceId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, DEBOUNCE_MS, () => {
            this._debounceId = 0;
            this._readClipboard();
            return GLib.SOURCE_REMOVE;
        });
    }

    _readClipboard() {
        try {
            const mimes = this._selection.get_mimetypes(
                Meta.SelectionType.SELECTION_CLIPBOARD) ?? [];
            if (mimes.length === 0 || mimes.includes(PASSWORD_HINT_MIME))
                return;

            const clipboard = St.Clipboard.get_default();
            const cancellable = this._cancellable;
            if (mimes.includes(IMAGE_MIME)) {
                clipboard.get_content(St.ClipboardType.CLIPBOARD, IMAGE_MIME, (_c, bytes) => {
                    if (cancellable.is_cancelled() || !bytes || bytes.get_size() === 0)
                        return;
                    this._callDaemon('AddImage', GLib.Variant.new_tuple([
                        GLib.Variant.new_from_bytes(new GLib.VariantType('ay'), bytes, true),
                        new GLib.Variant('s', IMAGE_MIME),
                    ]));
                });
            } else {
                clipboard.get_text(St.ClipboardType.CLIPBOARD, (_c, text) => {
                    if (cancellable.is_cancelled() || !text)
                        return;
                    this._callDaemon('AddText', new GLib.Variant('(s)', [text]));
                });
            }
        } catch (e) {
            console.warn(`Stash: reading clipboard failed: ${e.message}`);
        }
    }

    // ---- 3. Paste service (D-Bus methods) -----------------------------

    _fromDaemon(invocation) {
        if (this._daemonOwner && invocation.get_sender() === this._daemonOwner)
            return true;
        invocation.return_dbus_error('org.freedesktop.DBus.Error.AccessDenied',
            'Only the Stash daemon may paste');
        return false;
    }

    PasteTextAsync([text], invocation) {
        if (!this._fromDaemon(invocation))
            return;
        invocation.return_value(null);
        try {
            St.Clipboard.get_default().set_text(St.ClipboardType.CLIPBOARD, text);
            this._schedulePaste();
        } catch (e) {
            console.warn(`Stash: PasteText failed: ${e.message}`);
        }
    }

    PasteImageAsync([data, mime], invocation) {
        if (!this._fromDaemon(invocation))
            return;
        invocation.return_value(null);
        try {
            St.Clipboard.get_default().set_content(St.ClipboardType.CLIPBOARD,
                mime || IMAGE_MIME, new GLib.Bytes(data));
            this._schedulePaste();
        } catch (e) {
            console.warn(`Stash: PasteImage failed: ${e.message}`);
        }
    }

    _isPasteTarget(win) {
        return win !== null && !isStashWindow(win);
    }

    _schedulePaste() {
        this._cancelPendingPaste();

        if (this._isPasteTarget(global.display.focus_window)) {
            this._startSettle();
            return;
        }

        this._focusId = global.display.connect('notify::focus-window', () => {
            if (this._isPasteTarget(global.display.focus_window))
                this._startSettle();
        });
        this._focusTimeoutId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, FOCUS_WAIT_MS, () => {
            this._focusTimeoutId = 0;
            this._startSettle();
            return GLib.SOURCE_REMOVE;
        });
    }

    _startSettle() {
        this._cancelPendingPaste();
        this._settleId = GLib.timeout_add(GLib.PRIORITY_DEFAULT, SETTLE_MS, () => {
            this._settleId = 0;
            this._sendPasteKeys();
            return GLib.SOURCE_REMOVE;
        });
    }

    _cancelPendingPaste() {
        if (this._focusId) {
            global.display.disconnect(this._focusId);
            this._focusId = 0;
        }
        if (this._focusTimeoutId) {
            GLib.source_remove(this._focusTimeoutId);
            this._focusTimeoutId = 0;
        }
        if (this._settleId) {
            GLib.source_remove(this._settleId);
            this._settleId = 0;
        }
    }

    _sendPasteKeys() {
        const win = global.display.focus_window;
        if (!this._isPasteTarget(win)) {
            console.warn('Stash: no target window to paste into');
            return;
        }
        const keys = isTerminalWindow(win)
            ? [Clutter.KEY_Control_L, Clutter.KEY_Shift_L, Clutter.KEY_v]
            : [Clutter.KEY_Control_L, Clutter.KEY_v];

        try {
            // notify_keyval takes a timestamp in microseconds.
            let time = GLib.get_monotonic_time();
            for (const key of keys)
                this._virtualDevice.notify_keyval(time++, key, Clutter.KeyState.PRESSED);
            for (const key of keys.reverse())
                this._virtualDevice.notify_keyval(time++, key, Clutter.KeyState.RELEASED);
        } catch (e) {
            console.warn(`Stash: synthesizing paste failed: ${e.message}`);
        }
    }

    // ---- 4. Positioning -----------------------------------------------

    _onWindowCreated(win) {
        // On Wayland the app id may not be set yet at creation time, so the
        // identity check happens once the window is first shown.
        const shownId = win.connect('shown', () => {
            this._forgetWindow(win);
            if (isStashWindow(win))
                this._placeAtPointer(win);
            else if (isStashSettingsWindow(win))
                Main.activateWindow(win);
        });
        const unmanagedId = win.connect('unmanaged', () => this._forgetWindow(win));
        this._windowSignals.set(win, [shownId, unmanagedId]);
    }

    _forgetWindow(win) {
        const ids = this._windowSignals?.get(win);
        if (!ids)
            return;
        ids.forEach(id => win.disconnect(id));
        this._windowSignals.delete(win);
    }

    _placeAtPointer(win) {
        try {
            const [px, py] = global.get_pointer();
            const monitor = Main.layoutManager.monitors.find(m =>
                px >= m.x && px < m.x + m.width && py >= m.y && py < m.y + m.height);
            const index = monitor ? monitor.index : global.display.get_current_monitor();
            const area = Main.layoutManager.getWorkAreaForMonitor(index);

            const frame = win.get_frame_rect();
            const width = frame.width || FALLBACK_WIDTH;
            const height = frame.height || FALLBACK_HEIGHT;
            const x = Math.max(area.x, Math.min(px, area.x + area.width - width));
            const y = Math.max(area.y, Math.min(py, area.y + area.height - height));

            win.move_frame(true, x, y);
            Main.activateWindow(win);
        } catch (e) {
            console.warn(`Stash: positioning failed: ${e.message}`);
        }
    }
}
