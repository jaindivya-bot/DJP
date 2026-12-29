import csv,statistics as st,math,re,datetime as dt
from collections import defaultdict
rows=list(csv.reader(open('import.csv',encoding='utf-8')))[1:]
tag={r[0]:(r[1],r[2]) for r in list(csv.reader(open('retag.csv',encoding='utf-8')))[1:]}
D=[]
for r in rows:
  th,hk=tag[r[0]]; f=r[13].lower()
  D.append(dict(date=dt.date.fromisoformat(r[17]),views=int(r[18]),theme=th,hook=hk,
    about='men' if re.search(r'\b(men|man|boys|he|his|him|son)\b',f) else 'women' if re.search(r'\b(woman|women|she|her|girls?)\b',f) else 'other',
    len='<35' if int(r[14])<35 else '35-49' if int(r[14])<50 else '50+'))
def rank(a):
  s=sorted(range(len(a)),key=lambda i:a[i]); r=[0]*len(a)
  for k,i in enumerate(s): r[i]=k
  return r
def sp(a,b):
  if len(a)<3: return float('nan')
  ra,rb=rank(a),rank(b); n=len(a); ma=sum(ra)/n; mb=sum(rb)/n
  den=math.sqrt(sum((x-ma)**2 for x in ra)*sum((y-mb)**2 for y in rb)); return sum((x-ma)*(y-mb) for x,y in zip(ra,rb))/den if den else float('nan')
def wmed(vals):  # weighted median of (value,weight)
  vals=sorted(vals); tot=sum(w for _,w in vals); c=0
  for v,w in vals:
    c+=w
    if c>=tot/2: return v
def model(train, end, mode, half=None, k=None):
  # returns scorer(d)->predicted log-multiple
  base_pairs=[]; 
  def w(d):
    age=(end-d['date']).days
    if mode=='exp': return 0.5**(age/half)
    return 1.0
  base=wmed([(d['views'],w(d)) for d in train])
  feats=['theme','hook','about','len']
  tables={}
  for f in feats:
    g=defaultdict(list)
    for d in train: g[d[f]].append((math.log(d['views']/base),w(d)))
    tbl={}
    for key,vs in g.items():
      wsum=sum(x for _,x in vs); m=sum(v*x for v,x in vs)/wsum
      kk=k if k is not None else 3
      tbl[key]=m*wsum/(wsum+kk)   # shrink toward 0 (the account typical) when little data
    tables[f]=tbl
  return lambda d: sum(tables[f].get(d[f],0.0) for f in feats)/len(feats)
months=[dt.date(2026,m,1) for m in range(2,12)]
def nxt(d): return dt.date(d.year+(d.month==12),d.month%12+1,1)
configs={'Last 1 month only':('flat',30,None),'Last 3 months':('flat',91,None),'All history':('flat',9999,None),
 'Recency-weighted (half-life 30 days, all history)':('exp',9999,30),'Recency-weighted (half-life 60 days)':('exp',9999,60)}
res=defaultdict(lambda: defaultdict(list))
for m in months:
  test=[d for d in D if m<=d['date']<nxt(m)]
  if len(test)<10: continue
  tb=st.median(d['views'] for d in test)
  for name,(mode,days,half) in configs.items():
    train=[d for d in D if m-dt.timedelta(days=days)<=d['date']<m]
    if len(train)<10: continue
    f=model(train,m,mode,half)
    pred=[f(d) for d in test]; act=[d['views'] for d in test]
    res[name]['reel_rho'].append(sp(pred,act))
    k=max(1,len(test)//5); top=sorted(range(len(test)),key=lambda i:-pred[i])[:k]
    res[name]['top20_win'].append(sum(act[i]>=1.5*tb for i in top)/k)
    # topic level: predicted theme score vs actual theme median next month (themes with >=3 reels)
    g=defaultdict(list)
    for d in test: g[d['theme']].append(d['views']/tb)
    th=[t for t,v in g.items() if len(v)>=3]
    ps=[f({'theme':t,'hook':'_','about':'_','len':'_'})*4 for t in th]; ac=[st.median(g[t]) for t in th]
    res[name]['topic_rho'].append(sp(ps,ac))
    best=th[max(range(len(th)),key=lambda i:ps[i])] if th else None
    res[name]['best_topic_beats'].append(1.0 if best and st.median(g[best])>=1.0 else 0.0)
print(f"{'method':52} reel-rank  top20%-hit  topic-rank  #1-topic-beats-typical")
for name in configs:
  r=res[name]; mean=lambda xs:sum(x for x in xs if x==x)/max(1,len([x for x in xs if x==x]))
  print(f"{name:52} {mean(r['reel_rho']):9.2f}  {mean(r['top20_win']):9.0%}  {mean(r['topic_rho']):10.2f}  {mean(r['best_topic_beats']):8.0%}   (n months={len(r['reel_rho'])})")
print('reels per month:',[sum(1 for d in D if m<=d['date']<nxt(m)) for m in months])
