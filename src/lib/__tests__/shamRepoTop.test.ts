import { repoTop } from "@/lib/shamExec";

describe("listing a large repository", () => {
  it("gives the root: folders with counts and the root files, not thousands of lines", () => {
    const paths = ["README.md", "package.json", ...Array.from({ length: 4000 }, (_, i) => `src/f${i}.ts`), "docs/a.md"];
    const out = repoTop(paths);
    expect(out).toContain("src/ (4000), docs/ (1)");
    expect(out).toContain("root files: README.md, package.json");
    expect(out.length).toBeLessThan(400);
  });
});
