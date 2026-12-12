import json
import unittest
from copy import deepcopy
from pathlib import Path
from s1_baseline.policy_v1_2 import hotspot_gate, assert_ab_hotspot_gate

ROOT=Path(__file__).resolve().parents[1]


class CurrentPeerTests(unittest.TestCase):
    def setUp(self):
        self.calendar=['2026-12-03','2026-12-04','2026-12-07','2026-12-08']
        self.T='2026-12-08';self.tau='2026-12-08T16:00:00+08:00'
        self.peer={'code':'SYNTHETIC-PEER','price_source':'synthetic-price-fixture',
                   'business_source':'synthetic-business-fixture','normal_10pct_verified':True,
                   'business_relation':'direct_business_overlap','business_verified':True,
                   'price_evidence_published_at':'2026-12-08T15:00:00+08:00',
                   'business_published_at':'2026-11-30T16:00:00+08:00',
                   'daily':[{'date':'2026-12-07','status':'traded','close_raw':'10','limit_up_raw':'10','volume_shares':100},
                            {'date':'2026-12-08','status':'traded','close_raw':'11','limit_up_raw':'11','volume_shares':100}]}

    def gate(self):
        return hotspot_gate('SYNTHETIC-CANDIDATE',self.peer,self.T,self.tau,self.calendar)

    def test_current_two_market_sessions_pass_including_weekend_gap(self):
        self.assertEqual(self.gate()['state'],'PASS')

    def test_old_streak_does_not_replace_T_evidence(self):
        self.peer['daily'][0]['date']='2026-12-03';self.peer['daily'][1]['date']='2026-12-04'
        self.assertEqual(self.gate()['state'],'PENDING')

    def test_known_T_break_is_fail(self):
        self.peer['daily'][1]['close_raw']='10.9'
        self.assertEqual(self.gate()['state'],'FAIL')

    def test_intraday_touch_claim_cannot_replace_limit_close(self):
        self.peer['daily'][1].update(close_raw='10.99',high_raw='11')
        self.assertEqual(self.gate()['state'],'FAIL')

    def test_generic_business_label_fails(self):
        self.peer['business_relation']='generic_theme_only'
        self.assertEqual(self.gate()['state'],'FAIL')

    def test_missing_limit_is_pending(self):
        self.peer['daily'][1]['limit_up_raw']=None
        self.assertEqual(self.gate()['state'],'PENDING')

    def test_after_cutoff_disclosure_pending(self):
        self.peer['business_published_at']='2026-12-09T08:00:00+08:00'
        self.assertEqual(self.gate()['reason'],'EVIDENCE_AFTER_CUTOFF')

    def test_future_malformed_market_record_ignored(self):
        self.peer['daily'].append({'date':'2026-12-09','MUST_NOT_BE_READ':'bad'})
        self.assertEqual(self.gate()['state'],'PASS')

    def test_self_peer_rejected(self):
        self.peer['code']='SYNTHETIC-CANDIDATE'
        self.assertEqual(self.gate()['state'],'FAIL')

    def test_suspension_breaks_market_day_streak(self):
        self.peer['daily'][0]['status']='suspended'
        self.assertEqual(self.gate()['state'],'FAIL')

    def test_AB_export_guard(self):
        with self.assertRaises(ValueError):
            assert_ab_hotspot_gate('B',{'state':'PENDING'},self.T)
        assert_ab_hotspot_gate('C2',{'state':'PENDING'},self.T)
        assert_ab_hotspot_gate('A',self.gate(),self.T)

    def test_old_pass_cannot_be_reused_for_new_T(self):
        with self.assertRaises(ValueError):
            assert_ab_hotspot_gate('B',{'state':'PASS','asof':'2026-12-07'},self.T)

    def test_invalid_timestamp_is_pending(self):
        self.peer['business_published_at']='not-a-timestamp'
        self.assertEqual(self.gate()['state'],'PENDING')

    def test_nonintegral_share_volume_pending(self):
        self.peer['daily'][1]['volume_shares']='10.5'
        self.assertEqual(self.gate()['state'],'PENDING')


class PromptRevisionTests(unittest.TestCase):
    def test_unchanged_core_parameters_and_single_group_filter_change(self):
        old=json.loads((ROOT/'prompts/s1/v1.1/parameters.json').read_text())
        new=json.loads((ROOT/'prompts/s1/v1.2/parameters.json').read_text())
        for key in old.keys()-{'strategy_version','peer_recency_max_days'}:
            self.assertEqual(old[key],new[key],key)
        self.assertEqual(new['peer_recency_max_days'],0)
        self.assertFalse(new['higher_level_market_gate'])

    def test_frozen_s1_prompt_fingerprints(self):
        for version, expected in {
            "1.1": "adb3a3d87531b27d37d536cadff7f44124283d83d997a845679a090d11e72d62",
            "1.2": "b52ce6be1af050817b840dc9584eb97a3ff41d491c8bcbfc88aba097bf9e55f7",
        }.items():
            path = ROOT / "prompts" / "s1" / ("v"+version) / "metadata.json"
            self.assertEqual(json.loads(path.read_text(encoding="utf-8"))["prompt_sha256"], expected)


if __name__ == "__main__":
    unittest.main()
