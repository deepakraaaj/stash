import os
import stat
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from winclip.store import MAX_TEXT_BYTES, MAX_UNPINNED, Store  # noqa: E402

PNG_A = b"\x89PNG\r\n\x1a\nAAAA"
PNG_B = b"\x89PNG\r\n\x1a\nBBBB"


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = os.path.join(self.tmp.name, "winclip")
        self.store = Store(self.dir)
        self.events = []
        self.store.connect(lambda ev, item, idx: self.events.append((ev, item.id, idx)))

    def tearDown(self):
        self.tmp.cleanup()

    def texts(self, store=None):
        return [i.text for i in (store or self.store).items]

    def test_add_newest_first(self):
        self.store.add_text("a")
        self.store.add_text("b")
        self.assertEqual(self.texts(), ["b", "a"])

    def test_dedup_moves_to_top(self):
        a = self.store.add_text("a")
        self.store.add_text("b")
        again = self.store.add_text("a")
        self.assertIs(again, a)
        self.assertEqual(self.texts(), ["a", "b"])
        self.assertEqual(self.events[-1], ("insert", a.id, 0))

    def test_dedup_already_on_top_is_noop(self):
        self.store.add_text("a")
        n = len(self.events)
        self.store.add_text("a")
        self.assertEqual(len(self.store.items), 1)
        self.assertEqual(len(self.events), n)

    def test_image_dedup(self):
        a = self.store.add_image(PNG_A)
        self.store.add_image(PNG_B)
        self.assertIs(self.store.add_image(PNG_A), a)
        self.assertEqual(len(self.store.items), 2)
        self.assertEqual(self.store.items[0].kind, "image")
        self.assertEqual(self.store.image_bytes(a.sha), PNG_A)

    def test_ignores_empty_whitespace_and_huge_text(self):
        self.assertIsNone(self.store.add_text(""))
        self.assertIsNone(self.store.add_text(" \n\t "))
        self.assertIsNone(self.store.add_text("x" * (MAX_TEXT_BYTES + 1)))
        self.assertIsNotNone(self.store.add_text("x" * MAX_TEXT_BYTES))
        self.assertEqual(len(self.store.items), 1)

    def test_cap_drops_oldest_unpinned(self):
        for n in range(MAX_UNPINNED + 5):
            self.store.add_text(str(n))
        self.assertEqual(len(self.store.items), MAX_UNPINNED)
        self.assertEqual(self.store.items[-1].text, "5")
        self.assertIn(("remove",), {e[:1] for e in self.events})

    def test_pinned_never_evicted_and_keep_position(self):
        first = self.store.add_text("pinned")
        self.store.toggle_pin(first.id)
        for n in range(MAX_UNPINNED * 2):
            self.store.add_text(str(n))
        self.assertIn(first, self.store.items)
        self.assertEqual(self.store.items[-1], first)  # oldest position, not evicted
        self.assertEqual(sum(not i.pinned for i in self.store.items), MAX_UNPINNED)

    def test_unpin_reapplies_cap(self):
        first = self.store.add_text("old")
        self.store.toggle_pin(first.id)
        for n in range(MAX_UNPINNED):
            self.store.add_text(str(n))
        self.store.toggle_pin(first.id)
        self.assertNotIn(first, self.store.items)
        self.assertEqual(len(self.store.items), MAX_UNPINNED)

    def test_toggle_pin_and_delete(self):
        a = self.store.add_text("a")
        self.assertTrue(self.store.toggle_pin(a.id).pinned)
        self.assertFalse(self.store.toggle_pin(a.id).pinned)
        self.store.delete(a.id)
        self.assertEqual(self.store.items, [])
        self.assertEqual(self.events[-1], ("remove", a.id, None))

    def test_clear_unpinned_keeps_pinned(self):
        a = self.store.add_text("a")
        self.store.add_text("b")
        self.store.add_image(PNG_A)
        self.store.toggle_pin(a.id)
        self.store.clear_unpinned()
        self.assertEqual(self.store.items, [a])

    def test_persistence_round_trip_and_permissions(self):
        a = self.store.add_text("héllo\nworld")
        img = self.store.add_image(PNG_A)
        self.store.toggle_pin(a.id)
        self.store.save()

        self.assertEqual(stat.S_IMODE(os.stat(self.dir).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, "images")).st_mode), 0o700)
        self.assertEqual(stat.S_IMODE(os.stat(os.path.join(self.dir, "history.json")).st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(os.stat(self.store.image_path(img.sha)).st_mode), 0o600)

        loaded = Store(self.dir)
        loaded.load()
        self.assertEqual(loaded.items, self.store.items)
        self.assertEqual(loaded.image_bytes(img.sha), PNG_A)
        self.assertTrue(loaded.items[1].pinned)

    def test_save_removes_orphan_images(self):
        img = self.store.add_image(PNG_A)
        self.store.save()
        self.store.delete(img.id)
        self.store.save()
        self.assertFalse(os.path.exists(self.store.image_path(img.sha)))
        self.assertEqual(os.listdir(os.path.join(self.dir, "images")), [])

    def test_load_missing_or_corrupt(self):
        s = Store(self.dir)
        s.load()
        self.assertEqual(s.items, [])
        os.makedirs(self.dir)
        with open(os.path.join(self.dir, "history.json"), "w") as f:
            f.write("{not json")
        s.load()
        self.assertEqual(s.items, [])


if __name__ == "__main__":
    unittest.main()
