"""Screen point-in-time OHLCV data for S1 and S2 research setups."""

import argparse
from collections import defaultdict
from pathlib import Path
from statistics import mean, median

from reporting import cards, day, number, read_csv, report, table, write_csv

FIELDS = ["date", "symbol", "open", "high", "low", "close", "volume",
          "turnover_pct", "limit_up", "eligible"]
OUT = ["date", "symbol", "signal", "vr20", "trial_date", "reference_price",
       "turnover_pct", "rise20_pct", "note", "trial_vr20", "earlier_trial_date",
       "earlier_trial_vr20", "ma60"]


def load(path):
    groups = defaultdict(list)
    seen = set()
    for raw in read_csv(path, FIELDS):
        row = {key: number(raw[key], key) for key in FIELDS[2:-1]}
        row.update(date=day(raw["date"]), symbol=raw["symbol"].strip())
        flag = raw["eligible"].strip()
        if not row["symbol"] or flag not in ("0", "1"):
            raise ValueError("invalid symbol or eligible flag")
        row["eligible"] = flag == "1"
        prices = ("open", "high", "low", "close", "limit_up")
        if min(row[key] for key in prices) <= 0 or row["volume"] <= 0:
            raise ValueError("positive prices and volume required; omit suspended sessions")
        if (
            row["turnover_pct"] < 0
            or row["low"] > min(row["open"], row["close"])
            or row["high"] < max(row["open"], row["close"])
            or row["high"] > row["limit_up"] + 1e-7
        ):
            raise ValueError("inconsistent OHLC or turnover")
        key = (row["symbol"], row["date"])
        if key in seen:
            raise ValueError("duplicate symbol/date")
        seen.add(key)
        groups[row["symbol"]].append(row)
    for history in groups.values():
        history.sort(key=lambda row: row["date"])
    return dict(groups)


def limit_board(row):
    return abs(row["close"] - row["limit_up"]) <= 1e-7


def vr(rows, index):
    if index < 20:
        return None
    return rows[index]["volume"] / median(row["volume"] for row in rows[index - 20:index])


def trial(rows, index, threshold=3.0):
    row = rows[index]
    ratio = vr(rows, index)
    return (
        ratio is not None
        and ratio >= threshold
        and row["eligible"]
        and row["close"] > row["open"]
        and not limit_board(row)
        and row["close"] > max(prior["high"] for prior in rows[index - 5:index])
    )


def signal(rows, today, kind, reference, note):
    row = rows[today]
    return {
        "date": row["date"],
        "symbol": row["symbol"],
        "signal": kind,
        "vr20": vr(rows, today),
        "trial_date": rows[reference]["date"],
        "reference_price": rows[reference]["close"],
        "turnover_pct": row["turnover_pct"],
        "rise20_pct": None,
        "note": note,
        "trial_vr20": vr(rows, reference),
        "earlier_trial_date": None,
        "earlier_trial_vr20": None,
        "ma60": None,
    }


def scan(groups, asof):
    asof = day(asof)
    results = []
    for _, history in sorted(groups.items()):
        rows = [row for row in history if row["date"] <= asof]
        if not rows or rows[-1]["date"] != asof or not rows[-1]["eligible"]:
            continue
        today = len(rows) - 1
        row = rows[today]
        if trial(rows, today):
            results.append(signal(rows, today, "S1_NEW_TRIAL", today, "Watch only: new trial session"))

        # Search the previous 13 valid sessions, latest qualifying trial first.
        for prior in range(today - 1, max(-1, today - 14), -1):
            if not trial(rows, prior) or row["close"] <= rows[prior]["close"]:
                continue
            floor, ceiling = rows[prior]["open"], rows[prior]["close"]
            if any(not floor <= item["close"] <= ceiling for item in rows[prior + 1:today]):
                continue
            results.append(signal(
                rows, today, "S1_FIRST_CONFIRM", prior,
                "Research candidate; verify liquidity, news and risk",
            ))
            break

        if (
            today < 59
            or not limit_board(row)
            or limit_board(rows[today - 1])
            or row["high"] <= row["low"]
            or row["close"] <= row["open"]
            or not 5 <= row["turnover_pct"] <= 35
        ):
            continue
        trials = [prior for prior in range(today - 20, today) if trial(rows, prior, 1.5)]
        strong_trials = [prior for prior in trials if trial(rows, prior)]
        if len(trials) < 2 or not strong_trials:
            continue

        low20 = min(item["low"] for item in rows[today - 19:today + 1])
        rise = (row["close"] / low20 - 1) * 100
        ma60 = mean(item["close"] for item in rows[today - 59:today + 1])
        if rise > 40 + 1e-9 or row["close"] <= ma60:
            continue

        latest = trials[-1]
        earlier = trials[-2] if latest == strong_trials[-1] else strong_trials[-1]
        preferred = rise <= 30 + 1e-9 and 8 <= row["turnover_pct"] <= 20
        shape = "Preferred shape; watch only" if preferred else "Extended shape; watch only"
        result = signal(rows, today, "S2_FIRST_LIMIT_UP", latest, shape)
        result.update(
            rise20_pct=rise, ma60=ma60,
            earlier_trial_date=rows[earlier]["date"], earlier_trial_vr20=vr(rows, earlier),
        )
        results.append(result)
    return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--csv", type=Path)
    source.add_argument("--demo", action="store_true")
    parser.add_argument("--as-of", required=True)
    parser.add_argument("--out", type=Path, default=Path("output"))
    args = parser.parse_args()
    try:
        asof = day(args.as_of)
        groups = load(Path(__file__).parent / "data/demo.csv" if args.demo else args.csv)
        if not any(row["date"] == asof for rows in groups.values() for row in rows):
            raise ValueError("as-of date not present in input")
        signals = scan(groups, asof)
        write_csv(args.out / "signals.csv", signals, OUT)
        counts = [
            (label, sum(row["signal"] == code for row in signals))
            for label, code in (
                ("New trials", "S1_NEW_TRIAL"),
                ("First confirmations", "S1_FIRST_CONFIRM"),
                ("First limit-ups", "S2_FIRST_LIMIT_UP"),
            )
        ]
        report(args.out / "index.html", "AStock Signal Lab",
               f"Point-in-time volume and price pattern research | {asof}", [
                   ("Signal summary", cards(counts)),
                   ("Candidates", table(signals, [(key, key.replace("_", " ").title()) for key in OUT])),
                   ("Next-session review",
                    "<p>Use trial dates and reference prices to review the setup. "
                    "Check exchange eligibility, announcements, liquidity and market risk "
                    "before interpreting candidates. For S2, verify both trial sessions and "
                    "the limit-up event. Signals are research observations.</p>"),
               ], args.demo)
    except (ValueError, OSError) as exc:
        parser.exit(2, f"error: {exc}\n")
    print(f'{len(signals)} signals; report: {args.out / "index.html"}')


if __name__ == "__main__":
    main()
