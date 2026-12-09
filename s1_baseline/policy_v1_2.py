"""S1 v1.2 current-peer evidence gate. Upstream facts require real verification.

This utility checks supplied evidence consistency; it does not fetch disclosures,
verify business truth, assign complete A/B plans, or execute orders.
"""
from decimal import Decimal, InvalidOperation
from .core import timestamp


def hotspot_gate(candidate_code, peer, T, tau, calendar):
    def result(state, reason):
        return {'state': state, 'reason': reason, 'asof': T}
    if not peer:
        return result('PENDING', 'PEER_EVIDENCE_MISSING')
    if peer.get('code') == candidate_code:
        return result('FAIL', 'PEER_MUST_BE_ANOTHER_STOCK')
    if not peer.get('code') or not peer.get('price_source') or not peer.get('business_source'):
        return result('PENDING', 'SOURCE_OR_ID_MISSING')
    if peer.get('normal_10pct_verified') is not True:
        return result('PENDING', 'APPLICABLE_REGIME_UNVERIFIED')
    relation = peer.get('business_relation')
    if relation == 'generic_theme_only':
        return result('FAIL', 'GENERIC_THEME_NOT_VERIFIED_DIRECTION')
    if relation not in ('direct_business_overlap', 'documented_supply_chain') or peer.get('business_verified') is not True:
        return result('PENDING', 'BUSINESS_RELATION_UNVERIFIED')
    for field in ('price_evidence_published_at', 'business_published_at'):
        if not peer.get(field):
            return result('PENDING', 'PUBLICATION_TIME_MISSING')
        try:
            if timestamp(peer[field]) > timestamp(tau):
                return result('PENDING', 'EVIDENCE_AFTER_CUTOFF')
        except ValueError:
            return result('PENDING', 'INVALID_PUBLICATION_TIME')
    if calendar != sorted(set(calendar)) or T not in calendar or calendar.index(T) < 1:
        return result('PENDING', 'MARKET_CALENDAR_MISSING')
    required = calendar[calendar.index(T)-1:calendar.index(T)+1]
    records = {}
    for row in peer.get('daily', []):
        day = row['date']
        if day > T:
            continue
        if day in records:
            return result('PENDING', 'DUPLICATE_DAILY_EVIDENCE')
        records[day] = row
    for day in required:
        row = records.get(day)
        if row is None:
            return result('PENDING', 'CURRENT_TWO_MARKET_DAYS_NOT_COVERED')
        if row.get('status') == 'suspended':
            return result('FAIL', 'SUSPENSION_BREAKS_MARKET_DAY_STREAK')
        if row.get('status') != 'traded':
            return result('PENDING', 'TRADING_STATUS_UNVERIFIED')
        try:
            c, upper, volume = (Decimal(str(row.get(k))) for k in ('close_raw','limit_up_raw','volume_shares'))
        except InvalidOperation:
            return result('PENDING', 'PRICE_LIMIT_OR_VOLUME_MISSING')
        if not all(x.is_finite() and x > 0 for x in (c,upper,volume)):
            return result('PENDING', 'INVALID_PRICE_LIMIT_OR_VOLUME')
        if volume != volume.to_integral_value():
            return result('PENDING', 'NON_INTEGRAL_SHARE_VOLUME')
        if c > upper:
            return result('PENDING', 'CLOSE_ABOVE_APPLICABLE_LIMIT')
        if c < upper:
            return result('FAIL', 'NO_CURRENT_TWO_DAY_LIMIT_CLOSE_STREAK')
    return result('PASS', 'T_CLOSE_CURRENT_STREAK_AT_LEAST_TWO')


def assert_ab_hotspot_gate(action, gate, T):
    if action in ('A','B') and (gate.get('state') != 'PASS' or gate.get('asof') != T):
        raise ValueError('S1 v1.2 A/B requires a verified current peer streak')
