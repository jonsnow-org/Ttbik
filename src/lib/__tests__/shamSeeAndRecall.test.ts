// Sham Pro's own vision tools (view_image, view_video) and its search of earlier conversations (conversation_search).
import { shamRunTool, shamTools, shamNeedsOk } from "@/lib/shamExec";
import { shamVariant } from "@/lib/shamStudio";
import * as T from "@/lib/coderThreads";
import { pgDb } from "./pgDb";

const call = (name: string, args: object) => ({ id: "1", type: "function", function: { name, arguments: JSON.stringify(args) } }) as never;

describe("Sham Pro sees pictures and videos and recalls earlier chats", () => {
  const db: any = pgDb();
  const OWNER = 880001;
  const ctx = () => ({ chatId: OWNER, db, githubToken: null, chatKey: "sham:880001", runId: "sham-880001", modelId: "sham_v2", owner: false }) as never;
  const run = (name: string, args: object) => shamVariant.run("v2", () => shamRunTool(call(name, args), ctx(), false));
  beforeEach(async () => {
    process.env.CODER_TOKEN_KEY = process.env.CODER_TOKEN_KEY || "test-key";
    await T.createThread(OWNER, { title: "إعداد الخادم", messages: [{ role: "user", content: "نشرنا البوت على خادم أوراكل أمس" }, { role: "assistant", content: "تم" }] as any }, db);
    await T.createThread(880002, { title: "someone else", messages: [{ role: "user", content: "secret deploy server for another user" }] as any }, db);
  });
  it("the three tools are always listed and none waits for a tap", () => {
    for (const n of ["conversation_search", "view_image", "view_video"]) {
      expect(shamTools(false).some((t) => t.function.name === n)).toBe(true);
      expect(shamNeedsOk(call(n, {}))).toBe(false);
    }
  });
  it("conversation_search finds this user's earlier chat and never another user's", async () => {
    const out = await run("conversation_search", { query: "which server did we deploy to?" });
    expect(out).toMatch(/أوراكل/);
    expect(out).not.toMatch(/another user/);
  });
  it("view_image needs a url or a path; view_video needs a file that exists", async () => {
    expect(await run("view_image", {})).toMatch(/give a url or a path/);
    expect(await run("view_video", { path: "" })).toMatch(/^error/);
  });
});
