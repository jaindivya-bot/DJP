"""Reel learning loop for @divsjain.

Turns posted-reel performance into learnings and a brief for the next batch.

  python3 loop.py            # ingest everything in data/raw, analyse, write outputs

Inputs (data/raw):
  meta-export-*.csv   Meta Business Suite export (views, reach, likes, shares, saves, follows, comments, caption)
  public-*.md         vidIQ public reel pulls (plays, likes, comments, duration, caption start)
  posted.csv          (loop folder) which library script each reel came from: shortcode,script_id,version,note
  library.json        (loop folder) the DJP Script Library scripts

Outputs:
  data/reels.json     one row per reel, latest numbers, tags, score
  learnings.md        what is working and what is not, with evidence
  next-batch.md       the mix for the next batch, follow-ups to winners, and library scripts ranked to film next
  dashboard.json      the same results, for the Script Library page
"""
import csv, glob, json, math, os, re, statistics as st, datetime as dt, difflib
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
P = lambda *a: os.path.join(HERE, *a)
TODAY = dt.date.today()
MATURE_DAYS = 7          # a reel is judged after 7 days
EARLY_DAYS = 2           # early read after 2 days
BASE_WINDOW = 90         # baseline = median views of mature reels posted in the 90 days before
RECENT_DAYS = 120        # learnings are drawn from reels posted in the last 120 days
SHRINK = 3               # pulls small groups toward "typical" (1.0x)

# ---------- ingest ----------
def num(s):
    s = str(s).strip().replace(',', '')
    if not s: return None
    m = re.match(r'([\d.]+)\s*([KkMm]?)', s)
    if not m: return None
    v = float(m.group(1)); u = m.group(2).upper()
    return v * (1e3 if u == 'K' else 1e6 if u == 'M' else 1)

def code_of(url):
    m = re.search(r'/(?:reel|p)/([^/?#]+)', url or '')
    return m.group(1) if m else url

def ingest():
    R = {}
    for f in sorted(glob.glob(P('data/raw/meta-export-*.csv'))):
        checked = re.search(r'(\d{4}-\d{2}-\d{2})', f).group(1)
        for r in csv.DictReader(open(f, encoding='utf-8')):
            c = code_of(r['Permalink'])
            posted = dt.datetime.strptime(r['Publish time'], '%m/%d/%Y %H:%M').date().isoformat()
            row = R.setdefault(c, {'code': c})
            if checked >= row.get('checked', ''):
                row.update(checked=checked, posted=posted, secs=num(r['Duration (sec)']),
                           caption=' '.join(r['Description'].split()), views=num(r['Views']),
                           likes=num(r['Likes']), comments=num(r['Comments']))
            # Meta-only metrics are kept from the latest export that has them
            if checked >= row.get('meta_checked', ''):
                row.update(meta_checked=checked, reach=num(r['Reach']), shares=num(r['Shares']),
                           saves=num(r['Saves']), follows=num(r['Follows']), meta_views=num(r['Views']))
    hdr = re.compile(r'^### (\S+) — ([\d.,]+[KM]?) plays(?:, ([\d.,]+[KM]?) likes)?(?:, ([\d.,]+[KM]?) comments)?, (\d+)s, posted (\d{4}-\d{2}-\d{2})(, pinned)?')
    for f in sorted(glob.glob(P('data/raw/public-*.md'))):
        checked = re.search(r'(\d{4}-\d{2}-\d{2})', os.path.basename(f)).group(1)
        lines = open(f, encoding='utf-8').read().splitlines()
        for i, l in enumerate(lines):
            m = hdr.match(l)
            if not m: continue
            cap = ''
            for j in range(i + 1, min(i + 4, len(lines))):
                if lines[j].startswith('>'): cap = lines[j].lstrip('> ').strip('"'); break
            c = m.group(1); row = R.setdefault(c, {'code': c})
            if checked >= row.get('checked', ''):
                row.update(checked=checked, posted=m.group(6), secs=float(m.group(5)),
                           views=num(m.group(2)), likes=num(m.group(3) or 0), comments=num(m.group(4) or 0),
                           pinned=bool(m.group(7)))
                if len(cap) > len(row.get('caption', '')) or not row.get('caption'): row['caption'] = cap
    # reels pulled from the Script Library's "Pull latest reels" button (exported from its db)
    for f in sorted(glob.glob(P('data/raw/db-reels-*.json'))):
        for d in json.load(open(f, encoding='utf-8')):
            v = d.get('data', d); c = d.get('id') or v.get('code')
            if not c or not v.get('posted'): continue
            row = R.setdefault(c, {'code': c}); checked = v.get('checked', '')
            if checked >= row.get('checked', ''):
                row.update(checked=checked, posted=v['posted'], secs=v.get('secs'), views=v.get('views'),
                           likes=v.get('likes'), comments=v.get('comments'), pinned=v.get('pinned', False))
                if len(v.get('first', '')) > len(row.get('caption', '')): row['caption'] = v['first']
    return R

