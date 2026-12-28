import tempfile
import unittest
from pathlib import Path
import econet_recover as r

class Safeguards(unittest.TestCase):
    def test_mac(self):
        self.assertEqual(r.mac_id("00:11:22:AA:BB:CC"), "001122AABBCC")
        with self.assertRaises(r.RecoveryError):
            r.mac_id("not a MAC")

    def test_lan_ip(self):
        self.assertEqual(r.private_ip("192.168.4.10"), "192.168.4.10")
        for bad in ("8.8.8.8", "127.0.0.1", "192.168.1.2/24", "localhost"):
            with self.subTest(bad=bad), self.assertRaises(r.RecoveryError):
                r.private_ip(bad)

    def test_firmware(self):
        self.assertLess(r.version("RH-WIFI-02-01-05"), r.version("RH-WIFI-06-00-11"))
        with self.assertRaises(r.RecoveryError):
            r.version("unknown")

    def test_state_not_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "registration.json"
            r.save_new(f, {"phase": "requested"})
            with self.assertRaises(FileExistsError):
                r.save_new(f, {"phase": "requested"})
            self.assertEqual(f.stat().st_mode & 0o777, 0o600)
            r.save_state(f, {"phase": "created"})
            self.assertIn("created", f.read_text())

if __name__ == "__main__":
    unittest.main()
