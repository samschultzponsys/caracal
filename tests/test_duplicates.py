# Copyright 2026 Spazcat Enterprises
# SPDX-License-Identifier: Apache-2.0
import json
import os
import tempfile
import unittest
import unittest.mock

from caracal import duplicates, user_mounts
from caracal.user_mounts import Location


def cloud(name, url, mp, state="connected", loc_id=None):
    return Location({"id": loc_id or ("id-" + mp.strip("/").replace("/", "-")), "type": "cloud",
                     "name": name, "url": url, "server": url, "mount_point": mp}, state)


class FakeSettings:
    def __init__(self, d=None):
        self.d = dict(d or {})

    def value(self, k, default=None):
        return self.d.get(k, default)

    def setValue(self, k, v):
        self.d[k] = v


class FindTest(unittest.TestCase):
    def test_host_of(self):
        h = duplicates.host_of
        self.assertEqual(h("https://drive.spazcat.com/remote.php/dav/files/sam/"), "drive.spazcat.com")
        self.assertEqual(h("https://WWW.Example.com:8443/x"), "example.com")
        self.assertEqual(h("sam@nas.local:/volume1"), "nas.local")
        self.assertEqual(h("nas:/share"), "nas")
        self.assertEqual(h(""), "")

    def test_outside_rclone_service(self):
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/remote.php/dav/files/sam/",
                    "/home/sam/SpazcatDrive2")
        unit = {"unit": "rclone-filerun.service", "mount_point": "/home/sam/SpazcatDrive",
                "active": True, "section": {"type": "webdav", "url": "https://drive.spazcat.com/dav"}}
        other = {"unit": "rclone-other.service", "mount_point": "/home/sam/Other",
                 "active": True, "section": {"type": "webdav", "url": "https://elsewhere.org/"}}
        found = duplicates.find([loc], units=[unit, other], syncs=[], mounts=[
            {"path": "/home/sam/SpazcatDrive", "fstype": "fuse.rclone", "source": "filerun:"},
            {"path": "/home/sam/SpazcatDrive2", "fstype": "fuse.rclone", "source": "loc:"}])
        self.assertEqual(len(found), 1)
        d = found[0]
        self.assertEqual((d["other_kind"], d["unit"], d["mount_point"]),
                         ("unit", "rclone-filerun.service", "/home/sam/SpazcatDrive"))
        self.assertIs(d["loc"], loc)

    def test_plain_mount_and_two_locations(self):
        a = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", "/mnt/SpazcatDrive")
        b = cloud("Spazcat Drive 2", "https://drive.spazcat.com/dav", "/home/sam/SD2",
                  state="disconnected")
        found = duplicates.find([a, b], units=[], syncs=[], mounts=[
            {"path": "/home/sam/dav", "fstype": "davfs", "source": "https://drive.spazcat.com/dav"}])
        kinds = sorted((d["other_kind"], d["mount_point"]) for d in found)
        self.assertEqual(kinds, [("location", "/home/sam/SD2"), ("mount", "/home/sam/dav")])
        loc_dup = next(d for d in found if d["other_kind"] == "location")
        self.assertIs(loc_dup["loc"], a)          # the connected one is kept

    def test_different_folders_on_one_server_are_not_duplicates(self):
        a = cloud("Sam", "https://drive.spazcat.com/dav/files/sam/", "/mnt/Sam")
        b = cloud("Team", "https://drive.spazcat.com/dav/files/team/", "/mnt/Team")
        self.assertEqual(duplicates.find([a, b], units=[], mounts=[], syncs=[]), [])


