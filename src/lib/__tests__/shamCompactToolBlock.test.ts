import { readFileSync } from "node:fs";
import { join } from "node:path";
import { shamCompactToolBlock } from "@/lib/shamTools";

it("the site sends Sham 1 the very block its tool training shows", () => {
  const pinned = readFileSync(join(__dirname, "../../../ai-system/colab/sham_small/fixtures/compact_tool_block.txt"), "utf8");
  expect(shamCompactToolBlock(["web_search", "computer_run"])).toBe(pinned);
});
