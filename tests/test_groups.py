import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from winclip.store import Store  # noqa: E402


class GroupsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "d"))
        self.events = []
        self.store.connect(lambda ev, item, idx: self.events.append(ev))

    def tearDown(self):
        self.tmp.cleanup()

    def test_add_group_rejects_empty_and_duplicates(self):
        self.assertEqual(self.store.add_group("  Work "), "Work")
        self.assertIsNone(self.store.add_group("Work"))
        self.assertIsNone(self.store.add_group("   "))
        self.assertEqual(self.store.groups, ["Work"])
        self.assertIn("groups", self.events)

    def test_set_group_pins_item(self):
        self.store.add_group("Work")
        item = self.store.add_text("hello")
        self.store.set_group(item.id, "Work")
        self.assertEqual(item.group, "Work")
        self.assertTrue(item.pinned)

    def test_set_unknown_group_is_ignored(self):
        item = self.store.add_text("hello")
        self.assertIsNone(self.store.set_group(item.id, "Nope"))
        self.assertEqual(item.group, "")

    def test_unpin_leaves_group(self):
        self.store.add_group("Work")
        item = self.store.add_text("hello")
        self.store.set_group(item.id, "Work")
        self.store.toggle_pin(item.id)
        self.assertEqual(item.group, "")
        self.assertFalse(item.pinned)

    def test_grouped_items_survive_clear(self):
        self.store.add_group("Work")
        keep = self.store.add_text("keep")
        self.store.set_group(keep.id, "Work")
        self.store.add_text("drop")
        self.store.clear_unpinned()
        self.assertEqual([i.text for i in self.store.items], ["keep"])

    def test_rename_group_moves_items(self):
        self.store.add_group("Work")
        self.store.add_group("Code")
        item = self.store.add_text("hello")
        self.store.set_group(item.id, "Work")
        self.assertFalse(self.store.rename_group("Work", "Code"))   # name taken
        self.assertTrue(self.store.rename_group("Work", "Office"))
        self.assertEqual(self.store.groups, ["Office", "Code"])
        self.assertEqual(item.group, "Office")

    def test_delete_group_keeps_items_pinned(self):
        self.store.add_group("Work")
        item = self.store.add_text("hello")
        self.store.set_group(item.id, "Work")
        self.store.delete_group("Work")
        self.assertEqual(self.store.groups, [])
        self.assertEqual(item.group, "")
        self.assertTrue(item.pinned)

    def test_persistence(self):
        self.store.add_group("Work")
        item = self.store.add_text("hello")
        self.store.set_group(item.id, "Work")
        self.store.save()
        fresh = Store(self.store.data_dir)
        fresh.load()
        self.assertEqual(fresh.groups, ["Work"])
        self.assertEqual(fresh.items[0].group, "Work")

    def test_old_history_without_groups_loads(self):
        os.makedirs(self.store.data_dir)
        with open(os.path.join(self.store.data_dir, "history.json"), "w") as f:
            f.write('{"version":1,"items":[{"id":"a","kind":"text","sha":"a","text":"x",'
                    '"pinned":true,"created":1}]}')
        self.store.load()
        self.assertEqual(self.store.groups, [])
        self.assertEqual(self.store.items[0].group, "")


if __name__ == "__main__":
    unittest.main()
