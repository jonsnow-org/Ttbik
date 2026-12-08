#!/bin/sh
# Full free pipeline for one episode (run from promo/remotion). Expects episode.json.
set -e
SITE=$(python3 -c "import json;print(json.load(open('episode.json'))['site'])")
P=$(python3 -c "import json;print(json.load(open('episode.json'))['path'])")
IN=$(python3 -c "import json;print(json.load(open('episode.json'))['input'])")
TXT=$(python3 -c "import json;print(json.load(open('episode.json'))['script'])")
VOICE=$(python3 -c "import json;print(json.load(open('episode.json'))['voice'])")
LANGV=$(python3 -c "import json;print(json.load(open('episode.json')).get('lang','ar'))")
HOMEV=$(python3 -c "import json;print('0' if json.load(open('episode.json')).get('home') is False else '1')")
RECV=$(python3 -c "import json;print('1' if json.load(open('episode.json')).get('rec') else '0')")
INTV=$(python3 -c "import json;print('0' if json.load(open('episode.json')).get('interact') is False else '1')")
ACTION=$(python3 -c "import json;print(json.load(open('episode.json')).get('action',''))")
UPLOAD=$(python3 -c "import json;print(json.load(open('episode.json')).get('upload',''))")
RATE=$(python3 -c "import json;print(json.load(open('episode.json'))['rate'])")
mkdir -p out rec
node scripts/record.mjs "$SITE" "$P" "$IN" rec "$LANGV" "$HOMEV" "$RECV" "$INTV" "$ACTION" "$UPLOAD"
# drop the blank first ~1.5s of page load, encode to h264 for Remotion (1080x1920, sharp)
ffmpeg -y -loglevel error -ss 1.5 -i rec/screen.webm -vf "fps=30,scale=1080:1920:flags=lanczos" -c:v libx264 -pix_fmt yuv420p -crf 16 -an public/screen.mp4
python3 scripts/tts.py "$TXT" "$VOICE" "$RATE" public
# Normalize voice so narration stays clear over the music bed
ffmpeg -y -loglevel error -i public/voice.mp3 -af "loudnorm=I=-16:TP=-1.5:LRA=11" public/voice-norm.mp3 && mv public/voice-norm.mp3 public/voice.mp3
sh scripts/music.sh
python3 scripts/finalize_words.py
npx remotion render Promo out/promo.mp4 --props=props.json
npx remotion still Promo out/thumb.jpg --props=props.json --frame=75
