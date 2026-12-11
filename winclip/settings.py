"""User settings, stored as JSON in ~/.config/winclip/settings.json. Pure Python (no GTK)."""
import json
import os

from .store import _atomic_write

DEFAULTS = {
    "clear_on_restart": True,   # like Windows: unpinned items are gone after a reboot
    "max_items": 25,            # unpinned items kept; 0 = unlimited
    "auto_delete_after": 0,     # seconds; unpinned items older than this are removed; 0 = never
    "store_images": True,
}

MAX_ITEMS_CHOICES = [10, 25, 50, 100, 500, 0]
AUTO_DELETE_CHOICES = [0, 3600, 86400, 7 * 86400, 30 * 86400]


def config_dir():
    return os.environ.get("WINCLIP_CONFIG_DIR") or os.path.join(
        os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "winclip")


def settings_path():
    return os.path.join(config_dir(), "settings.json")


def load():
    """Return settings merged over defaults; unknown keys and wrong types are ignored."""
    settings = dict(DEFAULTS)
    try:
        with open(settings_path(), encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return settings
    if isinstance(raw, dict):
        for key, default in DEFAULTS.items():
            value = raw.get(key)
            if type(value) is type(default) and not (isinstance(value, int) and value < 0):
                settings[key] = value
    return settings


def save(settings):
    os.makedirs(config_dir(), mode=0o700, exist_ok=True)
    data = {k: settings.get(k, v) for k, v in DEFAULTS.items()}
    _atomic_write(settings_path(), json.dumps(data, indent=2).encode("utf-8"))


def current_boot_id():
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip()
    except OSError:
        return None
