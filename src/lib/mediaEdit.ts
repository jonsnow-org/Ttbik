// Qalam's media editor on the user's computer: its own tool call (image_edit / av_edit, the names and ops of qalam/fileops.py it trains on) becomes ONE command there.
const PIL = `
import json,sys
from PIL import Image,ImageDraw,ImageFilter,ImageOps
a=json.loads(sys.argv[1]); im=Image.open(a["path"])
for o in a["ops"]:
    k=o["op"]
    if k=="resize":
        w=int(o["width"]); h=int(o.get("height") or max(1,round(im.height*w/im.width))); assert 0<w<=8000 and 0<h<=8000; im=im.resize((w,h))
    elif k=="crop": im=im.crop(tuple(int(v) for v in o["box"]))
    elif k=="rotate": im=im.rotate(float(o["degrees"]),expand=True)
    elif k=="convert": im=im.convert(o["mode"])
    elif k=="flip": im=ImageOps.mirror(im) if o.get("axis","x")=="x" else ImageOps.flip(im)
    elif k=="filter": im={"blur":lambda i:i.filter(ImageFilter.GaussianBlur(2)),"sharpen":lambda i:i.filter(ImageFilter.SHARPEN),"grayscale":ImageOps.grayscale,"contour":lambda i:i.filter(ImageFilter.CONTOUR)}[o["name"]](im)
    elif k=="text": ImageDraw.Draw(im).text(tuple(o["xy"]),str(o["text"]),fill=o.get("color","white"))
    else: sys.exit("unknown op "+str(k))
out=a["out"]
if out.lower().endswith((".jpg",".jpeg")) and im.mode in ("RGBA","P"): im=im.convert("RGB")
im.save(out); print("wrote %s (%dx%d)"%(out,im.width,im.height))
`;

const quote = (s: string): string => `'${s.replace(/'/g, `'\\''`)}'`;

function inside(path: unknown): string {
  const p = String(path || "").trim().replace(/^(\.\/)+/, "");
  if (!p || p.startsWith("/") || p.startsWith("-") || p.split("/").includes("..")) throw new Error("the path must be a file inside the workspace");
  return p;
}

export function mediaEditCommand(name: "image_edit" | "av_edit", args: Record<string, unknown>): string {
  const path = inside(args.path);
  const out = args.out ? inside(args.out) : path;
  const ops = args.ops as Record<string, unknown>[];
  if (!Array.isArray(ops) || !ops.length || ops.length > 8 || !ops.every((o) => o && typeof o === "object" && o.op)) throw new Error("ops must be a list of {op: ...}");
  if (name === "image_edit") {
    // the program goes in on standard input, the call as one quoted argument: nothing of the model's text is ever run as code
    return `python3 - ${quote(JSON.stringify({ path, out, ops }))} <<'QALAM_EDIT'\n${PIL.trim()}\nQALAM_EDIT`;
  }
  if (out === path) throw new Error("av_edit needs out: another file");
  const before: string[] = [], after: string[] = [], vf: string[] = [], af: string[] = [];
  const num = (v: unknown): number => { const n = Number(v); if (!Number.isFinite(n)) throw new Error("a number is needed"); return n; };
  for (const o of ops) {
    if (o.op === "trim") { before.push("-ss", String(num(o.start ?? 0))); after.push("-t", String(num(o.seconds))); }
    else if (o.op === "scale") vf.push(`scale=${Math.trunc(num(o.width))}:-2`);
    else if (o.op === "extract_audio") after.push("-vn");
    else if (o.op === "mute") after.push("-an");
    else if (o.op === "speed") { const f = num(o.factor); if (f < 0.5 || f > 2) throw new Error("speed factor must be between 0.5 and 2"); vf.push(`setpts=${1 / f}*PTS`); af.push(`atempo=${f}`); }
    else if (o.op === "volume") af.push(`volume=${num(o.factor)}`);
    else throw new Error(`unknown op ${String(o.op)}`);
  }
  const argv = ["ffmpeg", "-y", "-v", "error", ...before, "-i", path, ...after, ...(vf.length ? ["-vf", vf.join(",")] : []), ...(af.length ? ["-af", af.join(",")] : []), out];
  return `${argv.map(quote).join(" ")} && echo ${quote(`wrote ${out}`)}`;
}

/** Qalam's own words for a tool (the registry it trains on) → what the site's tools read. */
export function qalamToSite(name: string, args: Record<string, unknown>): { name: string; args: Record<string, unknown> } {
  const a = { ...args };
  if (name === "connector_api") return { name, args: { service: a.server ?? a.service, method: a.method, path: a.path ?? a.tool, body: a.arguments ?? a.body } };
  if (name === "computer_read") {
    if (a.start !== undefined) { a.start_line = a.start; delete a.start; }
    if (a.lines !== undefined) { a.max_lines = a.lines; delete a.lines; }
  }
  if (name === "browser") {
    if (a.action === "read") a.action = "look";
    else if (a.action === "screenshot") { a.action = "look"; a.screenshot = true; }
    else if (a.action === "close") a.action = "close_tab";
  }
  if (name === "memory_save" && a.kind === undefined) { a.kind = Array.isArray(a.tags) && a.tags.includes("preference") ? "preference" : "fact"; delete a.tags; }
  if (name === "image_edit" || name === "av_edit") return { name: "computer_run", args: { command: mediaEditCommand(name, a) } };
  return { name, args: a };
}
