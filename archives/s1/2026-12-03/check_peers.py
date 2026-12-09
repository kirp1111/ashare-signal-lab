"""Reproduce the verified close-to-limit sequence of a documented same-direction peer."""
from concurrent.futures import ThreadPoolExecutor
from shutil import copy2
import sys
from acquire_s1 import OUT, RAW, T, read, save, tencent
from checks import peer_chain
from issuer_business import choose

Y=OUT.parent.parent/'s1_20261202'


def pick():
    prev=read(Y/'review_notes.json')['execution_review']
    prev_chain=read(Y/'out/peer_chains.json')
    valid=read(OUT/'minute_review.json',{})
    signal=read(OUT/'scan.json',[])
    near={r['code'] for r in signal if r['core_status']=='PASS' and r.get('l20') is not None
          and r['l20']<=.4 and valid.get(r['code']+'_'+r['D'],{}).get('state') in ('valid','new')}
    current={x['code']:x for x in read(OUT/'all_mainboard_board_streaks.json',{}).get(T,[])}
    excluded=read(Y/'review_notes.json')['risk_exclusions']
    pairs={}
    for c,old in prev.items():
        if c not in near or c in excluded:
            continue
        p,d=old['peer'],old['evidence_day']
        chain=prev_chain.get(p+'_'+d,{})
        if p in current:
            first=current[p]
            pairs[c]=(p,T,first['chain'],first['name'])
        elif chain.get('verified'):
            pairs[c]=(p,d,chain['labelled_streak'],old['peer_name'])
    pairs.update({c:x for c,x in read(OUT/'peer_additions.json',{}).items() if c in near and c not in excluded})
    save(OUT/'peer_assignments.json',pairs)
    return pairs


def check(pair):
    code,day,count,_=pair
    return code+'_'+day,peer_chain(code,day,count)


def business(code,name,old):
    if old and old.get('saved_pdf'):
        key=code+'_'+old['id']
        for suf in ('pdf','txt','meta.json'):
            x=Y/'raw/ann_pdf'/f'{key}.{suf}'
            if x.is_file():
                copy2(x,RAW/'ann_pdf'/x.name)
        if (RAW/'ann_pdf'/f'{key}.pdf').is_file():
            return code,old
    return choose(code,name)


def main():
    (RAW/'ann_pdf').mkdir(exist_ok=True)
    tasks=read(OUT/'peer_assignments.json') if '--offline' in sys.argv else pick()
    pairs=sorted(set(tuple(v) for v in tasks.values()))
    if '--offline' not in sys.argv:
        names={c:n for c,d,b,n in pairs}
        prev=read(Y/'out/peer_business_docs.json',{})
        with ThreadPoolExecutor(12) as pool:
            list(pool.map(lambda c: tencent(c,'',True) or tencent(c,''), names))
            docs=dict(pool.map(lambda p:business(*p,prev.get(p[0])),names.items()))
        save(OUT/'peer_business_docs.json',docs)
        for c,n in names.items():
            f=docs.get(c) or {}
            print('issuer',c,n,f.get('saved_pdf'),f.get('url'),flush=True)
    with ThreadPoolExecutor(6) as pool:
        chains=dict(pool.map(check,pairs))
    save(OUT/'peer_chains.json',chains)
    for k,row in chains.items():
        print('prices',k,row['labelled_streak'],row['verified'],flush=True)


if __name__=='__main__':
    main()
