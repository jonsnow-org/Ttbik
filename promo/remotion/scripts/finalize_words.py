"""Merge spoken brand «شام إيه آي» into caption «شام AI»; build props.json for Remotion."""
import json, re
w = json.load(open("public/words.json")); ep = json.load(open("episode.json"))
def restore_punctuation(words, script):
    """The TTS boundaries drop punctuation (English especially), so captions broke mid-phrase ("birthday your anniversary").
    Walk the script and give each spoken word back the comma / full stop / question mark it had, so the caption pages break where the sentence does."""
    norm = lambda x: re.sub(r"\W", "", x.lower())
    toks, j = script.split(), 0
    for word in words:
        for k in range(j, min(j + 4, len(toks))):
            if norm(toks[k]) and norm(toks[k]) == norm(word["text"]):
                word["text"] = toks[k]; j = k + 1; break
    return words

# Captions never show the tashkeel the voice needs.
# (the fathatan stays: «صوتاً» is normal spelling)
TASHKEEL = re.compile(r"[\u064C-\u0652\u0670\u0640]")
spoken = TASHKEEL.sub("", ep.get("say") or ep["script"])
for word in w:
    word["text"] = TASHKEEL.sub("", word["text"])

# Arabic boundaries drop punctuation too; restoring it lets caption pages end where the sentence does.
w = restore_punctuation(w, spoken)
out, i = [], 0
while i < len(w):
    t = w[i]["text"].strip("،,.؟?!")
    if t == "شام" and i + 2 < len(w) and w[i+1]["text"].startswith("إيه") and w[i+2]["text"].startswith("آي"):
        out.append({"text": "شام AI", "startMs": w[i]["startMs"], "endMs": w[i+2]["endMs"]}); i += 3; continue
    out.append(w[i]); i += 1
import subprocess
dur = float(subprocess.check_output(["ffprobe","-v","error","-show_entries","format=duration","-of","csv=p=0","public/voice.mp3"]).decode())
extra = {k: ep[k] for k in ("lang", "brand", "ctaTitle", "ctaLine", "coverAt") if k in ep}
# The cover shows the tool after it did its job: about half-way through the narration, unless the episode says when.
extra.setdefault("coverAt", round(min(14.0, max(5.0, dur * 0.5)), 1))
json.dump({"title": ep["title"], "hook": ep["hook"], "words": out, "voiceSec": dur, **extra}, open("props.json","w"), ensure_ascii=False)
print("props ok", len(out), dur)
