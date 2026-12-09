"""Verify S1 baseline provenance or compute offline S1 formulas."""
import argparse
import json
from decimal import Decimal
from pathlib import Path
from .core import scan
from .registry import verify


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    commands.add_parser('verify')
    core = commands.add_parser('core')
    core.add_argument('--input', type=Path, required=True)
    core.add_argument('--out', type=Path, required=True)
    args = parser.parse_args()
    try:
        verified = verify()
        if args.command == 'verify':
            print(json.dumps(verified, ensure_ascii=False, indent=2))
            return
        result = scan(json.loads(args.input.read_text(encoding='utf-8')))
        result['baseline_integrity_verified'] = True
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, ensure_ascii=False, indent=2,
                                      default=lambda x: str(x) if isinstance(x, Decimal) else x)+'\n', encoding='utf-8')
        print(f'{result["stock_signal_rows"]} stock/date rows; {args.out}')
    except (ValueError, KeyError, TypeError, ArithmeticError, OSError) as exc:
        parser.exit(2, f'error: {exc}\n')


if __name__ == '__main__':
    main()
