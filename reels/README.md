# Podcast → Reels → Instagram fan pages

Takes a published episode of **The Divya Jain Podcast** from YouTube, cuts it
into multiple vertical reels with burned-in captions, writes a different
caption for each fan page, schedules them so the pages don't look like bots,
and publishes them to Instagram.

```
YouTube episode
   │  s1  download + transcript
   ▼
timestamped transcript
   │  s2  Claude picks the 6-10 moments that work standalone
   ▼
moments.json
   │  s3  ffmpeg → 1080×1920, captions, hook card, watermark, loudness
   ▼
reels (.mp4)
   │  s4  Claude writes a caption per page, in that page's voice
   ▼
captions.json
   │  s5  assign clip → page → time slot (affinity, caps, stagger)
   ▼
plan + review sheet  ──►  human approves
                             │
            ┌────────────────┴────────────────┐
            ▼                                 ▼
  s6  publish via the API          s7  build a handoff pack
      (pages you hold a                  (pages someone else
       token for)                         runs — you send them
                                          the zip)
```

Every stage is cached and re-runnable. A SQLite ledger (`reels-out/ledger.sqlite`)
remembers every moment cut and every reel posted, so re-running never
double-posts and never re-cuts the same moment.

---

## The console

The pipeline has a local web UI, which is the easiest way to operate it:

```bash
python -m reels.web
```

It opens `http://127.0.0.1:8777` and gives you, in one place:

- **Build** — paste an episode URL (or leave it blank for the newest one),
  choose how many clips and which layout, press Build. The log streams live
  in the browser while it downloads, picks moments and renders.
- **Episodes** — every reel with an inline player, its hook, score and why it
  was picked.
- **Captions** — each page's caption next to the clip, editable, with a
  character counter and a Copy button. Edits are saved to disk and the queue.
- **Queue** — approve, skip or put back any post; see what's scheduled,
  posted, handed off or failed.
- **Pages** — edit the fan-page roster without touching a file.
- **Publish** — a dry run button and a publish button, with a confirmation.
- **Handoff packs** — rebuild the zips for pages other people run.

It binds to localhost only. It holds your Instagram tokens and can post, so
don't expose it to a network.

---

## Setup

On a Mac or Linux machine, one command does all of it:

```bash
bash reels/setup.sh
```

It checks for Python 3.10+, installs ffmpeg if it's missing, warns if no
Devanagari font is present, creates a `.venv` and installs the requirements,
writes `.env` and `reels/pages.json` from the examples, runs `doctor`, and
offers to open the console. It never overwrites an existing `.env` or page
roster, so it is safe to re-run.

Then fill in `ANTHROPIC_API_KEY` in `.env` and run `bash reels/setup.sh`
again to confirm.

<details>
<summary>Doing it by hand, or on Windows</summary>

```bash
python -m venv .venv && source .venv/bin/activate   # .venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env                                # copy on Windows
cp reels/pages.example.json reels/pages.json
python -m reels.run doctor
```

ffmpeg has to be installed separately:

```bash
brew install ffmpeg                  # macOS
sudo apt install ffmpeg              # Debian / Ubuntu
winget install Gyan.FFmpeg           # Windows
```

The show is mostly Hinglish, so a Devanagari font matters — macOS and most
Windows installs already have one; on Linux use
`sudo apt install fonts-noto-devanagari`.

</details>

### Set up the fan pages

```bash
python -m reels.run init-pages        # writes reels/pages.json
```

Edit `reels/pages.json` — one entry per destination:

| field | what it does |
|---|---|
| `handle` | the page's Instagram handle, without `@` |
| `ig_user_id` | the Instagram **Business/Creator account id** (not the handle) |
| `token_env` | name of the env var holding that page's long-lived access token |
| `persona` | how the page talks — this is what makes each caption different |
| `topics` | used to match clips to pages; a money clip goes to the money page |
| `hashtags`, `cta`, `credit_line` | appended to every caption for that page |
| `max_per_day` | that page's own posting cap |
| `delivery` | `api` if you hold a token for the page, `handoff` if someone else runs it |
| `placeholder` | `true` while you don't know the real handle yet — see below |
| `enabled` | set `false` to park a page without deleting its settings |

### Placeholder pages

You usually know what kind of fan pages you want before you have their
handles. Set `"placeholder": true` and the entry behaves like a real page
everywhere that is useful — it gets clips routed to it, a caption in its own
voice, a slot in the schedule and its own handoff pack — but it is refused
at publish time whatever the rest of its settings say. It cannot post, so a
made-up handle can never reach a stranger's account.

