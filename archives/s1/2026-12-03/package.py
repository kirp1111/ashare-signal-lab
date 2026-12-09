"""Build the dated S1 evidence archive and preserve the exact offline inputs."""
from collections import Counter
from hashlib import sha256
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile
from acquire_s1 import OUT, T, read

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
FRIDAY=ROOT/'s1_20261127'
MONDAY=ROOT/'s1_20261130'
TUESDAY=ROOT/'s1_20261201'
WEDNESDAY=ROOT/'s1_20261202'
PRIOR=ROOT/'prior_s1'/'s1_run'/'raw'
PREFIX='S1_'+T.replace('-','')
DEST=ROOT/('s1_delivery_'+T.replace('-',''))


def futuresafe_files():
    n=read(HERE/'review_notes.json')
    candidate_codes=set(n['execution_review']) | set(n['risk_exclusions'])
    app_sources={url for group in n.values() for decision in group.values() for url in decision.get('sources',[])}
    peer_ids={u.rsplit('/',1)[-1].split('.')[0] for u in app_sources if u.lower().endswith('.pdf')}
    peer_ids|={x.removeprefix('H2_').removesuffix('_1') for x in peer_ids if x.startswith('H2_')}
    peer_ids.add('sse_2022_case')
    for path in sorted(HERE.rglob('*')):
        if not path.is_file() or '__pycache__' in path.parts or path.suffix=='.tmp':
            continue
        if path.name in ('initial_scan.json','market_history.json','peer_review.py','repair_disclosures.py',
                          'recover_other_originals.py'):
            continue
        group=path.parent.name
        if group=='ann_pdf':
            keep=path.name.split('_',1)[0] in candidate_codes or any(x in path.name for x in peer_ids)
            if not keep:
                continue
        yield path
    for f in sorted(PRIOR.rglob('*.json')):
        yield f
    for name in ('out/sina_directory.json','out/sh_list.json','review_notes.json'):
        yield FRIDAY/name
    for directory in ('raw/em_daily','raw/minute_sina','raw/minute_sina_alt'):
        for f in sorted((FRIDAY/directory).glob('*.json')):
            yield f
    for f in sorted((FRIDAY/'out').glob('seal_*.json')):
        yield f
    for name in ('out/sina_directory.json','out/sh_list.json','out/history_input_snapshot.json','review_notes.json'):
        yield MONDAY/name
    for directory in ('raw/sina','raw/em_daily','raw/minute_sina','raw/minute_sina_alt','raw/tx_day','raw/tx_day_alt'):
        for f in sorted((MONDAY/directory).glob('*.json')):
            yield f
    for f in sorted((MONDAY/'raw/source_evidence').glob('csrc_*')):
        yield f
    for f in sorted((MONDAY/'raw/ann_pdf').glob('600666_sse_2022_case.*')):
        yield f
    for name in ('out/sina_directory.json','out/tencent_quotes.json','out/sh_list.json','out/universe_names.json','review_notes.json'):
        yield TUESDAY/name
    for directory in ('raw/em_daily','raw/sina','raw/minute_sina','raw/minute_sina_alt','raw/tx_day_alt','raw/tx_day'):
        for f in sorted((TUESDAY/directory).glob('*.json')):
            yield f
    for name in ('out/sina_directory.json','out/tencent_quotes.json','out/sh_list.json','out/universe_names.json',
                 'out/peer_chains.json','out/peer_business_docs.json','review_notes.json'):
        yield WEDNESDAY/name
    for directory in ('raw/em_daily','raw/sina','raw/minute_sina','raw/minute_sina_alt','raw/tx_day_alt','raw/tx_day'):
        for f in sorted((WEDNESDAY/directory).glob('*.json')):
            yield f
    for stem in ('sse_rule_original','szse_rule_original'):
        for f in sorted((FRIDAY/'raw/source_evidence').glob(stem+'.*')):
            yield f
    for f in sorted(DEST.glob(PREFIX+'*')):
        if f.suffix in ('.md','.csv'):
            yield f


def main():
    name=DEST/(PREFIX+'_evidence.zip')
    temp=name.with_suffix('.zip.tmp')
    proof={}
    counts=Counter()
    with ZipFile(temp,'w',compression=ZIP_DEFLATED,compresslevel=5) as z:
        for path in futuresafe_files():
            member=path.relative_to(ROOT).as_posix()
            if member in proof:
                continue
            body=path.read_bytes()
            proof[member]=sha256(body).hexdigest()
            counts[path.suffix]+=1
            z.writestr(member,body)
        from json import dumps
        z.writestr('sha256_manifest.json',dumps(proof,ensure_ascii=False,separators=(',',':')))
    with ZipFile(temp) as z:
        assert z.testzip() is None
        assert len(z.namelist())==len(proof)+1
    temp.replace(name)
    print(name.name,name.stat().st_size,len(proof)+1,dict(counts),flush=True)


if __name__=='__main__':
    main()
