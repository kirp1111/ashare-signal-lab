"""Repeat the candidate and peer price evidence requests through the frozen T."""
from concurrent.futures import ThreadPoolExecutor

from acquire_s1 import OUT, T, read, save, sina, tencent
from enrich import minute
from market import bars, quote

PEERS={'002197','002872','600619','600839','002261','000158','600584','002156','600520',
       '002368','003031','002708','600227','688485','603626','603773','605358','000409',
       '000510','600589','603030','603960','600280','002713','002081','603203','603061','002409',
       '000962','002724','603303','002827','002096','002037','000993','601933','002251',
       '600722','002246','000603','603990','603373','002298','002990','600797','603636','600487',
       '603667','003021','002642','603220','002971','600330','603186','002008','002436',
       '603283','603052','002837','603929','002025','603051','603124','600186','000034','603297'}



def collect(job):
    kind,code=job
    operations={'minute':lambda:minute(code) or minute(code,True),
                'tx':lambda:tencent(code,'',True) or tencent(code,''),
                'sina':lambda:sina(code,'sina',2),'limit':lambda:quote(code),
                'qfq':lambda:bars(code,True)}
    return [kind,code,bool(operations[kind]())]


if __name__=='__main__':
    found=[r for r in read(OUT/'scan.json') if r['core_status']=='PASS']
    minute_codes={r['code'] for r in found if r.get('min_low_cross_dates')}
    bottom={r['code'] for r in found if r.get('l20') is not None and r['l20']<=.4}
    listed_today={r['c'] for r in read(OUT/f'seal_{T}.json',{}).get('pool',[]) if r.get('lbc',0)>=2}
    jobs={(kind,c) for c in bottom for kind in ('tx','sina')}
    jobs.update(('tx',c) for c in listed_today | PEERS)
    jobs.update(('minute',c) for c in minute_codes)
    jobs.update(('qfq',r['code']) for r in found if r['code'] in bottom and r.get('corp_action_D_to_T'))
    with ThreadPoolExecutor(max_workers=19) as pool:
        save(OUT/'extra_market.json',list(pool.map(collect,sorted(jobs))))
