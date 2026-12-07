import { endpointPhase } from "@/lib/modelEndpoints";

/** What to tell the user when a Sham model has no usable address. It names the model that was asked and the real state: «starting» when the host is booting (a restart of the
 *  Oracle host takes about 3 minutes), otherwise «not available». It is never the legacy-Nova notice (that one belongs to the paid legacy Nova backend only), and no other model answers. */
export async function shamUnavailableText(variant: "v1" | "v2" | undefined): Promise<string> {
  const name = variant === "v2" ? "شام برو" : "شام";
  const phase = await endpointPhase(variant === "v2" ? "shampro" : "sham1").catch(() => null);
  if (phase && /^(booting|unreachable)/.test(phase)) return `${name} يُقلع الآن (يستغرق نحو 3 دقائق بعد كل تحديث). أعد إرسال رسالتك بعد قليل. لم يُستخدم أي نموذج آخر.`;
  return `${name} غير متاح الآن. لم يُستخدم أي نموذج آخر؛ أعد المحاولة بعد قليل.`;
}
