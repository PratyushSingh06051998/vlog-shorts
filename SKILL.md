---
name: vlog-shorts
description: Turns a long vlog into vertical YouTube Shorts. Finds key moments (places, food, small adventures, stories), joins clips from different parts, follows the speaking face, adds captions (Hinglish or English), title and hashtags, and can add music and motion as a last step. Use for "make shorts from my vlog", "vlog shorts", or changes to Shorts made here.
---

# vlog-shorts

You choose the stories. Local scripts do all video work for free. Your tokens go on two things only: reading the
transcript with the snapshots, and writing the plan. Keep everything else short.

`VS` below is the file `vs` next to this SKILL.md (normally `~/.claude/skills/vlog-shorts/vs`). Run it from the user's
project folder, the one with `input/`, `example/` and `output/`.

**Saving tokens**
- Read the transcript and each picture once. Never read `lines.json`, `state.json`, the scripts or `log.txt` unless something fails.
- `prep` and `render` can take minutes. Run them in one call with the longest timeout allowed; do not poll.
- No subagents, no web search, no extra frame checks, unless the user asks.

## 1. Set up
- If `vs` says it is not set up, tell the user what `setup.sh` installs (its header lists it) and run it after their yes.
- No `input/` folder: `VS init`, then ask them to put the vlog in. Several videos and none named: ask which one.
- Read `rules.md` and `example/learned.md` if they exist. The user's rules win over this file.
- `VS examples`. For each new example, look at its sheet once, then write `example/learned.md` (under 150 words, merged with what is
  there): kind of moments, how they open, pace, caption look, title style. Copy the approach, never the content.
  Caption look goes in `style.json`, only the keys that change: `caption_size` 88, `caption_y` 0.70, `accent` "#FFD93D",
  `uppercase` false, `max_words` 3, `language` "hi" (the language spoken in the vlog: "hi", "en", ... or "auto"; set it before `prep`).
- First vlog in a project with no `style.json`: ask once which language they speak in it, and save it there.

## 2. Read the vlog
`VS prep input/<file>`, then read `transcript.txt` and look at every `sheet_*.jpg` it names.
- Transcript line: `L12 83.4-87.9 text`. Times are seconds. Hindi is spelled roughly in English letters; you fix it in the captions.
- Snapshots carry their time (mm:ss). They skip pictures that did not change. They show what nobody talks about: views, food, streets.

## 3. Find the Shorts
A Short is one small complete story that makes sense without the vlog: a place shown properly, a dish from order to
reaction, a small adventure, a surprise, a useful tip. It does not have to be funny.
- Suggest 3 to 5, best first. Fewer if the material is thin; say so.
- **Join clips from anywhere** in the vlog when it makes the story fuller, in the order that tells it best. For a place, gather its
  shots from the whole vlog.
- First 2 seconds: the strongest picture or line, not a greeting. Last clip: a reaction, an answer or the best view.
- 20 to 45 s in total; clips of 2 to 8 s, talking clips as long as the thought needs. No clip used twice in one Short.
- **Their voice over other pictures:** when they explain something elsewhere in the vlog, lay that speech over silent or dull-sounding
  shots with `voice`. Only their own words, and only where they belong to what is shown. Never change what they meant.
- A clip whose sound matters (sizzling, a crowd, water) keeps its own sound.

Write `plan.json` at the path `prep` printed:
```json
{"shorts": [{
  "id": 1, "name": "mall-road", "title": "Mussoorie Mall Road in 30 seconds", "mood": "travel",
  "description": "One or two lines.", "hashtags": ["mussoorie", "mallroad", "travelvlog", "shorts"],
  "clips": [
    {"from": 83.4, "to": 87.9},
    {"from": 312.0, "to": 316.5, "sound": "mute", "frame": "pan-right"},
    {"from": 140.2, "to": 145.0, "sound": "low"}],
  "voice": [{"from": 201.0, "to": 209.5, "at": 4.5}],
  "captions": {"L12": "Yahan ka khana *amazing* hai"}}]}
```
- `sound`: `own` (default), `low`, `mute`. `voice.at` = seconds from the start of the Short; it lowers the clip under it.
- `frame`: leave it out for people: the crop follows whoever is speaking. For views: `pan-left`, `pan-right`, `fit` (whole width on a
  blurred background), `left`, `center`, `right` or 0-1. To force a person: `face-left`, `face-right`.
- Cuts that land inside a word are moved to its edge by the script.
- `captions`: only for lines worth reading (hook, key facts, reactions, punchline), not for every filler. **As spoken, in
  English letters, never translated**: Hindi becomes Hinglish, "Yahan ka khana amazing hai". English stays English. The font has Latin
  letters only. Fix misheard names. Keep one written word per spoken word where
  you can, so the highlight stays in time. Put *stars* round the one word that matters in a line. No emoji.
- `title`: under 60 characters, specific, a reason to watch, true to the video. `hashtags`: 4 to 6, mostly specific (place, dish,
  activity) plus one or two broad ones. Do not promise views or claim to know a hashtag's reach.
- `mood`: one of travel, adventure, food, fun, calm, scenic, emotional, night, chill. It lets step 6 pick music without re-reading.

## 4. Ask before rendering
Show a short list: number, title, the story in one line, the clips as mm:ss-mm:ss, the length, the hashtags. Ask which to make and what
to change. Do not render before the answer.

## 5. Make the Shorts (no music, no motion)
1. `VS render` (or `--shorts 1,3`). Its notes say how each clip was framed.
2. `VS check`, look at the picture once: the speaker is in frame, nobody's head is cut, captions are off the face, views show their subject.
3. Fix only what is wrong in `plan.json` and render only those again (`frame: "face-left"` / `"face-right"` when it follows the wrong
   person). At most one check of the repaired ones.
4. Give the user the files with title and hashtags (`output/<vlog>/titles.txt` has them to copy). They are finished as they are.

## 6. Last step: offer music and motion
Ask once, in one question: none, all of them, or which ones; and gentle or lively. If they say no, stop there.
If yes, run one command, for example:
```
VS extras --shorts 1,3 --music auto --motion gentle --sfx light
```
**This step works from saved data. Do not read the transcript, the snapshots, the plan or any frames again, do not run `check`, and do not
verify the result: the cuts, framing and captions are already approved and stay as they are.** Report the lines it prints and finish.
- `--music auto` uses each Short's saved mood; or give a mood (`--music calm`), a file from the user's `music/` folder, or `none`.
- `--motion` none, gentle, lively. `--sfx` none, light. One sound by hand, if they ask: `--add 1:wow@12.5` (wow, tada, ooh, oh-no, crickets,
  scratch, boom, riser, whoosh, pop).
- The result is a second file ending in `_plus.mp4`; the plain one is kept. Running it again replaces only the `_plus` file.
- Say once that even free music can get a copyright claim on YouTube; adding a song in the YouTube app when posting avoids that.

## Feedback
When the user corrects something that should hold next time, add one line in their words to `rules.md` in the project folder, then fix it.
For a new conversation about Shorts already made, `VS status` lists them; there is no need to read the vlog again.
