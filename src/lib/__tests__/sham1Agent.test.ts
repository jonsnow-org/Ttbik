import { SHAM1_CORE_TOOLS, agentToolsFor, sham1AgentOn } from "@/lib/shamTools";
import { shamToolDefs } from "@/lib/shamAgent";
import { shamVariant } from "@/lib/shamStudio";

describe("Sham 1 as an agent", () => {
  it("is off unless switched on", () => {
    delete process.env.SHAM1_AGENT;
    expect(sham1AgentOn()).toBe(false);
  });

  it("is offered a small set of real tools; Sham Pro keeps them all", () => {
    const all = shamVariant.run("v1", () => shamToolDefs(true));
    const mine = agentToolsFor("v1", all).map((t) => t.function.name);
    expect(mine.sort()).toEqual([...SHAM1_CORE_TOOLS].sort());
    expect(agentToolsFor("v2", all)).toHaveLength(all.length);
  });
});
