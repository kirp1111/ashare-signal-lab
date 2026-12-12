import shutil
import tempfile
import unittest
from pathlib import Path
from prompt_vault import ROOT, verify


class TestPromptVault(unittest.TestCase):
    def test_catalog(self):
        current, blobs = verify()
        self.assertEqual(len(blobs), 10)
        self.assertEqual(len(current), 8)
        self.assertTrue({("S1", "1.2"), ("S2", "1.2")} <= current)

    def test_reject_plaintext(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            shutil.copytree(ROOT / "prompts", tmp / "prompts")
            (tmp / "prompts" / "example.txt").write_text("synthetic")
            with self.assertRaisesRegex(ValueError, "plaintext"):
                verify(tmp)

    def test_reject_changed_record(self):
        with tempfile.TemporaryDirectory() as work:
            tmp = Path(work)
            shutil.copytree(ROOT / "prompts", tmp / "prompts")
            f = next((tmp / "prompts").rglob("prompt.enc"))
            f.write_bytes(f.read_bytes() + b"X")
            with self.assertRaisesRegex(ValueError, "Changed ciphertext"):
                verify(tmp)