# ---------- tagging ----------
HINDI = set('hai hain nahi kya ka ki ke ko se mein toh bhi aur jo woh ye yeh kabhi koi kuch sab ladka ladki beta maa papa yaar saal kehta karta raha rahi'.split())
THEMES = [
    ('Podcast / guest clip', r'@\w|podcast|conversation with|episode|guest'),
    ("Men's life stages", r"\b(in his|at|by) (twenties|thirties|forties|fifties|mid-twenties|late twenties|early thirties|2\d|3\d|4\d|5\d)\b|mid-twenties|\b\d\d saal\b|\d\d-year-old|in his \w+ies"),
    ('Nice men', r'nice (men|man|guy|ladka|ladke)|good man|achha ladka|achhe ladke'),
    ('Wedding & marriage pressure', r'wedding|shaadi|rishta|ab tumhari baari|married to|first year of marriage|bahu|in-laws|sasural'),
    ('Parents & family', r'\b(our|your) (fathers?|mothers?|parents)\b|\bpapa\b|\bmaa\b|parents'),
    ('Spirituality & mythology', r'krishna|gita|arjun|karma|\bgod\b|bhagwan|mahabharat|ramayan|shiva|spiritual|meditat|universe'),
    ('Psych terms & theories', r'\btheory\b|\beffect\b|\bsyndrome\b|\bprinciple\b|\bdilemma\b|breadcrumbing|ghosting'),
    ('What men want', r'\b(men|boys|man|he|him|his)\b.{0,80}\b(want|need|relationship|love|partner|girl|woman|wife|marry|lose a good man)'),
    ("Men's inner life", r'\b(men|boys|a man|son|father|dad|brother|he)\b'),
    ('Women & self-worth', r'\b(woman|women|she|her|girl)\b'),
    ('Love & relationships', r'love|relationship|partner|heartbreak|breakup|dating|soulmate|connection|space'),
    ('Introverts', r'introvert'),
    ('Career & mindset', r'career|job|corporate|boss|business|entrepreneur|money|salary|work|success|performance|trying'),
]
COLL_THEME = {"Men's inner world": "Men's inner life", "Men's life stages series": "Men's life stages", 'What men want': 'What men want',
              'Nice men': 'Nice men', 'Wedding season': 'Wedding & marriage pressure', 'Women': 'Women & self-worth',
              'Love & dating': 'Love & relationships', 'Theories': 'Psych terms & theories', 'Pressure to marry': 'Wedding & marriage pressure'}

def first_line(t):
    return (re.split(r'(?<=[.?!])\s', t.strip()) or [''])[0].lower().strip('“”" .')

