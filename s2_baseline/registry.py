"""Check prompt/config and immutable source hashes without importing legacy code."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def verify(root=ROOT):
    registry = json.loads((root / "prompts/registry.json").read_text(encoding="utf-8"))
    entries = [v for v in registry["versions"] if v["strategy"] == "S2"]
    if not entries:
        raise ValueError("No S2 prompt version registered")
    checked = []
    for version in entries:
        folder = root / version["directory"]
        metadata = json.loads((folder / "metadata.json").read_text(encoding="utf-8"))
        for filename, field in (("prompt.enc", "ciphertext_sha256"), ("parameters.json", "parameters_sha256")):
            path = folder / filename
            if digest(path) != version[field] or digest(path) != metadata[field]:
                raise ValueError(f"Frozen S2 prompt or parameters changed: {path}")
            checked.append(str(path.relative_to(root)))
    manifests = sorted((root / "archives/s2").glob("*/manifest.json"))
    for manifest_path in manifests:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        for entry in manifest["files"]:
            path = manifest_path.parent / entry["path"]
            if digest(path) != entry["sha256"]:
                raise ValueError(f"Frozen S2 implementation changed: {path}")
            checked.append(str(path.relative_to(root)))
    history = json.loads((root / "archives/s2/implementations.json").read_text(encoding="utf-8"))
    for entry in history:
        if digest(root / entry["directory"] / "screen.py") != entry["screen_sha256"]:
            raise ValueError(f"S2 implementation index mismatch: {entry['T']}")
    return {"strategy": "S2", "versions": [x["version"] for x in entries],
            "implementation_snapshots": len(manifests), "files_verified": len(checked), "files": checked}
