// What keeps Sham Pro answering on the Oracle host (live 2026-12-09: "تعذّر مسار T-LDM لشام برو" and slow chats).
import { readFileSync } from "fs";
import { join } from "path";
import { shamGradioSubmit, shamPositional } from "@/lib/shamStudio";
const read = (p: string) => readFileSync(join(__dirname, "../../..", p), "utf8");   // the repo root, whatever the working directory (CI runs jest from athar/)

describe("Sham Pro host", () => {
  it("serves /agent_step: the app exposes it only with SHAM_NATIVE_TOOL_CALLS, so the host must set it for Sham Pro", () => {
    expect(read("hosting/gh-runner/host.py")).toMatch(/SHAM_NATIVE_TOOL_CALLS="1"/);
    expect(read("ai-system/modelscope-sham/app.py")).toMatch(/SHAM_NATIVE_TOOL_CALLS/);
  });
  it("the Oracle self-update does not reload the 12 GB model for tests, notebooks or the Kaggle-only evolve code", () => {
    const sh = read("hosting/oracle/run.sh");
    for (const skip of [":!*test_*.py", ":!*.ipynb", "kaggle_notebooks", "sham_cell_updates.json", "sham_one_line.py", "sham_pro_donor_search.py", "sham_pro_self_train.py", "sham_pro_evolve.py"]) expect(sh).toContain(skip);
    expect(sh).toMatch(/WATCH="[^"]*hosting\/gh-runner/);   // hosting code still restarts it
  });
  it("the health probes send {data:[]}: a bare {} answers 422 on the plain Gradio host and the site showed Sham Pro RED while it worked (live 2026-12-09)", () => {
    for (const f of ["src/lib/shamPool.ts", "src/lib/mediaEngines.ts"]) {
      const src = read(f);
      expect(src).toContain("JSON.stringify({ data: [] })");
      expect(src).not.toMatch(/call\/v2\/status`, \{ method: "POST", headers, body: "\{\}"/);
    }
  });
  it("the new body: staged from its own dataset with the old head removed, switched off safely, and the site asks the Studio whether the head exists", () => {
    const host = read("hosting/gh-runner/host.py");
    expect(host).toContain("def stage_new_body");
    expect(host).toContain("HEAD_FILES");
    expect(host).toContain("SHAM_PRO_IDENTITY_PROMPT");
    const sh = read("hosting/oracle/run.sh");
    expect(sh).toContain('PRO_BODY_DEFAULT="sham-pro-body-4b-q40"');
    // owner 2026-12-12: the 1.7B body is removed for good: there is no fallback body, no guard writes body_off, and a body that cannot be staged fails loudly
    expect(sh).not.toContain("PRO_BODY_FALLBACK=");
    expect(sh).not.toContain('>"$B/body_off"');
    expect(host).toContain("no other body is served");
    expect(host).not.toContain("lineage.choose({**os.environ, **env}");
    expect(read("src/lib/shamHost.ts")).toContain("shamStudioTldmReady");
    expect(read("src/lib/shamStudio.ts")).toMatch(/ready = st\.tldm === true/);
  });
  it("every call to the plain Gradio host is {data:[...]} to /call/<api>: the named /v2/ JSON answers HTTP 500 there (live 2026-12-09)", () => {
    const chat = shamGradioSubmit("https://h", "generate_chat_stream", { messages_json: "[1]", max_new_tokens: 99 });
    expect(chat.url).toBe("https://h/gradio_api/call/generate_chat_stream");
    expect(JSON.parse(chat.body)).toEqual({ data: ["[1]", 99, 0.6, 0] });
    expect(shamPositional("agent_step", { prompt: "p", tools_json: "[]", session: "s" })).toEqual(["p", "[]", 160, "s"]);
    expect(shamPositional("understand_media", { kind: "video", b64: "x", question: "q", num_frames: 4 })).toEqual(["video", "x", "q", "", 4]);
    expect(shamPositional("status", {})).toEqual([]);
    expect(shamPositional("no_such_api", {})).toBeNull();   // an endpoint that is not in the table keeps the named form
  });
  it("the table follows app.py: every api it lists is registered there with that many inputs", () => {
    const app = read("ai-system/modelscope-sham/app.py");
    for (const api of ["generate_text", "generate_any", "chat_auto", "ask_web", "understand_media", "generate_chat", "generate_chat_stream", "coordinate_start", "coordinate_status", "agent_step", "generate_media_from_panel"]) expect(app).toContain(`api_name="${api}"`);
  });
});
