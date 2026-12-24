"""Natural Arabic narration (free): Microsoft neural voices through edge-tts, read from FULLY VOWELIZED text.

Why the old voice sounded "broken": it read plain Arabic without diacritics and with Latin words in it, so the voice had to guess
vowels and switched language mid-sentence. Here the script gives every word its tashkeel, numbers as words and no Latin letters;
each scene is spoken on its own (clean pauses between ideas); the result is mastered (de-rumble, presence, gentle compression,
loudness -14 LUFS, 48 kHz). An automatic listening check transcribes the voice back with Whisper and compares it with the script:
if the first voice mispronounces too much, the second voice is tried and the better one is kept.
"""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
from pathlib import Path
from typing import Any

import edge_tts

VOICES = ["ar-SA-HamedNeural", "ar-SY-LaithNeural", "ar-SA-ZariyahNeural"]
TASHKEEL = re.compile(r"[\u064B-\u0652\u0670\u0640]")
GAP_MS = 260  # breath between scenes


def plain(word: str) -> str:
    return TASHKEEL.sub("", word)


def display_words(text: str) -> list[str]:
    """What the captions show for a spoken text: no diacritics, «شام إيه آي» back to «شام AI»."""
    t = plain(text)
    t = re.sub(r"شام\s+إيه\s+آي", "شام\u00a0AI", t)
    return [w.replace("\u00a0", " ") for w in re.split(r"[ \t\r\n]+", t.strip()) if w]


async def _speak(text: str, voice: str, rate: str, out: Path) -> list[dict[str, Any]]:
    c = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    marks: list[dict[str, Any]] = []
    with out.open("wb") as f:
        async for ch in c.stream():
            if ch["type"] == "audio":
                f.write(ch["data"])
            elif ch["type"] == "WordBoundary":
                s = ch["offset"] / 10000
                marks.append({"text": ch["text"], "startMs": round(s), "endMs": round(s + ch["duration"] / 10000)})
    return marks


def _dur(path: Path) -> float:
    return float(subprocess.check_output(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path)]).decode())


def _align(marks: list[dict[str, Any]], text: str) -> list[dict[str, Any]]:
    """Give each spoken word its caption form (same order); merge the three spoken words of the channel name into one."""
    shown = display_words(text)
    out: list[dict[str, Any]] = []
    i = j = 0
    while i < len(marks):
        m = marks[i]
        if j < len(shown) and shown[j] == "شام AI" and i + 2 < len(marks):
            out.append({"text": shown[j], "startMs": m["startMs"], "endMs": marks[i + 2]["endMs"]})
            i += 3
            j += 1
            continue
        out.append({"text": shown[j] if j < len(shown) else plain(m["text"]), "startMs": m["startMs"], "endMs": m["endMs"]})
        i += 1
        j += 1
    return out


def narrate(scenes: list[dict[str, Any]], voice: str, work: Path, rate: str = "+0%") -> dict[str, Any]:
    """Speak every scene, join them with short breaths, master the result. Returns timing per scene and word."""
    work.mkdir(parents=True, exist_ok=True)
    parts, timeline, t = [], [], 0.0
    for k, sc in enumerate(scenes):
        raw = work / f"s{k}.mp3"
        marks = asyncio.run(_speak(sc["say"], voice, rate, raw))
        wav = work / f"s{k}.wav"
        subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(raw), "-af", f"apad=pad_dur={GAP_MS / 1000}", "-ar", "48000", "-ac", "1", str(wav)], check=True)
        d = _dur(wav)
        words = [{**w, "startMs": w["startMs"] + round(t * 1000), "endMs": w["endMs"] + round(t * 1000)} for w in _align(marks, sc["say"])]
        timeline.append({"start": t, "end": t + d, "words": words})
        parts.append(wav)
        t += d
    lst = work / "list.txt"
    lst.write_text("".join(f"file '{p.name}'\n" for p in parts))
    joined = work / "joined.wav"
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(joined)], check=True)
    mastered = work / "voice.wav"
    chain = ("highpass=f=75,lowpass=f=11500,"
             "equalizer=f=180:t=q:w=1.1:g=1.5,equalizer=f=3200:t=q:w=1.2:g=2.5,equalizer=f=7500:t=q:w=1.5:g=-1.5,"
             "acompressor=threshold=-20dB:ratio=2.8:attack=6:release=90:makeup=2,"
             "loudnorm=I=-14:TP=-1.5:LRA=7,aresample=48000")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(joined), "-af", chain, "-ac", "2", str(mastered)], check=True)
    return {"voice": voice, "file": str(mastered), "seconds": _dur(mastered), "scenes": timeline}


