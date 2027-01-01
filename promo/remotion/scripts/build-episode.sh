#!/bin/sh
# Full free pipeline for one episode (run from promo/remotion). Expects episode.json.
# Order: narration first (its length sets how long the screen is recorded), then the sharp screen recording, music, render, cover.
set -e
ep() { python3 -c "import json,sys;print(json.load(open('episode.json')).get(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else ''))" "$@"; }
SITE=$(ep site)
P=$(ep path)
IN=$(ep input)
# «say» = the narration with no Latin letters. Arabic goes to the voice WITHOUT diacritics, read by Hamed: the owner compared five samples
# and found this the cleanest (2027-01-01); hand- or model-written tashkeel is what made the speech stumble.
TXT=$(ep say)
[ -n "$TXT" ] || TXT=$(ep script)
VOICE=$(ep voice)
LANGV=$(ep lang ar)
if [ "$LANGV" = ar ]; then
  VOICE=ar-SA-HamedNeural
  TXT=$(printf '%s' "$TXT" | python3 -c "import re,sys;sys.stdout.write(re.sub('[\u064B-\u0652\u0670\u0640]','',sys.stdin.read()))")
fi
HOMEV=$(python3 -c "import json;print('0' if json.load(open('episode.json')).get('home') is False else '1')")
RECV=$(python3 -c "import json;print('1' if json.load(open('episode.json')).get('rec') else '0')")
INTV=$(python3 -c "import json;print('0' if json.load(open('episode.json')).get('interact') is False else '1')")
ACTION=$(ep action)
UPLOAD=$(ep upload)
KEYS=$(ep keys)
RATE=$(ep rate)
mkdir -p out rec public

# 1. narration (free edge-tts), loudness-normalised so the voice stays clear over the music
python3 scripts/tts.py "$TXT" "$VOICE" "$RATE" public
ffmpeg -y -loglevel error -i public/voice.mp3 -af "highpass=f=60,loudnorm=I=-15:TP=-1.5:LRA=9,aresample=48000" -b:a 160k public/voice-norm.mp3 && mv public/voice-norm.mp3 public/voice.mp3
VOICE_SEC=$(ffprobe -v error -show_entries format=duration -of csv=p=0 public/voice.mp3)
NEED=$(python3 -c "print(round(float('$VOICE_SEC') + 4.5, 1))")

# 2. sharp screen recording of the live page, at least as long as the narration
node scripts/record.mjs "$SITE" "$P" "$IN" rec "$LANGV" "$HOMEV" "$RECV" "$INTV" "$ACTION" "$UPLOAD" "$NEED" "$KEYS"
if [ -f rec/frames/list.ffconcat ]; then
  (cd rec/frames && ffmpeg -y -loglevel error -f concat -safe 0 -i list.ffconcat \
    -vf "fps=30,scale=1080:1920:force_original_aspect_ratio=decrease:flags=lanczos,pad=1080:1920:(ow-iw)/2:0:color=white,format=yuv420p" \
    -c:v libx264 -preset medium -crf 15 -an ../../public/screen.raw.mp4)
else
  ffmpeg -y -loglevel error -ss 1.0 -i rec/screen.webm -vf "fps=30,scale=1080:1920:flags=lanczos,format=yuv420p" -c:v libx264 -crf 16 -an public/screen.raw.mp4
fi
# never let the screen end before the video: hold the last frame as long as needed
ffmpeg -y -loglevel error -i public/screen.raw.mp4 -vf "tpad=stop_mode=clone:stop_duration=12" -c:v libx264 -crf 15 -pix_fmt yuv420p -an public/screen.mp4
rm -f public/screen.raw.mp4

# 3. original music bed (generated here, royalty-free); the old pad is the fallback
python3 scripts/music.py public/music.mp3 48 || sh scripts/music.sh

# 4. captions/props, render, cover image
python3 scripts/finalize_words.py
npx remotion render Promo out/promo.mp4 --props=props.json --crf=18
npx remotion still Cover out/thumb.jpg --props=props.json --frame=0 --jpeg-quality=90
