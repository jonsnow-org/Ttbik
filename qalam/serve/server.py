#!/usr/bin/env python3
"""Qalam's own inference server (owner order 2026-12-10: Qalam must be selectable and testable in the Mini App).

What it is: Qalam's code answering a prompt on CPU from the LATEST checkpoint the training rounds published to the public release `qalam-state`
(qalam/train/selfimprove.py writes it). Nothing here is a transport: the Mini App / the bot only send a prompt and show what comes back.

Rules it keeps (owner 2026-12-09 / 12-10):
  - lazy: nothing heavy is imported or downloaded until the first /chat (the container idles at ~30 MB), and the model is dropped again after QALAM_IDLE_S without a request.
    That is memory hygiene on a shared 12 GB box, not a keep-alive: nothing ever pings it.
  - the newest checkpoint is looked at only when someone asks (at most every QALAM_CHECK_S); a new one replaces the loaded model, never a half-written file (sidecar hash check).
  - no ModelScope, no Hugging Face, no other model: the weights and tokenizer come from this repository's release only; Qalam is from-scratch.
  - one generation at a time on one CPU thread (the box is shared); a second caller gets a clean 429 "busy" instead of a queue that never ends.
  - /chat needs the bearer key (HMAC of the site's CRON_SECRET, the same derivation on both sides); /health is public and reveals only the model's step and phase.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import tempfile
import re
import sys
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "src"))

PORT = int(os.environ.get("QALAM_PORT", "8800"))
STATE = Path(os.environ.get("QALAM_STATE_DIR", "/var/lib/qalam"))
BASE = os.environ.get("QALAM_RELEASE_BASE", "https://github.com/jonsnow-org/Ttbik/releases/download/qalam-state").rstrip("/")
IDLE_S = int(os.environ.get("QALAM_IDLE_S", "900"))
SLOTS = max(1, int(os.environ.get("QALAM_SLOTS", "3")))        # answers written at the same time by this one process (the owner's rule: many users on ONE server)
CHECK_S = int(os.environ.get("QALAM_CHECK_S", "600"))
MAX_NEW_CAP = int(os.environ.get("QALAM_MAX_NEW", "160"))
THREADS = int(os.environ.get("QALAM_THREADS", "1"))
# owner 2026-12-31: the small (38M) model is kept as Qalam mini. It is the file the training kept aside when it grew the model (ckpt_small.pt); it never changes.
MINI = os.environ.get("QALAM_MINI", "").strip() == "1"
CKPT = "ckpt_small.pt" if MINI else "ckpt.pt"
SEED = os.environ.get("QALAM_SEED", "").strip()          # the site's CRON_SECRET; the key is derived from it, never stored
KEY = os.environ.get("QALAM_KEY", "").strip()            # or the derived key itself (a model host: Lightning/GitHub runner hold only their own derived token)


def expected_key() -> str:
    if KEY:
        return KEY
    return hmac.new(SEED.encode(), b"model-token:qalam", hashlib.sha256).hexdigest() if SEED else ""


# what the served agent may use: it reads and thinks, and hands sub-tasks to child agents; no command runs on this machine
SAFE_TOOLS = frozenset({"plan", "think", "delegate", "file_read", "web_search", "fetch_page"})
# Tools that run in the USER's own places (their computer, browser, repositories): never on this host. When Qalam calls one the site offered, this server stops and hands the
# call back; the site runs it with that user's permissions and sends the result to go on from.
EXTERNAL_TOOLS = frozenset({"computer_run", "computer_read", "computer_write", "computer_edit", "computer_search", "browser", "github_list_files", "github_read_file",
                            "computer_handoff", "memory_save", "ask_user", "image_edit", "av_edit",
                            "connector_api", "mcp_list_tools", "mcp_call"})       # the sites the user linked: the caller holds their keys
# Qalam's OWN hands (owner 2026-12-31: the model works wherever it is hosted, without a bot or a site to run its tools). Only where ONE person owns the whole
# deployment: a command here runs on this machine, so it is off unless QALAM_OWN_HANDS=1 and the request says it comes from the owner. No write reaches GitHub.
OWN_HANDS = frozenset({"computer_run", "computer_read", "computer_write", "computer_edit", "computer_search", "github_list_files", "github_read_file", "memory_save"})
MEMORY_TOOLS = frozenset({"memory_save", "memory_note", "memory_search", "recall"})     # its own notes about one user, in that user's own folder
# Files, documents, sites and apps (owner 2027-01-01): written in the user's own folder, confined there; no program of the machine runs on a user's content
# (audio/video tools need the owner's own computer). What it makes goes back with the answer as `files`, so any caller can hand it to the person.
PROGRAM_TOOLS = frozenset({"av_edit", "av_info", "image_edit"})
BUILD_TOOLS = frozenset({"project_scaffold", "package_release"})
USER_QUOTA, FILE_MAX, FILES_MAX = 50_000_000, 4_000_000, 3
MAX_STATE = 6000          # ids of a paused answer the site may send back

def _listed(root: Path):
    return (p for p in root.rglob("*") if p.is_file() and not p.is_symlink() and not any(x.startswith(".") for x in p.relative_to(root).parts))


def _stamps(root: Path) -> dict:
    return {str(p): p.stat().st_mtime_ns for p in _listed(root)}


def _size(root: Path) -> int:
    return sum(p.stat().st_size for p in _listed(root))


def _collect(root: Path, before: dict, made: list | None) -> None:
    """The files this turn wrote or changed, newest first, small enough to travel with the answer."""
    if made is None:
        return
    new = [p for p in _listed(root) if before.get(str(p)) != p.stat().st_mtime_ns and p.stat().st_size <= FILE_MAX]
    for p in sorted(new, key=lambda p: p.stat().st_mtime_ns, reverse=True)[:FILES_MAX]:
        made.append({"name": p.name, "b64": base64.b64encode(p.read_bytes()).decode()})


VIDEO_MAX_S, VIDEO_PASSES = 20.0, 40


def _seconds(request: str) -> float:
    """The length the person named («6 ثوانٍ», "10 seconds"); 0 = whatever the model writes in one pass."""
    found = re.search(r"([0-9\u0660-\u0669]{1,3})\s*(?:ثانية|ثواني|ثوان|ث\b|seconds?|secs?\b)", request, re.I)
    return float(found.group(1)) if found else 0.0


class _Handed(Exception):
    def __init__(self, name: str, args: dict) -> None:
        super().__init__(name)
        self.name, self.arguments = name, args          # not `.args`: an exception turns that into a tuple of keys


NO_HEARING = "Qalam does not hear recordings yet (its hearing is still in training)"
NO_SIGHT = "Qalam does not see pictures yet (its sight is still in training)"


class Engine:
    def __init__(self) -> None:
        self.lock = threading.Lock()          # guards loading / refreshing / unloading the weights only, held for a moment, never during an answer
        self.slots = threading.BoundedSemaphore(SLOTS)   # up to SLOTS answers are written at once, each with its own cache (generate() is functional)
        self.active = 0
        self.model = None
        self.batcher = None            # the shared decode step of the answers being written now
        self.tasks: dict[str, dict] = {}                 # user -> the task a paused answer belongs to
        self.tok = None
        self.side: dict = {}
        self.exam: dict = {}
        self.codecs: dict = {}
        self.examines = False                     # main() turns it on: a served process examines itself
        self.examining = False
        self.last_published = 0.0
        self.last_feed = 0.0
        self._library = None
        try:
            self.exam = json.loads((STATE / "exam.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            pass
        self.loaded_at = 0.0
        self.last_used = 0.0
        self.last_check = 0.0
        from qalam.selfmem import SelfMemory  # noqa: PLC0415
        self.memory = SelfMemory(STATE / "learned")    # its own: lessons, public reading, how its tasks went (qalam/selfmem.py)
        self.phase = "idle"                   # idle | loading | ready | error
        self.error = ""
        self.load_ms = 0

    # ---- the published checkpoint
    @staticmethod
    def _get(name: str, timeout: int = 60) -> bytes:
        req = urllib.request.Request(f"{BASE}/{name}", headers={"User-Agent": "qalam-serve"})
        with urllib.request.urlopen(req, timeout=timeout) as r:        # GitHub redirects to its CDN; urllib follows
            return r.read()

    def _download(self, name: str, dest: Path) -> None:
        tmp = dest.with_suffix(dest.suffix + ".part")
        req = urllib.request.Request(f"{BASE}/{name}", headers={"User-Agent": "qalam-serve"})
        with urllib.request.urlopen(req, timeout=120) as r, open(tmp, "wb") as f:
            while True:
                b = r.read(1 << 20)
                if not b:
                    break
                f.write(b)
        os.replace(tmp, dest)

    def _fetch_latest(self) -> None:
        """Make STATE hold the newest published checkpoint (weights, sidecar, tokenizer). A failed download leaves the previous files untouched."""
        STATE.mkdir(parents=True, exist_ok=True)
        if MINI:                                                        # frozen: fetched once, no sidecar to watch
            for name in ("tokenizer.json", CKPT):
                if not (STATE / name).exists():
                    self._download(name, STATE / name)
            return
        side_path = STATE / "ckpt.pt.json"
        remote = json.loads(self._get("ckpt.pt.json").decode("utf-8"))
        have = json.loads(side_path.read_text("utf-8")) if side_path.exists() and (STATE / "ckpt.pt").exists() else {}
        if have.get("sha256") == remote.get("sha256") and (STATE / "tokenizer.json").exists():
            return
        self._download("tokenizer.json", STATE / "tokenizer.json")
        self._download("ckpt.pt", STATE / "ckpt.pt")
        side_path.write_text(json.dumps(remote), encoding="utf-8")

    def _load(self) -> None:
        import torch  # noqa: PLC0415 - heavy: only when somebody actually asks
        torch.set_num_threads(THREADS)
        from qalam.checkpoint import load_checkpoint  # noqa: PLC0415
        from qalam.tokenizer import QalamTokenizer  # noqa: PLC0415
        t0 = time.time()
        try:
            self._fetch_latest()
        except Exception as exc:  # noqa: BLE001 - no network: serve the copy we already have, if any
            if not (STATE / CKPT).exists():
                raise RuntimeError(f"no checkpoint yet and the release is unreachable ({type(exc).__name__})") from exc
        model, side = load_checkpoint(STATE / CKPT)
        model.eval()
        self.model, self.tok, self.side = model, QalamTokenizer.load(STATE / "tokenizer.json"), side
        self.loaded_at = self.last_check = time.time()
        self.load_ms = int((time.time() - t0) * 1000)

    def ensure(self) -> None:
        """Loaded and not older than CHECK_S, else (re)load. Called under the lock."""
        now = time.time()
        if self.model is not None and (MINI or now - self.last_check < CHECK_S):
            return
        self.phase = "loading"
        try:
            if self.model is None:
                self._load()
            else:
                self.last_check = now
                remote = json.loads(self._get("ckpt.pt.json", 20).decode("utf-8"))      # a small file: has a newer round been published?
                if remote.get("sha256") and remote.get("sha256") != self.side.get("sha256"):
                    self._load()
            self.phase, self.error = "ready", ""
        except Exception as exc:  # noqa: BLE001
            if self.model is None:
                self.phase, self.error = "error", f"{type(exc).__name__}: {str(exc)[:200]}"
                raise
            self.phase = "ready"                   # a failed refresh keeps the model we have

    def drop_if_idle(self) -> None:
        if self.model is not None and self.active == 0 and time.time() - self.last_used > IDLE_S and self.lock.acquire(blocking=False):
            try:
                self.model = self.tok = self.batcher = None
                self.phase = "idle"
                import gc  # noqa: PLC0415
                gc.collect()
            finally:
                self.lock.release()

    def codec(self, name: str):
        """Qalam's pinned image / audio / motion codec, as the training published it (never replaced: a code's meaning does not move under the model)."""
        if name not in self.codecs:
            import importlib  # noqa: PLC0415

            import torch  # noqa: PLC0415
            pin = STATE / f"{name}_codec_pinned.pt"
            if not pin.exists():
                STATE.mkdir(parents=True, exist_ok=True)
                self._download(pin.name, pin)
            blob = torch.load(pin, map_location="cpu", weights_only=True)
            codec = getattr(importlib.import_module(f"qalam.{name}_codec"), f"{name.title()}Codec")(**blob["args"])
            codec.load_state_dict(blob["model"])
            self.codecs[name] = codec.eval()
        return self.codecs[name]

    def _video(self, model, tok, ids: list[int], first, seconds: float, gen_allowed) -> tuple[str, bytes] | None:
        """The clip the model wrote, and - when a longer one was asked for - the rest written from its own last frame, one pass at a time (bounded)."""
        import torch  # noqa: PLC0415

        from qalam import make_media  # noqa: PLC0415
        from qalam.media import image_layout  # noqa: PLC0415
        cfg = model.cfg
        sp = cfg.special_id
        try:
            with torch.no_grad():
                opening = self.codec("image").decode(first.unsqueeze(0))[0]
                frames = make_media.moved(cfg, ids, self.codec, opening) if ids else [opening]
                want = int(min(seconds, VIDEO_MAX_S) * make_media.FPS)
                for _ in range(VIDEO_PASSES):
                    if len(frames) > max(want, 1):
                        break
                    seen = self.codec("image").encode(frames[-1].unsqueeze(0))[0]
                    more = model.generate(torch.tensor([[sp("USER")] + image_layout(cfg, seen).ids.tolist() + tok.encode("حرّك هذه الصورة.") + [sp("ASSISTANT")]]), 420,
                                          temperature=0.6, allowed=gen_allowed, stop_id={sp("EOS")}).reshape(-1).tolist()
                    found = make_media.segment(cfg, more)
                    if not found or found[0] != "video":
                        break
                    frames += make_media.moved(cfg, found[1], self.codec, frames[-1])[1:]
        except (ValueError, IndexError, RuntimeError):
            return None
        video = make_media.mp4(make_media.sharpen(frames, self.refiner())) if len(frames) > 1 else None
        return ("qalam.mp4", video) if video else None

    def refiner(self):
        """The picture refiner, if a round has published one (train/refiner_codec.py); None = pictures go out at the codec's own size."""
        if "refiner" not in self.codecs:
            import torch  # noqa: PLC0415

            from qalam.refiner import Refiner  # noqa: PLC0415
            pin = STATE / "image_refiner.pt"
            try:
                self._download(pin.name, pin)
                blob = torch.load(pin, map_location="cpu", weights_only=True)
                net = Refiner(**blob["args"])
                net.load_state_dict(blob["model"])
                self.codecs["refiner"] = net.eval()
            except (OSError, KeyError, RuntimeError):
                self.codecs["refiner"] = None          # not published yet: asked again after the next restart
        return self.codecs["refiner"]

    def library(self):
        """Its own growing library (library.py), on this host."""
        if self._library is None:
            from qalam.library import Library  # noqa: PLC0415
            self._library = Library(STATE / "library.db")
        return self._library

    def find_source(self, question: str) -> tuple[str, str] | None:
        """The newest first: an encyclopedia page now, then the wider web, then what its library already holds. What is found is kept there and learned from."""
        from qalam import grounding  # noqa: PLC0415
        found = grounding.look_up(question)
        if not found and grounding.relevant(question, question):
            from qalam import executors  # noqa: PLC0415
            with tempfile.TemporaryDirectory() as root:
                ok, out = executors.run_tool(executors.Runtime(root=Path(root)), "web_search", {"query": question[:300], "limit": 4}, {"web"})
            if ok and grounding.relevant(question, out):
                found = (out[:grounding.LIMIT], "")
        if found:
            self.library().add(found[0], found[1])
            self.memory.keep_reading("web_search", found[0])
            return found
        return self.library().find(question)

    def refresh_library(self) -> int:
        """A few times a day the newest articles and news are brought in, with no message and no site needed."""
        if not self.examines or time.time() - self.last_feed < 6 * 3600:
            return 0
        self.last_feed = time.time()
        return self.library().refresh()

    def _has_codec(self, kind: str) -> bool:
        """Whether the parts that turn its media codes into a file are published (video also needs the picture codec)."""
        try:
            for name in {"image": ("image",), "audio": ("audio",), "video": ("image", "motion")}[kind]:
                self.codec(name)
        except Exception:  # noqa: BLE001 - not published yet
            return False
        return True

    def see(self, cfg, image_b64: str, examining: bool = False) -> list[int]:
        """A user's picture as Qalam's own picture codes, laid out as its vision training shows them (short side 176, centre 128x128, the pinned codec).
        Off until its own exam of these weights passes (or QALAM_VISION=1): an untrained eye would only invent what it sees."""
        if not examining and os.environ.get("QALAM_VISION") != "1" and not self.can("sight"):
            raise ValueError(NO_SIGHT)
        import base64, io  # noqa: PLC0415, E401
        import torch  # noqa: PLC0415
        from PIL import Image  # noqa: PLC0415
        from qalam.media import image_layout  # noqa: PLC0415
        codec = self.codec("image")
        im = Image.open(io.BytesIO(base64.b64decode(image_b64.split(",")[-1]))).convert("RGB")
        k = 176 / min(im.size)
        im = im.resize((max(176, round(im.width * k)), max(176, round(im.height * k))), Image.BICUBIC)
        x, y = (im.width - 128) // 2, (im.height - 128) // 2
        t = torch.frombuffer(bytearray(im.crop((x, y, x + 128, y + 128)).tobytes()), dtype=torch.uint8).view(128, 128, 3).permute(2, 0, 1)
        codes = codec.encode(t.float().unsqueeze(0) / 127.5 - 1.0)[0]
        return image_layout(cfg, codes).ids.tolist()

    def hear(self, cfg, audio_b64: str, examining: bool = False) -> list[int]:
        """A user's recording as Qalam's own sound codes (at most 4 s, the pinned audio codec), laid out as its training shows them. Off until QALAM_HEARING=1."""
        if not examining and os.environ.get("QALAM_HEARING") != "1" and not self.can("hearing"):
            raise ValueError(NO_HEARING)
        import base64, subprocess  # noqa: PLC0415, E401
        import torch  # noqa: PLC0415
        from qalam.audio_codec import HOP, RATE  # noqa: PLC0415
        from qalam.media import audio_layout  # noqa: PLC0415
        codec = self.codec("audio")
        done = subprocess.run(["ffmpeg", "-v", "error", "-i", "pipe:0", "-t", "4", "-ac", "1", "-ar", str(RATE), "-f", "s16le", "pipe:1"],
                              input=base64.b64decode(audio_b64.split(",")[-1]), capture_output=True, timeout=60)
        n = len(done.stdout) // 2 // HOP * HOP
        if done.returncode or n < HOP:
            raise ValueError("the recording could not be read")
        wave = torch.frombuffer(bytearray(done.stdout[: n * 2]), dtype=torch.int16).float() / 32768.0
        return audio_layout(cfg, codec.encode(wave.unsqueeze(0))[0]).ids.tolist()

    def _batcher(self, model):
        """One scheduler per loaded model: the answers being written at the same moment are decoded in ONE forward pass per token (qalam/batching.py)."""
        from qalam.batching import QalamBatcher  # noqa: PLC0415
        with self.lock:
            if self.batcher is None or self.batcher.model is not model:
                self.batcher = QalamBatcher(model)
            return self.batcher

    # ---- the agent: the model's own loop (agent.run_agent), its parent / child delegation (team.make_delegate), on the batched decoder of this one server
    def _agent(self, model, tok, ids: list[int], max_new: int, temperature: float, top_p: float, seed: int | None, offered: frozenset = frozenset(),
               resume: dict | None = None, failed: list | None = None,
               workspace: Path | None = None, notes: Path | None = None, made: list | None = None, full: bool = True,
               trial: bool = False) -> tuple[str, int, list[str], dict | None]:
        """The question goes in the layout the model was trained on (USER text ASSISTANT). When it writes a tool call, the call runs here and the model goes on; `delegate`
        starts a child agent with a narrower tool set. This is a public host: only tools that read or think are offered, and nothing that runs a command on the machine."""
        import tempfile  # noqa: PLC0415

        import torch  # noqa: PLC0415
        from qalam import agent as agent_mod  # noqa: PLC0415
        from qalam import executors, team, tools  # noqa: PLC0415
        cfg = model.cfg
        sp = cfg.special_id
        stops = {sp("EOS"), sp("CMD_END"), sp("TOOL_END")}
        written = [0]
        live: list = [None]                 # run_agent's own stream (one list it grows): what a paused answer goes on from

        # 2026-12-31: decoding was held to text ids, so the served model could not write a single tool call however well it was trained. An agent's ids include its tools'.
        mine = OWN_HANDS if workspace else frozenset()                     # these run here; anything else offered is still handed back to the caller
        offered = offered - mine
        noted = (MEMORY_TOOLS - offered - mine) if notes else frozenset()      # a caller that keeps no memory of its own leaves it to the model
        home = workspace or (notes / "files" if notes else None)           # where this person's files live
        files = (frozenset(n for n, s in tools.REGISTRY.items() if s.group == "files") - PROGRAM_TOOLS | BUILD_TOOLS) - offered if home and full else frozenset()
        from qalam import make_media  # noqa: PLC0415
        kinds = {kind for ability, kind in (("draw", "image"), ("speech", "audio"), ("video", "video")) if self.can(ability) or (trial and self._has_codec(kind))}          # its owner sees it try before it passes
        allowed = sorted({*team.agent_tokens(cfg, SAFE_TOOLS | mine | noted | offered | files), *make_media.tokens(cfg, kinds)})
        if kinds:
            max_new = max(max_new, 460)                 # a picture is 74 tokens, two seconds of speech about 220

        def gen(stream: list[int], n: int, *_allowed) -> list[int]:
            live[0] = stream
            out = self._batcher(model).generate(torch.tensor([keep_ends(stream, cfg.max_seq - n - 1)], dtype=torch.long), n, temperature=temperature, top_p=top_p, stop_id=stops, seed=seed, allowed=allowed)
            new = [int(t) for t in out.reshape(-1).tolist()]
            written[0] += len(new)
            return new

        with tempfile.TemporaryDirectory(prefix="qalam-agent-") as root:
            rt = executors.Runtime(root=home or Path(root))
            rt.ws.trusted = workspace is not None
            before = _stamps(rt.ws.root) if home else {}
            rt.delegate = team.make_delegate(model, rt, tok.encode, tok.decode, SAFE_TOOLS, depth=0, generate=gen, max_new=max_new)
            groups = {tools.REGISTRY[n].group for n in SAFE_TOOLS | mine | noted | offered | files} - {tools.CORE_GROUP}

            def execute(kind: str, body: str) -> tuple[bool, str]:
                parsed = tools.parse_call(body) if kind == "tool" else None
                if parsed and parsed[0] in offered:
                    raise _Handed(parsed[0], parsed[1])
                if parsed and parsed[0] in noted:
                    return executors.run_tool(executors.Runtime(root=notes), parsed[0], parsed[1], {tools.REGISTRY[parsed[0]].group})
                if parsed is None or parsed[0] not in SAFE_TOOLS | mine | files:
                    return False, "this tool is not offered here"
                if parsed[0] in files - mine and _size(rt.ws.root) > USER_QUOTA:
                    return False, "this user's folder is full"
                ok, out = executors.run_tool(rt, parsed[0], parsed[1], groups | {tools.REGISTRY[parsed[0]].group})
                if ok:
                    self.memory.keep_reading(parsed[0], out)
                elif failed is not None:
                    failed.append(parsed[0])
                return ok, out

            if resume is None:
                prompt = [sp("USER")] + ids + [sp("ASSISTANT")]
            else:                             # the result of the call handed out last time, in the loop's own layout (agent.py)
                prompt = list(resume["stream"]) + [sp("RESULT_BEGIN")] + tok.encode(tools.shape_result(resume["result"])) + [sp("OK") if resume["ok"] else sp("FAIL"), sp("RESULT_END")]
            try:
                steps, stream = agent_mod.run_agent(cfg, gen, tok.decode, tok.encode, prompt, execute,
                                               lambda kind, body: body.split()[:1] == ["delegate"] or (kind == "tool" and body.split()[0] in offered | mine | files),
                                               max_steps=8, max_new=max_new, loaded=set(groups))
            except _Handed as call:
                _collect(rt.ws.root, before, made) if home else None
                return "", written[0], [call.name], {"call": {"name": call.name, "args": call.arguments}, "stream": keep_ends(list(live[0]), MAX_STATE)}
            if home:
                _collect(rt.ws.root, before, made)
            found = make_media.segment(cfg, stream[len(prompt):]) if kinds else None           # what it drew, said or moved, as a file
            if found and (found[0] in kinds or (found[0] == "clip" and "video" in kinds)) and made is not None:
                asked = make_media.segment(cfg, prompt)                                       # a video moves the picture the person sent
                first = None
                if found[0] == "video" and asked and asked[0] == "image":
                    from qalam.media import parse_image  # noqa: PLC0415
                    first = parse_image(cfg, torch.tensor(asked[1]))
                if found[0] == "clip":                                  # it drew the first picture itself: now the movement
                    from qalam.media import parse_image  # noqa: PLC0415
                    first, found = parse_image(cfg, torch.tensor(found[1])), ("video", [])
                if found[0] == "video" and first is not None:
                    out = self._video(model, tok, found[1], first, _seconds(tok.decode([t for t in prompt if t < cfg.text_vocab])), gen_allowed=allowed)
                else:
                    out = make_media.render(cfg, found[0], found[1], self.codec, first, self.refiner() if found[0] == "image" else None)
                if out:
                    made.append({"name": out[0], "b64": base64.b64encode(out[1]).decode()})
        answers = [s.text for s in steps if s.kind == "answer"]
        used = [s.text.split()[0] for s in steps if s.kind == "tool" and s.text.split()]
        reply = answers[-1] if answers else (steps[-2].result if len(steps) > 1 else "")
        if trial and not reply.strip() and not made and written[0]:          # said as it is: it wrote something that is neither words nor a whole file
            reply = f"(كتبتُ {written[0]} رمزًا لا يكوّن كلامًا ولا ملفًا كاملًا بعد)"
        return reply, written[0], used, None

    def _open_task(self, user: str, text: str, back: dict | None, resume: dict | None) -> dict:
        """The task this user's paused answer belongs to (its tools and failures so far); what an outside tool read from the public web is kept too."""
        task = self.tasks.get(user) if back else None
        if task is None:
            task = {"request": text, "used": [], "failed": []}
        if back and task["used"]:
            name = task["used"][-1]
            if back["ok"]:
                self.memory.keep_reading(name, str((resume or {}).get("result", "")))
            else:
                task["failed"].append(name)
        if user:
            self.tasks[user] = task
            while len(self.tasks) > 500:
                self.tasks.pop(next(iter(self.tasks)))
        return task

    def _workspace(self, user: str, owner: bool) -> Path | None:
        if not owner or os.environ.get("QALAM_OWN_HANDS") != "1":
            return None
        return self._user_dir("hands", user or "owner")

    def _user_dir(self, kind: str, user: str) -> Path:
        return STATE / kind / hashlib.sha256(user.encode()).hexdigest()[:16]

    # ---- what it was asked to do later (qalam/due.py): its own host runs it, no bot or site needed
    def run_due(self, now=None) -> int:
        import datetime  # noqa: PLC0415
        from qalam.due import take_due  # noqa: PLC0415
        ran = 0
        for schedule in sorted(STATE.glob("*/*/.qalam/schedule.json")):
            for task in take_due(schedule, now or datetime.datetime.now()):
                r = self.chat(task, 200, 0.3, 0.9, None)
                with (schedule.parent / "due.jsonl").open("a", encoding="utf-8") as f:
                    f.write(json.dumps({"task": task[:300], "reply": str(r.get("reply") or r.get("error") or "")[:1200]}, ensure_ascii=False) + "\n")
                ran += 1
        return ran

    def take_results(self, user: str) -> str:
        """The results of this user's due tasks, said once, above its next answer."""
        said = []
        for kind in ("hands", "users"):
            f = self._user_dir(kind, user) / ".qalam" / "due.jsonl"
            if f.exists():
                said += [json.loads(x) for x in f.read_text(encoding="utf-8").splitlines() if x.strip()]
                f.unlink()
        return "".join(f"⏰ موعد مستحق: {r['task']}\n{r['reply']}\n\n" for r in said[-5:])

    def remembers(self, user: str) -> dict:
        """What is kept about one user, for that user to see: how many turns and finished tasks, and the notes it wrote."""
        notes = self._user_dir("users", user) / ".qalam" / "notes.jsonl"
        said = [json.loads(x).get("text", "") for x in notes.read_text(encoding="utf-8").splitlines() if x.strip()] if notes.exists() else []
        return {"ok": True, "turns": len(self.memory.history(user, 10_000)), "tasks": sum(1 for r in self.memory._rows("tasks") if r.get("user") == user), "notes": said[-20:]}

    def forget(self, user: str) -> dict:
        import shutil  # noqa: PLC0415
        for kind in ("users", "hands"):
            shutil.rmtree(self._user_dir(kind, user), ignore_errors=True)
        self.tasks.pop(user, None)
        return {"ok": True, "forgotten": self.memory.forget(user)}

    # ---- one answer
    def chat(self, text: str, max_new: int, temperature: float, top_p: float, seed: int | None, history: list | None = None, offered: list | None = None, resume: dict | None = None, image: str | None = None,
             audio: str | None = None, user: str = "", owner: bool = False) -> dict:
        # a lesson from a picture or a sound: the model itself reads the command, whatever carried the message (bot, app, anything)
        from qalam import selfmem  # noqa: PLC0415
        caption = selfmem.lesson_of(text) if (image or audio) else None
        if caption:
            if not owner:
                return {"ok": True, "reply": "تعليمي من الصور والأصوات للمالك وحده.", "tools": [], "total_ms": 0}
            kept = self.memory.keep_lesson("image" if image else "audio", image or audio, caption)
            return {"ok": True, "reply": "حفظتُ الدرس، ويدخل تدريبي حين يجهز مرمّزه. تنبيه: أوزاني منشورة للعموم." if kept else "لم أحفظه: الملف غير صالح أو كبير.",
                    "tools": [], "total_ms": 0}
        if not self.slots.acquire(timeout=1):
            return {"ok": False, "status": 429, "error": f"busy: Qalam is answering {SLOTS} others"}
        with self.lock:
            self.active += 1
        try:
            t0 = time.time()
            with self.lock:                      # a moment: load or refresh the weights, then take our own references to them
                self.ensure()
                model, tok, side = self.model, self.tok, self.side
            import torch  # noqa: PLC0415
            line = self.memory.lesson_line(user, text) if not resume and selfmem.LESSON_PREFIX not in text else ""
            source = None
            if not resume and not image and not audio and self.can("grounded"):       # it passed its own exam at answering from a source: look it up first
                from qalam import grounding  # noqa: PLC0415
                source = self.find_source(text)
            asked = grounding.frame(source[0], text) if source else text
            ids = tok.encode(dated(f"{line}\n{asked}" if line else asked))
            ids = ids[-min(1024, model.cfg.max_seq - max_new - 3):] or ids[-8:]          # the end of a long message is what the next words depend on
            if image and not resume:
                ids = self.see(model.cfg, image, examining=owner) + ids                                  # USER <picture> question ASSISTANT
            elif audio and not resume:
                ids = self.hear(model.cfg, audio, examining=owner) + ids
            ids = with_history(model.cfg, tok.encode, history or self.memory.history(user), ids, min(2048, model.cfg.max_seq - max_new - 3))
            t1 = time.time()
            able = owner or self.can("agent")         # tools it was offered open for weights that passed its agent exam; its owner sees it try before that
            self.examine_if_new()
            names = frozenset(str(n) for n in offered or []) & EXTERNAL_TOOLS if able or resume else frozenset()
            back = checked_resume(model.cfg, resume)
            open_task = self._open_task(user, text, back, resume)
            made: list = []
            reply, gen, used, paused = self._agent(model, tok, ids, max_new, temperature, top_p, seed, names, back, open_task["failed"], self._workspace(user, owner), self._user_dir("users", user) if user else None, made, able or bool(resume), trial=owner)
            open_task["used"] += used
            from qalam import think_together  # noqa: PLC0415
            if not paused and not (used or made or image or audio or source) and think_together.final(reply) and self.can("think"):
                reply = think_together.solve(reply, lambda t: self._solve_once(model, tok, text, t))        # the children check what the parent worked out
            if not paused:
                self.memory.keep_task(user, open_task["request"], open_task["used"], open_task["failed"], bool(reply.strip()))
                self.tasks.pop(user, None)
                self.memory.keep_turn(user, open_task["request"], reply)
                if user:
                    reply = self.take_results(user) + reply
            if source and source[1] and reply.strip() and not paused:
                reply = f"{reply}\n\nالمصدر: {source[1]}"          # where it was read, said in the answer itself: any place that shows its words shows it
            self.last_used = time.time()
            return {"ok": True, **(paused or {}), **({"files": made} if made else {}), **({"sources": [source[1]]} if source and source[1] else {}), "reply": reply, "tools": used, "prompt_tokens": len(ids), "new_tokens": gen, "step": side.get("step"), "sha": str(side.get("sha256", ""))[:12],
                    "why": (side.get("meta") or {}).get("why"), "load_ms": self.load_ms if t1 - t0 > 0.5 else 0, "gen_ms": int((time.time() - t1) * 1000), "total_ms": int((time.time() - t0) * 1000)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "status": 503, "error": f"{type(exc).__name__}: {str(exc)[:240]}", "phase": self.phase}
        finally:
            self.last_used = time.time()
            with self.lock:
                self.active -= 1
            self.slots.release()

    # ---- what these weights can already do (qalam/self_exam.py): each ability opens by itself when they pass, no switch and no site needed
    def can(self, ability: str) -> bool:
        from qalam import self_exam  # noqa: PLC0415
        if ability == "agent" and os.environ.get("QALAM_AGENT") == "1":
            return True
        from qalam import think_together  # noqa: PLC0415
        judge = think_together.passed if ability == "think" else self_exam.passed
        return self.exam.get("sha") == self.side.get("sha256") and judge(self.exam.get(ability))

    def examine_if_new(self) -> None:
        """Loaded weights not examined yet are examined in the background, one exam at a time, giving way to people's messages."""
        if not self.examines or self.model is None or self.exam.get("sha") == self.side.get("sha256"):
            return
        with self.lock:
            if self.examining:
                return
            self.examining = True
        threading.Thread(target=self._examine, args=(self.model, self.tok, self.side.get("sha256")), daemon=True).start()

    def _examine(self, model, tok, sha) -> None:
        from qalam import self_exam  # noqa: PLC0415
        result: dict = {"sha": sha}
        try:
            sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "train"))
            import agent_exam  # noqa: PLC0415
            import torch  # noqa: PLC0415
            sp = model.cfg.special_id

            def generate(stream: list[int], n: int) -> list[int]:
                while self.active:
                    time.sleep(2)
                return model.generate(torch.tensor([stream[-(model.cfg.max_seq - n - 1):]], dtype=torch.long), n, temperature=0.0,
                                      allowed=self._agent_ids(model), stop_id={sp("EOS"), sp("CMD_END"), sp("TOOL_END")}).reshape(-1).tolist()

            result["agent"] = agent_exam.run(model, tok.encode, tok.decode, generate=generate, need=self_exam.NEED)
            see = lambda cfg, image: self.see(cfg, image, examining=True)                  # noqa: E731
            hear = lambda cfg, sound: self.hear(cfg, sound, examining=True)                # noqa: E731

            def recordings():
                import media_rows  # noqa: PLC0415
                return [x for x in media_rows.spoken(80, 0) if media_rows.held(x[0])][:6]
            # each on its own: a codec that is not published yet keeps only its own ability closed
            from qalam import think_together  # noqa: PLC0415
            def solve_when_free(question: str, temperature: float) -> str:          # people's messages first, here too
                while self.active:
                    time.sleep(2)
                return self._solve_once(model, tok, question, temperature)

            for name, run in (("think", lambda: think_together.exam(solve_when_free, think_together.problems())),
                              ("grounded", lambda: self_exam.grounded(model, tok.encode, tok.decode)),
                              ("sight", lambda: self_exam.sight(model, tok.encode, tok.decode, see)),
                              ("draw", lambda: self_exam.draw(model, tok.encode, self.codec)),
                              ("video", lambda: self_exam.video(model, tok.encode, self.codec, see) if self_exam.passed(result.get("draw")) else None),
                              ("hearing", lambda: self.codec("audio") and self_exam.hearing(model, tok.encode, tok.decode, recordings(), hear)),
                              ("speech", lambda: self_exam.speech(model, tok.encode, tok.decode, self.codec, hear) if self_exam.passed(result.get("hearing")) else None)):
                try:
                    got = run()
                    if got is not None:
                        result[name] = got
                except Exception as exc:  # noqa: BLE001
                    result[name + "_error"] = f"{type(exc).__name__}: {str(exc)[:120]}"
            self.exam = result
            STATE.mkdir(parents=True, exist_ok=True)
            (STATE / "exam.json").write_text(json.dumps(result), encoding="utf-8")
            print("self exam:", json.dumps(result), flush=True)
        except Exception as exc:  # noqa: BLE001 - an exam never takes the server down
            print(f"self exam failed: {type(exc).__name__}: {str(exc)[:200]}", flush=True)
            self.exam = result
        finally:
            self.examining = False

    def examine_published(self) -> bool:
        """Training just published new weights: they are loaded and examined without waiting for a message, so what passes is open when the first one comes."""
        now = time.time()
        if not self.examines or MINI or self.active or self.examining or now - self.last_published < CHECK_S:
            return False
        self.last_published = now
        remote = json.loads(self._get("ckpt.pt.json", 20).decode("utf-8")).get("sha256")
        if not remote or remote == self.exam.get("sha"):
            return False
        with self.lock:
            self.last_check = 0.0
            self.ensure()
            self.last_used = time.time()
        self.examine_if_new()
        return True

    def _solve_once(self, model, tok, question: str, temperature: float) -> str:
        """One draft of a worked solution, in the layout reasoning training builds. Drafts written at the same moment share the batcher's one pass."""
        import torch  # noqa: PLC0415
        cfg = model.cfg
        sp = cfg.special_id
        ids = [sp("USER"), *tok.encode(question)[:256], sp("ASSISTANT")]
        out = self._batcher(model).generate(torch.tensor([ids], dtype=torch.long), 160, temperature=temperature, stop_id={sp("EOS")},
                                            allowed=sorted({*range(cfg.text_vocab), sp("EOS")}))
        return tok.decode([int(t) for t in out.reshape(-1).tolist() if int(t) < cfg.text_vocab]).strip()

    def _agent_ids(self, model):
        import agent_exam  # noqa: PLC0415
        from qalam import team  # noqa: PLC0415
        return team.agent_tokens(model.cfg, agent_exam.OFFERED)

    def health(self) -> dict:
        self.examine_if_new()
        loaded = self.model is not None
        return {"ok": True, "model": "qalam", "phase": "busy" if self.active >= SLOTS and self.phase != "loading" else self.phase, "loaded": loaded, "step": self.side.get("step") if loaded else None,
                "sha": str(self.side.get("sha256", ""))[:12] if loaded else None, "error": self.error or None, "idle_unload_s": IDLE_S, "key_set": bool(expected_key()),
                # several answers in ONE pass: max_together shows whether requests really met on this server
                "can": {a: self.can(a) for a in ("agent", "think", "grounded", "sight", "hearing", "draw", "speech", "video")} if loaded else None, "exam": self.exam or None,
                "library": self.library().state() if self.examines else None,
                "batch": dict(self.batcher.stats) if self.batcher else None, "threads": THREADS, "cpus": os.cpu_count()}


