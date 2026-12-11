"""Clipboard history model + persistence. Pure Python (no GTK) so it is unit-testable.

Items are kept newest-first. Listeners are called as listener(event, item, index):
  "insert" (item, index)  - item added, or moved to `index` (re-copy)
  "remove" (item, None)
  "update" (item, None)   - pinned flag or group changed
  "groups" (None, rename) - the list of groups changed; rename = (old, new) or None
"""
import hashlib
import json
import os
import tempfile
import time
import uuid
from dataclasses import asdict, dataclass

MAX_UNPINNED = 25
MAX_TEXT_BYTES = 1024 * 1024


def default_data_dir():
    return os.environ.get("WINCLIP_DATA_DIR") or os.path.join(
        os.environ.get("XDG_DATA_HOME") or os.path.expanduser("~/.local/share"), "winclip")


@dataclass
class Item:
    id: str
    kind: str          # "text" | "image"
    sha: str           # sha256 of the content (text utf-8 / PNG bytes)
    text: str = ""
    pinned: bool = False
    created: float = 0.0
    group: str = ""    # name of the group (only pinned items have one)


class Store:
    def __init__(self, data_dir=None):
        self.data_dir = data_dir or default_data_dir()
        self.items = []
        self.groups = []                   # group names, in display order
        self.max_unpinned = MAX_UNPINNED   # 0 = unlimited
        self.boot_id = None                # written to disk; see saved_boot_id
        self.saved_boot_id = None          # boot id found in history.json on load
        self._listeners = []
        self._unsaved_images = {}   # sha -> PNG bytes not yet written to disk

    # -- events ---------------------------------------------------------------
    def connect(self, listener):
        self._listeners.append(listener)

    def _emit(self, event, item, index=None):
        for listener in self._listeners:
            listener(event, item, index)

    # -- mutations ------------------------------------------------------------
    def add_text(self, text):
        if not text or not text.strip():
            return None
        data = text.encode("utf-8", "surrogatepass")
        if len(data) > MAX_TEXT_BYTES:
            return None
        return self._add("text", hashlib.sha256(data).hexdigest(), text=text)

    def add_image(self, png):
        if not png:
            return None
        sha = hashlib.sha256(png).hexdigest()
        if not os.path.exists(self.image_path(sha)):
            self._unsaved_images[sha] = bytes(png)
        return self._add("image", sha)

    def _add(self, kind, sha, text=""):
        existing = next((i for i in self.items if i.kind == kind and i.sha == sha), None)
        if existing:
            existing.created = time.time()  # re-copied: counts as new for auto-delete
            if self.items[0] is not existing:
                self.items.remove(existing)
                self.items.insert(0, existing)
                self._emit("insert", existing, 0)
            return existing
        item = Item(uuid.uuid4().hex, kind, sha, text, False, time.time())
        self.items.insert(0, item)
        self._emit("insert", item, 0)
        self._enforce_cap()
        return item

    def _enforce_cap(self):
        if self.max_unpinned > 0:
            for old in [i for i in self.items if not i.pinned][self.max_unpinned:]:
                self._remove(old)

    def set_max_unpinned(self, n):
        self.max_unpinned = n
        self._enforce_cap()

    def prune_older_than(self, cutoff):
        """Remove unpinned items copied before `cutoff` (a time.time() value)."""
        for item in [i for i in self.items if not i.pinned and i.created < cutoff]:
            self._remove(item)

    def move(self, item_id, before_id):
        """Drag to reorder: put the item just before `before_id` (None = at the end)."""
        item = self.get(item_id)
        if not item or item_id == before_id:
            return None
        self.items.remove(item)
        before = self.get(before_id) if before_id else None
        index = self.items.index(before) if before else len(self.items)
        self.items.insert(index, item)
        self._emit("insert", item, index)
        return item

    def get(self, item_id):
        return next((i for i in self.items if i.id == item_id), None)

    def delete(self, item_id):
        item = self.get(item_id)
        if item:
            self._remove(item)

    def _remove(self, item):
        self.items.remove(item)
        if item.kind == "image" and not any(i.sha == item.sha for i in self.items):
            self._unsaved_images.pop(item.sha, None)
        self._emit("remove", item)

    def toggle_pin(self, item_id):
        item = self.get(item_id)
        if item:
            item.pinned = not item.pinned
            if not item.pinned:
                item.group = ""   # groups hold pinned items only
            self._emit("update", item)
            if not item.pinned:  # unpinning can push us over the cap
                self._enforce_cap()
        return item

    def clear_unpinned(self):
        for item in [i for i in self.items if not i.pinned]:
            self._remove(item)

    # -- groups ---------------------------------------------------------------
    def add_group(self, name):
        """Create a group; returns its name, or None if empty or it already exists."""
        name = (name or "").strip()
        if not name or name in self.groups:
            return None
        self.groups.append(name)
        self._emit("groups", None)
        return name

    def rename_group(self, old, new):
        new = (new or "").strip()
        if old not in self.groups or not new or (new != old and new in self.groups):
            return False
        self.groups[self.groups.index(old)] = new
        for item in self.items:
            if item.group == old:
                item.group = new
                self._emit("update", item)
        self._emit("groups", None, (old, new))
        return True

    def delete_group(self, name):
        """Remove a group; its items stay pinned, just ungrouped."""
        if name not in self.groups:
            return
        self.groups.remove(name)
        for item in self.items:
            if item.group == name:
                item.group = ""
                self._emit("update", item)
        self._emit("groups", None)

    def set_group(self, item_id, name):
        """Put an item in a group ("" = no group). Grouping an item pins it."""
        item = self.get(item_id)
        if not item or (name and name not in self.groups):
            return None
        item.group = name
        if name:
            item.pinned = True
        self._emit("update", item)
        return item

    # -- images ---------------------------------------------------------------
    def image_path(self, sha):
        return os.path.join(self.data_dir, "images", sha + ".png")

    def image_bytes(self, sha):
        data = self._unsaved_images.get(sha)
        if data is not None:
            return data
        try:
            with open(self.image_path(sha), "rb") as f:
                return f.read()
        except OSError:
            return None

    # -- persistence ----------------------------------------------------------
    def load(self):
        try:
            with open(os.path.join(self.data_dir, "history.json"), encoding="utf-8") as f:
                raw = json.load(f)
            self.items = [Item(**d) for d in raw.get("items", [])
                          if d.get("kind") in ("text", "image")]
            self.saved_boot_id = raw.get("boot_id")
            self.groups = [g for g in raw.get("groups", []) if isinstance(g, str) and g]
            for item in self.items:
                if item.group not in self.groups or not item.pinned:
                    item.group = ""
        except (OSError, ValueError, TypeError):
            self.items = []
            self.groups = []

    def save(self):
        img_dir = os.path.join(self.data_dir, "images")
        os.makedirs(img_dir, mode=0o700, exist_ok=True)
        os.chmod(self.data_dir, 0o700)
        os.chmod(img_dir, 0o700)
        for sha, data in list(self._unsaved_images.items()):
            _atomic_write(self.image_path(sha), data)
            del self._unsaved_images[sha]
        payload = json.dumps({"version": 1, "boot_id": self.boot_id, "groups": self.groups,
                              "items": [asdict(i) for i in self.items]},
                             ensure_ascii=False).encode("utf-8")
        _atomic_write(os.path.join(self.data_dir, "history.json"), payload)
        live = {i.sha + ".png" for i in self.items if i.kind == "image"}
        for name in os.listdir(img_dir):
            if name.endswith(".png") and name not in live:
                try:
                    os.unlink(os.path.join(img_dir, name))
                except OSError:
                    pass


def _atomic_write(path, data):
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path), prefix=".tmp-")
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "wb") as f:
            f.write(data)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
