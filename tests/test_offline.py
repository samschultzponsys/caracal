# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import os
import tempfile
import time
import unittest
import unittest.mock

from caracal import offline


def write(path, text, age=0):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        fh.write(text)
    if age:
        t = time.time() - age
        os.utime(path, (t, t))


def read(path):
    with open(path) as fh:
        return fh.read()


class SyncTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        p = unittest.mock.patch.dict(os.environ, {"XDG_DATA_HOME": os.path.join(self.tmp.name, "data")})
        p.start()
        self.addCleanup(p.stop)
        self.remote = os.path.join(self.tmp.name, "share", "Projects")
        self.local = os.path.join(self.tmp.name, "Offline", "Projects")
        os.makedirs(self.remote)
        self.item = {"id": "pair1", "remote": self.remote, "local": self.local}
        self.trashed = []

    def sync(self, **kw):
        return offline.sync(self.item, trash=lambda p: (self.trashed.append(p), os.remove(p)), **kw)

    def R(self, rel):
        return os.path.join(self.remote, rel)

    def L(self, rel):
        return os.path.join(self.local, rel)

    def test_first_sync_downloads_then_both_ways(self):
        write(self.R("a.txt"), "A", age=100)
        write(self.R("sub/b.txt"), "B", age=100)
        write(self.R("sub/deep/c.txt"), "C", age=100)
        r = self.sync()
        self.assertEqual(r["down"], 3)
        self.assertEqual(read(self.L("sub/deep/c.txt")), "C")
        self.assertEqual(self.sync()["down"] + self.sync()["up"], 0)     # steady
        write(self.L("a.txt"), "A2")                                     # edit here
        write(self.R("sub/b.txt"), "B2")                                 # edit there
        write(self.L("new.txt"), "N")
        r = self.sync()
        self.assertEqual((r["up"], r["down"], r["conflicts"]), (2, 1, 0))
        self.assertEqual(read(self.R("a.txt")), "A2")
        self.assertEqual(read(self.L("sub/b.txt")), "B2")
        self.assertEqual(read(self.R("new.txt")), "N")

    def test_conflict_keeps_both(self):
        write(self.R("doc.txt"), "base", age=100)
        self.sync()
        write(self.L("doc.txt"), "mine!")
        write(self.R("doc.txt"), "theirs")
        r = self.sync()
        self.assertEqual(r["conflicts"], 1)
        self.assertEqual(read(self.L("doc.txt")), "theirs")
        names = os.listdir(self.remote)
        conflict = next(n for n in names if "conflict from this computer" in n)
        self.assertEqual(read(self.R(conflict)), "mine!")
        self.assertEqual(read(self.L(conflict)), "mine!")
        self.assertEqual(self.sync()["conflicts"], 0)

    def test_deletions_both_ways_and_edit_beats_delete(self):
        for n in ("x.txt", "y.txt", "z.txt", "keep/k.txt"):
            write(self.R(n), n, age=100)
        self.sync()
        os.remove(self.R("x.txt"))                 # deleted on the share
        os.remove(self.L("y.txt"))                 # deleted here
        os.remove(self.R("z.txt"))                 # deleted there, but edited here
        write(self.L("z.txt"), "edited")
        r = self.sync()
        self.assertFalse(os.path.exists(self.L("x.txt")))
        self.assertEqual(self.trashed, [self.L("x.txt")])
        self.assertFalse(os.path.exists(self.R("y.txt")))
        self.assertEqual(read(self.R("z.txt")), "edited")
        self.assertEqual(r["deleted"], 2)

    def test_folder_deleted_on_share(self):
        write(self.R("old/a.txt"), "a", age=100)
        write(self.R("old/b/c.txt"), "c", age=100)
        write(self.R("other.txt"), "o", age=100)
        write(self.R("more.txt"), "m", age=100)
        self.sync()
        import shutil
        shutil.rmtree(self.R("old"))
        self.sync()
        self.assertFalse(os.path.exists(self.L("old")))

    def test_empty_share_is_not_trusted(self):
        for n in ("1", "2", "3", "4"):
            write(self.R(n + ".txt"), n, age=100)
        self.sync()
        for n in ("1", "2", "3", "4"):
            os.remove(self.R(n + ".txt"))          # looks like an unmounted share
        with self.assertRaises(offline.SyncError):
            self.sync()
        self.assertEqual(len(os.listdir(self.local)), 4)   # nothing deleted here

    def test_unreachable(self):
        self.item["remote"] = os.path.join(self.tmp.name, "missing")
        with self.assertRaises(offline.SyncError):
            self.sync()

    def test_registry(self):
        class S:
            d = {}

            def value(self, k, default=None):
                return self.d.get(k, default)

            def setValue(self, k, v):
                self.d[k] = v
        s = S()
        it = offline.add(s, "/mnt/nas/Projects/", root="/home/sam/Offline")
        self.assertEqual(it["local"], "/home/sam/Offline/Projects")
        self.assertIs(offline.add(s, "/mnt/nas/Projects")["id"] == it["id"], True)
        self.assertEqual(offline.find(s, "/mnt/nas/Projects/x/y")["id"], it["id"])
        self.assertEqual(offline.find(s, "/home/sam/Offline/Projects")["id"], it["id"])
        offline.remove(s, it["id"])
        self.assertEqual(offline.load(s), [])


