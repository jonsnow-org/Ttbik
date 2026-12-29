import { readFileSync } from "fs";
import { join } from "path";
import { shamPositional } from "@/lib/shamStudio";

// A named body the hosts cannot read answers HTTP 500 (live 2026-12-29: chat_memory). Every Studio call this module makes must have its inputs listed.
it("every shamCall endpoint is sent positionally", () => {
  const source = readFileSync(join(__dirname, "..", "shamStudio.ts"), "utf8");
  const called = new Set(Array.from(source.matchAll(/shamCall\(\s*"(\w+)"/g), (m) => m[1]));
  expect(called.size).toBeGreaterThan(5);
  expect(Array.from(called).filter((api) => api !== "generate_tldm" && shamPositional(api, {}) === null)).toEqual([]);   // generate_tldm has its own list (shamTldmData)
});
