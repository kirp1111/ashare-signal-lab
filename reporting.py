from pathlib import Path
from html import escape
import csv
import math
from datetime import date

def number(value, field, optional=False):
    if value is None or str(value).strip() == "":
        if optional: return None
        raise ValueError(f"missing {field}")
    try: result = float(value)
    except (ValueError, TypeError) as e: raise ValueError(f"invalid {field}") from e
    if not math.isfinite(result): raise ValueError(f"non-finite {field}")
    return result

def day(value):
    try:
        parsed = date.fromisoformat(value).isoformat()
    except (ValueError, TypeError) as e:
        raise ValueError("invalid date") from e
    if parsed != value: raise ValueError("date must use YYYY-MM-DD")
    return parsed

def read_csv(path, required):
    with Path(path).open(newline='',encoding='utf-8-sig') as f:
        reader=csv.DictReader(f)
        if not reader.fieldnames or len(set(reader.fieldnames)) != len(reader.fieldnames):
            raise ValueError("missing or duplicate CSV headers")
        missing=set(required)-set(reader.fieldnames)
        if missing: raise ValueError("missing columns: "+", ".join(sorted(missing)))
        result=list(reader)
    if not result: raise ValueError("empty dataset")
    if any(None in r for r in result): raise ValueError("extra fields in CSV row")
    if any(r.get(k) is None or not r[k].strip() for r in result for k in required):
        raise ValueError("missing required value in CSV row")
    return result

def fmt(value):
    if value is None: return "N/A"
    if isinstance(value,float): return f"{value:,.4f}".rstrip('0').rstrip('.')
    return str(value)

def table(records, columns):
    head=''.join(f'<th>{escape(title)}</th>' for key,title in columns)
    body=''.join('<tr>'+''.join(f'<td>{escape(fmt(r.get(key)))}</td>' for key,title in columns)+'</tr>' for r in records)
    if not body: body=f'<tr><td colspan="{len(columns)}">No matching records.</td></tr>'
    return '<div class="scroll"><table><thead><tr>'+head+'</tr></thead><tbody>'+body+'</tbody></table></div>'

def cards(items):
    return '<div class="cards">'+''.join(f'<div class="metric"><small>{escape(str(k))}</small><strong>{escape(fmt(v))}</strong></div>' for k,v in items)+'</div>'

def chart(series, title):
    # Each series is (label, values). Missing values break lines; no inferred values.
    colors=['#48c7c0','#f5b96b','#a5b4fc','#fa829b']
    valid=[v for _,vs in series for v in vs if v is not None]
    if not valid: return '<p>No chart data available.</p>'
    low=min(0,min(valid)); high=max(0,max(valid)); span=high-low or 1
    n=max(len(vs) for _,vs in series); w,h=760,220
    x=lambda i: 55+(w-75)*i/max(1,n-1)
    y=lambda v: 12+(h-38)*(high-v)/span
    parts=[f'<svg viewBox="0 0 {w} {h}" role="img" aria-label="{escape(title)}">']
    for i in range(5):
        v=low+span*i/4; yy=y(v)
        parts.append(f'<path d="M55 {yy:.1f} H{w-20}" stroke="#34465c" stroke-width="1"/><text x="3" y="{yy+4:.1f}" fill="#9fb2ca" font-size="10">{v:.3g}</text>')
    for idx,(label,vs) in enumerate(series):
        color=colors[idx%len(colors)]; segments=[]; segment=[]
        for i,v in enumerate(vs):
            if v is None:
                if segment: segments.append(segment);segment=[]
            else: segment.append((x(i),y(v)))
        if segment: segments.append(segment)
        for s in segments:
            if len(s)==1:
                xx,yy=s[0];parts.append(f'<circle cx="{xx:.2f}" cy="{yy:.2f}" r="3" fill="{color}"/>')
            else:
                coords=' '.join(f'{xx:.2f},{yy:.2f}' for xx,yy in s);parts.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="2.5"/>')
    parts.append('</svg>')
    legend=' '.join(f'<span style="color:{colors[i%len(colors)]}">{escape(label)}</span>' for i,(label,_) in enumerate(series))
    return '<h3>'+escape(title)+'</h3>'+''.join(parts)+'<div class="legend">'+legend+'</div>'

def report(path,title,subtitle,sections,demo=False):
    banner='SYNTHETIC DEMO / NOT MARKET DATA' if demo else 'USER-SUPPLIED DATA / PROVENANCE NOT VERIFIED'
    css="""*{box-sizing:border-box}body{margin:0;background:#0c1421;color:#e8f0fa;font:15px/1.6 system-ui,sans-serif}main{max-width:1120px;margin:auto;padding:36px 22px 60px}header{border-bottom:1px solid #304156;padding-bottom:24px;margin-bottom:24px}h1{font-size:clamp(28px,5vw,44px);line-height:1.13;margin:10px 0}h2{font-size:20px;margin-top:30px}h3{font-size:14px;color:#b8cbe0}p,small{color:#a7bad0}.tag{display:inline-block;font-size:12px;letter-spacing:1px;color:#ffd69a;border:1px solid #735b3a;padding:3px 8px;border-radius:4px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.metric,section{background:#152235;border:1px solid #304156;border-radius:10px;padding:18px}.metric strong{display:block;font-size:24px;color:#6be0d8;margin-top:5px;overflow-wrap:anywhere}section{margin:16px 0}.scroll{overflow:auto}table{width:100%;border-collapse:collapse;font-size:13px;text-align:left}th,td{border-bottom:1px solid #304156;padding:10px;white-space:nowrap}th{color:#9fb2ca}svg{width:100%;max-height:300px}legend,.legend{display:flex;gap:14px;flex-wrap:wrap;font-size:13px}footer{margin-top:24px;color:#a7bad0;font-size:12px}"""
    html=f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>{escape(title)}</title><style>{css}</style><main><header><span class="tag">{banner}</span><h1>{escape(title)}</h1><p>{escape(subtitle)}</p></header>'+''.join(f'<section><h2>{escape(heading)}</h2>{body}</section>' for heading,body in sections)+ '<footer>Research software, not investment advice. Verify source data and assumptions before drawing conclusions.</footer></main></html>'
    p=Path(path);p.parent.mkdir(parents=True,exist_ok=True);p.write_text(html,encoding='utf-8')

def spreadsheet_cell(value):
    """Preserve numbers and mark potentially formula-like strings as text."""
    if isinstance(value, str) and (
        value.startswith(("\t", "\r", "\n"))
        or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠"))
    ):
        return "'" + value
    return value


def write_csv(path, records, fields):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, fieldnames=fields)
        writer.writeheader()
        for row in records:
            writer.writerow({key: spreadsheet_cell(row.get(key)) for key in fields})
