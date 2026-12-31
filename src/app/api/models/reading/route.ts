import { NextRequest, NextResponse } from "next/server";
import { lessonsOf } from "@/lib/modelLessons";
import { LEARNING_MODELS, readingOf } from "@/lib/modelReading";

export const dynamic = "force-dynamic";

/** A model's own public reading, for its training job (the scheduled workflows hold CRON_SECRET). */
export async function GET(req: NextRequest) {
  if (!process.env.CRON_SECRET || req.headers.get("authorization") !== `Bearer ${process.env.CRON_SECRET}`) return NextResponse.json({ error: "unauthorized" }, { status: 401 });
  const model = req.nextUrl.searchParams.get("model") || "";
  if (!LEARNING_MODELS.has(model)) return NextResponse.json({ error: "unknown model" }, { status: 400 });
  if (req.nextUrl.searchParams.get("media") === "1") return NextResponse.json({ model, lessons: await lessonsOf(model) }); // what it was taught from pictures and sounds
  return NextResponse.json({ model, texts: await readingOf(model) });
}
