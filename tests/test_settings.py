import json
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from winclip import settings  # noqa: E402
from winclip.store import Store  # noqa: E402


class SettingsFileTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["WINCLIP_CONFIG_DIR"] = self.tmp.name

    def tearDown(self):
        del os.environ["WINCLIP_CONFIG_DIR"]
        self.tmp.cleanup()

    def test_defaults_when_missing(self):
        self.assertEqual(settings.load(), settings.DEFAULTS)

    def test_round_trip(self):
        s = dict(settings.DEFAULTS, max_items=0, auto_delete_after=3600, store_images=False)
        settings.save(s)
        self.assertEqual(settings.load(), s)

    def test_bad_values_fall_back_to_defaults(self):
        with open(settings.settings_path(), "w") as f:
            json.dump({"max_items": "lots", "auto_delete_after": -5,
                       "store_images": 1, "clear_on_restart": False, "junk": 1}, f)
        loaded = settings.load()
        self.assertEqual(loaded["max_items"], 25)
        self.assertEqual(loaded["auto_delete_after"], 0)
        self.assertIs(loaded["store_images"], True)
        self.assertIs(loaded["clear_on_restart"], False)
        self.assertNotIn("junk", loaded)

    def test_corrupt_file(self):
        with open(settings.settings_path(), "w") as f:
            f.write("{nope")
        self.assertEqual(settings.load(), settings.DEFAULTS)


class StoreSettingsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(os.path.join(self.tmp.name, "d"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_lower_cap_trims_oldest_unpinned(self):
        for n in range(10):
            self.store.add_text(f"t{n}")
        self.store.toggle_pin(self.store.items[-1].id)  # pin oldest "t0"
        self.store.set_max_unpinned(3)
        self.assertEqual([i.text for i in self.store.items], ["t9", "t8", "t7", "t0"])

    def test_unlimited(self):
        self.store.set_max_unpinned(0)
        for n in range(100):
            self.store.add_text(f"t{n}")
        self.assertEqual(len(self.store.items), 100)

    def test_prune_older_than_keeps_pinned_and_recent(self):
        old, pinned, new = (self.store.add_text(t) for t in ("old", "pinned", "new"))
        old.created = pinned.created = time.time() - 7200
        self.store.toggle_pin(pinned.id)
        self.store.prune_older_than(time.time() - 3600)
        self.assertEqual([i.text for i in self.store.items], ["new", "pinned"])

    def test_recopy_refreshes_age(self):
        item = self.store.add_text("again")
        item.created = time.time() - 7200
        self.store.add_text("again")
        self.store.prune_older_than(time.time() - 3600)
        self.assertEqual([i.text for i in self.store.items], ["again"])

    def test_boot_id_round_trip(self):
        self.store.boot_id = "boot-1"
        self.store.add_text("x")
        self.store.save()
        fresh = Store(self.store.data_dir)
        fresh.load()
        self.assertEqual(fresh.saved_boot_id, "boot-1")


if __name__ == "__main__":
    unittest.main()
