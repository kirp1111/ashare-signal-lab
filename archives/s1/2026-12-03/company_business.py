"""Preserve the half-year business descriptions of new S1 candidates."""
from concurrent.futures import ThreadPoolExecutor
import re

from acquire_s1 import OUT, read, save
from announcements import ann_pdf, vendor

HALF=re.compile(r'2026年半年度报告(?:全文)?[》”\s]*$')


def collect(code):
    state=read(OUT/'ann_by_code'/f'{code}.json',{})
    existing=next((x for x in state.get('relevant_docs',[]) if HALF.search(x['title']) and x.get('saved_pdf')),None)
    if existing:
        return code,existing
    entries=state.get('vendor') or vendor(code)
    record=next((x for x in entries.get('timestamped',[]) if HALF.search(x['title'])),None)
    if record:
        ident=record['art_code']
        url=f'https://pdf.dfcfw.com/pdf/H2_{ident}_1.pdf'
        found,size=ann_pdf(code,ident,url)
        return code,{'id':ident,'url':url,'title':record['title'],'published':record['display_time'],
                     'saved_pdf':found,'text_bytes':size}
    return code,None


if __name__=='__main__':
    needed=sorted(read(OUT/'peer_additions.json',{}))
    with ThreadPoolExecutor(12) as pool:
        results=dict(pool.map(collect,needed))
    save(OUT/'company_business_docs.json',results)
    for code,entry in results.items():
        print(code,entry and entry['saved_pdf'],entry and entry['id'],flush=True)