def hook_of(first):
    if re.search(r'\b(theory|dilemma|effect)\b', first) or 'heard of' in first: return 'Named theory'
    if re.match(r"(boys|men|a man|he|guys|ladkon ko|ladke) (don|doesn|do not|does not|aren|are not|nahi)", first): return "Men don't want X, they want Y"
    if re.search(r"\b(in his|at) (twenties|thirties|forties|mid-twenties|\d\d)\b|mid-twenties|\b\d\d saal\b|in his \w+ies", first): return 'Age / life-stage opener'
    if first.startswith(('try this', 'do this', 'say ')): return 'Try this (challenge)'
    if re.match(r'(one ring|once|a king|a samurai|there was|ek baar)', first): return 'Story / parable'
    if first.startswith(('do you know', 'why ', 'ever ', 'have you', 'when was', 'what ', 'how ', 'is it', 'are you', 'did you', 'would ')) or first.endswith('?'): return 'Question'
    if re.match(r'(the fastest|the biggest|the most|the real|the only|there is a kind)', first): return 'Superlative claim'
    if re.match(r'(one|two|three|four|five|teen|\d)\b', first) or 'signs' in first: return 'Number / list'
    if first.startswith(('“', '"')) or re.match(r'(paise|beta|ghar)\b', first): return 'Quote opener'
    if re.search(r'\b(men|man|boys|son|he|guy|ladka|ladke)\b', first): return 'Statement about men'
    if re.search(r'\b(woman|women|she|girl|ladki)\b', first): return 'Statement about women'
    return 'Other statement'

def band(s):
    if not s: return 'unknown'
    return '<35 s' if s < 35 else '35–49 s' if s < 50 else '50–69 s' if s < 70 else '70 s+'

def tag(text, secs):
    t = ' '.join((text or '').split()).lower()
    theme = 'Other'
    for name, pat in THEMES:
        if re.search(pat, t): theme = name; break
    f = first_line(text or '')
    words = re.findall(r'[a-z]+', t[:400])
    lang = 'Hinglish' if sum(w in HINDI for w in words) >= 4 else 'English'
    return {'theme': theme, 'hook': hook_of(f), 'length': band(secs), 'language': lang, 'first': f}

# ---------- library match ----------
def lib_text(s):
    return ' '.join([s.get('hook', '')] + s.get('lines', []) + s.get('hi', []))

def words(t): return set(w for w in re.findall(r'[a-z]{3,}', (t or '').lower()) if w not in {'the', 'and', 'you', 'that', 'his', 'her', 'for', 'with', 'not', 'are', 'but', 'they', 'him', 'she', 'this', 'what', 'your', 'one', 'man', 'men', 'hai', 'nahi', 'woh', 'aur', 'jab', 'kabhi', 'just', 'when', 'was', 'has', 'have', 'who', 'all'})

def suggest(R, lib):
    out = []
    for r in R.values():
        if r['posted'] < '2026-11-28': continue
        cw = words(r.get('caption'))
        best = max(((len(cw & words(lib_text(s))) / max(1, len(cw)), s['id']) for s in lib), default=(0, ''))
        if best[0] >= 0.3: out.append((r['code'], best[1], round(best[0], 2)))
    return out

def load_posted():
    f = P('posted.csv')
    if not os.path.exists(f): return {}
    return {r['shortcode']: r for r in csv.DictReader(open(f, encoding='utf-8'))}

# ---------- scoring ----------
def age(r): return (TODAY - dt.date.fromisoformat(r['posted'])).days

def score(R):
    rows = sorted(R.values(), key=lambda r: r['posted'])
    for r in rows:
        d = dt.date.fromisoformat(r['posted'])
        pool = [x['views'] for x in rows if not x.get('pinned') and x['views'] and age(x) >= MATURE_DAYS
                and 0 < (d - dt.date.fromisoformat(x['posted'])).days <= BASE_WINDOW]
        if len(pool) < 10:
            pool = [x['views'] for x in rows if x['views'] and x['posted'] < r['posted']][-60:] or [r['views']]
        r['baseline'] = st.median(pool)
        r['x'] = round(r['views'] / r['baseline'], 2) if r['views'] else None
        a = age(r)
        r['stage'] = 'final' if a >= MATURE_DAYS else 'early' if a >= EARLY_DAYS else 'too new'
        if r.get('reach'):
            r['share_rate'] = round((r.get('shares') or 0) / r['reach'], 4)
            r['save_rate'] = round((r.get('saves') or 0) / r['reach'], 4)
            r['follows_per_10k'] = round((r.get('follows') or 0) / r['reach'] * 1e4, 1)
        r['comment_rate'] = round((r.get('comments') or 0) / r['views'] * 1e3, 2) if r.get('views') else None
    return rows

