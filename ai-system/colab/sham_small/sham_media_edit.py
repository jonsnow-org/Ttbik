"""Sham 1's media editor: the model writes image_edit / av_edit, this turns the call into ONE command run on its own computer.
ops for a picture: resize{width,height?} | crop{box} | rotate{degrees} | flip{axis} | filter{name: blur|sharpen|grayscale} | text{text,xy}
ops for sound / video: trim{start,seconds} | scale{width} | extract_audio | mute | speed{factor} | volume{factor}"""
from __future__ import annotations

import json
import posixpath
import shlex

NAMES = ("image_edit", "av_edit")

_PIL = r'''
import json,sys
from PIL import Image,ImageDraw,ImageFilter,ImageOps
a=json.loads(sys.argv[1]); im=Image.open(a["path"])
for o in a["ops"]:
    k=o["op"]
    if k=="resize":
        w=int(o["width"]); h=int(o.get("height") or max(1,round(im.height*w/im.width))); assert 0<w<=8000 and 0<h<=8000; im=im.resize((w,h))
    elif k=="crop": im=im.crop(tuple(int(v) for v in o["box"]))
    elif k=="rotate": im=im.rotate(float(o["degrees"]),expand=True)
    elif k=="flip": im=ImageOps.mirror(im) if o.get("axis","x")=="x" else ImageOps.flip(im)
    elif k=="filter": im={"blur":lambda i:i.filter(ImageFilter.GaussianBlur(2)),"sharpen":lambda i:i.filter(ImageFilter.SHARPEN),"grayscale":ImageOps.grayscale}[o["name"]](im)
    elif k=="text": ImageDraw.Draw(im).text(tuple(o["xy"]),str(o["text"]),fill=o.get("color","white"))
    else: sys.exit("unknown op "+str(k))
out=a["out"]
if out.lower().endswith((".jpg",".jpeg")) and im.mode in ("RGBA","P"): im=im.convert("RGB")
im.save(out); print("wrote %s (%dx%d)"%(out,im.width,im.height))
'''


def _inside(path: str) -> str:
    p = posixpath.normpath(str(path or "").strip())
    if not p or p in (".", "..") or p.startswith(("/", "../", "-")):
        raise ValueError("the path must be a file inside the workspace")
    return p


def command(name: str, args: dict) -> str:
    """The shell command for this call; ValueError says what is wrong with it."""
    path = _inside(args.get("path"))
    out = _inside(args.get("out") or path)
    ops = args.get("ops")
    if not isinstance(ops, list) or not ops or len(ops) > 8 or not all(isinstance(o, dict) and o.get("op") for o in ops):
        raise ValueError("ops must be a list of {op: ...}")
    if name == "image_edit":
        # the program goes in on standard input, the call as one quoted argument: nothing of the model's text is ever run as code
        data = shlex.quote(json.dumps({"path": path, "out": out, "ops": ops}, ensure_ascii=False))
        return f"python3 - {data} <<'SHAM_EDIT'\n{_PIL.strip()}\nSHAM_EDIT"
    if name != "av_edit":
        raise ValueError("unknown editor")
    if out == path:
        raise ValueError("av_edit needs out: another file")
    before, after, vf, af = [], [], [], []
    for o in ops:
        k = o["op"]
        if k == "trim":
            before += ["-ss", str(float(o.get("start", 0)))]
            after += ["-t", str(float(o["seconds"]))]
        elif k == "scale":
            vf.append(f"scale={int(o['width'])}:-2")
        elif k == "extract_audio":
            after.append("-vn")
        elif k == "mute":
            after.append("-an")
        elif k == "speed":
            f = float(o["factor"])
            if not 0.5 <= f <= 2:
                raise ValueError("speed factor must be between 0.5 and 2")
            vf.append(f"setpts={1 / f}*PTS")
            af.append(f"atempo={f}")
        elif k == "volume":
            af.append(f"volume={float(o['factor'])}")
        else:
            raise ValueError(f"unknown op {k}")
    argv = ["ffmpeg", "-y", "-v", "error", *before, "-i", path, *after]
    if vf:
        argv += ["-vf", ",".join(vf)]
    if af:
        argv += ["-af", ",".join(af)]
    return " ".join(shlex.quote(a) for a in [*argv, out]) + " && echo " + shlex.quote(f"wrote {out}")
