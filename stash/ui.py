"""The popup: built once, shown/hidden on Toggle. The list is virtualized (a one-column
Gtk.GridView recycling a few dozen cards) over a Gtk.StringList of item ids, kept in sync incrementally from store events, so cost
does not grow with history size."""
import os
import threading

from gi.repository import Gdk, GLib, GObject, Graphene, Gsk, Gtk, Pango

EMPTY_TEXT = "You'll see your clipboard history here once you've copied something."
PREVIEW_CHARS = 400   # never lay out megabytes of text in a 3-line label
THUMB_HEIGHT = 120
EMPTY_GROUP_TEXT = "Nothing in this group yet. Use ⋯ on an item and choose a group."
ACTIVATE_KEYS = (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_ISO_Enter, Gdk.KEY_space, Gdk.KEY_KP_Space)


class ClipCard(Gtk.Box):
    """One card. The ListView recycles cards: bind() points one at another history item."""

    def __init__(self, window):
        super().__init__(spacing=8)
        self.window = window
        self.item = None
        self.popover = None      # built on first ⋯ click, then reused for whatever item is bound
        self.pin_btn = None
        self.add_css_class("clip")

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6, hexpand=True)
        self.label = Gtk.Label(xalign=0, yalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR,
                               lines=3, ellipsize=Pango.EllipsizeMode.END, max_width_chars=1,
                               hexpand=True)
        self.picture = Gtk.Picture(content_fit=Gtk.ContentFit.SCALE_DOWN, can_shrink=True,
                                   hexpand=True, halign=Gtk.Align.START)
        content.append(self.label)
        content.append(self.picture)
        self.group_label = Gtk.Label(xalign=0, ellipsize=Pango.EllipsizeMode.END)
        self.group_label.add_css_class("group-chip")
        content.append(self.group_label)
        self.append(content)

        side = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.START)
        self.pin_icon = Gtk.Image(icon_name="view-pin-symbolic")
        self.pin_icon.add_css_class("pin-indicator")
        self.more = Gtk.MenuButton(icon_name="view-more-horizontal-symbolic",
                                   tooltip_text="See more", always_show_arrow=False)
        self.more.set_create_popup_func(self._build_popover)
        self.more.add_css_class("flat")
        self.more.add_css_class("more")
        side.append(self.more)
        side.append(self.pin_icon)
        self.append(side)

        drag = Gtk.DragSource(actions=Gdk.DragAction.MOVE)
        drag.connect("prepare", lambda *_: self.item and Gdk.ContentProvider.new_for_value(self.item.id))
        drag.connect("drag-begin", self._on_drag_begin)
        drag.connect("drag-end", lambda *_: window.set_dragging(False))
        self.add_controller(drag)

        # Single click pastes (the ListView only selects on click).
        click = Gtk.GestureClick()
        click.connect("pressed", self._on_pressed)
        click.connect("released", self._on_released)
        self.add_controller(click)
        self._press_ok = False

    def bind(self, item):
        self.item = item
        text = item.kind == "text"
        self.label.set_visible(text)
        self.picture.set_visible(not text)
        if text:
            self.label.set_label(item.text[:PREVIEW_CHARS])
        else:
            self.picture.set_paintable(None)
            self.picture.set_size_request(-1, THUMB_HEIGHT)
            self.window.load_texture(item.sha, self.picture, lambda: self.item is item)
        self.sync()

    def unbind(self):
        if self.popover:
            self.popover.popdown()   # keeps window._open_popovers right when a row is recycled
        self.item = None

    def sync(self):
        item = self.item
        self.pin_icon.set_visible(item.pinned)
        if self.pin_btn:
            self.pin_btn.set_tooltip_text("Unpin" if item.pinned else "Pin")
        self.group_label.set_label(item.group)
        self.group_label.set_visible(bool(item.group))

    def _on_pressed(self, _gesture, _n, _x, _y):
        self._press_ok = self.window._open_popovers <= 0

    def _on_released(self, _gesture, n_press, _x, _y):
        if n_press == 1 and self._press_ok and self.item:
            self.window.app.paste(self.item)

    def show_drop_line(self, css_class):
        # The GridView's child wraps the card and draws the card background: mark that.
        cell = self.get_parent()
        if cell:
            for c in ("drop-above", "drop-below"):
                (cell.add_css_class if c == css_class else cell.remove_css_class)(c)

    def _on_drag_begin(self, source, _drag):
        # Drag the whole card (the GridView cell draws its background), not just the text.
        source.set_icon(Gtk.WidgetPaintable.new(self.get_parent() or self), 20, 20)
        self.window.set_dragging(True)

    def _build_popover(self, _button):
        window = self.window
        self.pin_btn = Gtk.Button(icon_name="view-pin-symbolic")
        self.pin_btn.add_css_class("flat")
        self.pin_btn.connect("clicked", lambda *_: self.item and window.toggle_pin(self.item))
        delete_btn = Gtk.Button(icon_name="user-trash-symbolic", tooltip_text="Delete")
        delete_btn.add_css_class("flat")
        delete_btn.connect("clicked", lambda *_: self.item and window.delete(self.item))
        actions = Gtk.Box(spacing=2, halign=Gtk.Align.CENTER)
        actions.append(self.pin_btn)
        actions.append(delete_btn)

        # Group menu: rebuilt each time the popover opens, so it shows current groups.
        self.group_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        new_group = Gtk.Button(label="New group…", halign=Gtk.Align.FILL)
        new_group.add_css_class("flat")
        new_group.get_child().set_xalign(0)
        new_group.connect("clicked", self._on_new_group)
        menu = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        menu.add_css_class("item-menu")
        menu.append(actions)
        menu.append(Gtk.Separator())
        heading = Gtk.Label(label="Add to group", xalign=0)
        heading.add_css_class("menu-heading")
        menu.append(heading)
        menu.append(self.group_box)
        menu.append(new_group)

        self.popover = Gtk.Popover(child=menu)
        self.popover.connect("notify::visible", window.on_popover_visible)
        self.popover.connect("notify::visible", self._on_popover_visible)
        self.more.set_popover(self.popover)
        self.sync()

    def _on_popover_visible(self, popover, _pspec):
        if not popover.get_visible() or not self.item:
            return
        while child := self.group_box.get_first_child():
            self.group_box.remove(child)
        names = list(self.window.store.groups) + ([""] if self.item.group else [])
        for name in names:
            current = bool(name) and name == self.item.group
            btn = Gtk.Button(label=("✓  " if current else "") + (name or "Remove from group"),
                             halign=Gtk.Align.FILL)
            btn.add_css_class("flat")
            btn.get_child().set_xalign(0)
            btn.connect("clicked", lambda _b, n=name: self.item and self.window.set_item_group(self.item, n))
            self.group_box.append(btn)

    def _on_new_group(self, _button):
        item = self.item
        self.popover.popdown()
        if item:
            self.window.ask_group_name(item.id)


class ClipboardWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Clipboard", decorated=False,
                         resizable=False, default_width=360, default_height=460,
                         hide_on_close=True)
        self.app = app
        self.store = app.store
        self.add_css_class("stash")
        self._items = {i.id: i for i in self.store.items}   # item id -> Item
        self._cards = {}      # item id -> ClipCard currently bound to it
        self.textures = {}    # sha -> Gdk.Texture (decoded once)
        self._open_popovers = 0
        self.current_group = None   # None = "All" tab
        self._dragging = False
        self._pending_item = None   # item dropped on "+", waiting for a group name

        css = Gtk.CssProvider()
        css.load_from_path(os.path.join(os.path.dirname(__file__), "style.css"))
        Gtk.StyleContext.add_provider_for_display(
            Gdk.Display.get_default(), css, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION)

        panel = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)
        panel.add_css_class("panel")
        self.set_child(panel)

        header = Gtk.Box()
        header.add_css_class("header")
        title = Gtk.Label(label="Clipboard", xalign=0, hexpand=True)
        title.add_css_class("title")
        self.clear_btn = Gtk.Button(label="Clear all")
        self.clear_btn.add_css_class("flat")
        self.clear_btn.connect("clicked", lambda *_: self.store.clear_unpinned())
        settings_btn = Gtk.Button(icon_name="emblem-system-symbolic", tooltip_text="Settings")
        settings_btn.add_css_class("flat")
        settings_btn.connect("clicked", self._open_settings)
        header.append(title)
        header.append(self.clear_btn)
        header.append(settings_btn)
        panel.append(header)

        self.tabs_box = Gtk.Box(spacing=6)
        tabs_scroll = Gtk.ScrolledWindow(child=self.tabs_box, hexpand=True,
                                         vscrollbar_policy=Gtk.PolicyType.NEVER,
                                         hscrollbar_policy=Gtk.PolicyType.EXTERNAL)
        self.add_tab = Gtk.Button(icon_name="list-add-symbolic", tooltip_text="New group",
                                  can_focus=False, valign=Gtk.Align.CENTER)
        self.add_tab.add_css_class("tab")
        self.add_tab.connect("clicked", lambda *_: self.ask_group_name(None))
        self.add_tab.add_controller(self._drop_target(self.ask_group_name))
        tab_strip = Gtk.Box(spacing=6)
        tab_strip.append(tabs_scroll)
        tab_strip.append(self.add_tab)
        # Naming happens inline (not in a popover): keyboard focus stays in this window.
        self.name_entry = Gtk.Entry(placeholder_text="New group name · Enter to save, Esc to cancel",
                                    hexpand=True)
        self.name_entry.connect("activate", self._on_group_name)
        self.tabs = Gtk.Stack(transition_type=Gtk.StackTransitionType.CROSSFADE,
                              transition_duration=120)
        self.tabs.add_css_class("tabs")
        self.tabs.add_named(tab_strip, "tabs")
        self.tabs.add_named(self.name_entry, "name")
        panel.append(self.tabs)

        # Model: ids, newest-first (mirrors store.items) -> group filter -> selection.
        self.model = Gtk.StringList.new([i.id for i in self.store.items])
        self.filter = Gtk.CustomFilter.new(self._filter_func)
        self.filtered = Gtk.FilterListModel(model=self.model, filter=self.filter)
        self.selection = Gtk.SingleSelection(model=self.filtered, autoselect=False,
                                             can_unselect=True)
        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", lambda _f, li: li.set_child(ClipCard(self)))
        factory.connect("bind", self._on_bind)
        factory.connect("unbind", self._on_unbind)
        # A one-column GridView rather than a ListView: both recycle widgets, but ListView
        # keeps ~200 cards alive (each laid out on every show), GridView only ~30 rows.
        self.list = Gtk.GridView(model=self.selection, factory=factory,
                                 min_columns=1, max_columns=1)
        self.list.add_css_class("clips")
        self.scroller = Gtk.ScrolledWindow(child=self.list, vexpand=True,
                                           hscrollbar_policy=Gtk.PolicyType.NEVER)
        self.empty = empty = Gtk.Label(label=EMPTY_TEXT, wrap=True, justify=Gtk.Justification.CENTER,
                          valign=Gtk.Align.CENTER, max_width_chars=30)
        empty.add_css_class("empty")
        self._drop_line = None   # (card, css class) currently showing the reorder line
        reorder = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        reorder.connect("motion", self._on_reorder_motion)
        reorder.connect("leave", lambda *_: self._set_drop_line(None, None))
        reorder.connect("drop", self._on_reorder_drop)
        self.list.add_controller(reorder)
        self._scroll_speed, self._scroll_source = 0, 0
        drag_motion = Gtk.DropControllerMotion()
        drag_motion.connect("motion", self._on_drag_motion)
        drag_motion.connect("leave", lambda *_: self._autoscroll(0))
        self.scroller.add_controller(drag_motion)
        self.stack = Gtk.Stack(vexpand=True)
        self.stack.add_named(self.scroller, "list")
        self.stack.add_named(empty, "empty")
        panel.append(self.stack)

        self._rebuild_tabs()
        self._sync_empty()
        self.store.connect(self._on_store_event)

        keys = Gtk.EventControllerKey(propagation_phase=Gtk.PropagationPhase.CAPTURE)
        keys.connect("key-pressed", self._on_key)
        self.add_controller(keys)
        self.connect("notify::is-active", self._on_active_changed)

    def _open_settings(self, *_):
        # Get an xdg-activation token while this popup still has focus from the click, and hand
        # it to Settings; without it GNOME shows "Stash Settings is ready" instead of raising it.
        token = self.get_display().get_app_launch_context().get_startup_notify_id(None, [])
        self.hide()
        settings_app = self.app.settings_app
        if settings_app.get_is_remote():
            settings_app.activate()
        else:
            settings_app.show_window(token)

    def warm_up(self):
        """Pay one-time, process-wide costs before the first Toggle instead of during it:
        GPU renderer start-up and pipelines, font loading + glyph cache, symbolic icons.
        Renders offscreen (nothing is shown); call after realize(). Widget layout is
        deliberately not pre-computed: measuring before the first map made every later
        open slower."""
        renderer = self.get_renderer()
        if renderer is None or self.get_visible():
            return
        fg = Gdk.RGBA(red=1, green=1, blue=1, alpha=1)
        snap = Gtk.Snapshot()
        sample = "".join(map(chr, range(32, 127))) + "…⋯—’“”✓·"
        # body text, bold title (1.05em), tabs (0.9em), group chip (0.8em)
        for weight, scale in ((Pango.Weight.NORMAL, 1.0), (Pango.Weight.BOLD, 1.0),
                              (Pango.Weight.BOLD, 1.05), (Pango.Weight.NORMAL, 0.9),
                              (Pango.Weight.BOLD, 0.9), (Pango.Weight.NORMAL, 0.8)):
            layout = self.create_pango_layout(sample)
            attrs = Pango.AttrList()
            attrs.insert(Pango.attr_weight_new(weight))
            attrs.insert(Pango.attr_scale_new(scale))
            layout.set_attributes(attrs)
            snap.append_layout(layout, fg)
        theme = Gtk.IconTheme.get_for_display(self.get_display())
        for name in ("view-more-horizontal-symbolic", "view-pin-symbolic", "emblem-system-symbolic",
                     "list-add-symbolic", "user-trash-symbolic"):
            icon = theme.lookup_icon(name, None, 16, self.get_scale_factor(),
                                     Gtk.TextDirection.NONE, 0)
            icon.snapshot_symbolic(snap, 16, 16, [fg])
        rect = Graphene.Rect().init(0, 0, 40, 40)
        rounded = Gsk.RoundedRect()
        rounded.init_from_rect(rect, 6)
        snap.append_outset_shadow(rounded, fg, 0, 6, 0, 18)   # the panel's drop shadow
        snap.push_rounded_clip(rounded)
        snap.append_color(fg, rect)
        snap.pop()
        snap.append_border(rounded, [1, 1, 1, 1], [fg] * 4)
        renderer.render_texture(snap.to_node(), None)

    # -- show / hide ----------------------------------------------------------
    def toggle(self):
        if self.get_visible():
            self.hide()
            return
        if self.tabs.get_visible_child_name() == "name":
            self._end_naming()
        if self.current_group not in self.store.groups:
            self._select_tab(None)
        self.scroller.get_vadjustment().set_value(0)
        self.present()
        self._select(0)   # after present(): the list only moves focus into a mapped window

    def on_popover_visible(self, popover, _pspec):
        self._open_popovers += 1 if popover.get_visible() else -1

    def _on_active_changed(self, *_):
        if (not self.is_active() and self._open_popovers <= 0 and not self._dragging
                and self.get_visible()):
            self.hide()

    def _on_key(self, _ctl, keyval, _code, state):
        if self._open_popovers > 0:
            return False
        if self.tabs.get_visible_child_name() == "name":
            if keyval == Gdk.KEY_Escape:
                self._end_naming()
                return True
            return False
        if keyval == Gdk.KEY_Escape:
            self.hide()
            return True
        if keyval in (Gdk.KEY_Left, Gdk.KEY_Right) and self.store.groups:
            tabs = [None] + self.store.groups
            step = 1 if keyval == Gdk.KEY_Right else -1
            self._select_tab(tabs[(tabs.index(self.current_group) + step) % len(tabs)])
            return True
        item = self.selected_item()
        if item is None:
            return False
        if keyval in ACTIVATE_KEYS:
            # Like ListBox row activation: only when a card itself has keyboard focus.
            focus = self.get_focus()
            if focus is not None and (focus is self.list or focus.get_parent() is self.list):
                self.app.paste(item)
                return True
            return False
        if keyval == Gdk.KEY_Delete:
            self.delete(item)
            return True
        if keyval in (Gdk.KEY_p, Gdk.KEY_P) and not state & Gdk.ModifierType.CONTROL_MASK:
            self.toggle_pin(item)
            return True
        return False

    # -- row actions ----------------------------------------------------------
    def toggle_pin(self, item):
        self._close_popover(item)
        self.store.toggle_pin(item.id)

    def delete(self, item):
        self._close_popover(item)
        pos = self._visible_pos(item.id)
        self.store.delete(item.id)
        if pos is not None:   # select the next item, or the previous one if it was the last
            self._select(min(pos, self.filtered.get_n_items() - 1))

    def set_item_group(self, item, name):
        self._close_popover(item)
        self.store.set_group(item.id, name)

    def _close_popover(self, item):
        card = self._cards.get(item.id)
        if card and card.popover:
            card.popover.popdown()

    # -- incremental model sync -----------------------------------------------
    def _on_store_event(self, event, item, index):
        if event == "insert":
            if item.id in self._items:   # re-copied: move to `index`
                pos = self._model_pos(item.id)
                if pos is not None:
                    self.model.remove(pos)
            self._items[item.id] = item
            self.model.splice(index, 0, [item.id])
        elif event == "remove":
            self._close_popover(item)
            pos = self._model_pos(item.id)
            if pos is not None:
                self.model.remove(pos)
            self._items.pop(item.id, None)
            if item.kind == "image" and not any(i.sha == item.sha for i in self.store.items):
                self.textures.pop(item.sha, None)
        elif event == "update":
            card = self._cards.get(item.id)
            if card:
                card.sync()
            if self.current_group is not None:   # group may have changed: re-filter this item
                pos = self._model_pos(item.id)
                if pos is not None:
                    self.model.items_changed(pos, 1, 1)
        elif event == "groups":
            if index and self.current_group == index[0]:   # renamed the open tab: follow it
                self.current_group = index[1]
                self.filter.changed(Gtk.FilterChange.DIFFERENT)
            if self.current_group not in self.store.groups:
                self.current_group = None
                self.filter.changed(Gtk.FilterChange.LESS_STRICT)
            self._rebuild_tabs()
        self._sync_empty()

    # -- list model helpers ---------------------------------------------------
    def _filter_func(self, obj):
        group = self.current_group
        return group is None or self._items[obj.get_string()].group == group

    def _on_bind(self, _factory, list_item):
        item = self._items[list_item.get_item().get_string()]
        card = list_item.get_child()
        card.bind(item)
        self._cards[item.id] = card

    def _on_unbind(self, _factory, list_item):
        card = list_item.get_child()
        if card.item and self._cards.get(card.item.id) is card:
            del self._cards[card.item.id]
        card.unbind()

    def _model_pos(self, item_id):
        if hasattr(self.model, "find"):  # GTK 4.18+
            pos = self.model.find(item_id)
            return None if pos == Gtk.INVALID_LIST_POSITION else pos
        for pos in range(self.model.get_n_items()):  # older GTK, e.g. Ubuntu 24.04
            if self.model.get_string(pos) == item_id:
                return pos
        return None

    def _visible_pos(self, item_id):
        """Position of an item in the (group-filtered) list, or None."""
        pos = self.selection.get_selected()
        if pos != Gtk.INVALID_LIST_POSITION and \
                self.filtered.get_item(pos).get_string() == item_id:
            return pos
        for pos in range(self.filtered.get_n_items()):
            if self.filtered.get_item(pos).get_string() == item_id:
                return pos
        return None

    def selected_item(self):
        obj = self.selection.get_selected_item()
        return self._items.get(obj.get_string()) if obj else None

    def _select(self, pos, select=True):
        """Select (optionally) and focus the visible item at `pos`, scrolling it into view."""
        if 0 <= pos < self.filtered.get_n_items():
            flags = Gtk.ListScrollFlags.FOCUS
            if select:
                flags |= Gtk.ListScrollFlags.SELECT
            self.list.scroll_to(pos, flags, None)
            # scroll_to only moves focus if it is already inside the list; grab_focus()
            # focuses the item scroll_to just made the list's focus item.
            self.list.grab_focus()

    # -- group tabs -----------------------------------------------------------
    def _rebuild_tabs(self):
        while child := self.tabs_box.get_first_child():
            self.tabs_box.remove(child)
        self.tab_buttons = {}
        first = None
        for name in [None] + self.store.groups:
            btn = Gtk.ToggleButton(label=name or "All", active=name == self.current_group,
                                   can_focus=False)
            btn.add_css_class("tab")
            if first:
                btn.set_group(first)
            first = first or btn
            btn.connect("toggled", lambda b, n=name: b.get_active() and self._select_tab(n))
            btn.add_controller(self._drop_target(
                lambda item_id, n=name: self.store.set_group(item_id, n or "") is not None))
            self.tabs_box.append(btn)
            self.tab_buttons[name] = btn
        self._sync_tabs_visible()

    def _sync_tabs_visible(self):
        naming = self.tabs.get_visible_child_name() == "name"
        self.tabs.set_visible(bool(self.store.groups) or self._dragging or naming)

    # -- drag and drop: onto a tab to group it, onto a card to reorder ----------
    def set_dragging(self, dragging):
        self._dragging = dragging
        self._sync_tabs_visible()
        if not dragging:
            self._autoscroll(0)

    def _card_at(self, x, y):
        """The card under (x, y) in list coordinates and whether y is in its top half.
        Points in the gaps between cards snap to the nearest card."""
        for dy in (0, -4, 4, -8, 8, -12, 12):
            w = self.list.pick(x, y + dy, Gtk.PickFlags.DEFAULT)
            while w is not None and w is not self.list:
                card = w if isinstance(w, ClipCard) else None
                if card is None and w.get_parent() is self.list and \
                        isinstance(w.get_first_child(), ClipCard):
                    card = w.get_first_child()    # in the cell's padding
                if card is not None and card.item is not None:
                    ok, p = self.list.compute_point(card, Graphene.Point().init(x, y))
                    return card, (p.y if ok else 0) < card.get_height() / 2
                w = w.get_parent()
        return None, False

    def _set_drop_line(self, card, css_class):
        if self._drop_line and self._drop_line[0] is not card:
            self._drop_line[0].show_drop_line(None)
        if card:
            card.show_drop_line(css_class)
        self._drop_line = (card, css_class) if card else None

    def _on_reorder_motion(self, _target, x, y):
        card, above = self._card_at(x, y)
        self._set_drop_line(card, "drop-above" if above else "drop-below")
        return Gdk.DragAction.MOVE

    def _on_reorder_drop(self, _target, item_id, x, y):
        card, above = self._card_at(x, y)
        self._set_drop_line(None, None)
        if card is None:
            self.set_dragging(False)
            return False
        self.reorder(item_id, card.item, above)
        return True

    def reorder(self, item_id, target, above):
        """Move `item_id` just above/below `target` (works the same inside a group tab)."""
        self.set_dragging(False)
        if item_id == target.id:
            return
        if above:
            before_id = target.id
        else:
            items = self.store.items
            i = items.index(target) + 1
            if i < len(items) and items[i].id == item_id:
                return   # already right below the target
            before_id = items[i].id if i < len(items) else None
        if self.store.move(item_id, before_id):
            pos = self._visible_pos(item_id)
            if pos is not None:
                self._select(pos)

    def _on_drag_motion(self, _ctl, _x, y):
        # Near the top/bottom edge of the list: scroll, faster the closer you get.
        edge, height = 48, self.scroller.get_height()
        if y < edge:
            self._autoscroll(-(edge - y) / edge)
        elif y > height - edge:
            self._autoscroll((y - (height - edge)) / edge)
        else:
            self._autoscroll(0)

    def _autoscroll(self, speed):
        self._scroll_speed = speed
        if speed and not self._scroll_source:
            self._scroll_source = GLib.timeout_add(16, self._autoscroll_tick)

    def _autoscroll_tick(self):
        if not self._scroll_speed:
            self._scroll_source = 0
            return GLib.SOURCE_REMOVE
        adj = self.scroller.get_vadjustment()
        adj.set_value(adj.get_value() + self._scroll_speed * 18)
        return GLib.SOURCE_CONTINUE

    def _drop_target(self, on_drop):
        def drop(_target, item_id, _x, _y):
            ok = bool(on_drop(item_id))
            # The dropped card may be filtered out and recycled before its drag-end fires.
            self.set_dragging(False)
            return ok
        target = Gtk.DropTarget.new(GObject.TYPE_STRING, Gdk.DragAction.MOVE)
        target.connect("drop", drop)
        return target

    def ask_group_name(self, item_id):
        """Show the inline name box; the new group gets `item_id` (if any) once named."""
        self._pending_item = item_id
        self.name_entry.set_text("")
        self.tabs.set_visible_child_name("name")
        self.tabs.set_visible(True)
        self.name_entry.grab_focus()
        return True

    def _on_group_name(self, entry):
        name = self.store.add_group(entry.get_text())
        if name and self._pending_item:
            self.store.set_group(self._pending_item, name)
        self._end_naming()

    def _end_naming(self):
        self._pending_item = None
        self.tabs.set_visible_child_name("tabs")
        self._sync_tabs_visible()
        pos = self.selection.get_selected()
        self._select(0 if pos == Gtk.INVALID_LIST_POSITION else pos, select=False)

    def _select_tab(self, name):
        if name != self.current_group:
            self.current_group = name
            self.filter.changed(Gtk.FilterChange.DIFFERENT)
            self._sync_empty()
        btn = self.tab_buttons.get(name)
        if btn and not btn.get_active():
            btn.set_active(True)
        if self.get_visible():
            self._select(0)

    def _sync_empty(self):
        has_items = self.filtered.get_n_items() > 0
        self.empty.set_label(EMPTY_TEXT if self.current_group is None else EMPTY_GROUP_TEXT)
        self.stack.set_visible_child_name("list" if has_items else "empty")
        self.clear_btn.set_sensitive(any(not i.pinned for i in self.store.items))

    # -- thumbnails: decoded once, off the main thread ------------------------
    def load_texture(self, sha, picture, wanted=lambda: True):
        """Show the thumbnail for `sha` in `picture`; `wanted()` says if the (recycled)
        picture still shows that image once decoding finishes."""
        texture = self.textures.get(sha)
        if texture:
            _show_thumb(picture, texture)
            return

        def work():
            data = self.store.image_bytes(sha)
            try:
                tex = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data)) if data else None
            except GLib.Error:
                tex = None
            GLib.idle_add(done, tex)

        def done(tex):
            if tex:
                self.textures[sha] = tex
                if wanted():
                    _show_thumb(picture, tex)
            return GLib.SOURCE_REMOVE

        threading.Thread(target=work, daemon=True).start()


THUMB_MAX_WIDTH = 250  # card content width


def _show_thumb(picture, tex):
    # Size the picture to the scaled image so there's no empty band around it.
    w, h = tex.get_width(), tex.get_height()
    picture.set_size_request(-1, max(1, int(min(THUMB_HEIGHT, h, h * THUMB_MAX_WIDTH / w))))
    picture.set_paintable(tex)