class SyncFolderTest(unittest.TestCase):
    def test_nextcloud_desktop_folder(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        os.makedirs(os.path.join(tmp.name, "Nextcloud"))
        with open(os.path.join(tmp.name, "Nextcloud", "nextcloud.cfg"), "w") as fh:
            fh.write("[General]\nx=1\n[Accounts]\n0\\url=https://drive.spazcat.com\n"
                     "0\\Folders\\1\\localPath=/home/sam/SpazcatDrive/\n"
                     "0\\Folders\\1\\targetPath=/\n")
        found = duplicates.sync_folders(tmp.name)
        self.assertEqual(found, [{"app": "Nextcloud", "url": "https://drive.spazcat.com",
                                  "host": "drive.spazcat.com", "path": "/home/sam/SpazcatDrive"}])
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/remote.php/dav/files/sam/",
                    "/home/sam/SpazcatDrive2")
        dups = duplicates.find([loc], units=[], mounts=[], syncs=found)
        self.assertEqual([(d["other_kind"], d["mount_point"]) for d in dups],
                         [("sync", "/home/sam/SpazcatDrive")])


class MoveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_move_saves_new_folder_and_removes_empty_old(self):
        old = os.path.join(self.tmp.name, "SpazcatDrive2")
        new = os.path.join(self.tmp.name, "SpazcatDrive")
        os.makedirs(old)
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", old)
        saved = {}
        with unittest.mock.patch.object(user_mounts, "stop_and_wait", return_value=True), \
                unittest.mock.patch.object(user_mounts, "save",
                                           side_effect=lambda spec, pw, connect: saved.update(spec) or Location(spec)), \
                unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", return_value=False):
            out = duplicates.move(loc, new)
        self.assertEqual(saved["mount_point"], new)
        self.assertEqual(out.mount_point, new)
        self.assertFalse(os.path.exists(old))

    def test_move_waits_for_a_slow_stop(self):
        old = os.path.join(self.tmp.name, "SD2")
        os.makedirs(old)
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", old)
        states = iter(["deactivating"] * 3 + ["inactive"])
        calls = []

        def fake(*a, **k):
            calls.append(a)
            return unittest.mock.Mock(stdout=next(states) + "\n" if a[0] == "is-active" else "")
        with unittest.mock.patch.object(user_mounts, "systemctl", side_effect=fake), \
                unittest.mock.patch("time.sleep"):
            self.assertTrue(user_mounts.stop_and_wait("caracal-x.service"))
        self.assertEqual(calls[0], ("stop", "--no-block", "caracal-x.service"))
        # still stopping when time runs out: nothing is moved or saved
        with unittest.mock.patch.object(user_mounts, "stop_and_wait", return_value=False), \
                unittest.mock.patch.object(user_mounts, "save") as save, \
                self.assertRaises(user_mounts.LocationError):
            duplicates.move(loc, os.path.join(self.tmp.name, "new"))
        save.assert_not_called()

    def test_move_refuses_non_empty_folder(self):
        busy = os.path.join(self.tmp.name, "busy")
        os.makedirs(busy)
        open(os.path.join(busy, "file"), "w").close()
        loc = cloud("X", "https://x/", os.path.join(self.tmp.name, "x"))
        with unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", return_value=False), \
                self.assertRaises(user_mounts.LocationError):
            duplicates.move(loc, busy)
        self.assertTrue(os.path.exists(os.path.join(busy, "file")))   # untouched

    def test_stop_other_unit_keeps_files(self):
        mp = os.path.join(self.tmp.name, "old")
        os.makedirs(mp)
        calls = []
        dup = {"other_kind": "unit", "unit": "rclone-filerun.service", "mount_point": mp}
        with unittest.mock.patch.object(user_mounts, "systemctl",
                                        side_effect=lambda *a, **k: calls.append(a)), \
                unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", return_value=False):
            duplicates.stop_other(dup)
        self.assertEqual(calls, [("disable", "--now", "rclone-filerun.service")])
        self.assertFalse(os.path.exists(mp))      # the empty folder is gone
        os.makedirs(mp)
        open(os.path.join(mp, "keep.txt"), "w").close()
        with unittest.mock.patch.object(user_mounts, "systemctl"), \
                unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", return_value=False):
            duplicates.stop_other(dup)
        self.assertTrue(os.path.exists(os.path.join(mp, "keep.txt")))   # never deleted

    def test_rewrite_paths(self):
        s = FakeSettings({
            "explorer/pinned": json.dumps(["/home/sam/SD2", "/home/sam/SD2/Work", "/other"]),
            "index/folders": json.dumps(["/home/sam/SD2/Photos"]),
            "explorer/saved_searches": json.dumps([{"id": "1", "query": "x", "folder": "/home/sam/SD2"}]),
            "explorer/folder_prefs": json.dumps({"/home/sam/SD2/Work": {"view": "icons"}})})
        duplicates.rewrite_paths(s, "/home/sam/SD2", "/mnt/SpazcatDrive")
        self.assertEqual(json.loads(s.d["explorer/pinned"]),
                         ["/mnt/SpazcatDrive", "/mnt/SpazcatDrive/Work", "/other"])
        self.assertEqual(json.loads(s.d["index/folders"]), ["/mnt/SpazcatDrive/Photos"])
        self.assertEqual(json.loads(s.d["explorer/saved_searches"])[0]["folder"], "/mnt/SpazcatDrive")
        self.assertIn("/mnt/SpazcatDrive/Work", json.loads(s.d["explorer/folder_prefs"]))

    def test_suggested_folder(self):
        loc = cloud("Spazcat Drive", "https://x/", "/home/sam/SD2")
        self.assertEqual(duplicates.suggested_folder(loc), "/mnt/SpazcatDrive")


