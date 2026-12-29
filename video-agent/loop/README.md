# @divsjain reel performance loop

Turns what each posted reel did into the next batch of reels. Only for @divsjain.

## Weekly steps
1. **Pull.** Open the DJP Topic Map (claude.ai artifact) and press **Pull latest reels**. It reads the
   last ~24 reels through the viewer's vidIQ connector (about 10 credits) and saves them to the page's db
   (`reels/<code>`, `perf/meta`). The button shows "Weekly pull due" after 7 days.
2. **Export.** Ask Claude to export the Topic Map db `reels` collection to `data/raw/db-reels-YYYY-MM-DD.json`.
   A fresh Meta Business Suite export (`data/raw/meta-export-*.csv`) adds shares, saves and follows when available.
3. **Log what was posted.** Add a row to `posted.csv` (shortcode → library script id) for each new reel.
4. **Run.** `python3 loop.py` writes `learnings.md`, `next-batch.md`, `dashboard.json`, `data/reels.json`
   and `data/summary.json`.
5. **Publish learnings.** Write `data/summary.json` to the Topic Map db as `perf/summary`, add the new reels
   to the Reel Variable Matrix ("Reel Matrix" sheet) and to the Topic Map topics.
6. **Write the next batch** from `next-batch.md`: make more of the Scale rows, test the Promising ones, pause Cut.

## How reels are judged
- x = views ÷ median views of mature reels (7+ days old) posted in the 90 days before.
- Stage: final at 7+ days, early read at 2+ days, too new before that.
- A theme/opener/length effect is a shrunk geometric mean of x (`exp(Σ log x / (n+3))`).
  Scale ≥1.6 with 3+ reels · Promising ≥1.3 · Weak ≤0.8 · Cut ≤0.7 with 4+ reels.

Public data has plays, likes and comments only. Connecting @divsjain to vidIQ would add watch time, shares and saves.
