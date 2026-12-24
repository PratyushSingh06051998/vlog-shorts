#!/bin/bash
# One-time setup for vlog-shorts on a Mac. Safe to run again. Installs:
#   ffmpeg (Homebrew)              cutting, joining, exporting
#   python 3.13 (Homebrew)         only if no Python 3.12 / 3.13 is there
#   ~/.vlog-shorts/venv            private Python packages: faster-whisper, mediapipe (brings OpenCV), pillow, numpy
#   ~/.cache/huggingface           the Whisper speech model, about 1.6 GB
#   assets/music                   10 free Mixkit tracks (skip with --no-music)
# To remove everything: rm -rf ~/.vlog-shorts ~/.claude/skills/vlog-shorts  (and the model in ~/.cache/huggingface)
set -u
D="$(cd "$(dirname "$0")" && pwd)"
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
stop() { echo "STOPPED: $1"; exit 1; }

need() {
  command -v brew >/dev/null || stop "Homebrew is needed for $1. Install it from https://brew.sh (it asks for your Mac password), then run this again."
  echo "installing $1..."; brew install "$1" || stop "could not install $1"
}
command -v ffmpeg >/dev/null && command -v ffprobe >/dev/null || need ffmpeg
ffmpeg -hide_banner -encoders 2>/dev/null | grep -q libx264 || stop "this ffmpeg cannot write H.264 (libx264). Run: brew reinstall ffmpeg"

find_py() { for p in python3.13 python3.12; do command -v $p && return; done; }
P="$(find_py)"; [ -n "$P" ] || { need python@3.13; P="$(find_py)"; }
[ -n "$P" ] || stop "Python 3.13 not found after installing it"

V="$HOME/.vlog-shorts/venv"
[ -x "$V/bin/python" ] || "$P" -m venv "$V" || stop "could not create $V"
echo "installing the Python packages (about 1 GB)..."
"$V/bin/python" -m pip install --quiet --disable-pip-version-check -r "$D/requirements.txt" || stop "the Python packages did not install (macOS 14 or newer is needed)"

echo "checking face tracking..."
"$V/bin/python" "$D/scripts/selftest.py" 2>/dev/null || stop "face tracking does not start; run: $V/bin/python $D/scripts/selftest.py"

echo "downloading the speech model (about 1.6 GB, once)..."
"$V/bin/python" -c "from faster_whisper import download_model; download_model('large-v3-turbo')" 2>/dev/null || stop "the speech model did not download; check the internet connection and run this again"

if [ "${1:-}" != "--no-music" ]; then
  echo "downloading music..."
  "$V/bin/python" - "$D/assets/music" <<'PY'
import json, os, subprocess, sys
d = sys.argv[1]; ok = 0
tracks = json.load(open(os.path.join(d, "tracks.json")))
for t in tracks:
    p = os.path.join(d, t["file"])
    if not os.path.exists(p):
        r = subprocess.run(["curl", "-sfL", "-m", "90", "-A", "Mozilla/5.0", "-o", p + ".part", t["url"]])
        good = r.returncode == 0 and os.path.getsize(p + ".part") > 100000 and subprocess.run(
            ["ffprobe", "-v", "error", "-show_entries", "stream=codec_type", "-of", "csv=p=0", p + ".part"], capture_output=True, text=True).stdout.startswith("audio")
        if good:
            os.replace(p + ".part", p)
        elif os.path.exists(p + ".part"):
            os.remove(p + ".part")
    ok += os.path.exists(p)
print(f"music: {ok} of {len(tracks)} tracks" + ("" if ok else " (none could be downloaded; put your own tracks in the project's music folder)"))
PY
fi
chmod +x "$D/vs"
echo "READY. Start a new Claude Code session in your VlogShorts folder and type /vlog-shorts"
