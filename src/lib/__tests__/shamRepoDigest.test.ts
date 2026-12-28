import { repoBriefTurn, scanDigest } from "@/lib/shamRepoBrief";

const scan = `{"full_name":"o/r","language":"TypeScript"}

folders: .github, .openhands, ai-agent, ai-system, athar, docs, prisma, public, src
root files: README.md, package.json

=== package.json ===
{ "name": "x", "dependencies": { "@prisma/client": "7", "next": "16.3.8", "react": "19" } }`;

describe("scanDigest", () => {
  it("leads with source folders, drops hidden ones and names the frameworks", () => {
    const d = scanDigest(scan);
    expect(d).toContain("المجلدات الأساسية: src, prisma, public, ai-agent");
    expect(d).not.toContain(".github");
    expect(d).toContain("next, react");
  });
  it("is part of the short brief and stays silent on a scan without folders", () => {
    expect(repoBriefTurn("اشرح المستودع o/r في فقرة قصيرة", "o/r", scan, "")).toContain("المجلدات الأساسية: src");
    expect(scanDigest("nothing here")).toBe("");
  });
});