The handle on a placeholder is only a label and a folder name. Nothing is
ever sent to it.

When the real handle arrives: change `handle`, delete the `placeholder`
line, and set `delivery` to `handoff` or `api` depending on who runs it.
Nothing else changes.

Pages with `delivery: "api"` need their own token in the environment, e.g.
`IG_TOKEN_MAIN=...`. Pages with `delivery: "handoff"` need nothing — they
never touch the Instagram API.

### Pages you don't control

Most fan pages are run by other people, and there is no way to post to an
account you don't hold a token for. For those, set `delivery: "handoff"` and
the pipeline stops one step earlier: it builds a bundle per page containing
the reels, the caption to paste, the date to post on and the credit line
they've agreed to use.

```bash
python -m reels.run pack VIDEO_ID              # one folder + zip per page
python -m reels.run pack VIDEO_ID --page some.fanpage
```

`build` does this automatically for every handoff page; pass `--no-pack` to
skip it. The result looks like:

```
reels-out/handoff/<video_id>/
├── some.fanpage/
│   ├── README.md                 what to post, when, in what order
│   ├── 01_<clip>.mp4             the reel, ready to upload as-is
│   ├── 01_<clip>.txt             post card: date, caption, credit, notes
│   ├── 01_<clip>.jpg             poster frame
│   └── captions.json             captions alone, for anyone scripting it
└── some.fanpage_<video_id>.zip   send them this
```

Send the zip. Nothing in the pack needs editing before it goes up.

### Instagram access

Publishing uses the Instagram Graph API, which needs, **per page**:

1. The page is an Instagram **professional** account (Business or Creator).
2. It is linked to a Facebook Page.
3. A Meta app with `instagram_basic`, `instagram_content_publish` and
   `pages_show_list`, and a long-lived token for that page.

Instagram allows **50 API-published posts per account per rolling 24 hours**.
The pipeline checks the remaining quota before each post and stops rather
than failing half way.

> If a fan page is run by someone else, they have to grant this access
> themselves — there is no way to post to an account you don't control.

### Where clips are served from

Instagram does not accept a file upload. It fetches the reel from a public
URL, so rendered clips must be reachable on the internet first. This only
matters for pages set to `delivery: "api"` — handoff packs never need it.

Pick a backend with `REELS_UPLOAD_BACKEND`:

| backend | what to set |
|---|---|
| `supabase` | `SUPABASE_URL`, `SUPABASE_SERVICE_KEY`, `REELS_SUPABASE_BUCKET` |
| `s3` | `REELS_S3_BUCKET`, AWS credentials |
| `r2` | `REELS_S3_BUCKET`, `REELS_S3_ENDPOINT_URL`, `REELS_PUBLIC_BASE_URL` |
| `base_url` | `REELS_PUBLIC_BASE_URL` — you already serve the clips folder |
| `none` | render only, never publish (the default) |

#### Supabase

The project to use is **Reel Hook Lab** (`guygzmvtqjhbwknidubh`, region
`ap-south-1`). Put this in `.env`:

```bash
REELS_UPLOAD_BACKEND=supabase
SUPABASE_URL=https://guygzmvtqjhbwknidubh.supabase.co
SUPABASE_SERVICE_KEY=        # Project settings → API keys → service_role
REELS_SUPABASE_BUCKET=reels
```

The `service_role` key bypasses row-level security. Keep it in `.env`
(which is gitignored) and never commit it or put it in a browser.

Then:

```bash
python -m reels.run hosting
```

That creates the `reels` bucket if it doesn't exist — public, 400 MB per
file, mp4/mov/jpeg only — uploads a probe, fetches it back **with no
credentials at all** (exactly what Instagram does), and deletes the probe. If
the bucket exists but isn't public it says so and stops, rather than letting
you find out during a publish.

The bucket has to be public. Instagram fetches the video anonymously, so a
signed or private URL will not work. Only rendered clips go in it.

Instagram copies the video when it publishes, so the hosted file is dead
weight afterwards. Clear the ones already live:

```bash
python -m reels.run hosting --prune
```

At eight reels an episode that's roughly 100 MB a week, which fills a
free-tier gigabyte in about ten weeks — worth running on the same cron as
`publish`.

---

## Running it

```bash
# what's new on the channel
python -m reels.run episodes

# newest episode → reels → captions → schedule
python -m reels.run build

# or a specific episode
python -m reels.run build https://www.youtube.com/watch?v=VIDEO_ID
python -m reels.run build VIDEO_ID --clips 10 --layout crop
```

