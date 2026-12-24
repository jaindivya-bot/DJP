import csv,re,statistics as st
rows=list(csv.reader(open('import.csv',encoding='utf-8')))[1:]
import json
FULL={r['Permalink']:' '.join(r['Description'].split()).lower() for r in json.load(open('reels.json'))}
TH=[("Spirituality",r"krishna|gita|arjun|karma|\bgod\b|bhagwan|mahabharat|ramayan|shiva|spiritual|meditat"),
("Nice men",r"nice (men|man|guy)|nice guys"),
("Men's heartbreak",r"(heartbreak|breakup)[^.]{0,80}\b(man|men|boy|he|him)\b|\b(man|men|boy)\b[^.]{0,80}(heartbreak|breakup)"),
("Men's life stages",r"birthday|grows twice|eldest son|in his (20s|30s|twenties|thirties)|\bat \d\d\b|man (turns|at) \d\d"),
("What men want in love",r"\b(men|boys|a man|he)\b[^.]{0,60}\b(want|need|ask for|looking for)\b|lose a good man|good man"),
("Men's emotions",r"\b(men|boys|a man|son)\b"),
("Women & self-worth",r"\b(woman|women|she|her|girl|girls)\b"),
("Family & siblings",r"\b(mother|father|parent|parents|sibling|siblings|daughter|family|gen z|mom|dad)\b"),
("Friendship & the right people",r"friend|right people|people in your life|meeting someone|train journey"),
("Timing & destiny",r"take time|takes time|wrong time|right time|meant to be|invisible string|destiny|universe"),
("Signs & mixed signals",r"\bsigns?\b|texts? (first|back)|mixed signal|not into you"),
("Standards & boundaries",r"boundar|respect|deserve|toxic|compromis|red flag|non-negotiable"),
("Love languages & small gestures",r"love language|small things|little things|gesture"),
("Marriage & partnership",r"marri|husband|wife|couple|spouse"),
("Heartbreak & moving on",r"heartbreak|breakup|break up|\bex\b|move on|moving on|let go|closure"),
("Introverts",r"introvert"),
("Everyday psychology",r"\btheory\b|\beffect\b|psycholog|ever (noticed|wondered|taken)|\bbrain\b"),
("Money",r"money|\brich\b|invest|financ|salary|wealth"),
("Career & growth",r"career|\bjob\b|corporate|boss|business|entrepreneur|startup|office|success"),
("Love & relationships",r"love|relationship|dating|partner")]
OV={ # manual overrides for the biggest winners: id -> (theme, hook)
"E325":("Timing & destiny","Universal truth"),"E163":("Friendship & the right people","Universal truth"),"E386":("Men's life stages","Statement about men"),
"E157":("Timing & destiny","Named theory"),"E371":("Love languages & small gestures","Contrarian claim"),"E451":("Men's life stages","Statement about men"),
"E231":("Marriage & partnership","Contrarian claim"),"E161":("Timing & destiny","Contrarian claim"),"E322":("Nice men","Contrarian claim"),
"E034":("Men's life stages","Statement about men"),"E494":("Nice men","Contrarian claim"),"E059":("Signs & mixed signals","Contrarian claim"),
"E470":("Standards & boundaries","Contrarian claim"),"E499":("Men's life stages","Statement about men"),"E311":("Nice men","Statement about men"),
"E182":("Timing & destiny","Named theory"),"E007":("Friendship & the right people","Universal truth"),"E235":("Money","Named theory"),
"E259":("Standards & boundaries","Named theory"),"E448":("Timing & destiny","Universal truth"),"E436":("Everyday psychology","Question"),
"E109":("Friendship & the right people","Statement about men"),"E271":("Friendship & the right people","Statement about men"),
"E145":("What men want in love","Statement about men"),"E461":("Timing & destiny","Pop-culture reference"),"E442":("Marriage & partnership","Contrarian claim"),
"E024":("Introverts","Contrarian claim"),"E158":("Friendship & the right people","Universal truth"),"E414":("What men want in love","Contrarian claim"),
"E177":("Self-growth & mindset","Named theory"),"E475":("Men's emotions","Statement about men"),"E458":("Men's heartbreak","Universal truth"),
"E438":("Men's emotions","Statement about men"),"E431":("Everyday psychology","Question"),"E251":("Money","Universal truth"),
"E206":("Love languages & small gestures","Named theory"),"E108":("Family & siblings","Bold statement"),"E006":("Self-growth & mindset","Universal truth"),
"E154":("Standards & boundaries","Number / list"),"E545":("Timing & destiny","Universal truth"),"E167":("Women & self-worth","Statement about women"),
"E117":("Self-growth & mindset","Universal truth"),"E443":("Nice men","Contrarian claim"),"E068":("Career & growth","Number / list"),
"E548":("Nice men","Statement about men"),"E427":("Heartbreak & moving on","Universal truth"),"E067":("Love & relationships","Contrarian claim"),
"E385":("Family & siblings","Universal truth"),"E119":("Family & siblings","Universal truth"),"E063":("Friendship & the right people","Question"),
"E013":("Men's emotions","Statement about men"),"E324":("Marriage & partnership","Universal truth"),"E037":("Men's emotions","Statement about men"),
"E289":("Self-growth & mindset","Universal truth"),"E413":("Self-growth & mindset","Contrarian claim"),"E530":("Everyday psychology","Question"),
"E041":("Nice men","Contrarian claim"),"E039":("Standards & boundaries","Universal truth"),"E561":("Everyday psychology","Question"),
"E021":("Friendship & the right people","Universal truth"),"E004":("Heartbreak & moving on","Superlative claim"),"E459":("What men want in love","Contrarian claim"),
"E554":("Standards & boundaries","Named theory"),"E320":("What men want in love","Statement about men")}
out=[["ID","Theme","Hook"]]
for r in rows:
  t=FULL.get(r[34],r[13].lower())
  theme='Self-growth & mindset'
  for n,p in TH:
    if re.search(p,t): theme=n; break
  hook=r[6]
  first=r[13].lower()
  if hook=='Bold statement':
    if re.search(r"\b(is not|isn.t|aren.t|are not|don.t|doesn.t|do not|does not|never|not because|not about|it.s not)\b",first): hook='Contrarian claim'
    elif re.search(r'\b(men|man|boys|son|he|guy|guys|brother)\b',first): hook='Statement about men'
    elif re.search(r'\b(woman|women|she|her|girls?)\b',first): hook='Statement about women'
  if r[0] in OV: theme=OV[r[0]][0]
  out.append([r[0],theme,hook])
csv.writer(open('retag.csv','w',newline='',encoding='utf-8')).writerows(out)
from collections import defaultdict
med=35416.5; g=defaultdict(list); h=defaultdict(list)
V={r[0]:int(r[18]) for r in rows}
for i,th,hk in out[1:]: g[th].append(V[i]/med); h[hk].append(V[i]/med)
for k,v in sorted(g.items(),key=lambda kv:-st.median(kv[1])): print(f"{k:34} n={len(v):3} med={st.median(v):5.2f}")
print()
for k,v in sorted(h.items(),key=lambda kv:-st.median(kv[1])): print(f"{k:34} n={len(v):3} med={st.median(v):5.2f}")
