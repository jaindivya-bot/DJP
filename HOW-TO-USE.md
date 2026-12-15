# Making reels — the whole thing in one page

No code. Three steps. You can do this in about ten minutes of your own
time; the computer spends longer, but it does that part on its own.

## Starting it

Double-click **Reels** on your Desktop.

A black window opens and your browser opens with it. Leave the black
window alone — it is the engine. When you are finished for the day,
close it.

## 1. Make the reels

Paste the YouTube link of your episode in the top box and press
**Make reels**. If you leave the box empty it uses your newest episode.

Then go and do something else for twenty minutes or so. It is:

- downloading the episode
- reading the transcript and deciding which bits stand alone
- cutting those bits into tall videos with subtitles burned on
- writing a *different* caption for each of your pages
- spreading them across the next week so two pages never post the
  same clip on the same day

Nothing is posted. Nothing can be posted at this stage.

## 2. Look at what it made

Click your episode under **Your episodes**.

You get every reel with a play button, and under each one the caption
it wrote for each page. Watch a few. Read the captions.

Anything you don't like, fix it:

- **The caption is wrong** — type over it and press Save. It's yours now.
- **The clip is bad** — tick its box and press Skip. It won't go out.
- **The clip is good** — tick its box and press Approve.

This is the only part that needs your judgement. Everything before and
after is the computer's job.

## 3. Send them out

Two kinds of page, and they work differently.

**Pages you run.** Press **Post what's due now** on the home screen and
they go to Instagram on schedule. Press **Show me what would go out**
first if you want to see the list without anything happening.

**Pages other people run.** You get a folder for each one, inside
`reels-out/handoff`. In it: the videos, numbered in the order they
should go out, and a text file with each caption ready to copy. Send
the folder to whoever runs the page. They post it themselves.

## The words on screen, in plain English

| It says | It means |
|---|---|
| waiting for you | made, but you haven't approved it |
| approved | you said yes; it goes out at its time |
| posted | it's on Instagram |
| in a folder to send | it's for a page someone else runs |
| skipped | you said no |
| failed | something went wrong — click it to see what |

## Things that will come up

**"It says deno or yt-dlp is missing."** YouTube changes how it works
every few months and the downloader has to keep up. In Terminal:
`cd ~/DJP && .venv/bin/pip install -U yt-dlp`

**The clips are chosen badly.** The good version needs an Anthropic API
key in the `.env` file. Without one it falls back to picking by keyword,
which is noticeably worse on a conversational episode. With one, it
reads the transcript and picks moments that make sense on their own.

**Hindi subtitles look wrong.** You need a Devanagari font:
`brew install --cask font-noto-sans-devanagari`

**Nothing posts to a page you own.** Instagram needs the page connected
properly first — see `reels/TOKENS.md`. Your Instagram password is not
involved and cannot be used for this.

## Where things are

Everything lives in the `DJP` folder in your home directory.

- `reels-out/clips` — the finished videos
- `reels-out/handoff` — the folders to send other people
- `reels-out/review` — a spreadsheet of what goes out when
- `.env` — your private keys. Never share this file.
