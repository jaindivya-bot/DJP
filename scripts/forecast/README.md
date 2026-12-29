# Monthly topic forecast (@divsjain)

Fills the "Next month" tab of the DJP Reel Variable Matrix sheet.

## Each month
1. Export reels from Meta Business Suite (Insights → Content → Export, CSV), covering at least the last 12 months.
2. Rebuild `import.csv` (one row per reel) and `retag.csv` (theme and hook per reel) from the export. `retag.py` holds the tagging rules and the hand corrections.
3. Set `EXPORT_END` in `forecast.py` to the export's last date and run it. It scores each theme:
   - **Base**: all history, recent reels weighted most (half-life 60 days), shrunk toward the account's typical reel when a theme has few reels.
   - **Last 30 days**: reels from the 30 days ending 7 days before the export, so every reel has had a week to collect views.
   - **Momentum**: last 30 days ÷ base, shown only when a theme has 3+ recent reels.
4. Plan the month: about 70% on "Make more" themes (weighted by base, capped at 3x), 15% on "Keep" themes, 15% on new topics to test.
5. Before overwriting the tab, run `backtest.py` to score last month's forecast against what happened.

The data files are not committed; they contain the account's full captions and numbers.
