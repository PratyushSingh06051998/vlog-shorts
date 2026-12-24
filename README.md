# 🎬 Vlog Shorts

**One long vlog goes in. Three to five vertical Shorts come out, each with a hook, a story, captions, a thumbnail, a title, a description and hashtags.**

Your best eight seconds are at minute seven, and nobody on Shorts will ever get there.

Finding that moment, cropping it so your face stays in the picture, captioning it word by word, thinking of a title: that is an evening for
one Short. Vlog Shorts is a skill for [Claude Code](https://claude.com/claude-code) that does it with you. Claude reads your vlog like an
editor and chooses the **stories**. Your own Mac does the cutting. You say yes or no.

```
You:     /vlog-shorts

Claude:  I found 4 Shorts in mussoorie.mp4
         1. Mussoorie Mall Road in 30 seconds     3 clips   31 s
         2. The momos that broke him              4 clips   27 s
         3. We took the wrong road                5 clips   42 s
         4. Sunrise nobody woke up for            3 clips   22 s
         Which ones should I make? Anything to change?

You:     1 and 2, and start 2 with his reaction
```
<sub>An illustration of how it goes, not a real result.</sub>

## How a vlog becomes a Short

```mermaid
flowchart LR
    A["Your vlog"] --> B["Every word written down<br/>on your Mac"]
    A --> C["Snapshots of what<br/>is on screen"]
    D["Shorts you like"] --> E["Your style, learned"]
    B --> F["Claude finds the hook<br/>and builds the story"]
    C --> F
    E --> F
    F --> G{"You choose"}
    G --> H["Cut, follow the face,<br/>add captions"]
    H --> I["Checked clip by clip,<br/>mistakes fixed"]
    I --> J["Short + thumbnail +<br/>title, description, hashtags"]
```

**1. It listens twice and looks.** Once for the words, once for the meaning. Every word gets a time. Snapshots catch what nobody talks about: the view, the plate, the street.

**2. It finds the hook.** The first two seconds are the strongest picture or line in the story. Never "hello guys, welcome back".

**3. It builds a story line.** Not just the loudest 30 seconds. Each Short is one small complete story:

> **hook** → **what is going on** → **the good part** → **a reaction, an answer or the best view**

The clips can come from **anywhere in the vlog**. If you explain the dish at 02:10 and eat it at 08:45, the two belong together. Your voice
from one place can run over pictures from another. Only your own words, and never so that they mean something else.

**4. You approve.** You see title, story, clips, length and hashtags before anything is made.

**5. Your Mac makes it.** 1080×1920, showing what is being talked about, captions in time with the words, sound levelled.

**6. It checks its own work.** Every finished Short is measured, listened to again and looked at clip by clip: cut sentences, missing
captions, songs under the picture, dark shots, transitions. Mistakes are fixed before you see it.

**7. It gets it ready to post.** Claude looks at what does well on YouTube for your place or topic, then writes the title, description and
hashtags, and makes a thumbnail from your own footage.

## Everything it can do

| | |
|---|---|
| **Moments** | places, food from order to reaction, small adventures, surprises, useful tips, funny bits |
| **Story** | joins clips from different parts, sentences are allowed to finish, 25 to 60 seconds in total |
| **Voice over** | puts your own speech over other pictures from the vlog |
| **Face tracking** | works out who is **speaking** and keeps them in the crop. With two people it switches between them |
| **Views** | slow pans, or the whole wide picture on a blurred background |
| **Captions** | a few words at a time, the spoken word lights up, key words are bigger, kept off faces |
| **Hinglish** | Hindi speech becomes *"Yahan ka khana amazing hai"*, not a translation. English works too |
| **Context text** | short on-screen lines that set the scene, name the place or add a joke |
| **Clean cuts** | cuts move to a real pause, and a check warns about any that fall inside speech |
| **Transitions** | whip slides, cut-out reveals, split screens and fast openings, where the place changes or nobody is talking |
| **Thumbnail** | 1080×1920 collage for every Short: cut-out people and food, big title, saved next to the video |
| **Titles** | researched on YouTube each time, with a description and 4 to 5 hashtags, ready to copy from `titles.txt` |
| **Final check** | every Short is verified and repaired before it is handed over |
| **iPhone HDR** | converted so colours don't look washed out |

It does not upload to YouTube, it does not add music or sound effects (add those in the YouTube app), and it does not invent footage or voices.

## Show it what you like

This is what makes it *yours*. Put a few Shorts whose style you love into the `example/` folder. Claude looks at them once and notes how they
open, how fast they cut, how captions look and how titles sound. It copies the **approach**, never the content.

| Change | Where | For example |
|---|---|---|
| Overall style | `example/` | 3 to 5 Shorts, and a `notes.txt` with what you like about them |
| Rules to remember | just say it, or `rules.md` | "never start with me walking" |
| Caption look | `style.json` | see below |
| One Short | just say it | "shorter", "start with the view", "follow the person on the left" |

```json
{ "language": "en", "caption_size": 88, "caption_y": 0.70, "accent": "#FFD93D", "uppercase": false, "max_words": 3 }
```
`language` is what you speak in the vlog: `"hi"` (the default), `"en"`, another code, or `"auto"`. Set it before the first run. Captions are
written in Latin letters.

## What you need

| | |
|---|---|
| **A Mac** | macOS 14 or newer. Setup uses Homebrew. Windows and Linux are not supported by the setup script. |
| **Claude Code** | with a Claude plan that includes it. Pro is enough to start. |
| **[Homebrew](https://brew.sh)** | setup uses it to install ffmpeg, and Python if yours is missing |
| **About 5 GB free** | 1.6 GB speech model, about 1 GB of Python packages, and room for your videos |
| **Your vlog as a file** | mp4, mov, m4v, mkv or webm. 1080p works, **4K looks better** because the crop uses only part of the picture |

An editing app and an API key are **not** needed. Thumbnails use the cut-out tool built into macOS.

## Install

```bash
git clone https://github.com/PratyushSingh06051998/vlog-shorts ~/.claude/skills/vlog-shorts
bash ~/.claude/skills/vlog-shorts/setup.sh
```
Setup runs once and is mostly downloads. Wait for **READY**.

## Make your first Shorts

```bash
mkdir -p ~/Movies/VlogShorts && cd ~/Movies/VlogShorts
claude
```
1. Type `/vlog-shorts`. It makes the folders `input`, `example` and `output`.
2. Put your vlog in `input/`, and Shorts you like in `example/` if you have some.
3. Say *"make shorts from my vlog"*. The first pass writes down every word, which takes a while on a long video.
4. Choose from the list and ask for changes.
5. Find them in `output/<your vlog>/`, each with its thumbnail, next to `titles.txt`.
6. Watch each one once with sound. Post.

Coming back later? *"Make Short 3 shorter"* works without reading the vlog again.

## Tokens and usage

The heavy work (transcribing, face tracking, cutting, captions, transitions, thumbnails) runs on **your Mac and costs no tokens**. Claude's
part is reading the transcript and pictures, planning, checking each Short and looking at YouTube. It counts towards your plan's normal
limits. **To save more:** start a new session for each vlog, ask for all changes in one message, and keep `example/` to a few videos.

## What runs inside

| Part | Job | Where |
|---|---|---|
| Claude | chooses moments, writes story, captions and titles, checks the result | Anthropic, on your plan |
| [faster-whisper](https://github.com/SYSTRAN/faster-whisper), large-v3-turbo | speech to words with times | your Mac |
| OpenCV YuNet, MediaPipe | finds faces and sees whose lips move | your Mac |
| ffmpeg | cutting, joining, exporting | your Mac |
| macOS Vision | cuts people and food out for thumbnails | your Mac |
| Pillow, Montserrat Bold | draws the captions | your Mac |

**Privacy:** the video file is not uploaded. Claude does receive the transcript, the small snapshot sheets, sheets of your example Shorts,
thumbnail stills and the check pictures. The YouTube research sends only search words.

```
SKILL.md      what Claude follows          scripts/    the engine
setup.sh      one-time install             assets/     font, face models
vs            starts the engine
```

You can run the engine by hand from your project folder with `~/.claude/skills/vlog-shorts/vs`: `prep`, `look`, `lint`, `render`, `check`, `titles`, `still`, `thumb`, `clean`, `status`.

## Good to know

- Music that was playing while you filmed can still get a copyright claim. The check points out songs it hears.
- Whisper mishears names. Claude fixes what it can; read the captions before you post.
- Film people with a little space around them. A face at the very edge of the picture is hard to crop well.
- Nobody can promise views. This gets you more finished Shorts, and better openings.

| Problem | Try |
|---|---|
| "not set up yet" | run `setup.sh` again. It is safe to repeat |
| It follows the wrong person | "in Short 2, follow the person on the right" |
| Strange words in the transcript | set `language` in `style.json`, then ask it to redo the transcript |

**Update it:** `git -C ~/.claude/skills/vlog-shorts pull`, then run `setup.sh` again.

**Remove it:** `rm -rf ~/.vlog-shorts ~/.claude/skills/vlog-shorts`, and the speech model in `~/.cache/huggingface`.

## License

The code is [MIT](LICENSE). Fonts and models have their own free licences, listed in [LICENSES.md](LICENSES.md). Not affiliated with Anthropic or YouTube.

**If a forgotten minute of your vlog became your best Short, leave a ⭐.**
