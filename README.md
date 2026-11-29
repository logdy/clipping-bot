# Clipping Bot

Turn a long YouTube podcast into ready-to-post vertical clips (9:16) with burned-in
subtitles, a description and hashtags, without downloading the whole video.

> Built for paid "clipping" campaigns (e.g. Farmos.ro), where creators are paid per view
> for short clips cut from a source video. The bot does the editing; a human reviews and
> posts. Romanian-language subtitles by default. Romanian docs: [README.ro.md](README.ro.md).

## The problem

Making one good clip from a 1-hour podcast means scrubbing through the video, finding a
strong moment, cropping it to vertical, adding subtitles, and writing a caption that follows
the campaign rules (required hashtag, duration, forbidden topics). That takes an hour per
clip. This bot does it in 1-2 minutes.

## How it works

```
Scout  ->  Fetcher  ->  Editor  ->  Copywriter
```

| Module | What it does |
|---|---|
| `clipbot/scout` | Parses a saved campaign page: pay rate, budget, duration limits, required hashtags, rules, source materials. |
| `clipbot/fetcher` | **Fast scan**: reads YouTube auto-captions and the "Most replayed" heatmap in seconds, then downloads only ~80 s around each chosen moment (yt-dlp), not the full video. |
| `clipbot/editor` | Local transcription (faster-whisper) aligned to YouTube captions, sentence-level moment selection, pause trimming, face-tracking 9:16 crop (OpenCV YuNet), word-highlight subtitles, FFmpeg render with loudness normalisation. |
| `clipbot/copywriter` | Description from the clip's first real sentence + campaign hashtag + topic hashtags; checks links, missing required hashtag and sensitive words. |

### Moment selection
- Weights the zones viewers replay most (YouTube heatmap), then picks whole sentences that
  fit the campaign's duration limits.
- Uses a host's opening question as a hook, avoids ending on a question, avoids repeated host
  interjections (speaker changes detected from captions).
- Favors campaign topics, skips filler, and excludes politics, religion, gambling, ads and
  vulgar language.
- Wide shots or scenes without a face are shown whole over a blurred background instead of a
  bad crop.

## Quick start (Windows, Python 3.10)

```
1_INSTALEAZA.bat      # one-time: venv, packages, FFmpeg, Node.js, tests
2_FA_CLIPURI.bat      # daily: choose mission, paste a video link, get clips
```

Or from the command line:

```
.venv\Scripts\python -m clipbot import                  # missions from data\inbox
.venv\Scripts\python -m clipbot lista
.venv\Scripts\python -m clipbot fetch MISSION LINK
.venv\Scripts\python -m clipbot make MISSION --clipuri 3
.venv\Scripts\python -m clipbot refa MISSION N          # re-render clip N after fixing subtitles
.venv\Scripts\python -m unittest discover -s tests -t .
```

Output per mission (`data/missions/<id>/output/`):
`clip_01.mp4`, `clip_01.txt` (description + hashtags), `clip_01.srt`, `DE_POSTAT.txt` (checklist).

## Tech stack
Python 3.10, yt-dlp, faster-whisper (large-v3-turbo, int8, CPU), OpenCV (YuNet face
detection), FFmpeg (ASS subtitles, libx264, loudnorm -14 LUFS), difflib alignment.
Settings live in `config/editor.toml`.

## Limits (by design)
- Does not bypass site protections; campaigns are imported from a page you save yourself.
- Downloads only what you give it. Use only material the campaign allows.
- Transcription can make occasional mistakes: review subtitles before posting.
- Posting is manual; the bot does not upload to TikTok/Instagram.

## Licenses
Montserrat font: SIL OFL (`assets/fonts/OFL.txt`). YuNet face detector: MIT
(`assets/models/LICENSE_yunet.txt`).