def effects(rows, key):
    g = defaultdict(list)
    for r in rows: g[r[key]].append(math.log(max(r['x'], 0.01)))
    out = []
    for k, L in g.items():
        eff = math.exp(sum(L) / (len(L) + SHRINK))      # shrunk geometric mean of x
        hits = sum(v >= math.log(3) for v in L)
        out.append({'value': k, 'n': len(L), 'effect': round(eff, 2), 'median_x': round(math.exp(st.median(L)), 2), 'hits_3x': hits})
    return sorted(out, key=lambda e: -e['effect'])

def verdict(e):
    if e['effect'] >= 1.6 and e['n'] >= 3: return 'Scale'
    if e['effect'] >= 1.3: return 'Promising'
    if e['effect'] <= 0.7 and e['n'] >= 4: return 'Cut'
    if e['effect'] <= 0.8: return 'Weak'
    return 'Keep testing'

# ---------- main ----------
def main():
    lib = json.load(open(P('library.json'), encoding='utf-8'))
    libmap = {s['id']: s for s in lib}
    posted = load_posted()
    R = ingest()
    for r in R.values():
        r.update(tag(r.get('caption', ''), r.get('secs')))
        p = posted.get(r['code'])
        if p and p.get('script_id') in libmap:
            s = libmap[p['script_id']]
            r['script_id'] = s['id']; r['script_title'] = s['title']
            if p.get('version'): r['language'] = 'Hinglish' if p['version'].lower().startswith('h') else 'English'
            if p.get('theme'): r['theme'] = p['theme']
            if p.get('hook'): r['hook'] = p['hook']
    rows = score(R)
    cutoff = (TODAY - dt.timedelta(days=RECENT_DAYS)).isoformat()
    learn = [r for r in rows if r['posted'] >= cutoff and r['stage'] == 'final' and not r.get('pinned') and r['x'] is not None]
    allf = [r for r in rows if r['stage'] == 'final' and not r.get('pinned') and r['x'] is not None]
    fresh = [r for r in rows if r['stage'] != 'final' and not r.get('pinned')]
    E = {k: effects(learn, k) for k in ('theme', 'hook', 'length', 'language')}
    for k in E:
        for e in E[k]: e['verdict'] = verdict(e)
    Eall = {k: {e['value']: e for e in effects(allf, k)} for k in ('theme', 'hook', 'length')}

    # rank unfilmed library scripts with the learned effects
    done_ids = {r.get('script_id') for r in rows if r.get('script_id')}
    status = {}
    if os.path.exists(P('data/status.json')): status = json.load(open(P('data/status.json')))
    # ranking also counts reels at least 2 days old, so this week's breakouts steer what to film next
    rankset = [r for r in rows if r['posted'] >= cutoff and r['stage'] != 'too new' and not r.get('pinned') and r['x'] is not None]
    lookup = {k: {e['value']: e['effect'] for e in effects(rankset, k)} for k in E}
    lookup_all = {k: {v: e['effect'] for v, e in Eall[k].items()} for k in Eall}
    def predict(t):
        parts = []
        for k in ('theme', 'hook', 'length'):
            v = t[k]; parts.append(lookup[k].get(v) or lookup_all[k].get(v) or 1.0)
        return round(math.exp(sum(math.log(p) for p in parts) / len(parts)), 2), parts
    ranked = []
    for s in lib:
        if s['id'] in done_ids or status.get(s['id']) == 'done': continue
        t = tag(lib_text(s), s.get('secs'))
        if s['collection'] in COLL_THEME: t['theme'] = COLL_THEME[s['collection']]
        if re.search(r'\b(women|eldest daughter|bahu)\b', s['title'].lower()): t['theme'] = 'Women & self-worth'
        t['hook'] = hook_of(first_line((s.get('lines') or [''])[0] or s.get('hook', '')))
        pr, parts = predict(t)
        ranked.append({'id': s['id'], 'title': s['title'], 'collection': s['collection'], 'status': status.get(s['id'], ''),
                       'predicted_x': pr, 'theme': t['theme'], 'hook': t['hook'], 'length': t['length'], 'secs': s.get('secs')})
    ranked.sort(key=lambda r: (-(r['status'] == 'shortlisted'), -r['predicted_x']))

    winners = sorted([r for r in rows if r['x'] and r['x'] >= 5 and r['posted'] >= cutoff and not r.get('pinned')], key=lambda r: -r['x'])
    losers = sorted([r for r in learn if r['x'] <= 0.6], key=lambda r: r['x'])

    out = {'generated': TODAY.isoformat(), 'reels': len(rows), 'learn_n': len(learn),
           'baseline_now': rows[-1]['baseline'] if rows else None, 'effects': E,
           'winners': [slim(r) for r in winners[:10]], 'losers': [slim(r) for r in losers[:10]],
           'fresh': [slim(r) for r in sorted(fresh, key=lambda r: r['posted'], reverse=True)],
           'ranked': ranked[:40], 'suggest_matches': suggest(R, lib)}
    json.dump(rows, open(P('data/reels.json'), 'w'), ensure_ascii=False, indent=0)
    json.dump(out, open(P('dashboard.json'), 'w'), ensure_ascii=False, indent=1)
    write_learnings(out); write_brief(out)
    lab = {'theme': 'topic', 'hook': 'opener', 'length': 'length'}
    pick = lambda vs: [f"{e['value']} ({lab[k]})" for k in lab for e in E[k] if e['verdict'] in vs and not e['value'].startswith('Other')]
    summary = {'generated': TODAY.isoformat(), 'baseline': out['baseline_now'],
               'scale': pick(('Scale',))[:6], 'promising': pick(('Promising',))[:5], 'cut': pick(('Cut', 'Weak'))[:5],
               'breakouts': [f"{clip(r['first'], 60)} ({fmt(r['views'])}, {r['x']:.0f}x)" for r in winners if r['posted'] >= (TODAY - dt.timedelta(days=21)).isoformat()][:4],
               'next': [r['title'] for r in ranked if r['status'] == 'shortlisted'][:5],
               'matches': {k: v['script_id'] for k, v in posted.items() if v.get('script_id') in libmap}}
    json.dump(summary, open(P('data/summary.json'), 'w'), ensure_ascii=False, indent=1)
    print(f"{len(rows)} reels · {len(learn)} judged in the last {RECENT_DAYS} days · baseline now {out['baseline_now']:.0f} views")
    print('possible script matches (add to posted.csv):'); [print(' ', *m) for m in out['suggest_matches']]

