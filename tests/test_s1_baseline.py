"""Meaningful boundary checks for the original S1 rule interpretation."""
import ast
import hashlib
import json
import unittest
from copy import deepcopy
from decimal import Decimal
from pathlib import Path
from tempfile import TemporaryDirectory

from s1_baseline.core import combine, scan
from s1_baseline.registry import verify

ROOT = Path(__file__).resolve().parents[1]


class S1BaselineTests(unittest.TestCase):
    def setUp(self):
        self.payload = json.loads((ROOT/'examples/s1/synthetic_input.json').read_text(encoding='utf-8'))

    def current(self, payload=None):
        return next(r for r in scan(payload or self.payload)['rows'] if r['D'] == self.payload['T'])

    def change_today(self, **fields):
        row = self.payload['stocks'][0]['bars'][-1]
        for key, value in fields.items():
            if key in ('open', 'high', 'low', 'close'):
                row['raw'][key] = row['adjusted'][key] = value
            else:
                row[key] = value

    def test_exact_three_passes_and_today_is_not_in_baseline(self):
        row = self.current()
        self.assertEqual(row['vr20'], Decimal(3))
        self.assertEqual(row['volume_median'], Decimal(100))
        self.assertEqual(row['core_status'], 'PASS')

    def test_below_three_fails(self):
        self.change_today(volume_shares=299)
        self.assertEqual(self.current()['core_volume'], 'FAIL')

    def test_even_sample_median_averages_two_middle_values(self):
        bars = self.payload['stocks'][0]['bars']
        for i in range(10,30):
            bars[i]['volume_shares'] = 100 if i < 20 else 200
        self.change_today(volume_shares=450)
        row = self.current()
        self.assertEqual(row['volume_median'], Decimal(150))
        self.assertEqual(row['vr20'], Decimal(3))

    def test_close_equal_h5_fails_strict_breakout(self):
        self.change_today(close='10.10')
        self.assertEqual(self.current()['core_break'], 'FAIL')

    def test_close_equal_limit_fails(self):
        self.change_today(close='11.00', high='11.00')
        self.assertEqual(self.current()['core_bull_nonlimit'], 'FAIL')

    def test_intraday_touch_without_limit_close_is_allowed(self):
        self.change_today(high='11.00')
        row = self.current()
        self.assertTrue(row['high_touched_limit'])
        self.assertEqual(row['core_bull_nonlimit'], 'PASS')

    def test_missing_limit_is_pending_without_known_failure(self):
        self.change_today(limit_up_raw=None)
        self.assertEqual(self.current()['core_status'], 'PENDING')

    def test_known_failure_wins_over_unknown(self):
        self.change_today(volume_shares=299, limit_up_raw=None)
        self.assertEqual(self.current()['core_status'], 'FAIL')
        self.assertEqual(combine(['PENDING','FAIL','PASS']), 'FAIL')

    def test_future_prices_truncated_before_validation(self):
        baseline = scan(self.payload)
        future = {'date':self.payload['calendar'][31], 'status':'INVALID', 'raw':'MUST_NOT_BE_READ'}
        self.payload['stocks'][0]['bars'].append(future)
        self.assertEqual(scan(self.payload), baseline)

    def test_duplicate_active_day_rejected(self):
        bars = self.payload['stocks'][0]['bars']
        bars.append(deepcopy(bars[-1]))
        with self.assertRaises(ValueError):
            scan(self.payload)

    def test_market_window_does_not_backfill_for_suspension(self):
        bars = self.payload['stocks'][0]['bars']
        for field in ('raw','adjusted'):
            bars[10][field]['low'] = '1.00'  # Immediately outside the 20-market-day window.
        bars[29] = {'date':bars[29]['date'], 'status':'suspended'}
        row = self.current()
        self.assertEqual(row['l20'], Decimal('10.4')/Decimal('9.9')-1)
        self.assertIsNone(row['l20_pre'])
        self.assertEqual(row['volume20_market_span'], 21)
        self.assertEqual(row['core_volume'], 'PASS')

    def test_unresolved_missing_day_does_not_silently_count_as_suspension(self):
        bars = self.payload['stocks'][0]['bars']
        bars[29] = {'date':bars[29]['date'], 'status':'missing'}
        row = self.current()
        self.assertEqual(row['core_volume'], 'PENDING')
        self.assertIsNone(row['l20'])

    def test_zero_volume_has_distinct_pending_status(self):
        self.payload['stocks'][0]['bars'][-1] = {'date':self.payload['T'], 'status':'zero_volume'}
        row = self.current()
        self.assertEqual(row['core_status'], 'PENDING')
        self.assertIn('zero_volume', row['reason'])

    def test_cash_price_scale_does_not_mechanically_rescale_volume(self):
        for row in self.payload['stocks'][0]['bars']:
            row['adjusted'] = {k:str(Decimal(v)/2) for k,v in row['adjusted'].items()}
        row = self.current()
        self.assertEqual(row['vr20'], Decimal(3))
        self.assertEqual(row['ATR20_raw'], Decimal('.215'))

    def test_unknown_volume_scale_kept_pending(self):
        self.payload['stocks'][0]['volume_scale_verified'] = False
        self.assertEqual(self.current()['core_volume'], 'PENDING')

    def test_atr_is_simple_tr_mean_and_pmax_rounds_down(self):
        row = self.current()
        # 19 TRs of 0.20 and one TR of 0.50; an independent hand calculation.
        expected = (Decimal('.20')*19 + Decimal('.50'))/20
        self.assertEqual(row['ATR20_raw'], expected)
        self.assertEqual(row['Pmax_D'], Decimal('10.50'))

    def test_original_five_session_expiry_and_five_day_scan(self):
        result = scan(self.payload)
        row = self.current()
        self.assertEqual(len(result['rows']),5)
        self.assertEqual(row['first_valid_plan'],self.payload['calendar'][31])
        self.assertEqual(row['expiry'],self.payload['calendar'][35])
        self.assertEqual(row['remaining_sessions'],5)

    def test_formula_pass_does_not_forge_completed_due_diligence(self):
        row = self.current()
        self.assertEqual(row['core_status'],'PASS')
        self.assertEqual(row['action'],'C2')

    def test_h_equals_low_has_no_clv(self):
        self.change_today(open='10',high='10',low='10',close='10')
        self.assertIsNone(self.current()['CLV'])

    def test_cutoff_later_than_execution_rejected(self):
        self.payload['tau'] = self.payload['T']+'T17:00:00+08:00'
        with self.assertRaises(ValueError):
            scan(self.payload)

    def test_unfinished_close_rejected(self):
        self.payload['tau'] = self.payload['execution_time'] = self.payload['T']+'T14:59:00+08:00'
        with self.assertRaises(ValueError):
            scan(self.payload)

    def test_baseline_files_and_unchanged_core_snapshot(self):
        checked = verify()
        self.assertEqual(checked['baseline_version'],'1.1')
        self.assertIn('prompts/s1/v1.1/prompt.enc',checked['files'])
        self.assertIn('archives/s1/2026-12-03/screen_s1.py',checked['files'])
        self.assertEqual(json.loads((ROOT/'prompts/s1/v1.1/metadata.json').read_text())['prompt_sha256'],
                         'adb3a3d87531b27d37d536cadff7f44124283d83d997a845679a090d11e72d62')
        source = (ROOT/'archives/s1/2026-12-03/screen_s1.py').read_text(encoding='utf-8')
        fun = next(n for n in ast.parse(source).body if isinstance(n,ast.FunctionDef) and n.name=='assemble_stock')
        # ast.dump() changes across Python versions (e.g. type_params in 3.12).
        # Hash the original function text, while the registry verifies file bytes.
        fingerprint = hashlib.sha256(ast.get_source_segment(source,fun).encode()).hexdigest()
        self.assertEqual(fingerprint,'d25a20eedb0addfd99217f66561d7237c667f9b2f6ddb24b325e80e4b2bb0d00')

    def test_prompt_tampering_is_detected(self):
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root/'prompts').mkdir()
            registry = json.loads((ROOT/'prompts/registry.json').read_text())
            (root/'prompts/registry.json').write_text(json.dumps(registry))
            target = root/'prompts/s1/v1.1'
            target.mkdir(parents=True)
            for name in ['metadata.json','parameters.json','prompt.enc']:
                (target/name).write_bytes((ROOT/'prompts/s1/v1.1'/name).read_bytes())
            (target/'prompt.enc').write_text('changed')
            with self.assertRaises(ValueError):
                verify(root)


if __name__ == '__main__':
    unittest.main()
