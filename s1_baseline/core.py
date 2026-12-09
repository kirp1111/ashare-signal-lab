"""Offline formulas for the frozen S1 v1.1 prompt, not a live research service."""
from datetime import date, datetime, time
from decimal import Decimal, ROUND_FLOOR
from statistics import median
from zoneinfo import ZoneInfo

BJ = ZoneInfo('Asia/Shanghai')
STATUSES = {'traded', 'suspended', 'missing', 'zero_volume'}


def number(value):
    n = Decimal(str(value))
    if not n.is_finite():
        raise ValueError('Non-finite number')
    return n


def timestamp(value):
    value = datetime.fromisoformat(value)
    if value.tzinfo is None:
        raise ValueError('Timestamp must include a timezone')
    return value.astimezone(BJ)


def price_block(raw):
    result = {k: number(raw[k]) for k in ('open', 'high', 'low', 'close')}
    o, h, low, c = (result[k] for k in ('open', 'high', 'low', 'close'))
    if not 0 < low <= min(o, c) <= max(o, c) <= h:
        raise ValueError('Invalid OHLC range')
    return result


def normalize(stock, calendar, T):
    rows = {}
    for raw in stock['bars']:
        day = raw['date']
        # Inspect the date before looking at any future price or volume field.
        if day > T:
            continue
        date.fromisoformat(day)
        if day not in calendar or day in rows:
            raise ValueError('Non-session date or duplicate stock/date: ' + day)
        status = raw['status']
        if status not in STATUSES:
            raise ValueError('Unknown trading status')
        row = {'date': day, 'status': status}
        if status == 'traded':
            row['raw'] = price_block(raw['raw'])
            row['adjusted'] = price_block(raw['adjusted'])
            v = number(raw['volume_shares'])
            if v <= 0 or v != v.to_integral_value():
                raise ValueError('Traded volume must be positive integral shares')
            row['volume_shares'] = v
            upper = raw.get('limit_up_raw')
            row['limit_up_raw'] = number(upper) if upper is not None else None
            if row['limit_up_raw'] is not None and (
                row['limit_up_raw'] <= 0 or row['raw']['high'] > row['limit_up_raw']
            ):
                raise ValueError('Invalid applicable limit or daily high above limit')
        rows[day] = row
    return rows


def combine(states):
    if 'FAIL' in states:
        return 'FAIL'
    return 'PENDING' if 'PENDING' in states else 'PASS'


def unresolved(rows, days):
    return [d for d in days if rows.get(d, {}).get('status') not in ('traded', 'suspended')]


