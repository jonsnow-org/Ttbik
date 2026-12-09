// What keeps Sham Pro answering on the Oracle host (live 2026-12-09: "تعذّر مسار T-LDM لشام برو" and slow chats).
import { readFileSync } from "fs";
import { join } from "path";
const read = (p: string) => readFileSync(join(process.cwd(), p), "utf8");

describe("Sham Pro host", () => {
  it("serves /agent_step: the app exposes it only with SHAM_NATIVE_TOOL_CALLS, so the host must set it for Sham Pro", () => {
    expect(read("hosting/gh-runner/host.py")).toMatch(/SHAM_NATIVE_TOOL_CALLS="1"/);
    expect(read("ai-system/modelscope-sham/app.py")).toMatch(/SHAM_NATIVE_TOOL_CALLS/);
  });
  it("the Oracle self-update does not reload the 12 GB model for tests, notebooks or the Kaggle-only evolve code", () => {
    const sh = read("hosting/oracle/run.sh");
    for (const skip of [":!*test_*.py", ":!*.ipynb", "kaggle_notebooks", "sham_cell_updates.json", "sham_pro_donor_search.py", "sham_pro_self_train.py", "sham_pro_evolve.py"]) expect(sh).toContain(skip);
    expect(sh).toMatch(/WATCH="[^"]*hosting\/gh-runner/);   // hosting code still restarts it
  });
});
