"""Settings safety checks; no game installation or network access."""
import json
from pathlib import Path
import tempfile
import unittest

from configure_streaming import configure


class ConfigureTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        (self.root / "settings").mkdir()
        self.path = self.root / "settings" / "beamngEarth.json"
        self.original = b'\xef\xbb\xbf{"serverCores":"auto","serverPriority":"low","trees":"normal","other":{"x":1}}\r\n'
        self.path.write_bytes(self.original)

    def test_preview_never_writes(self):
        self.assertFalse(configure(self.root, 4)["applied"])
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_apply_preserves_other_settings_and_exact_backup(self):
        result = configure(self.root, 4, apply=True)
        self.assertEqual(Path(result["backup"]).read_bytes(), self.original)
        data = json.loads(self.path.read_text())
        self.assertEqual(data, {"serverCores": "4", "serverPriority": "normal", "trees": "normal", "other": {"x": 1}})
        self.assertFalse(configure(self.root, 4, apply=True)["applied"])
        self.assertEqual(len(list((self.path.parent / "streaming-backups").iterdir())), 1)

    def test_unsupported_installation_is_unchanged(self):
        self.path.write_text('{"trees":"normal"}')
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            configure(self.root, 4, apply=True)
        self.assertEqual(self.path.read_bytes(), before)

    def test_invalid_json_is_unchanged(self):
        self.path.write_text('{"serverCores":')
        before = self.path.read_bytes()
        with self.assertRaises(ValueError):
            configure(self.root, 4, apply=True)
        self.assertEqual(self.path.read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
