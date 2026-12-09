"""Recover actual issuer business descriptions from pre-cutoff official reports."""
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin
from acquire_s1 import OUT, RAW, read, save
from announcements import STATIC, ann_pdf, cninfo, norm, vendor

PEERS = dict(x.split(':') for x in (
    '600619:海立股份','600839:四川长虹','002872:天圣制药','002197:证通电子','002261:拓维信息',
    '600584:长电科技','600520:三佳科技','603061:金海通','002368:太极股份','003031:中瓷电子',
    '002708:光洋股份','600227:赤天化','688485:九州一轨','603626:科森科技','603773:沃格光电',
    '605358:立昂微','000409:云鼎科技','600589:大位科技','603030:全筑股份','603960:克来机电',
    '600280:中央商场','002713:东易日盛','002081:金螳螂','603203:快克智能','002409:雅克科技',
    '000962:东方钽业','002724:海洋王','603303:得邦照明','600722:金牛化工','002298:中电鑫龙',
    '002990:盛视科技','600797:浙大网新','002971:和远气体','002642:荣联科技','000034:神州数码',
    '603220:中贝通信','603929:亚翔集成',
))
FRIDAY = RAW.parent.parent/'s1_20261127/out/ann_by_code'


def choose(code,name):
    # Retain the previous archive only for an unchanged, dated business source.
    old=read(FRIDAY/(code+'.json'),{})
    archive=[r for r in old.get('relevant_docs',[]) if '2026年半年度报告' in r['title'] and '摘要' not in r['title'] and r['saved_pdf']]
    if archive:
        d=archive[0]
        if ann_pdf(code,d['id'],d['url'])[0]:
            return code,d
    v=vendor(code)
    a=cninfo(code,name,v,alternate=True,coverage_start='2026-08-01')
    rows=[r for r in a.get('same_code_visible',[]) if '2026年半年度报告' in r['announcementTitle'] and '摘要' not in r['announcementTitle']]
    if rows:
        x=rows[0]
        doc={'id':str(x['announcementId']),'title':x['announcementTitle'],'published':x['published'],
             'url':urljoin(STATIC,x['adjunctUrl'])}
    else:
        rows=[r for r in v.get('timestamped',[]) if '2026年半年度报告' in r['title'] and '摘要' not in r['title']]
        if not rows:
            return code,None
        x=rows[0]
        doc={'id':x['art_code'],'title':x['title'],'published':x['display_time'],
             'url':'https://pdf.dfcfw.com/pdf/H2_'+x['art_code']+'_1.pdf'}
    doc['saved_pdf']=ann_pdf(code,doc['id'],doc['url'])[0]
    return code,doc


if __name__=='__main__':
    with ThreadPoolExecutor(max_workers=10) as p:
        values=dict(p.map(lambda x:choose(*x), PEERS.items()))
    save(OUT/'peer_business_docs.json',values)
    for c,d in values.items():
        print(c,PEERS[c],d.get('url') if d else None,flush=True)