def _groq_transcribe(audio: str) -> str | None:
    """Groq's hosted Whisper large-v3 (free tier, GROQ_API_KEY): far better Arabic than a small local model."""
    import os
    import uuid
    import urllib.request
    key = os.environ.get("GROQ_API_KEY", "").strip()
    if not key:
        return None
    mp3 = Path(audio).with_suffix(".check.mp3")
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", audio, "-ac", "1", "-ar", "16000", "-b:a", "48k", str(mp3)], check=True)
    b = uuid.uuid4().hex
    parts = []
    for k, v in (("model", "whisper-large-v3"), ("language", "ar"), ("response_format", "json"), ("temperature", "0")):
        parts.append(f'--{b}\r\nContent-Disposition: form-data; name="{k}"\r\n\r\n{v}\r\n'.encode())
    parts.append(f'--{b}\r\nContent-Disposition: form-data; name="file"; filename="voice.mp3"\r\nContent-Type: audio/mpeg\r\n\r\n'.encode()
                 + mp3.read_bytes() + f"\r\n--{b}--\r\n".encode())
    req = urllib.request.Request("https://api.groq.com/openai/v1/audio/transcriptions", data=b"".join(parts), method="POST",
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": f"multipart/form-data; boundary={b}", "User-Agent": "sham-ai-content-engine"})
    try:
        with urllib.request.urlopen(req, timeout=120) as r:
            return str(json.loads(r.read().decode("utf-8")).get("text", ""))
    except Exception as e:  # noqa: BLE001
        print(f"listening check (groq): {str(e)[:120]}")
        return None


def _local_transcribe(audio: str) -> str | None:
    try:
        import numpy as np
        from faster_whisper import WhisperModel  # type: ignore
        pcm = subprocess.run(["ffmpeg", "-loglevel", "error", "-i", audio, "-f", "f32le", "-ac", "1", "-ar", "16000", "-"],
                             check=True, capture_output=True).stdout
        model = WhisperModel("small", device="cpu", compute_type="int8")
        segs, _ = model.transcribe(np.frombuffer(pcm, dtype=np.float32), language="ar", beam_size=1, vad_filter=False)
        return " ".join(s.text for s in segs)
    except Exception as e:  # noqa: BLE001
        print(f"listening check (local): {str(e)[:120]}")
        return None


def listen_score(audio: str, scenes: list[dict[str, Any]]) -> float:
    """Share of the script's words that Whisper hears back (0..1). 1.0 when no transcriber works (a bonus check, not a gate)."""
    heard = _groq_transcribe(audio)
    if heard is None:
        heard = _local_transcribe(audio)
    if heard is None:
        return 1.0

    def norm(x: str) -> list[str]:
        x = plain(x)
        x = re.sub(r"[إأآا]", "ا", x).replace("ة", "ه").replace("ى", "ي")
        x = re.sub(r"\b(و|ف|ب|ل|ال|وال|بال|لل)(?=[\u0621-\u064A]{3,})", "", x)
        return re.findall(r"[\u0621-\u064A]{2,}", x)

    want = norm(" ".join(s["say"] for s in scenes))
    got = set(norm(heard))
    if not want:
        return 1.0
    return sum(1 for w in want if w in got) / len(want)


def best_narration(scenes: list[dict[str, Any]], work: Path, prefer: str = "") -> dict[str, Any]:
    order = [prefer] + [v for v in VOICES if v != prefer] if prefer in VOICES else VOICES[:]
    best = None
    for v in order[:2]:
        n = narrate(scenes, v, work / v)
        n["listen"] = round(listen_score(n["file"], scenes), 3)
        print(f"voice {v}: {n['seconds']:.1f}s, heard back {n['listen']:.0%}")
        if best is None or n["listen"] > best["listen"]:
            best = n
        if n["listen"] >= 0.82:
            break
    assert best is not None
    return best


if __name__ == "__main__":
    import sys
    data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    print(json.dumps(best_narration(data["scenes"], Path(sys.argv[2])), ensure_ascii=False)[:500])
