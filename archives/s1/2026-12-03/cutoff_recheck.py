"""Resolve near-cutoff index rows without exposing excluded publication titles."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin

from acquire_s1 import OUT, read, save
from announcements import NEAR, STATIC, ann_pdf, cninfo, vendor

from recent import near

CURRENT=read(OUT/'ann_recent_checks.json',{})
codes=[c for c,r in CURRENT.items() if r.get('same_code_publication_time_unresolved')]

def run(code):
    f=read(OUT/'ann_by_code'/f'{code}.json')
    prev=f['vendor']
    fresh=vendor(code,cutoff_recheck=True)
    index={x['art_code']:x for x in prev['timestamped']+fresh['timestamped']}
    vi={**prev,'timestamped':list(index.values()),'excluded_title_keys':fresh['excluded_title_keys']}
    ids=Counter(r['orgId'] for r in f['cninfo']['same_code_visible'] if r.get('orgId'))
    exact=cninfo(code,f['name'],vi,coverage_start=NEAR,
                 org_override=ids.most_common(1)[0][0] if ids else None,cutoff_recheck=True)
    print(code, 'excluded identities',len(fresh['excluded_title_keys']),'coverage complete',exact['complete'],
          'remaining timestamps unresolved',exact['same_code_publication_time_unresolved'],flush=True)
    if not exact['complete'] or exact['same_code_publication_time_unresolved']>=CURRENT[code]['same_code_publication_time_unresolved']:
        return code,CURRENT[code]
    for r in exact['same_code_visible']:
        r['original_saved']=ann_pdf(code,str(r['announcementId']),urljoin(STATIC,r['adjunctUrl']))[0]
    return code,exact

with ThreadPoolExecutor(4) as pool:
    CURRENT.update(pool.map(run,codes))
save(OUT/'ann_recent_checks.json',CURRENT)