`build` leaves an approval sheet in `reels-out/review/<video_id>_plan.md`
(and a `.csv`). Watch the clips, read the captions, then:

```bash
python -m reels.run status            # the queue
python -m reels.run approve           # approve everything planned
python -m reels.run approve VIDEO_ID-03 --page hustle.fanpage
python -m reels.run skip VIDEO_ID-05  # drop one

python -m reels.run publish           # dry run — prints what would go out
python -m reels.run publish --yes     # actually post what is due now

python -m reels.run pack VIDEO_ID     # zips for the pages others run
```

`publish` only ever touches `delivery: "api"` pages. A handoff page is
refused with a message pointing at `pack`, so the two paths can't cross.

**`publish` never posts without `--yes`.** Without it, it is a dry run.
By default it only posts items whose scheduled time has passed, so you can
leave it on a cron and it will drip the queue out on schedule:

```cron
*/15 * * * * cd /path/to/DJP && /usr/bin/python3 -m reels.run publish --yes >> reels-out/logs/publish.log 2>&1
```

### Useful flags

| flag | effect |
|---|---|
| `--clips N` | how many reels to cut from the episode |
| `--per-page N` | cap how many of those each page gets |
| `--layout blur\|crop\|card` | framing: blurred fill, centre crop, or brand panel |
| `--force` | redo a cached stage |
| `--no-download` | transcript only — useful to preview moment picks cheaply |
| `--no-render` | stop after choosing moments |
| `--dry-run` | print the ffmpeg commands instead of rendering |
| `--no-pack` | skip building handoff packs |
| `--no-zip` | leave handoff packs as folders |

---

## Tuning the output

All of these are environment variables (see `.env.example`):

- `REELS_CLIPS_PER_EPISODE` (default 8), `REELS_CLIP_MIN_SECONDS` / `_MAX_SECONDS` (22-75s)
- `REELS_LAYOUT` — `blur` (default), `crop`, `card`
- `REELS_CAPTION_FONT_SIZE`, `REELS_CAPTION_MAX_CHARS`, `REELS_CAPTION_MARGIN_V`
  — captions sit above Instagram's bottom overlay; raise `MARGIN_V` to lift them further
- `REELS_SHOW_HOOK_CARD`, `REELS_HOOK_CARD_SECONDS`, `REELS_WATERMARK`
- `REELS_POST_SLOTS` (default `09:30,13:15,19:45` IST), `REELS_MAX_PER_PAGE_PER_DAY`
- `REELS_CROSS_PAGE_GAP_HOURS` — the same clip won't appear on two pages inside this window

### Hinglish and Devanagari

This show is mostly Hinglish, and YouTube returns those captions in
Devanagari script. DejaVu Sans has no Devanagari glyphs, so the pipeline
detects the script per clip and switches to `REELS_CAPTION_FONT_DEVANAGARI`
(default `Noto Sans Devanagari`) for the whole caption track. It also
tightens the line-length budget, because Devanagari sets wider per character
than Latin at the same size.

Install the font, or fontconfig will substitute whatever it likes and the
result will differ between machines:

```bash
# macOS
brew install --cask font-noto-sans-devanagari   # or download from Google Fonts

# Debian / Ubuntu
sudo apt install fonts-noto-devanagari
```

`python -m reels.run doctor` tells you whether it's present. Hooks are
written in English even for Hindi clips, because they have to be legible at
a glance.

Without `ANTHROPIC_API_KEY` the pipeline still runs, but moment selection
falls back to a keyword heuristic and captions fall back to a template. The
clips are fine; the picks and the writing are much weaker. Set the key.

---

## Layout of the output

```
reels-out/
├── ledger.sqlite                  what has been cut and posted
├── source/<video_id>/
│   ├── episode.mp4                the downloaded episode
│   ├── episode.json               metadata
│   └── transcript.json            timestamped segments
├── work/<video_id>/
│   ├── moments.json               the chosen moments
│   ├── captions.json              caption per clip per page
│   ├── plan.json                  clip → page → time
│   └── <clip_id>.ass              burned-in caption track
├── clips/<video_id>/
│   ├── <clip_id>_<slug>.mp4       the reels
│   ├── <clip_id>.jpg              poster frame
│   └── clips.json                 manifest
├── review/<video_id>_plan.md      the approval sheet
└── handoff/<video_id>/<page>/     ready-to-post packs (+ a zip each)
```

`reels-out/` is gitignored — it holds large media.