def slim(r):
    k = ('code', 'posted', 'views', 'x', 'stage', 'theme', 'hook', 'length', 'language', 'first', 'script_id', 'share_rate', 'save_rate', 'follows_per_10k', 'secs')
    return {i: r.get(i) for i in k if r.get(i) is not None}

def clip(s, n):
    s = s[:1].upper() + s[1:]
    return s if len(s) <= n else s[:n].rsplit(' ', 1)[0] + '…'

def fmt(v): return f"{v/1e6:.1f}M" if v >= 1e6 else f"{v/1e3:.0f}K" if v >= 1e3 else f"{v:.0f}"

def write_learnings(o):
    L = [f"# What is working on @divsjain", "",
         f"Updated {o['generated']}. Based on {o['learn_n']} reels posted in the last {RECENT_DAYS} days that are at least {MATURE_DAYS} days old. "
         f"Each reel is scored against the typical reel of the 90 days before it (\"x\" = times typical). Typical right now: {fmt(o['baseline_now'])} views.", "",
         "Effect = how a group of reels does against typical, pulled toward 1.0x when the group is small, so one lucky reel can't make a group look great.", ""]
    names = {'theme': 'Topics', 'hook': 'Opening lines', 'length': 'Length', 'language': 'Caption language'}
    for k in ('theme', 'hook', 'length', 'language'):
        L += [f"## {names[k]}", "", "| | Reels | Effect | Median | 3x+ | Verdict |", "|---|---|---|---|---|---|"]
        for e in o['effects'][k]:
            L.append(f"| {e['value']} | {e['n']} | {e['effect']}x | {e['median_x']}x | {e['hits_3x']} | **{e['verdict']}** |")
        L.append("")
    L += ["## Breakouts (5x typical or more)", ""]
    for r in o['winners']: L.append(f"- **{r['x']}x** ({fmt(r['views'])}, {r['posted']}, {r['stage']}) {r['theme']} · {r['hook']} · {r['length']}: \"{r['first'][:110]}\"")
    L += ["", "## Misses (0.6x typical or less)", ""]
    for r in o['losers']: L.append(f"- **{r['x']}x** ({fmt(r['views'])}, {r['posted']}) {r['theme']} · {r['hook']} · {r['length']}: \"{r['first'][:110]}\"")
    L += ["", "## Still too new to judge", ""]
    for r in o['fresh']: L.append(f"- {r['posted']} · {fmt(r['views'])} so far ({r['x']}x, {r['stage']}) · {r['theme']}: \"{r['first'][:90]}\"")
    open(P('learnings.md'), 'w').write('\n'.join(L) + '\n')

