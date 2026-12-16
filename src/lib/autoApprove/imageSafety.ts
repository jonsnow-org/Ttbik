/**
 * Free, CPU-only image checks for the automatic reviews (owner 2026-12-17). No paid API and no external service:
 *   - NSFW: NSFWJS MobileNetV2 (MIT, model bundled in the npm package), ~1 s per image on one CPU core.
 *   - Faces: BlazeFace (Apache-2.0, vendored in blazefaceModel.ts), ~0.2 s, used for the "verified" badge selfie.
 * Images are decoded and resized with sharp (already a dependency). The models load once per server instance.
 * The pure verdict functions (nsfwVerdict, faceVerdict) are unit-tested; the model calls are exercised by the e2e script.
 */
export type NsfwScores = { Porn: number; Hentai: number; Sexy: number; Neutral: number; Drawing: number };
export type ImageVerdict = { ok: boolean; reasons: string[]; scores?: NsfwScores };
export type FaceBox = { prob: number; areaRatio: number };

/** Thresholds: strict for a marriage/dating bot (sexy photos rejected), lenient "public" for media posts and ads. */
export function nsfwVerdict(s: NsfwScores, mode: "strict" | "public" = "strict"): ImageVerdict {
  const reasons: string[] = [];
  if (s.Porn >= 0.4 || s.Hentai >= 0.5 || s.Porn + s.Hentai >= 0.55) reasons.push("صورة إباحية أو جنسية");
  else if (mode === "strict" && (s.Sexy >= 0.6 || s.Sexy + s.Porn >= 0.7)) reasons.push("صورة غير محتشمة");
  else if (mode === "public" && s.Sexy >= 0.85) reasons.push("صورة غير محتشمة");
  return { ok: reasons.length === 0, reasons, scores: s };
}

/** The badge selfie must show exactly one clear face, big enough to be a real selfie. */
export function faceVerdict(faces: FaceBox[]): { ok: boolean; reasons: string[] } {
  const clear = faces.filter((f) => f.prob >= 0.9);
  if (clear.length === 0) return { ok: false, reasons: ["لم يظهر وجه واضح في الصورة: التقط صورة سيلفي حديثة لوجهك بإضاءة جيدة"] };
  if (clear.length > 1) return { ok: false, reasons: ["في الصورة أكثر من وجه: يجب أن تكون صورة سيلفي لك وحدك"] };
  if (clear[0].areaRatio < 0.03) return { ok: false, reasons: ["الوجه صغير جداً في الصورة: قرّب الكاميرا من وجهك"] };
  return { ok: true, reasons: [] };
}

type Tf = typeof import("@tensorflow/tfjs");
const g = globalThis as unknown as { __autoTf?: Promise<Tf>; __autoNsfw?: Promise<any>; __autoFace?: Promise<any> };

async function tf(): Promise<Tf> {
  if (!g.__autoTf) {
    g.__autoTf = (async () => {
      const t = await import("@tensorflow/tfjs");
      await t.setBackend("cpu");
      await t.ready();
      return t;
    })().catch((e) => { g.__autoTf = undefined; throw e; });
  }
  return g.__autoTf;
}

async function nsfwModel(): Promise<any> {
  if (!g.__autoNsfw) {
    g.__autoNsfw = (async () => {
      await tf();
      // nsfwjs/core + our vendored MobileNetV2 (the package's default entry bundles every model as browserify UMD files).
      const nsfw = await import("nsfwjs/core");
      return nsfw.load("MobileNetV2", {
        modelDefinitions: [{
          name: "MobileNetV2",
          numOfWeightBundles: 1,
          modelJson: () => import("./nsfwModelJson"),
          weightBundles: [() => import("./nsfwWeights")],
        }],
      });
    })().catch((e) => { g.__autoNsfw = undefined; throw e; });
  }
  return g.__autoNsfw;
}

async function faceModel(): Promise<any> {
  if (!g.__autoFace) {
    g.__autoFace = (async () => {
      const t = await tf();
      const [{ load }, m] = await Promise.all([import("@tensorflow-models/blazeface"), import("./blazefaceModel")]);
      const bin = Buffer.from(m.BLAZEFACE_WEIGHTS_B64, "base64");
      const weightData = bin.buffer.slice(bin.byteOffset, bin.byteOffset + bin.byteLength);
      const handler = t.io.fromMemory({ modelTopology: m.BLAZEFACE_TOPOLOGY, weightSpecs: m.BLAZEFACE_WEIGHT_SPECS, weightData });
      return load({ modelUrl: handler as any, maxFaces: 5 });
    })().catch((e) => { g.__autoFace = undefined; throw e; });
  }
  return g.__autoFace;
}

