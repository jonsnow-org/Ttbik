// Shared by the owner panel's model sections and Training tab: types of the `owner_training` answer and the few words they print. UI only; every number comes from the server.
import type { Census, Item, ModelId, Platform } from "@/lib/trainingCensus";
import type { SelfTrainView } from "@/lib/selfTrainStatus";

export type Overview = {
  census: Census;
  selfTrain: { nova: SelfTrainView; sham_pro: SelfTrainView };
  gpu: { shamHours: number; leftHours: number; quotaHours: number; nextReset: string; rule: string } | null;
  monitor: { at: string; conclusion: string } | null;
  logsReadable: boolean;
};

export const PLATFORM_LABEL: Record<Platform, { ar: string; en: string; role: { ar: string; en: string } }> = {
  modelscope_ai: { ar: "ModelScope الدولية", en: "ModelScope international", role: { ar: "للخدمة؛ تدريب استثناءً", en: "serving; training only by exception" } },
  modelscope_cn: { ar: "ModelScope الصينية", en: "ModelScope China", role: { ar: "للتدريب", en: "training" } },
  kaggle: { ar: "Kaggle", en: "Kaggle", role: { ar: "دفاتر (شام 1 أساساً)", en: "notebooks (mainly Sham 1)" } },
  github: { ar: "مشغّلات GitHub", en: "GitHub runners", role: { ar: "سير عمل مجدول", en: "scheduled workflows" } },
  other: { ar: "منصات أخرى (Lightning / Modal)", en: "Other (Lightning / Modal)", role: { ar: "عند الطلب", en: "on demand" } },
};
export const MODEL_LABEL: Record<ModelId, { ar: string; en: string }> = {
  nova: { ar: "نوفا", en: "Nova" }, sham_pro: { ar: "شام برو", en: "Sham Pro" }, sham1: { ar: "شام 1", en: "Sham 1" }, shared: { ar: "مشترك", en: "Shared" },
};
export const HEALTH_ICON = { working: "✅", stalled: "⚠️", stopped: "⏹" } as const;
export const healthWord = (h: Item["health"], ar: boolean) => (ar ? { working: "يعمل", stalled: "متعثر", stopped: "متوقف" } : { working: "working", stalled: "stalled", stopped: "stopped" })[h];
export const counts = (c: { working: number; stalled: number; stopped: number }, ar: boolean) => `✅ ${c.working} ${healthWord("working", ar)} · ⚠️ ${c.stalled} ${healthWord("stalled", ar)} · ⏹ ${c.stopped} ${healthWord("stopped", ar)}`;
export const when = (v: string | number | null | undefined, ar: boolean) => {
  if (v == null) return "—";
  const d = new Date(typeof v === "number" ? v * 1000 : v);
  return Number.isNaN(d.getTime()) ? "—" : new Intl.DateTimeFormat(ar ? "ar-SY" : "en-GB", { timeZone: "Europe/Istanbul", day: "numeric", month: "short", hour: "numeric", minute: "2-digit", hour12: true }).format(d) + " TRT";
};
