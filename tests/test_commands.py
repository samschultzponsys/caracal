import unittest

from caracal import commands
from caracal.commands import Command


class ScoreTest(unittest.TestCase):
    def test_score(self):
        self.assertEqual(commands.score("xyz", "New folder"), 0)
        self.assertGreater(commands.score("nf", "New folder"), 0)
        self.assertGreater(commands.score("new", "New folder"), commands.score("new", "Renew all"))
        self.assertGreater(commands.score("fold", "New folder"), commands.score("nfo", "New folder") - 1000)

    def test_rank(self):
        cs = [Command("Refresh", None, "View"), Command("New folder", None, "File"),
              Command("Network", None, "Go to"), Command("Trash", None, "Go to", words="recycle bin")]
        self.assertEqual(commands.rank("new", cs)[0].title, "New folder")
        self.assertEqual(commands.rank("recycle", cs)[0].title, "Trash")
        self.assertEqual(commands.rank("go net", cs)[0].title, "Network")
        self.assertEqual(len(commands.rank("", cs)), 4)


class TagRegistryTest(unittest.TestCase):
    def test_record_and_check(self):
        import os
        import tempfile
        from caracal.explorer import tags

        class S(dict):
            def value(self, k, default=None):
                return self.get(k, default)

            def setValue(self, k, v):
                self[k] = v
        s = S()
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a")
            open(f, "w").close()
            tags.record(s, f, ["red"])
            tags.record(s, os.path.join(d, "gone"), ["red", "work"])
            s["explorer/tags_used"] = '["work"]'
            self.assertEqual(tags.in_use(s), ["red", "work"])
            self.assertEqual(sorted(tags.tagged(s, "RED", check=False)), sorted([f, os.path.join(d, "gone")]))
            # checking drops the missing file and the file whose tag is gone (no xattr here)
            paths, changed = tags.check_items(tags._items(s), "red")
            self.assertNotIn(os.path.join(d, "gone"), changed)
            tags.record(s, f, [])
            self.assertEqual(tags.tagged(s, "red", check=False), [os.path.join(d, "gone")])


if __name__ == "__main__":
    unittest.main()


class ShortcutsTest(unittest.TestCase):
    def test_keys_and_conflicts(self):
        from caracal import shortcuts

        class S(dict):
            def value(self, k, default=None):
                return self.get(k, default)

            def setValue(self, k, v):
                self[k] = v

            def remove(self, k):
                self.pop(k, None)
        s = S()
        self.assertEqual(shortcuts.keys(s, "refresh"), ("F5", "Ctrl+R"))
        shortcuts.set_keys(s, "refresh", ["F9"])
        self.assertEqual(shortcuts.keys(s, "refresh"), ("F9",))
        self.assertEqual(shortcuts.keys(s, "refresh", custom=False), ("F5", "Ctrl+R"))
        shortcuts.set_keys(s, "refresh", [])
        self.assertEqual(shortcuts.keys(s, "refresh"), ())
        shortcuts.set_keys(s, "refresh", ["F5", "Ctrl+R"])
        self.assertNotIn("shortcuts/refresh", s)
        self.assertEqual(shortcuts.conflicts({"a": ("F5",), "b": ("f5", "F6")}), {"f5": ["a", "b"]})
        ids = [c[0] for c in shortcuts.CATALOG]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertFalse(shortcuts.conflicts(shortcuts.DEFAULTS))
