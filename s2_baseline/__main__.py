"""S2 provenance verification and original historical replay CLI."""
import argparse
import json
from .registry import ROOT, verify
from .replay import replay


def main():
    parser = argparse.ArgumentParser(description="Frozen S2 v1.1 research baseline; no brokerage actions")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("verify", help="Verify encrypted prompt files, parameters and historical source hashes")
    commands.add_parser("versions", help="List actual implementation snapshots, separate from prompt versions")
    p = commands.add_parser("replay", help="Replay the 2026-11-26 evidence archive with network disabled")
    p.add_argument("--archive", required=True)
    p.add_argument("--output", required=True)
    args = parser.parse_args()
    if args.command == "verify":
        result = verify()
    elif args.command == "versions":
        result = json.loads((ROOT / "archives/s2/implementations.json").read_text(encoding="utf-8"))
    else:
        result = replay(args.archive, args.output)
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
