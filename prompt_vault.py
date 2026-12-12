"""Verify encrypted snapshots offline. Unlock only into a new directory outside the checkout."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parent


def sha(data):
    return hashlib.sha256(data).hexdigest()


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def verify(root=ROOT):
    base = root / "prompts"
    catalog = read_json(base / "registry.json")
    seen, paths, digests, nonces = set(), set(), set(), set()
    objects = []
    for v in catalog["versions"]:
        sid, version, folder = v["strategy"], v["version"], v["directory"]
        if not re.fullmatch(r"[A-Z][A-Z0-9]*", sid) or not re.fullmatch(r"[0-9]+(?:[.-][0-9]+)*", version):
            raise ValueError("Invalid strategy or version")
        expected = f"prompts/{sid.lower()}/" + ("snapshot-" if "-" in version else "v") + version
        name = folder + "/prompt.enc"
        file = root / name
        if folder != expected or file.resolve() != file.absolute():
            raise ValueError("Unexpected path")
        meta = read_json(file.parent / "metadata.json")
        for k in ("strategy", "version", "status", "prompt_sha256", "ciphertext_sha256"):
            if v[k] != meta[k]:
                raise ValueError("Metadata mismatch " + name)
        if (sid, version) in seen or v["prompt_sha256"] in digests:
            raise ValueError("Duplicate version or prompt")
        seen.add((sid, version))
        digests.add(v["prompt_sha256"])
        paths.add(file)
        data = file.read_bytes()
        if sha(data) != v["ciphertext_sha256"]:
            raise ValueError("Changed ciphertext " + name)
        raw = base64.b64decode(data.strip(), validate=True)
        if len(raw) <= 28 or raw[:12] in nonces:
            raise ValueError("Invalid record or nonce reuse")
        nonces.add(raw[:12])
        objects.append((v, raw))
    if set(base.rglob("prompt.enc")) != paths:
        raise ValueError("Unregistered ciphertext")
    if any(p.suffix.lower() in {".txt", ".diff", ".key", ".patch"} for p in base.rglob("*")):
        raise ValueError("Unexpected plaintext or key in prompts/")
    current = set(catalog["current_versions"].items())
    if not current <= seen or {s for s, _ in current} != {s for s, _ in seen}:
        raise ValueError("Invalid current versions")
    return current, objects


def unlock(keyfile, destination, include_history=False):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    keyfile, destination = keyfile.expanduser().resolve(), destination.expanduser().resolve()
    if any(p.is_relative_to(ROOT) for p in [keyfile, destination]):
        raise ValueError("Keep the key and output outside the repository")
    if destination.exists():
        raise ValueError("Choose a new output directory")
    current, objects = verify()
    key = bytes.fromhex(keyfile.read_text(encoding="ascii").strip())
    if len(key) != 32:
        raise ValueError("Expected a 256-bit key")
    cipher = AESGCM(key)
    results = {}
    for v, raw in objects:
        sid, version = v["strategy"], v["version"]
        if not include_history and (sid, version) not in current:
            continue
        aad = ("signal-lab:1:" + v["directory"] + "/prompt.enc").encode()
        try:
            msg = cipher.decrypt(raw[:12], raw[12:], aad)
        except InvalidTag:
            raise ValueError("Authentication failed. Check the key and ciphertext.") from None
        if sha(msg) != v["prompt_sha256"]:
            raise ValueError("Decrypted digest mismatch")
        results[f"{sid}-{version}.txt"] = msg
    destination.mkdir(mode=0o700, parents=True, exist_ok=False)
    for name, msg in results.items():
        with os.fdopen(os.open(destination / name, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as f:
            f.write(msg)
    return len(results)


if __name__ == "__main__":
    cli = argparse.ArgumentParser(description=__doc__)
    cmds = cli.add_subparsers(dest="action", required=True)
    cmds.add_parser("verify")
    dec = cmds.add_parser("unlock")
    dec.add_argument("--key", type=Path, required=True)
    dec.add_argument("--out", type=Path, required=True)
    dec.add_argument("--history", action="store_true")
    args = cli.parse_args()
    if args.action == "verify":
        current, records = verify()
        print(f"Verified {len(records)} sealed versions, {len(current)} current")
    else:
        print("Verified and recovered", unlock(args.key, args.out, args.history), "files")
