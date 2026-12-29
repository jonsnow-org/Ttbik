import fs from "fs";
import path from "path";

// Pictures can come from anyone; an SVG opened as a page must never be able to run script on Athar's origin.
// Read from source: CI installs only the site's packages, not Athar's, so these modules cannot be imported here.
const read = (f: string) => fs.readFileSync(path.join(__dirname, "../../../athar/web/lib", f), "utf8");

describe("Athar pictures cannot run script", () => {
  it("every SVG response carries the sandboxing policy", () => {
    const h = read("handlers.ts");
    const svg = h.slice(h.indexOf("const SVG = {"), h.indexOf("};", h.indexOf("const SVG = {")));
    expect(svg).toContain("default-src 'none'");
    expect(svg).toContain("sandbox");
    expect(svg).not.toContain("allow-scripts");
    expect(svg).toContain('"X-Content-Type-Options": "nosniff"');
    expect(h.match(/image\/svg\+xml/g)).toHaveLength(1); // no other SVG header that could skip the policy
  });

  it("the upload check refuses prefixed scripts, doctypes and single-quoted outside links", () => {
    const line = read("mediaQueue.ts").split("\n").find((l) => l.includes('return "forbidden content"'))!;
    const rule = new RegExp(line.slice(line.indexOf("/") + 1, line.lastIndexOf("/i.test")), "i");
    for (const bad of ["<script>", "<a:script>", "<!DOCTYPE x>", "<g onload =1>"]) expect(rule.test(bad)).toBe(true);
    expect(rule.test('<svg viewBox="0 0 8 8"><use href="#a"/></svg>')).toBe(false);
    expect(read("mediaQueue.ts")).toContain(`href\\s*=\\s*(["'])`);
  });
});
