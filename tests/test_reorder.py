import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from winclip.store import Store  # noqa: E402


class ReorderTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "d"))
        for t in ["a", "b", "c", "d"]:
            self.store.add_text(t)          # items: d c b a
        self.by = {i.text: i for i in self.store.items}
        self.events = []
        self.store.connect(lambda ev, item, idx: self.events.append((ev, item.text, idx)))

    def tearDown(self):
        self.tmp.cleanup()

    def order(self):
        return [i.text for i in self.store.items]

    def test_move_down_before_item(self):
        self.store.move(self.by["d"].id, self.by["a"].id)
        self.assertEqual(self.order(), ["c", "b", "d", "a"])
        self.assertEqual(self.events, [("insert", "d", 2)])

    def test_move_up_before_item(self):
        self.store.move(self.by["a"].id, self.by["c"].id)
        self.assertEqual(self.order(), ["d", "a", "c", "b"])

    def test_move_to_end(self):
        self.store.move(self.by["d"].id, None)
        self.assertEqual(self.order(), ["c", "b", "a", "d"])

    def test_move_onto_itself_is_noop(self):
        self.assertIsNone(self.store.move(self.by["b"].id, self.by["b"].id))
        self.assertEqual(self.order(), ["d", "c", "b", "a"])
        self.assertEqual(self.events, [])

    def test_new_copy_still_goes_on_top(self):
        self.store.move(self.by["d"].id, None)
        self.store.add_text("e")
        self.assertEqual(self.order(), ["e", "c", "b", "a", "d"])

    def test_order_persists(self):
        self.store.move(self.by["a"].id, self.by["d"].id)
        self.store.save()
        fresh = Store(self.store.data_dir)
        fresh.load()
        self.assertEqual([i.text for i in fresh.items], ["a", "d", "c", "b"])


if __name__ == "__main__":
    unittest.main()
