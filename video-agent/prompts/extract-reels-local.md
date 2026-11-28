You are working on @divsjain (Divya Jain's) Instagram reels. All of her past footage (podcast episodes, shoots, raw takes) is on the external hard disk in the folder "DJP  Content" (note: two spaces). Your job: find the moments in that footage that match what already works on her account, and cut them into ready-to-post reels.

## Read first (in the DJP repo, branch claude/eager-bardeen-jfbxvk)
- video-agent/audit.md: what works on @divsjain, from 572 reels (31 Dec 2025 to 27 Nov 2026).
- video-agent/swipe.md: the 5 proven concepts, with the reels behind them.
- video-agent/voice.md: how Divya sounds and who she talks to.
- .claude/skills/video-editing/SKILL.md: the trim, caption and jump-cut scripts to use.
- Matrix of every reel and its numbers: https://claude.ai/artifact/BUn2Zw51Y5q4YUVkiAa6Se

## What to look for, in priority order
1. What men really want in love (median 4.4x her typical reel; top reel 18.3M).
2. Why nice men stay single (median 53x; all 6 reels were hits).
3. A man's quiet pressure: life stages, the eldest son, birthdays, what men hide (median 2x).
4. Women and self-worth: signs, boundaries, "a woman who has healed" (median 2.9x).
5. Any moment where Divya or a guest explains a named theory ("the ___ theory").
Skip career, corporate, business, spirituality and general motivation; they sit below her typical reel.

## A good reel
- 35 to 49 seconds.
- The first line is a strong claim, ideally in one of her proven shapes: "Men don't want X. They want Y.", "Have you heard of the ___ theory?", "The fastest way to ___ is ___", or a numbered list ("Three signs ...").
- One idea, finished. No setup before the claim; cut straight in on it.
- Vertical 9:16, burned-in captions (standard style), silences trimmed.

## Steps
1. Ask me before installing anything (ffmpeg, Whisper). Never modify, move or delete anything in "DJP  Content"; write every output to a new folder, DJP Reels Output, next to it on the disk.
2. List the videos in "DJP  Content" (name, length, date) and show me the list. Start with 3 videos only, as a test, unless I say otherwise.
3. Transcribe those 3 with Whisper (keep the .srt and a plain-text transcript in the output folder).
4. From the transcripts, propose candidate clips as a table: source file, start and end time, length, concept (1 to 5 above), the opening line, and a one-line reason. Rank them. Stop and wait for my approval.
5. Cut only the clips I approve: trim, remove silences, crop to 9:16 keeping Divya's face centred, burn in captions. Name each file <concept>-<short-slug>.mp4.
6. For each finished reel, also write a caption (2 to 4 short lines, her voice, at most 5 hashtags including #divyajain) and a 6-word on-screen hook.
7. Write a summary file DJP Reels Output/reels-log.csv with: file, source, start, end, length, concept, hook line, caption. I will add these to the matrix as status "Edited".
8. Tell me what you made, what you skipped and why, then ask whether to continue with the next batch of videos.
