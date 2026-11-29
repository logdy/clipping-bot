# Clipping Bot

Turn any long video into ready-to-post vertical clips (9:16) with burned-in subtitles,
a description and hashtags, without downloading the whole video.

Works with **any link** (YouTube, TikTok, Instagram, Twitch, Kick, X, Facebook and every
other site supported by yt-dlp), **any local video file** (mp4, mkv, mov, avi, webm, ts...)
or just **a YouTube search**, in **any language** (detected automatically).

```
python -m clipbot clip "https://www.youtube.com/watch?v=..."
python -m clipbot clip "D:\Videos\stream.mkv" --clipuri 5 --durata 15-45
python -m clipbot clip "ishowspeed gta 6" --tema gaming
```

> Also built for paid "clipping" campaigns (e.g. Farmos.ro), where creators are paid per
> view for short clips cut from a source video. The bot does the editing; a human reviews
> and posts. Romanian docs: [README.ro.md](README.ro.md).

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
| `clipbot/scout` | Parses a saved campaign page: pay rate, budget, duration limits, required hashtags, rules, source materials. Optional: `clipbot/liber.py` builds the same "mission" from any link, file or search. |
| `clipbot/fetcher` | **Fast scan** without the video: captions (any site that has them), YouTube's "Most replayed" heatmap and, when useful, a per-second loudness curve from a tiny audio-only track. Then downloads only ~80 s around each chosen moment (yt-dlp). |
| `clipbot/editor` | Local transcription (faster-whisper, language auto-detected) aligned to the site's captions, sentence-level moment selection, pause trimming, smart 9:16 framing (face crop, blurred full frame, or **streamer layout**: facecam on top, gameplay below), word-highlight subtitles with profanity masking, FFmpeg render with loudness normalisation. |
| `clipbot/copywriter` | Description from the clip's first real sentence + required hashtags + game/channel/topic hashtags in the video's language; checks links, missing required hashtag and sensitive words. |

### Moment selection
- Weights the zones viewers replay most (YouTube heatmap) and the loudest moments
  (shouting, laughing, reactions), then picks whole sentences that fit the duration limits.
- Long local files are scanned by loudness first, so only the promising parts get
  transcribed (a 65-minute file gives a clip in ~2 minutes on a CPU).
- Topic profiles (`business`, `gaming`, `sport`, `general`, auto-detected from title and
  category) change the keywords, the target length (30 s for gaming) and how questions and
  exclamations are scored. Keyword lists exist for Romanian and English; other languages
  rely on the heatmap, loudness and speech rhythm.
- Uses a host's opening question as a hook, avoids ending on a question, avoids repeated host
  interjections (speaker changes detected from captions).
- Skips filler and excludes politics, religion, gambling and ads. Campaign missions also
  exclude vulgar language; in free mode swear words are masked (`s***`) instead.
- Wide shots or scenes without a face are shown whole over a blurred background instead of a
  bad crop. For gaming, a small static face in a corner is recognised as a facecam.

## Quick start (Windows, Python 3.10)

```
1_INSTALEAZA.bat      # one-time: venv, packages, FFmpeg, Node.js, tests
2_FA_CLIPURI.bat      # daily: paste any link / search, or drag a video file onto it
```

Or from the command line:

```
.venv\Scripts\python -m clipbot clip SOURCE [--clipuri N] [--durata 15-45] [--limba auto]
                         [--tema auto|general|business|gaming|sport]
                         [--incadrare auto|fata|stream|intreg] [--hashtag "#tag"]
.venv\Scripts\python -m clipbot cauta "search text"     # list YouTube results
.venv\Scripts\python -m clipbot import                  # missions from data\inbox
.venv\Scripts\python -m clipbot lista
.venv\Scripts\python -m clipbot fetch MISSION LINK
.venv\Scripts\python -m clipbot make MISSION --clipuri 3
.venv\Scripts\python -m clipbot refa MISSION N          # re-render clip N after fixing subtitles
.venv\Scripts\python -m unittest discover -s tests -t .
```

Output per source (`data/missions/<id>/output/`):
`clip_01.mp4`, `clip_01.txt` (description + hashtags), `clip_01.srt`, `DE_POSTAT.txt` (checklist).

## Tech stack
Python 3.10, yt-dlp, faster-whisper (large-v3-turbo, int8, CPU), OpenCV (YuNet face
detection), FFmpeg (ASS subtitles, libx264, loudnorm -14 LUFS), difflib alignment.
Settings live in `config/editor.toml`.

## Limits (by design)
- Does not bypass site protections, logins or DRM (Netflix, paid courses...); campaigns are
  imported from a page you save yourself.
- Downloads only what you give it. Post only material you are allowed to use (campaign,
  license or the creator's permission).
- Transcription can make occasional mistakes: review subtitles before posting.
- Posting is manual; the bot does not upload to TikTok/Instagram.
- In collab streams the static corner facecam may belong to the guest; use
  `--incadrare fata` (face crop) or `--incadrare intreg` (full frame) if you prefer.

## Licenses
Montserrat font: SIL OFL (`assets/fonts/OFL.txt`). YuNet face detector: MIT
(`assets/models/LICENSE_yunet.txt`).