ENGINE = Engine()


def keep_ends(ids: list[int], limit: int) -> list[int]:
    """A long task keeps its beginning (the request) and its latest part; only the middle is let go."""
    if len(ids) <= limit:
        return ids
    head = min(1024, limit // 3)
    return ids[:head] + ids[-(limit - head):]


def dated(text: str, day=None) -> str:
    """Today above the message, in the words training shows (train/think_data.date_line): what it knows as "now" does not stop at its last round."""
    import datetime  # noqa: PLC0415
    return f"التاريخ اليوم: {(day or datetime.date.today()).isoformat()}\n{text}"


def with_history(cfg, encode, history: list, ids: list[int], room: int) -> list[int]:
    """The earlier turns of this chat in front of the new message, in the layout training shows (data.chat_example: USER q ASSISTANT a EOS USER ...). The oldest go
    first when there is no room. The caller adds the outer USER … ASSISTANT around what is returned."""
    sp = cfg.special_id
    out = list(ids)
    for turn in reversed(history[-6:]):
        if not isinstance(turn, dict) or not str(turn.get("q", "")).strip() or not str(turn.get("a", "")).strip():
            continue
        older = encode(str(turn["q"])[:600]) + [sp("ASSISTANT")] + encode(str(turn["a"])[:600]) + [sp("EOS"), sp("USER")]
        if len(older) + len(out) > room:
            break
        out = older + out
    return out


def checked_resume(cfg, resume: dict | None) -> dict | None:
    """The state the site sends back: only ids this model knows, not longer than allowed."""
    if not resume:
        return None
    stream = resume.get("stream")
    if not isinstance(stream, list) or not 0 < len(stream) <= MAX_STATE or not all(isinstance(t, int) and 0 <= t < cfg.vocab_size for t in stream):
        raise ValueError("bad resume state")
    return {"stream": stream, "result": str(resume.get("result", ""))[:4000], "ok": bool(resume.get("ok", True))}


class H(BaseHTTPRequestHandler):
    server_version = "qalam-serve"

    def log_message(self, *a) -> None:  # noqa: D401 - quiet
        pass

    def _send(self, code: int, obj: dict) -> None:
        b = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("content-type", "application/json; charset=utf-8")
        self.send_header("content-length", str(len(b)))
        self.send_header("cache-control", "no-store")
        self.end_headers()
        self.wfile.write(b)

    def _authed(self) -> bool:
        key = expected_key()
        sch, _, sup = self.headers.get("authorization", "").partition(" ")
        return bool(key) and sch.lower() == "bearer" and hmac.compare_digest(sup.strip(), key)

    def do_GET(self) -> None:  # noqa: N802
        if self.path.split("?")[0] in ("/health", "/"):
            return self._send(200, ENGINE.health())
        if self.path.split("?")[0] == "/memory":
            if not self._authed():
                return self._send(401, {"ok": False, "error": "unauthorized"})
            from urllib.parse import parse_qs, urlsplit  # noqa: PLC0415
            user = (parse_qs(urlsplit(self.path).query).get("user") or [""])[0][:80]
            return self._send(200 if user else 400, ENGINE.remembers(user) if user else {"ok": False, "error": "no user"})
        if self.path.split("?")[0] == "/learned":        # its own lessons and reading, for its training round (the bearer key only)
            if not self._authed():
                return self._send(401, {"ok": False, "error": "unauthorized"})
            return self._send(200, {"ok": True, **ENGINE.memory.export()})
        self._send(404, {"ok": False, "error": "not found"})

    def do_POST(self) -> None:  # noqa: N802
        if self.path.split("?")[0] not in ("/chat", "/forget"):
            return self._send(404, {"ok": False, "error": "not found"})
        if not expected_key():
            return self._send(503, {"ok": False, "error": "no key configured on this host"})
        if not self._authed():
            return self._send(401, {"ok": False, "error": "unauthorized"})
        try:
            n = int(self.headers.get("content-length", "0"))
            body = json.loads(self.rfile.read(min(n, 4_000_000 if n > 65536 else 65536)).decode("utf-8") or "{}")
        except Exception:  # noqa: BLE001
            return self._send(400, {"ok": False, "error": "bad json"})
        if self.path.split("?")[0] == "/forget":
            user = str(body.get("user", ""))[:80]
            return self._send(200 if user else 400, ENGINE.forget(user) if user else {"ok": False, "error": "no user"})
        text = str(body.get("text", ""))[:4000]
        if not text.strip():
            return self._send(400, {"ok": False, "error": "empty"})
        max_new = max(1, min(int(body.get("max_new", 80) or 80), MAX_NEW_CAP))
        temperature = max(0.0, min(float(body.get("temperature", 0.7)), 2.0))
        top_p = max(0.05, min(float(body.get("top_p", 0.9)), 1.0))
        seed = int(body["seed"]) if isinstance(body.get("seed"), int) else None
        r = ENGINE.chat(text, max_new, temperature, top_p, seed, body.get("history") if isinstance(body.get("history"), list) else None,
                        body.get("tools") if isinstance(body.get("tools"), list) else None, body.get("resume") if isinstance(body.get("resume"), dict) else None,
                        body.get("image") if isinstance(body.get("image"), str) else None,
                        body.get("audio") if isinstance(body.get("audio"), str) else None, str(body.get("user", ""))[:80], body.get("owner") is True)
        self._send(200 if r.get("ok") else int(r.get("status", 500)), r)


def _janitor() -> None:
    while True:                                 # frees the model's memory after a quiet period; examines newly published weights
        time.sleep(60)
        try:
            ENGINE.refresh_library()
            ENGINE.examine_published()
            ENGINE.run_due()
            ENGINE.drop_if_idle()
        except Exception:  # noqa: BLE001
            pass

class _ReuseThreadingHTTPServer(ThreadingHTTPServer):
   allow_reuse_address = True
  
def main() -> int:
    ENGINE.examines = os.environ.get("QALAM_SELF_EXAM", "1") != "0"
    threading.Thread(target=_janitor, daemon=True).start()
    srv = _ReuseThreadingHTTPServer(("0.0.0.0", PORT), H)
    print(f"qalam-serve on :{PORT} (lazy; state {STATE})", flush=True)
    srv.serve_forever()
    return 0


if __name__ == "__main__":
    sys.exit(main())