/** Decode any image (jpeg/png/webp/gif first frame) to an RGB tensor of at most `size` px on the long side. */
async function toTensor(buf: Buffer, size: number) {
  const t = await tf();
  const sharp = (await import("sharp")).default;
  const { data, info } = await sharp(buf, { failOn: "none" }).rotate().resize(size, size, { fit: "inside", withoutEnlargement: false }).removeAlpha().raw().toBuffer({ resolveWithObject: true });
  return { t, x: t.tensor3d(new Uint8Array(data), [info.height, info.width, 3], "int32"), width: info.width, height: info.height };
}

export async function nsfwScores(buf: Buffer): Promise<NsfwScores> {
  const model = await nsfwModel();
  const { x } = await toTensor(buf, 299);
  try {
    const preds: { className: keyof NsfwScores; probability: number }[] = await model.classify(x);
    const s: NsfwScores = { Porn: 0, Hentai: 0, Sexy: 0, Neutral: 0, Drawing: 0 };
    for (const p of preds) s[p.className] = p.probability;
    return s;
  } finally { x.dispose(); }
}

export async function detectFaces(buf: Buffer): Promise<FaceBox[]> {
  const model = await faceModel();
  const { x, width, height } = await toTensor(buf, 512);
  try {
    const preds: any[] = await model.estimateFaces(x, false);
    return preds.map((p) => {
      const [x1, y1] = p.topLeft as [number, number];
      const [x2, y2] = p.bottomRight as [number, number];
      const prob = Array.isArray(p.probability) ? Number(p.probability[0]) : Number(p.probability);
      return { prob, areaRatio: Math.max(0, (x2 - x1) * (y2 - y1)) / (width * height) };
    });
  } finally { x.dispose(); }
}

/** One call for the bots: NSFW (+ faces when asked). Throws only on a real fault (download/decoding/model), which callers retry. */
export async function checkImage(buf: Buffer, opts: { mode?: "strict" | "public"; requireSelfie?: boolean } = {}): Promise<ImageVerdict & { faces?: FaceBox[] }> {
  const scores = await nsfwScores(buf);
  const v = nsfwVerdict(scores, opts.mode || "strict");
  if (!opts.requireSelfie) return v;
  const faces = await detectFaces(buf);
  const f = faceVerdict(faces);
  return { ok: v.ok && f.ok, reasons: [...v.reasons, ...f.reasons], scores, faces };
}

/** Telegram file by file_id -> bytes (bot token stays on the server; the URL is never logged). */
export async function downloadTelegramFile(token: string, fileId: string, maxBytes = 8 * 1024 * 1024): Promise<Buffer> {
  const meta = await fetch(`https://api.telegram.org/bot${token}/getFile?file_id=${encodeURIComponent(fileId)}`, { signal: AbortSignal.timeout(10000) }).then((r) => r.json()).catch(() => null);
  const path = meta?.ok ? String(meta.result?.file_path || "") : "";
  if (!path) throw new Error("telegram getFile failed");
  if (Number(meta.result?.file_size || 0) > maxBytes) throw new Error("file too large");
  const res = await fetch(`https://api.telegram.org/file/bot${token}/${path}`, { signal: AbortSignal.timeout(15000) });
  if (!res.ok) throw new Error(`telegram file download ${res.status}`);
  const buf = Buffer.from(await res.arrayBuffer());
  if (buf.length > maxBytes) throw new Error("file too large");
  return buf;
}

/** Remote image (thumbnails, banners) -> bytes, small and with a short timeout. */
export async function downloadImage(url: string, maxBytes = 6 * 1024 * 1024): Promise<Buffer> {
  if (!/^https?:\/\//i.test(url)) throw new Error("not an http url");
  const res = await fetch(url, { signal: AbortSignal.timeout(8000), headers: { accept: "image/*" } });
  if (!res.ok) throw new Error(`image download ${res.status}`);
  const buf = Buffer.from(await res.arrayBuffer());
  if (buf.length > maxBytes) throw new Error("image too large");
  return buf;
}

/** Retries a transient fault a few times inside the request (the cron sweep covers anything still failing). */
export async function withRetry<T>(fn: () => Promise<T>, tries = 3, delayMs = 400): Promise<T> {
  let last: unknown;
  for (let i = 0; i < tries; i++) {
    try { return await fn(); } catch (e) { last = e; if (i < tries - 1) await new Promise((r) => setTimeout(r, delayMs * (i + 1))); }
  }
  throw last;
}
