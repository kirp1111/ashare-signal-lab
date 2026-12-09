"""Verify the recent issuer window against exact CNINFO IDs and save its originals."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from urllib.parse import urljoin

from acquire_s1 import OUT, RAW, read, save
from announcements import NEAR, STATIC, ann_pdf, cninfo


def near(item):
    code, name = item
    data=read(OUT/'ann_by_code'/(code+'.json'),{})
    if not data:
        return code, {'complete':False,'missing_index':True}
    v=data['vendor']
    official_ids=Counter(r['orgId'] for r in data['cninfo']['same_code_visible'] if r.get('orgId'))
    issuer_id=official_ids.most_common(1)[0][0] if official_ids else None
    exact=cninfo(code,name,v,coverage_start=NEAR,org_override=issuer_id)
    rows=exact['same_code_visible']
    existing={d['id'] for d in data['relevant_docs'] if d.get('saved_pdf')}
    for row in rows:
        identifier=str(row['announcementId'])
        if identifier in existing:
            row['original_saved']=True
        elif row.get('adjunctUrl'):
            row['original_saved']=ann_pdf(code,identifier,urljoin(STATIC,row['adjunctUrl']))[0]
    return code,exact


if __name__=='__main__':
    import sys
    candidates=dict(s.split(':',1) for s in sys.argv[1:])
    with ThreadPoolExecutor(max_workers=12) as pool:
        values=dict(pool.map(near,candidates.items()))
    previous=read(OUT/'ann_recent_checks.json',{})
    previous.update(values)
    save(OUT/'ann_recent_checks.json',previous)
    for code, v in values.items():
        print(code,v.get('total_reported'),v.get('records_examined'),v.get('complete'),
              v.get('same_code_publication_time_unresolved'),
              sum(not x.get('original_saved') for x in v.get('same_code_visible',[])),flush=True)
