# Podcast → Instagram Reels pipeline

Turns a YouTube podcast episode into 9:16 Instagram Reels with burned-in captions,
entirely on your own machine. Four steps, with a review checkpoint at step 3 so
nothing gets rendered until you have approved the clip plan.

| Step | Script | What it does |
|------|--------|--------------|
| 1 | `step1_check_env.py` | Checks yt-dlp, ffmpeg (with libass), ffprobe and faster-whisper |
| 2 | `step2_fetch.py` | Downloads the episode with yt-dlp and transcribes it with word-level timestamps |
| 3 | `step3_select_clips.py` | Proposes Reel-sized clips and **stops for your review** |
| 4 | `step4_render_reels.py` | Cuts each approved clip to 1080×1920 and burns the captions in |

## Install

```bash
pip install -r ../requirements.txt     # or: pip install yt-dlp faster-whisper
brew install ffmpeg                    # macOS
sudo apt install ffmpeg                # Debian/Ubuntu
python step1_check_env.py
```

ffmpeg must be built with libass — step 1 checks for it. The Homebrew and Debian
builds both have it.

## Run

```bash
cd reels

# Steps 1-3. Stops at the review checkpoint.
python run_reels.py "https://www.youtube.com/watch?v=VIDEO_ID"

# Read reels-output/clips/VIDEO_ID_clips.md, edit the .json if you want
# different in/out times, titles, or to drop a clip ("approved": false).

# Then render.
python run_reels.py VIDEO_ID --from 4
```

Add `--yes` to skip the checkpoint and render in one pass.

### Useful flags

```bash
python run_reels.py URL --count 8 --model medium    # more clips, better transcript
python step3_select_clips.py SLUG --min 30 --max 50 # tighter length window
python step4_render_reels.py SLUG --layout blur     # whole frame over a blurred fill
python step4_render_reels.py SLUG --only 2 5        # re-render just those clips
python step4_render_reels.py SLUG --force           # overwrite existing renders
```

## How clips get picked

Step 3 builds every window of consecutive transcript segments that falls inside the
length window and ends on a sentence boundary, then scores each one: hook phrases
("the biggest mistake…", "here's why…"), questions, concrete numbers, a speaking pace
between 2 and 3.6 words per second, a bonus for 25–45 seconds, a penalty for filler.
The highest-scoring non-overlapping windows win.

If `ANTHROPIC_API_KEY` is set, the top 40 candidates go to Claude, which picks the
final set and writes a title and a one-line reason for each. Without the key the
heuristic picks stand. `--no-claude` forces the heuristic.

## Layouts

- `crop` (default) — scales to fill and centre-crops. Keeps the speaker large; works
  when the speaker sits near the middle of the frame.
- `blur` — fits the whole 16:9 frame over a blurred, darkened copy of itself. Use it
  for two-shots or anything where the centre crop cuts someone off.

## Output

```
reels-output/
├── source/        VIDEO_ID.mp4, VIDEO_ID.wav, VIDEO_ID.info.json
├── transcripts/   VIDEO_ID.json (segments + word timings), VIDEO_ID.txt
├── clips/         VIDEO_ID_clips.json (the plan), VIDEO_ID_clips.md (to read)
├── subtitles/     VIDEO_ID_reelNN.ass
└── reels/         VIDEO_ID_reelNN.mp4   ← upload these
```

Every step is resumable and skips work that is already done; pass `--force` to redo it.
Set `REELS_BASE_DIR` to put the output somewhere other than the repo.

## Settings

Everything in `reels_config.py` reads from the environment, so you can put overrides
in `.env`: `WHISPER_MODEL`, `MIN_CLIP_SECONDS`, `MAX_CLIP_SECONDS`, `TARGET_CLIP_COUNT`,
`CAPTION_FONT`, `CAPTION_FONT_SIZE`, `CAPTION_MARGIN_V`, `CAPTION_WORDS_PER_LINE`,
`REELS_CRF`, `REELS_PRESET`.

Captions default to Inter at 76 px, white with a heavy black outline, two lines of four
words, 320 px up from the bottom so Instagram's UI does not cover them. The font falls
back to Liberation Sans or DejaVu Sans if Inter is not installed.

## Notes

- Transcription is the slow part: roughly real-time on CPU with the `small` model.
  `tiny` or `base` is much faster for a first pass; `medium`/`large-v3` is worth it on a GPU.
- Models download from Hugging Face the first time you run a given size, then cache.
- Reels accept up to 90 seconds, but 20–60 is the sweet spot, which is what the defaults target.
