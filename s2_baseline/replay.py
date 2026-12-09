"""Run the earliest archived implementation with its verified, frozen evidence ZIP."""
import hashlib
import importlib.util
import json
import os
from pathlib import Path, PurePosixPath
import shutil
import stat
import subprocess
import sys
import zipfile

from .registry import ROOT, digest, verify

BASELINE = "2026-11-26"
NETWORK_BLOCKED_RUNNER = """
import pathlib, runpy, socket, sys
def denied(*args, **kwargs):
    raise RuntimeError('Network is disabled during frozen S2 replay')
socket.create_connection = denied
socket.getaddrinfo = denied
socket.socket.connect = denied
socket.socket.connect_ex = denied
path = pathlib.Path(sys.argv[1]).resolve()
sys.path.insert(0, str(path.parent))
sys.argv = [str(path)]
runpy.run_path(str(path), run_name='__main__')
"""


def validated_members(archive, prefix):
    """Validate every member before writing any file; symlinks are rejected."""
    output = []
    seen = set()
    for member in archive.infolist():
        path = PurePosixPath(member.filename)
        if path.is_absolute() or ".." in path.parts or "\\" in member.filename:
            raise ValueError(f"Unsafe ZIP member: {member.filename}")
        if not member.filename.startswith(prefix):
            raise ValueError("ZIP member is outside the frozen archive root")
        if stat.S_ISLNK(member.external_attr >> 16):
            raise ValueError("Symbolic links are not allowed in evidence archives")
        relative = member.filename[len(prefix):]
        if not relative or member.is_dir():
            continue
        if relative in seen:
            raise ValueError("Duplicate ZIP output path")
        seen.add(relative)
        output.append((member, relative))
    return output


def replay(archive_path, output, root=ROOT):
    verify(root)
    archive_path, output = Path(archive_path).resolve(), Path(output).resolve()
    folder = root / "archives/s2" / BASELINE
    manifest = json.loads((folder / "manifest.json").read_text(encoding="utf-8"))
    if not archive_path.is_file() or digest(archive_path) != manifest["source_archive_sha256"]:
        raise ValueError("Evidence ZIP does not match the recorded earliest S2 baseline SHA256")
    if output.exists():
        raise FileExistsError("Replay output must be a new directory; existing results are never overwritten")
    if importlib.util.find_spec("pandas") is None:
        raise RuntimeError("Install requirements-s2.txt before the independent Pandas replay")
    with zipfile.ZipFile(archive_path) as archive:
        names = [x for x in archive.namelist() if x.endswith("/run_context.json")]
        if len(names) != 1:
            raise ValueError("Ambiguous evidence archive root")
        prefix = names[0].removesuffix("run_context.json")
        members = validated_members(archive, prefix)
        expected = json.loads(archive.read(prefix + "sha256.json"))
        for member, relative in members:
            if relative in expected and hashlib.sha256(archive.read(member)).hexdigest() != expected[relative]:
                raise ValueError(f"Evidence member hash mismatch: {relative}")
        for entry in manifest["files"]:
            if hashlib.sha256(archive.read(prefix + entry["path"])).hexdigest() != entry["sha256"]:
                raise ValueError("Evidence source code differs from the immutable Git snapshot")
        output.mkdir(parents=True, exist_ok=False)
        for member, relative in members:
            target = output / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))
    for entry in manifest["files"]:
        shutil.copyfile(folder / entry["path"], output / entry["path"])
    logs = output / "replay_logs"
    logs.mkdir()
    steps = []
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    for script in ("screen.py", "verify.py", "finalize.py"):
        with (logs / (script + ".log")).open("w", encoding="utf-8") as log:
            result = subprocess.run([sys.executable, "-c", NETWORK_BLOCKED_RUNNER, str(output / script)],
                                    cwd=output, env=env, stdout=log, stderr=subprocess.STDOUT, check=False)
        steps.append({"script": script, "exit_code": result.returncode})
        if result.returncode:
            raise RuntimeError(f"Frozen replay stopped at {script}; inspect {logs / (script + '.log')}")
    critical = ["screen_core.json", "setup_evidence.csv", "trial_window_all_rows.csv", "final_sample.json",
                "S2_20261126_candidates.csv", "S2_20261126_sealed_scan.csv", "S2_20261126_report.md"]
    matches = {name: digest(output / name) == expected[name] for name in critical}
    sample = json.loads((output / "final_sample.json").read_text(encoding="utf-8"))
    result = {"strategy": "S2 v1.1", "implementation_id": manifest["implementation_id"],
              "T": BASELINE, "network": "disabled in all replay Python processes",
              "evidence_sha256": manifest["source_archive_sha256"], "steps": steps,
              "exact_output_hash_matches": matches, "all_exact_matches": all(matches.values()),
              "groups": {key: [x["code"] for x in values] for key, values in sample["groups"].items()},
              "profitability_backtest": False, "brokerage_connected": False}
    (output / "replay_validation.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not all(matches.values()):
        raise RuntimeError("Replay completed but output differs from original; inspect replay_validation.json")
    return result
