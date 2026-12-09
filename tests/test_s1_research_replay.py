"""Keep the archival sample complete, including failures and unassessed rows."""
import importlib.util
import json
import unittest
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
DIRECTORY=ROOT/'research/s1/20261209'
spec=importlib.util.spec_from_file_location('s1_research_analysis',DIRECTORY/'analyze_next_day.py')
module=importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)


class FrozenCohortTests(unittest.TestCase):
    def setUp(self):
        self.data=json.loads((DIRECTORY/'inputs.json').read_text(encoding='utf-8'))
        self.rows,self.pending,self.groups,self.summary=module.analyze(self.data)

    def test_all_original_fresh_rows_assessed_or_explicitly_pending(self):
        self.assertEqual(len(self.rows)+len(self.pending),89)
        self.assertEqual(len(self.rows),60)
        self.assertEqual(len(self.pending),29)
        self.assertEqual(self.summary['unassessed_counts']['pending_nextday_data'],17)

    def test_bad_outcomes_remain_and_are_not_replaced_by_winners(self):
        index={(r['code'],r['D']):r for r in self.rows}
        self.assertLess(float(index['603206','2026-11-30']['next_day_return']),-.08)
        self.assertLess(float(index['002213','2026-12-04']['next_day_return']),-.08)

    def test_signal_statistics_are_not_fills_or_actual_trade_winrate(self):
        self.assertIsNone(self.summary['actual_trading_win_rate'])
        self.assertEqual(self.summary['source_tiers']['cross_provider_daily_closes_revalidated'],32)

    def test_post_cutoff_outcome_rejected(self):
        row=next(x for x in self.data['signals'] if 'next_day' in x)
        row['next_day']='2026-12-09'
        with self.assertRaises(ValueError):
            module.analyze(self.data)


if __name__=='__main__':
    unittest.main()
