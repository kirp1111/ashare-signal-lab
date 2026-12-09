"""Merge verified earlier disclosures with the current dated issuer review."""
from pathlib import Path
import re

from acquire_s1 import OUT, RAW, T, read, save

ROOT=Path(__file__).resolve().parent
ARCHIVE=ROOT.parent/'s1_20261202'
UPDATES=read(OUT/'issuer_decision_updates.json',{})
CONFIG=read(OUT/'peer_assignments.json',{})
PEERS=read(OUT/'peer_business_docs.json',{})
BUSINESS=read(OUT/'company_business_docs.json',{})
PREVIOUS=read(ARCHIVE/'review_notes.json')
QUOTES=read(OUT/'tencent_quotes.json',{})
DEFAULT='已核披露与解禁索引未见覆盖本计划期的减持、解禁或停牌安排。'
QUARTER=re.compile(r'2026年(?:第三季度|三季度)报告[》”\s]*$')
HALF=re.compile(r'2026年半年度报告(?:全文)?[》”\s]*$')


def issuer(code):
    p=OUT/'ann_by_code'/f'{code}.json'
    return read(p,{}).get('relevant_docs',[])


def selected(docs, pattern):
    found=[x for x in docs if x.get('saved_pdf') and re.search(pattern,x.get('title',''))]
    return max(found,key=lambda r:r['published'],default={})


def publication(doc):
    return doc['published'][:19].replace('T',' ')


def latest_continuity(code,day):
    q=QUOTES.get(code,{})
    if day==T:
        return '所列连板在12月3日收盘确认。'
    if q.get('close') and q.get('upper')==q.get('close'):
        return '该历史连续封板段与12月3日的封板分别记录。'
    if q.get('close') and q.get('upper'):
        return '所列为历史连板段，12月3日该同行未收盘封板。'
    return '所列为历史连板段。'


def build():
    observations={**PREVIOUS['hotspot_observation'],**UPDATES.get('observation',{})}
    exclusions={**PREVIOUS['risk_exclusions'],**UPDATES.get('excluded',{})}
    records={}
    for code,(peer,date,streak,peer_name) in CONFIG.items():
        review=PREVIOUS['execution_review'].get(code,{})
        updates=UPDATES.get('reviewed',{}).get(code)
        if code in exclusions or not (review or updates):
            continue
        n=dict(review)
        sources=n.get('sources',[])[:]
        if updates:
            n.update(updates)
            sources += updates.get('sources',[])
        industry=PEERS.get(peer) or {}
        docs=issuer(code)
        q3=selected(docs,QUARTER)
        h1=selected(docs,HALF) or BUSINESS.get(code) or {}
        if q3:
            n.update(quarter_id=q3['id'],quarter_time=publication(q3))
        n.setdefault('quarter_id',None)
        n.setdefault('quarter_time','待核')
        n.setdefault('risk','')
        n.setdefault('schedule',DEFAULT)
        n['counter']=re.sub(r'\s*(?:截至12月2日该段连续封板已中断。|12月2日再度封板，使用表中已核连续封板段。)','',n['counter'])
        n.update(peer=peer,peer_name=peer_name,evidence_day=date,streak_freshness=latest_continuity(peer,date))
        sources.extend(x for x in (q3.get('url'),h1.get('url'),industry.get('url')) if x)
        n['sources']=list(dict.fromkeys(sources))
        n['business_source_confirmed']=bool(industry.get('saved_pdf') and industry.get('url') and
                                             (review or h1.get('saved_pdf')))
        records[code]=n
        observations.pop(code,None)
    save(ROOT/'review_notes.json',{'execution_review':records,'hotspot_observation':observations,'risk_exclusions':exclusions})
    print('Issuer reviews',len(records),'observations',len(observations),'major risk exclusions',len(exclusions),flush=True)


if __name__=='__main__':
    build()