if __name__ == "__main__":
    unittest.main()


class RootTest(unittest.TestCase):
    """Offline copies sit next to the drives: /mnt/Offline, or ~/Offline with home drives."""

    class S(dict):
        def value(self, k, default=None):
            return self.get(k, default)

    def test_follows_drive_folder(self):
        self.assertEqual(offline.root(self.S()), "/mnt/Offline")
        self.assertEqual(offline.root(self.S({"locations/root": "mnt"})), "/mnt/Offline")
        self.assertEqual(offline.root(self.S({"locations/root": "home"})),
                         os.path.expanduser("~/Offline"))

    def test_preference_wins(self):
        s = self.S({"locations/root": "mnt", "offline/root": "~/Copies"})
        self.assertEqual(offline.root(s), os.path.expanduser("~/Copies"))


class ExtrasTest(unittest.TestCase):
    class S(dict):
        def value(self, k, default=None):
            return self.get(k, default)

        def setValue(self, k, v):
            self[k] = v

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_move(self):
        s = self.S()
        local = os.path.join(self.tmp.name, "a", "Projects")
        os.makedirs(local)
        with open(os.path.join(local, "f.txt"), "w") as fh:
            fh.write("x")
        it = offline.add(s, "/mnt/nas/Projects", local=local)
        dest = offline.move(s, it["id"], os.path.join(self.tmp.name, "b"))
        self.assertEqual(dest, os.path.join(self.tmp.name, "b", "Projects"))
        self.assertTrue(os.path.isfile(os.path.join(dest, "f.txt")))
        self.assertFalse(os.path.exists(local))
        self.assertEqual(offline.load(s)[0]["local"], dest)
        # same folder → nothing; into itself → refused; a name already there → (2)
        self.assertEqual(offline.move(s, it["id"], os.path.join(self.tmp.name, "b")), dest)
        with self.assertRaises(OSError):
            offline.move(s, it["id"], os.path.join(dest, "inside"))
        os.makedirs(os.path.join(self.tmp.name, "c", "Projects"))
        self.assertEqual(offline.move(s, it["id"], os.path.join(self.tmp.name, "c")),
                         os.path.join(self.tmp.name, "c", "Projects (2)"))

    def test_limit(self):
        self.assertEqual(offline.limit_bytes(self.S()), 0)
        self.assertEqual(offline.limit_bytes(self.S({"offline/limit_gb": "2"})), 2 * 1024 ** 3)
        self.assertFalse(offline.over_limit(10, 10, 0))
        self.assertFalse(offline.over_limit(10, 10, 20))
        self.assertTrue(offline.over_limit(10, 11, 20))

    def test_newly_reachable(self):
        items = [{"id": "a", "remote": "/mnt/nas/Projects", "local": "/x"},
                 {"id": "b", "remote": "/home/me/elsewhere", "local": "/y"}]
        mounted = set()
        before = {}
        mps = ["/mnt/nas", "/mnt/nas2", ""]
        self.assertEqual(offline.newly_reachable(items, mps, mounted.__contains__, before), [])
        self.assertEqual(before, {"a": False})          # b has no known drive
        mounted.add("/mnt/nas")
        self.assertEqual([i["id"] for i in offline.newly_reachable(
            items, mps, mounted.__contains__, before)], ["a"])
        self.assertEqual(offline.newly_reachable(items, mps, mounted.__contains__, before), [])
        self.assertEqual(offline.mount_of("/mnt/nas2/x", mps), "/mnt/nas2")
