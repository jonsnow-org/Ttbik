import fs from "fs";
import path from "path";
import { HIDDEN_PAGES, PAGE_GROUPS } from "@/config/pageDirectory";

const APP = path.join(__dirname, "../../app");

/** Every static public page of the app router (route groups removed; dynamic, admin and API routes left out). */
function staticPages(dir = APP, route = ""): string[] {
  return fs.readdirSync(dir, { withFileTypes: true }).flatMap((e) => {
    if (e.name === "page.tsx") return [route || "/"];
    if (!e.isDirectory() || e.name.startsWith("[") || e.name === "api" || e.name.startsWith("admin")) return [];
    return staticPages(path.join(dir, e.name), e.name.startsWith("(") ? route : `${route}/${e.name}`);
  });
}

const listed = PAGE_GROUPS.flatMap((g) => g.pages.flatMap((p) => [p.ar?.href, p.en?.href])).filter(Boolean) as string[];

describe("site map register", () => {
  const pages = staticPages();
  it("no public page is lost: each is in the map or hidden for a stated reason", () => {
    const missing = pages.filter((p) => !listed.includes(p) && !HIDDEN_PAGES[p]);
    expect(missing).toEqual([]);
  });
  it("the map never links to a page that does not exist", () => {
    expect(listed.filter((p) => !pages.includes(p))).toEqual([]);
  });
});
