"""Tests for the S2 archive registry, exact provenance and offline replay boundary."""
import io
import json
from pathlib import Path
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import zipfile

from s2_baseline.registry import ROOT, verify
from s2_baseline.replay import NETWORK_BLOCKED_RUNNER, replay, validated_members


class S2BaselineTests(unittest.TestCase):
    def test_exact_frozen_registry(self):
        result = verify()
        self.assertEqual(result["versions"], ["1.1", "1.2"])
        self.assertEqual(result["implementation_snapshots"], 9)
        self.assertEqual(result["files_verified"], 44)

    def test_fixed_strategy_matches_original_not_legacy_demo(self):
        params = json.loads((ROOT / "prompts/s2/v1.1/parameters.json").read_text())
        self.assertEqual(params["trial"]["lookback_effective_days_excluding_T"], 40)
        self.assertEqual(params["trial"]["volume_ratio_strictly_greater_than"], 1)
        self.assertEqual(params["trial"]["triple_volume_ratio_inclusive_minimum"], 3)
        self.assertEqual(params["turnover_pct"]["exclusive_min"], 5)
        self.assertEqual(params["turnover_pct"]["exclusive_max"], 35)
        self.assertFalse(params["market_gate_enabled"])
        self.assertFalse(params["plan"]["old_gap_filters_enabled"])
        self.assertFalse(params["plan"]["cutoff_1030"])
        self.assertIsNone(params["plan"]["maximum_holding_days"])

    def test_same_code_on_december_1_to_4_is_one_implementation_content(self):
        index = json.loads((ROOT / "archives/s2/implementations.json").read_text())
        hashes = {x["screen_sha256"] for x in index if "2026-12-01" <= x["T"] <= "2026-12-04"}
        self.assertEqual(len(hashes), 1)

    def test_no_invented_prompt_versions(self):
        registry = json.loads((ROOT / "prompts/registry.json").read_text())
        s2 = [x for x in registry["versions"] if x["strategy"] == "S2"]
        self.assertEqual([x["version"] for x in s2], ["1.1", "1.2"])
        meta = json.loads((ROOT / s2[0]["directory"] / "metadata.json").read_text())
        self.assertFalse(meta["earlier_complete_v1_0_available"])
        self.assertFalse(meta["all_historical_task_prompt_bytes_identical_verified"])

    def copied_registry(self, temp):
        root = Path(temp)
        shutil.copytree(ROOT / "prompts", root / "prompts")
        shutil.copytree(ROOT / "archives/s2", root / "archives/s2")
        return root

    def test_prompt_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.copied_registry(temp)
            p = root / "prompts/s2/v1.1/prompt.enc"
            p.write_bytes(p.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "prompt or parameters changed"):
                verify(root)

    def test_original_code_tampering_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.copied_registry(temp)
            p = root / "archives/s2/2026-11-26/screen.py"
            p.write_bytes(p.read_bytes() + b"\n")
            with self.assertRaisesRegex(ValueError, "implementation changed"):
                verify(root)

    def test_implementation_index_mismatch_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = self.copied_registry(temp)
            p = root / "archives/s2/implementations.json"
            index = json.loads(p.read_text())
            index[0]["screen_sha256"] = "0" * 64
            p.write_text(json.dumps(index))
            with self.assertRaisesRegex(ValueError, "index mismatch"):
                verify(root)

    def zipped(self, name, *, mode=None):
        mem = io.BytesIO()
        with zipfile.ZipFile(mem, "w") as z:
            info = zipfile.ZipInfo(name)
            if mode:
                info.create_system = 3
                info.external_attr = mode << 16
            z.writestr(info, b"sample")
        return zipfile.ZipFile(io.BytesIO(mem.getvalue()))

    def test_safe_relative_archive(self):
        with self.zipped("frozen/raw/x.json") as z:
            self.assertEqual(validated_members(z, "frozen/")[0][1], "raw/x.json")

    def test_zip_traversal_absolute_and_other_root_rejected(self):
        for path in ("frozen/../x", "/frozen/x", "frozen/dir\\x", "elsewhere/x"):
            with self.subTest(path=path), self.zipped(path) as z:
                with self.assertRaises(ValueError):
                    validated_members(z, "frozen/")

    def test_zip_symbolic_link_rejected(self):
        with self.zipped("frozen/link", mode=stat.S_IFLNK | 0o777) as z:
            with self.assertRaisesRegex(ValueError, "Symbolic links"):
                validated_members(z, "frozen/")

    def test_wrong_archive_is_rejected_before_output_write(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            bad = root / "bad.zip"
            bad.write_bytes(b"not the original evidence")
            out = root / "out"
            with self.assertRaisesRegex(ValueError, "SHA256"):
                replay(bad, out)
            self.assertFalse(out.exists())

    def test_network_attempt_blocked_in_replay_process(self):
        with tempfile.TemporaryDirectory() as temp:
            script = Path(temp) / "probe.py"
            script.write_text("import socket\nsocket.create_connection(('127.0.0.1', 9))\n")
            result = subprocess.run([sys.executable, "-c", NETWORK_BLOCKED_RUNNER, str(script)],
                                    capture_output=True, text=True, check=False)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("Network is disabled during frozen S2 replay", result.stderr)


if __name__ == "__main__":
    unittest.main()