def write_brief(o):
    E = o['effects']
    scale = lambda k: [e['value'] for e in E[k] if e['verdict'] == 'Scale']
    prom = lambda k: [e['value'] for e in E[k] if e['verdict'] == 'Promising']
    cut = lambda k: [e['value'] for e in E[k] if e['verdict'] in ('Cut', 'Weak')]
    L = [f"# Next batch brief", "", f"Generated {o['generated']} from learnings.md.", "",
         "## The mix for the next 7 reels", "",
         f"- **4 reels on what is scaling.** Topics: {', '.join(scale('theme')) or 'none yet'}. Openers: {', '.join(scale('hook')) or 'none yet'}.",
         f"- **2 follow-ups to the latest breakouts** (same topic and opener, the next angle; see below).",
         f"- **1 test** of something promising but unproven: {', '.join(prom('theme') + prom('hook')) or 'a new topic from the topic map'}.",
         f"- **Length:** {', '.join(scale('length') + prom('length')) or '35–49 s'}. Avoid {', '.join(cut('length')) or 'nothing flagged'}.",
         f"- **Pause:** {', '.join(cut('theme')) or 'nothing flagged'}" + (f"; openers {', '.join(cut('hook'))}" if cut('hook') else '') + ".", "",
         "## Follow-ups to breakouts", ""]
    for r in o['winners'][:5]:
        L.append(f"- **{r['x']}x** \"{r['first'][:90]}\" ({r['theme']}, {r['hook']}). Make the next one: same opener shape, a new angle or the next part of a series.")
    L += ["", "## Library scripts to film next (ranked)", "", "Shortlisted first, then by predicted x from the effects above.", "",
          "| Script | Collection | Status | Predicted | Topic · opener · length |", "|---|---|---|---|---|"]
    for r in o['ranked'][:20]:
        L.append(f"| {r['title']} | {r['collection']} | {r['status'] or '-'} | {r['predicted_x']}x | {r['theme']} · {r['hook']} · {r['length']} |")
    open(P('next-batch.md'), 'w').write('\n'.join(L) + '\n')

if __name__ == '__main__':
    main()