if __name__ == "__main__":
    unittest.main()


class TidyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.home = os.path.join(self.tmp.name, "home")
        self.mnt = os.path.join(self.tmp.name, "mnt")
        os.makedirs(self.home)
        os.makedirs(self.mnt)
        p = unittest.mock.patch.object(duplicates.fsinfo, "is_mounted", lambda p: False)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.tmp.cleanup)

    def _tidy(self, locs, **kw):
        with unittest.mock.patch.object(duplicates, "suggested_folder",
                                        lambda loc, prefer="mnt": os.path.join(
                                            self.mnt if prefer == "mnt" else self.home,
                                            "SpazcatDrive")):
            return duplicates.tidy(locs, home=self.home, bases=[self.home, self.mnt], **kw)

    def test_drive_left_in_numbered_home_folder(self):
        mp = os.path.join(self.home, "SpazcatDrive2")
        os.makedirs(mp)
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", mp)
        found = self._tidy([loc])
        self.assertEqual([(f["kind"], f["target"], f["also"]) for f in found],
                         [("move", os.path.join(self.home, "SpazcatDrive"),
                           os.path.join(self.mnt, "SpazcatDrive"))])
        self.assertEqual(self._tidy([loc], kept=[mp]), [])
        # new drives in home: the numbered folder still gets ~/SpazcatDrive offered
        found = self._tidy([loc], prefer="home")
        self.assertEqual((found[0]["target"], found[0]["also"]),
                         (os.path.join(self.home, "SpazcatDrive"), ""))

    def test_leftover_folders(self):
        mp = os.path.join(self.mnt, "SpazcatDrive")
        os.makedirs(mp)
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", mp)
        empty = os.path.join(self.home, "SpazcatDrive2")
        full = os.path.join(self.home, "SpazcatDrive")
        other = os.path.join(self.home, "Music")
        for d in (empty, full, other):
            os.makedirs(d)
        with open(os.path.join(full, "note.txt"), "w") as fh:
            fh.write("x")
        found = {f["path"]: f for f in self._tidy([loc])}
        self.assertEqual(set(found), {empty, full})
        self.assertTrue(found[empty]["empty"])
        self.assertFalse(found[full]["empty"])
        self.assertTrue(duplicates.remove_leftover(empty))
        self.assertFalse(duplicates.remove_leftover(full))
        self.assertTrue(os.path.exists(full))
        self.assertEqual({f["path"] for f in self._tidy([loc], extra_skip=[full])}, set())

    def test_recorded_old_mount_point(self):
        mp = os.path.join(self.mnt, "SpazcatDrive")
        os.makedirs(mp)
        old = os.path.join(self.home, "Cloud stuff")
        os.makedirs(old)
        loc = cloud("Spazcat Drive", "https://drive.spazcat.com/dav/", mp)
        self.assertEqual([f["path"] for f in self._tidy([loc], old_mounts=[old])], [old])


