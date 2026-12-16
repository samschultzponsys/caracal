import importlib.util
import os
import tempfile
import unittest
from unittest import mock

if importlib.util.find_spec("PySide6") is None:  # CI runner without Qt
    raise unittest.SkipTest("PySide6 not installed")

from PySide6.QtWidgets import QApplication  # noqa: E402

app = QApplication.instance() or QApplication([])

from caracal import shareplan  # noqa: E402
from caracal.explorer import sharing  # noqa: E402


class ShareDialogTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.folder = os.path.join(self.tmp.name, "Music")
        os.mkdir(self.folder)
        for p in (mock.patch.object(shareplan, "smb_shares", lambda *a: {}),
                  mock.patch.object(shareplan, "nfs_shares", lambda *a: {})):
            p.start()
            self.addCleanup(p.stop)

    def test_recommendation_follows_ticks(self):
        d = sharing.ShareDialog(None, self.folder)
        self.addCleanup(d.deleteLater)
        self.assertEqual(d.choice(), "nfs")              # Linux ticked by default
        self.assertTrue(d.smb_box.isHidden() and not d.nfs_box.isHidden())
        d.os_boxes["windows"].setChecked(True)
        self.assertEqual(d.choice(), "both")
        d.os_boxes["linux"].setChecked(False)
        self.assertEqual(d.choice(), "smb")
        self.assertTrue(d.nfs_box.isHidden())
        # a choice the person made sticks
        d.proto.setCurrentIndex(d.proto.findData("nfs"))
        d.proto.activated.emit(d.proto.currentIndex())
        d.os_boxes["mac"].setChecked(True)
        self.assertEqual(d.choice(), "nfs")
        self.assertIn("Recommended for these computers", d.why.text())

    def test_request(self):
        d = sharing.ShareDialog(None, self.folder)
        self.addCleanup(d.deleteLater)
        d.os_boxes["windows"].setChecked(True)
        d.clients.setText("pc1, 10.0.0.0/24")
        d.pw.setText("longpassword")
        d.pw2.setText("longpassword")
        sent = []
        d.helper.run = lambda cmd, req: sent.append((cmd, req))
        d._share()
        cmd, req = sent[0]
        self.assertEqual(cmd, "folder-share")
        self.assertEqual(req["protocols"], ["smb", "nfs"])
        self.assertEqual(req["clients"], ["pc1", "10.0.0.0/24"])
        self.assertEqual(req["password"], "longpassword")

    def test_existing_nfs_share(self):
        real = os.path.realpath(self.folder)
        with mock.patch.object(shareplan, "nfs_shares", lambda *a: {
                "Tunes": {"path": real, "access": "read", "clients": ["pc1"]}}):
            d = sharing.ShareDialog(None, self.folder)
        self.addCleanup(d.deleteLater)
        self.assertEqual(d.name.text(), "Tunes")
        self.assertEqual(d.choice(), "nfs")
        self.assertEqual(d.clients.text(), "pc1")
        self.assertTrue(d.me_read.isChecked())


if __name__ == "__main__":
    unittest.main()
