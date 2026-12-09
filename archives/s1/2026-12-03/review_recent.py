"""Reconcile exact-code 20-session disclosure searches for the provisional execution set."""
from concurrent.futures import ThreadPoolExecutor
from acquire_s1 import OUT, read, save
from recent import near

names={r['code']:r['name'] for r in read(OUT/'scan.json',[])}
peers=read(OUT/'peer_assignments.json',{})
previous=read(OUT/'ann_recent_checks.json',{})
codes=[c for c in sorted(peers) if (OUT/'ann_by_code'/f'{c}.json').is_file() and c not in previous]
print('Exact Chinese disclosure queries scheduled',len(codes),flush=True)
with ThreadPoolExecutor(12) as pool:
    checked=dict(pool.map(near,((c,names[c]) for c in codes)))
previous.update(checked)
save(OUT/'ann_recent_checks.json',previous)
for code,entry in sorted(previous.items()):
    print(code,entry.get('total_reported'),entry.get('complete'),entry.get('same_code_publication_time_unresolved'),
          [x['announcementTitle'] for x in entry.get('same_code_visible',[]) if not x.get('original_saved')],flush=True)