class MergeLeftoverTests(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.src = os.path.join(self.tmp.name, "Spazcat Drive")
        self.dst = os.path.join(self.tmp.name, "mnt")

    def _write(self, root, rel, data, mtime=1_700_000_000):
        p = os.path.join(root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "wb") as fh:
            fh.write(data)
        os.utime(p, (mtime, mtime))

    def test_plan_and_merge(self):
        from caracal import duplicates
        self._write(self.src, "same.txt", b"abc")
        self._write(self.dst, "same.txt", b"abc", 1_700_000_001)        # within slack
        self._write(self.src, "new/only.txt", b"new")
        self._write(self.src, "doc.txt", b"mine")
        self._write(self.dst, "doc.txt", b"theirs!")
        os.symlink("same.txt", os.path.join(self.src, "link"))
        plan = duplicates.plan_merge(self.src, self.dst)
        self.assertEqual(plan["same"], ["same.txt"])
        self.assertEqual(plan["copy"], ["new/only.txt"])
        self.assertEqual(plan["differ"], ["doc.txt"])
        self.assertEqual(plan["skipped"], ["link"])
        self.assertEqual(plan["bytes"], 3 + 4)
        res = duplicates.merge_into(self.src, self.dst, plan, "old Spazcat Drive folder",
                                    progress=lambda d, t: None)
        self.assertEqual(res, {"copied": 2, "errors": [], "done": ["new/only.txt", "doc.txt"]})
        with open(os.path.join(self.dst, "new/only.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"new")
        with open(os.path.join(self.dst, "doc.txt"), "rb") as fh:
            self.assertEqual(fh.read(), b"theirs!")                     # drive copy untouched
        kept = [n for n in os.listdir(self.dst) if n.startswith("doc (from old Spazcat Drive")]
        self.assertEqual(len(kept), 1)
        with open(os.path.join(self.dst, kept[0]), "rb") as fh:
            self.assertEqual(fh.read(), b"mine")
        self.assertFalse([n for n in os.listdir(self.dst) if n.endswith(".caracal-part")])
        # a second run finds nothing new to copy
        again = duplicates.plan_merge(self.src, self.dst)
        self.assertEqual(again["copy"], [])
        self.assertEqual(again["differ"], [])        # its kept copy is there: no second one
        self.assertIn("doc.txt", again["same"])
        self.assertEqual(again["bytes"], 0)

    def test_cache_room_waits_for_uploads(self):
        """A cloud drive merge pauses while this computer is short of space and goes on once
        uploads free it; the size check no longer blocks a merge bigger than the free space."""
        import collections
        from unittest import mock
        try:
            from caracal import mainwindow
        except ImportError:
            self.skipTest("no Qt")
        Usage = collections.namedtuple("Usage", "total used free")
        frees = iter([1, 1, 10 * 1024 ** 3])
        import types
        loc = types.SimpleNamespace(id="x", kind="cloud", spec={"vfs_full": True},
                                    mount_point="/m", name="Spazcat Drive")
        state = {"stop": False, "note": ""}
        room = mainwindow.MainWindow._cache_room(None, loc, state)
        with mock.patch("shutil.disk_usage", lambda _p: Usage(0, 0, next(frees))), \
                mock.patch("caracal.user_mounts.pending_uploads", lambda _i: 3), \
                mock.patch("time.sleep") as nap:
            room(1024)
        self.assertEqual(nap.call_count, 2)
        self.assertEqual(state["note"], "")
        with mock.patch("shutil.disk_usage", lambda _p: Usage(0, 0, 1)):
            note, blocked = mainwindow.MainWindow._merge_room(loc, 150 * 1024 ** 3)
        self.assertFalse(blocked)
        self.assertIn("pauses", note)

    def test_big_share_merge(self):
        """Huge drives: cache-room pacing, direct writes, unreadable drive folders and
        removing what's been merged while keeping what failed."""
        from unittest import mock
        from caracal import duplicates
        self._write(self.src, "a/one.bin", b"1" * 3000)
        self._write(self.src, "a/two.bin", b"2" * 10)
        self._write(self.src, "bad/x.txt", b"x")
        real = duplicates._list_dir

        def flaky(p):
            if p.endswith("bad"):
                raise OSError(5, "Input/output error")
            return real(p)
        with mock.patch.object(duplicates, "_list_dir", flaky):
            plan = duplicates.plan_merge(self.src, self.dst)
        self.assertEqual(plan["unread"], ["bad/x.txt"])
        self.assertEqual(plan["copy"], ["a/one.bin", "a/two.bin"])
        asked, ticks, notes = [], [], []

        def room(size):
            asked.append(size)
            if size == 10:
                raise OSError(28, "No space left on device")
        res = duplicates.merge_into(self.src, self.dst, plan, "old folder", room=room,
                                    direct=True, progress=lambda d, t: ticks.append(d),
                                    status=notes.append)
        self.assertEqual(asked, [3000, 10])
        self.assertEqual(res["done"], ["a/one.bin"])
        self.assertEqual(len(res["errors"]), 1)
        self.assertTrue(os.path.exists(os.path.join(self.dst, "a/one.bin")))
        self.assertFalse(os.path.exists(os.path.join(self.dst, "a/two.bin")))
        self.assertFalse([n for n in os.listdir(os.path.join(self.dst, "a")) if ".tmp" in n])
        self.assertIn("a/one.bin", notes[0])
        self.assertEqual(ticks[-1], 3000)
        n = duplicates.remove_merged(self.src, res["done"] + ["missing.txt"])
        self.assertEqual(n, 1)
        self.assertFalse(os.path.exists(os.path.join(self.src, "a/one.bin")))
        self.assertTrue(os.path.exists(os.path.join(self.src, "a/two.bin")))   # failed: kept
        self.assertTrue(os.path.exists(os.path.join(self.src, "bad/x.txt")))
        os.remove(os.path.join(self.src, "a/two.bin"))
        duplicates.remove_merged(self.src, [])
        self.assertTrue(os.path.isdir(self.src))

    def test_plan_lists_each_drive_folder_once_and_reports_progress(self):
        from unittest import mock
        from caracal import duplicates
        for i in range(5):
            self._write(self.src, "a/f%d.txt" % i, b"x")
            self._write(self.src, "b/f%d.txt" % i, b"x")
        self._write(self.dst, "a/f0.txt", b"x")
        seen, ticks = [], []
        real = duplicates._list_dir
        with mock.patch.object(duplicates, "_list_dir",
                               lambda p: seen.append(p) or real(p)):
            plan = duplicates.plan_merge(self.src, self.dst,
                                         progress=lambda d, t: ticks.append((d, t)))
        self.assertEqual(sorted(seen), [os.path.join(self.dst, "a"), os.path.join(self.dst, "b")])
        self.assertEqual(plan["same"], ["a/f0.txt"])
        self.assertEqual(len(plan["copy"]), 9)
        self.assertEqual(ticks[0], (0, 10))
        self.assertEqual(ticks[-1], (10, 10))

    def test_kept_name_numbered(self):
        from caracal import duplicates
        first = duplicates.kept_copy_name("a/b.txt", "old X folder", self.dst, when=0)
        self._write(self.dst, first, b"x")
        second = duplicates.kept_copy_name("a/b.txt", "old X folder", self.dst, when=0)
        self.assertNotEqual(first, second)
        self.assertTrue(second.endswith(" 2).txt"))
