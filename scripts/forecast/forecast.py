"""Monthly topic forecast for @divsjain. Inputs: import.csv (reels), retag.csv (themes), fill.json (R01-R06).
Base = all history, recency-weighted (half-life 60 days), log-mean shrunk toward the account typical.
Recent = reels posted in the 30 days ending 7 days before the export date (so every reel is at least 7 days old)."""
import csv,json,math,statistics as st,datetime as dt,sys
from collections import defaultdict
EXPORT_END=dt.date(2026,11,27)
rows=list(csv.reader(open('import.csv',encoding='utf-8')))[1:]
tag={r[0]:r[1] for r in list(csv.reader(open('retag.csv',encoding='utf-8')))[1:]}
D=[dict(date=dt.date.fromisoformat(r[17]),views=int(r[18]),theme=tag[r[0]]) for r in rows]
fill=json.load(open('fill.json'))
rt={'R01':'Love & relationships','R02':'Life-stage pressure','R03':"Men's emotions",'R04':'Mental health','R05':"Men's emotions",'R06':'Introverts'}
for k,v in fill.items(): D.append(dict(date=dt.date.fromisoformat(v[17]),views=int(v[18]),theme=rt[k]))
mature=EXPORT_END-dt.timedelta(days=7); start=mature-dt.timedelta(days=30)
D=[d for d in D if d['date']<=mature]
def w(d): return 0.5**((mature-d['date']).days/60)
def wmed(p):
  p=sorted(p); t=sum(x for _,x in p); c=0
  for v,x in p:
    c+=x
    if c>=t/2: return v
base_all=wmed([(d['views'],w(d)) for d in D])
recent=[d for d in D if d['date']>start]; base_recent=st.median(d['views'] for d in recent)
g=defaultdict(list)
for d in D: g[d['theme']].append(d)
out=[]
for th,L in g.items():
  ws=sum(w(d) for d in L); lm=sum(math.log(d['views']/base_all)*w(d) for d in L)/ws
  bx=math.exp(lm*ws/(ws+3))
  R=[d for d in L if d['date']>start]
  rx=st.median(d['views']/base_recent for d in R) if R else None
  mom=(rx/bx) if rx is not None else None
  n,nr=len(L),len(R)
  conf='High' if n>=20 and nr>=3 else 'Medium' if n>=8 else 'Low'
  if bx>=1.5 and mom is not None and nr>=3 and mom<0.6: call='Keep, but watch'
  elif bx>=1.5: call='Make more'
  elif rx is not None and nr>=2 and rx>=1.5 and (mom or 0)>1.2: call='Make more (rising)'
  elif bx>=0.8: call='Keep'
  else: call='Pause' if (rx is None or rx<1.0) else 'Keep'
  out.append([th,round(bx,2),None if rx is None else round(rx,2),None if mom is None else round(mom,2),n,nr,conf,call])
out.sort(key=lambda r:-r[1])
print('window',start+dt.timedelta(days=1),'to',mature,'recent reels',len(recent),'base_all',int(base_all),'base_recent',int(base_recent))
for r in out: print(r)
json.dump(out,open('forecast.json','w'))
