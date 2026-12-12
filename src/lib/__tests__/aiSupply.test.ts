import { parseSupply, DEFAULT_SUPPLY, AI_PROJECTS } from "@/lib/aiSupply";

describe("aiSupply.parseSupply", () => {
  it("empty / malformed input gives the default: every project on, Groq first", () => {
    for (const raw of [undefined, null, "", "not json", "[]", "null"]) {
      expect(parseSupply(raw as any)).toEqual(DEFAULT_SUPPLY);
    }
    expect(DEFAULT_SUPPLY.engine).toBe("groq_first");
    expect(AI_PROJECTS.every((p) => DEFAULT_SUPPLY.projects[p])).toBe(true);
  });
  it("keeps a project the owner switched off and leaves the others on", () => {
    const s = parseSupply(JSON.stringify({ projects: { match: false }, engine: "sham_only" }));
    expect(s.projects).toEqual({ match: false, ads: true, media: true, store: true, tools: true, hub: true, faq: true });
    expect(s.engine).toBe("sham_only");
  });
  it("an unknown engine or a non-boolean switch is ignored", () => {
    const s = parseSupply(JSON.stringify({ projects: { ads: "no", store: 0 }, engine: "gpt" }));
    expect(s).toEqual(DEFAULT_SUPPLY);
  });
});
