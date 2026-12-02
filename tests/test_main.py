import csv
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from main import OUT, load, scan, trial, vr
from reporting import write_csv
BASE=Path(__file__).resolve().parents[1]
class ScannerTests(unittest.TestCase):
    def setUp(self):self.groups=load(BASE/'data/demo.csv')
    def test_demo_has_three_kinds(self):
        out=scan(self.groups,'2025-03-26')
        self.assertEqual({r['signal'] for r in out},{'S1_NEW_TRIAL','S1_FIRST_CONFIRM','S2_FIRST_LIMIT_UP'})
    def test_no_future_leak(self):
        prefix={s:[r for r in rs if r['date']<='2025-03-26'] for s,rs in self.groups.items()}
        self.assertEqual(scan(self.groups,'2025-03-26'),scan(prefix,'2025-03-26'))
    def test_volume_excludes_today(self):
        rs=self.groups['DEMO-NEW'];i=next(i for i,r in enumerate(rs) if r['date']=='2025-03-26')
        self.assertEqual(vr(rs,i),3.5);self.assertTrue(trial(rs,i));self.assertIsNone(vr(rs,19))
    def test_ineligible(self):
        g={s:[dict(r) for r in rs] for s,rs in self.groups.items()}
        for r in g['DEMO-NEW']:
            if r['date']=='2025-03-26':r['eligible']=False
        self.assertFalse(any(r['symbol']=='DEMO-NEW' for r in scan(g,'2025-03-26')))
    def test_bad_csv(self):
        with TemporaryDirectory() as d:
            p=Path(d)/'invalid.csv';p.write_text('date,symbol\n2025-01-01,X\n')
            with self.assertRaises(ValueError):load(p)
    def test_first_confirmation_consumed(self):
        g={s:[dict(r) for r in rs] for s,rs in self.groups.items()}
        rs=g['DEMO-CONFIRM'];i=next(i for i,r in enumerate(rs) if r['date']=='2025-03-26')
        rs[i-1]['close']=rs[i]['close']
        self.assertFalse(any(r['signal']=='S1_FIRST_CONFIRM' and r['symbol']=='DEMO-CONFIRM' for r in scan(g,'2025-03-26')))
    def test_s2_carries_both_trial_dates_and_volume_ratios(self):
        results = scan(self.groups, "2025-03-26")
        s2 = next(row for row in results if row["signal"] == "S2_FIRST_LIMIT_UP")
        self.assertLess(s2["earlier_trial_date"], s2["trial_date"])
        self.assertLess(s2["trial_date"], s2["date"])
        ratios = [s2["earlier_trial_vr20"], s2["trial_vr20"]]
        self.assertGreaterEqual(min(ratios), 1.5)
        self.assertGreaterEqual(max(ratios), 3)
        self.assertGreater(s2["ma60"], 0)

    def test_csv_export_marks_formula_like_symbols_as_text(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "signals.csv"
            write_csv(path, [{"symbol": " =1+1", "turnover_pct": 5}], OUT)
            with path.open(newline="") as file:
                record = next(csv.DictReader(file))
        self.assertEqual(record["symbol"], "' =1+1")
        self.assertEqual(record["turnover_pct"], "5")


if __name__ == "__main__":
    unittest.main()
