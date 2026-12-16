import unittest

from caracal import shareplan


class RecommendTest(unittest.TestCase):
    def test_choices(self):
        self.assertEqual(shareplan.recommend(set())[0], "nfs")
        self.assertEqual(shareplan.recommend({"linux"})[0], "nfs")
        self.assertEqual(shareplan.recommend({"windows"})[0], "smb")
        self.assertEqual(shareplan.recommend({"mac", "phone"})[0], "smb")
        self.assertEqual(shareplan.recommend({"linux", "windows"})[0], "both")
        self.assertIn("Windows PCs and phones", shareplan.recommend({"windows", "phone"})[1])

    def test_parse_browse(self):
        text = "\n".join([
            "=;wlan0;IPv4;Sams MacBook;_device-info._tcp;local;sams-mbp.local;10.0.0.4;0;"
            "\"model=MacBookPro18,1\"",
            "=;wlan0;IPv4;Sam's iPhone;_companion-link._tcp;local;iphone.local;10.0.0.5;0;",
            "=;wlan0;IPv4;cheetah [aa:bb];_workstation._tcp;local;cheetah.local;10.0.0.6;9;",
            "=;wlan0;IPv4;me [aa:bb];_workstation._tcp;local;me.local;10.0.0.7;9;",
        ])
        got = shareplan.parse_browse(text, own="me")
        self.assertEqual(got["mac"], {"sams-mbp"})
        self.assertEqual(got["phone"], {"iphone"})
        self.assertEqual(got["linux"], {"cheetah"})


if __name__ == "__main__":
    unittest.main()