def evaluate_stock(stock, rows, calendar, D, T):
    i = calendar.index(D)
    result = {'code': stock['code'], 'name': stock.get('name', ''), 'D': D, 'T': T,
              'strategy_version': '1.1', 'core_volume': 'PENDING',
              'core_bull_nonlimit': 'PENDING', 'core_break': 'PENDING'}
    if stock.get('ordinary_10pct_eligible') is False:
        return {**result, 'core_status': 'OUT_SCOPE', 'action': '另列', 'reason': '不属于已核实的普通10%主板范围'}
    today = rows.get(D)
    if today is None or today['status'] != 'traded':
        return {**result, 'core_status': 'PENDING', 'action': 'C2',
                'reason': '信号日状态为' + (today['status'] if today else 'missing')}
    traded = sorted(d for d, r in rows.items() if d <= D and r['status'] == 'traded')
    prior = [rows[d] for d in traded if d < D]
    raw, adj = today['raw'], today['adjusted']
    price_scale_ok = stock.get('scale_verified') is True
    volume_scale_ok = stock.get('volume_scale_verified') is True
    if len(prior) >= 20:
        v20 = prior[-20:]
        first = calendar.index(v20[0]['date'])
        missing = unresolved(rows, calendar[first:i])
        base = median(r['volume_shares'] for r in v20)
        result.update(vr20=today['volume_shares'] / base, volume_median=base,
                      volume20_first=v20[0]['date'], volume20_market_span=i-first,
                      volume20_unresolved=missing)
        if not missing and volume_scale_ok:
            result['core_volume'] = 'PASS' if result['vr20'] >= 3 else 'FAIL'
    if raw['close'] <= raw['open']:
        result['core_bull_nonlimit'] = 'FAIL'
    elif today['limit_up_raw'] is not None:
        result['core_bull_nonlimit'] = 'PASS' if raw['close'] < today['limit_up_raw'] else 'FAIL'
    if len(prior) >= 5 and price_scale_ok:
        h5bars = prior[-5:]
        first = calendar.index(h5bars[0]['date'])
        missing = unresolved(rows, calendar[first:i])
        h5 = max(r['adjusted']['high'] for r in h5bars)
        result.update(h5_adjusted=h5, close_adjusted=adj['close'], h5_first=h5bars[0]['date'],
                      h5_market_span=i-first, h5_unresolved=missing)
        if not missing:
            result['core_break'] = 'PASS' if adj['close'] > h5 else 'FAIL'
    core = combine([result[k] for k in ('core_volume', 'core_bull_nonlimit', 'core_break')])
    if stock.get('ordinary_10pct_eligible') is not True and core != 'FAIL':
        core = 'PENDING'

    def position(end):
        if not price_scale_ok or end < 19:
            return None
        window = calendar[end-19:end+1]
        closing = rows.get(calendar[end], {})
        if closing.get('status') != 'traded' or unresolved(rows, window):
            return None
        lows = [rows[d]['adjusted']['low'] for d in window if rows[d]['status'] == 'traded']
        return closing['adjusted']['close'] / min(lows) - 1 if lows else None

    result['l20'] = position(i)
    result['l20_pre'] = position(i-1) if i else None
    if price_scale_ok and len(traded) >= 21:
        atr_days = traded[-21:]
        first = calendar.index(atr_days[0])
        if not unresolved(rows, calendar[first:i+1]):
            trs = []
            for prev, current in zip(atr_days, atr_days[1:]):
                p = rows[prev]['adjusted']['close']
                b = rows[current]['adjusted']
                trs.append(max(b['high']-b['low'], abs(b['high']-p), abs(b['low']-p)))
            atr = sum(trs) / 20 * raw['close'] / adj['close']
            result['ATR20_raw'] = atr
            result['Pmax_D'] = (raw['close'] + atr/2).quantize(Decimal('.01'), rounding=ROUND_FLOOR)
            result['ATR20_first'] = atr_days[1]
            result['ATR20_market_span'] = i-calendar.index(atr_days[1])+1
    spread = raw['high']-raw['low']
    result.update(P1_D=raw['close'], S0_D=raw['open'],
                  CLV=(raw['close']-raw['low'])/spread if spread else None,
                  upper_wick_ratio=(raw['high']-max(raw['open'], raw['close']))/spread if spread else None,
                  high_touched_limit=(raw['high'] == today['limit_up_raw']) if today['limit_up_raw'] else None)
    future = calendar[i+1:i+6]
    if len(future) == 5:
        result.update(first_valid_plan=future[0], expiry=future[-1],
                      remaining_sessions=sum(d > T for d in future))
    result['core_status'] = core
    if core == 'FAIL':
        result.update(action='D', reason='已知核心条件不满足')
    elif core == 'PASS' and result['l20'] is not None and result['l20'] > Decimal('.4'):
        result.update(action='C1', reason='核心命中，L20超过40%')
    else:
        result.update(action='C2', reason='离线公式输出；必要资料、热点、风险和旧计划分钟有效性待外部核验')
    return result


def scan(payload):
    T = payload['T']
    date.fromisoformat(T)
    calendar = payload['calendar']
    if calendar != sorted(set(calendar)) or T not in calendar:
        raise ValueError('Calendar must be sorted, unique and contain T')
    for day in calendar:
        date.fromisoformat(day)
    tau, executed = timestamp(payload['tau']), timestamp(payload['execution_time'])
    tdate = date.fromisoformat(T)
    if tau > executed or tau > datetime.combine(tdate, time.max, BJ):
        raise ValueError('Cutoff later than execution time or end of T')
    if tau < datetime.combine(tdate, time(15), BJ) or executed < datetime.combine(tdate, time(15), BJ):
        raise ValueError('A completed T close is required')
    index = calendar.index(T)
    if len(calendar[index+1:]) < 5:
        raise ValueError('Verified future calendar must contain five market sessions for expiry')
    output, seen = [], set()
    for stock in payload['stocks']:
        if not stock['code'] or stock['code'] in seen:
            raise ValueError('Empty or duplicate stock code')
        seen.add(stock['code'])
        rows = normalize(stock, calendar, T)
        for D in calendar[max(0,index-4):index+1]:
            output.append(evaluate_stock(stock, rows, calendar, D, T))
    return {'strategy_version': '1.1', 'T': T, 'tau': payload['tau'],
            'data_kind': payload.get('data_kind', 'user_supplied_unverified'),
            'covered_stocks': len(seen), 'stock_signal_rows': len(output),
            'full_market_coverage_claimed': False, 'rows': output}
